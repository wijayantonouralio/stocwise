import os
import tempfile
import unittest

from stockguard.domain import StockGuard
from stockguard.storage import Database


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.temp_dir.name, "test.db"))
        self.db.initialize()
        self.app = StockGuard(self.db, clock=lambda: "2026-12-15")
        self.outlet = self.app.outlets()[0]["id"]
        self.material = self.app.materials()[0]["id"]
        self.app.create_user("operator", "Operator", "operator", "operator-pass", actor="admin")
        self.app.create_user("supervisor", "Supervisor", "supervisor", "supervisor-pass", actor="admin")
        self.app.create_user("viewer", "Viewer", "viewer", "viewer-pass", actor="admin")

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_posted(self, date, shift, items, actor="operator", outlet_id=None):
        report = self.app.create_report(actor, {
            "outlet_id": outlet_id or self.outlet,
            "business_date": date,
            "shift": shift,
            "items": items,
        })
        self.app.post_report(actor, report["id"])
        return report

    def test_weekly_and_monthly_period_boundaries(self):
        self.create_posted("2026-12-07", "pagi", [{"kind": "stock_in", "material_id": self.material, "quantity": 8}])
        self.create_posted("2026-12-13", "malam", [{"kind": "usage", "material_id": self.material, "quantity": 2}])
        self.create_posted("2026-12-14", "pagi", [{"kind": "stock_in", "material_id": self.material, "quantity": 99}])
        weekly = self.app.summary("weekly", {"year": 2026, "week": 50}, outlet_id=self.outlet)
        monthly = self.app.summary("monthly", {"year": 2026, "month": 12}, outlet_id=self.outlet)
        self.assertEqual((weekly["start"], weekly["end"]), ("2026-12-07", "2026-12-13"))
        self.assertEqual(weekly["totals"]["stock_in"], 8)
        self.assertEqual(weekly["totals"]["usage"], 2)
        self.assertEqual(monthly["totals"]["stock_in"], 107)
        self.assertEqual(weekly["materials"][0]["ending"], 6)

    def test_report_totals_count_source_transactions_once(self):
        self.create_posted("2026-12-08", "pagi", [
            {"kind": "stock_in", "material_id": self.material, "quantity": 10},
            {"kind": "wrapping_sale", "product_name": "Wrapping Glossy", "wrapping_type": "Glossy", "quantity": 3, "amount": 150000, "payment_method": "cash"},
        ])
        summary = self.app.summary("weekly", {"year": 2026, "week": 50}, outlet_id=self.outlet)
        self.assertEqual(summary["totals"]["stock_in"], 10)
        self.assertEqual(summary["totals"]["sales"], 150000)
        self.assertEqual(summary["totals"]["wrapping_koli"]["Glossy"], 3)
        self.assertEqual(summary["materials"][0]["ending"], 10)

    def test_outlet_and_shift_filters_are_isolated(self):
        other_outlet = self.app.create_outlet("Outlet Kedua", actor="admin")["id"]
        self.create_posted("2026-12-08", "pagi", [{"kind": "stock_in", "material_id": self.material, "quantity": 4}], outlet_id=self.outlet)
        self.create_posted("2026-12-08", "malam", [{"kind": "stock_in", "material_id": self.material, "quantity": 9}], outlet_id=self.outlet)
        self.create_posted("2026-12-08", "pagi", [{"kind": "stock_in", "material_id": self.material, "quantity": 20}], outlet_id=other_outlet)
        summary = self.app.summary("weekly", {"year": 2026, "week": 50}, outlet_id=self.outlet, shift="pagi")
        self.assertEqual(summary["totals"]["stock_in"], 4)
        self.assertEqual(summary["materials"][0]["ending"], 4)

    def test_posted_report_is_immutable_and_draft_delete_is_audited(self):
        draft = self.app.create_report("operator", {"outlet_id": self.outlet, "business_date": "2026-12-08", "shift": "pagi", "items": []})
        self.app.delete_draft("operator", draft["id"], "Salah input")
        events = self.app.audit_history()
        deletion = next(item for item in events if item["action"] == "report.deleted")
        self.assertEqual(deletion["actor"], "operator")
        self.assertEqual(deletion["reason"], "Salah input")
        posted = self.create_posted("2026-12-09", "pagi", [{"kind": "stock_in", "material_id": self.material, "quantity": 2}])
        with self.assertRaises(PermissionError):
            self.app.save_draft("operator", posted["id"], {"items": []})
        with self.assertRaises(PermissionError):
            self.app.delete_draft("admin", posted["id"], "hapus")

    def test_cancelled_report_reverses_stock_and_is_excluded_from_active_totals(self):
        report = self.create_posted("2026-12-08", "siang", [
            {"kind": "stock_in", "material_id": self.material, "quantity": 8},
            {"kind": "wrapping_sale", "product_name": "Wrapping Glossy", "wrapping_type": "Glossy", "quantity": 2, "amount": 80000, "payment_method": "transfer"},
        ])
        self.app.request_cancellation("operator", report["id"], "Laporan ganda")
        self.app.approve_cancellation("supervisor", report["id"], "Dikonfirmasi ganda")
        cancelled_period = self.app.summary("weekly", {"year": 2026, "week": 50}, outlet_id=self.outlet)
        reversal_period = self.app.summary("weekly", {"year": 2026, "week": 51}, outlet_id=self.outlet)
        self.assertEqual(cancelled_period["totals"]["sales"], 0)
        self.assertEqual(cancelled_period["materials"][0]["ending"], 8)
        self.assertEqual(reversal_period["materials"][0]["ending"], 0)
        self.assertEqual(reversal_period["totals"]["reversal"], 8)
        self.assertTrue(any(item["action"] == "report.cancellation_approved" for item in reversal_period["audit"]))

    def test_role_permissions_block_forbidden_report_actions(self):
        report = self.create_posted("2026-12-08", "pagi", [{"kind": "stock_in", "material_id": self.material, "quantity": 1}])
        with self.assertRaises(PermissionError):
            self.app.approve_cancellation("operator", report["id"], "alasan")
        with self.assertRaises(PermissionError):
            self.app.approve_cancellation("viewer", report["id"], "alasan")
        with self.assertRaises(PermissionError):
            self.app.delete_draft("viewer", report["id"], "alasan")

    def test_sqlite_guards_posted_transactions_from_mutation(self):
        report = self.create_posted("2026-12-08", "pagi", [{"kind": "stock_in", "material_id": self.material, "quantity": 1}])
        with self.db.connect() as conn:
            transaction_id = conn.execute("SELECT id FROM transactions WHERE report_id=?", (report["id"],)).fetchone()[0]
            with self.assertRaises(Exception):
                conn.execute("UPDATE transactions SET quantity=50 WHERE id=?", (transaction_id,))
            with self.assertRaises(Exception):
                conn.execute("DELETE FROM transactions WHERE id=?", (transaction_id,))
            with self.assertRaises(Exception):
                conn.execute("DELETE FROM reports WHERE id=?", (report["id"],))


if __name__ == "__main__":
    unittest.main()
