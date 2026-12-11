"""
Healthcare AI OS + Hyura - Portable Transfer Packager for MacBook / Cross-Platform
Creates dist/HealthcareAI_Hyura_MacBook.zip with clean source files and POSIX +x permissions.
"""

import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "dist"
OUT_ZIP = OUT_DIR / "HealthcareAI_Hyura_MacBook.zip"
TOP_FOLDER = "HealthcareAI_Hyura"

INCLUDE_DIRS = [
    "backend",
    "frontend",
    "ehos_extension",
    "tests",
]

INCLUDE_FILES = [
    "run.py",
    ".env.example",
    "requirements-portable.txt",
    "requirements.txt",
    "pytest.ini",
    "README.md",
    "PANDUAN_MACBOOK.md",
    "contoh_resume_medis_demo.txt",
    "install_mac.command",
    "start_presentasi_mac.command",
]

EXCLUDE_PARTS = {
    "__pycache__",
    ".pytest_cache",
    ".venv",
    ".venv311",
    ".git",
    "dist",
    "logs",
}

EXECUTABLE_SUFFIXES = {".command", ".sh"}


def should_skip(path: Path) -> bool:
    if any(part in EXCLUDE_PARTS for part in path.parts):
        return True
    if path.suffix in {".pyc", ".pyo", ".log"}:
        return True
    return False


def add_file_to_zip(zf: zipfile.ZipFile, src: Path, rel_path: str):
    arcname = f"{TOP_FOLDER}/{rel_path.replace(os.sep, '/')}"
    data = src.read_bytes()

    info = zipfile.ZipInfo(arcname)
    info.compress_type = zipfile.ZIP_DEFLATED

    # Normalize shell/command scripts to LF and set POSIX 0755 executable permissions
    if src.suffix.lower() in EXECUTABLE_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
        info.create_system = 3  # Unix
        info.external_attr = (0o100755 & 0xFFFF) << 16
    else:
        info.create_system = 3  # Unix
        info.external_attr = (0o100644 & 0xFFFF) << 16

    zf.writestr(info, data)


def build_package():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    count = 0

    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in INCLUDE_FILES:
            fpath = ROOT / fname
            if fpath.exists():
                add_file_to_zip(zf, fpath, fname)
                count += 1

        for dname in INCLUDE_DIRS:
            dpath = ROOT / dname
            if not dpath.exists():
                continue
            for fpath in sorted(dpath.rglob("*")):
                if fpath.is_file() and not should_skip(fpath):
                    rel = str(fpath.relative_to(ROOT))
                    add_file_to_zip(zf, fpath, rel)
                    count += 1

    size_kb = OUT_ZIP.stat().st_size / 1024
    print(f"PACKAGE_OK: {OUT_ZIP} ({count} files, {size_kb:.1f} KB)")


if __name__ == "__main__":
    build_package()
