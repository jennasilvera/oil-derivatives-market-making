"""Replay oil clearing via prior mark carry plus fill-to-settlement cash flows."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal
from hashlib import sha256
import json
from math import ceil, isclose
from pathlib import Path
from statistics import mean


def check(condition: bool, detail: str) -> None:
    if not condition:
        raise ArithmeticError(detail)


def load(path: Path):
    return json.loads(path.read_text())


def check_manifest(root: Path) -> dict:
    manifest = load(root / "manifest.json")
    check(manifest["status"] == "completed", "run did not complete")
    for name, digest in manifest["artifacts"].items():
        check(Path(name).name == name and sha256((root / name).read_bytes()).hexdigest() == digest,
              f"corrupt artifact: {name}")
    return manifest


def verify_trace(path: Path, contracts: dict, config: dict) -> dict:
    data = load(path)
    positions = dict.fromkeys(contracts, 0)
    day_open_inventory = positions.copy()
    prior_mark = {}
    trades = defaultdict(list)
    cleared = set()
    trade_ids = set()
    day = None
    cash = 0
    daily_cash = {}
    maximum = 0
    previous_instant = ""
    for row in data["events"]:
        kind, symbol = row["event"], row["symbol"]
        multiplier = contracts[symbol]["multiplier"]
        instant = row["at"] if kind == "trade" else row["decision_at"]
        check(instant >= previous_instant, "event chronology reversed")
        previous_instant = instant
        this_day = instant[:10]
        if this_day != day:
            check(not trades, "execution flow not cleared before next date")
            day = this_day
            day_open_inventory = positions.copy()
            cleared = set()
        if kind == "trade":
            check(row["trade_id"] not in trade_ids and instant < contracts[symbol]["last_trade_at"]
                  and symbol not in cleared, "duplicate trade or trading past cutoffs")
            trade_ids.add(row["trade_id"])
            positions[symbol] += row["quantity"]
            check(abs(positions[symbol]) <= config["position_limit"], "per-contract limit breach")
            maximum = max(maximum, sum(map(abs, positions.values())))
            trades[symbol].append((row["quantity"], row["ticks"]))
            cash -= row["fee_cents"]
        else:
            check(row["available_at"] <= instant and symbol not in cleared, "mark used too early or twice")
            fix = row["ticks"]
            carried = day_open_inventory[symbol] * (fix - prior_mark.get(symbol, fix))
            earned = sum(q * (fix - fill) for q, fill in trades.pop(symbol, []))
            variation = multiplier * (carried + earned)
            check(variation == row["variation_cents"], "independent variation margin disagrees")
            cash += variation
            prior_mark[symbol] = fix
            if kind == "expiry":
                positions[symbol] = 0
            cleared.add(symbol)
        check(cash == row["cash_cents"] and positions[symbol] == row["position"], "cash or positions mismatch")
        daily_cash[day] = cash
    check(not any(positions.values()) and not trades, "trace does not terminate flat and cleared")
    check(maximum <= config["portfolio_limit"], "portfolio limit breach")
    check(cash == data["daily_cash_cents"][-1], "trace P&L mismatch")
    return {"final_cash_cents": cash, "orders": len(trade_ids), "peak_inventory": maximum,
            "minimum_price_ticks": min(min(series) for series in data["prices_ticks"])}


def audit(root: Path, repeat: Path) -> dict:
    a, b = (check_manifest(path) for path in (root, repeat))
    check(a["commit"] == b["commit"] and a["artifacts"] == b["artifacts"],
          "deterministic evidence differs between runs")
    config = load(root / "config.json")
    contracts = {row["symbol"]: row for row in load(root / "contracts.json")}
    groups = defaultdict(list)
    traced = {}
    count = 0
    with (root / "synthetic_paths.csv").open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            key = (row["regime"], row["policy"])
            realized, fees, cash = (int(row[col]) for col in ("variation_cents", "fees_cents", "pnl_cents"))
            check(cash == realized - fees, "row has unreconciled variation or fees")
            groups[key].append(cash)
            count += 1
            if row["path"] == "0" and row["policy"] in {"factor", "symmetric"}:
                trace = verify_trace(root / f"trace-{key[0]}-{key[1]}.json", contracts, config)
                check(trace["final_cash_cents"] == cash, "trace and path records disagree")
                traced["/".join(key)] = trace
    summary = load(root / "synthetic_summary.json")
    check(count == summary["total_sessions"] and len(groups) == len(summary["cells"]), "cell counts disagree")
    scores = {}
    for cell in summary["cells"]:
        key = cell["regime"], cell["policy"]
        pnl = sorted(groups[key])
        tail_count = ceil(len(pnl) * Decimal("0.05"))
        score = -mean(pnl[:tail_count]) / 100
        check(isclose(score, cell["es95_loss_usd"], rel_tol=0, abs_tol=1e-9)
              and isclose(mean(pnl) / 100, cell["mean_pnl_usd"], rel_tol=0, abs_tol=1e-9),
              "summary statistics disagree")
        scores[key] = score
    primary = scores["baseline", "factor"] - scores["baseline", "symmetric"]
    check(isclose(primary, summary["primary"]["factor_minus_symmetric_es_usd"], abs_tol=1e-9),
          "primary effect not independently recovered")
    return {"synthetic_sessions_reconciled": count, "traces": traced,
            "deterministic_artifacts_matched": len(a["artifacts"]), "recomputed_primary_es_usd": primary}


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("run", type=Path)
    cli.add_argument("repeat", type=Path)
    args = cli.parse_args()
    print(json.dumps(audit(args.run, args.repeat), sort_keys=True, indent=2))
