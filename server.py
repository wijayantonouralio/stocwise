"""StockGuard local web server and JSON API."""

from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, unquote, urlparse

from stockguard.domain import StockGuard, now_text
from stockguard.exports import render_pdf, render_xlsx
from stockguard.storage import Database


ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"


class AuthenticationError(Exception):
    pass


def material_export_rows(rows, monthly=False):
    if monthly:
        return [{
            "Material": f"{row['material']} ({row['unit']})",
            "Total Masuk": row["stock_in"],
            "Total Terpakai": row["used"],
            "Stok Akhir": row["ending"],
            "Total Selisih": row["variance"],
        } for row in rows]
    return [{
        "Material": f"{row['material']} ({row['unit']})",
        "Stok Awal": row["opening"],
        "Barang Masuk": row["stock_in"],
        "Pemakaian": row["used"],
        "Stok Akhir": row["ending"],
        "Selisih": row["variance"],
    } for row in rows]


def report_export_summary(data):
    totals = data.get("totals", {})
    result = {
        "Total Penjualan": totals.get("sales", 0),
        "Total Pembayaran": data.get("payment_total", totals.get("sales", 0)),
        "Total Wrapping": totals.get("wrapping", 0),
        "Total Koli Wrapping": sum(totals.get("wrapping_koli", {}).values()),
        "Total Accessories": totals.get("accessories", 0),
        "Barang Masuk": totals.get("stock_in", 0),
        "Pemakaian Material": totals.get("usage", 0),
        "Total Selisih Stok": totals.get("variance", 0),
        "Kejadian Selisih Stok": totals.get("discrepancy_events", 0),
    }
    for method, value in totals.get("payments", {}).items():
        result[f"Pembayaran {method}"] = value
    for wrapping_type, value in totals.get("wrapping_koli", {}).items():
        result[f"Koli {wrapping_type}"] = value
    for wrapping_type, value in totals.get("wrapping_sales", {}).items():
        result[f"Penjualan wrapping {wrapping_type}"] = value
    for product, value in totals.get("accessory_sales", {}).items():
        result[f"Penjualan accessories {product}"] = value
    return result


class StockGuardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def server_settings(environ=None):
    environ = os.environ if environ is None else environ
    if environ.get("STOCKGUARD_ENV", "").lower() == "production":
        admin_password = environ.get("STOCKGUARD_ADMIN_PASSWORD", "")
        if len(admin_password) < 12:
            raise RuntimeError("STOCKGUARD_ADMIN_PASSWORD must be set to at least 12 characters in production")
    return {
        "host": environ.get("STOCKGUARD_HOST", "127.0.0.1"),
        "port": int(environ.get("STOCKGUARD_PORT") or environ.get("PORT") or "8000"),
        "database_path": environ.get("STOCKGUARD_DB", str(ROOT / "stockguard.db")),
    }


def session_cookie(token, max_age):
    secure = "; Secure" if os.environ.get("STOCKGUARD_COOKIE_SECURE", "").lower() in {"1", "true", "yes"} else ""
    return f"sg_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}{secure}"


