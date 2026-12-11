"""
Healthcare AI OS - Audit Engine
Rules-based + AI clinical audit for BPJS claim validation
"""

import json
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from backend.core.config import settings
from backend.core.models import (
    AuditFinding,
    AuditFindingDetail,
    AuditReport,
    ClaimRiskScore,
    ClinicalSummary,
    EvidenceItem,
    RiskLevel,
    SeverityAssessment,
)


# ── Clinical audit rules ─────────────────────────────────────────────────────

DIAGNOSIS_EVIDENCE_RULES: Dict[str, Dict[str, Any]] = {
    # Format: icd10_prefix or diagnosis keyword → required evidence
    "sepsis": {
        "keywords": ["sepsis", "A41", "A40"],
        "required_lab": ["laktat", "kultur darah", "blood culture", "leukosit", "procalcitonin", "pct", "crp"],
        "required_lab_min": 2,
        "required_scoring": ["SOFA", "qSOFA"],
        "required_antibiotic": True,
        "required_monitoring": ["urine output", "saturasi"],
        "missing_risk": RiskLevel.HIGH,
        "regulation_ref": "Panduan BPJS Sepsis, PNPK Sepsis 2022",
    },
    "pneumonia": {
        "keywords": ["pneumonia", "J18", "J15", "J13", "J12"],
        "required_lab": ["leukosit", "wbc", "crp", "procalcitonin"],
        "required_lab_min": 1,
        "required_radiology": ["foto thorax", "rontgen thorax", "chest x-ray"],
        "required_radiology_min": 1,
        "required_antibiotic": True,
        "missing_risk": RiskLevel.HIGH,
        "regulation_ref": "PMK No. 5 Tahun 2014, PNPK Pneumonia",
    },
    "aki": {
        "keywords": ["acute kidney injury", "AKI", "N17"],
        "required_lab": ["kreatinin", "ureum", "urine output", "gfr", "egfr"],
        "required_lab_min": 2,
        "required_monitoring": ["urine output", "balance cairan"],
        "missing_risk": RiskLevel.HIGH,
        "regulation_ref": "PNPK AKI, Panduan BPJS Kritis",
    },
    "ckd": {
        "keywords": ["chronic kidney disease", "CKD", "N18", "gagal ginjal kronik"],
        "required_lab": ["kreatinin", "ureum", "gfr", "egfr", "hemoglobin"],
        "required_lab_min": 2,
        "missing_risk": RiskLevel.MEDIUM,
        "regulation_ref": "PNPK CKD, PMK Hemodialisis",
    },
    "dm": {
        "keywords": ["diabetes mellitus", "DM", "E11", "E10", "E14"],
        "required_lab": ["gds", "gdp", "gd2pp", "hba1c", "glukosa"],
        "required_lab_min": 1,
        "missing_risk": RiskLevel.MEDIUM,
        "regulation_ref": "PNPK DM Tipe 2, PMK No. 5 Tahun 2014",
    },
    "hipertensi": {
        "keywords": ["hipertensi", "hypertension", "I10", "I11"],
        "required_vitals": ["tekanan darah"],
        "required_vitals_min": 1,
        "missing_risk": RiskLevel.LOW,
        "regulation_ref": "PNPK Hipertensi",
    },
    "chf": {
        "keywords": ["congestive heart failure", "CHF", "gagal jantung", "I50"],
        "required_lab": ["bnp", "pro-bnp", "troponin", "crp"],
        "required_lab_min": 1,
        "required_radiology": ["foto thorax", "echocardiografi", "echo"],
        "required_radiology_min": 1,
        "missing_risk": RiskLevel.HIGH,
        "regulation_ref": "PNPK Gagal Jantung, PMK No. 5 Tahun 2014",
    },
    "stroke": {
        "keywords": ["stroke", "CVA", "I63", "I64", "I61"],
        "required_radiology": ["ct scan", "mri"],
        "required_radiology_min": 1,
        "required_lab": ["gds", "pt", "aptt", "inr"],
        "required_lab_min": 1,
        "required_scoring": ["GCS", "NIHSS"],
        "missing_risk": RiskLevel.HIGH,
        "regulation_ref": "PNPK Stroke, Panduan BPJS Neurologi",
    },
    "ventilasi_mekanik": {
        "keywords": ["ventilator", "intubasi", "ETT", "mechanical ventilation"],
        "required_radiology": ["foto thorax"],
        "required_lab": ["agd", "analisa gas darah", "fio2"],
        "required_lab_min": 1,
        "required_monitoring": ["SpO2", "saturasi", "mode ventilator"],
        "missing_risk": RiskLevel.HIGH,
        "regulation_ref": "Panduan BPJS ICU, Tarif INA-CBG Ventilasi Mekanik",
    },
}


