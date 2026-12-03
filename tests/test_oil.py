from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from oilmm.analytics import close_spot, factors, spot_analysis, variance_forecasts
from oilmm.curves import Contract, Mark, as_of_curve, calendar_spread_ticks, linear_curve_point, rolled_series
from oilmm.execution import Settings, futures_paths, registry, simulate_path
from oilmm.ledger import FuturesLedger, Trade
from oilmm.study import run, verify
from oilmm.valuation import delta, implied, price

ROOT = Path(__file__).resolve().parents[1]
ASOF = datetime(2030, 1, 3, 21, tzinfo=timezone.utc)


class CurvesTests(unittest.TestCase):
    def test_curve_time_and_negative_spread(self):
        front = Contract("A", "WTI", date(2030, 3, 1), ASOF + timedelta(days=10))
        back = Contract("B", "WTI", date(2030, 4, 1), ASOF + timedelta(days=20))
        now = ASOF - timedelta(minutes=5)
        marks = [Mark("A", now, ASOF, -1200), Mark("B", now, ASOF, 550),
                 Mark("A", ASOF, ASOF + timedelta(seconds=1), 5000)]
        curve = as_of_curve({"B": back, "A": front}, marks, benchmark="WTI", as_of=ASOF,
                            max_age=timedelta(minutes=10))
        self.assertEqual([c.symbol for c, _ in curve], ["A", "B"])
        self.assertEqual(calendar_spread_ticks(*curve), -1750)
        self.assertEqual(linear_curve_point(((1, -12), (2, 5.5)), 1.5), -3.25)
        with self.assertRaises(ValueError):
            linear_curve_point(((1, -12), (2, 5.5)), 3)
        with self.assertRaises(ValueError):
            as_of_curve({"B": back, "A": front}, marks + marks[:1], benchmark="WTI", as_of=ASOF,
                        max_age=timedelta(minutes=10))

    def test_roll_day_respects_old_contract_and_negative_ratio_guard(self):
        marks = [(date(2030, 1, 3), {"A": 2000, "B": 2200}), (date(2030, 1, 4), {"A": -300, "B": 1700}),
                 (date(2030, 1, 5), {"B": 1800})]
        out = rolled_series(marks, ["A", "B", "B"], multiplier=1000, cost_ticks_per_leg=2)
        self.assertEqual([r["analysis_ticks"] for r in out], [2000, -300, -200])
        self.assertEqual(out[1]["net_pnl_cents"], -2304000)
        self.assertEqual(out[2]["net_pnl_cents"], 100000)
        with self.assertRaisesRegex(ValueError, "positive"):
            rolled_series(marks, ["A", "B", "B"], multiplier=1000, ratio=True)


class LedgerTests(unittest.TestCase):
    def test_execution_cash_exact_through_negative_mark_and_round_trip(self):
        a = Contract("A", "WTI", date(2030, 3, 1), ASOF + timedelta(days=12))
        ledger = FuturesLedger({"A": a})
        ledger.open(ASOF.date())
        before = ASOF - timedelta(hours=2)
        ledger.trade(Trade("open", "A", before, 2, 1000, 500), limit=2)
        ledger.trade(Trade("trim", "A", before, -1, -300, 250), limit=2)
        mark = Mark("A", ASOF - timedelta(minutes=5), ASOF, -1000)
        self.assertEqual(ledger.reference_equity_cents({"A": -1000}), -3300750)
        with self.assertRaisesRegex(ValueError, "availability"):
            ledger.clear(ASOF, {"A": replace(mark, available_at=ASOF + timedelta(seconds=1))})
        self.assertEqual(ledger.cash_cents, -750)
        self.assertEqual(ledger.clear(ASOF, {"A": mark}), -3300000)
        tomorrow = ASOF + timedelta(days=1)
        ledger.open(tomorrow.date())
        ledger.trade(Trade("flatten", "A", tomorrow - timedelta(hours=2), -1, -500, 250), limit=2)
        self.assertEqual(ledger.clear(tomorrow, {"A": Mark("A", tomorrow, tomorrow, -999)}), 500000)
        self.assertEqual(ledger.cash_cents, -2801000)
        ledger.audit_flat()

    def test_final_cash_requires_visible_fix_and_synthetic_mode(self):
        date_ = ASOF.date()
        halt = ASOF - timedelta(minutes=30)
        final = Mark("A", ASOF - timedelta(minutes=15), ASOF, -250)
        a = Contract("A", "WTI", date(2030, 3, 1), halt)
        for selected in (a, replace(a, settlement_mode="physical")):
            with self.subTest(mode=selected.settlement_mode):
                ledger = FuturesLedger({"A": selected})
                ledger.open(date_)
                ledger.trade(Trade("q", "A", halt - timedelta(minutes=1), 1, 1000, 0), limit=2)
                with self.assertRaisesRegex(ValueError, "explicit"):
                    ledger.clear(ASOF, {"A": final})
                if selected.settlement_mode == "synthetic_cash":
                    ledger.clear(ASOF, {"A": final}, expire=frozenset({"A"}))
                    self.assertEqual(ledger.cash_cents, -1250000)
                    ledger.audit_flat()
                else:
                    with self.assertRaisesRegex(ValueError, "synthetic"):
                        ledger.clear(ASOF, {"A": final}, expire=frozenset({"A"}))
                    self.assertEqual(ledger.positions["A"], 1)


