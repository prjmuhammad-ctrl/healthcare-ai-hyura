#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "================================================================"
echo "   HYURA · Healthcare AI OS — Mode Presentasi MacBook"
echo "================================================================"

if [ ! -x ".venv/bin/python" ]; then
  echo "⚠ Virtual environment belum dibuat. Jalankan install_mac.command terlebih dahulu!"
  read -p "Tekan Enter untuk menutup..."
  exit 1
fi

export PYTHONPATH="$(pwd)"

# Buka kedua tab presentasi di browser begitu server siap (background helper)
(
  for i in $(seq 1 30); do
    if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8501/_stcore/health >/dev/null 2>&1; then
      open "http://localhost:8000/ehos-demo"
      sleep 1
      open "http://localhost:8501"
      break
    fi
    sleep 1
  done
) &

echo "▶ Menyalakan Backend API (8000) & Dashboard Frontend (8501)..."
echo "  Tab browser akan terbuka otomatis:"
echo "  1. Simulasi EHOS + Hyura Floating : http://localhost:8000/ehos-demo"
echo "  2. Dashboard Case Manager/Casemix : http://localhost:8501"
echo ""
echo "  Tekan Ctrl+C di jendela Terminal ini untuk mematikan aplikasi."
echo ""

.venv/bin/python run.py --no-browser --no-reload
