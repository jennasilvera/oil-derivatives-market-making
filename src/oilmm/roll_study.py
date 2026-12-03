"""Paired comparison of roll schedules, executable-side cost assumptions and funding."""

from dataclasses import asdict, dataclass, fields
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path

import numpy as np

from .curves import Contract, Mark, rolled_series
from .execution import START, futures_paths
from .roll_replay import RollPolicy, RollQuote, RollSession, replay_roll
from .study import checksum, shortfall

REGIMES = ("baseline", "front_collapse", "liquidity_stress")


@dataclass(frozen=True, slots=True)
class RollStudyConfig:
    seed: int
    paths: int
    sessions: int
    early_calendar_days: int
    late_calendar_days: int
    initial_equity_cents: int
    strained_equity_cents: int
    margin_cents_per_lot: int
    fee_cents_per_lot: int
    bootstrap_draws: int

    def __post_init__(self) -> None:
        if (any(type(getattr(self, column.name)) is not int or getattr(self, column.name) < 0
                for column in fields(self)) or self.paths < 2 or self.sessions < 36 or self.bootstrap_draws < 100
                or not 0 <= self.late_calendar_days < self.early_calendar_days
                or not self.initial_equity_cents >= self.strained_equity_cents >= self.margin_cents_per_lot > 0):
            raise ValueError("invalid frozen roll experiment dimensions, dates or funding")


