"""Paired synthetic WTI/Brent sessions, dated clearing, and risk-aware policies."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from math import exp
from typing import Mapping

import numpy as np

from .curves import Contract, Mark
from .ledger import FuturesLedger, Trade

REGIMES = ("baseline", "front_collapse", "correlation_break", "liquidity_stress")
POLICIES = ("symmetric", "inventory", "factor", "cross_contract", "event")
START = date(2030, 1, 2)


@dataclass(frozen=True, slots=True)
class Settings:
    half_spread_ticks: int
    position_limit: int
    portfolio_limit: int
    fee_cents: int
    synthetic_margin_cents: int
    capital_cents: int

    def __post_init__(self) -> None:
        values = (self.half_spread_ticks, self.position_limit, self.portfolio_limit, self.fee_cents,
                  self.synthetic_margin_cents, self.capital_cents)
        if any(type(v) is not int or v < 0 for v in values) or (
            not 1 <= self.position_limit <= self.portfolio_limit or self.half_spread_ticks < 1
            or self.synthetic_margin_cents == 0 or self.capital_cents == 0
        ):
            raise ValueError("invalid trading, margin or inventory settings")


def registry(sessions: int) -> dict[str, Contract]:
    contracts = {}
    halt = datetime.combine(START + timedelta(days=sessions + 5), datetime.min.time(), timezone.utc)
    for name in ("WTI", "Brent"):
        for tenor in range(1, 4):
            month_number = halt.year * 12 + halt.month - 1 + tenor
            delivery = date(month_number // 12, month_number % 12 + 1, 1)
            contract = Contract(f"SIM-{name}-{delivery:%Y%m}", name, delivery, halt)
            contracts[contract.symbol] = contract
    return contracts


def futures_paths(seed: int, count: int, sessions: int, regime: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if regime not in REGIMES or min(count, sessions) <= 0:
        raise ValueError("unknown synthetic scenario or empty sample")
    rng = np.random.default_rng(seed)
    z = rng.normal(size=(count, sessions, 4))
    draws = rng.random((count, sessions, 6, 2))
    extra = rng.normal(size=(count, sessions, 6))
    common = np.ones(6)
    slope = np.tile([1., 0., -1.], 2)
    basis = np.repeat([1., -1.], 3)
    curvature = np.tile([1., -2., 1.], 2)
    changes = (22 * z[..., 0, None] * common + 10 * z[..., 1, None] * slope
               + 9 * z[..., 2, None] * basis + 3 * z[..., 3, None] * curvature + 4 * extra)
    middle = sessions // 2
    access = np.full(sessions, .9)
    if regime == "front_collapse":
        changes[:, middle, :] += [-11800, -550, -160, -230, -100, -50]
        changes[:, middle + 1, :] += [8700, 320, 100, 180, 80, 30]
        access[middle:middle+3] = .34
    elif regime == "correlation_break":
        changes[:, middle:, 3:] += -38 * z[:, middle:, 0, None]
    elif regime == "liquidity_stress":
        changes[:, middle:, :] *= 2.5
        access[middle:] = .26
    moves = np.rint(changes).astype(np.int64)
    paths = np.array([7400, 7360, 7330, 7810, 7760, 7680]) + np.cumsum(moves, axis=1)
    return paths, draws, access


def _risk_shifts(positions: list[int], policy: str, covariance: np.ndarray,
                 factor_cov: np.ndarray) -> np.ndarray:
    if policy == "symmetric":
        return np.zeros(6)
    if policy in {"inventory", "event"}:
        return 3. * np.asarray(positions)
    matrix = factor_cov if policy == "factor" else covariance
    scale = max(float(np.max(np.diag(matrix))), 1.)
    return 2.4 * (matrix @ positions) / scale


def simulate_path(
    values: np.ndarray, uniforms: np.ndarray, access: np.ndarray, contracts: Mapping[str, Contract],
    settings: Settings, covariance: np.ndarray, factor_cov: np.ndarray, policy: str,
    *, trace: bool = False,
) -> dict:
    if (policy not in POLICIES or values.ndim != 2 or values.shape != (len(access), len(contracts))
            or uniforms.shape != (*values.shape, 2) or len(access) < 3):
        raise ValueError("invalid synthetic path, execution draws or policy")
    book = FuturesLedger(contracts)
    symbols = list(contracts)
    prices = [int(value) for value in values[0]]
    peak = drawdown = fills = total_inventory = stress_closeouts = slippage = 0
    late_cost = 0
    daily_pnl = []
    for i, current in enumerate(values):
        day = START + timedelta(days=i)
        trade_at = datetime(day.year, day.month, day.day, 16, tzinfo=timezone.utc)
        publish_at = trade_at + timedelta(hours=4, minutes=10)
        close_ticks = [int(x) for x in current]
        book.open(day)
        current_positions = list(book.positions.values())
        risk = sum(map(abs, current_positions))
        budget = min(settings.portfolio_limit, max(0, (settings.capital_cents + book.cash_cents)
                                                       // settings.synthetic_margin_cents))
        final = i == len(values) - 1
        if risk > budget or final:
            for index, (symbol, qty) in enumerate(zip(symbols, current_positions, strict=True)):
                if qty:
                    crossing = 5 if access[i] > .5 else 16
                    px = close_ticks[index] - crossing if qty > 0 else close_ticks[index] + crossing
                    book.trade(Trade(f"{i}-x-{index}", symbol, trade_at, -qty, px,
                                     abs(qty) * settings.fee_cents), limit=settings.position_limit)
                    late_cost += abs(qty) * crossing * contracts[symbol].multiplier
            if not final and risk > budget:
                stress_closeouts += 1
        elif i:
            # The decision references the previous published settlement and opening inventory.
            shifts = _risk_shifts(current_positions, policy, covariance, factor_cov)
            # Scheduled time is known in advance. Event values remain latent to quote placement.
            widening = 9 if policy == "event" and i in (len(values) // 2, len(values) // 2 + 1) else 0
            for j, symbol in enumerate(symbols):
                mid = prices[j] - shifts[j]
                for k, side in enumerate((1, -1)):
                    pos = book.positions[symbol]
                    spread = settings.half_spread_ticks + widening
                    px = int(np.floor(mid - spread) if side == 1 else np.ceil(mid + spread))
                    distance = side * (close_ticks[j] - px)
                    probability = min(.75, .36 * access[i] * exp(-.017 * max(-25, distance)))
                    if uniforms[i, j, k] >= probability or abs(pos + side) > settings.position_limit:
                        continue
                    new_gross = sum(map(abs, book.positions.values())) - abs(pos) + abs(pos + side)
                    if new_gross > budget:
                        continue
                    book.trade(Trade(f"{i}-{j}-{k}", symbol, trade_at, side, px, settings.fee_cents),
                               limit=settings.position_limit)
                    slippage += side * (close_ticks[j] - px) * contracts[symbol].multiplier
                    fills += 1
        gross = sum(map(abs, book.positions.values()))
        if gross > min(settings.portfolio_limit, budget):
            raise ArithmeticError("filled position exceeded causal margin policy")
        total_inventory += gross
        marks = {s: Mark(s, publish_at - timedelta(minutes=10), publish_at, p)
                 for s, p in zip(symbols, close_ticks, strict=True)}
        book.clear(publish_at, marks)
        daily_pnl.append(book.cash_cents)
        peak = max(peak, book.cash_cents)
        drawdown = max(drawdown, peak - book.cash_cents)
        prices = close_ticks
    book.audit_flat()
    result = {"pnl_cents": book.cash_cents, "variation_cents": book.variation_cents, "fees_cents": book.fees_cents,
              "max_drawdown_cents": drawdown, "fills": fills, "mean_gross_inventory": total_inventory / len(values),
              "trade_to_mark_cents": slippage, "terminal_or_margin_cross_cost_cents": late_cost,
              "margin_closeouts": stress_closeouts, "minimum_ticks": int(values.min())}
    if trace:
        result["trace"] = book.events
        result["daily_cash_cents"] = daily_pnl
    return result
