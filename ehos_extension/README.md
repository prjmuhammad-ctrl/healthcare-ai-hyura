# Ekstensi Browser Hyura AI untuk SIMRS EHOS CodeIgniter 2 (Chrome / Edge)

Ekstensi ini memunculkan **Floating Siri-Style Hyura AI** secara otomatis di halaman **EHOS (`http://192.168.30.9/*`)** **tanpa perlu mengubah kode PHP CodeIgniter 2 di EHOS**.

## Fitur Khusus EHOS CodeIgniter 2
- Membaca form otomatis di halaman utama **maupun di dalam `<iframe>` / tab AJAX CI2**.
- Mendukung tekanan darah terpisah (`sistolik` / `diastolik`) maupun gabungan 1 kolom (`120/80`), teks statis header pasien (`<td>`), dan editor rich-text (`contenteditable`).
- Dilengkapi tombol **🔍 Cek Data** di panel Hyura untuk mengecek field mana yang sudah ✅ terbaca vs ❌ belum terbaca di EHOS live.
- Mendukung kalibrasi selector persis melalui `fieldMap` di `config.js`.

## Cara Pasang (1 Menit)

1. Pastikan server Hyura AI sudah berjalan di laptop (`python run.py` → `http://localhost:8000`).
2. Pastikan `config.js` mengarah ke server AI (default sudah `http://localhost:8000`; jika dipindah ke server LAN RS, ganti ke mis. `http://192.168.30.50:8000`).
3. Buka Chrome/Edge → ketik di address bar: `chrome://extensions` (atau `edge://extensions`).
4. Aktifkan **Developer mode** (pojok kanan atas) → klik **Load unpacked** → pilih folder `d:\ai\healthcare-ai\ehos_extension`.
5. Buka halaman Triase / Pengkajian Dokter di EHOS (`http://192.168.30.9/rekam_medis/...`).
6. Tombol bulat **Hyura** (bisa digeser bebas seperti Siri) akan muncul di layar!

## Kalibrasi Cepat di EHOS Live (Bila Ada Field Belum Terbaca)

1. Buka 1 form Triase/Pengkajian di EHOS live → klik maskot **Hyura** → klik tombol **🔍 Cek Data**.
2. Lihat daftar field yang ✅ terbaca dan ❌ belum terbaca.
3. Jika ada field ❌, klik **📋 Salin Struktur Field CI2** *(hanya menyalin `id` dan `name` kolom HTML, **tanpa** menyalin data pasien)* lalu isi selectornya di `fieldMap` pada file `ehos_extension/config.js`.
4. Klik tombol **Reload (↻)** ekstensi di `chrome://extensions`, lalu refresh halaman EHOS.
