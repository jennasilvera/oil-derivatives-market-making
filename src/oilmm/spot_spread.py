"""Chronological WTI–Brent cash mark risk and spread persistence diagnostics."""

from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
from typing import Sequence

import numpy as np

from .analytics import close_spot
from .study import checksum


@dataclass(frozen=True, slots=True)
class SpreadRiskConfig:
    training_through: date
    rolling_window: int
    long_window: int
    block_length: int
    bootstrap_draws: int
    seed: int
    stress_start: date
    stress_end: date

    def __post_init__(self) -> None:
        ints = (self.rolling_window, self.long_window, self.block_length, self.bootstrap_draws, self.seed)
        dates = self.training_through, self.stress_start, self.stress_end
        if (any(type(value) is not int or value < 0 for value in ints)
                or any(type(value) is not date for value in dates)
                or not 2 <= self.rolling_window < self.long_window
                or self.block_length < 2 or self.bootstrap_draws < 100
                or not self.training_through < self.stress_start <= self.stress_end):
            raise ValueError("invalid cash-spread training, test or inference configuration")


def slope(x: np.ndarray, y: np.ndarray) -> float:
    centered = x - x.mean()
    denominator = float(centered @ centered)
    if not np.isfinite(denominator) or denominator <= 0:
        raise ValueError("constant or invalid regression input cannot identify a hedge ratio")
    estimate = float(centered @ (y - y.mean())) / denominator
    if not np.isfinite(estimate):
        raise ValueError("nonfinite hedge ratio")
    return estimate


def metrics(values: np.ndarray) -> dict:
    losses = np.sort(-values)[::-1]
    whole, fraction = divmod(len(values), 20)
    expected_shortfall = (losses[:whole].sum() + fraction / 20 * losses[whole]) / (len(values) / 20)
    return {
        "intervals": len(values),
        "mean_change_usd_per_barrel": float(values.mean()),
        "stdev_usd_per_barrel": float(values.std(ddof=1)) if len(values) > 1 else None,
        "rmse_usd_per_barrel": float(np.sqrt(np.mean(values**2))),
        "mae_usd_per_barrel": float(np.mean(np.abs(values))),
        "expected_shortfall_95_usd_per_barrel": float(expected_shortfall),
    }


