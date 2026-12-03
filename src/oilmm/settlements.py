"""Revalue hypothetical carried positions against published dated futures marks."""

import csv
from datetime import date
import json
from pathlib import Path

from .study import checksum

COLUMNS = ("trade_date", "may_wti_cents_per_bbl", "may_basis",
           "may_june_spread_cents_per_bbl", "spread_basis")


def settlement_check(path: Path, provenance: Path) -> dict:
    """Return exact price-change P&L without inferring trade or availability timestamps."""
    manifest = json.loads(provenance.read_text(encoding="utf-8"))
    for key in ("dataset_id", "publisher", "source_url", "contract", "availability"):
        if not isinstance(manifest[key], str) or not manifest[key].strip():
            raise ValueError(f"missing settlement provenance: {key}")
    multiplier = manifest["barrels_per_contract"]
    expiration = date.fromisoformat(manifest["may_last_trade_date"])
    publication = date.fromisoformat(manifest["publication_date"])
    if type(multiplier) is not int or multiplier <= 0 or publication < expiration:
        raise ValueError("invalid contract multiplier or source vintage")
    digest = checksum(path)
    if digest != manifest["file_sha256"]:
        raise ValueError("settlement marks checksum mismatch")

    rows = []
    prior_day = None
    previous_may = previous_spread = 0
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError("settlement marks CSV must use the canonical header")
        for row in reader:
            if None in row or any(item is None for item in row.values()):
                raise ValueError("incorrect settlement marks row width")
            day = date.fromisoformat(row["trade_date"])
            if day > expiration or prior_day is not None and day <= prior_day:
                raise ValueError("settlement dates must strictly increase through expiration")
            may = int(row["may_wti_cents_per_bbl"])
            spread = int(row["may_june_spread_cents_per_bbl"])
            may_basis = row["may_basis"]
            if ((day == expiration and may_basis != "expiry_settlement")
                    or (day < expiration and may_basis not in {"close", "settlement"})
                    or row["spread_basis"] not in {"close", "settlement"}):
                raise ValueError("unrecognized mark basis or expiry basis on the wrong date")
            rows.append({**row, "may_wti_cents_per_bbl": may, "may_june_spread_cents_per_bbl": spread,
                         "one_lot_may_pnl_cents": (may - previous_may) * multiplier if rows else None,
                         "one_lot_native_spread_pnl_cents": (spread - previous_spread) * multiplier if rows else None})
            prior_day, previous_may, previous_spread = day, may, spread
    if checksum(path) != digest:
        raise ValueError("settlement marks changed during the read")
    if len(rows) < 2 or prior_day != expiration:
        raise ValueError("settlement check needs at least two dates through expiry")
    return {
        "mark_classification": "A",
        "revaluation_classification": "E",
        "scope": "Hypothetical positions already held at the first mark, one long May and one long native May-minus-June spread, evaluated independently. Price changes only.",
        "provenance": manifest,
        "observations": rows,
        "one_lot_may_total_pnl_cents": (previous_may - rows[0]["may_wti_cents_per_bbl"]) * multiplier,
        "one_lot_native_spread_total_pnl_cents": (previous_spread - rows[0]["may_june_spread_cents_per_bbl"]) * multiplier,
    }
