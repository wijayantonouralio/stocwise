import os
import tempfile
import unittest
from datetime import date
from io import BytesIO
from zipfile import ZipFile

from server import material_export_rows, report_export_summary
from stockguard.domain import StockGuard
from stockguard.exports import render_pdf, render_xlsx
from stockguard.storage import Database


class StockGuardRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = StockGuard(Database(os.path.join(self.temp_dir.name, "regression.db")), clock=lambda: "2026-12-15")
        self.outlet = self.app.outlets()[0]["id"]
        self.material = self.app.materials()[0]["id"]
        self.app.create_user("operator", "Operator", "operator", "operator-pass", actor="admin")
        self.app.create_user("supervisor", "Supervisor", "supervisor", "supervisor-pass", actor="admin")

    def tearDown(self):
        self.temp_dir.cleanup()

    def post(self, business_date, items, shift="pagi"):
        report = self.app.create_report("operator", {"outlet_id": self.outlet, "business_date": business_date, "shift": shift, "items": items})
        self.app.post_report("operator", report["id"])
        return report

    def test_daily_transactions_reconcile_through_weekly_monthly_and_exports(self):
        self.post("2026-12-07", [
            {"kind": "stock_in", "material_id": self.material, "quantity": 10},
            {"kind": "usage", "material_id": self.material, "quantity": 3},
            {"kind": "wrapping_sale", "wrapping_type": "Kraft", "quantity": 2, "amount": 200000, "payment_method": "cash"},
        ])
        to_cancel = self.post("2026-12-13", [
            {"kind": "stock_in", "material_id": self.material, "quantity": 4},
            {"kind": "accessory_sale", "product_name": "Pita", "quantity": 1, "amount": 50000, "payment_method": "transfer"},
        ], shift="malam")
        self.post("2026-12-14", [
            {"kind": "stock_in", "material_id": self.material, "quantity": 100},
            {"kind": "wrapping_sale", "wrapping_type": "Glossy", "quantity": 10, "amount": 900000, "payment_method": "qris"},
        ])
        self.post("2027-01-01", [{"kind": "wrapping_sale", "wrapping_type": "Glossy", "quantity": 4, "amount": 400000, "payment_method": "cash"}])

        weekly = self.app.summary("weekly", {"year": 2026, "week": 50}, outlet_id=self.outlet)
        monthly = self.app.summary("monthly", {"year": 2026, "month": 12}, outlet_id=self.outlet)
        material_week = next(row for row in weekly["materials"] if row["material_id"] == self.material)
        material_month = next(row for row in monthly["materials"] if row["material_id"] == self.material)
        self.assertEqual(weekly["totals"]["sales"], 250000)
        self.assertEqual(weekly["payment_total"], 250000)
        self.assertEqual(material_week["stock_in"], 14)
        self.assertEqual(material_week["used"], 3)
        self.assertEqual(material_week["ending"], 11)
        self.assertEqual(monthly["totals"]["sales"], 1150000)
        self.assertEqual(monthly["payment_total"], 1150000)
        self.assertEqual(material_month["stock_in"], 114)
        self.assertEqual(material_month["used"], 3)
        self.assertEqual(material_month["ending"], 111)

        self.app.request_cancellation("operator", to_cancel["id"], "Koreksi laporan ganda")
        reversal = self.app.approve_cancellation("supervisor", to_cancel["id"], "Disetujui supervisor")
        self.assertTrue(reversal["is_reversal"])
        active_month = self.app.summary("monthly", {"year": 2026, "month": 12}, outlet_id=self.outlet)
        active_material = next(row for row in active_month["materials"] if row["material_id"] == self.material)
        self.assertEqual(active_month["totals"]["sales"], 1100000)
        self.assertEqual(active_material["stock_in"], 110)
        self.assertEqual(active_material["ending"], 107)
        self.assertEqual(active_month["totals"]["reversal"], 4)

        pdf = render_pdf("Rekap Bulanan", active_month["outlet_name"], f"{active_month['start']} – {active_month['end']}", "Semua Shift", "Administrator", "2026-12-15 10:00 WIB", material_export_rows(active_month["materials"], monthly=True), report_export_summary(active_month))
        self.assertIn(b"Total Pembayaran", pdf)
        self.assertIn(b"Penjualan Wrapping Glossy", pdf)
        workbook = render_xlsx("Rekap Bulanan", material_export_rows(active_month["materials"], monthly=True), report_export_summary(active_month))
        with ZipFile(BytesIO(workbook)) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml")
        self.assertIn(b"Total Pembayaran", sheet)
        self.assertNotIn(b"400000", sheet)


if __name__ == "__main__":
    unittest.main()
