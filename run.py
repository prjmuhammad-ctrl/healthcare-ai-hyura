"""
Healthcare AI OS - Unified Runner
Single command to start backend API + frontend UI
"""

import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
import socket

if os.name == "nt":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ANSI colors
G = "\033[92m"  # Green
Y = "\033[93m"  # Yellow
R = "\033[91m"  # Red
B = "\033[94m"  # Blue
W = "\033[97m"  # White
BOLD = "\033[1m"
RESET = "\033[0m"


def print_banner():
    print(f"""
{B}{BOLD}╔══════════════════════════════════════════════════════════════╗
║            🏥  Healthcare AI Operating System  🏥            ║
║       RAG + SLM Lokal · Rumah Sakit Indonesia · BPJS         ║
╚══════════════════════════════════════════════════════════════╝{RESET}
""")


def find_python_executable() -> str:
    """Locate a Python interpreter that has uvicorn and streamlit installed."""
    candidates = [
        sys.executable,
        str(Path(".venv311/Scripts/python.exe").absolute()),
        str(Path(".venv/Scripts/python.exe").absolute()),
        str(Path(".venv311/bin/python").absolute()),
        str(Path(".venv/bin/python").absolute()),
    ]
    seen = set()
    for exe in candidates:
        if not exe or exe in seen or not Path(exe).exists():
            continue
        seen.add(exe)
        try:
            res = subprocess.run(
                [exe, "-c", "import uvicorn, streamlit, fastapi"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            if res.returncode == 0:
                return exe
        except Exception:
            continue
    return sys.executable


PYTHON_EXE = sys.executable


def check_python():
    global PYTHON_EXE
    PYTHON_EXE = find_python_executable()
    ver = sys.version_info
    if ver < (3, 10):
        print(f"{R}❌ Python 3.10+ diperlukan. Versi Anda: {ver.major}.{ver.minor}{RESET}")
        sys.exit(1)
    if Path(PYTHON_EXE).resolve() != Path(sys.executable).resolve():
        print(f"{G}✓ Python {ver.major}.{ver.minor}.{ver.micro} (menggunakan venv: {PYTHON_EXE}){RESET}")
    else:
        print(f"{G}✓ Python {ver.major}.{ver.minor}.{ver.micro}{RESET}")


def check_env():
    env_file = Path(".env")
    if not env_file.exists():
        example = Path(".env.example")
        if example.exists():
            import shutil
            shutil.copy(example, env_file)
            print(f"{Y}⚠ .env dibuat dari .env.example — sesuaikan konfigurasi jika perlu{RESET}")
        else:
            print(f"{Y}⚠ .env tidak ditemukan — menggunakan default settings{RESET}")
    else:
        print(f"{G}✓ .env ditemukan{RESET}")


def check_ollama():
    """Check if Ollama is running and model available."""
    import json
    import urllib.request
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://localhost:11434/api/tags", timeout=3) as r:
            data = json.loads(r.read())
            models = [m["name"] for m in data.get("models", [])]
            matched = [m for m in models if "qwen2.5" in m]
            if matched:
                print(f"{G}✓ Ollama berjalan — model tersedia: {', '.join(matched)}{RESET}")
                return True
            else:
                print(f"{Y}⚠ Ollama berjalan tapi model qwen2.5 belum ada (tersedia: {', '.join(models) or 'kosong'}){RESET}")
                print(f"{Y}  Jalankan: ollama pull qwen2.5:3b{RESET}")
                return False
    except Exception:
        print(f"{Y}⚠ Ollama tidak berjalan. Jalankan: ollama serve{RESET}")
        print(f"{Y}  Sistem tetap bisa digunakan (tanpa AI reasoning){RESET}")
        return False


def create_dirs():
    dirs = [
        "./data/uploads", "./data/outputs", "./data/regulations",
        "./data/chroma", "./logs",
    ]
    for d in dirs:
        Path(d).mkdir(parents=True, exist_ok=True)
    print(f"{G}✓ Direktori data siap{RESET}")


def install_deps():
    print(f"\n{B}Menginstall dependencies...{RESET}")
    try:
        subprocess.run(
            [PYTHON_EXE, "-m", "pip", "install", "-r", "requirements.txt",
             "--quiet", "--no-warn-script-location"],
            check=True,
        )
        print(f"{G}✓ Dependencies terinstall{RESET}")
    except subprocess.CalledProcessError:
        print(f"{Y}⚠ Beberapa package gagal install (mungkin sudah terinstall){RESET}")


def start_backend():
    """Start FastAPI backend server."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(".").absolute())
    port = env.get("BACKEND_PORT", os.environ.get("BACKEND_PORT", None))
    if port is None:
        port = 8000
    else:
        try:
            port = int(port)
        except Exception:
            port = 8000

    cmd = [
        PYTHON_EXE, "-m", "uvicorn",
        "backend.api.main:app",
        "--host", "0.0.0.0",
        "--port", str(port),
        "--log-level", "info",
    ]
    if "--no-reload" not in sys.argv:
        cmd.append("--reload")

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE if "--quiet" in sys.argv else None,
        stderr=subprocess.PIPE if "--quiet" in sys.argv else None,
    )
    return proc


def start_frontend(backend_url: str = "http://localhost:8000"):
    """Start Streamlit frontend."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(".").absolute())
    env["API_BASE"] = backend_url
    port = env.get("FRONTEND_PORT", os.environ.get("FRONTEND_PORT", None))
    if port is None:
        port = 8501
    else:
        try:
            port = int(port)
        except Exception:
            port = 8501

    proc = subprocess.Popen(
        [
            PYTHON_EXE, "-m", "streamlit", "run",
            "frontend/app.py",
            "--server.port", str(port),
            "--server.address", "0.0.0.0",
            "--server.headless", "true",
            "--browser.gatherUsageStats", "false",
        ],
        env=env,
    )
    return proc


def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.5)
        s.connect((host, port))
        s.close()
        return True
    except Exception:
        return False


def find_free_port(start_port: int = 8000, host: str = "127.0.0.1") -> int:
    port = start_port
    for _ in range(100):
        if not is_port_in_use(port, host=host):
            return port
        port += 1
    raise RuntimeError("No free port found")


def wait_for_server(url: str, timeout: int = 30) -> bool:
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    start = time.time()
    while time.time() - start < timeout:
        try:
            with opener.open(url, timeout=2):
                return True
        except Exception:
            time.sleep(1)
    return False


def main():
    print_banner()

    # Pre-flight checks
    print(f"{BOLD}Pre-flight checks:{RESET}")
    check_python()
    check_env()
    create_dirs()
    check_ollama()

    # Check if we need to install
    if "--install" in sys.argv or not Path("requirements.txt").exists():
        install_deps()

    print(f"\n{BOLD}Menjalankan services:{RESET}")

    # Start backend
    print(f"{B}▶ Starting Backend API (FastAPI)...{RESET}")
    # allow env override or auto-find free port
    backend_port = int(os.environ.get("BACKEND_PORT", 8000))
    if is_port_in_use(backend_port):
        new_backend_port = find_free_port(backend_port)
        print(f"{Y}⚠ Port {backend_port} sedang dipakai — menggunakan port {new_backend_port}{RESET}")
        os.environ["BACKEND_PORT"] = str(new_backend_port)
        backend_port = new_backend_port
    backend_proc = start_backend()
    time.sleep(2)

    # Wait for backend
    backend_url = f"http://localhost:{backend_port}"
    if wait_for_server(f"{backend_url}/health", timeout=25):
        print(f"{G}✓ Backend API berjalan di {backend_url}{RESET}")
        print(f"{G}  Dokumentasi API: {backend_url}/docs{RESET}")
    elif backend_proc.poll() is not None:
        print(f"{R}❌ Backend API gagal dijalankan (exit code {backend_proc.returncode}){RESET}")
        sys.exit(1)
    else:
        print(f"{Y}⚠ Backend belum siap (mungkin masih starting){RESET}")

    # Start frontend
    print(f"{B}▶ Starting Frontend (Streamlit)...{RESET}")
    frontend_port = int(os.environ.get("FRONTEND_PORT", 8501))
    if is_port_in_use(frontend_port):
        new_frontend_port = find_free_port(frontend_port)
        print(f"{Y}⚠ Port {frontend_port} sedang dipakai — menggunakan port {new_frontend_port}{RESET}")
        os.environ["FRONTEND_PORT"] = str(new_frontend_port)
        frontend_port = new_frontend_port
    frontend_proc = start_frontend(backend_url=backend_url)
    frontend_url = f"http://localhost:{frontend_port}"
    if wait_for_server(f"{frontend_url}/_stcore/health", timeout=25):
        print(f"{G}✓ Frontend UI berjalan di {frontend_url}{RESET}")
    elif frontend_proc.poll() is not None:
        print(f"{R}❌ Frontend UI gagal dijalankan (exit code {frontend_proc.returncode}){RESET}")
        backend_proc.terminate()
        sys.exit(1)
    else:
        print(f"{Y}⚠ Frontend belum siap (mungkin masih starting){RESET}")
    print(f"""
{G}{BOLD}═══════════════════════════════════════════════
  ✅ Healthcare AI OS berhasil dijalankan!
═══════════════════════════════════════════════{RESET}

{BOLD}URL Akses:{RESET}
  🖥️  Frontend UI  → {W}{frontend_url}{RESET}
  🔌  Backend API  → {W}{backend_url}{RESET}
  📚  API Docs     → {W}{backend_url}/docs{RESET}

{BOLD}Login Credentials:{RESET}
  admin       / admin123    (Administrator)
  verifikator / verif123    (Verifikator BPJS)
  casemix     / casemix123  (Tim Casemix)

{BOLD}Langkah pertama:{RESET}
  1. Buka {W}{frontend_url}{RESET}
  2. Login dengan akun di atas
  3. Klik "Load Sample Regulasi" di Dashboard
  4. Upload resume medis dan jalankan audit

{Y}Tekan Ctrl+C untuk menghentikan sistem{RESET}
""")

    # Open browser
    if "--no-browser" not in sys.argv:
        try:
            time.sleep(2)
            webbrowser.open(frontend_url)
        except Exception:
            pass

    # Keep running
    try:
        backend_proc.wait()
    except KeyboardInterrupt:
        print(f"\n{Y}Menghentikan services...{RESET}")
        backend_proc.terminate()
        frontend_proc.terminate()
        print(f"{G}Sistem berhasil dihentikan.{RESET}")


if __name__ == "__main__":
    main()
