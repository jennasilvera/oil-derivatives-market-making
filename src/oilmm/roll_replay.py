"""Controlled dated roll execution and independently reconciled cash attribution."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Mapping, Sequence

from .curves import Contract, Mark
from .ledger import FuturesLedger, Trade


@dataclass(frozen=True, slots=True)
class RollQuote:
    observed_at: datetime
    available_at: datetime
    bid_ticks: int
    ask_ticks: int

    def __post_init__(self) -> None:
        if (self.observed_at.utcoffset() != timedelta(0) or self.available_at.utcoffset() != timedelta(0)
                or self.available_at < self.observed_at or type(self.bid_ticks) is not int
                or type(self.ask_ticks) is not int or self.bid_ticks > self.ask_ticks):
            raise ValueError("invalid signed or timed roll quote")


@dataclass(frozen=True, slots=True)
class RollSession:
    trade_at: datetime
    clear_at: datetime
    quotes: Mapping[str, RollQuote]
    marks: Mapping[str, Mark]

    def __post_init__(self) -> None:
        if (self.trade_at.utcoffset() != timedelta(0) or self.clear_at.utcoffset() != timedelta(0)
                or self.trade_at.date() != self.clear_at.date() or self.trade_at >= self.clear_at):
            raise ValueError("roll decisions and clearing must use the same UTC session in order")


@dataclass(frozen=True, slots=True)
class RollPolicy:
    lead_calendar_days: int
    capital_cents: int
    margin_cents: int
    fee_cents: int
    impact_ticks: int
    quote_max_age_seconds: int = 60

    def __post_init__(self) -> None:
        values = (self.lead_calendar_days, self.capital_cents, self.margin_cents, self.fee_cents,
                  self.impact_ticks, self.quote_max_age_seconds)
        if (any(type(value) is not int or value < 0 for value in values)
                or not self.capital_cents >= self.margin_cents > 0):
            raise ValueError("invalid dated roll funding, costs or lead time")


def replay_roll(registry: Mapping[str, Contract], sessions: Sequence[RollSession], policy: RollPolicy,
                *, trace: bool = False) -> dict:
    """Roll one long lot with causal margin decisions and exact settlement postings."""
    ordered = sorted(registry.values(), key=lambda contract: contract.delivery_month)
    if (len(ordered) < 2 or len(sessions) < 2
            or len({(c.benchmark, c.multiplier) for c in ordered}) != 1
            or any(a.delivery_month >= b.delivery_month or a.last_trade_at >= b.last_trade_at
                   for a, b in zip(ordered, ordered[1:]))):
        raise ValueError("roll requires ordered maturities in one benchmark and contract size")
    if any(a.trade_at.date() >= b.trade_at.date() for a, b in zip(sessions, sessions[1:])):
        raise ValueError("roll sessions must have distinct increasing UTC dates")
    book = FuturesLedger(registry)
    held = None
    halted = False
    prior_mark = None
    peak = max_drawdown = held_value = quote_to_mark_x2 = crossing_x2 = impact = 0
    roll_count = cost_on_rolls_x2 = 0
    roll_days = []
    detail = []
    for i, session in enumerate(sessions):
        day = session.trade_at.date()
        equity_before = policy.capital_cents + book.cash_cents
        margin_exit = bool(held and equity_before < policy.margin_cents)
        halted = halted or margin_exit
        if halted or i == len(sessions) - 1:
            target = None
        else:
            target = next((c.symbol for c in ordered if c.last_trade_at > session.clear_at
                           and (c.last_trade_at.date() - day).days > policy.lead_calendar_days), None)
            if target is None:
                raise ValueError("no eligible next dated contract before halt")

        deltas = []
        if held != target:
            for symbol, quantity in ((held, -1), (target, 1)):
                if symbol is None:
                    continue
                quote = session.quotes.get(symbol)
                if (quote is None or quote.available_at > session.trade_at
                        or session.trade_at - quote.observed_at > timedelta(seconds=policy.quote_max_age_seconds)
                        or session.trade_at >= registry[symbol].last_trade_at):
                    raise ValueError(f"missing, stale, late or post-halt execution quote for {symbol}")
                price = quote.ask_ticks + policy.impact_ticks if quantity > 0 else quote.bid_ticks - policy.impact_ticks
                deltas.append((symbol, quantity, quote, price))
        active = {symbol for symbol in (held, target) if symbol}
        for symbol in active:
            mark = session.marks.get(symbol)
            if (mark is None or mark.symbol != symbol or mark.event_at.date() != day
                    or not session.trade_at <= mark.event_at <= mark.available_at <= session.clear_at):
                raise ValueError(f"clearing mark unavailable for {symbol}")
        if target and registry[target].last_trade_at <= session.clear_at:
            raise ValueError("unclosed exposure at contract halt")

        book.open(day)
        held_cash = (session.marks[held].settlement_ticks - prior_mark) * registry[held].multiplier if held else 0
        midpoint_cash_x2 = cross_x2 = impact_cash = 0
        for symbol, qty, quote, price in deltas:
            multiplier = registry[symbol].multiplier
            book.trade(Trade(f"{i}:{symbol}", symbol, session.trade_at, qty, price, policy.fee_cents), limit=1)
            midpoint_cash_x2 += qty * (2 * session.marks[symbol].settlement_ticks - quote.bid_ticks - quote.ask_ticks) * multiplier
            cross_x2 += (quote.ask_ticks - quote.bid_ticks) * multiplier
            impact_cash += policy.impact_ticks * multiplier
        variation = book.clear(session.clear_at, session.marks)
        if 2 * variation != 2 * held_cash + midpoint_cash_x2 - cross_x2 - 2 * impact_cash:
            raise ArithmeticError("roll day variation and execution attribution disagree")
        if held and target and target != held:
            roll_count += 1
            cost_on_rolls_x2 += cross_x2 + 2 * impact_cash + 2 * policy.fee_cents * len(deltas)
            roll_days.append(day.isoformat())
        held_value += held_cash
        quote_to_mark_x2 += midpoint_cash_x2
        crossing_x2 += cross_x2
        impact += impact_cash
        peak = max(peak, book.cash_cents)
        max_drawdown = max(max_drawdown, peak - book.cash_cents)
        if trace:
            roll_gap_ticks_x2 = None
            if held and target and held != target:
                old, new = session.quotes[held], session.quotes[target]
                roll_gap_ticks_x2 = new.ask_ticks + new.bid_ticks - old.ask_ticks - old.bid_ticks
            detail.append({
                "date": day.isoformat(), "held_to_session": held, "held_after_clear": target,
                "equity_before_cents": equity_before, "margin_exit": margin_exit, "variation_cents": variation,
                "cash_cents": book.cash_cents, "held_mark_change_cents": held_cash,
                "quote_mid_to_mark_half_cents": midpoint_cash_x2, "crossing_half_cents": cross_x2,
                "impact_cents": impact_cash, "roll_mid_gap_half_ticks": roll_gap_ticks_x2,
            })
        held, prior_mark = target, session.marks[target].settlement_ticks if target else None

    book.audit_flat()
    result = {
        "net_pnl_cents": book.cash_cents, "variation_cents": book.variation_cents, "fees_cents": book.fees_cents,
        "held_mark_change_cents": held_value, "quote_mid_to_mark_half_cents": quote_to_mark_x2,
        "crossing_half_cents": crossing_x2, "impact_cents": impact, "roll_count": roll_count,
        "roll_days": roll_days, "roll_cost_half_cents": cost_on_rolls_x2,
        "max_drawdown_cents": max_drawdown, "margin_exit": halted,
    }
    if trace:
        result["sessions"], result["ledger"] = detail, book.events
    return result
