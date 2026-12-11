# 🏥 Healthcare AI Operating System

**RAG + SLM Lokal · Verifikator Internal BPJS · Audit Resume Medis · Rumah Sakit Indonesia**

> Sistem AI Healthcare Enterprise berbasis RAG (Retrieval-Augmented Generation) dan SLM (Small Language Model) lokal yang dirancang khusus untuk kebutuhan rumah sakit Indonesia — mencakup regulasi, audit resume medis, casemix, verifikasi klaim BPJS, dan clinical documentation auditing.

---

## ✨ Fitur Utama

| Fitur | Deskripsi |
|-------|-----------|
| 🔍 **Semantic Search Regulasi** | Cari PMK, KMK, INA-CBG, SOP, PNPK dengan AI |
| 🩺 **Audit Resume Medis** | Audit otomatis evidence klinis vs regulasi |
| 📊 **Claim Risk Scoring** | Skor risiko pending/dispute klaim BPJS |
| ⚠️ **Missing Evidence Detection** | Deteksi lab/radiologi/terapi yang kurang |
| 🤖 **Chat AI On-Premise** | Chat dengan konteks regulasi & klinis |
| 🏥 **INA-CBG Severity Analysis** | Analisa severity level klaim |
| 📝 **Dokumentasi Rekomendasi** | Saran konkret untuk melengkapi berkas |
| 🔒 **100% On-Premise** | Tidak ada data pasien keluar dari server RS |

---

## 🏗️ Arsitektur

```
┌─────────────────────────────────────────────────────────┐
│                   HEALTHCARE AI OS                       │
├──────────────┬──────────────┬──────────────┬────────────┤
│ Data Sources │  Processing  │   AI Layer   │   Output   │
├──────────────┼──────────────┼──────────────┼────────────┤
│ EMR / SIMRS  │ OCR Pipeline │ BGE-M3 Embed │ Audit PDF  │
│ PDF / DOCX   │ NLP Parser   │ Qdrant VecDB │ Risk Score │
│ Lab / RIS    │ Chunker      │ Qwen2.5 7B   │ Chat AI    │
│ API Internal │ Cleaner      │ 6 Agents     │ Reg Search │
└──────────────┴──────────────┴──────────────┴────────────┘
```

### 6 AI Agents:
1. **Regulation Agent** — Retrieval PMK/KMK/BPJS dari vector DB
2. **Clinical Agent** — Parsing & validasi data klinis
3. **Audit Agent** — Rules-based clinical audit
4. **Risk Agent** — Claim risk scoring
5. **Claim Agent** — INA-CBG severity analysis
6. **Summary Agent** — LLM narrative generation (Qwen2.5 7B)

---

## 🚀 Quick Start (Local Development)

### Prerequisites

