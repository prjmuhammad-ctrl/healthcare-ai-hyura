# Ekstensi Browser Hyura AI untuk SIMRS EHOS (Chrome / Edge)

Ekstensi ini memunculkan **Floating Siri-Style Hyura AI** secara otomatis di halaman **EHOS (`http://192.168.30.9/rekam_medis/*`)** **tanpa perlu mengubah kode sumber EHOS**.

## Cara Pasang (1 Menit)

1. Pastikan `config.js` sudah mengarah ke alamat server Healthcare AI OS (default: `http://localhost:8000`, atau ganti ke IP server AI di LAN RS, mis. `http://192.168.30.50:8000`).
2. Buka Chrome/Edge → ketik di address bar: `chrome://extensions` (atau `edge://extensions`).
3. Aktifkan **Developer mode** (pojok kanan atas) → klik **Load unpacked** → pilih folder `d:\ai\healthcare-ai\ehos_extension`.
4. Buka halaman Triase / Pengkajian Dokter di EHOS (`http://192.168.30.9/rekam_medis/...`).
5. Tombol bulat **⚡ Hyura** (bisa digeser bebas seperti Siri) akan muncul di layar — aktifkan **Auto-Audit** atau klik **Audit Sekarang**!