class ValuationAndEmpiricalTests(unittest.TestCase):
    def test_bachelier_negative_price_put_call_parity_and_delta(self):
        inputs = (-18., -15., .4, 18., .97)
        call, put = (price(*inputs, right=r, model="normal") for r in ("call", "put"))
        self.assertAlmostEqual(call - put, .97 * (-3), places=10)
        self.assertAlmostEqual(implied(call, -18, -15, .4, .97, right="call", model="normal"), 18.)
        plus = price(-18 + 1e-4, *inputs[1:], right="call", model="normal")
        minus = price(-18 - 1e-4, *inputs[1:], right="call", model="normal")
        self.assertAlmostEqual(delta(*inputs, right="call", model="normal"), (plus-minus)/2e-4, places=9)
        with self.assertRaisesRegex(ValueError, "positive"):
            price(*inputs, right="call", model="black76")

    def test_black76_benchmark_and_inversion(self):
        vol = .36
        call = price(65., 70., .8, vol, .95, right="call", model="black76")
        put = price(65., 70., .8, vol, .95, right="put", model="black76")
        self.assertAlmostEqual(call - put, -.95*5)
        self.assertAlmostEqual(implied(put, 65., 70., .8, .95, right="put", model="black76"), vol)
        self.assertAlmostEqual(price(75, 70, 0, .2, 1, right="call", model="black76"), 5.)

    def test_eia_spot_is_distinct_from_futures_settlement(self):
        dates, prices, source = close_spot(ROOT / "data/eia_spot_2019_2022.csv", ROOT / "data/eia_spot_manifest.json")
        rows = spot_analysis(dates, prices, source)
        event = next(r for r in rows["april_2020"] if r["date"] == "2020-04-20")
        self.assertAlmostEqual(event["wti_spot"], -36.98)
        self.assertAlmostEqual(event["brent_minus_wti"], 54.34)
        forecasts = variance_forecasts(prices[:, 0], sum(d.year == 2019 for d in dates) - 1)
        self.assertGreater(forecasts["test_count"], 700)
        self.assertTrue(np.isfinite(forecasts["scores"]["garch"]["qlike"]))

    def test_factor_training_and_adverse_simulation(self):
        prices, u, liquidity = futures_paths(12, 8, 14, "front_collapse")
        train, _, _ = futures_paths(13, 5, 14, "baseline")
        result = factors(np.diff(train, axis=1), np.diff(prices, axis=1))
        self.assertEqual(result["training_rows"], 65)
        self.assertLess(prices.min(), 0)
        covariance = np.cov(np.diff(train, axis=1).reshape(-1,6).T)
        sample = simulate_path(prices[0], u[0], liquidity, registry(14),
                               Settings(6, 5, 16, 250, 750000, 16000000),
                               covariance, covariance, "factor", trace=True)
        self.assertEqual(sample["pnl_cents"], sample["variation_cents"] - sample["fees_cents"])
        self.assertEqual(sample["trace"][-1]["cash_cents"], sample["pnl_cents"])
        self.assertTrue(all(row["position"] == 0 for row in sample["trace"]
                            if row["event"] == "clearing" and row["decision_at"].startswith("2030-01-15")))

    def test_smoke_release_workflow_and_checksum_rejection(self):
        with TemporaryDirectory() as folder:
            raw = Path(folder)
            config = raw / "cfg.json"
            config.write_text((ROOT / "configs/reference.json").read_text()
                              .replace('"paths": 192', '"paths": 20').replace('"sessions": 48', '"sessions": 12'))
            output = raw / "results"
            source = ROOT / "data"
            run(config, source / "eia_spot_2019_2022.csv", source / "eia_spot_manifest.json", output)
            self.assertEqual(verify(output)["synthetic_sessions"], 400)
            (output / "synthetic_paths.csv").write_text("damaged")
            with self.assertRaisesRegex(ValueError, "checksum"):
                verify(output)