class ClinicalAuditEngine:
    """
    Rules-based clinical audit engine.
    Checks evidence completeness against diagnosis-specific rules.
    """

    def run_audit(self, clinical: ClinicalSummary) -> Tuple[List[AuditFindingDetail], List[EvidenceItem]]:
        """
        Main audit entry point.
        Returns (list of findings, list of evidence items).
        """
        findings: List[AuditFindingDetail] = []
        evidence_items: List[EvidenceItem] = []

        # Build evidence inventory from clinical data
        evidence_items = self._build_evidence_inventory(clinical)

        # Check each diagnosis against rules
        all_diagnoses = [d.diagnosis for d in clinical.diagnoses] + \
                        [d.kode_icd10 or "" for d in clinical.diagnoses]

        for rule_name, rule in DIAGNOSIS_EVIDENCE_RULES.items():
            if self._diagnosis_matches(all_diagnoses, rule["keywords"]):
                rule_findings = self._check_rule(rule_name, rule, clinical, evidence_items)
                findings.extend(rule_findings)

        # General checks
        findings.extend(self._check_general_completeness(clinical))
        findings.extend(self._check_chronology(clinical))
        findings.extend(self._check_los_justification(clinical))

        return findings, evidence_items

    def _build_evidence_inventory(self, clinical: ClinicalSummary) -> List[EvidenceItem]:
        items = []

        for lab in clinical.lab_results:
            items.append(EvidenceItem(
                tipe="lab",
                nama=lab.nama_pemeriksaan,
                nilai=lab.nilai,
                tanggal=str(lab.tanggal) if lab.tanggal else None,
                status="ada",
            ))

        for rad in clinical.radiology_results:
            items.append(EvidenceItem(
                tipe="radiologi",
                nama=rad.jenis_pemeriksaan,
                nilai=rad.kesan,
                status="ada",
            ))

        for med in clinical.medications:
            items.append(EvidenceItem(
                tipe="obat",
                nama=med.nama_obat,
                nilai=f"{med.dosis or ''} {med.frekuensi or ''}".strip(),
                status="ada",
            ))

        for proc in clinical.procedures:
            items.append(EvidenceItem(
                tipe="tindakan",
                nama=proc.nama_tindakan,
                status="ada",
            ))

        for vent in clinical.ventilator_records:
            items.append(EvidenceItem(
                tipe="ventilator",
                nama=f"Ventilator - Mode {vent.mode or 'tidak tercatat'}",
                status="ada",
            ))

        return items

    def _diagnosis_matches(self, diagnoses: List[str], keywords: List[str]) -> bool:
        diagnoses_lower = " ".join(diagnoses).lower()
        return any(kw.lower() in diagnoses_lower for kw in keywords)

    def _check_rule(
        self,
        rule_name: str,
        rule: Dict[str, Any],
        clinical: ClinicalSummary,
        evidence_items: List[EvidenceItem],
    ) -> List[AuditFindingDetail]:
        findings = []
        evidence_lower = " ".join(e.nama.lower() for e in evidence_items)
        lab_lower = " ".join(l.nama_pemeriksaan.lower() for l in clinical.lab_results)
        rad_lower = " ".join(r.jenis_pemeriksaan.lower() for r in clinical.radiology_results)
        abx_names = [m.nama_obat.lower() for m in clinical.medications if m.is_antibiotic]

        # Check required labs
        required_labs = rule.get("required_lab", [])
        found_labs = [lab for lab in required_labs if lab.lower() in lab_lower]
        min_labs = rule.get("required_lab_min", 1)

        if required_labs and len(found_labs) < min_labs:
            missing_labs = [l for l in required_labs if l.lower() not in lab_lower]
            findings.append(AuditFindingDetail(
                finding_type=AuditFinding.LAB_MISSING,
                diagnosis_terkait=rule_name.title(),
                deskripsi=f"Pemeriksaan lab tidak lengkap untuk diagnosis {rule_name.title()}. "
                          f"Ditemukan: {', '.join(found_labs) or 'tidak ada'}. "
                          f"Dibutuhkan minimal {min_labs} dari: {', '.join(required_labs)}.",
                regulasi_rujukan=rule.get("regulation_ref"),
                rekomendasi=f"Lengkapi pemeriksaan: {', '.join(missing_labs[:5])}",
                severity=rule.get("missing_risk", RiskLevel.MEDIUM),
                evidence_yang_ada=found_labs,
                evidence_yang_kurang=missing_labs[:5],
            ))

        # Check required radiology
        required_rad = rule.get("required_radiology", [])
        found_rad = [r for r in required_rad if r.lower() in rad_lower]
        min_rad = rule.get("required_radiology_min", 1)

        if required_rad and len(found_rad) < min_rad:
            missing_rad = [r for r in required_rad if r.lower() not in rad_lower]
            findings.append(AuditFindingDetail(
                finding_type=AuditFinding.RADIOLOGY_MISSING,
                diagnosis_terkait=rule_name.title(),
                deskripsi=f"Pemeriksaan radiologi tidak ditemukan untuk {rule_name.title()}. "
                          f"Dibutuhkan: {', '.join(required_rad)}.",
                regulasi_rujukan=rule.get("regulation_ref"),
                rekomendasi=f"Pastikan hasil {', '.join(missing_rad)} terlampir dalam berkas klaim.",
                severity=rule.get("missing_risk", RiskLevel.MEDIUM),
                evidence_yang_ada=found_rad,
                evidence_yang_kurang=missing_rad,
            ))

        # Check antibiotic
        if rule.get("required_antibiotic") and not abx_names:
            findings.append(AuditFindingDetail(
                finding_type=AuditFinding.THERAPY_NOT_DOCUMENTED,
                diagnosis_terkait=rule_name.title(),
                deskripsi=f"Pemberian antibiotik tidak terdokumentasi untuk diagnosis {rule_name.title()}.",
                regulasi_rujukan=rule.get("regulation_ref"),
                rekomendasi="Dokumentasikan nama antibiotik, dosis, frekuensi, dan durasi pemberian.",
                severity=RiskLevel.HIGH,
                evidence_yang_kurang=["Nama antibiotik", "Dosis", "Durasi pemberian"],
            ))

        # Check scoring tools
        for scoring in rule.get("required_scoring", []):
            if scoring.lower() not in (clinical.raw_text or "").lower():
                findings.append(AuditFindingDetail(
                    finding_type=AuditFinding.MISSING_EVIDENCE,
                    diagnosis_terkait=rule_name.title(),
                    deskripsi=f"Skor {scoring} tidak ditemukan dalam dokumen untuk diagnosis {rule_name.title()}.",
                    regulasi_rujukan=rule.get("regulation_ref"),
                    rekomendasi=f"Tambahkan dokumentasi skor {scoring} beserta nilai dan waktu penilaian.",
                    severity=RiskLevel.HIGH,
                    evidence_yang_kurang=[f"Skor {scoring}"],
                ))

        return findings

    def _check_general_completeness(self, clinical: ClinicalSummary) -> List[AuditFindingDetail]:
        findings = []

        # No diagnoses
        if not clinical.diagnoses:
            findings.append(AuditFindingDetail(
                finding_type=AuditFinding.INCOMPLETE_DOCUMENTATION,
                deskripsi="Diagnosis tidak ditemukan dalam resume medis.",
                rekomendasi="Pastikan diagnosis utama dan sekunder tercantum dengan kode ICD-10.",
                severity=RiskLevel.HIGH,
                evidence_yang_kurang=["Diagnosis utama", "Kode ICD-10"],
            ))

        # No ICD-10 codes
        elif not any(d.kode_icd10 for d in clinical.diagnoses):
            findings.append(AuditFindingDetail(
                finding_type=AuditFinding.INCOMPLETE_DOCUMENTATION,
                deskripsi="Kode ICD-10 tidak tercantum untuk diagnosis.",
                rekomendasi="Lengkapi kode ICD-10 untuk semua diagnosis (utama dan sekunder).",
                severity=RiskLevel.HIGH,
                evidence_yang_kurang=["Kode ICD-10"],
            ))

        # No vitals
        if not clinical.vital_signs:
            findings.append(AuditFindingDetail(
                finding_type=AuditFinding.MONITORING_INCOMPLETE,
                deskripsi="Tanda-tanda vital tidak terdokumentasi dalam resume medis.",
                rekomendasi="Lampirkan data monitoring tanda vital (TD, nadi, suhu, SpO2, RR).",
                severity=RiskLevel.MEDIUM,
                evidence_yang_kurang=["Tanda vital masuk", "Monitoring harian"],
            ))

        # LOS but no discharge condition
        if clinical.hospitalization.los_hari and not clinical.hospitalization.cara_keluar:
            findings.append(AuditFindingDetail(
                finding_type=AuditFinding.INCOMPLETE_DOCUMENTATION,
                deskripsi="Kondisi/cara keluar pasien tidak terdokumentasi.",
                rekomendasi="Cantumkan cara keluar: sembuh, APS, meninggal, atau dirujuk.",
                severity=RiskLevel.MEDIUM,
                evidence_yang_kurang=["Cara keluar", "Kondisi saat pulang"],
            ))

        return findings

    def _check_chronology(self, clinical: ClinicalSummary) -> List[AuditFindingDetail]:
        findings = []
        hosp = clinical.hospitalization

        if hosp.tanggal_masuk and hosp.tanggal_keluar:
            if hosp.tanggal_keluar < hosp.tanggal_masuk:
                findings.append(AuditFindingDetail(
                    finding_type=AuditFinding.CHRONOLOGY_INCONSISTENCY,
                    deskripsi=f"Tanggal keluar ({hosp.tanggal_keluar.date()}) lebih awal dari tanggal masuk ({hosp.tanggal_masuk.date()}). Kemungkinan kesalahan input.",
                    rekomendasi="Verifikasi dan perbaiki tanggal masuk/keluar pasien.",
                    severity=RiskLevel.HIGH,
                ))

        return findings

    def _check_los_justification(self, clinical: ClinicalSummary) -> List[AuditFindingDetail]:
        findings = []
        los = clinical.hospitalization.los_hari

        if los and los > 14:
            # Long stay without ventilator or complex procedures
            has_icu_indicator = bool(clinical.ventilator_records) or \
                any("ICU" in (p.nama_tindakan or "") for p in clinical.procedures)
            if not has_icu_indicator:
                findings.append(AuditFindingDetail(
                    finding_type=AuditFinding.MISSING_EVIDENCE,
                    deskripsi=f"LOS {los} hari tergolong panjang tanpa dokumentasi indikasi ICU/prosedur kompleks. "
                              "Verifikator BPJS kemungkinan memerlukan justifikasi medis.",
                    rekomendasi="Sertakan dokumentasi medis yang menjustifikasi lama rawat: progress klinis harian, "
                                "komplikasi, atau kondisi yang memperlambat pemulihan.",
                    severity=RiskLevel.MEDIUM,
                ))

        return findings