- Python 3.10+
- [Ollama](https://ollama.ai) (untuk LLM lokal)
- Git

### 1. Clone & Setup

```bash
# Clone project
git clone <repo-url>
cd healthcare-ai

# Buat virtual environment
python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux/Mac
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Setup Ollama (LLM Lokal)

```bash
# Install Ollama dari https://ollama.ai
# Lalu jalankan:
ollama serve

# Download model Qwen2.5 7B (4.7GB)
ollama pull qwen2.5:7b

# Alternatif model lebih kecil (jika RAM terbatas):
# ollama pull qwen2.5:3b
```

### 3. Jalankan Sistem

```bash
# Cara 1: Single command (otomatis start backend + frontend)
python run.py

# Cara 2: Manual (2 terminal terpisah)
# Terminal 1 - Backend:
uvicorn backend.api.main:app --reload --port 8000

# Terminal 2 - Frontend:
streamlit run frontend/app.py --server.port 8501
```

### 4. Akses Aplikasi

| Service | URL |
|---------|-----|
| ⚡ Simulasi EHOS + Hyura Floating AI | http://localhost:8000/ehos-demo |
| 🖥️ Frontend UI (Dashboard Case Manager & Casemix) | http://localhost:8501 |
| 🔌 Backend API | http://localhost:8000 |
| 📚 API Docs | http://localhost:8000/docs |

### 5. Login

| Username | Password | Role |
|----------|----------|------|
| `admin` | `admin123` | Administrator |
| `verifikator` | `verif123` | Verifikator BPJS |
| `casemix` | `casemix123` | Tim Casemix |

---

## 📋 Penggunaan

### Step 1: Load Regulasi
1. Login ke aplikasi
2. Di Dashboard → klik **"Load Sample Regulasi"** (untuk testing)
3. Atau pergi ke **"Upload Regulasi"** → upload file PMK/KMK/SOP Anda

### Step 2: Audit Resume Medis
1. Pergi ke **"Audit Resume Medis"**
2. Upload file resume medis pasien (PDF/DOCX/gambar)
3. Klik **"Proses & Audit Dokumen"**
4. Lihat hasil: diagnosis, evidence, risk score, temuan, rekomendasi

### Step 3: Cari Regulasi
1. Pergi ke **"Pencarian Regulasi"**
2. Ketik pertanyaan: *"persyaratan klaim sepsis BPJS"*
3. Lihat hasil semantic search + ringkasan AI

### Step 4: Chat AI
1. Pergi ke **"Chat AI"**
2. Pilih dokumen konteks (opsional)
3. Tanya apa saja tentang regulasi atau kasus klinis

---

## 🐳 Docker Deployment (Production)

```bash
# Build dan jalankan semua services
docker-compose up -d

# Pull model Ollama
docker exec healthcare-ai-ollama ollama pull qwen2.5:7b

# Cek status
docker-compose ps

# Logs
docker-compose logs -f backend
```

### Services:
| Service | Port | Keterangan |
|---------|------|------------|
| Frontend | 8501 | Streamlit UI |
| Backend | 8000 | FastAPI |
| PostgreSQL | 5432 | Database |
| Redis | 6379 | Cache |
| Qdrant | 6333 | Vector DB |
| Ollama | 11434 | LLM |
| Nginx | 80 | Reverse Proxy |
| Prometheus | 9090 | Metrics |
| Grafana | 3001 | Dashboard |

---

## 🧪 Testing

```bash
# Unit tests (tidak perlu server)
pytest tests/unit/ -v

# Integration tests (perlu backend running)
pytest tests/integration/ -v

# All tests
pytest -v
```

---

## 📁 Struktur Project

```
healthcare-ai/
├── backend/
│   ├── api/           # FastAPI endpoints
│   ├── agents/        # Multi-agent orchestrator
│   ├── audit/         # Clinical audit engine + risk scorer
│   ├── core/          # Config, models, LLM client, auth
│   ├── db/            # Database models + connection
│   ├── ingestion/     # Regulation ingestion pipeline
│   ├── ocr/           # OCR pipeline (PaddleOCR + Tesseract)
│   ├── processing/    # Clinical document parser (NLP)
│   └── retrieval/     # Vector DB + embedding manager
├── frontend/
│   └── app.py         # Streamlit full dashboard
├── infrastructure/
│   ├── docker/        # Dockerfiles
│   ├── nginx/         # Nginx config
│   └── monitoring/    # Prometheus + Grafana
├── tests/
│   ├── unit/          # Unit tests
│   └── integration/   # Integration tests
├── data/              # Data storage (gitignored)
├── .vscode/           # VS Code config (launch, tasks, settings)
├── docker-compose.yml
├── requirements.txt
├── run.py             # Single-command runner
└── README.md
```

---

## ⚙️ Konfigurasi

Salin `.env.example` ke `.env` dan sesuaikan:

```bash
cp .env.example .env
```

Key settings:
```env
# LLM
OLLAMA_MODEL=qwen2.5:7b        # atau qwen2.5:3b untuk RAM lebih kecil

# Vector DB
VECTOR_DB_TYPE=chroma          # chroma (dev) atau qdrant (prod)

# GPU (jika ada)
OCR_GPU=false                  # true jika ada GPU untuk OCR
EMBEDDING_DEVICE=cpu           # cuda jika ada GPU
```

---

## 🔒 Keamanan Healthcare

- ✅ Semua data pasien **100% on-premise** — tidak ada data keluar jaringan RS
- ✅ JWT authentication + RBAC per role
- ✅ Audit log setiap aksi
- ✅ PHI protection (Patient Health Information)
- ✅ Enkripsi in-transit (HTTPS via Nginx)
- ✅ Role-based access: Admin, Dokter, Verifikator, Casemix, Perawat, Rekam Medis

---

## 🖥️ Persyaratan Hardware

| Mode | RAM | CPU | GPU | Storage |
|------|-----|-----|-----|---------|
| Development | 8GB | 4 core | Tidak perlu | 20GB |
| Production (recommended) | 16GB+ | 8+ core | VRAM 8GB+ | 100GB+ |
| Production (optimal) | 32GB+ | 16+ core | VRAM 16GB+ | 500GB+ |

> **Tanpa GPU:** Sistem tetap berjalan menggunakan CPU, namun respons AI lebih lambat (30-60 detik/query vs 5-10 detik dengan GPU).

---

## 🤝 Kontribusi

Untuk menambah:
- **Regulasi baru**: Upload via UI atau tambahkan ke `data/regulations/`
- **Audit rules baru**: Edit `backend/audit/audit_engine.py` → `DIAGNOSIS_EVIDENCE_RULES`
- **Agent baru**: Tambahkan class di `backend/agents/orchestrator.py`

---

## 📜 Lisensi

Internal use — Rumah Sakit Indonesia. Tidak untuk distribusi komersial tanpa izin.

---

*Healthcare AI OS — Membantu verifikator, casemix, dan manajemen RS dalam audit klinis berbasis evidence dan kepatuhan regulasi.*
