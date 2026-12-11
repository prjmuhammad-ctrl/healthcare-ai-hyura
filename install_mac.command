#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "================================================================"
echo "   HYURA · Healthcare AI OS (RS Pusura Candi) — Setup MacBook"
echo "================================================================"
echo ""

# Pilih interpreter Python terbaik yang tersedia di MacBook (prioritas 3.11/3.12, fallback 3.13/3.14)
PYTHON_BIN=""
for candidate in python3.11 python3.12 python3.13 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v "$candidate")"
    break
  fi
done

if [ -z "$PYTHON_BIN" ]; then
  echo "❌ Python 3 tidak ditemukan. Install Python 3.11+ dari https://www.python.org/downloads/macos/"
  read -p "Tekan Enter untuk menutup..."
  exit 1
fi

echo "✓ Menggunakan Python: $PYTHON_BIN ($($PYTHON_BIN --version))"

# Buat virtual environment lokal di MacBook
if [ ! -d ".venv" ]; then
  echo "▶ Membuat virtual environment (.venv)..."
  "$PYTHON_BIN" -m venv .venv
fi

source .venv/bin/activate

echo "▶ Memperbarui pip & menginstall dependensi portable..."
python -m pip install --upgrade pip --quiet
pip install -r requirements-portable.txt

# Siapkan .env jika belum ada
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "✓ File .env dibuat dari .env.example"
fi

# Buat direktori data & logs
mkdir -p data/uploads data/outputs data/regulations data/chroma logs

# Re-index sample PPK/PNPK/CP agar cocok 100% dengan embedder lokal di MacBook
echo "▶ Menyiapkan database sample PPK, PNPK, Clinical Pathway & BPJS..."
rm -f data/chroma/local_vector_store.json
PYTHONPATH="$(pwd)" python -c "
import asyncio
from backend.api.main import ingest_sample_regulation
res = asyncio.run(ingest_sample_regulation(current_user={'username': 'setup', 'role': 'admin'}))
print('✓ Sample PPK/PNPK/CP siap:', res['total_regulations_indexed'], 'chunk terindeks')
"

# Cek Ollama (opsional)
echo ""
if command -v ollama >/dev/null 2>&1; then
  echo "✓ Ollama terdeteksi di MacBook."
  if ! ollama list 2>/dev/null | grep -q "qwen2.5"; then
    echo "ℹ (Opsional) Untuk mengaktifkan Chat AI lokal, jalankan: ollama pull qwen2.5:3b"
  fi
else
  echo "ℹ Ollama tidak terdeteksi (OPSIONAL)."
  echo "  Simulasi EHOS + Hyura Floating, PPK/PNPK/CP, Case Manager, & Audit Resume tetap berjalan 100% tanpa Ollama!"
fi

echo ""
echo "================================================================"
echo "  ✅ SETUP MACBOOK SELESAI!"
echo "  Untuk presentasi, cukup klik ganda: start_presentasi_mac.command"
echo "================================================================"
echo ""
read -p "Tekan Enter untuk menutup..."