def create_server(database_path="stockguard.db", host="127.0.0.1", port=8000):
    app = StockGuard(Database(database_path))

    class Handler(BaseHTTPRequestHandler):
        server_version = "StockGuard/1.0"

        def log_message(self, format, *args):
            return

        def _headers(self, content_type="application/json; charset=utf-8", extra=None):
            self.send_header("Content-Type", content_type)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self';")
            for key, value in (extra or {}).items():
                self.send_header(key, value)

        def _json(self, status, payload, extra=None):
            encoded = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self._headers(extra=extra)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def _binary(self, status, content_type, payload, filename):
            self.send_response(status)
            self._headers(content_type, {"Content-Disposition": f'attachment; filename="{filename}"'})
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _body(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length > 1_000_000:
                raise ValueError("Ukuran data terlalu besar")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Isi permintaan harus berupa JSON valid") from exc

        def _query(self):
            parsed = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            return {key: values[-1] for key, values in parsed.items()}

        def _session_user(self):
            cookie = SimpleCookie()
            cookie.load(self.headers.get("Cookie", ""))
            morsel = cookie.get("sg_session")
            token = morsel.value if morsel else ""
            session = self.server.sessions.get(token)
            if not session or session["expires_at"] <= time.time():
                self.server.sessions.pop(token, None)
                raise AuthenticationError("Sesi berakhir. Silakan masuk kembali.")
            user = app.session_profile(session["user"]["username"])
            if not user:
                self.server.sessions.pop(token, None)
                raise AuthenticationError("Akun tidak aktif. Silakan masuk kembali.")
            session["user"] = user
            return token, user

        def _authorized(self):
            _, user = self._session_user()
            return user

        def _json_error(self, error):
            if isinstance(error, AuthenticationError):
                status = 401
            elif isinstance(error, PermissionError):
                status = 403
            elif isinstance(error, ValueError):
                status = 400
            elif isinstance(error, sqlite3.IntegrityError):
                status = 409
            else:
                status = 500
            message = str(error) if status != 500 else "Terjadi kesalahan server"
            self._json(status, {"error": message})

        def _serve_static(self, path):
            if path in {"/", "/index.html"}:
                target = STATIC / "index.html"
            else:
                relative = unquote(path.lstrip("/"))
                target = (STATIC / relative).resolve()
                if STATIC.resolve() not in target.parents:
                    self.send_error(404)
                    return
            if not target.is_file():
                self.send_error(404)
                return
            payload = target.read_bytes()
            content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
                content_type += "; charset=utf-8"
            self.send_response(200)
            self._headers(content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            try:
                parsed = urlparse(self.path)
                path, query = parsed.path, self._query()
                if not path.startswith("/api/"):
                    return self._serve_static(path)
                if path == "/api/health":
                    return self._json(200, {"ok": True, "application": "StockGuard", "time": now_text()})
                user = self._authorized()
                if path == "/api/session":
                    return self._json(200, {"user": user})
                if path == "/api/bootstrap":
                    result = {"user": user, "outlets": app.outlets(), "materials": app.materials(), "reports": app.list_reports(user["username"], {"start": query.get("start"), "end": query.get("end")})}
                    if user["role"] == "admin":
                        result["users"] = app.users(user["username"])
                    return self._json(200, result)
                if path == "/api/materials":
                    return self._json(200, app.materials())
                if path == "/api/outlets":
                    return self._json(200, app.outlets())
                if path == "/api/users":
                    return self._json(200, app.users(user["username"]))
                if path == "/api/reports":
                    filters = {key: query[key] for key in ("outlet_id", "status", "shift", "start", "end") if query.get(key)}
                    return self._json(200, app.list_reports(user["username"], filters))
                if path.startswith("/api/reports/"):
                    report_id = int(path.split("/")[3])
                    return self._json(200, app.get_report(user["username"], report_id))
                if path == "/api/summary":
                    kind = query.get("kind", "weekly")
                    if kind == "weekly":
                        period = {"year": query.get("year"), "week": query.get("week")}
                    elif kind == "monthly":
                        period = {"year": query.get("year"), "month": query.get("month")}
                    elif kind == "daily":
                        period = {"date": query.get("date")}
                    else:
                        raise ValueError("Periode rekap tidak dikenal")
                    return self._json(200, app.summary(kind, period, query.get("outlet_id"), query.get("shift")))
                if path == "/api/audit":
                    return self._json(200, app.audit_history(query.get("start"), query.get("end"), query.get("outlet_id"), query.get("shift"), user["username"]))
                if path == "/api/stock":
                    return self._json(200, app.stock_report(user["username"], query.get("outlet_id")))
                if path == "/api/opname":
                    return self._json(200, app.opname_history(user["username"], query.get("start"), query.get("end"), query.get("outlet_id"), query.get("shift")))
                if path == "/api/export":
                    return self._export(query, user)
                if path == "/api/transactions":
                    filters = {key: query[key] for key in ("outlet_id", "shift", "start", "end") if query.get(key)}
                    return self._json(200, app.transaction_history(user["username"], filters))
                raise ValueError("Endpoint tidak ditemukan")
            except Exception as error:
                self._json_error(error)

        def _export(self, query, user):
            kind = query.get("kind", "weekly")
            export_format = query.get("format", "pdf").lower()
            outlet_id = query.get("outlet_id")
            shift = query.get("shift")
            if kind == "stock":
                data = app.summary("daily", {"date": app.today()}, outlet_id)
                rows = material_export_rows(data["materials"], monthly=False)
                data["totals"] = {"Jenis laporan": "Laporan stok", "Jumlah material": len(data["materials"])}
                period = "Posisi saat ini"
            elif kind == "opname":
                source_rows = app.opname_history(user["username"], query.get("start"), query.get("end"), outlet_id, shift)
                rows = [{
                    "Tanggal": row["business_date"],
                    "Outlet": row["outlet_name"],
                    "Shift": row["shift"],
                    "Material": f"{row['material_name']} ({row['material_unit']})",
                    "Stok Fisik": row["counted_quantity"],
                    "Selisih": row["quantity"],
                    "Pembuat": row["created_by"],
                } for row in source_rows]
                outlets = {str(item["id"]): item["name"] for item in app.outlets()}
                data = {"outlet_name": outlets.get(str(outlet_id), "Semua Outlet"), "totals": {
                    "Jumlah stock opname": len(source_rows),
                    "Total selisih": sum(row["quantity"] for row in source_rows),
                }}
                period = f"{query.get('start', 'Semua tanggal')} – {query.get('end', 'hari ini')}"
            elif kind == "audit":
                source_rows = app.audit_history(query.get("start"), query.get("end"), outlet_id, shift, user["username"])
                outlet_names = {item["id"]: item["name"] for item in app.outlets()}
                rows = [{
                    "Tanggal": row["event_date"],
                    "Waktu": row["created_at"],
                    "Outlet": outlet_names.get(row["outlet_id"], "—"),
                    "Shift": row["shift"] or "—",
                    "Aktivitas": row["action"],
                    "Pengguna": row["actor"],
                    "Alasan": row["reason"] or "—",
                } for row in source_rows]
                outlet_name = next((item["name"] for item in app.outlets() if str(item["id"]) == str(outlet_id)), "Semua Outlet") if outlet_id else "Semua Outlet"
                data = {"outlet_name": outlet_name, "totals": {"Jumlah kejadian": len(source_rows)}}
                period = f"{query.get('start', '-')} – {query.get('end', '-')}"
            else:
                if kind == "weekly":
                    period_args = {"year": query.get("year"), "week": query.get("week")}
                elif kind == "monthly":
                    period_args = {"year": query.get("year"), "month": query.get("month")}
                elif kind == "daily":
                    period_args = {"date": query.get("date")}
                else:
                    raise ValueError("Jenis laporan ekspor tidak dikenal")
                data = app.summary(kind, period_args, outlet_id, shift)
                rows = material_export_rows(data["materials"], monthly=(kind == "monthly"))
                data["totals"] = report_export_summary(data)
                period = f"{data['start']} – {data['end']}"
            title = {"daily": "Laporan Harian", "weekly": "Rekap Mingguan", "monthly": "Rekap Bulanan", "stock": "Laporan Stok", "opname": "Laporan Stock Opname", "audit": "Laporan Audit Selisih"}.get(kind, "Laporan StockGuard")
            outlet_name = data.get("outlet_name", "Semua Outlet")
            from zoneinfo import ZoneInfo
            generated = datetime.now(ZoneInfo("Asia/Jakarta")).strftime("%Y-%m-%d %H:%M WIB")
            if export_format == "pdf":
                payload = render_pdf(title, outlet_name, period, shift or "Semua Shift", user["full_name"], generated, rows, data.get("totals", {}))
                return self._binary(200, "application/pdf", payload, f"stockguard-{kind}.pdf")
            if export_format in {"xlsx", "excel"}:
                payload = render_xlsx(title, rows, data.get("totals", {}))
                return self._binary(200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", payload, f"stockguard-{kind}.xlsx")
            raise ValueError("Format ekspor harus pdf atau xlsx")

        def do_POST(self):
            try:
                parsed = urlparse(self.path)
                path, body = parsed.path, self._body()
                if path == "/api/login":
                    user = app.authenticate(str(body.get("username", "")), str(body.get("password", "")))
                    if not user:
                        return self._json(401, {"error": "Username atau kata sandi salah"})
                    token = secrets.token_urlsafe(32)
                    self.server.sessions[token] = {"user": user, "expires_at": time.time() + 43200}
                    return self._json(200, {"user": user}, {"Set-Cookie": session_cookie(token, 43200)})
                if path == "/api/logout":
                    token, _ = self._session_user()
                    self.server.sessions.pop(token, None)
                    return self._json(200, {"ok": True}, {"Set-Cookie": session_cookie("", 0)})
                user = self._authorized()
                actor = user["username"]
                if path == "/api/reports":
                    return self._json(201, app.create_report(actor, body))
                if path == "/api/materials":
                    return self._json(201, app.create_material(actor, body.get("code", ""), body.get("name", ""), body.get("unit", "")))
                if path == "/api/outlets":
                    return self._json(201, app.create_outlet(body.get("name", ""), actor))
                if path == "/api/users":
                    user_record = app.create_user(body.get("username", ""), body.get("full_name", ""), body.get("role", "viewer"), body.get("password", ""), actor)
                    return self._json(201, user_record)
                if path == "/api/settings/password":
                    if not app.change_password(actor, body.get("current_password", ""), body.get("new_password", "")):
                        return self._json(400, {"error": "Kata sandi saat ini salah atau kata sandi baru tidak valid"})
                    return self._json(200, {"ok": True})
                if path.startswith("/api/reports/"):
                    parts = path.strip("/").split("/")
                    report_id = int(parts[2])
                    action = parts[3] if len(parts) > 3 else ""
                    if action == "post":
                        return self._json(200, app.post_report(actor, report_id))
                    if action == "delete":
                        return self._json(200, app.delete_draft(actor, report_id, body.get("reason", "")))
                    if action == "cancel":
                        return self._json(200, app.request_cancellation(actor, report_id, body.get("reason", "")))
                    if action == "approve-cancel":
                        return self._json(200, app.approve_cancellation(actor, report_id, body.get("reason", "")))
                raise ValueError("Endpoint tidak ditemukan")
            except Exception as error:
                self._json_error(error)

        def do_PUT(self):
            try:
                user = self._authorized()
                path = urlparse(self.path).path
                body = self._body()
                if path.startswith("/api/reports/"):
                    report_id = int(path.split("/")[3])
                    return self._json(200, app.save_draft(user["username"], report_id, body))
                if path.startswith("/api/materials/"):
                    material_id = int(path.split("/")[3])
                    return self._json(200, app.update_material(user["username"], material_id, body))
                if path.startswith("/api/users/"):
                    user_id = int(path.split("/")[3])
                    return self._json(200, app.update_user(user["username"], user_id, body))
                raise ValueError("Endpoint tidak ditemukan")
            except Exception as error:
                self._json_error(error)

    server = StockGuardServer((host, int(port)), Handler)
    server.app = app
    server.sessions = {}
    return server


def main():
    settings = server_settings()
    host = settings["host"]
    server = create_server(settings["database_path"], host, settings["port"])
    print(f"StockGuard berjalan di http://{host}:{server.server_port}")
    print("Akun awal: admin / admin12345 (atur STOCKGUARD_ADMIN_PASSWORD sebelum menjalankan untuk mengganti kata sandi awal).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