class ClaimRiskScorer:
    """Calculates overall claim risk score from audit findings."""

    def calculate_risk(
        self,
        findings: List[AuditFindingDetail],
        clinical: ClinicalSummary,
    ) -> ClaimRiskScore:
        high_count = sum(1 for f in findings if f.severity == RiskLevel.HIGH)
        medium_count = sum(1 for f in findings if f.severity == RiskLevel.MEDIUM)
        total_findings = len(findings)

        # Evidence completeness
        has_labs = bool(clinical.lab_results)
        has_radiology = bool(clinical.radiology_results)
        has_vitals = bool(clinical.vital_signs)
        has_diagnosis = bool(clinical.diagnoses)
        has_icd10 = any(d.kode_icd10 for d in clinical.diagnoses)

        evidence_score = sum([has_labs, has_radiology, has_vitals, has_diagnosis, has_icd10]) / 5.0

        # Documentation score
        has_dpjp = bool(clinical.hospitalization.dokter_dpjp)
        has_los = bool(clinical.hospitalization.los_hari)
        has_discharge = bool(clinical.hospitalization.cara_keluar)
        doc_score = sum([has_dpjp, has_los, has_discharge]) / 3.0

        # Regulatory compliance (inverse of high-risk findings)
        reg_score = max(0.0, 1.0 - (high_count * 0.2 + medium_count * 0.1))

        # Overall risk score (higher = more risk)
        raw_risk = (high_count * 0.25 + medium_count * 0.10) / max(1, total_findings or 1)
        raw_risk = min(1.0, high_count * 0.2 + medium_count * 0.08)

        pending_prob = min(0.95, raw_risk + (0.1 if not has_icd10 else 0))
        dispute_prob = min(0.95, raw_risk * 0.8)

        if raw_risk >= settings.claim_risk_high_threshold:
            risk_level = RiskLevel.HIGH
        elif raw_risk >= settings.claim_risk_medium_threshold:
            risk_level = RiskLevel.MEDIUM
        else:
            risk_level = RiskLevel.LOW

        risk_factors = [f.deskripsi[:80] for f in findings if f.severity == RiskLevel.HIGH][:5]
        mitigating = []
        if has_labs:
            mitigating.append("Pemeriksaan lab tersedia")
        if has_radiology:
            mitigating.append("Pemeriksaan radiologi tersedia")
        if has_icd10:
            mitigating.append("Kode ICD-10 tercantum")

        return ClaimRiskScore(
            overall_score=raw_risk,
            risk_level=risk_level,
            pending_probability=pending_prob,
            dispute_probability=dispute_prob,
            evidence_completeness_score=evidence_score,
            documentation_score=doc_score,
            regulatory_compliance_score=reg_score,
            risk_factors=risk_factors,
            mitigating_factors=mitigating,
        )


# Singletons
audit_engine = ClinicalAuditEngine()
risk_scorer = ClaimRiskScorer()
