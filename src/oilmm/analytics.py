"""Curve PCA and empirical spot analytics with explicit training and observation scope."""

import csv
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from scipy.optimize import minimize


def close_spot(path: Path, manifest_path: Path) -> tuple[list[date], np.ndarray, dict]:
    provenance = json.loads(manifest_path.read_text())
    if provenance["evidence"] != "A" or sha256(path.read_bytes()).hexdigest() != provenance["file_sha256"]:
        raise ValueError("spot file hashes or evidence classification do not match")
    pairs = {}
    count = 0
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != ["observation_date", "benchmark", "usd_per_barrel", "source_line"]:
            raise ValueError("unexpected EIA spot columns")
        for row in reader:
            date_ = date.fromisoformat(row["observation_date"])
            bench, price = row["benchmark"], float(row["usd_per_barrel"])
            if bench not in {"WTI", "Brent"} or not np.isfinite(price) or int(row["source_line"]) < 1:
                raise ValueError("unrecognized or invalid spot row")
            items = pairs.setdefault(date_, {})
            if bench in items:
                raise ValueError("duplicate spot observation")
            items[bench] = price
            count += 1
    if count != provenance["records"]:
        raise ValueError("spot file record count does not match")
    dates = sorted(day for day, rows in pairs.items() if set(rows) == {"WTI", "Brent"})
    prices = np.asarray([[pairs[day]["WTI"], pairs[day]["Brent"]] for day in dates])
    return dates, prices, {**provenance, "matched": len(dates), "unmatched_days": len(pairs) - len(dates)}


def spot_analysis(dates: list[date], prices: np.ndarray, provenance: dict) -> dict:
    spread = prices[:, 1] - prices[:, 0]
    rows = []
    for year in sorted({day.year for day in dates}):
        mask = np.asarray([day.year == year for day in dates])
        sample = spread[mask]
        jointly_matching_changes = np.diff(prices[mask], axis=0)
        corr = np.corrcoef(jointly_matching_changes.T)[0, 1]
        rows.append({"year": year, "common_dates": int(mask.sum()), "mean_spread_usd_per_barrel": float(sample.mean()),
                     "median_spread": float(np.median(sample)), "p05": float(np.quantile(sample, .05)),
                     "p95": float(np.quantile(sample, .95)), "change_correlation": float(corr)})
    event = []
    for day, (wti, brent), difference in zip(dates, prices, spread, strict=True):
        if date(2020, 4, 13) <= day <= date(2020, 4, 27):
            event.append({"date": day.isoformat(), "wti_spot": float(wti), "brent_spot": float(brent),
                          "brent_minus_wti": float(difference)})
    return {"classification": "A", "provenance": provenance, "annual": rows, "april_2020": event,
            "interpretation": "current-vintage spot observations; event window descriptive; no causal inference"}


def factors(train: np.ndarray, held_out: np.ndarray) -> dict:
    if (train.ndim != 3 or held_out.ndim != 3 or train.shape[2] != 6 or held_out.shape[2] != 6
            or min(train.shape[1], held_out.shape[1]) < 3 or not np.isfinite(train).all()
            or not np.isfinite(held_out).all()):
        raise ValueError("require finite path × time × six-tenor changes in disjoint samples")
    train_paths, test_paths = train, held_out
    train, held_out = train.reshape(-1, 6), held_out.reshape(-1, 6)
    mean = train.mean(axis=0)
    covariance = np.cov(train.T, ddof=1)
    eig, vectors = np.linalg.eigh(covariance)
    order = np.argsort(eig)[::-1]
    eig = eig[order]
    if eig[0] <= 0:
        raise ValueError("curve factors require nonconstant training data")
    basis = vectors[:, order[:3]]
    economic_basis, _ = np.linalg.qr(np.column_stack((
        np.ones(6), np.tile([-1., 0., 1.], 2), np.tile([1., -2., 1.], 2))))
    error = {}
    for name, loadings in (("pca", basis), ("level_slope_curvature", economic_basis)):
        projected = (held_out - mean) @ loadings @ loadings.T + mean
        error[name] = float(np.sqrt(np.mean((held_out - projected)**2)))
    scores = (train_paths - mean) @ basis
    denominator = np.sum(scores[:, :-1]**2, axis=(0, 1))
    beta = np.divide(np.sum(scores[:, 1:] * scores[:, :-1], axis=(0, 1)), denominator,
                     out=np.zeros_like(denominator), where=denominator > 0)
    beta = np.clip(beta, -.995, .995)
    past = (test_paths[:, :-1] - mean) @ basis
    prediction = (past * beta) @ basis.T + mean
    error["persistence_price_rmse"] = float(np.sqrt(np.mean(test_paths[:, 1:]**2)))
    error["ar1_factor_price_rmse"] = float(np.sqrt(np.mean((test_paths[:, 1:] - prediction)**2)))
    return {"classification": "D", "training_rows": len(train), "held_out_rows": len(held_out),
            "eigenvalue_fractions": (eig / eig.sum()).tolist(), "held_out_rmse": error,
            "train_only_covariance": covariance.tolist(), "loadings": basis.tolist()}


def variance_forecasts(values: np.ndarray, train_end: int, window: int = 20) -> dict:
    """One-common-observation-ahead variance of dollar spot changes."""
    squares = np.diff(values)**2
    if not window < train_end < len(squares) - 5:
        raise ValueError("insufficient chronological train/test observations")
    scale = float(squares[:train_end].mean())
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("variance training sample must have positive finite scale")
    data = squares / scale

    def garch(params: np.ndarray, observations: np.ndarray) -> np.ndarray:
        omega, alpha, beta = params
        output = np.empty(len(observations) + 1)
        output[0] = 1.0
        for i, value in enumerate(observations):
            output[i+1] = omega + alpha * value + beta * output[i]
        return output

    def objective(params: np.ndarray) -> float:
        modeled = garch(params, data[:train_end])[:-1]
        return float(np.mean(np.log(modeled) + data[:train_end] / modeled))

    solved = minimize(objective, (.03, .07, .88), method="SLSQP",
                      bounds=((1e-8, 4.), (0., .99), (0., .99)),
                      constraints={"type": "ineq", "fun": lambda p: .999 - p[1] - p[2]},
                      options={"ftol": 1e-10, "maxiter": 300})
    if not solved.success or not np.isfinite(solved.fun) or sum(solved.x[1:]) >= 1:
        raise ArithmeticError("GARCH fit did not converge in its stationary region")
    predicted = {name: [] for name in ("rolling", "persistence", "historical", "ewma", "garch")}
    variance = 1.0
    garch_values = garch(solved.x, data)
    for i, level in enumerate(data):
        if i >= train_end:
            predicted["rolling"].append(float(data[i-window:i].mean()))
            predicted["persistence"].append(data[i-1])
            predicted["historical"].append(1.0)
            predicted["ewma"].append(variance)
            predicted["garch"].append(garch_values[i])
        variance = .94 * variance + .06 * level
    comparison = {}
    for name, forecasts in predicted.items():
        estimate = np.maximum(np.asarray(forecasts) * scale, 1e-6)
        actual = squares[train_end:]
        comparison[name] = {"qlike": float(np.mean(np.log(estimate) + actual / estimate)),
                            "mse": float(np.mean((estimate - actual)**2)),
                            "bias": float(np.mean(estimate - actual))}
    return {"classification": "A", "target": "next matched-date squared spot price change, USD^2/barrel^2",
            "training_count": train_end, "test_count": len(squares) - train_end,
            "garch_parameters_on_scaled_prices": solved.x.tolist(), "scores": comparison}