def block_ci(difference: np.ndarray, *, length: int, draws: int, seed: int) -> list[float] | None:
    if len(difference) < 2 * length:
        return None
    rng = np.random.default_rng(seed)
    n = len(difference)
    offsets = np.arange(length)
    means = []
    for start in range(0, draws, 512):
        size = min(512, draws - start)
        heads = rng.integers(0, n, size=(size, (n + length - 1) // length))
        samples = ((heads[..., None] + offsets) % n).reshape(size, -1)
        means.append(difference[samples[:, :n]].mean(axis=1))
    return np.quantile(np.concatenate(means), [.025, .975]).tolist()


def evaluate_spread_risk(dates: Sequence[date], prices: np.ndarray, config: SpreadRiskConfig) -> dict:
    """Fit each hedge on past marks and compare realized changes on matched dates."""
    amounts = np.asarray(prices, dtype=float)
    if (amounts.shape != (len(dates), 2) or not np.isfinite(amounts).all()
            or any(type(d) is not date for d in dates)
            or any(a >= b for a, b in zip(dates, dates[1:]))):
        raise ValueError("spot prices must be finite WTI/Brent pairs on distinct increasing dates")
    training = sum(d <= config.training_through for d in dates) - 1
    if training < config.long_window or len(dates) - training - 1 < 2 * config.block_length:
        raise ValueError("insufficient training and held-out matched intervals")
    with np.errstate(over="ignore", invalid="ignore"):
        wti, brent = np.diff(amounts, axis=0).T
        spread = amounts[:, 1] - amounts[:, 0]
        valid = np.isfinite(np.square(np.stack((wti, brent)))).all() and np.isfinite(spread).all()
    if not valid:
        raise ValueError("signed changes or spreads exceed the supported numerical range")
    fixed = slope(wti[:training], brent[:training])
    x, y = spread[:training], spread[1:training + 1]
    ar1 = slope(x, y)
    intercept = float(y.mean() - ar1 * x.mean())
    tests = []
    for i in range(training, len(wti)):
        start, end = dates[i], dates[i + 1]
        fits = {
            "fixed_training": (0, training),
            "rolling_short": (i - config.rolling_window, i),
            "rolling_long": (i - config.long_window, i),
            "rolling_short_lagged": (i - config.rolling_window - 1, i - 1),
        }
        weights = {
            "unhedged": 0., "one_for_one": 1., "fixed_training": fixed,
            **{name: slope(wti[a:b], brent[a:b]) for name, (a, b) in fits.items() if name != "fixed_training"},
        }
        tests.append({
            "start_date": start.isoformat(), "end_date": end.isoformat(),
            "wti_usd_per_barrel": float(amounts[i + 1, 0]), "brent_usd_per_barrel": float(amounts[i + 1, 1]),
            "wti_change_usd_per_barrel": float(wti[i]), "brent_change_usd_per_barrel": float(brent[i]),
            "weights": weights, "last_fit_mark_by_policy": {name: dates[b].isoformat() for name, (_, b) in fits.items()},
            "hedged_change_usd_per_barrel": {name: float(brent[i] - value * wti[i]) for name, value in weights.items()},
            "actual_spread_usd_per_barrel": float(spread[i + 1]),
            "spread_forecast": {"persistence": float(spread[i]), "fixed_ar1": float(intercept + ar1 * spread[i])},
            "stress_window": config.stress_start <= end <= config.stress_end,
        })

    names = tuple(tests[0]["weights"])
    amounts = np.asarray([[r["hedged_change_usd_per_barrel"][p] for p in names] for r in tests])
    squared = amounts[:, names.index("rolling_short")]**2 - amounts[:, names.index("one_for_one")]**2
    stress = np.asarray([r["stress_window"] for r in tests])
    year = np.asarray([int(r["end_date"][:4]) for r in tests])
    measures = {p: metrics(amounts[:, k]) for k, p in enumerate(names)}
    for name in names:
        weights = np.asarray([r["weights"][name] for r in tests])
        measures[name]["ratio_min"] = float(weights.min())
        measures[name]["ratio_median"] = float(np.median(weights))
        measures[name]["ratio_max"] = float(weights.max())
        measures[name]["ratio_turnover"] = float(np.abs(np.diff(weights)).sum())
    errors = {
        key: np.asarray([r["spread_forecast"][key] - r["actual_spread_usd_per_barrel"] for r in tests])
        for key in ("persistence", "fixed_ar1")
    }
    return {
        "classification": "A",
        "scope": "Retrospective matched cash marks with chronological estimation and unknown historical receipt times",
        "matched_prices": len(dates), "training_intervals": training, "held_out_intervals": len(tests),
        "training_first_date": dates[0].isoformat(), "training_last_date": dates[training].isoformat(),
        "fixed_hedge_ratio": fixed, "policies": measures,
        "evaluation_by_year": {
            str(year_): {name: metrics(amounts[year == year_, i]) for i, name in enumerate(names)}
            for year_ in np.unique(year)
        },
        "rolling_minus_one_for_one": {
            "units": "USD squared per barrel squared",
            "mean_squared_change_difference": float(squared.mean()),
            "block_ci95_by_length": {
                str(block): block_ci(squared, length=block, draws=config.bootstrap_draws, seed=config.seed)
                for block in sorted({5, config.block_length, 60})
            },
            "stress_intervals": int(stress.sum()),
            "stress_dates": [r["end_date"] for r in tests if r["stress_window"]],
            "stress_window_sum_squared_change_difference": float(squared[stress].sum()),
            "without_stress_mean_difference": float(squared[~stress].mean()) if (~stress).any() else None,
        },
        "spread_forecast": {
            "ar1_coefficient": ar1, "ar1_intercept_usd_per_barrel": intercept,
            "held_out_rmse_usd_per_barrel": {name: float(np.sqrt(np.mean(error**2))) for name, error in errors.items()},
        },
        "intervals": tests,
    }


def spread_risk(config_file: Path, spot_file: Path, manifest_file: Path) -> dict:
    config_hash = checksum(config_file)
    raw = json.loads(config_file.read_text(encoding="utf-8"))
    options = {**raw, **{name: date.fromisoformat(raw[name])
                        for name in ("training_through", "stress_start", "stress_end")}}
    config = SpreadRiskConfig(**options)
    dates, prices, provenance = close_spot(spot_file, manifest_file)
    if checksum(config_file) != config_hash or checksum(spot_file) != provenance["file_sha256"]:
        raise ValueError("input changed during spread risk import")
    result = evaluate_spread_risk(dates, prices, config)
    return {"config": raw, "config_sha256": config_hash, "spot_provenance": provenance, **result}
