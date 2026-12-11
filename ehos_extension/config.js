// Konfigurasi alamat server Healthcare AI OS (ubah IP sesuai IP server AI di LAN RS)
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
};
