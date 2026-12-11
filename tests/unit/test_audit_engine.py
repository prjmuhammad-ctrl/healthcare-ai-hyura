"""
Tests for Clinical Audit Engine and Risk Scorer
"""
import pytest
from backend.audit.audit_engine import ClinicalAuditEngine, ClaimRiskScorer
from backend.core.models import (
    ClinicalSummary, Diagnosis, LabResult, Medication,
    MedicalProcedure, RadiologyResult, VitalSign, RiskLevel,
)

engine = ClinicalAuditEngine()
scorer = ClaimRiskScorer()


def make_sepsis_summary(with_evidence=True) -> ClinicalSummary:
    summary = ClinicalSummary(document_id="test-audit-001")
    summary.diagnoses = [
        Diagnosis(diagnosis="Sepsis", kode_icd10="A41.9", tipe="utama"),
    ]
    if with_evidence:
        summary.lab_results = [
            LabResult(nama_pemeriksaan="Laktat", nilai="4.2", satuan="mmol/L"),
            LabResult(nama_pemeriksaan="Kultur Darah", nilai="positif"),
            LabResult(nama_pemeriksaan="Procalcitonin", nilai="45", satuan="ng/mL"),
        ]
        summary.medications = [
            Medication(nama_obat="Meropenem", dosis="1g", is_antibiotic=True),
        ]
        summary.vital_signs = [VitalSign(tekanan_darah_sistolik=80, nadi=120, suhu=38.9)]
    return summary


def make_pneumonia_summary(with_xray=True) -> ClinicalSummary:
    summary = ClinicalSummary(document_id="test-audit-002")
    summary.diagnoses = [
        Diagnosis(diagnosis="Pneumonia", kode_icd10="J18.9", tipe="utama"),
    ]
    summary.lab_results = [
        LabResult(nama_pemeriksaan="Leukosit", nilai="18000"),
        LabResult(nama_pemeriksaan="CRP", nilai="120"),
    ]
    if with_xray:
        summary.radiology_results = [
            RadiologyResult(jenis_pemeriksaan="Foto Thorax", kesan="Infiltrat kanan"),
        ]
    summary.medications = [
        Medication(nama_obat="Ceftriaxone", dosis="2g", is_antibiotic=True),
    ]
    return summary


class TestAuditEngine:

    def test_sepsis_with_full_evidence_has_fewer_findings(self):
        summary = make_sepsis_summary(with_evidence=True)
        findings, _ = engine.run_audit(summary)
        high_findings = [f for f in findings if f.severity == RiskLevel.HIGH]
        # With full evidence, should have minimal or no high-risk findings
        assert len(high_findings) <= 2

    def test_sepsis_without_evidence_has_high_risk_findings(self):
        summary = make_sepsis_summary(with_evidence=False)
        findings, _ = engine.run_audit(summary)
        high_findings = [f for f in findings if f.severity == RiskLevel.HIGH]
        assert len(high_findings) >= 2  # lab + antibiotic missing

    def test_sepsis_missing_antibiotic_flagged(self):
        summary = make_sepsis_summary(with_evidence=True)
        summary.medications = []  # Remove antibiotics
        findings, _ = engine.run_audit(summary)
        finding_types = [f.finding_type for f in findings]
        assert "therapy_not_documented" in finding_types

    def test_pneumonia_missing_xray_flagged(self):
        summary = make_pneumonia_summary(with_xray=False)
        findings, _ = engine.run_audit(summary)
        finding_types = [f.finding_type for f in findings]
        assert "radiology_missing" in finding_types

    def test_no_diagnosis_flagged(self):
        summary = ClinicalSummary(document_id="test-003")
        summary.diagnoses = []
        findings, _ = engine.run_audit(summary)
        finding_types = [f.finding_type for f in findings]
        assert "incomplete_documentation" in finding_types

    def test_no_icd10_flagged(self):
        summary = ClinicalSummary(document_id="test-004")
        summary.diagnoses = [Diagnosis(diagnosis="Hipertensi", kode_icd10=None, tipe="utama")]
        findings, _ = engine.run_audit(summary)
        icd_findings = [f for f in findings if "ICD-10" in f.deskripsi or "icd" in f.deskripsi.lower()]
        assert len(icd_findings) >= 1

    def test_evidence_inventory_built_correctly(self):
        summary = make_sepsis_summary(with_evidence=True)
        _, evidence = engine.run_audit(summary)
        ev_types = [e.tipe for e in evidence]
        assert "lab" in ev_types
        assert "obat" in ev_types


class TestClaimRiskScorer:

    def test_high_risk_when_many_high_findings(self):
        summary = make_sepsis_summary(with_evidence=False)
        findings, _ = engine.run_audit(summary)
        score = scorer.calculate_risk(findings, summary)
        # Without evidence, should be high or medium risk
        assert score.risk_level in [RiskLevel.HIGH, RiskLevel.MEDIUM]

    def test_low_risk_with_complete_evidence(self):
        summary = make_pneumonia_summary(with_xray=True)
        summary.vital_signs = [VitalSign(tekanan_darah_sistolik=120, nadi=90)]
        findings, _ = engine.run_audit(summary)
        score = scorer.calculate_risk(findings, summary)
        # Full evidence should lower risk
        assert score.evidence_completeness_score >= 0.6

    def test_score_fields_valid(self):
        summary = make_sepsis_summary()
        findings, _ = engine.run_audit(summary)
        score = scorer.calculate_risk(findings, summary)
        assert 0.0 <= score.overall_score <= 1.0
        assert 0.0 <= score.pending_probability <= 1.0
        assert 0.0 <= score.dispute_probability <= 1.0
        assert score.risk_level in [RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH]