def market_calendar(count: int) -> list[date]:
    days = []
    day = START
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def contracts_for(days: list[date], lead: int) -> dict[str, Contract]:
    halts = (days[len(days) // 2 + 4], days[len(days) // 2 + 16], days[-1] + timedelta(days=lead + 8))
    after_halt = halts[-1].year * 12 + halts[-1].month
    registry = {}
    for i, halt in enumerate(halts):
        year, month_offset = divmod(after_halt + i, 12)
        month = date(year, month_offset + 1, 1)
        symbol = f"ROLL-WTI-{month:%Y%m}"
        registry[symbol] = Contract(symbol, "WTI", month, datetime.combine(halt, time(18), timezone.utc))
    return registry


def make_sessions(days: list[date], registry: dict[str, Contract], path: np.ndarray,
                  closing_noise: np.ndarray, access: np.ndarray, wide: bool) -> list[RollSession]:
    sessions = []
    for i, day in enumerate(days):
        decision = datetime.combine(day, time(16), timezone.utc)
        published = datetime.combine(day, time(20, 10), timezone.utc)
        event = published - timedelta(minutes=10)
        half_spread = (7 if wide else 2) + (9 if access[i] < .5 else 0)
        quotes, marks = {}, {}
        for j, (symbol, contract) in enumerate(registry.items()):
            mid = int(path[i, j])
            if decision < contract.last_trade_at:
                quotes[symbol] = RollQuote(decision - timedelta(seconds=2), decision - timedelta(seconds=1),
                                           mid - half_spread, mid + half_spread)
            if day <= contract.last_trade_at.date():
                marks[symbol] = Mark(symbol, event, published, mid + int(closing_noise[i, j]))
        sessions.append(RollSession(decision, published, quotes, marks))
    return sessions


def sample_price_series(session_rows: list[RollSession], replay: dict, multiplier: int) -> dict:
    daily = [(s.trade_at.date(), {symbol: mark.settlement_ticks for symbol, mark in s.marks.items()})
             for s in session_rows]
    symbols = [s["held_after_clear"] or s["held_to_session"] for s in replay["sessions"]]
    additive = rolled_series(daily, symbols, multiplier=multiplier)
    if sum(row["gross_trade_pnl_cents"] for row in additive) != replay["held_mark_change_cents"]:
        raise ArithmeticError("signed rolled index and mark-to-mark ledger disagree")
    ratio = None
    if all(quotes[row["held_to_close"]] > 0 and quotes[row["held_after_close"]] > 0
           for (_, quotes), row in zip(daily, additive, strict=True)):
        ratio = rolled_series(daily, symbols, multiplier=multiplier, ratio=True)
    for (_, quotes), row in zip(daily, additive, strict=True):
        row["unadjusted_ticks"] = quotes[row["held_after_close"]]
    return {"additive_signed": additive, "ratio_positive_only": ratio, "ratio_eligible": ratio is not None}


def summaries(paths: list[dict]) -> dict:
    pnl = np.asarray([row["net_pnl_cents"] for row in paths])
    execution_cost = np.asarray([row["crossing_half_cents"] / 2 + row["impact_cents"] + row["fees_cents"] for row in paths])
    return {
        "paths": len(paths),
        "mean_net_pnl_usd": float(pnl.mean() / 100),
        "expected_shortfall_95_loss_usd": float(shortfall(pnl)),
        "mean_drawdown_usd": sum(row["max_drawdown_cents"] for row in paths) / len(paths) / 100,
        "mean_execution_cost_usd": float(execution_cost.mean() / 100),
        "mean_roll_cost_usd": sum(row["roll_cost_half_cents"] for row in paths) / len(paths) / 200,
        "margin_exits": sum(row["margin_exit"] for row in paths),
        "mean_rolls": sum(row["roll_count"] for row in paths) / len(paths),
    }


def experiment(config: RollStudyConfig) -> dict:
    days = market_calendar(config.sessions)
    contracts = contracts_for(days, config.early_calendar_days)
    funded = {"standard": config.initial_equity_cents, "strained": config.strained_equity_cents}
    leads = {"early": config.early_calendar_days, "late": config.late_calendar_days}
    cells, comparisons, examples = {}, {}, {}
    for regime in REGIMES:
        paths, _, access = futures_paths(config.seed, config.paths, config.sessions, regime)
        rng = np.random.default_rng(config.seed + 17)
        noise = np.rint(rng.normal(0, 4, (config.paths, config.sessions, len(contracts)))).astype(np.int64)
        buckets = {(cost, funding, timing): [] for cost in ("normal", "wide") for funding in funded for timing in leads}
        for i, path in enumerate(paths):
            for cost, impact in (("normal", 1), ("wide", 4)):
                sessions = make_sessions(days, contracts, path[:, :3], noise[i], access, cost == "wide")
                for funding, capital in funded.items():
                    for timing, lead in leads.items():
                        policy = RollPolicy(lead, capital, config.margin_cents_per_lot, config.fee_cents_per_lot, impact)
                        keep_example = i == 0 and cost == "normal" and funding == "standard"
                        receipt = replay_roll(contracts, sessions, policy, trace=keep_example)
                        buckets[cost, funding, timing].append(receipt)
                        if keep_example:
                            examples[f"{regime}/{timing}"] = {
                                "cash_ledger": receipt,
                                "stitched_prices": sample_price_series(sessions, receipt, next(iter(contracts.values())).multiplier),
                            }
        cells[regime] = {"/".join(cell): summaries(result) for cell, result in buckets.items()}
        early, late = (buckets["normal", "standard", timing] for timing in ("early", "late"))
        paired = np.asarray([a["net_pnl_cents"] - b["net_pnl_cents"] for a, b in zip(early, late, strict=True)]) / 100
        indices = np.random.default_rng(config.seed + 118).integers(0, len(paired), (config.bootstrap_draws, len(paired)))
        comparisons[regime] = {
            "paths": len(paired), "mean_early_minus_late_usd": float(paired.mean()),
            "ci95_usd": np.quantile(paired[indices].mean(axis=1), [.025, .975]).tolist(),
        }
    return {
        "classification": "D",
        "scope": "Paired dated synthetic WTI rolls with hypothetical quote fills and fixed margin",
        "config": asdict(config),
        "contracts": [{**asdict(c), "delivery_month": c.delivery_month.isoformat(),
                       "last_trade_at": c.last_trade_at.isoformat()} for c in contracts.values()],
        "cells": cells,
        "paired_normal_standard": comparisons,
        "trace_examples": examples,
    }


def roll_study(config_path: Path) -> dict:
    digest = checksum(config_path)
    config = RollStudyConfig(**json.loads(config_path.read_text(encoding="utf-8")))
    if digest != checksum(config_path):
        raise ValueError("roll config changed during import")
    return {"config_sha256": digest, **experiment(config)}
