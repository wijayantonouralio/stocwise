import unittest
import zipfile
from io import BytesIO

from stockguard.exports import render_pdf, render_xlsx


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"material": "Kertas Wrapping", "opening": 10, "stock_in": 5, "used": 3, "ending": 12, "variance": 0},
            {"material": "Bubble Wrap", "opening": 4, "stock_in": 0, "used": 1, "ending": 3, "variance": 0},
        ]
        self.summary = {"sales": 350000, "payments": {"cash": 200000, "transfer": 150000}, "total_rows": 2}

    def test_pdf_contains_professional_report_identity_and_summary(self):
        result = render_pdf("Rekap Mingguan", "Outlet Utama", "7–13 Desember 2026", "Semua Shift", "Ayu Operator", "2026-12-15 10:00 WIB", self.rows, self.summary)
        self.assertTrue(result.startswith(b"%PDF-1.4"))
        for value in [b"Rekap Mingguan", b"Outlet Utama", b"Ayu Operator", b"Kertas Wrapping", b"350.000"]:
            self.assertIn(value, result)

    def test_xlsx_is_valid_package_and_contains_table_and_totals(self):
        result = render_xlsx("Rekap Bulanan", self.rows, self.summary)
        package = BytesIO(result)
        self.assertTrue(zipfile.is_zipfile(package))
        with zipfile.ZipFile(package) as archive:
            self.assertIn("xl/workbook.xml", archive.namelist())
            sheet = archive.read("xl/worksheets/sheet1.xml")
        for value in [b"Kertas Wrapping", b"Bubble Wrap", b"350000"]:
            self.assertIn(value, sheet)


if __name__ == "__main__":
    unittest.main()
