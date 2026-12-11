"""
Integration tests for Healthcare AI OS API
Run with: pytest tests/integration/ -v
Requires backend running at localhost:8000
"""
import io
import pytest
import requests

BASE_URL = "http://localhost:8000"
TOKEN = None


@pytest.fixture(scope="module")
def auth_token():
    """Get auth token for tests."""
    r = requests.post(f"{BASE_URL}/auth/login", data={
        "username": "verifikator",
        "password": "verif123",
    })
    assert r.status_code == 200
    return r.json()["access_token"]


@pytest.fixture
def headers(auth_token):
    return {"Authorization": f"Bearer {auth_token}"}


def test_health_check():
    r = requests.get(f"{BASE_URL}/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "healthy"
    assert "services" in data


def test_login_success():
    r = requests.post(f"{BASE_URL}/auth/login", data={
        "username": "admin", "password": "admin123"
    })
    assert r.status_code == 200
    assert "access_token" in r.json()


def test_login_failure():
    r = requests.post(f"{BASE_URL}/auth/login", data={
        "username": "admin", "password": "wrong"
    })
    assert r.status_code == 401


def test_get_me(headers):
    r = requests.get(f"{BASE_URL}/auth/me", headers=headers)
    assert r.status_code == 200
    assert "username" in r.json()


def test_upload_medical_resume(headers):
    """Test uploading a text resume medis."""
    sample = b"""
    No. Rekam Medis: RM-TEST-001
    Nama: Test Pasien
    Tanggal Masuk: 01/01/2024
    Tanggal Keluar: 10/01/2024
    Diagnosis Utama: Pneumonia J18.9
    Lab: Leukosit 15000, CRP 80
    Foto Thorax: Infiltrat kanan
    Terapi: Ceftriaxone 2g IV
    """
    files = {"file": ("test_resume.txt", io.BytesIO(sample), "text/plain")}
    r = requests.post(f"{BASE_URL}/upload/medical-resume", headers={
        "Authorization": headers["Authorization"]
    }, files=files)
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is True
    assert "document_id" in data
    return data["document_id"]


def test_ingest_sample_regulations(headers):
    r = requests.post(f"{BASE_URL}/regulation/ingest-sample", headers=headers)
    assert r.status_code == 200
    assert r.json()["success"] is True


def test_regulation_search(headers):
    # First ingest samples
    requests.post(f"{BASE_URL}/regulation/ingest-sample", headers=headers)
    r = requests.post(f"{BASE_URL}/regulation-search", headers=headers, json={
        "query": "persyaratan klaim sepsis BPJS",
        "top_k": 3,
    })
    assert r.status_code == 200
    data = r.json()
    assert "results" in data


def test_chat_endpoint(headers):
    r = requests.post(f"{BASE_URL}/chat", headers=headers, json={
        "message": "Apa saja persyaratan dokumentasi untuk diagnosis sepsis?",
        "include_regulation_context": True,
    })
    assert r.status_code == 200
    data = r.json()
    assert "message" in data
    assert "conversation_id" in data


def test_system_info(headers):
    r = requests.get(f"{BASE_URL}/system/info", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert "llm_model" in data
    assert "regulations_indexed" in data
    assert "hyura_sessions" in data


def test_hyura_realtime_audit_and_case_manager_flow(headers):
    # Ensure sample PPK/PNPK/CP are loaded
    requests.post(f"{BASE_URL}/regulation/ingest-sample", headers=headers)

    # 1. Run Hyura realtime audit (IGD chest pain case, fast PPK mode)
    r = requests.post(f"{BASE_URL}/hyura/analyze", headers=headers, json={
        "unit_layanan": "igd",
        "poli_tujuan": "IGD",
        "no_rekam_medis": "RM-INT-HYURA-01",
        "no_kunjungan_ehos": "EHOS-INT-01",
        "nama_pasien": "Tn. Uji Hyura",
        "usia_tahun": 58,
        "jenis_kelamin": "Laki-laki",
        "keluhan_utama": "Nyeri dada kiri seperti ditekan menjalar ke lengan kiri dan keringat dingin",
        "vital_signs": {
            "tekanan_darah_sistolik": 165,
            "tekanan_darah_diastolik": 98,
            "nadi": 108,
            "respirasi": 23,
            "suhu": 36.8,
            "saturasi_o2": 95,
            "gcs": 15,
        },
        "use_llm": False,
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["triage_level"] in ["merah", "kuning"]
    assert len(data["rekomendasi_diagnosis"]) >= 1
    top_dx = data["rekomendasi_diagnosis"][0]
    assert "koroner" in top_dx["nama_diagnosis"].lower()
    assert len(top_dx["pemeriksaan_lanjutan"]) >= 1
    assert len(top_dx["rekomendasi_terapi"]) >= 1
    session_id = data["session_id"]

    # 2. Case Manager lists & updates session status
    r_list = requests.get(f"{BASE_URL}/hyura/sessions?no_rekam_medis=RM-INT-HYURA-01", headers=headers)
    assert r_list.status_code == 200
    assert any(s["session_id"] == session_id for s in r_list.json()["sessions"])

    r_upd = requests.patch(f"{BASE_URL}/hyura/sessions/{session_id}/status", headers=headers, json={
        "status_case_manager": "dipantau",
        "catatan_case_manager": "EKG dan Troponin sudah diminta di IGD",
    })
    assert r_upd.status_code == 200
    assert r_upd.json()["status_case_manager"] == "dipantau"
