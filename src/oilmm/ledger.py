"""Daily variation margin accounting using exact signed settlement ticks."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Mapping

from .curves import Contract, Mark


@dataclass(frozen=True, slots=True)
class Trade:
    trade_id: str
    symbol: str
    at: datetime
    quantity: int
    price_ticks: int
    fee_cents: int

    def __post_init__(self) -> None:
        if (not self.trade_id or not self.symbol or self.at.utcoffset() != timedelta(0)
                or any(type(value) is not int for value in (self.quantity, self.price_ticks, self.fee_cents))
                or not self.quantity or self.fee_cents < 0):
            raise ValueError("invalid futures trade or signed price ticks")


class FuturesLedger:
    """Clear eligible marks exactly once, including realized intraday round trips."""

    def __init__(self, registry: Mapping[str, Contract]) -> None:
        if not registry or any(k != c.symbol for k, c in registry.items()):
            raise ValueError("symbol keys must match a nonempty futures registry")
        self.registry = dict(registry)
        self.positions = dict.fromkeys(registry, 0)
        self.basis = dict.fromkeys(registry, 0)
        self.cash_cents = 0
        self.variation_cents = 0
        self.fees_cents = 0
        self.events: list[dict] = []
        self.day: date | None = None
        self.previous_day: date | None = None
        self._last_trade: datetime | None = None
        self._ids: set[str] = set()
        self._dirty: set[str] = set()
        self._expired: set[str] = set()

    def open(self, day: date) -> None:
        if type(day) is not date or self.day is not None or (
            self.previous_day is not None and day <= self.previous_day
        ):
            raise ValueError("previous session must be cleared before opening the next date")
        self.day = day
        self._last_trade = None

    def trade(self, trade: Trade, *, limit: int) -> None:
        contract = self.registry[trade.symbol]
        new_position = self.positions[trade.symbol] + trade.quantity
        if (trade.at.date() != self.day or trade.at >= contract.last_trade_at or trade.symbol in self._expired
                or self._last_trade is not None and trade.at < self._last_trade or trade.trade_id in self._ids
                or type(limit) is not int or limit < 0 or abs(new_position) > limit):
            raise ValueError("ineligible execution time, duplicate identifier or breached position limit")
        self._ids.add(trade.trade_id)
        self._dirty.add(trade.symbol)
        self._last_trade = trade.at
        self.positions[trade.symbol] = new_position
        self.basis[trade.symbol] += trade.quantity * trade.price_ticks * contract.multiplier
        self.fees_cents += trade.fee_cents
        self.cash_cents -= trade.fee_cents
        self.events.append({"event": "trade", "symbol": trade.symbol, "trade_id": trade.trade_id,
                            "at": trade.at.isoformat(), "quantity": trade.quantity,
                            "ticks": trade.price_ticks, "fee_cents": trade.fee_cents,
                            "position": new_position, "cash_cents": self.cash_cents})

    def clear(self, decision_at: datetime, marks: Mapping[str, Mark], *, expire: frozenset[str] = frozenset()) -> int:
        if (self.day is None or decision_at.utcoffset() != timedelta(0) or decision_at.date() != self.day
                or self._last_trade is not None and decision_at < self._last_trade):
            raise ValueError("clearing requires a current UTC session and time no earlier than its last execution")
        required = self._dirty | {s for s, q in self.positions.items() if q} | expire
        proposed = []
        for symbol in sorted(required):
            if symbol not in marks:
                raise ValueError("missing eligible clearing mark")
            mark, contract = marks[symbol], self.registry[symbol]
            if mark.symbol != symbol or mark.event_at.date() != self.day or mark.available_at > decision_at:
                raise ValueError("clearing mark identity, session or availability mismatch")
            if self._last_trade is not None and mark.event_at < self._last_trade:
                raise ValueError("session mark cannot precede the last execution")
            final = symbol in expire
            if final and (symbol in self._expired or contract.settlement_mode != "synthetic_cash"
                          or mark.event_at < contract.last_trade_at):
                raise ValueError("final cash settlement requires a synthetic contract and post-halt fix")
            if self.positions[symbol] and contract.last_trade_at <= decision_at and not final:
                raise ValueError("open inventory at halt requires explicit settlement or delivery handling")
            basis = self.positions[symbol] * mark.settlement_ticks * contract.multiplier
            proposed.append((symbol, mark, final, basis, basis - self.basis[symbol]))
        total = 0
        for symbol, mark, final, basis, delta in proposed:
            self.basis[symbol] = 0 if final else basis
            if final:
                self.positions[symbol] = 0
                self._expired.add(symbol)
            total += delta
            self.cash_cents += delta
            self.events.append({"event": "expiry" if final else "clearing", "symbol": symbol,
                                "event_at": mark.event_at.isoformat(), "available_at": mark.available_at.isoformat(),
                                "decision_at": decision_at.isoformat(), "ticks": mark.settlement_ticks,
                                "variation_cents": delta, "position": self.positions[symbol],
                                "cash_cents": self.cash_cents})
        self.variation_cents += total
        self.previous_day, self.day = self.day, None
        self._dirty.clear()
        return total

    def reference_equity_cents(self, prices: Mapping[str, int]) -> int:
        pnl = self.cash_cents
        for symbol, q in self.positions.items():
            if q or self.basis[symbol]:
                if symbol not in prices or type(prices[symbol]) is not int:
                    raise ValueError("missing signed-tick revaluation price")
                pnl += q * prices[symbol] * self.registry[symbol].multiplier - self.basis[symbol]
        return pnl

    def audit_flat(self) -> None:
        if (self.day is not None or any(self.positions.values()) or any(self.basis.values())
                or self.cash_cents != self.variation_cents - self.fees_cents):
            raise ArithmeticError("cash, unsettled bases or terminal positions do not reconcile")
