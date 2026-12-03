"""Validate negative crude values, native spread signs and dated provenance."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from oilmm.cli import main
from oilmm.settlements import settlement_check

DATA = Path(__file__).resolve().parents[1] / "data"
MARKS = DATA / "cftc_may_wti_2020.csv"
META = DATA / "cftc_may_wti_manifest.json"


class SettlementTests(TestCase):
    def test_signed_marks_and_native_spread(self):
        result = settlement_check(MARKS, META)
        weekly = result["observations"]
        self.assertEqual([r["one_lot_may_pnl_cents"] for r in weekly], [None, -5590000, 4764000])
        self.assertEqual([r["one_lot_native_spread_pnl_cents"] for r in weekly], [None, -5130000, 5650000])
        self.assertEqual(result["one_lot_may_total_pnl_cents"], -826000)
        self.assertEqual(result["one_lot_native_spread_total_pnl_cents"], 520000)
        self.assertEqual((result["mark_classification"], result["revaluation_classification"]), ("A", "E"))

    def test_changed_bytes_and_after_expiry_marks_are_rejected(self):
        with TemporaryDirectory() as folder:
            changed = Path(folder) / "marks.csv"
            changed.write_text(MARKS.read_text().replace("2020-04-21", "2020-04-22"))
            with self.assertRaisesRegex(ValueError, "checksum"):
                settlement_check(changed, META)
            meta = Path(folder) / "manifest.json"
            manifest = json.loads(META.read_text())
            manifest["file_sha256"] = sha256(changed.read_bytes()).hexdigest()
            meta.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "through expiration"):
                settlement_check(changed, meta)

    def test_cli_writes_once_and_matches_programmatic_result(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "report.json"
            args = ["settlement-check", "--marks", str(MARKS), "--provenance", str(META), "--out", str(output)]
            self.assertEqual(main(args), 0)
            self.assertEqual(json.loads(output.read_text()), settlement_check(MARKS, META))
            self.assertEqual(main(args), 1)
