# Panduan Setup & Presentasi di MacBook — HYURA · Healthcare AI OS

Paket ini sudah disiapkan **ringan, bersih, dan kompatibel dengan MacBook (Apple Silicon M1/M2/M3/M4 maupun Intel)** serta mendukung **Python 3.11, 3.12, 3.13, hingga Python 3.14.2**.

---

## 1. Setup Sekali Saja (H-1 Presentasi, perlu internet ±1–2 menit)

1. Ekstrak file **`HealthcareAI_Hyura_MacBook.zip`** ke Desktop atau Documents di MacBook.
2. Buka aplikasi **Terminal** di MacBook, lalu ketik `cd ` (tarik/drag folder hasil ekstrak ke Terminal → Enter).
3. Jalankan setup otomatis:
   ```bash
   chmod +x install_mac.command start_presentasi_mac.command
   ./install_mac.command
   ```
   *(Skrip otomatis memilih Python terbaik di MacBook — termasuk Python 3.14.2 — membuat `.venv`, menginstall paket bersih tanpa konflik, dan menyiapkan 10 sample PPK/PNPK/CP & Panduan BPJS.)*

4. **(Opsional)** Jika ingin mendemokan fitur **Chat AI** juga:
   - Install **Ollama for macOS** dari https://ollama.com/download/mac
   - Buka aplikasi Ollama, lalu jalankan di Terminal: `ollama pull qwen2.5:3b`
   - *(Tanpa Ollama pun, Simulasi EHOS + Maskot Floating Hyura, Rekomendasi PPK/PNPK/CP, Monitoring Case Manager/Casemix, dan Audit Resume Medis tetap berjalan 100% normal & instan!)*

---

## 2. Saat Hari-H Presentasi (Bisa 100% OFFLINE tanpa Wi-Fi!)

Cukup **klik ganda** file **`start_presentasi_mac.command`** di Finder (atau jalankan `./start_presentasi_mac.command` di Terminal).

Browser akan **otomatis membuka 2 tab**:
1. **Simulasi EHOS Triase Dokter + Tombol Floating Hyura (Siri-style):**
   `http://localhost:8000/ehos-demo`
2. **Dashboard Healthcare AI OS (Case Manager & Casemix):**
   `http://localhost:8501`

---

## 3. Akun Login Dashboard (`http://localhost:8501`)

| Username | Password | Role |
|----------|----------|------|
| `admin` | `admin123` | Administrator |
| `dokter` | `dokter123` | Dokter IGD / Poli |
| `casemanager` | `cm123` | Tim Case Manager (MPP) |
| `casemix` | `casemix123` | Tim Casemix |
| `verifikator` | `verif123` | Verifikator BPJS |

---

## 4. Alur Demo 5 Menit di Depan Atasan PT

1. **Tab 1 — Simulasi EHOS (`/ehos-demo`):**
   - Tunjukkan form **DRM RI 06 R2 V2 — Triase & Pengkajian IGD Dokter** (identik dengan EHOS RS Pusura Candi).
   - Aktifkan centang **"Audit AI Hyura"** di bar hijau atas form.
   - Klik **"🚨 IGD: Sesak + Demam"** → bola maskot **Hyura** (bisa digeser bebas seperti Siri) langsung mengaudit di background dan berubah cincin **🔴 MERAH**.
   - Klik maskot **Hyura** → tunjukkan Alert TTV (EWS/qSOFA), Diagnosis Kerja & Banding (+ ICD-10), Pemeriksaan Lanjutan, Terapi dari PPK/PNPK/CP RS, dan Checklist Klaim BPJS.
2. **Tab 2 — Dashboard Case Manager & Casemix (`:8501`):**
   - Login sebagai `casemanager / cm123` → buka menu **`⚡ Hyura (IGD & Poli)`** → tab **Monitoring Case Manager & Casemix**.
   - Tunjukkan pasien dari EHOS tadi **otomatis masuk antrean pemantauan** sebelum pasien pulang → ubah status tindak lanjut & simpan catatan.
3. **Demo Audit Resume Medis Pra-Klaim:**
   - Buka menu **`📋 Audit Resume Medis`** → upload file **`contoh_resume_medis_demo.txt`** yang ada di folder ini → klik **Proses & Audit Dokumen**.
   - Tunjukkan hasil **Risk Score Pending/Dispute BPJS** & deteksi otomatis *missing evidence* (Foto Thorax, Laktat, Kultur Darah, Skor SOFA belum terlampir).
4. **Tekankan Nilai Strategis:** Seluruh proses tadi berjalan **100% On-Premise (lokal di MacBook tanpa internet)** — data pasien aman tidak keluar RS, siap dipasang ke Web EHOS asli (`192.168.30.9`) via folder `ehos_extension/` atau 1 baris `<script>`.

---

## Troubleshooting Cepat di MacBook
- Jika macOS menampilkan peringatan *"cannot be opened because it is from an unidentified developer"* saat klik ganda `.command`, cukup klik kanan file → **Open**, atau jalankan lewat Terminal: `bash start_presentasi_mac.command`.
- Jika ingin menghentikan server setelah presentasi, tekan **`Ctrl + C`** di jendela Terminal.
