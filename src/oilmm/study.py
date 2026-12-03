"""Frozen empirical spot and paired futures simulation workflows."""

from dataclasses import asdict, dataclass, fields
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from importlib.metadata import version
from itertools import product
from math import ceil
from pathlib import Path
import csv
import json
import logging
import platform
import subprocess
import sys
from time import perf_counter

import numpy as np

from .analytics import close_spot, factors, spot_analysis, variance_forecasts
from .curves import rolled_series
from .execution import POLICIES, REGIMES, Settings, futures_paths, registry, simulate_path

LOGGER = logging.getLogger(__name__)


def render_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def checksum(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def git_commit() -> str | None:
    try:
        return subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=Path(__file__).parent,
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


@dataclass(frozen=True, slots=True)
class Config:
    schema_version: int
    seed: int
    paths: int
    sessions: int
    training_paths: int
    bootstrap: int
    settings: Settings

    def __post_init__(self) -> None:
        numbers = (self.schema_version, self.seed, self.paths, self.sessions, self.training_paths, self.bootstrap)
        if any(type(x) is not int for x in numbers) or (
            self.schema_version != 1 or self.seed < 0 or self.paths < 20 or self.sessions < 12
            or self.training_paths < 5 or self.bootstrap < 200
        ):
            raise ValueError("invalid frozen study size or version")

    @classmethod
    def decode(cls, payload: bytes) -> "Config":
        values = json.loads(payload)
        settings = Settings(**{f.name: values.pop(f.name) for f in fields(Settings)})
        return cls(**values, settings=settings)


def shortfall(cents: np.ndarray) -> np.ndarray:
    paths = cents.shape[-1]
    count = ceil(.05 * paths)
    return -np.partition(cents, count - 1, axis=-1)[..., :count].mean(axis=-1) / 100


def bootstrap_tail(a: np.ndarray, b: np.ndarray, count: int, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    samples = rng.integers(0, len(a), size=(count, len(a)))
    differences = shortfall(b[samples]) - shortfall(a[samples])
    ci = np.quantile(differences, [.025, .975])
    return {"factor_minus_symmetric_es_usd": float(shortfall(b) - shortfall(a)),
            "interval_95_usd": ci.tolist(), "tail_count_per_cell": ceil(.05 * len(a))}


def hedge_comparison(training: np.ndarray, held_out: np.ndarray) -> dict:
    train = training.reshape(-1, 6)
    test = held_out.reshape(-1, 6)
    exposure = np.array([1, 0, 0, 0, 0, 0])
    candidates = {
        "unhedged": exposure,
        "Brent_front_outright": exposure + np.array([0, 0, 0, -1, 0, 0]),
        "WTI_second_third_spread": exposure + np.array([0, -1, 1, 0, 0, 0]),
    }
    grid = (exposure + np.array([0, a, b, c, 0, 0]) for a, b, c in product((-1, 0, 1), repeat=3))
    candidates["minimum_training_variance"] = min(
        grid, key=lambda w: (float(np.var(train @ w, ddof=1)), int(np.abs(w).sum()), tuple(w)))
    return {"classification": "D", "label": "static signed exposure, no execution or costs",
            "strategies": {name: {"position_contracts": weights.tolist(),
                                  "test_change_pnl_sd_usd": float(np.std(test @ weights, ddof=1) * 10)}
                           for name, weights in candidates.items()}}


def _roll_fixture() -> dict:
    dates = [date(2030, 2, 1) + timedelta(days=i) for i in range(4)]
    marks = list(zip(dates, [{"A": 5000, "B": 5100}, {"A": -3700, "B": 3000},
                            {"B": 3100}, {"B": 3280}], strict=True))
    marked = rolled_series(marks, ["A", "B", "B", "B"], multiplier=1000, cost_ticks_per_leg=3)
    try:
        rolled_series(marks, ["A", "B", "B", "B"], multiplier=1000, ratio=True)
    except ValueError as error:
        rejected = str(error)
    else:
        raise ArithmeticError("ratio roll improperly accepted a nonpositive leg")
    return {"classification": "E", "synthetic_futures": True, "rows": marked, "ratio_rejection": rejected}


def execute(output: Path, config: Config) -> dict:
    contracts = registry(config.sessions)
    render_json(output / "contracts.json", [
        {**asdict(contract), "delivery_month": contract.delivery_month.isoformat(),
         "last_trade_at": contract.last_trade_at.isoformat()} for contract in contracts.values()
    ])
    train, _, _ = futures_paths(config.seed + 1, config.training_paths, config.sessions, "baseline")
    train_change = np.diff(train, axis=1).astype(float)
    flat_train = train_change.reshape(-1, 6)
    covariance = np.cov(flat_train.T, ddof=1)
    eig, loadings = np.linalg.eigh(covariance)
    factor_covariance = (loadings[:, -3:] * eig[-3:]) @ loadings[:, -3:].T
    samples = []
    cells = []
    primary = None
    input_hashes = {}
    for regime in REGIMES:
        LOGGER.info("Synthetic futures regime %s", regime)
        markets, uniform, access = futures_paths(config.seed, config.paths, config.sessions, regime)
        input_hashes[regime] = sha256(markets.astype("<i8").tobytes() + uniform.astype("<f8").tobytes()
                                      + access.astype("<f8").tobytes()).hexdigest()
        if regime == "baseline":
            hold = np.diff(markets, axis=1).astype(float)
            render_json(output / "factor_study.json", factors(train_change, hold))
            render_json(output / "hedge_study.json", hedge_comparison(train_change, hold))
        pnl_arrays = {}
        for policy in POLICIES:
            rows = []
            for i, (trajectory, draws) in enumerate(zip(markets, uniform, strict=True)):
                retain = i == 0 and policy in {"symmetric", "factor"}
                result = simulate_path(trajectory, draws, access, contracts, config.settings,
                                       covariance, factor_covariance, policy, trace=retain)
                if retain:
                    render_json(output / f"trace-{regime}-{policy}.json", {
                        "events": result.pop("trace"), "daily_cash_cents": result.pop("daily_cash_cents"),
                        "prices_ticks": trajectory.tolist(), "symbol_order": list(contracts),
                    })
                row = {"regime": regime, "policy": policy, "path": i, **result}
                rows.append(row)
            samples.extend(rows)
            pnl = np.asarray([row["pnl_cents"] for row in rows])
            pnl_arrays[policy] = pnl
            cells.append({"regime": regime, "policy": policy, "paths": len(pnl),
                          "mean_pnl_usd": float(pnl.mean() / 100), "es95_loss_usd": float(shortfall(pnl)),
                          "mean_max_drawdown_usd": float(np.mean([r["max_drawdown_cents"] for r in rows]) / 100),
                          "mean_inventory": float(np.mean([r["mean_gross_inventory"] for r in rows])),
                          "mean_fills": float(np.mean([r["fills"] for r in rows])),
                          "margin_closeouts": sum(r["margin_closeouts"] for r in rows),
                          "minimum_futures_usd_per_barrel": min(r["minimum_ticks"] for r in rows) / 100})
        if regime == "baseline":
            primary = bootstrap_tail(pnl_arrays["symmetric"], pnl_arrays["factor"],
                                     config.bootstrap, config.seed + 69)
    with (output / "synthetic_paths.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(samples[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(samples)
    render_json(output / "synthetic_input_hashes.json", input_hashes)
    return {"classification": "D", "total_sessions": len(samples), "cells": cells, "primary": primary,
            "primary_target_met": primary["factor_minus_symmetric_es_usd"] <= -250
            and primary["interval_95_usd"][1] < 0}


def run(config_path: Path, spot_path: Path, spot_manifest: Path, output: Path) -> dict:
    config_bytes = config_path.read_bytes()
    config = Config.decode(config_bytes)
    output.mkdir(parents=True, exist_ok=False)
    started = datetime.now(timezone.utc)
    timer = perf_counter()
    state = {"project": "oilmm", "status": "running", "commit": git_commit(), "seed": config.seed,
             "started_at_utc": started.isoformat(), "python": sys.version, "platform": platform.platform(),
             "versions": {name: version(name) for name in ("numpy", "scipy", "oilmm-research")},
             "config_sha256": checksum(config_path), "spot_sha256": checksum(spot_path)}
    (output / "config.json").write_bytes(config_bytes)
    render_json(output / "manifest.json", state)
    try:
        LOGGER.info("Analyzing EIA spot evidence and chronological volatility forecasts")
        days, values, metadata = close_spot(spot_path, spot_manifest)
        spot = spot_analysis(days, values, metadata)
        train_end = sum(day.year == 2019 for day in days) - 1
        render_json(output / "spot_analysis.json", spot)
        render_json(output / "spot_forecasts.json", {
            "WTI": variance_forecasts(values[:, 0], train_end),
            "Brent": variance_forecasts(values[:, 1], train_end),
        })
        render_json(output / "roll_check.json", _roll_fixture())
        synthetic = execute(output, config)
        render_json(output / "synthetic_summary.json", synthetic)
        state.update(status="completed", matched_spot_dates=metadata["matched"],
                     synthetic_sessions=synthetic["total_sessions"])
    except BaseException as error:
        state.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                     failure=f"{type(error).__name__}: {error}")
        raise
    finally:
        state["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
        state["elapsed_seconds"] = perf_counter() - timer
        state["artifacts"] = {f.name: checksum(f) for f in sorted(output.iterdir())
                              if f.is_file() and f.name != "manifest.json"}
        temp = output / "manifest.tmp"
        render_json(temp, state)
        temp.replace(output / "manifest.json")
    return state


def verify(output: Path) -> dict:
    state = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    if state["status"] != "completed" or not state["artifacts"]:
        raise ValueError("completed experiment manifest required")
    for name, digest in state["artifacts"].items():
        if Path(name).name != name or checksum(output / name) != digest:
            raise ValueError(f"output checksum mismatch: {name}")
    return state
