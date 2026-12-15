# StockGuard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a single local web app for material inventory, sales, reports, audit, role-based report management, and PDF/print/XLSX exports.

**Architecture:** Python standard-library HTTP server with SQLite persistence and a modular domain/service layer. A vanilla JavaScript single-page frontend uses the same API and database for all operational forms and reports.

**Tech Stack:** Python 3.14 standard library, SQLite, HTML, CSS, JavaScript, unittest.

**Spec:** `docs/superpowers/specs/2026-12-15-stockguard-design.md`

## Global Constraints

- Do not add runtime dependencies.
- Treat posted transactions as immutable; cancellation writes reversal transactions and audit events.
- Weekly periods use ISO weeks (Monday through Sunday).
- Monthly/weekly material totals use source transactions, never summed daily ending stock.
- Active report totals exclude cancelled reports and reversal reports.
- All report filters (outlet, shift, period) must also be used for exports.
- Every destructive action requires confirmation and records actor, timestamp, and reason.

## Review Focus

- A report spanning a week/month boundary must include only transactions inside the selected range; cover with `test_weekly_and_monthly_period_boundaries`.
- A cancellation reversal must restore material stock without inflating active sales; cover with `test_cancelled_report_reverses_stock_and_is_excluded_from_active_totals`.
- A viewer/operator must not perform admin-only deletion or approve cancellation; cover with `test_role_permissions_block_forbidden_report_actions`.
- Same-period reports across outlets/shifts must not leak into filtered summaries; cover with `test_outlet_and_shift_filters_are_isolated`.
- Exported PDF/XLSX must reflect the same filtered records as the report API; cover with `test_pdf_and_xlsx_exports_apply_outlet_and_shift_filters` and `test_opname_history_and_export_include_filtered_physical_count`.

---

### Task 1: Inventory ledger and report lifecycle

**Files:**
- Create: `stockguard/storage.py`
- Create: `stockguard/domain.py`
- Create: `tests/test_domain.py`
- Modify: `docs/superpowers/specs/2026-12-15-stockguard-design.md`

**Interfaces:**
- Produces `Database(path)`, `Database.initialize()`, `Database.connect()`.
- Produces `StockGuard(database, clock=None)` with `create_report`, `get_report`, `save_draft`, `post_report`, `delete_draft`, `request_cancellation`, `approve_cancellation`, `summary`, and `audit_history` methods.
- `create_report(actor, payload)` accepts `outlet_id`, `business_date`, `shift`, and `items`; each item has `kind`, optional `material_id`, `quantity`, `amount`, `payment_method`, `product_name`, and `wrapping_type`.
- `summary(kind, period, outlet_id=None, shift=None)` returns period metadata, filtered transaction totals, per-material movement/opening/ending/variance, and audit events.

- [x] **Step 1: Write failing domain tests** for source-transaction totals, ISO week/month boundaries, outlet/shift filters, immutable posting, draft deletion audit, cancellation approval/reversal, and role restrictions.
- [x] **Step 2: Run `python3 -m unittest tests.test_domain -v`** and confirm failures are due to missing domain behavior.
- [x] **Step 3: Implement SQLite schema and domain services** for users, outlets, materials, reports, items, stock movements, and audit log. Seed one outlet, sample materials, and an admin account.
- [x] **Step 4: Run `python3 -m unittest tests.test_domain -v`** and confirm all domain cases pass.
- [x] **Step 5: Commit** as `build inventory ledger and report lifecycle`.

### Task 2: Authenticated HTTP API and export generation

**Files:**
- Create: `server.py`
- Create: `stockguard/exports.py`
- Create: `tests/test_http.py`
- Create: `tests/test_exports.py`
- Modify: `stockguard/domain.py`

