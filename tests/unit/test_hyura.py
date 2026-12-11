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

    def test_vector_db_list_and_delete_regulations(self, tmp_path):
        from backend.core.models import RegulationChunk, RegulationType
        from backend.retrieval.vector_store import VectorDBManager

        vdb = VectorDBManager()
        vdb._local_path = tmp_path / "local_vector_store.json"
        vdb._init_local_fallback()
        vdb._initialized = True

        chunks = [
            RegulationChunk(
                chunk_id="c1",
                regulation_id="sample-reg-1",
                nama_regulasi="PMK Sample",
                nomor_regulasi="PMK-1",
                tahun=2023,
                kategori=RegulationType.PMK,
                content="Isi PMK sample",
            ),
            RegulationChunk(
                chunk_id="c2",
                regulation_id="upload-pnpk-1",
                nama_regulasi="PNPK Dengue Anak",
                nomor_regulasi="HK.01.07/MENKES/4636/2021",
                tahun=2021,
                kategori=RegulationType.PNPK,
                content="Isi PNPK Dengue bagian 1",
            ),
            RegulationChunk(
                chunk_id="c3",
                regulation_id="upload-pnpk-1",
                nama_regulasi="PNPK Dengue Anak",
                nomor_regulasi="HK.01.07/MENKES/4636/2021",
                tahun=2021,
                kategori=RegulationType.PNPK,
                content="Isi PNPK Dengue bagian 2",
            ),
        ]
        assert vdb.add_regulation_chunks(chunks, [[0.1] * 4 for _ in chunks]) is True

        regs = vdb.list_regulations()
        assert len(regs) == 2
        # Uploaded doc appears before sample doc
        assert regs[0]["regulation_id"] == "upload-pnpk-1"
        assert regs[0]["chunk_count"] == 2
        assert regs[0]["is_sample"] is False
        assert regs[0]["hyura_ready"] is True
        assert regs[1]["regulation_id"] == "sample-reg-1"
        assert regs[1]["is_sample"] is True
        assert regs[1]["hyura_ready"] is False

        deleted = vdb.delete_regulation("upload-pnpk-1")
        assert deleted == 2
        assert len(vdb.list_regulations()) == 1

    def test_age_group_classification_and_guideline_target_age(self):
        child_req = HyuraRequest(
            unit_layanan=ServiceUnit.POLI,
            poli_tujuan="POLI ANAK",
            usia_tahun=8,
            keluhan_utama="Demam tinggi 4 hari disertai bintik merah",
        )
        adult_req = HyuraRequest(
            unit_layanan=ServiceUnit.POLI,
            poli_tujuan="POLI PENYAKIT DALAM",
            usia_tahun=27,
            keluhan_utama="Demam tinggi 4 hari disertai bintik merah",
        )
        poli_only_child = HyuraRequest(
            unit_layanan=ServiceUnit.POLI,
            poli_tujuan="[10-12-2026] POLI ANAK",
            usia_tahun=None,
            keluhan_utama="Demam tinggi 3 hari",
        )
        assert engine.classify_age_group(child_req) == "anak"
        assert engine.classify_age_group(adult_req) == "dewasa"
        assert engine.classify_age_group(poli_only_child) == "anak"

        assert engine.classify_guideline_target_age("PNPK Tatalaksana Infeksi Dengue Anak dan Remaja") == "anak"
        assert engine.classify_guideline_target_age("PPK Demam Berdarah Dengue - DBD (A91)") == "umum"
        assert engine.classify_guideline_target_age("PPK Pneumonia Dewasa (J18.9)") == "dewasa"

    def test_clinical_card_store_and_pdf_noise_filtering(self, tmp_path):
        from backend.core.models import ClinicalCard
        from backend.db.clinical_card_store import ClinicalCardStore

        card_store = ClinicalCardStore(db_path=str(tmp_path / "cards.db"))
        card = ClinicalCard(
            regulation_id="reg-dengue-anak",
            nama_diagnosis="Infeksi Dengue Anak dan Remaja",
            kode_icd10="A91",
            target_usia="anak",
            diagnosis_banding=["Demam Tifoid (A01.0)", "Chikungunya (A92.0)"],
            pemeriksaan_lanjutan=["Darah perifer lengkap serial (Hb, Ht, Leukosit, Trombosit)", "NS1 Antigen hari 1-3"],
            rekomendasi_terapi=["Terapi cairan kristaloid sesuai berat badan anak", "Parasetamol 10-15 mg/kgBB/kali"],
            checklist_klaim_bpjs=["Lampirkan hasil trombosit & hematokrit serial"],
            verified_by_rs=True,
            updated_by="admin",
        )
        card_store.save_card(card)

        fetched = card_store.get_card("reg-dengue-anak")
        assert fetched is not None
        assert fetched.kode_icd10 == "A91"
        assert fetched.verified_by_rs is True
        assert fetched.target_usia == "anak"

        statuses = card_store.list_card_statuses()
        assert statuses["reg-dengue-anak"]["verified_by_rs"] is True
        assert statuses["reg-dengue-anak"]["kode_icd10"] == "A91"

        # Verify PDF sentence reconstruction drops captions/Bab I noise and keeps clean clinical sentences
        noisy_chunks = [
            "BAB III\nGambar 3. Masalah klinis selama fase perjalanan penyakit dengue\n"
            "Sumber: WHO. Dengue guidelines for diagnosis, treatment and control, 2009.\n"
            "Belum semua tenaga kesehatan mampu mengidentifikasi dengue secara dini.\n"
            "Pemeriksaan darah perifer lengkap serial dilakukan untuk memantau penurunan trombosit dan kenaikan hematokrit pada anak.\n"
            "dengan terjadinya edema paru dan gagal jantung."
        ]
        cleaned = engine._reconstruct_pdf_sentences(noisy_chunks)
        assert len(cleaned) == 1
        assert "darah perifer lengkap serial" in cleaned[0].lower()

        # Safe ICD-10 extractor must not pick random non-ICD codes from PDF body
        assert engine._extract_icd10_safe("PNPK Infeksi Dengue Anak", "Lihat Gambar P11 dan Tabel S74.") is None
        assert engine._extract_icd10_safe("PPK DBD (A91)", "Kode ICD-10: A91") == "A91"

        assert card_store.delete_card("reg-dengue-anak") is True
        assert card_store.get_card("reg-dengue-anak") is None
