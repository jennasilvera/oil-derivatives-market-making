"""Normalize archival EIA Table 4 files against the releases listed in the official index."""

import argparse
import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from html import unescape
import io
import json
from pathlib import Path
import re

ARCHIVE = "https://www.eia.gov/petroleum/supply/weekly/archive/"
PATH = re.compile(
    r'href="(/petroleum/supply/weekly/archive/(?:2021|2022)/(\d{4}_\d{2}_\d{2})(_data)?'
    r'/wpsr_\2\3?\.php)"[^>]*>\s*(\d{1,2})\s*</a>',
)
OUTAGE_PATH = "2022_06_17_data"
OUTAGE_DATE = date(2022, 6, 29)
COLUMNS = (
    "release_date", "week_ending", "previous_week_ending", "stock_thousand_barrels",
    "previous_stock_thousand_barrels", "archive_page", "table_url", "table_sha256",
)


def barrels_milli(value: str) -> int:
    amount = Decimal(value.replace(",", "")) * 1000
    if amount != amount.to_integral_value():
        raise ValueError("Table 4 stock has sub-thousand-barrel precision")
    return int(amount)


def normalize(index: Path, tables: Path) -> tuple[list[dict], str]:
    index_bytes = index.read_bytes()
    links = PATH.findall(unescape(index_bytes.decode("utf-8")))
    if len(links) != 104 or len({link[0] for link in links}) != 104:
        raise ValueError("expected 104 distinct archival report links for 2021–2022")
    records = []
    for path, stem, extension, listed_day in links:
        folder = stem + extension
        if extension and folder != OUTAGE_PATH:
            raise ValueError(f"unreviewed archive exception: {folder}")
        published = OUTAGE_DATE if extension else date.fromisoformat(stem.replace("_", "-"))
        if published.day != int(listed_day):
            raise ValueError(f"archive path and index day disagree: {path}")
        raw = (tables / f"{folder}.csv").read_bytes()
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
        header = next(reader)
        row, = (row for row in reader if row and row[0].strip() == "Commercial (Excluding SPR)")
        week, previous = (datetime.strptime(value, "%m/%d/%y").date() for value in header[1:3])
        if not week < published or week - previous != timedelta(days=7):
            raise ValueError(f"invalid report dates in {folder}")
        stock, prior = map(barrels_milli, row[1:3])
        published_diff = barrels_milli(row[3])
        if min(stock, prior) <= 0 or abs(stock - prior - published_diff) > 1:
            raise ValueError(f"invalid inventory levels or difference in {folder}")
        records.append(dict(zip(COLUMNS, (
            published.isoformat(), week.isoformat(), previous.isoformat(), stock, prior,
            "https://www.eia.gov" + path,
            "https://www.eia.gov" + path.rsplit("/", 1)[0] + "/csv/table4.csv",
            sha256(raw).hexdigest(),
        ), strict=True)))
    records.sort(key=lambda x: (x["release_date"], x["week_ending"]))
    weeks = [date.fromisoformat(r["week_ending"]) for r in records]
    if any(later - earlier != timedelta(days=7) for earlier, later in zip(weeks, weeks[1:])):
        raise ValueError("weekly archive dates are incomplete or misordered")
    return records, sha256(index_bytes).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--tables", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--retrieved-on", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    rows, index_sha = normalize(args.index, args.tables)
    with args.out.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    manifest = {
        "evidence": "A",
        "provider": "U.S. Energy Information Administration",
        "dataset": "Weekly Petroleum Status Report, Table 4, Commercial (Excluding SPR)",
        "source": ARCHIVE,
        "rights_reference": "https://www.eia.gov/about/copyrights_reuse.php",
        "records": len(rows),
        "first_release": rows[0]["release_date"],
        "last_release": rows[-1]["release_date"],
        "retrieved_on_eastern": args.retrieved_on.isoformat(),
        "file_sha256": sha256(args.out.read_bytes()).hexdigest(),
        "index_sha256": index_sha,
        "published_time_precision": "America/New_York calendar date; intraday receipt unknown",
        "availability_policy": "Conservative upper bound is midnight New York immediately following the release date.",
        "outage_notice": "https://www.eia.gov/pressroom/releases/press506.php",
        "stock_units": "thousand barrels; calculated changes use both levels as printed in the same archived table",
    }
    args.out.with_suffix(".json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
