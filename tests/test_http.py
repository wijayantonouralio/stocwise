import json
import os
import tempfile
import threading
import unittest
from io import BytesIO
from zipfile import ZipFile
from datetime import date
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from server import create_server, server_settings


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.server = create_server(os.path.join(self.temp_dir.name, "app.db"), port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.admin_cookie = self.login("admin", "admin12345")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp_dir.cleanup()

    def request(self, path, method="GET", body=None, cookie=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        req = Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=4) as response:
                return response.status, response.headers, response.read()
        except HTTPError as exc:
            with exc:
                return exc.code, exc.headers, exc.read()

    def login(self, username, password):
        status, headers, body = self.request("/api/login", "POST", {"username": username, "password": password})
        self.assertEqual(status, 200, body)
        return headers.get("Set-Cookie").split(";", 1)[0]

    def test_health_and_session_authentication(self):
        status, _, body = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertEqual(self.request("/api/bootstrap")[0], 401)
        status, _, body = self.request("/api/bootstrap", cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["user"]["role"], "admin")

    def test_server_settings_use_platform_port_and_require_a_production_admin_secret(self):
        settings = server_settings({
            "STOCKGUARD_ENV": "production",
            "STOCKGUARD_HOST": "0.0.0.0",
            "PORT": "10000",
            "STOCKGUARD_DB": "/var/data/stockguard.db",
            "STOCKGUARD_ADMIN_PASSWORD": "a-production-password-long-enough",
        })
        self.assertEqual(settings, {"host": "0.0.0.0", "port": 10000, "database_path": "/var/data/stockguard.db"})
        with self.assertRaisesRegex(RuntimeError, "at least 12 characters"):
            server_settings({"STOCKGUARD_ENV": "production", "STOCKGUARD_ADMIN_PASSWORD": "admin12345"})

    def test_secure_session_cookie_can_be_enabled_for_public_https(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"STOCKGUARD_COOKIE_SECURE": "true"}):
            status, headers, _ = self.request("/api/login", "POST", {"username": "admin", "password": "admin12345"})
        self.assertEqual(status, 200)
        self.assertIn("; Secure", headers.get("Set-Cookie"))

    def test_application_static_files_are_served_without_authentication(self):
        status, headers, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type"))
        self.assertIn(b"StockGuard", body)
        status, _, body = self.request("/app.js")
        self.assertEqual(status, 200)
        self.assertIn(b"monthly-weekly-sales-chart", body)

    def test_posted_report_cancellation_requires_supervisor_and_records_reversal(self):
        status, _, body = self.request("/api/users", "POST", {"username": "operator", "full_name": "Operator", "role": "operator", "password": "operator-pass"}, self.admin_cookie)
        self.assertEqual(status, 201, body)
        operator_cookie = self.login("operator", "operator-pass")
        outlet = json.loads(self.request("/api/outlets", cookie=operator_cookie)[2])[0]
        material = json.loads(self.request("/api/materials", cookie=operator_cookie)[2])[0]
        report_body = {"outlet_id": outlet["id"], "business_date": "2026-12-08", "shift": "pagi", "items": [
            {"kind": "stock_in", "material_id": material["id"], "quantity": 6},
            {"kind": "wrapping_sale", "product_name": "Wrapping Glossy", "wrapping_type": "Glossy", "quantity": 2, "amount": 90000, "payment_method": "cash"},
        ]}
        status, _, body = self.request("/api/reports", "POST", report_body, operator_cookie)
        self.assertEqual(status, 201, body)
        report_id = json.loads(body)["id"]
        self.assertEqual(self.request(f"/api/reports/{report_id}/post", "POST", {}, operator_cookie)[0], 200)
        self.assertEqual(self.request(f"/api/reports/{report_id}/delete", "POST", {"reason": "hapus"}, operator_cookie)[0], 403)
        self.assertEqual(self.request(f"/api/reports/{report_id}/cancel", "POST", {"reason": "duplikat"}, operator_cookie)[0], 200)
        self.assertEqual(self.request(f"/api/reports/{report_id}/approve-cancel", "POST", {"reason": "setuju"}, operator_cookie)[0], 403)
        status, _, body = self.request(f"/api/reports/{report_id}/approve-cancel", "POST", {"reason": "terverifikasi"}, self.admin_cookie)
        self.assertEqual(status, 200, body)
        reversal = json.loads(body)
        self.assertTrue(reversal["is_reversal"])
        self.assertEqual(reversal["reverses_report_id"], report_id)
        self.assertEqual(reversal["items"][0]["kind"], "reversal")
        self.assertEqual(reversal["items"][0]["quantity"], -6)
        self.assertTrue(reversal["items"][0]["ref_transaction_id"])
        status, _, body = self.request("/api/transactions", cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        history = json.loads(body)
        self.assertEqual({row["kind"] for row in history}, {"stock_in", "wrapping_sale", "reversal", "reversal_sale"})

    def test_stock_pdf_export_uses_selected_outlet_balance(self):
        outlet = json.loads(self.request("/api/outlets", cookie=self.admin_cookie)[2])[0]
        other = json.loads(self.request("/api/outlets", "POST", {"name": "Outlet Barat"}, self.admin_cookie)[2])
        material = json.loads(self.request("/api/materials", cookie=self.admin_cookie)[2])[0]
        for selected, quantity in [(outlet, 4), (other, 90)]:
            report = {"outlet_id": selected["id"], "business_date": date.today().isoformat(), "shift": "pagi", "items": [
                {"kind": "stock_in", "material_id": material["id"], "quantity": quantity},
            ]}
            status, _, body = self.request("/api/reports", "POST", report, self.admin_cookie)
            self.assertEqual(status, 201, body)
            report_id = json.loads(body)["id"]
            self.assertEqual(self.request(f"/api/reports/{report_id}/post", "POST", {}, self.admin_cookie)[0], 200)
        params = urlencode({"kind": "stock", "outlet_id": outlet["id"], "format": "pdf"})
        status, _, body = self.request("/api/export?" + params, cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"Outlet Utama", body)
        self.assertIn(b"(4) Tj", body)
        self.assertNotIn(b"(90) Tj", body)

    def test_opname_history_and_export_include_filtered_physical_count(self):
        outlet = json.loads(self.request("/api/outlets", cookie=self.admin_cookie)[2])[0]
        material = json.loads(self.request("/api/materials", cookie=self.admin_cookie)[2])[0]
        report_date = date.today().isoformat()
        report = {"outlet_id": outlet["id"], "business_date": report_date, "shift": "siang", "items": [
            {"kind": "adjustment", "material_id": material["id"], "quantity": -1, "counted_quantity": 7},
        ]}
        status, _, body = self.request("/api/reports", "POST", report, self.admin_cookie)
        self.assertEqual(status, 201, body)
        report_id = json.loads(body)["id"]
        self.assertEqual(self.request(f"/api/reports/{report_id}/post", "POST", {}, self.admin_cookie)[0], 200)
        params = urlencode({"start": report_date, "end": report_date, "outlet_id": outlet["id"], "shift": "siang"})
        status, _, body = self.request("/api/opname?" + params, cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)[0]["counted_quantity"], 7)
        status, _, body = self.request("/api/export?kind=opname&format=pdf&" + params, cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"Stock Opname", body)
        self.assertIn(b"Stok Fisik", body)
        self.assertNotIn(b"Material Id", body)
        self.assertIn(b"(7) Tj", body)

    def test_pdf_and_xlsx_exports_apply_outlet_and_shift_filters(self):
        other = json.loads(self.request("/api/outlets", "POST", {"name": "Outlet Timur"}, self.admin_cookie)[2])
        outlets = json.loads(self.request("/api/outlets", cookie=self.admin_cookie)[2])
        materials = json.loads(self.request("/api/materials", cookie=self.admin_cookie)[2])
        for outlet, shift, name in [(outlets[0], "pagi", "Produk In-Scope"), (other, "malam", "Produk Filtered-Out")]:
            report = {"outlet_id": outlet["id"], "business_date": "2026-12-08", "shift": shift, "items": [
                {"kind": "wrapping_sale", "product_name": name, "wrapping_type": name, "quantity": 1, "amount": 25000, "payment_method": "cash"},
            ]}
            status, _, body = self.request("/api/reports", "POST", report, self.admin_cookie)
            self.assertEqual(status, 201, body)
            report_id = json.loads(body)["id"]
            self.assertEqual(self.request(f"/api/reports/{report_id}/post", "POST", {}, self.admin_cookie)[0], 200)
        params = urlencode({"kind": "weekly", "year": 2026, "week": 50, "outlet_id": outlets[0]["id"], "shift": "pagi"})
        status, headers, body = self.request("/api/export?" + params + "&format=pdf", cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        self.assertIn("application/pdf", headers.get("Content-Type"))
        self.assertIn(b"Total Pembayaran", body)
        self.assertIn(b"Produk In-Scope", body)
        self.assertNotIn(b"Produk Filtered-Out", body)
        status, headers, body = self.request("/api/export?" + params + "&format=xlsx", cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        self.assertIn("spreadsheetml", headers.get("Content-Type"))
        with ZipFile(BytesIO(body)) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml")
        self.assertIn(b"Produk In-Scope", sheet)
        self.assertNotIn(b"Produk Filtered-Out", sheet)


if __name__ == "__main__":
    unittest.main()
