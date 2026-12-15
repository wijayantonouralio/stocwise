"""SQLite storage for the single-process StockGuard application."""

from pathlib import Path
import sqlite3


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','supervisor','operator','viewer')),
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outlets (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS materials (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    unit TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY,
    outlet_id INTEGER NOT NULL REFERENCES outlets(id),
    business_date TEXT NOT NULL,
    shift TEXT NOT NULL CHECK (shift IN ('pagi','siang','malam')),
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','posted','cancellation_requested','cancelled')),
    created_by TEXT NOT NULL REFERENCES users(username),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    posted_at TEXT,
    is_reversal INTEGER NOT NULL DEFAULT 0,
    reverses_report_id INTEGER REFERENCES reports(id),
    cancellation_requested_by TEXT,
    cancellation_reason TEXT,
    cancellation_approved_by TEXT,
    cancellation_approval_reason TEXT,
    cancelled_at TEXT
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    report_id INTEGER NOT NULL REFERENCES reports(id),
    kind TEXT NOT NULL,
    material_id INTEGER REFERENCES materials(id),
    quantity REAL NOT NULL DEFAULT 0,
    amount INTEGER NOT NULL DEFAULT 0,
    payment_method TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL DEFAULT '',
    wrapping_type TEXT NOT NULL DEFAULT '',
    counted_quantity REAL,
    ref_transaction_id INTEGER REFERENCES transactions(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    outlet_id INTEGER REFERENCES outlets(id),
    shift TEXT NOT NULL DEFAULT '',
    event_date TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_period ON reports(outlet_id, business_date, shift, status);
CREATE INDEX IF NOT EXISTS idx_transactions_report ON transactions(report_id, kind);
CREATE INDEX IF NOT EXISTS idx_audit_period ON audit_events(event_date, outlet_id, shift);
CREATE TRIGGER IF NOT EXISTS transactions_insert_only_draft
BEFORE INSERT ON transactions
WHEN (SELECT status FROM reports WHERE id=NEW.report_id) <> 'draft'
BEGIN SELECT RAISE(ABORT, 'transactions can only be added to draft reports'); END;
CREATE TRIGGER IF NOT EXISTS transactions_update_only_draft
BEFORE UPDATE ON transactions
WHEN (SELECT status FROM reports WHERE id=OLD.report_id) <> 'draft'
BEGIN SELECT RAISE(ABORT, 'posted transactions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS transactions_delete_only_draft
BEFORE DELETE ON transactions
WHEN (SELECT status FROM reports WHERE id=OLD.report_id) <> 'draft'
BEGIN SELECT RAISE(ABORT, 'posted transactions cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS reports_delete_only_draft
BEFORE DELETE ON reports
WHEN OLD.status <> 'draft'
BEGIN SELECT RAISE(ABORT, 'posted reports cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS reports_core_fields_immutable
BEFORE UPDATE OF outlet_id,business_date,shift,created_by,is_reversal,reverses_report_id ON reports
WHEN OLD.status <> 'draft'
BEGIN SELECT RAISE(ABORT, 'posted report fields are immutable'); END;
CREATE TRIGGER IF NOT EXISTS reports_status_transitions
BEFORE UPDATE OF status ON reports
WHEN OLD.status <> NEW.status AND NOT (
    (OLD.status='draft' AND NEW.status='posted') OR
    (OLD.status='posted' AND NEW.status='cancellation_requested') OR
    (OLD.status='cancellation_requested' AND NEW.status='cancelled')
)
BEGIN SELECT RAISE(ABORT, 'invalid report status transition'); END;
"""


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, traceback):
        try:
            return super().__exit__(exc_type, exc, traceback)
        finally:
            self.close()


class Database:
    def __init__(self, path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=15, factory=ClosingConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    def initialize(self):
        with self.connect() as conn:
            conn.executescript(SCHEMA)
