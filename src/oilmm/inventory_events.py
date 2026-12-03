"""Date-window research around archived EIA commercial crude inventory releases."""

import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import numpy as np

from .analytics import close_spot
from .study import checksum

NEW_YORK = ZoneInfo("America/New_York")
SEED = 20261202
DRAWS = 8000
MEASURES = ("wti", "brent", "brent_minus_wti")
WINDOWS = {
    "prior": (-2, -1, 1),
    "prior_two_days": (-3, -1, 2),
    "release_date": (-1, 0, 1),
    "after_release_date": (1, 2, 1),
    "spanning_release": (-1, 1, 2),
}
COLUMNS = [
    "release_date", "week_ending", "previous_week_ending", "stock_thousand_barrels",
    "previous_stock_thousand_barrels", "archive_page", "table_url", "table_sha256",
]


@dataclass(frozen=True, slots=True)
class Release:
    week: date
    stock: int
    previous_stock: int


def read_releases(path: Path, manifest: Path) -> tuple[dict[date, list[Release]], dict]:
    provenance = json.loads(manifest.read_text(encoding="utf-8"))
    digest = checksum(path)
    if provenance["evidence"] != "A" or provenance["file_sha256"] != digest:
        raise ValueError("inventory file evidence or checksum mismatch")
    days: dict[date, list[Release]] = {}
    last_week = last_day = None
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != COLUMNS:
            raise ValueError("invalid inventory release schema")
        for row in reader:
            if None in row or any(field is None for field in row.values()):
                raise ValueError("incorrect inventory release row width")
            day = date.fromisoformat(row["release_date"])
            week = date.fromisoformat(row["week_ending"])
            previous_week = date.fromisoformat(row["previous_week_ending"])
            stock, prior = int(row["stock_thousand_barrels"]), int(row["previous_stock_thousand_barrels"])
            if (week >= day or week - previous_week != timedelta(days=7) or min(stock, prior) <= 0
                    or last_week is not None and (week <= last_week or day < last_day)):
                raise ValueError("invalid release dates, stock levels or row order")
            for key in ("archive_page", "table_url"):
                if not row[key].startswith("https://www.eia.gov/petroleum/supply/weekly/archive/"):
                    raise ValueError("unrecognized inventory archive provenance")
            if not re.fullmatch(r"[0-9a-f]{64}", row["table_sha256"]):
                raise ValueError("invalid archival table SHA-256")
            days.setdefault(day, []).append(Release(week, stock, prior))
            last_week, last_day = week, day
    if (not days or sum(map(len, days.values())) != provenance["records"]
            or min(days).isoformat() != provenance["first_release"]
            or max(days).isoformat() != provenance["last_release"] or checksum(path) != digest):
        raise ValueError("inventory release coverage or checksum mismatch")
    return days, provenance


def latest_safe_availability(day: date) -> str:
    local = datetime.combine(day + timedelta(days=1), time.min, tzinfo=NEW_YORK)
    return local.astimezone(timezone.utc).isoformat()


def event_windows(releases: dict[date, list[Release]], spot_days: list[date], spots: np.ndarray) -> list[dict]:
    index = {day: offset for offset, day in enumerate(spot_days)}
    series = np.column_stack((spots, spots[:, 1] - spots[:, 0]))
    events = []
    for day, reports in sorted(releases.items()):
        position = index.get(day)
        windows = {}
        if position is not None and 2 <= position <= len(spot_days) - 3:
            for name, (start_offset, end_offset, span) in WINDOWS.items():
                start, end = position + start_offset, position + end_offset
                if start < 0 or (spot_days[end] - spot_days[start]).days != span:
                    continue
                changes = ((series[end] - series[start]) / span).tolist()
                windows[name] = {
                    "from_date": spot_days[start].isoformat(),
                    "to_date": spot_days[end].isoformat(),
                    "usd_per_barrel_per_calendar_day": dict(zip(MEASURES, changes, strict=True)),
                }
        events.append({
            "release_date_eastern": day.isoformat(),
            "available_by_utc": latest_safe_availability(day),
            "table_count": len(reports),
            "report_weeks": [report.week.isoformat() for report in reports],
            "single_report_change_thousand_barrels": reports[0].stock - reports[0].previous_stock
            if len(reports) == 1 else None,
            "windows": windows,
        })
    return events


