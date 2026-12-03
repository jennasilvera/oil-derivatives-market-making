"""Normalize EIA weekly display rows into exact daily observations."""

import argparse
import csv
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path

URLS = {
    "WTI": "https://www.eia.gov/dnav/pet/hist/RWTCd.htm",
    "Brent": "https://www.eia.gov/dnav/pet/hist/RBRTED.htm",
}


def normalize(capture: Path, destination: Path) -> None:
    payload = json.loads(capture.read_text())
    first, last = date(2019, 1, 1), date(2022, 12, 31)
    rows = {}
    for benchmark in URLS:
        weeks = set()
        for record in payload[benchmark]:
            monday = datetime.strptime(f"{record['year']} {record['month']} {record['day']}", "%Y %b %d").date()
            if monday.weekday() != 0 or monday in weeks or len(record["values"]) != 5:
                raise ValueError("invalid EIA table week")
            weeks.add(monday)
            for i, value in enumerate(record["values"]):
                day = monday + timedelta(days=i)
                if first <= day <= last and value:
                    rows[day, benchmark] = (day.isoformat(), benchmark, value, record["line"])
        required = {date(2018, 12, 31) + timedelta(days=7*i) for i in range(209)}
        if not required <= weeks:
            raise ValueError(f"missing captured {benchmark} weeks: {sorted(required - weeks)}")
    output = destination / "eia_spot_2019_2022.csv"
    with output.open("x", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("observation_date", "benchmark", "usd_per_barrel", "source_line"))
        writer.writerows(value for _, value in sorted(rows.items()))
    manifest = {
        "evidence": "A", "provider": "U.S. Energy Information Administration",
        "dataset_ids": {"WTI": "RWTC", "Brent": "RBRTE"}, "sources": URLS,
        "rights_reference": "https://www.eia.gov/about/copyrights_reuse.php",
        "acquired_on": "2026-12-02 America/New_York",
        "records": len(rows), "time_semantics": "observation dates from current-vintage tables",
        "transformation": "weekly display cells mapped to Monday–Friday; blanks omitted; decimals copied",
        "file_sha256": sha256(output.read_bytes()).hexdigest(),
        "capture_sha256": sha256(capture.read_bytes()).hexdigest(),
    }
    (destination / "eia_spot_manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("capture", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    normalize(args.capture, args.destination)
