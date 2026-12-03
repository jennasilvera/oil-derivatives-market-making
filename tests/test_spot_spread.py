"""Verify chronological cash hedge weights, signed magnitudes and inference units."""

from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np

from oilmm.spot_spread import SpreadRiskConfig, block_ci, evaluate_spread_risk, metrics, spread_risk

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CONFIG = ROOT / "configs/spot_spread.json"


class SpotSpreadTests(TestCase):
    def setUp(self):
        self.dates = [date(2020, 1, 1) + timedelta(days=i) for i in range(30)]
        wti = np.cumsum(np.tile([-3., 1., 4., -2., 0.], 6)) - 2.
        self.prices = np.column_stack((wti, 2. * wti + 7.))
        self.config = SpreadRiskConfig(self.dates[10], 3, 6, 2, 100, 61, self.dates[14], self.dates[17])

    def test_covariance_hedge_removes_exact_double_exposure(self):
        result = evaluate_spread_risk(self.dates, self.prices, self.config)
        self.assertEqual(result["fixed_hedge_ratio"], 2.)
        for name in ("fixed_training", "rolling_short", "rolling_long", "rolling_short_lagged"):
            self.assertAlmostEqual(result["policies"][name]["rmse_usd_per_barrel"], 0.)
        self.assertLess(min(r["wti_usd_per_barrel"] for r in result["intervals"]), 0.)

    def test_first_held_out_mark_cannot_change_its_assigned_ratio(self):
        baseline = evaluate_spread_risk(self.dates, self.prices, self.config)
        changed = self.prices.copy()
        changed[11] -= [18., 4.]
        stressed = evaluate_spread_risk(self.dates, changed, self.config)
        a, b = baseline["intervals"][0], stressed["intervals"][0]
        self.assertEqual(a["weights"], b["weights"])
        self.assertEqual(a["last_fit_mark_by_policy"]["rolling_short"], self.dates[10].isoformat())
        self.assertEqual(a["last_fit_mark_by_policy"]["rolling_short_lagged"], self.dates[9].isoformat())
        self.assertNotEqual(a["hedged_change_usd_per_barrel"], b["hedged_change_usd_per_barrel"])
        self.assertNotEqual(baseline["intervals"][1]["weights"]["rolling_short"],
                            stressed["intervals"][1]["weights"]["rolling_short"])

    def test_tail_fraction_and_constant_difference_intervals(self):
        values = np.asarray([-4., -2., *([0.] * 28)])
        self.assertAlmostEqual(metrics(values)["expected_shortfall_95_usd_per_barrel"], 5 / 1.5)
        self.assertEqual(block_ci(np.full(30, -2.), length=5, draws=100, seed=91), [-2., -2.])

    def test_frozen_holdout_and_stress_window(self):
        result = spread_risk(CONFIG, DATA / "eia_spot_2019_2022.csv", DATA / "eia_spot_manifest.json")
        self.assertEqual((result["matched_prices"], result["training_intervals"], result["held_out_intervals"]),
                         (990, 249, 740))
        comparison = result["rolling_minus_one_for_one"]
        self.assertEqual(comparison["stress_intervals"], 4)
        self.assertLess(comparison["mean_squared_change_difference"], 0.)
        self.assertGreater(comparison["without_stress_mean_difference"], 0.)
        self.assertAlmostEqual(result["policies"]["one_for_one"]["rmse_usd_per_barrel"],
                               result["spread_forecast"]["held_out_rmse_usd_per_barrel"]["persistence"])
        clash = next(row for row in result["intervals"] if row["end_date"] == "2020-04-20")
        self.assertEqual((clash["wti_usd_per_barrel"], clash["brent_usd_per_barrel"]), (-36.98, 17.36))

    def test_tampered_market_data_and_constant_history_are_rejected(self):
        with TemporaryDirectory() as temp:
            copy = Path(temp) / "spot.csv"
            copy.write_bytes((DATA / "eia_spot_2019_2022.csv").read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "hashes"):
                spread_risk(CONFIG, copy, DATA / "eia_spot_manifest.json")
        with self.assertRaisesRegex(ValueError, "regression input"):
            evaluate_spread_risk(self.dates, np.full(self.prices.shape, 50.), self.config)
