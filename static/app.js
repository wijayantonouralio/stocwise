"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
const page = $("#page-content");
const today = new Date();
const isoToday = [today.getFullYear(), String(today.getMonth() + 1).padStart(2, "0"), String(today.getDate()).padStart(2, "0")].join("-");
const isoWeek = (() => {
  const d = new Date(Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()));
  d.setUTCDate(d.getUTCDate() + 4 - (d.getUTCDay() || 7));
  const yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
  return { year: d.getUTCFullYear(), week: Math.ceil((((d - yearStart) / 86400000) + 1) / 7) };
})();

const state = {
  user: null,
  outlets: [],
  materials: [],
  view: "dashboard",
  weekly: { year: isoWeek.year, week: isoWeek.week, outlet: "", shift: "" },
  monthly: { year: today.getFullYear(), month: today.getMonth() + 1, outlet: "", shift: "" },
  opname: { start: `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-01`, end: isoToday, outlet: "", shift: "" },
  audit: { start: `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-01`, end: isoToday, outlet: "", shift: "" },
  dailyDate: isoToday,
  dailyFilters: { outlet: "", shift: "" },
  reports: [],
  editingReport: null,
  reportItems: [{ kind: "stock_in", material_id: "", name: "", quantity: "", amount: "", payment_method: "cash", counted_quantity: "" }],
};

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
}

function money(value) {
  return new Intl.NumberFormat("id-ID", { style: "currency", currency: "IDR", maximumFractionDigits: 0 }).format(Number(value || 0));
}

function qty(value) {
  return new Intl.NumberFormat("id-ID", { maximumFractionDigits: 3 }).format(Number(value || 0));
}

function quantityControl(inputMarkup) {
  return `<div class="quantity-control">${inputMarkup}<div class="quantity-stepper" role="group" aria-label="Tambah atau kurangi jumlah">
    <button type="button" data-quantity-change="-1" aria-label="Kurangi jumlah">−</button>
    <select data-quantity-step aria-label="Pilih pecahan jumlah"><option value="0.25">¼</option><option value="0.5">½</option><option value="0.75">¾</option></select>
    <button type="button" data-quantity-change="1" aria-label="Tambah jumlah">+</button>
  </div></div>`;
}

function dateLabel(value) {
  if (!value) return "—";
  const date = new Date(`${value}T00:00:00`);
  return new Intl.DateTimeFormat("id-ID", { day: "2-digit", month: "short", year: "numeric" }).format(date);
}

function roleLabel(role) {
  return ({ admin: "Admin", supervisor: "Supervisor", operator: "Operator", viewer: "Viewer" })[role] || role;
}

function isManager() {
  return state.user && ["admin", "supervisor"].includes(state.user.role);
}

function canOperate() {
  return state.user && state.user.role !== "viewer";
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const contentType = response.headers.get("Content-Type") || "";
  const payload = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) throw new Error(payload && payload.error ? payload.error : `Permintaan gagal (${response.status})`);
  return payload;
}

function toast(message, error = false) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.toggle("error", error);
  element.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => element.classList.remove("show"), 3200);
}

function showLogin(message = "") {
  $("#login-screen").hidden = false;
  $("#app-shell").hidden = true;
  $("#login-error").textContent = message;
}

function showApp() {
  $("#login-screen").hidden = true;
  $("#app-shell").hidden = false;
  $("#user-name").textContent = state.user.full_name;
  $("#user-role").textContent = roleLabel(state.user.role);
  $("#user-avatar").textContent = (state.user.full_name || "S").trim().charAt(0).toUpperCase();
  render();
}

function pageHeading(title, description, actions = "") {
  return `<div class="page-heading"><div><p class="eyebrow">STOCKGUARD / OPERASIONAL</p><h1>${esc(title)}</h1><p>${esc(description)}</p></div>${actions ? `<div class="toolbar-actions">${actions}</div>` : ""}</div>`;
}

function outletsOptions(selected = "", includeAll = true) {
  const all = includeAll ? `<option value="" ${selected === "" ? "selected" : ""}>Semua Outlet</option>` : "";
  return `${all}${state.outlets.map((outlet) => `<option value="${outlet.id}" ${String(selected) === String(outlet.id) ? "selected" : ""}>${esc(outlet.name)}</option>`).join("")}`;
}

function materialOptions(selected = "") {
  return `<option value="">Pilih material</option>${state.materials.map((material) => `<option value="${material.id}" ${String(selected) === String(material.id) ? "selected" : ""}>${esc(material.name)} (${esc(material.unit)})</option>`).join("")}`;
}

function shiftOptions(selected = "", all = true) {
  return `${all ? `<option value="" ${!selected ? "selected" : ""}>Semua Shift</option>` : ""}${["pagi", "siang", "malam"].map((shift) => `<option value="${shift}" ${selected === shift ? "selected" : ""}>${shift[0].toUpperCase()}${shift.slice(1)}</option>`).join("")}`;
}

function exportButtons(kind, extra = "") {
  return `<button class="button secondary" type="button" data-export="pdf" data-kind="${kind}" ${extra}>↓ PDF</button><button class="button secondary" type="button" data-print>▣ Print laporan</button><button class="button secondary" type="button" data-export="xlsx" data-kind="${kind}" ${extra}>↓ Excel</button>`;
}

function permissionNotice() {
  return `<div class="notice"><span>ⓘ</span><div><strong>Akses hanya baca.</strong> Peran ${esc(roleLabel(state.user.role))} dapat melihat dan mengunduh laporan, tetapi tidak dapat mengubah transaksi.</div></div>`;
}

function metricCard(label, value, note, variant = "metric-green", icon = "•") {
  return `<article class="card metric-card ${variant}"><div class="metric-top"><span>${esc(label)}</span><span class="metric-icon">${icon}</span></div><div class="metric-value">${value}</div><div class="metric-note">${esc(note || "")}</div></article>`;
}

function reportMetrics(data) {
  const totals = data.totals || {};
  const payments = Object.keys(totals.payments || {}).length;
  return `<div class="grid cards">
    ${metricCard("Total penjualan", money(totals.sales), `${dateLabel(data.start)} – ${dateLabel(data.end)}`, "metric-green", "↗")}
    ${metricCard("Total pembayaran", money(data.payment_total ?? totals.sales), `${payments} metode pembayaran`, "metric-blue", "◇")}
    ${metricCard("Penjualan wrapping", money(totals.wrapping), `${Object.keys(totals.wrapping_koli || {}).length} jenis wrapping`, "metric-amber", "▱")}
    ${metricCard("Penjualan accessories", money(totals.accessories), `${qty(totals.accessories_qty)} pcs terjual`, "metric-rose", "◈")}
    ${metricCard("Total barang masuk", qty(totals.stock_in), "Akumulasi transaksi periode terpilih", "metric-blue", "↓")}
    ${metricCard("Total pemakaian", qty(totals.usage), "Material terpakai selama periode", "metric-amber", "↗")}
    ${metricCard("Total selisih stok", qty(totals.variance), `${totals.discrepancy_events || 0} kejadian selisih`, "metric-rose", "±")}
    ${metricCard("Kejadian audit", qty((data.audit || []).length), "Termasuk posting dan reversal", "metric-green", "◉")}
  </div>`;
}

function materialTable(rows, monthly = false) {
  if (!rows || !rows.length) return `<div class="empty-state"><b>Belum ada data material</b>Tambahkan material atau transaksi stok untuk melihat rekap.</div>`;
  const headings = monthly
    ? ["Material", "Total Masuk", "Total Terpakai", "Stok Akhir", "Total Selisih"]
    : ["Material", "Stok Awal", "Barang Masuk", "Pemakaian", "Stok Akhir", "Selisih"];
  return `<div class="table-wrap"><table><thead><tr>${headings.map((heading) => `<th>${heading}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>
    <td><strong>${esc(row.material)}</strong><div class="text-small muted">${esc(row.unit)}</div></td>
    ${monthly ? `<td class="number">${qty(row.stock_in)}</td><td class="number">${qty(row.used)}</td><td class="number"><strong>${qty(row.ending)}</strong></td><td class="number">${qty(row.variance)}</td>` : `<td class="number">${qty(row.opening)}</td><td class="number">${qty(row.stock_in)}</td><td class="number">${qty(row.used)}</td><td class="number"><strong>${qty(row.ending)}</strong></td><td class="number">${qty(row.variance)}</td>`}
    </tr>`).join("")}</tbody></table></div>`;
}

