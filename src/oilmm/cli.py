"""Workflows for controlled research and licensed crude-oil curve imports."""

import argparse
from dataclasses import asdict
from datetime import timedelta
import json
import logging
from pathlib import Path

from .benchmark import benchmark
from .curves import as_of_curve, read_dated_inputs, utc
from .inventory_events import inventory_study
from .roll_study import roll_study
from .settlements import settlement_check
from .spot_spread import spread_risk
from .study import checksum, render_json, run, verify


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="oilmm")
    commands = parser.add_subparsers(dest="action", required=True)
    study = commands.add_parser("reference")
    for name in ("config", "spot", "spot-manifest", "out"):
        study.add_argument("--" + name, type=Path, required=True)
    commands.add_parser("benchmark")
    check = commands.add_parser("verify")
    check.add_argument("run", type=Path)
    curve = commands.add_parser("curve")
    for name in ("contracts", "marks", "provenance", "out"):
        curve.add_argument("--" + name, type=Path, required=True)
    curve.add_argument("--as-of", required=True)
    curve.add_argument("--benchmark", choices=("WTI", "Brent"), required=True)
    curve.add_argument("--max-age-hours", type=float, default=24.)
    settlement = commands.add_parser("settlement-check")
    for name in ("marks", "provenance", "out"):
        settlement.add_argument("--" + name, type=Path, required=True)
    inventory = commands.add_parser("inventory-events")
    for name in ("releases", "release-manifest", "spot", "spot-manifest", "out"):
        inventory.add_argument("--" + name, type=Path, required=True)
    roll = commands.add_parser("roll-study")
    roll.add_argument("--config", type=Path, required=True)
    roll.add_argument("--out", type=Path, required=True)
    spread = commands.add_parser("spread-risk")
    for name in ("config", "spot", "spot-manifest", "out"):
        spread.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        if args.action == "reference":
            receipt = run(args.config, args.spot, args.spot_manifest, args.out)
            print(json.dumps({"status": receipt["status"], "synthetic_sessions": receipt["synthetic_sessions"]}))
        elif args.action == "benchmark":
            print(json.dumps(benchmark(), sort_keys=True, indent=2))
        elif args.action == "verify":
            receipt = verify(args.run)
            print(json.dumps({"status": receipt["status"], "verified": len(receipt["artifacts"])}))
        elif args.action == "spread-risk":
            receipt = spread_risk(args.config, args.spot, args.spot_manifest)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(receipt, sort_keys=True, indent=2, allow_nan=False) + "\n")
        elif args.action == "roll-study":
            receipt = roll_study(args.config)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(receipt, sort_keys=True, indent=2, allow_nan=False) + "\n")
        elif args.action == "inventory-events":
            receipt = inventory_study(args.releases, args.release_manifest, args.spot, args.spot_manifest)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(receipt, sort_keys=True, indent=2, allow_nan=False) + "\n")
        elif args.action == "settlement-check":
            receipt = settlement_check(args.marks, args.provenance)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(receipt, sort_keys=True, indent=2, allow_nan=False) + "\n")
        else:
            manifest = json.loads(args.provenance.read_text())
            required = ("provider", "original_source", "dataset_id", "rights_reference", "vintage", "acquired_at")
            if any(not isinstance(manifest.get(key), str) or not manifest[key].strip() for key in required):
                raise ValueError("private import requires complete feed provenance")
            utc(manifest["acquired_at"])
            if (manifest["contracts_sha256"] != checksum(args.contracts)
                    or manifest["marks_sha256"] != checksum(args.marks)):
                raise ValueError("private feed hash mismatch")
            registry, marks = read_dated_inputs(args.contracts, args.marks)
            rows = as_of_curve(registry, marks, benchmark=args.benchmark, as_of=utc(args.as_of),
                               max_age=timedelta(hours=args.max_age_hours))
            if not rows:
                raise ValueError("no live eligible marks at the requested time")
            if args.out.exists():
                raise FileExistsError("output already exists")
            render_json(args.out, {"benchmark": args.benchmark, "as_of": args.as_of,
                       "provenance": manifest, "curve": [
                           {**asdict(c), **asdict(m), "delivery_month": c.delivery_month.isoformat(),
                            "last_trade_at": c.last_trade_at.isoformat(), "event_at": m.event_at.isoformat(),
                            "available_at": m.available_at.isoformat()}
                           for c, m in rows]})
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as error:
        logging.error("%s", error)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
