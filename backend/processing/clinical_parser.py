"""
Healthcare AI OS - Clinical Document Parser
Extracts structured clinical entities from raw medical text using NLP + Regex
"""

import re
from datetime import datetime
from typing import List, Optional, Tuple

from loguru import logger

from backend.core.models import (
    ClinicalSummary,
    Diagnosis,
    HospitalizationInfo,
    LabResult,
    Medication,
    MedicalProcedure,
    PatientInfo,
    RadiologyResult,
    VentilatorRecord,
    VitalSign,
)


class ClinicalDocumentParser:
    """
    Parses medical resume text into structured ClinicalSummary.
    Uses regex patterns tuned for Indonesian medical documents.
    Falls back gracefully when data is not found.
    """

    # ── ICD-10 pattern ───────────────────────────────────────
    ICD10_PATTERN = re.compile(
        r"\b([A-Z]\d{2}(?:\.\d{1,2})?)\b"
    )

    # ── Date patterns ────────────────────────────────────────
    DATE_PATTERNS = [
        re.compile(r"(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{4})"),
        re.compile(r"(\d{4})[/\-\.](\d{1,2})[/\-\.](\d{1,2})"),
        re.compile(r"(\d{1,2})\s+(Januari|Februari|Maret|April|Mei|Juni|Juli|"
                   r"Agustus|September|Oktober|November|Desember)\s+(\d{4})",
                   re.IGNORECASE),
    ]

    MONTH_MAP = {
        "januari": 1, "februari": 2, "maret": 3, "april": 4,
        "mei": 5, "juni": 6, "juli": 7, "agustus": 8,
        "september": 9, "oktober": 10, "november": 11, "desember": 12,
    }

    # ── Lab test names ───────────────────────────────────────
    LAB_KEYWORDS = [
        "hemoglobin", "hgb", "hb", "leukosit", "wbc", "eritrosit", "rbc",
        "trombosit", "platelet", "plt", "hematokrit", "hct", "mch", "mcv",
        "ureum", "kreatinin", "creatinine", "gds", "gdp", "gd2pp", "hba1c",
        "sgot", "ast", "sgpt", "alt", "bilirubin", "alkali fosfatase",
        "albumin", "total protein", "natrium", "na", "kalium", "k",
        "klorida", "cl", "ph darah", "pao2", "paco2", "hco3",
        "laktat", "lactate", "procalcitonin", "pct", "crp",
        "troponin", "ck-mb", "inr", "pt", "aptt", "d-dimer",
        "ferritin", "ldh", "gfr", "egfr", "urine lengkap",
        "kultur darah", "blood culture", "sputum kultur",
    ]

    # ── Radiology keywords ───────────────────────────────────
    RADIOLOGY_KEYWORDS = [
        "foto thorax", "rontgen thorax", "chest x-ray", "cxr",
        "ct scan", "ct-scan", "computed tomography",
        "mri", "magnetic resonance",
        "usg", "ultrasonografi", "echocardiografi", "echo",
        "ekg", "ecg", "elektrokardiografi",
        "foto abdomen", "bno ivp",
    ]

    # ── Antibiotic names ─────────────────────────────────────
    ANTIBIOTICS = [
        "ceftriaxone", "cefotaxime", "cefazolin", "ceftazidime",
        "meropenem", "imipenem", "ertapenem",
        "ciprofloxacin", "levofloxacin", "moxifloxacin",
        "metronidazole", "clindamycin", "ampicillin",
        "piperacillin", "tazobactam", "pip-tazo",
        "vancomycin", "linezolid", "teicoplanin",
        "azithromycin", "clarithromycin",
        "gentamicin", "amikacin",
        "fluconazole", "voriconazole",
        "cotrimoxazole", "trimethoprim",
    ]

    def parse(self, text: str, document_id: str) -> ClinicalSummary:
        """
        Main parsing entry point.
        Returns a ClinicalSummary with all extracted entities.
        """
        logger.info(f"Parsing clinical document: {document_id}")

        summary = ClinicalSummary(
            document_id=document_id,
            raw_text=text,
        )

        try:
            summary.patient = self._extract_patient_info(text)
            summary.hospitalization = self._extract_hospitalization(text)
            summary.diagnoses = self._extract_diagnoses(text)
            summary.procedures = self._extract_procedures(text)
            summary.medications = self._extract_medications(text)
            summary.lab_results = self._extract_lab_results(text)
            summary.radiology_results = self._extract_radiology(text)
            summary.vital_signs = self._extract_vital_signs(text)
            summary.ventilator_records = self._extract_ventilator(text)
            summary.clinical_notes = self._extract_clinical_notes(text)
        except Exception as e:
            logger.error(f"Parsing error for {document_id}: {e}")

        logger.info(
            f"Parsed: {len(summary.diagnoses)} dx, "
            f"{len(summary.lab_results)} labs, "
            f"{len(summary.medications)} meds, "
            f"{len(summary.procedures)} procedures"
        )
        return summary

    # ── Patient Info ─────────────────────────────────────────
    def _extract_patient_info(self, text: str) -> PatientInfo:
        info = PatientInfo()

        patterns = {
            "no_rekam_medis": [
                r"(?:No\.?\s*RM|Nomor\s*Rekam\s*Medis|No\.?\s*Rekam\s*Medis)\s*[:\-]?\s*([A-Z0-9\-\/]+)",
                r"RM\s*[:\-]?\s*([A-Z0-9\-\/]+)",
            ],
            "nama": [
                r"(?:Nama\s*Pasien|Nama)\s*[:\-]?\s*([A-Z][A-Za-z\s\.]+?)(?:\n|Umur|Tgl|No\.?)",
            ],
            "no_bpjs": [
                r"(?:No\.?\s*BPJS|Nomor\s*BPJS|Peserta\s*BPJS)\s*[:\-]?\s*(\d{13})",
            ],
            "kelas_perawatan": [
                r"Kelas\s*[:\-]?\s*(I{1,3}|VIP|VVIP|1|2|3)",
                r"Rawat\s*(?:Inap\s*)?Kelas\s*[:\-]?\s*(\w+)",
            ],
        }

        for field, field_patterns in patterns.items():
            for pattern in field_patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    setattr(info, field, match.group(1).strip())
                    break

        # Gender
        if re.search(r"\bLaki-laki\b|\bLaki laki\b|\bPria\b|\bMale\b|\b\bL\b", text, re.IGNORECASE):
            info.jenis_kelamin = "Laki-laki"
        elif re.search(r"\bPerempuan\b|\bWanita\b|\bFemale\b|\bP\b", text, re.IGNORECASE):
            info.jenis_kelamin = "Perempuan"

        return info

    # ── Hospitalization ──────────────────────────────────────
    def _extract_hospitalization(self, text: str) -> HospitalizationInfo:
        info = HospitalizationInfo()

        # Dates
        tgl_masuk = self._find_date_near_keyword(text, ["tanggal masuk", "tgl masuk", "masuk rs", "masuk rumah sakit"])
        tgl_keluar = self._find_date_near_keyword(text, ["tanggal keluar", "tgl keluar", "pulang", "keluar rs"])

        info.tanggal_masuk = tgl_masuk
        info.tanggal_keluar = tgl_keluar

        # Calculate LOS
        if tgl_masuk and tgl_keluar:
            delta = tgl_keluar - tgl_masuk
            info.los_hari = max(1, delta.days)

        # LOS from text if dates not found
        if not info.los_hari:
            los_match = re.search(r"(?:LOS|lama\s+rawat|hari\s+rawat)\s*[:\-]?\s*(\d+)\s*(?:hari)?", text, re.IGNORECASE)
            if los_match:
                info.los_hari = int(los_match.group(1))

        # DPJP
        dpjp_match = re.search(r"(?:DPJP|Dokter\s+Penanggung\s+Jawab|Dokter\s+Utama)\s*[:\-]?\s*(?:dr\.?\s*)?([A-Z][A-Za-z\s\.]+?)(?:\n|Sp\.?|,)", text, re.IGNORECASE)
        if dpjp_match:
            info.dokter_dpjp = f"dr. {dpjp_match.group(1).strip()}"

        # Ward
        ward_match = re.search(r"(?:Ruangan?|Bangsal|Ruang\s+Rawat)\s*[:\-]?\s*([A-Za-z0-9\s]+?)(?:\n|,|;)", text, re.IGNORECASE)
        if ward_match:
            info.ruang_rawat = ward_match.group(1).strip()

        # Discharge condition
        for term, value in [("meninggal", "Meninggal"), ("sembuh", "Sembuh"),
                             ("APS", "APS"), ("rujuk", "Dirujuk")]:
            if re.search(term, text, re.IGNORECASE):
                info.cara_keluar = value
                break

        return info

    # ── Diagnoses ────────────────────────────────────────────
    def _extract_diagnoses(self, text: str) -> List[Diagnosis]:
        diagnoses = []

        # Section-based extraction
        sections = {
            "utama": [r"(?:Diagnosis\s+Utama|Diagnosa\s+Utama|Dx\s+Utama)\s*[:\-]?\s*(.*?)(?:\n|Diagnosis\s+Sekunder|Komplikasi)"],
            "sekunder": [r"(?:Diagnosis\s+Sekunder|Diagnosa\s+Sekunder|Dx\s+Sekunder)\s*[:\-]?\s*(.*?)(?:\n\n|Tindakan|Prosedur)"],
            "komplikasi": [r"(?:Komplikasi|Complication)\s*[:\-]?\s*(.*?)(?:\n|Komorbid)"],
            "komorbid": [r"(?:Komorbid(?:itas)?|Penyakit\s+Penyerta)\s*[:\-]?\s*(.*?)(?:\n\n|Tindakan)"],
        }

        for tipe, patterns in sections.items():
            for pattern in patterns:
                match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
                if match:
                    dx_text = match.group(1).strip()
                    # Split multiple diagnoses on same line
                    for dx_raw in re.split(r"[,;\n]+", dx_text):
                        dx_clean = dx_raw.strip()
                        if len(dx_clean) < 3:
                            continue
                        icd_match = self.ICD10_PATTERN.search(dx_clean)
                        diagnoses.append(Diagnosis(
                            diagnosis=re.sub(r"\b[A-Z]\d{2}(?:\.\d{1,2})?\b", "", dx_clean).strip(),
                            kode_icd10=icd_match.group(1) if icd_match else None,
                            tipe=tipe,
                        ))

        # Fallback: look for ICD-10 codes anywhere
        if not diagnoses:
            for match in self.ICD10_PATTERN.finditer(text):
                context = text[max(0, match.start()-60):match.end()+60]
                diagnoses.append(Diagnosis(
                    diagnosis=context.strip()[:100],
                    kode_icd10=match.group(1),
                    tipe="utama" if not diagnoses else "sekunder",
                ))

        return diagnoses[:20]  # cap at 20

    # ── Lab Results ──────────────────────────────────────────
    def _extract_lab_results(self, text: str) -> List[LabResult]:
        results = []
        text_lower = text.lower()

        for keyword in self.LAB_KEYWORDS:
            if keyword not in text_lower:
                continue
            # Find line containing keyword
            pattern = re.compile(
                rf"{re.escape(keyword)}\s*[:\-]?\s*([<>]?\d+[\.,]?\d*)\s*([a-zA-Z/%µ]*)",
                re.IGNORECASE
            )
            for match in pattern.finditer(text):
                results.append(LabResult(
                    nama_pemeriksaan=keyword.title(),
                    nilai=match.group(1),
                    satuan=match.group(2).strip() if match.group(2) else None,
                ))

        return results[:50]

    # ── Radiology ────────────────────────────────────────────
    def _extract_radiology(self, text: str) -> List[RadiologyResult]:
        results = []
        text_lower = text.lower()

        for keyword in self.RADIOLOGY_KEYWORDS:
            if keyword not in text_lower:
                continue
            # Get surrounding context
            idx = text_lower.index(keyword)
            context = text[idx:idx+500]
            kesan_match = re.search(r"(?:Kesan|Hasil|Kesimpulan|Impression)\s*[:\-]?\s*(.*?)(?:\n\n|Rekomendasi|$)", context, re.IGNORECASE | re.DOTALL)
            results.append(RadiologyResult(
                jenis_pemeriksaan=keyword.title(),
                kesan=kesan_match.group(1).strip()[:300] if kesan_match else None,
            ))

        return results

    # ── Medications ──────────────────────────────────────────
    def _extract_medications(self, text: str) -> List[Medication]:
        medications = []
        text_lower = text.lower()

        for antibiotic in self.ANTIBIOTICS:
            if antibiotic not in text_lower:
                continue
            idx = text_lower.index(antibiotic)
            context = text[idx:idx+150]
            dose_match = re.search(r"(\d+)\s*mg", context, re.IGNORECASE)
            freq_match = re.search(r"(\d+\s*x\s*\d+|\d+\s*x\s*sehari|sekali\s*sehari|twice\s*daily)", context, re.IGNORECASE)
            medications.append(Medication(
                nama_obat=antibiotic.title(),
                dosis=dose_match.group(0) if dose_match else None,
                frekuensi=freq_match.group(0) if freq_match else None,
                is_antibiotic=True,
            ))

        # Non-antibiotic medications
        med_section = re.search(r"(?:Terapi|Pengobatan|Medikasi|Obat-obatan)\s*[:\-]?\s*(.*?)(?:\n\n|\Z)", text, re.IGNORECASE | re.DOTALL)
        if med_section:
            for line in med_section.group(1).split("\n"):
                line = line.strip()
                if len(line) > 5 and any(c.isalpha() for c in line):
                    if not any(m.nama_obat.lower() in line.lower() for m in medications):
                        medications.append(Medication(nama_obat=line[:100]))

        return medications[:30]

    # ── Vital Signs ──────────────────────────────────────────
    def _extract_vital_signs(self, text: str) -> List[VitalSign]:
        vital = VitalSign()

        # Blood pressure
        bp_match = re.search(r"(?:TD|Tekanan\s+Darah)\s*[:\-]?\s*(\d{2,3})\s*/\s*(\d{2,3})\s*(?:mmHg)?", text, re.IGNORECASE)
        if bp_match:
            vital.tekanan_darah_sistolik = int(bp_match.group(1))
            vital.tekanan_darah_diastolik = int(bp_match.group(2))

        # Heart rate
        hr_match = re.search(r"(?:Nadi|HR|Heart\s+Rate)\s*[:\-]?\s*(\d{2,3})\s*(?:x/menit|bpm|x/mnt)?", text, re.IGNORECASE)
        if hr_match:
            vital.nadi = int(hr_match.group(1))

        # Temperature
        temp_match = re.search(r"(?:Suhu|Temperatur|Temp)\s*[:\-]?\s*(\d{2}(?:[.,]\d)?)\s*(?:°C|C)?", text, re.IGNORECASE)
        if temp_match:
            vital.suhu = float(temp_match.group(1).replace(",", "."))

        # SpO2
        spo2_match = re.search(r"(?:SpO2|SaO2|Saturasi)\s*[:\-]?\s*(\d{2,3})\s*%?", text, re.IGNORECASE)
        if spo2_match:
            vital.saturasi_o2 = float(spo2_match.group(1))

        # GCS
        gcs_match = re.search(r"(?:GCS)\s*[:\-]?\s*(\d{1,2})(?:\s*/\s*15)?", text, re.IGNORECASE)
        if gcs_match:
            vital.gcs = int(gcs_match.group(1))

        # Respiratory rate
        rr_match = re.search(r"(?:RR|Respirasi|Pernafasan)\s*[:\-]?\s*(\d{2})\s*(?:x/menit)?", text, re.IGNORECASE)
        if rr_match:
            vital.respirasi = int(rr_match.group(1))

        return [vital] if any([vital.tekanan_darah_sistolik, vital.nadi, vital.suhu]) else []

    # ── Ventilator ───────────────────────────────────────────
    def _extract_ventilator(self, text: str) -> List[VentilatorRecord]:
        if not re.search(r"ventilator|intubasi|ETT|trakeostomi|pemasangan\s+ETT", text, re.IGNORECASE):
            return []

        record = VentilatorRecord()
        mode_match = re.search(r"(?:Mode|Modus)\s*[:\-]?\s*(VC-AC|PC-AC|SIMV|CPAP|PSV|BiPAP|PRVC)", text, re.IGNORECASE)
        if mode_match:
            record.mode = mode_match.group(1).upper()

        fio2_match = re.search(r"FiO2\s*[:\-]?\s*(\d{2,3})\s*%?", text, re.IGNORECASE)
        if fio2_match:
            record.fio2 = float(fio2_match.group(1))

        peep_match = re.search(r"PEEP\s*[:\-]?\s*(\d{1,2})\s*(?:cmH2O)?", text, re.IGNORECASE)
        if peep_match:
            record.peep = float(peep_match.group(1))

        return [record]

    # ── Procedures ───────────────────────────────────────────
    def _extract_procedures(self, text: str) -> List[MedicalProcedure]:
        procedures = []
        section = re.search(r"(?:Tindakan|Prosedur|Operasi|Pembedahan)\s*[:\-]?\s*(.*?)(?:\n\n|\Z)", text, re.IGNORECASE | re.DOTALL)
        if section:
            for line in section.group(1).split("\n"):
                line = line.strip()
                if len(line) > 5:
                    icd9_match = re.search(r"\b(\d{2}\.\d{1,2})\b", line)
                    procedures.append(MedicalProcedure(
                        nama_tindakan=line[:150],
                        kode_icd9cm=icd9_match.group(1) if icd9_match else None,
                    ))
        return procedures[:20]

    # ── Clinical Notes ───────────────────────────────────────
    def _extract_clinical_notes(self, text: str) -> Optional[str]:
        notes_match = re.search(
            r"(?:Catatan\s+Klinis|Anamnesis|Keluhan\s+Utama|Riwayat\s+Penyakit)\s*[:\-]?\s*(.*?)(?:\n\n|Pemeriksaan\s+Fisik|\Z)",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if notes_match:
            return notes_match.group(1).strip()[:1000]
        return None

    # ── Helpers ──────────────────────────────────────────────
    def _find_date_near_keyword(self, text: str, keywords: List[str]) -> Optional[datetime]:
        for keyword in keywords:
            pattern = re.compile(
                rf"{re.escape(keyword)}\s*[:\-]?\s*"
                r"(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{4})",
                re.IGNORECASE,
            )
            match = re.search(pattern, text)
            if match:
                try:
                    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
                    return datetime(year, month, day)
                except ValueError:
                    pass
        return None


# Module-level singleton
clinical_parser = ClinicalDocumentParser()