function breakdownTable(title, values, firstLabel, amountLabel = "Jumlah") {
  const entries = Object.entries(values || {});
  const currency = /penjualan|pembayaran/i.test(amountLabel);
  return `<section class="card panel"><div class="card-header"><div><h2>${esc(title)}</h2><p>Akumulasi transaksi pada filter aktif</p></div></div>${entries.length ? `<div class="table-wrap"><table><thead><tr><th>${esc(firstLabel)}</th><th class="number">${esc(amountLabel)}</th></tr></thead><tbody>${entries.map(([name, value]) => `<tr><td>${esc(name)}</td><td class="number">${typeof value === "number" ? (currency ? money(value) : qty(value)) : esc(value)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty-state">Belum ada transaksi pada periode ini.</div>`}</section>`;
}

function auditTable(rows) {
  if (!rows || !rows.length) return `<div class="empty-state"><b>Belum ada aktivitas audit</b>Riwayat akan tampil setelah transaksi dicatat.</div>`;
  return `<div class="table-wrap"><table><thead><tr><th>Waktu</th><th>Aktivitas</th><th>Pengguna</th><th>Alasan / Detail</th></tr></thead><tbody>${rows.map((row) => {
    let details = row.reason || "—";
    try { const parsed = JSON.parse(row.details || "{}"); if (!details && Object.keys(parsed).length) details = JSON.stringify(parsed); } catch (_) { /* keep reason */ }
    return `<tr><td>${esc(row.created_at || row.event_date)}</td><td><strong>${esc(row.action)}</strong></td><td>${esc(row.actor)}</td><td>${esc(details)}</td></tr>`;
  }).join("")}</tbody></table></div>`;
}

async function fetchSummary(kind, filter) {
  const params = new URLSearchParams({ kind });
  for (const [key, value] of Object.entries(filter)) if (value !== "" && value != null) params.set(key, value);
  return api(`/api/summary?${params.toString()}`);
}

function reportFilters(kind, filter) {
  if (kind === "weekly") return `<form id="weekly-filter" class="card filter-card">
    <div class="field"><label for="weekly-week">Minggu ISO</label><input id="weekly-week" name="week" type="number" min="1" max="53" value="${filter.week}" required></div>
    <div class="field"><label for="weekly-year">Tahun</label><input id="weekly-year" name="year" type="number" min="2000" max="2200" value="${filter.year}" required></div>
    <div class="field"><label for="weekly-outlet">Outlet</label><select id="weekly-outlet" name="outlet_id">${outletsOptions(filter.outlet)}</select></div>
    <div class="field"><label for="weekly-shift">Shift</label><select id="weekly-shift" name="shift">${shiftOptions(filter.shift)}</select></div>
    <button class="button primary" type="submit">Tampilkan rekap</button>
  </form>`;
  return `<form id="monthly-filter" class="card filter-card">
    <div class="field"><label for="monthly-month">Bulan</label><select id="monthly-month" name="month">${Array.from({ length: 12 }, (_, index) => `<option value="${index + 1}" ${Number(filter.month) === index + 1 ? "selected" : ""}>${new Intl.DateTimeFormat("id-ID", { month: "long" }).format(new Date(2025, index, 1))}</option>`).join("")}</select></div>
    <div class="field"><label for="monthly-year">Tahun</label><input id="monthly-year" name="year" type="number" min="2000" max="2200" value="${filter.year}" required></div>
    <div class="field"><label for="monthly-outlet">Outlet</label><select id="monthly-outlet" name="outlet_id">${outletsOptions(filter.outlet)}</select></div>
    <div class="field"><label for="monthly-shift">Shift</label><select id="monthly-shift" name="shift">${shiftOptions(filter.shift)}</select></div>
    <button class="button primary" type="submit">Tampilkan rekap</button>
  </form>`;
}

function chartMarkup() {
  return `<div class="charts-grid panel">
    <article class="card chart-card"><div class="card-header"><div><h2>Penjualan setiap hari</h2><p>Nilai penjualan per tanggal</p></div></div><canvas id="monthly-sales-chart" aria-label="Grafik penjualan setiap hari"></canvas></article>
    <article class="card chart-card"><div class="card-header"><div><h2>Pemakaian material setiap hari</h2><p>Jumlah material yang dipakai</p></div></div><canvas id="monthly-usage-chart" aria-label="Grafik pemakaian material setiap hari"></canvas></article>
    <article class="card chart-card"><div class="card-header"><div><h2>Barang masuk dan keluar</h2><p>Pergerakan stok per tanggal</p></div></div><canvas id="monthly-in-out-chart" aria-label="Grafik barang masuk dan keluar"></canvas><div class="chart-legend"><span><i class="legend-dot"></i>Barang masuk</span><span><i class="legend-dot alt"></i>Pemakaian</span></div></article>
    <article class="card chart-card"><div class="card-header"><div><h2>Penjualan antar minggu</h2><p>Perbandingan nilai penjualan</p></div></div><canvas id="monthly-weekly-sales-chart" aria-label="Grafik penjualan antar minggu"></canvas></article>
    <article class="card chart-card wide-chart"><div class="card-header"><div><h2>Tren selisih stok</h2><p>Perubahan selisih hasil opname per hari</p></div></div><canvas id="monthly-variance-chart" aria-label="Grafik tren selisih stok"></canvas></article>
  </div>`;
}

async function renderPeriodReport(kind) {
  const filter = kind === "weekly" ? state.weekly : state.monthly;
  const title = kind === "weekly" ? "Rekap Mingguan" : "Rekap Bulanan";
  const description = kind === "weekly" ? "Ringkasan transaksi dan pergerakan stok berdasarkan minggu ISO." : "Akumulasi laporan harian dari transaksi asli dalam satu bulan.";
  const filterParams = kind === "weekly"
    ? { year: filter.year, week: filter.week, outlet_id: filter.outlet, shift: filter.shift }
    : { year: filter.year, month: filter.month, outlet_id: filter.outlet, shift: filter.shift };
  const summary = await fetchSummary(kind, filterParams);
  const exportAction = exportButtons(kind);
  page.innerHTML = `${pageHeading(title, description, exportAction)}${reportFilters(kind, filter)}${reportMetrics(summary)}
    ${kind === "monthly" ? chartMarkup() : ""}
    <section class="card panel"><div class="card-header"><div><h2>Rekap material</h2><p>${dateLabel(summary.start)} – ${dateLabel(summary.end)} · ${esc(summary.outlet_name)} · ${esc(summary.shift)}</p></div><span class="pill">${summary.materials.length} material</span></div>${materialTable(summary.materials, kind === "monthly")}</section>
    <div class="grid two panel">
      ${breakdownTable("Penjualan wrapping · koli", summary.totals.wrapping_koli, "Jenis wrapping", "Total koli")}
      ${breakdownTable("Penjualan wrapping", summary.totals.wrapping_sales, "Jenis wrapping", "Total penjualan")}
      ${breakdownTable("Penjualan accessories", summary.totals.accessory_sales, "Accessories", "Total penjualan")}
      ${breakdownTable("Metode pembayaran", summary.totals.payments, "Metode", "Total pembayaran")}
    </div>
    <div class="grid two panel">
      <section class="card"><div class="card-header"><div><h2>Ringkasan pemakaian</h2><p>Akumulasi berdasarkan transaksi pemakaian</p></div></div><p>${summary.top_used ? `<strong>${esc(summary.top_used.material)}</strong> paling banyak digunakan (${qty(summary.top_used.used)} ${esc(summary.top_used.unit)}).` : "Belum ada pemakaian material pada periode ini."}</p><p class="muted text-small">Jumlah kejadian selisih stok: <strong>${summary.totals.discrepancy_events || 0}</strong></p></section>
      <section class="card"><div class="card-header"><div><h2>Riwayat audit periode</h2><p>Aktivitas posting, penghapusan draft, permintaan, dan reversal</p></div></div>${auditTable(summary.audit)}</section>
    </div>`;
  bindPeriodFilter(kind);
  if (kind === "monthly") drawMonthlyCharts(summary);
}

function bindPeriodFilter(kind) {
  const form = $(kind === "weekly" ? "#weekly-filter" : "#monthly-filter");
  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    if (kind === "weekly") state.weekly = { year: Number(data.get("year")), week: Number(data.get("week")), outlet: data.get("outlet_id"), shift: data.get("shift") };
    else state.monthly = { year: Number(data.get("year")), month: Number(data.get("month")), outlet: data.get("outlet_id"), shift: data.get("shift") };
    await render();
  });
}

function prepareCanvas(canvas) {
  if (!canvas) return null;
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.max(300, Math.floor(rect.width * ratio));
  canvas.height = Math.floor(180 * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  return { ctx, width: Math.max(300, rect.width), height: 180 };
}

function chartBase(ctx, width, height) {
  ctx.clearRect(0, 0, width, height);
  ctx.strokeStyle = "#e9f0ef";
  ctx.lineWidth = 1;
  for (let i = 0; i < 4; i++) {
    const y = 12 + i * ((height - 37) / 3);
    ctx.beginPath(); ctx.moveTo(31, y); ctx.lineTo(width - 8, y); ctx.stroke();
  }
}

function drawBars(id, labels, values, color = "#24877e") {
  const base = prepareCanvas($(`#${id}`));
  if (!base) return;
  const { ctx, width, height } = base;
  chartBase(ctx, width, height);
  const max = Math.max(1, ...values.map((value) => Number(value || 0)));
  const chartWidth = width - 44;
  const slot = chartWidth / Math.max(1, values.length);
  const barWidth = Math.min(18, Math.max(3, slot * .58));
  values.forEach((value, index) => {
    const x = 35 + index * slot + (slot - barWidth) / 2;
    const barHeight = (Number(value || 0) / max) * (height - 57);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(x, height - 27 - barHeight, barWidth, barHeight, 3);
    ctx.fill();
    if (index % Math.max(1, Math.ceil(labels.length / 8)) === 0 || index === labels.length - 1) {
      ctx.fillStyle = "#7b9191"; ctx.font = "9px sans-serif"; ctx.textAlign = "center";
      ctx.fillText(String(labels[index]).slice(-5), x + barWidth / 2, height - 8);
    }
  });
}

function drawGroupedBars(id, labels, first, second) {
  const base = prepareCanvas($(`#${id}`));
  if (!base) return;
  const { ctx, width, height } = base;
  chartBase(ctx, width, height);
  const max = Math.max(1, ...first, ...second);
  const slot = (width - 44) / Math.max(1, labels.length);
  const barWidth = Math.min(9, Math.max(2, slot * .3));
  labels.forEach((label, index) => {
    [[first[index], "#24877e", -barWidth / 2], [second[index], "#dfa865", barWidth / 2]].forEach(([value, color, offset]) => {
      const x = 35 + index * slot + slot / 2 + offset;
      const barHeight = (Number(value || 0) / max) * (height - 57);
      ctx.fillStyle = color; ctx.beginPath(); ctx.roundRect(x, height - 27 - barHeight, barWidth, barHeight, 2); ctx.fill();
    });
    if (index % Math.max(1, Math.ceil(labels.length / 8)) === 0 || index === labels.length - 1) {
      ctx.fillStyle = "#7b9191"; ctx.font = "9px sans-serif"; ctx.textAlign = "center"; ctx.fillText(String(label).slice(-5), 35 + index * slot + slot / 2, height - 8);
    }
  });
}

function drawLine(id, labels, values) {
  const base = prepareCanvas($(`#${id}`));
  if (!base) return;
  const { ctx, width, height } = base;
  chartBase(ctx, width, height);
  if (!values.length) return;
  const absMax = Math.max(1, ...values.map((value) => Math.abs(Number(value || 0))));
  const step = (width - 45) / Math.max(1, values.length - 1);
  ctx.strokeStyle = "#c76b5b"; ctx.lineWidth = 2; ctx.beginPath();
  values.forEach((value, index) => {
    const x = 35 + index * step;
    const y = 88 - (Number(value || 0) / absMax) * 55;
    if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
  values.forEach((value, index) => {
    if (index % Math.max(1, Math.ceil(labels.length / 8)) === 0 || index === labels.length - 1) {
      const x = 35 + index * step; const y = 88 - (Number(value || 0) / absMax) * 55;
      ctx.fillStyle = "#c76b5b"; ctx.beginPath(); ctx.arc(x, y, 3, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#7b9191"; ctx.font = "9px sans-serif"; ctx.textAlign = "center"; ctx.fillText(String(labels[index]).slice(-5), x, height - 8);
    }
  });
}

function drawMonthlyCharts(summary) {
  const days = summary.days || [];
  const labels = days.map((row) => row.date.slice(-2));
  drawBars("monthly-sales-chart", labels, days.map((row) => row.sales), "#24877e");
  drawBars("monthly-usage-chart", labels, days.map((row) => row.usage), "#6889a9");
  drawGroupedBars("monthly-in-out-chart", labels, days.map((row) => row.stock_in), days.map((row) => row.stock_out));
  const weeks = summary.weekly_sales || [];
  drawBars("monthly-weekly-sales-chart", weeks.map((row) => row.week), weeks.map((row) => row.sales), "#d39a50");
  drawLine("monthly-variance-chart", labels, days.map((row) => row.variance));
}

async function renderPeriod(kind) {
  await renderPeriodReport(kind);
}

async function renderDashboard() {
  const summary = await fetchSummary("daily", { date: isoToday });
  const reports = await api("/api/reports?start=" + encodeURIComponent(isoToday) + "&end=" + encodeURIComponent(isoToday));
  page.innerHTML = `${pageHeading("Dashboard", "Ringkasan operasional hari ini dan akses cepat ke laporan.", `<button class="button secondary" data-export="pdf" data-kind="daily">↓ PDF harian</button><button class="button secondary" data-print>▣ Print laporan</button><button class="button secondary" data-export="xlsx" data-kind="daily">↓ Excel</button>`)}
    <div class="notice"><span>◷</span><div><strong>${dateLabel(isoToday)}</strong> · ${esc(summary.outlet_name)} · ${reports.length} laporan pada hari ini.</div></div>
    <div class="grid cards panel">${metricCard("Penjualan hari ini", money(summary.totals.sales), "Semua jenis pembayaran", "metric-green", "↗")}${metricCard("Wrapping terjual", qty(Object.values(summary.totals.wrapping_koli).reduce((a, b) => a + b, 0)), "Total koli", "metric-amber", "▱")}${metricCard("Accessories", money(summary.totals.accessories), `${qty(summary.totals.accessories_qty)} pcs`, "metric-rose", "◈")}${metricCard("Pemakaian material", qty(summary.totals.usage), "Total kuantitas hari ini", "metric-blue", "↗")}</div>
    <div class="grid two panel"><section class="card"><div class="card-header"><div><h2>Akses cepat</h2><p>Catat aktivitas outlet</p></div></div><div class="button-row"><button class="button primary" data-view="daily">Buat laporan harian</button><button class="button secondary" data-view="stock-in">Catat stok masuk</button><button class="button secondary" data-view="usage">Catat pemakaian</button><button class="button secondary" data-view="stock">Laporan stok</button></div></section>
    <section class="card"><div class="card-header"><div><h2>Ringkasan stok hari ini</h2><p>Transaksi berdasarkan material</p></div><button class="button ghost" data-view="opname">Buka stock opname →</button></div>${materialTable(summary.materials.slice(0, 5), true)}</section></div>
    <section class="card panel"><div class="card-header"><div><h2>Laporan hari ini</h2><p>Status laporan per shift dan outlet</p></div><button class="button ghost" data-view="history">Lihat riwayat →</button></div>${reportTable(reports)}</section>`;
}

function reportTable(reports) {
  if (!reports || !reports.length) return `<div class="empty-state"><b>Belum ada laporan</b>Gunakan menu Laporan Harian untuk mulai mencatat transaksi.</div>`;
  return `<div class="table-wrap"><table><thead><tr><th>Tanggal</th><th>Outlet</th><th>Shift</th><th>Pembuat</th><th>Status</th><th>Tindakan</th></tr></thead><tbody>${reports.map((report) => `<tr><td>${dateLabel(report.business_date)}</td><td>${esc(report.outlet_name)}</td><td>${esc(report.shift)}</td><td>${esc(report.created_by)}</td><td><span class="table-status ${report.status}">${esc(report.status.replaceAll("_", " "))}</span>${report.is_reversal ? ` <span class="pill">Reversal</span>` : ""}</td><td><div class="table-actions">${reportActionButtons(report)}</div></td></tr>`).join("")}</tbody></table></div>`;
}

function transactionTable(rows) {
  if (!rows || !rows.length) return `<div class="empty-state"><b>Belum ada transaksi</b>Transaksi akan tampil setelah laporan memiliki rincian.</div>`;
  const labels = { stock_in: "Barang masuk", usage: "Pemakaian", adjustment: "Selisih / opname", wrapping_sale: "Penjualan wrapping", accessory_sale: "Penjualan accessories", reversal: "Reversal stok", reversal_sale: "Reversal penjualan" };
  return `<div class="table-wrap"><table><thead><tr><th>Tanggal</th><th>Outlet / shift</th><th>Transaksi</th><th>Material / produk</th><th>Jumlah / selisih</th><th>Penjualan</th><th>Pembayaran</th><th>Status laporan</th><th>Pembuat</th></tr></thead><tbody>${rows.map((row) => {
    const name = row.material_name || row.wrapping_type || row.product_name || "—";
    const unit = row.material_unit || (row.kind === "wrapping_sale" ? "koli" : row.kind === "accessory_sale" ? "pcs" : "");
    return `<tr><td>${dateLabel(row.business_date)}</td><td>${esc(row.outlet_name)}<div class="text-small muted">${esc(row.shift)}</div></td><td><strong>${esc(labels[row.kind] || row.kind)}</strong><div class="text-small muted">Laporan #${row.report_id}</div></td><td>${esc(name)}${unit ? ` <span class="muted">(${esc(unit)})</span>` : ""}</td><td class="number">${qty(row.quantity)} ${esc(unit)}</td><td class="number">${Number(row.amount) ? money(row.amount) : "—"}</td><td>${esc(row.payment_method || "—")}</td><td><span class="table-status ${row.report_status}">${esc(row.report_status.replaceAll("_", " "))}</span></td><td>${esc(row.created_by)}</td></tr>`;
  }).join("")}</tbody></table></div>`;
}

function reportActionButtons(report) {
  const owner = report.created_by === state.user.username;
  if (report.status === "draft") {
    return `${canOperate() && (owner || isManager()) ? `<button class="button ghost" data-report-action="edit" data-id="${report.id}">Edit</button><button class="button ghost" data-report-action="post" data-id="${report.id}">Posting</button>` : ""}${canOperate() && (owner || state.user.role === "admin") ? `<button class="button ghost" data-report-action="delete" data-id="${report.id}">Hapus draft</button>` : ""}`;
  }
  if (report.status === "posted" && canOperate() && !report.is_reversal) return `<button class="button ghost" data-report-action="cancel" data-id="${report.id}">Ajukan pembatalan</button>`;
  if (report.status === "cancellation_requested" && isManager()) return `<button class="button ghost" data-report-action="approve" data-id="${report.id}">Setujui pembatalan</button>`;
  return `<span class="muted">—</span>`;
}

async function renderMaterials() {
  await refreshCatalog();
  page.innerHTML = `${pageHeading("Data Material", "Kelola bahan wrapping, accessories, kode, dan satuan material.", `<button class="button secondary" type="button" data-view="stock">Laporan stok →</button>${exportButtons("stock")}`)}
    ${!isManager() ? permissionNotice() : ""}
    <div class="grid two panel"><section class="card"><div class="card-header"><div><h2>Daftar material</h2><p>${state.materials.length} material aktif</p></div></div>${state.materials.length ? `<div class="table-wrap"><table><thead><tr><th>Kode</th><th>Nama material</th><th>Satuan</th><th>Tindakan</th></tr></thead><tbody>${state.materials.map((material) => `<tr><td>${esc(material.code)}</td><td><strong>${esc(material.name)}</strong></td><td>${esc(material.unit)}</td><td><button class="button ghost" data-material-edit="${material.id}" ${!isManager() ? "disabled" : ""}>Edit</button></td></tr>`).join("")}</tbody></table></div>` : `<div class="empty-state">Belum ada material.</div>`}</section>
    <section class="card"><div class="card-header"><div><h2>Tambah material</h2><p>Material baru tersedia untuk pencatatan transaksi.</p></div></div>${isManager() ? `<form id="material-form" class="stack-form"><label>Kode material<input name="code" placeholder="WRAP-002" required></label><label>Nama material<input name="name" placeholder="Kertas Wrapping Premium" required></label><label>Satuan<input name="unit" placeholder="roll, meter, pcs" required></label><button class="button primary" type="submit">Simpan material</button></form>` : permissionNotice()}</section></div>`;
}

function quickTransactionConfig(view) {
  return {
    "stock-in": { title: "Stok Masuk", description: "Catat penerimaan barang sebagai transaksi stok masuk.", kind: "stock_in", form: "stock-in-form", submit: "Simpan dan posting barang masuk" },
    usage: { title: "Pemakaian Barang", description: "Catat material yang digunakan pada operasional outlet.", kind: "usage", form: "usage-form", submit: "Simpan dan posting pemakaian" },
    wrapping: { title: "Penjualan Wrapping", description: "Catat jenis wrapping, jumlah koli, nilai penjualan, dan pembayaran.", kind: "wrapping_sale", form: "wrapping-form", submit: "Simpan penjualan wrapping" },
    accessories: { title: "Penjualan Accessories", description: "Catat accessories yang terjual dan metode pembayarannya.", kind: "accessory_sale", form: "accessory-form", submit: "Simpan penjualan accessories" },
  }[view];
}

function operationForm(view) {
  const config = quickTransactionConfig(view);
  const shared = `<div class="form-grid"><div class="field"><label>Outlet</label><select name="outlet_id" required>${outletsOptions(state.outlets[0]?.id || "", false)}</select></div><div class="field"><label>Tanggal laporan</label><input name="business_date" type="date" value="${isoToday}" required></div><div class="field"><label>Shift</label><select name="shift" required>${shiftOptions("pagi", false)}</select></div></div>`;
  let fields = "";
  if (config.kind === "stock_in" || config.kind === "usage") {
    fields = `<div class="form-grid two-col"><div class="field"><label>Material</label><select name="material_id" required>${materialOptions()}</select></div><div class="field"><label>Jumlah</label>${quantityControl('<input name="quantity" type="number" step="0.001" min="0.001" placeholder="0" required>')}</div></div>`;
  } else if (config.kind === "wrapping_sale") {
    fields = `<div class="form-grid"><div class="field"><label>Jenis wrapping</label><input name="wrapping_type" placeholder="Glossy, Kraft, Premium" required></div><div class="field"><label>Total koli</label>${quantityControl('<input name="quantity" type="number" step="0.001" min="0.001" required>')}</div><div class="field"><label>Total penjualan (Rp)</label><input name="amount" type="number" min="0" step="1" required></div><div class="field"><label>Metode pembayaran</label><select name="payment_method"><option value="cash">Tunai</option><option value="transfer">Transfer</option><option value="qris">QRIS</option><option value="debit">Debit</option><option value="lainnya">Lainnya</option></select></div></div>`;
  } else {
    fields = `<div class="form-grid"><div class="field"><label>Nama accessories</label><input name="product_name" placeholder="Pita, kartu ucapan" required></div><div class="field"><label>Jumlah terjual</label>${quantityControl('<input name="quantity" type="number" step="0.001" min="0.001" required>')}</div><div class="field"><label>Total penjualan (Rp)</label><input name="amount" type="number" min="0" step="1" required></div><div class="field"><label>Metode pembayaran</label><select name="payment_method"><option value="cash">Tunai</option><option value="transfer">Transfer</option><option value="qris">QRIS</option><option value="debit">Debit</option><option value="lainnya">Lainnya</option></select></div></div>`;
  }
  return `${pageHeading(config.title, config.description, exportButtons(view === "stock-in" || view === "usage" ? "daily" : "daily"))}${!canOperate() ? permissionNotice() : `<section class="card form-card panel"><div class="card-header"><div><h2>Transaksi baru</h2><p>Transaksi akan menjadi aktif setelah dikonfirmasi dan diposting.</p></div></div><form id="${config.form}" class="stack-form">${shared}${fields}<div class="form-actions"><button class="button primary" type="submit">${config.submit}</button></div></form></section>`}`;
}

function reportItemsMarkup() {
  return state.reportItems.map((item, index) => `<div class="report-line" data-line-index="${index}">
    <div class="field"><label>Jenis transaksi</label><select class="item-kind"><option value="stock_in" ${item.kind === "stock_in" ? "selected" : ""}>Stok masuk</option><option value="usage" ${item.kind === "usage" ? "selected" : ""}>Pemakaian</option><option value="adjustment" ${item.kind === "adjustment" ? "selected" : ""}>Selisih / opname</option><option value="wrapping_sale" ${item.kind === "wrapping_sale" ? "selected" : ""}>Wrapping</option><option value="accessory_sale" ${item.kind === "accessory_sale" ? "selected" : ""}>Accessories</option></select></div>
    <div class="field"><label>Material (untuk stok)</label><select class="item-material">${materialOptions(item.material_id)}</select></div>
    <div class="field"><label>Produk / wrapping</label><input class="item-name" value="${esc(item.wrapping_type || item.product_name || item.name || "")}" placeholder="Nama item"></div>
    <div class="field"><label>Jumlah</label>${quantityControl(`<input class="item-quantity" type="number" step="0.001" value="${esc(item.quantity ?? "")}" placeholder="Stok masuk/pakai atau koli">`)}</div>
    <div class="field"><label>Nilai (Rp)</label><input class="item-amount" type="number" min="0" step="1" value="${esc(item.amount ?? "")}" placeholder="0"></div>
    <div class="field"><label>Pembayaran</label><select class="item-payment"><option value="cash" ${item.payment_method === "cash" ? "selected" : ""}>Tunai</option><option value="transfer" ${item.payment_method === "transfer" ? "selected" : ""}>Transfer</option><option value="qris" ${item.payment_method === "qris" ? "selected" : ""}>QRIS</option><option value="debit" ${item.payment_method === "debit" ? "selected" : ""}>Debit</option><option value="lainnya" ${item.payment_method === "lainnya" ? "selected" : ""}>Lainnya</option></select></div>
    <div class="field"><label>Stok fisik opname</label>${quantityControl(`<input class="item-counted" type="number" min="0" step="0.001" value="${esc(item.counted_quantity ?? "")}" placeholder="Opsional">`)}</div>
    <button class="remove-line" type="button" data-remove-line="${index}" aria-label="Hapus baris">×</button>
  </div>`).join("");
}

function dailyReportForm() {
  const report = state.editingReport;
  return `<section class="card form-card panel"><div class="card-header"><div><h2>${report ? `Edit draft #${report.id}` : "Buat laporan harian"}</h2><p>Draft dapat diedit. Setelah diposting, transaksi dikunci dan hanya dapat dibatalkan lewat persetujuan.</p></div>${report ? `<button class="button ghost" type="button" data-action="new-report">Draft baru</button>` : ""}</div>
    <form id="daily-form" class="stack-form"><div class="form-grid"><div class="field"><label>Outlet</label><select name="outlet_id" required>${outletsOptions(report ? report.outlet_id : (state.outlets[0]?.id || ""), false)}</select></div><div class="field"><label>Tanggal</label><input name="business_date" type="date" value="${report ? report.business_date : isoToday}" required></div><div class="field"><label>Shift</label><select name="shift" required>${shiftOptions(report ? report.shift : "pagi", false)}</select></div></div>
      <div class="line-tools"><strong>Rincian transaksi</strong><button class="button ghost" type="button" data-action="add-line">＋ Tambah baris</button></div><div class="report-lines">${reportItemsMarkup()}</div><div class="form-actions"><button class="button primary" type="submit">${report ? "Simpan perubahan draft" : "Simpan sebagai draft"}</button></div></form></section>`;
}

async function renderDaily() {
  const reportParams = new URLSearchParams({ start: state.dailyDate, end: state.dailyDate });
  if (state.dailyFilters.outlet) reportParams.set("outlet_id", state.dailyFilters.outlet);
  if (state.dailyFilters.shift) reportParams.set("shift", state.dailyFilters.shift);
  const reports = await api(`/api/reports?${reportParams.toString()}`);
  state.reports = reports;
  const dateForm = `<form id="daily-date-filter" class="card filter-card"><div class="field"><label>Tanggal laporan</label><input name="date" type="date" value="${state.dailyDate}"></div><div class="field"><label>Outlet</label><select name="outlet_id">${outletsOptions(state.dailyFilters.outlet)}</select></div><div class="field"><label>Shift</label><select name="shift">${shiftOptions(state.dailyFilters.shift)}</select></div><button class="button primary" type="submit">Tampilkan</button></form>`;
  page.innerHTML = `${pageHeading("Laporan Harian", "Kelola draft, posting transaksi, dan lihat riwayat laporan harian.", exportButtons("daily"))}${dateForm}${canOperate() ? dailyReportForm() : permissionNotice()}
    <section class="card panel"><div class="card-header"><div><h2>Daftar laporan</h2><p>${dateLabel(state.dailyDate)} · ${reports.length} laporan</p></div></div>${reportTable(reports)}</section>`;
}

function operationAccess(view) {
  const config = quickTransactionConfig(view);
  page.innerHTML = `${pageHeading(config.title, config.description, exportButtons("daily"))}${permissionNotice()}`;
}

async function renderStock() {
  const selectedOutlet = state.stockOutlet || "";
  const params = selectedOutlet ? `?outlet_id=${encodeURIComponent(selectedOutlet)}` : "";
  const rows = await api(`/api/stock${params}`);
  page.innerHTML = `${pageHeading("Laporan Stok", "Posisi material berdasarkan seluruh transaksi yang sudah diposting.", exportButtons("stock"))}
    <form id="stock-filter" class="card filter-card"><div class="field"><label>Outlet</label><select name="outlet_id">${outletsOptions(selectedOutlet)}</select></div><button class="button primary">Tampilkan stok</button></form>
    <section class="card"><div class="card-header"><div><h2>Posisi persediaan</h2><p>Saldo per material · diperbarui dari transaksi sumber</p></div></div>${materialTable(rows, false)}</section>`;
}

async function renderOpname() {
  const filter = state.opname;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filter)) if (value) params.set(key === "outlet" ? "outlet_id" : key, value);
  const rows = await api(`/api/stock${filter.outlet ? `?outlet_id=${encodeURIComponent(filter.outlet)}` : ""}`);
  const opnameRows = await api(`/api/opname?${params.toString()}`);
  page.innerHTML = `${pageHeading("Stock Opname", "Catat jumlah fisik. StockGuard menghitung selisih terhadap saldo sistem.", exportButtons("opname"))}
    <form id="opname-filter" class="card filter-card"><div class="field"><label>Dari tanggal</label><input name="start" type="date" value="${filter.start}"></div><div class="field"><label>Sampai tanggal</label><input name="end" type="date" value="${filter.end}"></div><div class="field"><label>Outlet</label><select name="outlet">${outletsOptions(filter.outlet)}</select></div><div class="field"><label>Shift</label><select name="shift">${shiftOptions(filter.shift)}</select></div><button class="button primary">Tampilkan hasil</button></form>
    ${canOperate() ? `<section class="card form-card panel"><div class="card-header"><div><h2>Catat hasil opname</h2><p>Hasil fisik dan selisih disimpan sebagai transaksi penyesuaian yang dapat diaudit.</p></div></div><form id="opname-form" class="stack-form"><div class="form-grid"><div class="field"><label>Outlet</label><select name="outlet_id" required>${outletsOptions(filter.outlet || (state.outlets[0]?.id || ""), false)}</select></div><div class="field"><label>Tanggal opname</label><input name="business_date" type="date" value="${isoToday}" required></div><div class="field"><label>Shift</label><select name="shift" required>${shiftOptions("pagi", false)}</select></div></div><div class="form-grid two-col"><div class="field"><label>Material</label><select name="material_id" required>${materialOptions()}</select></div><div class="field"><label>Jumlah fisik hasil hitung</label>${quantityControl('<input name="counted_quantity" type="number" min="0" step="0.001" required>')}</div></div><div class="form-actions"><button class="button primary" type="submit">Simpan hasil opname</button></div></form></section>` : permissionNotice()}
    <section class="card panel"><div class="card-header"><div><h2>Riwayat hasil opname</h2><p>${opnameRows.length} hasil hitung pada filter aktif.</p></div></div>${opnameRows.length ? `<div class="table-wrap"><table><thead><tr><th>Tanggal</th><th>Outlet</th><th>Shift</th><th>Material</th><th>Stok fisik</th><th>Selisih</th><th>Pembuat</th></tr></thead><tbody>${opnameRows.map((row) => `<tr><td>${dateLabel(row.business_date)}</td><td>${esc(row.outlet_name)}</td><td>${esc(row.shift)}</td><td><strong>${esc(row.material_name)}</strong></td><td class="number">${qty(row.counted_quantity)} ${esc(row.material_unit)}</td><td class="number">${qty(row.quantity)} ${esc(row.material_unit)}</td><td>${esc(row.created_by)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty-state">Belum ada hasil opname pada filter ini.</div>`}</section>
    <section class="card panel"><div class="card-header"><div><h2>Saldo sistem saat ini</h2><p>Gunakan sebagai pembanding hasil hitung fisik.</p></div></div>${materialTable(rows, false)}</section>`;
}

async function renderAudit() {
  const filter = state.audit;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filter)) if (value) params.set(key === "outlet" ? "outlet_id" : key === "shift" ? "shift" : key, value);
  const events = await api(`/api/audit?${params.toString()}`);
  const reports = await api(`/api/reports?start=${encodeURIComponent(filter.start)}&end=${encodeURIComponent(filter.end)}${filter.outlet ? `&outlet_id=${filter.outlet}` : ""}${filter.shift ? `&shift=${filter.shift}` : ""}`);
  const differences = [];
  for (const report of reports.filter((row) => row.status === "posted" && !row.is_reversal)) {
    const detail = await api(`/api/reports/${report.id}`);
    for (const item of detail.items.filter((transaction) => transaction.kind === "adjustment" && Number(transaction.quantity) !== 0)) {
      differences.push({ ...item, business_date: report.business_date, outlet_name: report.outlet_name, shift: report.shift, created_by: report.created_by });
    }
  }
  page.innerHTML = `${pageHeading("Audit Selisih", "Telusuri hasil stock opname, selisih, dan jejak perubahan laporan.", exportButtons("audit"))}
    <form id="audit-filter" class="card filter-card"><div class="field"><label>Dari tanggal</label><input name="start" type="date" value="${filter.start}"></div><div class="field"><label>Sampai tanggal</label><input name="end" type="date" value="${filter.end}"></div><div class="field"><label>Outlet</label><select name="outlet">${outletsOptions(filter.outlet)}</select></div><div class="field"><label>Shift</label><select name="shift">${shiftOptions(filter.shift)}</select></div><button class="button primary">Terapkan filter</button></form>
    <section class="card"><div class="card-header"><div><h2>Catatan selisih stok</h2><p>${differences.length} penyesuaian ditemukan pada periode filter.</p></div></div>${differences.length ? `<div class="table-wrap"><table><thead><tr><th>Tanggal</th><th>Outlet / shift</th><th>Material</th><th>Selisih</th><th>Stok fisik</th><th>Pembuat</th></tr></thead><tbody>${differences.map((row) => `<tr><td>${dateLabel(row.business_date)}</td><td>${esc(row.outlet_name)} · ${esc(row.shift)}</td><td><strong>${esc(row.material_name)}</strong></td><td class="number">${qty(row.quantity)} ${esc(row.material_unit)}</td><td class="number">${row.counted_quantity == null ? "—" : qty(row.counted_quantity)}</td><td>${esc(row.created_by)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty-state">Tidak ada penyesuaian stok pada periode ini.</div>`}</section>
    <section class="card panel"><div class="card-header"><div><h2>Riwayat audit</h2><p>Aktivitas penting tidak dihapus dari riwayat.</p></div></div>${auditTable(events)}</section>`;
}

async function renderHistory() {
  const transactions = await api("/api/transactions");
  page.innerHTML = `${pageHeading("Riwayat Transaksi", "Telusuri rincian transaksi sumber, status laporan, dan transaksi reversal.")}
    <form id="history-filter" class="card filter-card"><div class="field"><label>Dari tanggal</label><input name="start" type="date"></div><div class="field"><label>Sampai tanggal</label><input name="end" type="date"></div><div class="field"><label>Outlet</label><select name="outlet_id">${outletsOptions()}</select></div><div class="field"><label>Shift</label><select name="shift">${shiftOptions()}</select></div><button class="button primary">Terapkan filter</button></form>
    <section class="card"><div class="card-header"><div><h2>Semua transaksi</h2><p>${transactions.length} transaksi terbaru</p></div></div>${transactionTable(transactions)}</section>`;
}

async function renderUsers() {
  if (state.user.role !== "admin") {
    page.innerHTML = `${pageHeading("Manajemen Pengguna", "Kelola akses pengguna StockGuard.")}${permissionNotice()}`;
    return;
  }
  const users = await api("/api/users");
  page.innerHTML = `${pageHeading("Manajemen Pengguna", "Atur peran dan akses laporan untuk setiap pengguna.")}
    <div class="grid two panel"><section class="card"><div class="card-header"><div><h2>Pengguna terdaftar</h2><p>Admin, supervisor, operator, dan viewer</p></div></div><div class="table-wrap"><table><thead><tr><th>Nama</th><th>Username</th><th>Peran</th><th>Status</th><th>Tindakan</th></tr></thead><tbody>${users.map((user) => `<tr><td><strong>${esc(user.full_name)}</strong></td><td>${esc(user.username)}</td><td><div class="table-actions"><select data-user-role="${user.id}" aria-label="Peran ${esc(user.full_name)}" ${user.username === state.user.username ? "disabled" : ""}><option value="admin" ${user.role === "admin" ? "selected" : ""}>Admin</option><option value="supervisor" ${user.role === "supervisor" ? "selected" : ""}>Supervisor</option><option value="operator" ${user.role === "operator" ? "selected" : ""}>Operator</option><option value="viewer" ${user.role === "viewer" ? "selected" : ""}>Viewer</option></select><button class="button ghost" data-user-role-save="${user.id}" data-active="${user.active}" data-name="${esc(user.full_name)}" ${user.username === state.user.username ? "disabled" : ""}>Simpan</button></div></td><td>${user.active ? "Aktif" : "Nonaktif"}</td><td><button class="button ghost" data-user-edit="${user.id}" data-active="${user.active}" data-name="${esc(user.full_name)}" data-role="${user.role}" ${user.username === state.user.username ? "disabled" : ""}>${user.active ? "Nonaktifkan" : "Aktifkan"}</button></td></tr>`).join("")}</tbody></table></div></section>
    <section class="card"><div class="card-header"><div><h2>Tambah pengguna</h2><p>Kata sandi minimal 8 karakter.</p></div></div><form id="user-form" class="stack-form"><label>Nama lengkap<input name="full_name" required></label><label>Username<input name="username" autocomplete="off" required></label><label>Peran<select name="role"><option value="operator">Operator</option><option value="supervisor">Supervisor</option><option value="viewer">Viewer</option><option value="admin">Admin</option></select></label><label>Kata sandi awal<input name="password" type="password" minlength="8" required></label><button class="button primary" type="submit">Buat pengguna</button></form></section></div>`;
}

function renderSettings() {
  page.innerHTML = `${pageHeading("Pengaturan", "Kelola outlet dan keamanan akun yang sedang digunakan.")}
    <div id="settings-form" class="grid two panel"><section class="card"><div class="card-header"><div><h2>Tambah outlet</h2><p>Outlet baru tersedia untuk pencatatan dan filter laporan.</p></div></div>${state.user.role === "admin" ? `<form id="outlet-form" class="stack-form"><label>Nama outlet<input name="name" required placeholder="Outlet Bandung"></label><button class="button primary" type="submit">Simpan outlet</button></form>` : permissionNotice()}</section>
    <section class="card"><div class="card-header"><div><h2>Ganti kata sandi</h2><p>Gunakan kata sandi minimal 8 karakter.</p></div></div><form id="password-form" class="stack-form"><label>Kata sandi saat ini<input name="current_password" type="password" required></label><label>Kata sandi baru<input name="new_password" type="password" minlength="8" required></label><button class="button primary" type="submit">Perbarui kata sandi</button></form></section></div>
    <section class="card panel"><div class="card-header"><div><h2>Outlet terdaftar</h2><p>${state.outlets.length} outlet aktif</p></div></div>${state.outlets.map((outlet) => `<span class="pill">${esc(outlet.name)}</span>`).join(" ")}</section>`;
}

function renderMaterialPage() { return renderMaterials(); }

async function render() {
  if (!state.user) return showLogin();
  $$("#main-nav button").forEach((button) => button.classList.toggle("active", button.dataset.view === state.view));
  try {
    switch (state.view) {
      case "dashboard": return await renderDashboard();
      case "materials": return await renderMaterialPage();
      case "stock-in": case "usage": case "wrapping": case "accessories":
        if (!canOperate()) return operationAccess(state.view);
        page.innerHTML = operationForm(state.view); return;
      case "daily": return await renderDaily();
      case "weekly": return await renderPeriod("weekly");
      case "monthly": return await renderPeriod("monthly");
      case "stock": return await renderStock();
      case "opname": return await renderOpname();
      case "audit": return await renderAudit();
      case "history": return await renderHistory();
      case "users": return await renderUsers();
      case "settings": return renderSettings();
      default: page.innerHTML = `${pageHeading("Halaman tidak ditemukan", "Pilih menu dari navigasi StockGuard.")}`;
    }
  } catch (error) {
    page.innerHTML = `${pageHeading("Tidak dapat memuat data", "Periksa koneksi aplikasi lalu coba lagi.")}<div class="notice"><span>!</span><div>${esc(error.message)}</div></div><div class="panel"><button class="button primary" data-action="retry">Coba lagi</button></div>`;
  }
}

async function refreshCatalog() {
  const [outlets, materials] = await Promise.all([api("/api/outlets"), api("/api/materials")]);
  state.outlets = outlets;
  state.materials = materials;
}

function confirmation({ title, message, accept, reason = false }) {
  return new Promise((resolve) => {
    const dialog = $("#confirm-dialog");
    $("#confirm-title").textContent = title;
    $("#confirm-message").textContent = message;
    $("#confirm-accept").textContent = accept;
    $("#confirm-reason-wrap").hidden = !reason;
    $("#confirm-reason").value = "";
    $("#confirm-reason").required = reason;
    if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
    const finish = (result) => {
      if (dialog.open) dialog.close(); else dialog.removeAttribute("open");
      $("#confirm-back").removeEventListener("click", onBack);
      $("#confirm-accept").removeEventListener("click", onAccept);
      dialog.removeEventListener("cancel", onCancel);
      resolve(result);
    };
    const onBack = () => finish({ ok: false });
    const onAccept = () => {
      const why = $("#confirm-reason").value.trim();
      if (reason && !why) { $("#confirm-reason").focus(); return; }
      finish({ ok: true, reason: why });
    };
    const onCancel = (event) => { event.preventDefault(); finish({ ok: false }); };
    $("#confirm-back").addEventListener("click", onBack);
    $("#confirm-accept").addEventListener("click", onAccept);
    dialog.addEventListener("cancel", onCancel);
  });
}

function readReportLines(form) {
  return $$(".report-line", form).map((line) => {
    const kind = $(".item-kind", line).value;
    const material_id = $(".item-material", line).value;
    const name = $(".item-name", line).value.trim();
    const quantity = Number($(".item-quantity", line).value || 0);
    const amount = Number($(".item-amount", line).value || 0);
    const item = { kind, quantity, amount, payment_method: $(".item-payment", line).value };
    if (["stock_in", "usage", "adjustment"].includes(kind)) item.material_id = material_id;
    if (kind === "wrapping_sale") { item.wrapping_type = name; item.product_name = `Wrapping ${name}`; }
    if (kind === "accessory_sale") item.product_name = name;
    const counted = $(".item-counted", line).value;
    if (counted !== "") item.counted_quantity = Number(counted);
    return item;
  });
}

function getReportItems(form) {
  return readReportLines(form).filter((item) => item.material_id || item.product_name || item.wrapping_type || item.quantity || item.counted_quantity != null);
}

async function saveDailyDraft(form) {
  const formData = new FormData(form);
  const payload = { outlet_id: formData.get("outlet_id"), business_date: formData.get("business_date"), shift: formData.get("shift"), items: getReportItems(form) };
  const report = state.editingReport
    ? await api(`/api/reports/${state.editingReport.id}`, { method: "PUT", body: JSON.stringify(payload) })
    : await api("/api/reports", { method: "POST", body: JSON.stringify(payload) });
  state.editingReport = null;
  state.reportItems = [{ kind: "stock_in", material_id: "", name: "", quantity: "", amount: "", payment_method: "cash" }];
  toast(`Draft laporan #${report.id} tersimpan.`);
  await renderDaily();
}

async function createAndPost(payload, label) {
  const choice = await confirmation({ title: "Konfirmasi posting", message: `Apakah Anda yakin ingin mencatat dan memposting ${label}? Transaksi yang diposting tidak dapat dihapus permanen.`, accept: "Posting transaksi" });
  if (!choice.ok) return;
  const report = await api("/api/reports", { method: "POST", body: JSON.stringify(payload) });
  await api(`/api/reports/${report.id}/post`, { method: "POST", body: "{}" });
  toast(`${label} berhasil diposting.`);
  await render();
}

async function submitOperation(form, view) {
  const config = quickTransactionConfig(view);
  const data = new FormData(form);
  const item = { kind: config.kind, quantity: Number(data.get("quantity")), amount: Number(data.get("amount") || 0), payment_method: data.get("payment_method") || "" };
  if (config.kind === "stock_in" || config.kind === "usage") item.material_id = data.get("material_id");
  if (config.kind === "wrapping_sale") { item.wrapping_type = data.get("wrapping_type"); item.product_name = `Wrapping ${item.wrapping_type}`; }
  if (config.kind === "accessory_sale") item.product_name = data.get("product_name");
  await createAndPost({ outlet_id: data.get("outlet_id"), business_date: data.get("business_date"), shift: data.get("shift"), items: [item] }, config.title.toLowerCase());
  form.reset();
}

async function submitOpname(form) {
  const data = new FormData(form);
  const materialId = data.get("material_id");
  const stock = await api(`/api/stock?outlet_id=${encodeURIComponent(data.get("outlet_id"))}`);
  const current = stock.find((row) => String(row.material_id) === String(materialId));
  const counted = Number(data.get("counted_quantity"));
  const expected = Number(current?.ending || 0);
  const difference = Math.round((counted - expected) * 1000) / 1000;
  const item = { kind: "adjustment", material_id: materialId, quantity: difference, counted_quantity: counted, product_name: "Stock opname" };
  await createAndPost({ outlet_id: data.get("outlet_id"), business_date: data.get("business_date"), shift: data.get("shift"), items: [item] }, `hasil stock opname (saldo sistem ${qty(expected)}, fisik ${qty(counted)}, selisih ${qty(difference)})`);
}

async function runReportAction(action, id) {
  const report = await api(`/api/reports/${id}`);
  if (action === "edit") {
    state.editingReport = report;
    state.reportItems = report.items.map((item) => ({ ...item, name: item.wrapping_type || item.product_name }));
    state.view = "daily";
    return renderDaily();
  }
  if (action === "post") {
    const result = await confirmation({ title: "Posting laporan", message: "Laporan yang diposting akan mengunci transaksinya dan memengaruhi stok serta rekap aktif.", accept: "Posting laporan" });
    if (!result.ok) return;
    await api(`/api/reports/${id}/post`, { method: "POST", body: "{}" });
    toast(`Laporan #${id} berhasil diposting.`);
  } else if (action === "delete") {
    const result = await confirmation({ title: "Hapus draft laporan", message: "Apakah Anda yakin ingin menghapus draft ini? Penghapusan akan dicatat di riwayat audit.", accept: "Hapus draft", reason: true });
    if (!result.ok) return;
    await api(`/api/reports/${id}/delete`, { method: "POST", body: JSON.stringify({ reason: result.reason }) });
    toast(`Draft #${id} dihapus dan dicatat di audit.`);
  } else if (action === "cancel") {
    const result = await confirmation({ title: "Ajukan pembatalan", message: "Pembatalan laporan yang sudah diposting harus disetujui supervisor atau admin.", accept: "Ajukan pembatalan", reason: true });
    if (!result.ok) return;
    await api(`/api/reports/${id}/cancel`, { method: "POST", body: JSON.stringify({ reason: result.reason }) });
    toast(`Permintaan pembatalan laporan #${id} diajukan.`);
  } else if (action === "approve") {
    const result = await confirmation({ title: "Batalkan laporan", message: "Apakah Anda yakin ingin membatalkan laporan ini? StockGuard akan membuat transaksi reversal dan menyimpan jejak audit.", accept: "Batalkan laporan", reason: true });
    if (!result.ok) return;
    await api(`/api/reports/${id}/approve-cancel`, { method: "POST", body: JSON.stringify({ reason: result.reason }) });
    toast(`Laporan #${id} dibatalkan melalui transaksi reversal.`);
  }
  await render();
}

function exportQuery(kind) {
  const params = new URLSearchParams({ kind });
  if (kind === "weekly") {
    params.set("year", state.weekly.year); params.set("week", state.weekly.week);
    if (state.weekly.outlet) params.set("outlet_id", state.weekly.outlet);
    if (state.weekly.shift) params.set("shift", state.weekly.shift);
  } else if (kind === "monthly") {
    params.set("year", state.monthly.year); params.set("month", state.monthly.month);
    if (state.monthly.outlet) params.set("outlet_id", state.monthly.outlet);
    if (state.monthly.shift) params.set("shift", state.monthly.shift);
  } else if (kind === "daily") {
    params.set("date", state.dailyDate || isoToday);
    if (state.view === "daily") {
      if (state.dailyFilters.outlet) params.set("outlet_id", state.dailyFilters.outlet);
      if (state.dailyFilters.shift) params.set("shift", state.dailyFilters.shift);
    }
  } else if (kind === "audit") {
    params.set("start", state.audit.start); params.set("end", state.audit.end);
    if (state.audit.outlet) params.set("outlet_id", state.audit.outlet);
    if (state.audit.shift) params.set("shift", state.audit.shift);
  } else if (["stock", "opname"].includes(kind)) {
    if (kind === "stock") {
      const outlet = state.stockOutlet || "";
      if (outlet) params.set("outlet_id", outlet);
    } else {
      for (const [key, value] of Object.entries(state.opname)) if (value) params.set(key === "outlet" ? "outlet_id" : key, value);
    }
  }
  return params;
}

async function downloadReport(format, kind) {
  const params = exportQuery(kind);
  params.set("format", format);
  const response = await fetch(`/api/export?${params.toString()}`, { credentials: "same-origin" });
  if (!response.ok) {
    let error = "Unduhan gagal";
    try { error = (await response.json()).error || error; } catch (_) { /* keep fallback */ }
    throw new Error(error);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `stockguard-${kind}.${format === "pdf" ? "pdf" : "xlsx"}`;
  document.body.append(link); link.click(); link.remove(); URL.revokeObjectURL(url);
}

async function handleSubmit(event) {
  const form = event.target;
  const id = form.id;
  if (!["login-form", "material-form", "stock-in-form", "usage-form", "wrapping-form", "accessory-form", "daily-form", "daily-date-filter", "opname-form", "opname-filter", "stock-filter", "audit-filter", "history-filter", "user-form", "outlet-form", "password-form"].includes(id)) return;
  event.preventDefault();
  try {
    if (id === "login-form") {
      const data = new FormData(form);
      const result = await api("/api/login", { method: "POST", body: JSON.stringify({ username: data.get("username"), password: data.get("password") }) });
      state.user = result.user;
      await refreshCatalog();
      showApp();
    } else if (id === "material-form") {
      const data = Object.fromEntries(new FormData(form));
      await api("/api/materials", { method: "POST", body: JSON.stringify(data) });
      toast("Material tersimpan."); await renderMaterials();
    } else if (["stock-in-form", "usage-form", "wrapping-form", "accessory-form"].includes(id)) {
      const view = ({ "stock-in-form": "stock-in", "usage-form": "usage", "wrapping-form": "wrapping", "accessory-form": "accessories" })[id];
      await submitOperation(form, view);
    } else if (id === "daily-form") await saveDailyDraft(form);
    else if (id === "daily-date-filter") {
      const data = new FormData(form);
      state.dailyDate = data.get("date") || isoToday;
      state.dailyFilters = { outlet: data.get("outlet_id"), shift: data.get("shift") };
      state.editingReport = null; await renderDaily();
    } else if (id === "opname-form") await submitOpname(form);
    else if (id === "opname-filter") {
      const data = new FormData(form); state.opname = { start: data.get("start"), end: data.get("end"), outlet: data.get("outlet"), shift: data.get("shift") }; await renderOpname();
    }
    else if (id === "stock-filter") {
      state.stockOutlet = new FormData(form).get("outlet_id"); await renderStock();
    } else if (id === "audit-filter") {
      const data = new FormData(form); state.audit = { start: data.get("start"), end: data.get("end"), outlet: data.get("outlet"), shift: data.get("shift") }; await renderAudit();
    } else if (id === "history-filter") {
      const data = new FormData(form); const params = new URLSearchParams();
      for (const key of ["start", "end", "outlet_id", "shift"]) if (data.get(key)) params.set(key, data.get(key));
      await renderHistoryResults(await api(`/api/transactions?${params}`));
    } else if (id === "user-form") {
      const data = Object.fromEntries(new FormData(form)); await api("/api/users", { method: "POST", body: JSON.stringify(data) }); toast("Pengguna baru dibuat."); await renderUsers();
    } else if (id === "outlet-form") {
      const data = Object.fromEntries(new FormData(form)); await api("/api/outlets", { method: "POST", body: JSON.stringify(data) }); await refreshCatalog(); toast("Outlet baru tersimpan."); renderSettings();
    } else if (id === "password-form") {
      const data = Object.fromEntries(new FormData(form)); await api("/api/settings/password", { method: "POST", body: JSON.stringify(data) }); toast("Kata sandi diperbarui."); form.reset();
    }
  } catch (error) {
    if (id === "login-form") $("#login-error").textContent = error.message;
    else toast(error.message, true);
  }
}

async function renderHistoryResults(reports) {
  page.innerHTML = `${pageHeading("Riwayat Transaksi", "Lihat status laporan dan transaksi menurut tanggal, outlet, atau shift.")}
    <form id="history-filter" class="card filter-card"><div class="field"><label>Dari tanggal</label><input name="start" type="date"></div><div class="field"><label>Sampai tanggal</label><input name="end" type="date"></div><div class="field"><label>Outlet</label><select name="outlet_id">${outletsOptions()}</select></div><div class="field"><label>Shift</label><select name="shift">${shiftOptions()}</select></div><button class="button primary">Terapkan filter</button></form>
    <section class="card"><div class="card-header"><div><h2>Hasil filter</h2><p>${reports.length} transaksi</p></div></div>${transactionTable(reports)}</section>`;
}

document.addEventListener("submit", (event) => { handleSubmit(event); });

document.addEventListener("click", async (event) => {
  const quantityChange = event.target.closest("[data-quantity-change]");
  if (quantityChange) {
    const control = quantityChange.closest(".quantity-control");
    const input = $("input", control);
    const increment = Number($("[data-quantity-step]", control).value);
    const direction = Number(quantityChange.dataset.quantityChange);
    const current = Number(input.value || 0);
    const row = input.closest(".report-line");
    const allowNegative = row && $(".item-kind", row).value === "adjustment";
    let next = Math.round((current + direction * increment) * 1000) / 1000;
    if (!allowNegative) next = Math.max(0, next);
    const allowZero = input.min === "0" || input.name === "counted_quantity" || input.classList.contains("item-counted");
    input.value = next === 0 && !allowZero ? "" : String(next);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    return;
  }
  const nav = event.target.closest("[data-view]");
  if (nav) { state.view = nav.dataset.view; if (state.view === "daily" && !state.editingReport) state.dailyDate = isoToday; await render(); return; }
  const exportButton = event.target.closest("[data-export]");
  if (exportButton) { try { await downloadReport(exportButton.dataset.export, exportButton.dataset.kind); } catch (error) { toast(error.message, true); } return; }
  if (event.target.closest("[data-print]")) { window.print(); return; }
  const reportAction = event.target.closest("[data-report-action]");
  if (reportAction) { try { await runReportAction(reportAction.dataset.reportAction, reportAction.dataset.id); } catch (error) { toast(error.message, true); } return; }
  const addLine = event.target.closest('[data-action="add-line"]');
  if (addLine) { const form = $("#daily-form"); if (form) state.reportItems = readReportLines(form); state.reportItems.push({ kind: "stock_in", material_id: "", quantity: "", amount: "", payment_method: "cash" }); await renderDaily(); return; }
  const newReport = event.target.closest('[data-action="new-report"]');
  if (newReport) { state.editingReport = null; state.reportItems = [{ kind: "stock_in", material_id: "", quantity: "", amount: "", payment_method: "cash" }]; await renderDaily(); return; }
  const retry = event.target.closest('[data-action="retry"]');
  if (retry) { await render(); return; }
  const removeLine = event.target.closest("[data-remove-line]");
  if (removeLine) { const form = $("#daily-form"); if (form) state.reportItems = readReportLines(form); state.reportItems.splice(Number(removeLine.dataset.removeLine), 1); if (!state.reportItems.length) state.reportItems.push({ kind: "stock_in", material_id: "", quantity: "", payment_method: "cash" }); await renderDaily(); return; }
  const editMaterial = event.target.closest("[data-material-edit]");
  if (editMaterial) {
    const material = state.materials.find((item) => String(item.id) === editMaterial.dataset.materialEdit);
    if (!material) return;
    const name = prompt("Nama material", material.name); if (name === null) return;
    const code = prompt("Kode material", material.code); if (code === null) return;
    const unit = prompt("Satuan", material.unit); if (unit === null) return;
    try { await api(`/api/materials/${material.id}`, { method: "PUT", body: JSON.stringify({ name, code, unit }) }); toast("Material diperbarui."); await renderMaterials(); } catch (error) { toast(error.message, true); }
    return;
  }
  const toggleUser = event.target.closest("[data-user-edit]");
  if (toggleUser) {
    const active = toggleUser.dataset.active !== "1";
    const result = await confirmation({ title: active ? "Aktifkan pengguna" : "Nonaktifkan pengguna", message: `${active ? "Aktifkan kembali" : "Nonaktifkan"} akses akun ini?`, accept: active ? "Aktifkan" : "Nonaktifkan" });
    if (!result.ok) return;
    try { await api(`/api/users/${toggleUser.dataset.userEdit}`, { method: "PUT", body: JSON.stringify({ full_name: toggleUser.dataset.name, role: toggleUser.dataset.role, active }) }); toast("Status pengguna diperbarui."); await renderUsers(); } catch (error) { toast(error.message, true); }
  }
  const saveUserRole = event.target.closest("[data-user-role-save]");
  if (saveUserRole) {
    const row = saveUserRole.closest("tr");
    const role = $("[data-user-role]", row)?.value;
    const result = await confirmation({ title: "Ubah peran pengguna", message: `Perbarui peran akun ini menjadi ${roleLabel(role)}?`, accept: "Simpan peran" });
    if (!result.ok) return;
    try {
      await api(`/api/users/${saveUserRole.dataset.userRoleSave}`, { method: "PUT", body: JSON.stringify({ full_name: saveUserRole.dataset.name, role, active: saveUserRole.dataset.active === "1" }) });
      toast("Peran pengguna diperbarui."); await renderUsers();
    } catch (error) { toast(error.message, true); }
  }
});

$("#logout-button").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST", body: "{}" }); } catch (_) { /* local session may already have expired */ }
  state.user = null; showLogin();
});

async function init() {
  try {
    const session = await api("/api/session");
    state.user = session.user;
    await refreshCatalog();
    showApp();
  } catch (_) {
    showLogin();
  }
}

init();
