# StockGuard

StockGuard adalah aplikasi web lokal untuk mengelola persediaan bahan wrapping, pemakaian material, penjualan wrapping dan accessories, laporan harian, rekap mingguan/bulanan, stock opname, audit, dan izin pengguna.

## Menjalankan aplikasi

Persyaratan: Python 3.14 atau lebih baru. Aplikasi memakai standard library dan SQLite, jadi tidak memerlukan `pip install` atau layanan database tambahan.

```bash
python3 server.py
```

Buka <http://127.0.0.1:8000>. Saat pertama kali dijalankan, StockGuard membuat `stockguard.db`, satu outlet contoh, dan material contoh.

Akun pengembangan awal:

- Username: `admin`
- Kata sandi: `admin12345`

Untuk mengganti kata sandi awal sebelum basis data dibuat:

```bash
STOCKGUARD_ADMIN_PASSWORD='kata-sandi-kuat' python3 server.py
```

Variabel `STOCKGUARD_DB`, `STOCKGUARD_HOST`, dan `STOCKGUARD_PORT` dapat digunakan untuk mengganti lokasi database, alamat bind, dan port. Default server hanya menerima koneksi dari komputer lokal. Kata sandi admin awal hanya dipakai saat membuat pengguna pertama kali; mengganti variabel setelah database dibuat tidak mengubah kata sandi akun.

## Fitur

- Catat barang masuk, pemakaian, penjualan wrapping, penjualan accessories, dan stock opname sebagai transaksi pada laporan harian.
- Kolom jumlah menyediakan kontrol `−` dan `+` dengan langkah ¼, ½, atau ¾; kuantitas pecahan tetap disimpan dan dihitung dalam rekap.
- Draft laporan dapat diedit. Posting mengunci transaksi; transaksi yang diposting dilindungi oleh aturan layanan dan trigger SQLite.
- Pembatalan laporan yang sudah diposting memerlukan permintaan dan persetujuan supervisor/admin. Persetujuan membuat reversal dan menyimpan audit, tanpa menghapus transaksi awal.
- Draft dapat dihapus setelah konfirmasi dengan alasan. Audit menyimpan pelaku, waktu, dan alasan.
- Rekap mingguan memakai ISO week (Senin–Minggu). Rekap bulanan dan mingguan mengakumulasi transaksi sumber; saldo akhir dihitung dari saldo awal dan mutasi, bukan penjumlahan saldo akhir harian.
- Filter outlet dan shift tersedia pada rekap dan ekspor.
- Laporan dapat diunduh sebagai PDF atau XLSX, atau dicetak melalui browser.
- Peran: admin, supervisor, operator, dan viewer.

## Uji regresi

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile server.py stockguard/*.py
node --check static/app.js
```

## Batas pemakaian

Aplikasi ini dirancang untuk satu server lokal dan satu file SQLite. Sesi disimpan selama proses server berjalan. Untuk pemakaian jaringan produksi, perlu lapisan deployment dan kebijakan operasional tambahan.
