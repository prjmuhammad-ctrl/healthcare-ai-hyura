"""
Tests for Clinical Document Parser
"""
import pytest
from backend.processing.clinical_parser import ClinicalDocumentParser

parser = ClinicalDocumentParser()

SAMPLE_RESUME = """
RESUME MEDIS PASIEN

No. Rekam Medis: RM-2024-001234
Nama Pasien: Budi Santoso
Jenis Kelamin: Laki-laki
No. BPJS: 0001234567890

RAWAT INAP
Tanggal Masuk: 10/01/2024
Tanggal Keluar: 20/01/2024
Ruangan: ICU Lt 3
DPJP: dr. Ahmad Fauzi, Sp.PD-KIC
Cara Keluar: Sembuh

Kelas: II

DIAGNOSIS UTAMA:
Sepsis A41.9

DIAGNOSIS SEKUNDER:
- Diabetes Mellitus E11
- Acute Kidney Injury N17.9
- Hipertensi I10

TINDAKAN:
Pemasangan CVC 38.93
Hemodialisis 39.95

TERAPI:
- Meropenem 1g IV q8h
- Norepinephrine 0.1 mcg/kg/menit
- NaCl 0.9% 500cc

PEMERIKSAAN LABORATORIUM:
Hemoglobin: 9.2 g/dL
Leukosit: 24000 /uL
Trombosit: 85000 /uL
Ureum: 120 mg/dL
Kreatinin: 4.5 mg/dL
Laktat: 4.2 mmol/L
Procalcitonin: 45 ng/mL
CRP: 180 mg/L

RADIOLOGI:
Foto Thorax: Kesan: Infiltrat bilateral, cardiomegali

TANDA VITAL SAAT MASUK:
TD: 80/50 mmHg
Nadi: 120 x/menit
Suhu: 38.9 C
RR: 28 x/menit
SpO2: 88%
GCS: 12

VENTILATOR:
Pemasangan ETT tanggal 10/01/2024
Mode: VC-AC
FiO2: 60%
PEEP: 8 cmH2O
"""


def test_parse_patient_info():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    assert result.patient.no_rekam_medis == "RM-2024-001234"
    assert "Budi" in (result.patient.nama or "")
    assert result.patient.no_bpjs == "0001234567890"
    assert result.patient.jenis_kelamin == "Laki-laki"


def test_parse_hospitalization():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    hosp = result.hospitalization
    assert hosp.los_hari == 10
    assert hosp.cara_keluar == "Sembuh"
    assert "Ahmad" in (hosp.dokter_dpjp or "")


def test_parse_diagnoses():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    assert len(result.diagnoses) >= 1
    dx_names = [d.diagnosis.lower() for d in result.diagnoses]
    assert any("sepsis" in d for d in dx_names)


def test_parse_lab_results():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    assert len(result.lab_results) >= 3
    lab_names = [l.nama_pemeriksaan.lower() for l in result.lab_results]
    assert any("laktat" in n or "lactate" in n for n in lab_names)


def test_parse_medications():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    assert len(result.medications) >= 1
    med_names = [m.nama_obat.lower() for m in result.medications]
    assert any("meropenem" in n for n in med_names)
    antibiotics = [m for m in result.medications if m.is_antibiotic]
    assert len(antibiotics) >= 1


def test_parse_vital_signs():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    assert len(result.vital_signs) >= 1
    vs = result.vital_signs[0]
    assert vs.tekanan_darah_sistolik == 80
    assert vs.nadi == 120
    assert vs.saturasi_o2 == 88.0


def test_parse_ventilator():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    assert len(result.ventilator_records) >= 1
    vent = result.ventilator_records[0]
    assert vent.mode == "VC-AC"
    assert vent.fio2 == 60.0


def test_parse_radiology():
    result = parser.parse(SAMPLE_RESUME, "test-001")
    assert len(result.radiology_results) >= 1
    rad_names = [r.jenis_pemeriksaan.lower() for r in result.radiology_results]
    assert any("thorax" in n or "foto" in n for n in rad_names)