def block_interval(values: np.ndarray, block_size: int) -> list[float] | None:
    if len(values) < block_size * 2:
        return None
    starts = np.random.default_rng(SEED).integers(
        0, len(values), size=(DRAWS, (len(values) + block_size - 1) // block_size)
    )
    indices = ((starts[:, :, None] + np.arange(block_size)) % len(values)).reshape(DRAWS, -1)
    sampled = values[indices[:, :len(values)]].mean(axis=1)
    return np.quantile(sampled, [.025, .975]).tolist()


def matched_comparison(
    events: list[dict], window: str, measure: str, block_sizes=(4,), *, baseline="prior"
) -> dict:
    matched = [event["windows"] for event in events if {baseline, window} <= event["windows"].keys()]
    absolute_moves = np.asarray([
        [abs(row[key]["usd_per_barrel_per_calendar_day"][measure]) for key in (baseline, window)]
        for row in matched
    ]).reshape(-1, 2)
    differences = absolute_moves[:, 1] - absolute_moves[:, 0]
    return {
        "matched_releases": len(matched),
        "baseline_window": baseline,
        "prior_mean_absolute_change": float(absolute_moves[:, 0].mean()) if matched else None,
        "window_mean_absolute_change": float(absolute_moves[:, 1].mean()) if matched else None,
        "paired_mean_difference": float(differences.mean()) if matched else None,
        "ci95_by_block_length": {str(length): block_interval(differences, length) for length in block_sizes},
    }


def inventory_study(releases: Path, manifest: Path, spot: Path, spot_manifest: Path) -> dict:
    reports, inventory_provenance = read_releases(releases, manifest)
    dates, prices, spot_provenance = close_spot(spot, spot_manifest)
    events = event_windows(reports, dates, prices)
    primary = matched_comparison(events, "release_date", "wti", (2, 4, 8))
    if primary["matched_releases"] < 16:
        raise ValueError("need at least 16 release-date pairs for the frozen block sensitivity design")
    comparisons = {
        window: {
            measure: matched_comparison(events, window, measure)
            for measure in MEASURES
        }
        for window in WINDOWS if window not in {"prior", "prior_two_days"}
    }
    signed_groups: dict[str, list[float]] = {"draw": [], "flat": [], "build": []}
    for event in events:
        change = event["single_report_change_thousand_barrels"]
        if change is not None and "release_date" in event["windows"]:
            group = "draw" if change < 0 else "build" if change > 0 else "flat"
            signed_groups[group].append(event["windows"]["release_date"]["usd_per_barrel_per_calendar_day"]["wti"])
    return {
        "classification": "A",
        "inventory_provenance": inventory_provenance,
        "spot_provenance": spot_provenance,
        "table_vintages": sum(map(len, reports.values())),
        "distinct_release_dates": len(events),
        "multi_report_dates": [event["release_date_eastern"] for event in events if event["table_count"] > 1],
        "mean_change_units": "USD per barrel per calendar day",
        "primary_comparison": primary,
        "all_comparisons": comparisons,
        "equal_duration_spanning_sensitivity": {
            measure: matched_comparison(events, "spanning_release", measure, baseline="prior_two_days")
            for measure in MEASURES
        },
        "release_date_wti_by_reported_inventory_change": {
            name: {"n": len(values), "mean_signed_change": float(np.mean(values)) if values else None}
            for name, values in signed_groups.items()
        },
        "bootstrap": {"seed": SEED, "draws": DRAWS, "method": "paired circular moving block"},
        "events": events,
    }
