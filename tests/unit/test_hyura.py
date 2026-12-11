"""
Unit tests for Hyura Realtime Clinical Audit Engine & SQLite Session Store
"""
import pytest

from backend.audit.hyura_engine import HyuraEngine
from backend.core.models import (
    HyuraRequest,
    HyuraVitalInput,
    RiskLevel,
    ServiceUnit,
)
from backend.db.hyura_store import HyuraSessionStore


engine = HyuraEngine()


class TestHyuraVitalsAudit:

    def test_critical_sepsis_like_vitals_triggers_red_triage_and_qsofa(self):
        vitals = HyuraVitalInput(
            tekanan_darah_sistolik=85,
            tekanan_darah_diastolik=52,
            nadi=128,
            respirasi=28,
            suhu=39.3,
            saturasi_o2=89.0,
            gcs=14,
        )
        ews, qsofa, triage, alerts = engine.evaluate_vitals(vitals)
        assert triage == "merah"
        assert qsofa == 3
        assert ews >= 7
        params = [a.parameter for a in alerts]
        assert "Tekanan Darah" in params
        assert "Saturasi O2 (SpO2)" in params
        assert "Skor qSOFA" in params

    def test_hypertensive_crisis_triggers_red_triage(self):
        vitals = HyuraVitalInput(
            tekanan_darah_sistolik=195,
            tekanan_darah_diastolik=122,
            nadi=92,
            respirasi=18,
            suhu=36.7,
            saturasi_o2=98.0,
            gcs=15,
        )
        ews, qsofa, triage, alerts = engine.evaluate_vitals(vitals)
        assert triage == "merah"
        assert qsofa == 0
        assert any(a.parameter == "Tekanan Darah" and a.severity == RiskLevel.HIGH for a in alerts)

    def test_normal_vitals_triggers_green_triage(self):
        vitals = HyuraVitalInput(
            tekanan_darah_sistolik=120,
            tekanan_darah_diastolik=78,
            nadi=78,
            respirasi=16,
            suhu=36.8,
            saturasi_o2=99.0,
            gcs=15,
        )
        ews, qsofa, triage, alerts = engine.evaluate_vitals(vitals)
        assert triage == "hijau"
        assert ews == 0
        assert qsofa == 0
        assert alerts == []


class TestHyuraParsingAndPersistence:

    def test_parse_llm_json_extracts_valid_recommendations(self):
        raw_llm = """```json
        {
          "ringkasan_klinis": "Pasien IGD nyeri dada tipikal dengan hipertensi.",
          "rekomendasi_diagnosis": [
            {
              "nama_diagnosis": "Sindrom Koroner Akut",
              "kode_icd10": "I21.9",
              "tipe": "diagnosis_kerja",
              "alasan_klinis": "Nyeri dada kiri menjalar ke lengan kiri dan keringat dingin.",
              "pemeriksaan_lanjutan": ["EKG 12 sadapan segera", "Troponin I"],
              "rekomendasi_terapi": ["Aspirin loading 160-320 mg kunyah", "ISDN 5 mg sublingual"],
              "checklist_klaim_bpjs": ["Lampirkan rekaman EKG 12 sadapan"],
              "sumber_panduan": ["PPK Sindrom Koroner Akut (I21.9)"]
            }
          ]
        }
        ```"""
        parsed = engine._parse_llm_json(raw_llm, ["PPK Sindrom Koroner Akut (I21.9)"])
        assert parsed is not None
        ringkasan, recs = parsed
        assert "nyeri dada" in ringkasan.lower()
        assert len(recs) == 1
        assert recs[0].kode_icd10 == "I21.9"
        assert recs[0].tipe == "diagnosis_kerja"
        assert "EKG 12 sadapan segera" in recs[0].pemeriksaan_lanjutan

    @pytest.mark.asyncio
    async def test_hyura_store_save_list_and_update_status(self, tmp_path):
        store = HyuraSessionStore(db_path=str(tmp_path / "test_hyura.db"))
        req = HyuraRequest(
            unit_layanan=ServiceUnit.POLI,
            poli_tujuan="Poli Penyakit Dalam",
            no_rekam_medis="RM-TEST-99",
            no_kunjungan_ehos="EHOS-99",
            nama_pasien="Test Pasien",
            keluhan_utama="Demam tinggi 4 hari disertai nyeri ulu hati",
            vital_signs=HyuraVitalInput(
                tekanan_darah_sistolik=110,
                tekanan_darah_diastolik=70,
                nadi=104,
                respirasi=20,
                suhu=38.9,
                saturasi_o2=98.0,
            ),
            use_llm=False,
        )
        res = await engine.analyze(req, created_by="dokter")
        store.save_session(res)

        fetched = store.get_session(res.session_id)
        assert fetched is not None
        assert fetched.no_rekam_medis == "RM-TEST-99"
        assert fetched.unit_layanan == ServiceUnit.POLI

        listed = store.list_sessions(unit_layanan="poli", no_rekam_medis="RM-TEST-99")
        assert len(listed) == 1

        updated = store.update_status(res.session_id, "dipantau", "Sudah koordinasi dengan DPJP")
        assert updated is not None
        assert updated.status_case_manager == "dipantau"
        assert updated.catatan_case_manager == "Sudah koordinasi dengan DPJP"
