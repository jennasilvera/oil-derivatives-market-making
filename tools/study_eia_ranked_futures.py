"""Study publicly viewable EIA-ranked NYMEX marks from four local HTML downloads."""

import argparse
import calendar
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re

import numpy as np

from oilmm.curve_study import reconstruction_study
from oilmm.settlements import settlement_check


SOURCE_URLS = [f"https://www.eia.gov/dnav/pet/hist/RCLC{rank}D.htm" for rank in range(1, 5)]
MONTHS = {name: number for number, name in enumerate(calendar.month_abbr) if number}
WEEK_START = re.compile(r"^(\d{4}) ([A-Z][a-z]{2})-\s*(\d{1,2}) to ")


class EiaHistoryTable(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.marks: dict[date, int] = {}
        self._row: list[tuple[str, str]] | None = None
        self._column = ""
        self._content: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._column = dict(attrs).get("class", "")
            self._content = []

    def handle_data(self, data):
        if self._column:
            self._content.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._row is not None:
            self._row.append((self._column, " ".join("".join(self._content).split())))
            self._column = ""
        elif tag == "tr" and self._row is not None:
            self._take_week(self._row)
            self._row = None

    def _take_week(self, cells):
        if not cells or cells[0][0] != "B6":
            return
        match = WEEK_START.match(cells[0][1])
        if not match:
            return
        year, month, day = match.groups()
        monday = date(int(year), MONTHS[month], int(day))
        if monday.weekday() != 0 or len(cells) != 6 or any(css != "B3" for css, _ in cells[1:]):
            raise ValueError(f"unexpected EIA table layout at {monday}")
        for offset, (_, text) in enumerate(cells[1:]):
            if not text:
                continue
            session = monday + timedelta(days=offset)
            ticks = Decimal(text) * 100
            if not ticks.is_finite() or ticks != ticks.to_integral_value() or session in self.marks:
                raise ValueError(f"invalid or duplicate mark at {session}")
            self.marks[session] = int(ticks)


def check_cftc_anchors(ranks: list[dict], cftc_file: Path, cftc_provenance: Path) -> dict:
    receipt = settlement_check(cftc_file, cftc_provenance)
    observations = receipt["observations"]
    if len(observations) != 3:
        raise ValueError("expected three CFTC cross-check dates")
    for record in observations:
        day = date.fromisoformat(record["trade_date"])
        front, second = (rank[day] for rank in ranks[:2])
        if front != record["may_wti_cents_per_bbl"]:
            raise ValueError(f"EIA and CFTC outright facts diverge at {day}")
        if front - second != record["may_june_spread_cents_per_bbl"]:
            raise ValueError(f"EIA and CFTC spread facts diverge at {day}")
    return {"matched_dates": len(observations), "series": ["May 2020 outright", "May minus June 2020 spread"],
            "source_sha256": receipt["provenance"]["file_sha256"]}


def study(source_directory: Path, cftc_file: Path, cftc_provenance: Path) -> dict:
    sources, ranks = [], []
    for i, url in enumerate(SOURCE_URLS, 1):
        contents = (source_directory / f"rank-{i}.html").read_bytes()
        parser = EiaHistoryTable()
        parser.feed(contents.decode("latin-1"))
        parser.close()
        ranks.append(parser.marks)
        if not parser.marks:
            raise ValueError(f"no EIA marks in rank {i}")
        sources.append({"rank": i, "url": url, "raw_sha256": sha256(contents).hexdigest(),
                        "last_available_date": max(parser.marks).isoformat()})
    anchors = check_cftc_anchors(ranks, cftc_file, cftc_provenance)
    start, end = date(2015, 1, 1), date(2024, 4, 5)
    coverage = {day for data in ranks for day in data if start <= day <= end}
    complete = sorted(set.intersection(*(set(data) for data in ranks)) & coverage)
    # In the first half of the month the EIA front is still the next calendar delivery.
    # The final rule window is intentionally left outside this snapshot analysis.
    selected = [day for day in complete if day.day <= 14]
    panel = np.array([[data[day] for data in ranks] for day in selected], dtype=np.int64)
    return {
        "classification": "A",
        "provenance": {
            "provider": "US Energy Information Administration",
            "original_source": "NYMEX daily closing marks",
            "sources": sources,
            "license_scope": "Internal exploratory study. Confirm NYMEX reuse permission before redistributing input rows or derived results.",
            "date_semantics": "Current-vintage daily close tables. Receipt and revision history are unverified.",
            "contract_alignment": "For days 1–14 the four marks are next-month delivery and its three successors. Other dates are excluded from the panel.",
        },
        "cftc_cross_check": anchors,
        "coverage": {"all_dates": len(coverage), "with_all_four_marks": len(complete),
                     "first_half_days_included": len(selected)},
        "reconstruction": reconstruction_study(selected, panel, train_through=date(2018, 12, 31)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-directory", type=Path, required=True)
    parser.add_argument("--cftc-file", type=Path, default=Path("data/cftc_may_wti_2020.csv"))
    parser.add_argument("--cftc-provenance", type=Path, default=Path("data/cftc_may_wti_manifest.json"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = study(args.source_directory, args.cftc_file, args.cftc_provenance)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
