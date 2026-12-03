"""Dated crude curves and explicit roll series with signed tick prices."""

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Mapping, Sequence

BENCHMARKS = {"WTI", "Brent"}


def utc(text: str) -> datetime:
    instant = datetime.fromisoformat(text)
    if instant.utcoffset() != timedelta(0):
        raise ValueError("UTC timestamp with explicit offset required")
    return instant


@dataclass(frozen=True, slots=True)
class Contract:
    symbol: str
    benchmark: str
    delivery_month: date
    last_trade_at: datetime
    multiplier: int = 1000
    settlement_mode: str = "synthetic_cash"

    def __post_init__(self) -> None:
        if (not self.symbol.strip() or self.benchmark not in BENCHMARKS
                or self.delivery_month.day != 1 or self.last_trade_at.utcoffset() != timedelta(0)
                or self.last_trade_at.date() >= self.delivery_month
                or type(self.multiplier) is not int or self.multiplier <= 0
                or self.settlement_mode not in {"synthetic_cash", "physical", "efp_cash_option"}
                or self.settlement_mode == "efp_cash_option" and self.benchmark != "Brent"
                or self.settlement_mode == "physical" and self.benchmark != "WTI"):
            raise ValueError("invalid dated crude contract")


@dataclass(frozen=True, slots=True)
class Mark:
    symbol: str
    event_at: datetime
    available_at: datetime
    settlement_ticks: int

    def __post_init__(self) -> None:
        if (not self.symbol or self.event_at.utcoffset() != timedelta(0)
                or self.available_at.utcoffset() != timedelta(0)
                or self.available_at < self.event_at or type(self.settlement_ticks) is not int):
            raise ValueError("invalid settlement clock or normalized signed tick price")


def read_dated_inputs(contract_path: Path, mark_path: Path) -> tuple[dict[str, Contract], list[Mark]]:
    registry = {}
    with contract_path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != ["symbol", "benchmark", "delivery_month", "last_trade_at", "multiplier",
                                 "settlement_mode"]:
            raise ValueError("contract CSV does not match schema")
        for row in reader:
            try:
                contract = Contract(row["symbol"], row["benchmark"], date.fromisoformat(row["delivery_month"]),
                                    utc(row["last_trade_at"]), int(row["multiplier"]), row["settlement_mode"])
                if contract.symbol in registry:
                    raise ValueError("duplicate contract")
                registry[contract.symbol] = contract
            except (AttributeError, ValueError, TypeError) as error:
                raise ValueError(f"{contract_path.name}:{reader.line_num}: {error}") from error
    marks = []
    seen = set()
    with mark_path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != ["symbol", "event_at", "available_at", "settlement_ticks"]:
            raise ValueError("settlement CSV does not match schema")
        for row in reader:
            try:
                mark = Mark(row["symbol"], utc(row["event_at"]), utc(row["available_at"]),
                            int(row["settlement_ticks"]))
                key = (mark.symbol, mark.event_at)
                if key in seen or mark.symbol not in registry:
                    raise ValueError("duplicate settlement or unregistered symbol")
                marks.append(mark)
                seen.add(key)
            except (AttributeError, ValueError, TypeError) as error:
                raise ValueError(f"{mark_path.name}:{reader.line_num}: {error}") from error
    if not marks:
        raise ValueError("empty settlement input")
    return registry, marks


def as_of_curve(
    registry: Mapping[str, Contract], marks: Iterable[Mark], *, benchmark: str,
    as_of: datetime, max_age: timedelta,
) -> tuple[tuple[Contract, Mark], ...]:
    if as_of.utcoffset() != timedelta(0) or not isinstance(max_age, timedelta) or max_age < timedelta(0):
        raise ValueError("explicit UTC decision time and nonnegative age required")
    if benchmark not in BENCHMARKS:
        raise ValueError("unknown benchmark")
    latest = {}
    seen = set()
    for mark in marks:
        contract = registry[mark.symbol]
        if (contract.benchmark != benchmark or as_of >= contract.last_trade_at
                or mark.available_at > as_of or as_of - mark.event_at > max_age):
            continue
        key = (mark.symbol, mark.event_at)
        if key in seen:
            raise ValueError("duplicate eligible settlement event")
        seen.add(key)
        if mark.symbol not in latest or mark.event_at > latest[mark.symbol].event_at:
            latest[mark.symbol] = mark
    pairs = sorted(((registry[symbol], mark) for symbol, mark in latest.items()),
                   key=lambda pair: (pair[0].delivery_month, pair[0].symbol))
    if len({contract.delivery_month for contract, _ in pairs}) != len(pairs):
        raise ValueError("ambiguous multiple contracts per benchmark delivery month")
    return tuple(pairs)


