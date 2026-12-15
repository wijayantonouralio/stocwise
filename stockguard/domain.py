"""Business rules and transaction-based reporting for StockGuard."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import secrets


ROLES = {"admin", "supervisor", "operator", "viewer"}
SHIFTS = {"pagi", "siang", "malam"}
ITEM_KINDS = {"stock_in", "usage", "adjustment", "wrapping_sale", "accessory_sale"}
MANAGERS = {"admin", "supervisor"}
OPERATORS = {"admin", "supervisor", "operator"}


def now_text():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def numeric(value):
    value = float(value or 0)
    return int(value) if value.is_integer() else round(value, 3)


def canonical_business_date(value):
    value = str(value or "")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Tanggal laporan harus berformat YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError("Tanggal laporan harus berformat YYYY-MM-DD")
    return value


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac("sha256", str(password).encode(), bytes.fromhex(salt), 240000)
    return f"pbkdf2_sha256${salt}${derived.hex()}"


def verify_password(password, encoded):
    try:
        algorithm, salt, expected = encoded.split("$", 2)
        return algorithm == "pbkdf2_sha256" and hmac.compare_digest(hash_password(password, salt).split("$")[-1], expected)
    except (ValueError, TypeError):
        return False


class StockGuard:
    def __init__(self, database, clock=None):
        self.db = database
        self.clock = clock or date.today
        self.db.initialize()
        self._seed()

    def today(self):
        value = self.clock()
        return value.isoformat() if isinstance(value, date) else str(value)

    def _seed(self):
        with self.db.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO outlets(name) VALUES (?)", ("Outlet Utama",))
            for code, name, unit in [
                ("WRAP-001", "Kertas Wrapping", "roll"),
                ("BUB-001", "Bubble Wrap", "meter"),
                ("PITA-001", "Pita", "roll"),
                ("ACC-001", "Accessories", "pcs"),
            ]:
                conn.execute("INSERT OR IGNORE INTO materials(code,name,unit) VALUES (?,?,?)", (code, name, unit))
            if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                password = os.environ.get("STOCKGUARD_ADMIN_PASSWORD", "admin12345")
                conn.execute(
                    "INSERT INTO users(username,full_name,role,password_hash,created_at) VALUES (?,?,?,?,?)",
                    ("admin", "Administrator", "admin", hash_password(password), now_text()),
                )

    def _user(self, actor, conn=None):
        close = conn is None
        conn = conn or self.db.connect()
        try:
            user = conn.execute("SELECT * FROM users WHERE username=? AND active=1", (str(actor),)).fetchone()
            if not user:
                raise PermissionError("Pengguna tidak aktif atau tidak ditemukan")
            return dict(user)
        finally:
            if close:
                conn.close()

    def _require(self, actor, roles, conn=None):
        user = self._user(actor, conn)
        if user["role"] not in roles:
            raise PermissionError("Aksi tidak diizinkan untuk peran ini")
        return user

    def authenticate(self, username, password):
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return None
            return {"username": row["username"], "full_name": row["full_name"], "role": row["role"]}

    def session_profile(self, username):
        with self.db.connect() as conn:
            row = conn.execute("SELECT username,full_name,role FROM users WHERE username=? AND active=1", (username,)).fetchone()
            return dict(row) if row else None

    def change_password(self, actor, current_password, new_password):
        if len(str(new_password)) < 8:
            return False
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=? AND active=1", (actor,)).fetchone()
            if not row or not verify_password(current_password, row["password_hash"]):
                return False
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new_password), row["id"]))
            self._audit(conn, "user", row["id"], None, "", self.today(), "user.password_changed", actor)
        return True

    def create_user(self, username, full_name, role, password, actor="admin"):
        self._require(actor, {"admin"})
        username = str(username).strip()
        if not username or role not in ROLES or len(str(password)) < 8:
            raise ValueError("Username, peran, atau kata sandi tidak valid")
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO users(username,full_name,role,password_hash,created_at) VALUES (?,?,?,?,?)",
                (username, str(full_name).strip() or username, role, hash_password(password), now_text()),
            )
            user_id = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]
            self._audit(conn, "user", user_id, None, "", self.today(), "user.created", actor, details={"username": username, "role": role})
        return next(user for user in self.users(actor) if user["username"] == username)

    def users(self, actor):
        self._require(actor, {"admin"})
        with self.db.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT id,username,full_name,role,active,created_at FROM users ORDER BY id")]

    def update_user(self, actor, user_id, values):
        self._require(actor, {"admin"})
        role = values.get("role")
        if role not in ROLES:
            raise ValueError("Peran tidak valid")
        with self.db.connect() as conn:
            existing = conn.execute("SELECT username,role,active FROM users WHERE id=?", (user_id,)).fetchone()
            if not existing:
                raise ValueError("Pengguna tidak ditemukan")
            active = bool(values.get("active", True))
            if existing["username"] == actor and (role != "admin" or not active):
                raise PermissionError("Admin tidak dapat menurunkan atau menonaktifkan akun sendiri")
            if existing["role"] == "admin" and existing["active"] and (role != "admin" or not active):
                admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]
                if admin_count <= 1:
                    raise PermissionError("StockGuard harus memiliki minimal satu admin aktif")
            conn.execute("UPDATE users SET full_name=?, role=?, active=? WHERE id=?", (values.get("full_name", ""), role, int(bool(values.get("active", True))), user_id))
            if values.get("password"):
                if len(values["password"]) < 8:
                    raise ValueError("Kata sandi minimal 8 karakter")
                conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(values["password"]), user_id))
            row = conn.execute("SELECT id,username,full_name,role,active,created_at FROM users WHERE id=?", (user_id,)).fetchone()
            if not row:
                raise ValueError("Pengguna tidak ditemukan")
            self._audit(conn, "user", user_id, None, "", self.today(), "user.updated", actor, details={"role": role, "active": bool(row["active"])})
            return dict(row)

    def outlets(self):
        with self.db.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT id,name,active FROM outlets WHERE active=1 ORDER BY name")]

    def create_outlet(self, name, actor="admin"):
        self._require(actor, {"admin"})
        name = str(name).strip()
        if not name:
            raise ValueError("Nama outlet wajib diisi")
        with self.db.connect() as conn:
            cur = conn.execute("INSERT INTO outlets(name) VALUES (?)", (name,))
            self._audit(conn, "outlet", cur.lastrowid, cur.lastrowid, "", self.today(), "outlet.created", actor)
            return {"id": cur.lastrowid, "name": name, "active": 1}

    def materials(self):
        with self.db.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT id,code,name,unit,active FROM materials WHERE active=1 ORDER BY name")]

    def create_material(self, actor, code, name, unit):
        self._require(actor, MANAGERS)
        if not str(code).strip() or not str(name).strip() or not str(unit).strip():
            raise ValueError("Kode, nama, dan satuan material wajib diisi")
        with self.db.connect() as conn:
            cur = conn.execute("INSERT INTO materials(code,name,unit) VALUES (?,?,?)", (code.strip(), name.strip(), unit.strip()))
            self._audit(conn, "material", cur.lastrowid, None, "", self.today(), "material.created", actor, details={"code": code.strip(), "name": name.strip(), "unit": unit.strip()})
            return dict(conn.execute("SELECT id,code,name,unit,active FROM materials WHERE id=?", (cur.lastrowid,)).fetchone())

    def update_material(self, actor, material_id, values):
        self._require(actor, MANAGERS)
        with self.db.connect() as conn:
            conn.execute("UPDATE materials SET code=?,name=?,unit=? WHERE id=?", (values["code"].strip(), values["name"].strip(), values["unit"].strip(), material_id))
            row = conn.execute("SELECT id,code,name,unit,active FROM materials WHERE id=?", (material_id,)).fetchone()
            if not row:
                raise ValueError("Material tidak ditemukan")
            self._audit(conn, "material", material_id, None, "", self.today(), "material.updated", actor, details={"code": row["code"], "name": row["name"], "unit": row["unit"]})
            return dict(row)

    def _audit(self, conn, entity_type, entity_id, outlet_id, shift, event_date, action, actor, reason="", details=None):
        conn.execute(
            "INSERT INTO audit_events(entity_type,entity_id,outlet_id,shift,event_date,action,actor,reason,details,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (entity_type, entity_id, outlet_id, shift or "", event_date, action, actor, reason or "", json.dumps(details or {}, ensure_ascii=False), now_text()),
        )

    def _normalize_items(self, items):
        if not isinstance(items, list):
            raise ValueError("Daftar transaksi harus berupa array")
        normalized = []
        for item in items:
            kind = item.get("kind")
            if kind not in ITEM_KINDS:
                raise ValueError("Jenis transaksi tidak dikenal")
            quantity = float(item.get("quantity", 0) or 0)
            amount = int(item.get("amount", 0) or 0)
            counted_quantity = item.get("counted_quantity")
            counted_quantity = float(counted_quantity) if counted_quantity not in (None, "") else None
            if kind == "adjustment":
                if quantity == 0 and counted_quantity is None:
                    raise ValueError("Selisih stok tidak boleh nol")
            elif quantity <= 0:
                raise ValueError("Jumlah transaksi harus lebih besar dari nol")
            if amount < 0:
                raise ValueError("Nilai penjualan tidak boleh negatif")
            material_id = item.get("material_id")
            if kind in {"stock_in", "usage", "adjustment"} and not material_id:
                raise ValueError("Material wajib dipilih untuk transaksi stok")
            if kind == "wrapping_sale" and not str(item.get("wrapping_type", "")).strip():
                raise ValueError("Jenis wrapping wajib diisi")
            if kind == "accessory_sale" and not str(item.get("product_name", "")).strip():
                raise ValueError("Nama accessories wajib diisi")
            normalized.append({
                "kind": kind,
                "material_id": int(material_id) if material_id else None,
                "quantity": quantity,
                "amount": amount,
                "payment_method": str(item.get("payment_method", "") or "").strip().lower(),
                "product_name": str(item.get("product_name", "") or "").strip(),
                "wrapping_type": str(item.get("wrapping_type", "") or "").strip(),
                "counted_quantity": counted_quantity,
            })
        return normalized

    def _insert_items(self, conn, report_id, items):
        created_at = now_text()
        for item in items:
            if item["material_id"] and not conn.execute("SELECT 1 FROM materials WHERE id=? AND active=1", (item["material_id"],)).fetchone():
                raise ValueError("Material tidak ditemukan atau tidak aktif")
            conn.execute(
                "INSERT INTO transactions(report_id,kind,material_id,quantity,amount,payment_method,product_name,wrapping_type,counted_quantity,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (report_id, item["kind"], item["material_id"], item["quantity"], item["amount"], item["payment_method"], item["product_name"], item["wrapping_type"], item["counted_quantity"], created_at),
            )

    def create_report(self, actor, payload):
        self._require(actor, OPERATORS)
        outlet_id = int(payload.get("outlet_id") or 0)
        business_date = canonical_business_date(payload.get("business_date"))
        shift = str(payload.get("shift") or "").lower()
        if shift not in SHIFTS:
            raise ValueError("Shift harus pagi, siang, atau malam")
        items = self._normalize_items(payload.get("items", []))
        timestamp = now_text()
        with self.db.connect() as conn:
            if not conn.execute("SELECT 1 FROM outlets WHERE id=? AND active=1", (outlet_id,)).fetchone():
                raise ValueError("Outlet tidak ditemukan atau tidak aktif")
            cur = conn.execute(
                "INSERT INTO reports(outlet_id,business_date,shift,status,created_by,created_at,updated_at) VALUES (?,?,?,'draft',?,?,?)",
                (outlet_id, business_date, shift, actor, timestamp, timestamp),
            )
            report_id = cur.lastrowid
            self._insert_items(conn, report_id, items)
            self._audit(conn, "report", report_id, outlet_id, shift, business_date, "report.created", actor)
        return self.get_report(actor, report_id)

    def _report_dict(self, conn, report_id):
        row = conn.execute(
            "SELECT r.*, o.name AS outlet_name FROM reports r JOIN outlets o ON o.id=r.outlet_id WHERE r.id=?",
            (report_id,),
        ).fetchone()
        if not row:
            raise ValueError("Laporan tidak ditemukan")
        result = dict(row)
        result["items"] = [dict(item) for item in conn.execute(
            "SELECT t.*,m.name AS material_name,m.unit AS material_unit FROM transactions t LEFT JOIN materials m ON m.id=t.material_id WHERE t.report_id=? ORDER BY t.id",
            (report_id,),
        )]
        return result

    def get_report(self, actor, report_id):
        self._require(actor, OPERATORS | {"viewer"})
        with self.db.connect() as conn:
            return self._report_dict(conn, report_id)

    def list_reports(self, actor, filters=None):
        self._require(actor, OPERATORS | {"viewer"})
        filters = filters or {}
        clauses, params = [], []
        for field, column in [("outlet_id", "outlet_id"), ("status", "status"), ("shift", "shift")]:
            if filters.get(field):
                clauses.append(f"r.{column}=?")
                params.append(filters[field])
        if filters.get("start"):
            clauses.append("r.business_date>=?")
            params.append(filters["start"])
        if filters.get("end"):
            clauses.append("r.business_date<=?")
            params.append(filters["end"])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT r.id,r.outlet_id,o.name AS outlet_name,r.business_date,r.shift,r.status,r.created_by,r.created_at,r.posted_at,r.is_reversal,r.reverses_report_id "
                "FROM reports r JOIN outlets o ON o.id=r.outlet_id" + where + " ORDER BY r.business_date DESC,r.id DESC LIMIT 500",
                params,
            )
            return [dict(row) for row in rows]

    def save_draft(self, actor, report_id, payload):
        items = self._normalize_items(payload.get("items", []))
        user = self._require(actor, OPERATORS)
        timestamp = now_text()
        with self.db.connect() as conn:
            report = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
            if not report or report["status"] != "draft" or (user["role"] not in MANAGERS and report["created_by"] != actor):
                raise PermissionError("Hanya pemilik atau supervisor/admin yang dapat mengubah draft")
            outlet_id = int(payload.get("outlet_id", report["outlet_id"]))
            business_date = canonical_business_date(payload.get("business_date", report["business_date"]))
            shift = str(payload.get("shift", report["shift"])).lower()
            if shift not in SHIFTS or not conn.execute("SELECT 1 FROM outlets WHERE id=? AND active=1", (outlet_id,)).fetchone():
                raise ValueError("Outlet atau shift tidak valid")
            conn.execute("UPDATE reports SET outlet_id=?,business_date=?,shift=?,updated_at=? WHERE id=?", (outlet_id, business_date, shift, timestamp, report_id))
            conn.execute("DELETE FROM transactions WHERE report_id=?", (report_id,))
            self._insert_items(conn, report_id, items)
            self._audit(conn, "report", report_id, outlet_id, shift, business_date, "report.draft_updated", actor)
        return self.get_report(actor, report_id)

    def post_report(self, actor, report_id):
        self._require(actor, OPERATORS)
        with self.db.connect() as conn:
            report = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
            if not report or report["status"] != "draft":
                raise PermissionError("Hanya laporan draft yang dapat diposting")
            if report["created_by"] != actor and self._user(actor, conn)["role"] not in MANAGERS:
                raise PermissionError("Hanya pembuat draft atau supervisor/admin yang dapat memposting")
            items = [dict(row) for row in conn.execute("SELECT kind,quantity,amount FROM transactions WHERE report_id=?", (report_id,))]
            timestamp = now_text()
            conn.execute("UPDATE reports SET status='posted',posted_at=?,updated_at=? WHERE id=?", (timestamp, timestamp, report_id))
            adjustments = [item for item in items if item["kind"] == "adjustment" and item["quantity"]]
            details = {
                "item_count": len(items),
                "adjustment_count": len(adjustments),
                "variance": numeric(sum(item["quantity"] for item in adjustments)),
                "sales": sum(item["amount"] for item in items if item["kind"] in {"wrapping_sale", "accessory_sale"}),
            }
            self._audit(conn, "report", report_id, report["outlet_id"], report["shift"], report["business_date"], "report.posted", actor, details=details)
        return self.get_report(actor, report_id)

    def delete_draft(self, actor, report_id, reason):
        user = self._require(actor, OPERATORS)
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("Alasan penghapusan wajib diisi")
        with self.db.connect() as conn:
            report = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
            if not report or report["status"] != "draft":
                raise PermissionError("Penghapusan permanen hanya diizinkan untuk draft")
            if user["role"] != "admin" and report["created_by"] != actor:
                raise PermissionError("Hanya pembuat draft atau admin yang dapat menghapus")
            item_count = conn.execute("SELECT COUNT(*) FROM transactions WHERE report_id=?", (report_id,)).fetchone()[0]
            self._audit(conn, "report", report_id, report["outlet_id"], report["shift"], report["business_date"], "report.deleted", actor, reason, {"item_count": item_count, "created_by": report["created_by"]})
            conn.execute("DELETE FROM transactions WHERE report_id=?", (report_id,))
            conn.execute("DELETE FROM reports WHERE id=?", (report_id,))
        return {"deleted": True, "id": report_id}

    def request_cancellation(self, actor, report_id, reason):
        self._require(actor, OPERATORS)
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("Alasan pembatalan wajib diisi")
        with self.db.connect() as conn:
            report = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
            if not report or report["status"] != "posted" or report["is_reversal"]:
                raise PermissionError("Laporan ini tidak dapat diajukan untuk pembatalan")
            conn.execute("UPDATE reports SET status='cancellation_requested',cancellation_requested_by=?,cancellation_reason=?,updated_at=? WHERE id=?", (actor, reason, now_text(), report_id))
            self._audit(conn, "report", report_id, report["outlet_id"], report["shift"], report["business_date"], "report.cancellation_requested", actor, reason)
        return self.get_report(actor, report_id)

    def approve_cancellation(self, actor, report_id, reason):
        self._require(actor, MANAGERS)
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("Alasan persetujuan wajib diisi")
        with self.db.connect() as conn:
            report = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
            if not report or report["status"] != "cancellation_requested" or report["is_reversal"]:
                raise PermissionError("Laporan belum memiliki permintaan pembatalan yang menunggu persetujuan")
            original_items = [dict(row) for row in conn.execute("SELECT * FROM transactions WHERE report_id=? ORDER BY id", (report_id,))]
            timestamp = now_text()
            cur = conn.execute(
                "INSERT INTO reports(outlet_id,business_date,shift,status,created_by,created_at,updated_at,is_reversal,reverses_report_id) VALUES (?,?,?,'draft',?,?,?,1,?)",
                (report["outlet_id"], self.today(), report["shift"], actor, timestamp, timestamp, report_id),
            )
            reversal_id = cur.lastrowid
            for item in original_items:
                if item["kind"] == "stock_in":
                    kind, quantity = "reversal", -item["quantity"]
                elif item["kind"] == "usage":
                    kind, quantity = "reversal", item["quantity"]
                elif item["kind"] == "adjustment":
                    kind, quantity = "reversal", -item["quantity"]
                else:
                    kind, quantity = "reversal_sale", -item["quantity"]
                conn.execute(
                    "INSERT INTO transactions(report_id,kind,material_id,quantity,amount,payment_method,product_name,wrapping_type,counted_quantity,ref_transaction_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (reversal_id, kind, item["material_id"], quantity, -item["amount"], item["payment_method"], item["product_name"], item["wrapping_type"], item["counted_quantity"], item["id"], timestamp),
                )
            conn.execute("UPDATE reports SET status='posted',posted_at=?,updated_at=? WHERE id=?", (timestamp, timestamp, reversal_id))
            conn.execute(
                "UPDATE reports SET status='cancelled',cancellation_approved_by=?,cancellation_approval_reason=?,cancelled_at=?,updated_at=? WHERE id=?",
                (actor, reason, timestamp, timestamp, report_id),
            )
            self._audit(conn, "report", report_id, report["outlet_id"], report["shift"], self.today(), "report.cancellation_approved", actor, reason, {"reversal_report_id": reversal_id})
            self._audit(conn, "report", reversal_id, report["outlet_id"], report["shift"], self.today(), "report.reversed", actor, reason, {"original_report_id": report_id})
        return self.get_report(actor, reversal_id)

    def _period(self, kind, period):
        if kind == "weekly":
            year, week = int(period["year"]), int(period["week"])
            start = date.fromisocalendar(year, week, 1)
            end = date.fromisocalendar(year, week, 7)
        elif kind == "monthly":
            year, month = int(period["year"]), int(period["month"])
            start = date(year, month, 1)
            next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
            end = next_month - timedelta(days=1)
        elif kind == "daily":
            start = end = date.fromisoformat(str(period.get("date") or period.get("day")))
        else:
            raise ValueError("Jenis rekap harus daily, weekly, atau monthly")
        return start.isoformat(), end.isoformat()

    def summary(self, kind, period, outlet_id=None, shift=None):
        start, end = self._period(kind, period)
        outlet_id = int(outlet_id) if outlet_id not in (None, "", "all") else None
        shift = str(shift).lower() if shift not in (None, "", "all") else None
        with self.db.connect() as conn:
            material_rows = [dict(row) for row in conn.execute("SELECT id,name,unit FROM materials WHERE active=1 ORDER BY name")]
            outlet_names = {row["id"]: row["name"] for row in conn.execute("SELECT id,name FROM outlets")}
            rows = [dict(row) for row in conn.execute(
                "SELECT t.*,r.outlet_id,r.business_date,r.shift,r.status AS report_status,r.is_reversal,r.reverses_report_id,m.name AS material_name,m.unit AS material_unit "
                "FROM transactions t JOIN reports r ON r.id=t.report_id LEFT JOIN materials m ON m.id=t.material_id "
                "WHERE r.status IN ('posted','cancellation_requested','cancelled') ORDER BY r.business_date,t.id"
            )]
            audit_rows = self._audit_rows(conn, start, end, outlet_id, shift)

        def in_scope(row):
            return start <= row["business_date"] <= end and (outlet_id is None or row["outlet_id"] == outlet_id) and (shift is None or row["shift"] == shift)

        def stock_delta(row):
            if row["kind"] == "stock_in":
                return row["quantity"]
            if row["kind"] == "usage":
                return -row["quantity"]
            if row["kind"] in {"adjustment", "reversal"}:
                return row["quantity"]
            return 0

        active_rows = [row for row in rows if row["report_status"] in {"posted", "cancellation_requested"} and not row["is_reversal"] and in_scope(row)]
        ledger_rows = [row for row in rows if in_scope(row)]
        totals = {
            "sales": 0,
            "payments": {},
            "stock_in": 0,
            "usage": 0,
            "stock_out": 0,
            "wrapping": 0,
            "wrapping_koli": {},
            "wrapping_sales": {},
            "accessories": 0,
            "accessory_sales": {},
            "reversal": 0,
            "variance": 0,
            "discrepancy_events": 0,
        }
        per_material = {row["id"]: {"material_id": row["id"], "material": row["name"], "unit": row["unit"], "opening": 0, "stock_in": 0, "used": 0, "ending": 0, "variance": 0, "reversal": 0} for row in material_rows}
        sales_by_day = {}
        for row in active_rows:
            kind = row["kind"]
            day = row["business_date"]
            sales_by_day.setdefault(day, {"date": day, "sales": 0, "usage": 0, "stock_in": 0, "stock_out": 0, "variance": 0})
            if kind == "stock_in":
                totals["stock_in"] += row["quantity"]
                sales_by_day[day]["stock_in"] += row["quantity"]
                if row["material_id"] in per_material:
                    per_material[row["material_id"]]["stock_in"] += row["quantity"]
            elif kind == "usage":
                totals["usage"] += row["quantity"]
                totals["stock_out"] += row["quantity"]
                sales_by_day[day]["usage"] += row["quantity"]
                sales_by_day[day]["stock_out"] += row["quantity"]
                if row["material_id"] in per_material:
                    per_material[row["material_id"]]["used"] += row["quantity"]
            elif kind == "adjustment":
                if row["quantity"]:
                    totals["variance"] += row["quantity"]
                    totals["discrepancy_events"] += 1
                    sales_by_day[day]["variance"] += row["quantity"]
                if row["material_id"] in per_material:
                    per_material[row["material_id"]]["variance"] += row["quantity"]
            elif kind in {"wrapping_sale", "accessory_sale"}:
                totals["sales"] += row["amount"]
                sales_by_day[day]["sales"] += row["amount"]
                payment = row["payment_method"] or "lainnya"
                totals["payments"][payment] = totals["payments"].get(payment, 0) + row["amount"]
                if kind == "wrapping_sale":
                    name = row["wrapping_type"] or row["product_name"] or "Lainnya"
                    totals["wrapping"] += row["amount"]
                    totals["wrapping_koli"][name] = totals["wrapping_koli"].get(name, 0) + row["quantity"]
                    totals["wrapping_sales"][name] = totals["wrapping_sales"].get(name, 0) + row["amount"]
                else:
                    name = row["product_name"] or "Accessories"
                    totals["accessories"] += row["amount"]
                    totals["accessory_sales"][name] = totals["accessory_sales"].get(name, 0) + row["amount"]
                    totals["accessories_qty"] = totals.get("accessories_qty", 0) + row["quantity"]

        outlets_for_balance = {outlet_id} if outlet_id else set(outlet_names)
        for row in rows:
            if row["outlet_id"] not in outlets_for_balance or row["business_date"] >= start:
                continue
            if shift is not None:
                # Opening stock is the outlet balance at week/month start, across all shifts.
                pass
            if row["material_id"] in per_material:
                per_material[row["material_id"]]["opening"] += stock_delta(row)
        for row in ledger_rows:
            if row["material_id"] not in per_material:
                continue
            delta = stock_delta(row)
            per_material[row["material_id"]]["ending"] += delta
            if row["kind"] == "reversal":
                per_material[row["material_id"]]["reversal"] += delta
                totals["reversal"] += abs(row["quantity"])
                per_material[row["material_id"]]["variance"] += delta
                totals["variance"] += delta
                totals["discrepancy_events"] += 1
                day = row["business_date"]
                sales_by_day.setdefault(day, {"date": day, "sales": 0, "usage": 0, "stock_in": 0, "stock_out": 0, "variance": 0})
                sales_by_day[day]["variance"] += delta
            elif row["kind"] == "adjustment":
                # Adjustments from active rows were added above; ending is ledger-based.
                pass
        for row in per_material.values():
            # The period's opening is independent of shift; ending then follows only scoped ledger activity.
            row["ending"] += row["opening"]
        materials = []
        for row in per_material.values():
            materials.append({key: numeric(value) if isinstance(value, (float, int)) else value for key, value in row.items()})
        days = []
        cursor = date.fromisoformat(start)
        last = date.fromisoformat(end)
        while cursor <= last:
            day = cursor.isoformat()
            days.append(sales_by_day.get(day, {"date": day, "sales": 0, "usage": 0, "stock_in": 0, "stock_out": 0, "variance": 0}))
            cursor = date.fromordinal(cursor.toordinal() + 1)
        weekly_sales = {}
        for item in days:
            iso = date.fromisoformat(item["date"]).isocalendar()
            key = f"{iso.year}-W{iso.week:02d}"
            weekly_sales[key] = weekly_sales.get(key, 0) + item["sales"]
        top_used = max(materials, key=lambda row: row["used"], default=None)
        totals = {key: ({k: numeric(v) for k, v in value.items()} if isinstance(value, dict) else numeric(value) if isinstance(value, (float, int)) else value) for key, value in totals.items()}
        total_payments = totals["sales"]
        return {
            "kind": kind,
            "start": start,
            "end": end,
            "outlet_id": outlet_id,
            "outlet_name": outlet_names.get(outlet_id, "Semua Outlet") if outlet_id else "Semua Outlet",
            "shift": shift or "Semua Shift",
            "totals": totals,
            "payment_total": total_payments,
            "total_sales": totals["sales"],
            "materials": materials,
            "top_used": top_used,
            "days": days,
            "weekly_sales": [{"week": week, "sales": numeric(amount)} for week, amount in weekly_sales.items()],
            "audit": audit_rows,
        }

    def _audit_rows(self, conn, start=None, end=None, outlet_id=None, shift=None):
        clauses, params = [], []
        if start:
            clauses.append("event_date>=?")
            params.append(start)
        if end:
            clauses.append("event_date<=?")
            params.append(end)
        if outlet_id:
            clauses.append("outlet_id=?")
            params.append(int(outlet_id))
        if shift:
            clauses.append("shift=?")
            params.append(shift)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return [dict(row) for row in conn.execute("SELECT * FROM audit_events" + where + " ORDER BY created_at DESC,id DESC LIMIT 1000", params)]

    def audit_history(self, start=None, end=None, outlet_id=None, shift=None, actor="admin"):
        self._require(actor, OPERATORS | {"viewer"})
        with self.db.connect() as conn:
            return self._audit_rows(conn, start, end, outlet_id, shift)

    def stock_report(self, actor, outlet_id=None):
        self._require(actor, OPERATORS | {"viewer"})
        summary = self.summary("daily", {"date": self.today()}, outlet_id=outlet_id)
        return summary["materials"]

    def opname_history(self, actor, start=None, end=None, outlet_id=None, shift=None):
        self._require(actor, OPERATORS | {"viewer"})
        clauses = ["r.status='posted'", "r.is_reversal=0", "t.kind='adjustment'", "t.counted_quantity IS NOT NULL"]
        params = []
        if start:
            date.fromisoformat(str(start))
            clauses.append("r.business_date>=?")
            params.append(str(start))
        if end:
            date.fromisoformat(str(end))
            clauses.append("r.business_date<=?")
            params.append(str(end))
        if outlet_id not in (None, "", "all"):
            clauses.append("r.outlet_id=?")
            params.append(int(outlet_id))
        if shift not in (None, "", "all"):
            clauses.append("r.shift=?")
            params.append(str(shift))
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT t.id,t.report_id,t.material_id,m.name AS material_name,m.unit AS material_unit,t.quantity,t.counted_quantity,"
                "r.outlet_id,o.name AS outlet_name,r.business_date,r.shift,r.created_by "
                "FROM transactions t JOIN reports r ON r.id=t.report_id JOIN materials m ON m.id=t.material_id JOIN outlets o ON o.id=r.outlet_id WHERE "
                + " AND ".join(clauses) + " ORDER BY r.business_date DESC,t.id DESC",
                params,
            )
            return [{key: numeric(value) if key in {"quantity", "counted_quantity"} and value is not None else value for key, value in dict(row).items()} for row in rows]

    def transaction_history(self, actor, filters=None):
        self._require(actor, OPERATORS | {"viewer"})
        filters = filters or {}
        clauses, params = [], []
        for key, column in [("outlet_id", "r.outlet_id"), ("shift", "r.shift"), ("start", "r.business_date >="), ("end", "r.business_date <=")]:
            value = filters.get(key)
            if value not in (None, "", "all"):
                if key in {"start", "end"}:
                    date.fromisoformat(str(value))
                operator = "=" if key in {"outlet_id", "shift"} else ""
                clauses.append(f"{column}{operator}?")
                params.append(int(value) if key == "outlet_id" else str(value))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT t.id AS transaction_id,t.report_id,t.kind,t.material_id,m.name AS material_name,m.unit AS material_unit,"
                "t.quantity,t.counted_quantity,t.amount,t.payment_method,t.product_name,t.wrapping_type,t.ref_transaction_id,"
                "r.outlet_id,o.name AS outlet_name,r.business_date,r.shift,r.status AS report_status,r.is_reversal,r.created_by "
                "FROM transactions t JOIN reports r ON r.id=t.report_id JOIN outlets o ON o.id=r.outlet_id "
                "LEFT JOIN materials m ON m.id=t.material_id" + where + " ORDER BY r.business_date DESC,t.id DESC LIMIT 2000",
                params,
            )
            result = []
            for row in rows:
                item = dict(row)
                for key in ("quantity", "counted_quantity"):
                    if item[key] is not None:
                        item[key] = numeric(item[key])
                result.append(item)
            return result
