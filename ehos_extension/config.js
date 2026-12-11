// Konfigurasi Ekstensi Chrome Hyura AI untuk SIMRS EHOS (CodeIgniter 2)
// Default: server AI berjalan lokal di laptop (http://localhost:8000).
// Jika nanti server AI dipindah ke PC lain di LAN RS, ganti localhost ke IP server AI (mis. http://192.168.30.50:8000).
window.HYURA_CONFIG = {
  apiBase: "http://localhost:8000",
  dashboardUrl: "http://localhost:8501",
  logoUrl: (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.getURL)
    ? chrome.runtime.getURL("hyura-logo.png")
    : "http://localhost:8000/widget/hyura-logo.png",
  bridgeKey: "ehos-pusura-bridge-2026",
  debounceMs: 1500,
  defaultEnabled: false,
  defaultUseLlm: false,

  // Opsional — Override selector CSS khusus EHOS CodeIgniter 2 Anda.
  // Biarkan kosong ("") agar Hyura mendeteksi otomatis lewat label & iframe.
  // Jika ada kolom yang bertanda ❌ di tombol "🔍 Cek Data", isi selector #id atau [name="..."] di sini:
  fieldMap: {
    nama_pasien: "",
    no_rm: "",
    tgl_lahir: "",
    usia_tahun: "",
    unit_pelayanan: "",
    dokumen_ehos: "",
    anamnesis: "",         // Contoh: 'textarea[name="anamnesis"]' atau '#keluhan_utama'
    riwayat_singkat: "",
    td_gabungan: "",       // Contoh bila TD 1 kolom (120/80): 'input[name="td"]'
    td_sistolik: "",
    td_diastolik: "",
    nadi: "",
    respirasi: "",
    suhu: "",
    saturasi_o2: "",
    gcs_e: "",
    gcs_v: "",
    gcs_m: "",
    bb_kg: "",
    tb_cm: "",
  },
};
