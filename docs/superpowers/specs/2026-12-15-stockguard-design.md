# Desain StockGuard

## Tujuan

Membangun aplikasi web StockGuard yang bisa dijalankan secara lokal untuk mencatat bahan baku, pemasukan stok, pemakaian material, penjualan wrapping dan accessories, laporan harian, rekap mingguan/bulanan, stock opname, audit, dan pengelolaan pengguna.

## Aturan inti

- Satu laporan harian dibuat sebagai draft, dapat diedit sebelum diposting, dan menjadi sumber transaksi setelah diposting.
- Transaksi yang sudah diposting tidak dapat diubah atau dihapus. Pembatalan memerlukan persetujuan supervisor/admin dan membuat transaksi reversal yang dapat diaudit.
- Draft dapat dihapus setelah konfirmasi; alasan, pelaku, waktu, dan peristiwa penghapusan disimpan di audit log.
- Saldo stok dihitung dari saldo awal ditambah transaksi masuk, dikurangi pemakaian, ditambah penyesuaian dan reversal. Rekap memakai transaksi periode yang dipilih, bukan penjumlahan saldo akhir harian.
- Laporan aktif mengecualikan laporan yang dibatalkan dan laporan reversal. Riwayat audit tetap memuat semua peristiwa tersebut.
- Filter outlet dan shift berlaku pada aktivitas periode. Saldo awal periode adalah saldo outlet sebelum periode dimulai; saldo akhir terfilter adalah saldo awal ditambah aktivitas dalam filter.
- Periode mingguan menggunakan ISO week (Senin sampai Minggu) dan menerima tahun ISO.
- Tanggal laporan disimpan dalam format kanonis `YYYY-MM-DD` agar filter periode tetap berurutan.
- Peran: admin (semua tindakan dan manajemen pengguna), supervisor (operasional, persetujuan pembatalan), operator (input, posting, permintaan pembatalan), viewer (baca dan ekspor).

## Pilihan implementasi

- Backend Python standard library dan SQLite agar dapat dijalankan tanpa layanan atau paket eksternal.
- Frontend HTML, CSS, dan JavaScript tanpa bundler; navigasi satu halaman dan grafik Canvas.
- Server lokal menyediakan API JSON, autentikasi berbasis cookie sesi, ekspor PDF dan XLSX, serta print melalui dialog browser.
- Seluruh fitur berada dalam satu aplikasi dan satu basis data SQLite.

## Cakupan

Menu mencakup Dashboard, Data Material, Stok Masuk, Pemakaian Barang, Penjualan Wrapping, Penjualan Accessories, Laporan Harian, Rekap Mingguan, Rekap Bulanan, Stock Opname, Audit Selisih, Riwayat Transaksi, Manajemen Pengguna, dan Pengaturan. Laporan menyediakan filter outlet/shift, ringkasan, tabel material, audit, serta opsi PDF, print, dan Excel.

## Batasan

Aplikasi awal ini ditujukan untuk pemakaian lokal/satu server. Tidak ada sinkronisasi multi-server, integrasi kasir, atau migrasi dari sistem lama karena tidak tersedia kode maupun basis data lama. Akun admin pertama dibuat dari konfigurasi lingkungan atau kredensial pengembangan yang didokumentasikan.
