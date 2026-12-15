from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class StaticInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    def test_all_fourteen_navigation_sections_are_present(self):
        labels = [
            "Dashboard", "Data Material", "Stok Masuk", "Pemakaian Barang",
            "Penjualan Wrapping", "Penjualan Accessories", "Laporan Harian",
            "Rekap Mingguan", "Rekap Bulanan", "Stock Opname", "Audit Selisih",
            "Riwayat Transaksi", "Manajemen Pengguna", "Pengaturan",
        ]
        for label in labels:
            with self.subTest(label=label):
                self.assertIn(label, self.html)

    def test_styles_and_script_use_paths_relative_to_static_directory(self):
        self.assertIn('href="styles.css"', self.html)
        self.assertIn('src="app.js"', self.html)
        self.assertNotIn('href="/styles.css"', self.html)
        self.assertNotIn('src="/app.js"', self.html)

    def test_weekly_monthly_filters_export_controls_and_charts_exist(self):
        for selector in ["weekly-week", "weekly-year", "weekly-outlet", "weekly-shift", "monthly-month", "monthly-year", "monthly-outlet", "monthly-shift"]:
            with self.subTest(selector=selector):
                self.assertIn(f'id="{selector}"', self.js)
        for chart in ["monthly-sales-chart", "monthly-usage-chart", "monthly-in-out-chart", "monthly-weekly-sales-chart", "monthly-variance-chart"]:
            with self.subTest(chart=chart):
                self.assertIn(chart, self.js)
        self.assertIn('data-export="pdf"', self.js)
        self.assertIn('data-export="xlsx"', self.js)
        self.assertIn("Print laporan", self.js)
        self.assertIn('id="daily-date-filter"', self.js)
        self.assertIn('id="opname-filter"', self.js)
        self.assertIn('id="audit-filter"', self.js)
        self.assertIn("state.dailyFilters", self.js)
        self.assertIn("data-user-role-save", self.js)

    def test_report_lifecycle_has_confirmation_and_all_critical_forms(self):
        self.assertIn("Apakah Anda yakin ingin membatalkan laporan ini?", self.js)
        self.assertIn("Kembali", self.html)
        self.assertIn("Batalkan laporan", self.js)
        for form_id in ["stock-in-form", "usage-form", "wrapping-form", "accessory-form", "daily-form", "opname-form", "user-form", "settings-form"]:
            with self.subTest(form=form_id):
                self.assertIn(form_id, self.js)
        self.assertIn('data-report-action="delete"', self.js)
        self.assertIn('data-report-action="approve"', self.js)

    def test_quantity_fields_offer_quarter_half_and_three_quarter_adjustments(self):
        for fraction in ['<option value="0.25">¼</option>', '<option value="0.5">½</option>', '<option value="0.75">¾</option>']:
            with self.subTest(fraction=fraction):
                self.assertTrue(fraction in self.js, f"Missing fraction control {fraction}")
        self.assertTrue('data-quantity-change="-1"' in self.js, "Missing subtract control")
        self.assertTrue('data-quantity-change="1"' in self.js, "Missing add control")
        self.assertTrue('data-quantity-step' in self.js, "Missing fraction selector")
        for input_class in ["item-quantity", "item-counted"]:
            with self.subTest(input_class=input_class):
                self.assertTrue(f'class="{input_class}"' in self.js, f"Missing {input_class} adjustment field")
        self.assertTrue('name="counted_quantity"' in self.js, "Missing standalone stock count field")


if __name__ == "__main__":
    unittest.main()