def calendar_spread_ticks(front: tuple[Contract, Mark], back: tuple[Contract, Mark]) -> int:
    near, later = front[0], back[0]
    if near.benchmark != later.benchmark or near.delivery_month >= later.delivery_month:
        raise ValueError("calendar spread needs increasing delivery months of the same benchmark")
    if front[1].symbol != near.symbol or back[1].symbol != later.symbol:
        raise ValueError("calendar spread contract and settlement identifiers differ")
    if front[1].event_at.date() != back[1].event_at.date():
        raise ValueError("calendar spread requires same observation date for both legs")
    return front[1].settlement_ticks - back[1].settlement_ticks


def linear_curve_point(nodes: Sequence[tuple[float, float]], tenor: float) -> float:
    from bisect import bisect_left
    from math import isfinite

    tenors = [t for t, _ in nodes]
    if (not nodes or not isfinite(tenor) or any(not isfinite(t) or not isfinite(p) for t, p in nodes)
            or any(a >= b for a, b in zip(tenors, tenors[1:]))):
        raise ValueError("curve nodes must be finite and strictly increasing")
    if not tenors[0] <= tenor <= tenors[-1]:
        raise ValueError("curve extrapolation is disabled")
    index = bisect_left(tenors, tenor)
    if nodes[index][0] == tenor:
        return nodes[index][1]
    a, p = nodes[index - 1]
    b, q = nodes[index]
    return p + (q - p) * (tenor - a) / (b - a)


def rolled_series(
    daily: Sequence[tuple[date, Mapping[str, int]]], symbols_after_close: Sequence[str],
    *, multiplier: int, cost_ticks_per_leg: int = 0, ratio: bool = False,
) -> list[dict]:
    """Define held-contract P&L and a forward-adjusted analysis-only series."""
    if (not daily or len(daily) != len(symbols_after_close) or type(multiplier) is not int
            or multiplier < 1 or type(cost_ticks_per_leg) is not int or cost_ticks_per_leg < 0):
        raise ValueError("invalid roll history, schedule, multiplier or cost")
    result = []
    current = symbols_after_close[0]
    previous = None
    adjustment = 1.0 if ratio else 0
    for (day, quotes), new in zip(daily, symbols_after_close, strict=True):
        if result and day.isoformat() <= result[-1]["date"]:
            raise ValueError("roll observations must have increasing dates")
        try:
            held_mark, new_mark = quotes[current], quotes[new]
        except KeyError as error:
            raise ValueError("both roll legs need exact-date prices") from error
        if (type(held_mark) is not int or type(new_mark) is not int
                or ratio and min(held_mark, new_mark) <= 0):
            raise ValueError("roll prices need integer ticks and positive prices for ratio adjustment")
        pnl = 0 if previous is None else (held_mark - previous) * multiplier
        charge = 2 * cost_ticks_per_leg * multiplier if current != new else 0
        if current != new:
            if ratio:
                adjustment *= held_mark / new_mark
            else:
                adjustment += held_mark - new_mark
        result.append({"date": day.isoformat(), "held_to_close": current, "held_after_close": new,
                       "analysis_ticks": new_mark * adjustment if ratio else new_mark + adjustment,
                       "gross_trade_pnl_cents": pnl, "roll_cost_cents": charge, "net_pnl_cents": pnl - charge})
        current, previous = new, new_mark
    return result
