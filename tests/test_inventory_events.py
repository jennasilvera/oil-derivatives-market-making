"""Protect inventory event vintages, signed cash units and chronological eligibility."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np

from oilmm.inventory_events import Release, event_windows, inventory_study, latest_safe_availability, read_releases

DATA = Path(__file__).resolve().parents[1] / "data"
RELEASES = DATA / "eia_inventory_releases_2021_2022.csv"
PROVENANCE = RELEASES.with_suffix(".json")


class InventoryTests(TestCase):
    def test_archival_outage_cannot_double_count_the_market_event(self):
        days, meta = read_releases(RELEASES, PROVENANCE)
        self.assertEqual((len(days), meta["records"]), (103, 104))
        outage = days[date(2022, 6, 29)]
        self.assertEqual([item.week for item in outage], [date(2022, 6, 17), date(2022, 6, 24)])
        self.assertNotIn(date(2022, 6, 23), days)

    def test_no_intraday_receipt_and_new_york_daylight_time(self):
        self.assertEqual(latest_safe_availability(date(2022, 1, 5)), "2022-01-06T05:00:00+00:00")
        self.assertEqual(latest_safe_availability(date(2022, 6, 29)), "2022-06-30T04:00:00+00:00")

    def test_calendar_gaps_prevent_mislabeling_daily_price_changes(self):
        dates = [date(2022, 1, day) for day in (10, 11, 12, 14, 17, 18)]
        event = date(2022, 1, 14)
        prices = np.asarray([[-2., 1.], [-4., 1.], [-3., 2.], [3., 1.], [2., 3.], [1., 4.]])
        windows = event_windows({event: [Release(date(2022, 1, 7), 100, 102)]}, dates, prices)[0]["windows"]
        self.assertEqual(set(windows), {"prior", "prior_two_days", "after_release_date"})
        self.assertEqual(windows["prior"]["usd_per_barrel_per_calendar_day"]["wti"], 1.)
        self.assertEqual(windows["prior_two_days"]["usd_per_barrel_per_calendar_day"]["wti"], -.5)
        self.assertEqual(windows["after_release_date"]["usd_per_barrel_per_calendar_day"]["brent_minus_wti"], 2.)

    def test_primary_and_outage_precisely_reproduce(self):
        report = inventory_study(RELEASES, PROVENANCE, DATA / "eia_spot_2019_2022.csv", DATA / "eia_spot_manifest.json")
        primary = report["primary_comparison"]
        self.assertEqual(report["classification"], "A")
        self.assertEqual(primary["matched_releases"], 93)
        self.assertAlmostEqual(primary["paired_mean_difference"], 14.25 / 93)
        self.assertLess(primary["ci95_by_block_length"]["4"][0], 0.)
        self.assertGreater(primary["ci95_by_block_length"]["4"][1], 0.)
        self.assertEqual(report["multi_report_dates"], ["2022-06-29"])
        double_release = next(i for i in report["events"] if i["table_count"] == 2)
        self.assertIsNone(double_release["single_report_change_thousand_barrels"])

    def test_modified_input_rejected(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "inventory.csv"
            path.write_bytes(RELEASES.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "checksum"):
                read_releases(path, PROVENANCE)
