"""Exercise roll-date choices, signed prices, exact accounting and causal exits."""

from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from unittest import TestCase

from oilmm.curves import Contract, Mark
from oilmm.roll_replay import RollPolicy, RollQuote, RollSession, replay_roll
from oilmm.roll_study import RollStudyConfig, experiment, summaries


class RollReplayTests(TestCase):
    def setUp(self):
        start = date(2030, 1, 7)
        self.contracts = {
            "A": Contract("A", "WTI", date(2030, 2, 1),
                          datetime.combine(start + timedelta(days=3), time(18), timezone.utc), multiplier=1),
            "B": Contract("B", "WTI", date(2030, 3, 1),
                          datetime(2030, 2, 20, 18, tzinfo=timezone.utc), multiplier=1),
        }
        self.sessions = []
        for i, prices in enumerate(zip([100, 104, 106, -30, -40], [130, 131, 138, 141, 143], strict=True)):
            day = start + timedelta(days=i)
            trade = datetime.combine(day, time(16), timezone.utc)
            event = datetime.combine(day, time(20), timezone.utc)
            clear = event + timedelta(minutes=5)
            quotes = {sym: RollQuote(trade - timedelta(seconds=2), trade, price - 1, price)
                      for sym, price in zip(self.contracts, prices, strict=True)}
            marks = {sym: Mark(sym, event, clear, price)
                     for sym, price in zip(self.contracts, prices, strict=True)}
            self.sessions.append(RollSession(trade, clear, quotes, marks))
        self.policy = RollPolicy(1, 1000, 9, 2, 1)

    def test_early_roll_reconciles_odd_spreads_and_funding_in_cents(self):
        result = replay_roll(self.contracts, self.sessions, self.policy, trace=True)
        self.assertEqual(result["net_pnl_cents"], -3)
        self.assertEqual(result["variation_cents"], 5)
        self.assertEqual(result["held_mark_change_cents"], 11)
        self.assertEqual(result["fees_cents"], 8)
        self.assertEqual(result["crossing_half_cents"], 4)
        self.assertEqual(result["impact_cents"], 4)
        self.assertEqual(result["roll_cost_half_cents"], 14)
        self.assertEqual(result["roll_days"], ["2030-01-09"])
        self.assertEqual(result["sessions"][2]["roll_mid_gap_half_ticks"], 64)
        self.assertIsNone(result["sessions"][-1]["held_after_clear"])

    def test_later_roll_can_trade_a_negative_price_at_adverse_bid(self):
        result = replay_roll(self.contracts, self.sessions, replace(self.policy, lead_calendar_days=0), trace=True)
        self.assertEqual(result["roll_days"], ["2030-01-10"])
        old_exit = next(e for e in result["ledger"] if e["event"] == "trade" and e["trade_id"] == "3:A")
        self.assertEqual(old_exit["ticks"], -32)
        self.assertEqual(result["net_pnl_cents"], -142)

    def test_margin_uses_previous_cleared_cash_and_stays_flat(self):
        result = replay_roll(self.contracts, self.sessions, replace(self.policy, capital_cents=10), trace=True)
        self.assertTrue(result["margin_exit"])
        self.assertEqual(result["sessions"][1]["equity_before_cents"], 7)
        self.assertTrue(result["sessions"][1]["margin_exit"])
        self.assertEqual(sum(item["event"] == "trade" for item in result["ledger"]), 2)
        self.assertFalse(any(row["held_after_clear"] for row in result["sessions"][1:]))

    def test_stale_quote_and_unavailable_mark_stop_roll(self):
        session = self.sessions[2]
        late = replace(session.quotes["B"], available_at=session.trade_at + timedelta(seconds=1))
        invalid = replace(session, quotes={**session.quotes, "B": late})
        with self.assertRaisesRegex(ValueError, "roll quote|execution quote"):
            replay_roll(self.contracts, [*self.sessions[:2], invalid, *self.sessions[3:]], self.policy)
        mark = replace(session.marks["B"], available_at=session.clear_at + timedelta(minutes=1))
        invalid = replace(session, marks={**session.marks, "B": mark})
        with self.assertRaisesRegex(ValueError, "clearing mark unavailable"):
            replay_roll(self.contracts, [*self.sessions[:2], invalid, *self.sessions[3:]], self.policy)

    def test_terminal_loss_measure_is_in_dollars(self):
        first = replay_roll(self.contracts, self.sessions, self.policy)
        second = {**first, "net_pnl_cents": -30000}
        self.assertEqual(summaries([first, second])["expected_shortfall_95_loss_usd"], 300.)

    def test_controlled_experiment_only_uses_positive_ratio_inputs(self):
        cfg = RollStudyConfig(602, 3, 48, 12, 3, 16000000, 1200000, 750000, 250, 100)
        report = experiment(cfg)
        self.assertEqual(report["classification"], "D")
        self.assertTrue(report["trace_examples"]["front_collapse/early"]["stitched_prices"]["ratio_eligible"])
        self.assertFalse(report["trace_examples"]["front_collapse/late"]["stitched_prices"]["ratio_eligible"])
        self.assertAlmostEqual(report["paired_normal_standard"]["front_collapse"]["mean_early_minus_late_usd"],
                               report["paired_normal_standard"]["baseline"]["mean_early_minus_late_usd"] + 28700.)