**Interfaces:**
- Produces `create_server(database_path, host, port)` and JSON routes for session, bootstrap, materials, reports, summaries, audit, users, and exports.
- Produces `render_pdf(title, outlet, period, shift, creator, generated_at, rows, summary)` and `render_xlsx(title, rows, summary)` returning bytes.
- Uses authenticated role from session; export routes call the same `StockGuard.summary` used by UI.

- [x] **Step 1: Write failing API/export tests** for login/session, report CRUD/post/cancel permissions, JSON summaries, filtered PDF, and valid XLSX ZIP contents.
- [x] **Step 2: Run `python3 -m unittest tests.test_http tests.test_exports -v`** and confirm missing API/export behavior fails.
- [x] **Step 3: Implement HTTP routing, session auth, role checks, PDF generation, and XLSX generation** with standard-library modules only.
- [x] **Step 4: Run `python3 -m unittest tests.test_http tests.test_exports -v`** and confirm they pass.
- [x] **Step 5: Commit** as `add authenticated API and report exports`.

### Task 3: Operational and reporting interface

**Files:**
- Create: `static/index.html`
- Create: `static/styles.css`
- Create: `static/app.js`
- Modify: `server.py`
- Create: `tests/test_static.py`

**Interfaces:**
- Frontend requests `/api/bootstrap`, `/api/materials`, `/api/reports`, `/api/summary`, `/api/audit`, and `/api/export`.
- Navigation renders all 14 requested menu entries. Report pages provide period/outlet/shift filters, summaries, material table, audit list, charts, and PDF/print/Excel controls.
- Operational pages provide material, stock-in, usage, wrapping/accessory sales, daily report, stock opname, user, and settings workflows.

- [x] **Step 1: Write failing static interface checks** for all navigation entries, report filters, export options, confirmation prompts, and chart canvases.
- [x] **Step 2: Run `python3 -m unittest tests.test_static -v`** and confirm the frontend files are missing.
- [x] **Step 3: Implement responsive Indonesian-language SPA** with role-aware actions, daily/weekly/monthly report views, transaction forms, chart rendering, and confirmation dialogs.
- [x] **Step 4: Run `python3 -m unittest tests.test_static -v`** and confirm the checks pass.
- [x] **Step 5: Commit** as `build StockGuard operations and reports UI`.

### Task 4: End-to-end regression and run documentation

**Files:**
- Create: `README.md`
- Create: `tests/test_regression.py`
- Modify: `tests/test_domain.py`
- Modify: `tests/test_http.py`
- Modify: `tests/test_exports.py`

**Interfaces:**
- `python3 server.py` starts the app on `127.0.0.1:8000`, creates `stockguard.db`, and documents the initial admin credentials and password override.
- Regression tests exercise daily posting through weekly/monthly reporting, cancellation/reversal, role checks, and matching filtered exports.

- [x] **Step 1: Write end-to-end regression tests** for date scoping, no double counting, reversal accounting, access control, and matching exports.
- [x] **Step 2: Run `python3 -m unittest discover -s tests -v`** and confirm the new workflow test fails if any stage is missing.
- [x] **Step 3: Complete README run/setup instructions** and fix any regression exposed by the workflow.
- [x] **Step 4: Run `python3 -m unittest discover -s tests -v`** and confirm the full suite passes.
- [x] **Step 5: Commit** as `document and verify StockGuard workflows`.

## Closing Verification

- Run `python3 -m unittest discover -s tests -v` (Expected: all tests pass).
- Run `python3 -m py_compile server.py stockguard/*.py` (Expected: no syntax errors).
- Start the server, call `/api/health`, and confirm HTTP 200 before stopping it.

---

## Self-Review

- Spec coverage: all 14 menu sections, period/filter reports, source transaction accounting, cancellation/reversal, audit, exports, and regression scenarios map to Tasks 1-4.
- Review focus cases have named tests in Tasks 1, 2, and 4.
- Interfaces use standard-library types and avoid any third-party runtime dependency.
- Scope stays in one local application and one SQLite database.
