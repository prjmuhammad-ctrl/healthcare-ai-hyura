"""
Healthcare AI OS - Core Data Models
Clinical, Regulatory, and Audit domain models
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


# ============================================================
# ENUMS
# ============================================================

class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ClaimStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DISPUTED = "disputed"
    REJECTED = "rejected"
    IN_REVIEW = "in_review"


class DocumentType(str, Enum):
    RESUME_MEDIS = "resume_medis"
    SOAP = "soap"
    CPPT = "cppt"
    LAB_RESULT = "lab_result"
    RADIOLOGY = "radiology"
    MEDICATION = "medication"
    PROCEDURE = "procedure"
    REGULATION = "regulation"
    SOP = "sop"
    CLINICAL_PATHWAY = "clinical_pathway"


class RegulationType(str, Enum):
    PMK = "pmk"           # Peraturan Menteri Kesehatan
    KMK = "kmk"           # Keputusan Menteri Kesehatan
    INA_CBG = "ina_cbg"   # Indonesian Case Base Groups
    SOP = "sop"           # Standard Operating Procedure
    PPK = "ppk"           # Panduan Praktik Klinis RS
    CLINICAL_PATHWAY = "clinical_pathway"
    BPJS_GUIDELINE = "bpjs_guideline"
    DIREKTUR = "kebijakan_direktur"
    PNPK = "pnpk"         # Pedoman Nasional Pelayanan Kedokteran
    SATUSEHAT = "satusehat"


class AuditFinding(str, Enum):
    MISSING_EVIDENCE = "missing_evidence"
    INCOMPLETE_DOCUMENTATION = "incomplete_documentation"
    CHRONOLOGY_INCONSISTENCY = "chronology_inconsistency"
    POTENTIAL_UNDERCODING = "potential_undercoding"
    POTENTIAL_UPCODING = "potential_upcoding"
    DIAGNOSIS_EVIDENCE_MISMATCH = "diagnosis_evidence_mismatch"
    THERAPY_NOT_DOCUMENTED = "therapy_not_documented"
    LAB_MISSING = "lab_missing"
    RADIOLOGY_MISSING = "radiology_missing"
    MONITORING_INCOMPLETE = "monitoring_incomplete"


class UserRole(str, Enum):
    ADMIN = "admin"
    DOKTER = "dokter"
    VERIFIKATOR = "verifikator"
    CASEMIX = "casemix"
    CASE_MANAGER = "case_manager"
    PERAWAT = "perawat"
    REKAM_MEDIS = "rekam_medis"
    AUDITOR = "auditor"


class ServiceUnit(str, Enum):
    IGD = "igd"
    POLI = "poli"


# ============================================================
# CLINICAL MODELS
# ============================================================

class VitalSign(BaseModel):
    timestamp: Optional[datetime] = None
    tekanan_darah_sistolik: Optional[int] = None
    tekanan_darah_diastolik: Optional[int] = None
    nadi: Optional[int] = None
    suhu: Optional[float] = None
    respirasi: Optional[int] = None
    saturasi_o2: Optional[float] = None
    gcs: Optional[int] = None
    urine_output_ml: Optional[float] = None


class LabResult(BaseModel):
    nama_pemeriksaan: str
    nilai: Optional[str] = None
    satuan: Optional[str] = None
    nilai_normal: Optional[str] = None
    status: Optional[str] = None  # normal, high, low, critical
    tanggal: Optional[datetime] = None
    lab_id: Optional[str] = None


class RadiologyResult(BaseModel):
    jenis_pemeriksaan: str  # Foto Thorax, CT Scan, USG, etc.
    tanggal: Optional[datetime] = None
    kesan: Optional[str] = None
    kesimpulan: Optional[str] = None
    dokter_radiologi: Optional[str] = None


class Medication(BaseModel):
    nama_obat: str
    dosis: Optional[str] = None
    frekuensi: Optional[str] = None
    rute: Optional[str] = None  # oral, IV, IM, SC
    tanggal_mulai: Optional[datetime] = None
    tanggal_selesai: Optional[datetime] = None
    indikasi: Optional[str] = None
    is_antibiotic: bool = False


class MedicalProcedure(BaseModel):
    nama_tindakan: str
    kode_icd9cm: Optional[str] = None
    tanggal: Optional[datetime] = None
    dokter_operator: Optional[str] = None
    catatan: Optional[str] = None


class Diagnosis(BaseModel):
    diagnosis: str
    kode_icd10: Optional[str] = None
    tipe: str = "utama"  # utama, sekunder, komplikasi, komorbid
    tanggal_ditegakkan: Optional[datetime] = None
    dokter: Optional[str] = None


class VentilatorRecord(BaseModel):
    tanggal_mulai: Optional[datetime] = None
    tanggal_selesai: Optional[datetime] = None
    mode: Optional[str] = None   # AC, SIMV, CPAP, PSV
    fio2: Optional[float] = None
    peep: Optional[float] = None
    tidal_volume: Optional[float] = None
    indikasi: Optional[str] = None
    durasi_jam: Optional[float] = None


# ============================================================
# PATIENT & MEDICAL RESUME MODELS
# ============================================================

class PatientInfo(BaseModel):
    no_rekam_medis: Optional[str] = None
    nama: Optional[str] = None
    tanggal_lahir: Optional[str] = None
    jenis_kelamin: Optional[str] = None
    no_bpjs: Optional[str] = None
    kelas_perawatan: Optional[str] = None  # I, II, III, VIP
    penjamin: Optional[str] = None         # BPJS, Umum, Asuransi


class HospitalizationInfo(BaseModel):
    no_episode: Optional[str] = None
    tanggal_masuk: Optional[datetime] = None
    tanggal_keluar: Optional[datetime] = None
    los_hari: Optional[int] = None          # Length of Stay
    cara_masuk: Optional[str] = None        # IGD, Elective, Rujukan
    cara_keluar: Optional[str] = None       # Sembuh, APS, Meninggal, Rujuk
    ruang_rawat: Optional[str] = None
    dokter_dpjp: Optional[str] = None


class ClinicalSummary(BaseModel):
    """Structured output of clinical document parsing"""
    id: UUID = Field(default_factory=uuid4)
    document_id: str
    patient: PatientInfo = Field(default_factory=PatientInfo)
    hospitalization: HospitalizationInfo = Field(default_factory=HospitalizationInfo)
    diagnoses: List[Diagnosis] = Field(default_factory=list)
    procedures: List[MedicalProcedure] = Field(default_factory=list)
    medications: List[Medication] = Field(default_factory=list)
    lab_results: List[LabResult] = Field(default_factory=list)
    radiology_results: List[RadiologyResult] = Field(default_factory=list)
    vital_signs: List[VitalSign] = Field(default_factory=list)
    ventilator_records: List[VentilatorRecord] = Field(default_factory=list)
    clinical_notes: Optional[str] = None
    raw_text: Optional[str] = None
    parsed_at: datetime = Field(default_factory=datetime.utcnow)


# ============================================================
# REGULATION MODELS
# ============================================================

class RegulationChunk(BaseModel):
    chunk_id: str
    regulation_id: str
    nama_regulasi: str
    nomor_regulasi: Optional[str] = None
    tahun: Optional[int] = None
    kategori: RegulationType
    pasal: Optional[str] = None
    ayat: Optional[str] = None
    content: str
    halaman: Optional[int] = None
    versi: str = "1.0"
    tanggal_berlaku: Optional[str] = None
    tanggal_berakhir: Optional[str] = None
    is_active: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ============================================================
# AUDIT MODELS
# ============================================================

class EvidenceItem(BaseModel):
    tipe: str           # lab, radiologi, tindakan, obat, monitoring
    nama: str
    nilai: Optional[str] = None
    tanggal: Optional[str] = None
    mendukung_diagnosis: Optional[str] = None
    status: str = "ada"  # ada, kurang, tidak_ada


class AuditFindingDetail(BaseModel):
    finding_type: AuditFinding
    diagnosis_terkait: Optional[str] = None
    deskripsi: str
    regulasi_rujukan: Optional[str] = None
    rekomendasi: str
    severity: RiskLevel = RiskLevel.MEDIUM
    evidence_yang_ada: List[str] = Field(default_factory=list)
    evidence_yang_kurang: List[str] = Field(default_factory=list)


class ClaimRiskScore(BaseModel):
    overall_score: float = Field(ge=0.0, le=1.0)
    risk_level: RiskLevel
    pending_probability: float = Field(ge=0.0, le=1.0)
    dispute_probability: float = Field(ge=0.0, le=1.0)
    evidence_completeness_score: float = Field(ge=0.0, le=1.0)
    documentation_score: float = Field(ge=0.0, le=1.0)
    regulatory_compliance_score: float = Field(ge=0.0, le=1.0)
    risk_factors: List[str] = Field(default_factory=list)
    mitigating_factors: List[str] = Field(default_factory=list)


class SeverityAssessment(BaseModel):
    kode_ina_cbg: Optional[str] = None
    severity_diajukan: Optional[str] = None    # 1, 2, 3
    severity_rekomendasi: Optional[str] = None
    potensi_upgrade: bool = False
    potensi_downgrade: bool = False
    alasan: Optional[str] = None
    regulasi_rujukan: Optional[str] = None


class AuditReport(BaseModel):
    """Final comprehensive audit report"""
    id: UUID = Field(default_factory=uuid4)
    document_id: str
    audit_timestamp: datetime = Field(default_factory=datetime.utcnow)

    # Patient summary
    ringkasan_kasus: str
    pasien_info: PatientInfo
    hospitalization_info: HospitalizationInfo

    # Diagnosis analysis
    diagnosis_utama: Optional[str] = None
    kode_icd10_utama: Optional[str] = None
    diagnosis_sekunder: List[str] = Field(default_factory=list)

    # Evidence
    evidence_tersedia: List[EvidenceItem] = Field(default_factory=list)
    missing_evidence: List[AuditFindingDetail] = Field(default_factory=list)

    # Risk assessment
    claim_risk: ClaimRiskScore
    severity_assessment: Optional[SeverityAssessment] = None

    # Findings
    temuan_audit: List[AuditFindingDetail] = Field(default_factory=list)
    rekomendasi_dokumentasi: List[str] = Field(default_factory=list)

    # Regulatory basis
    regulasi_digunakan: List[str] = Field(default_factory=list)
    dasar_regulasi_detail: List[Dict[str, Any]] = Field(default_factory=list)

    # AI reasoning trace
    ai_reasoning: Optional[str] = None
    retrieved_contexts: List[str] = Field(default_factory=list)

    # Status
    status: str = "draft"
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None


# ============================================================
# API REQUEST/RESPONSE MODELS
# ============================================================

class UploadDocumentRequest(BaseModel):
    document_type: DocumentType
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AuditRequest(BaseModel):
    document_id: str
    include_regulation_search: bool = True
    audit_depth: Literal["quick", "standard", "deep"] = "standard"
    specific_diagnosis: Optional[str] = None


class ChatMessage(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None
    context_document_id: Optional[str] = None
    include_regulation_context: bool = True


class ChatResponse(BaseModel):
    message: str
    conversation_id: str
    sources: List[Dict[str, Any]] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class RegulationSearchRequest(BaseModel):
    query: str
    kategori: Optional[RegulationType] = None
    top_k: int = 5
    include_inactive: bool = False


class RegulationSearchResult(BaseModel):
    chunk_id: str
    nama_regulasi: str
    nomor_regulasi: Optional[str] = None
    content: str
    pasal: Optional[str] = None
    relevance_score: float
    kategori: str
    tahun: Optional[int] = None


# ============================================================
# HYURA REALTIME AUDIT MODELS (IGD & POLI + E-HOS BRIDGE)
# ============================================================

class HyuraVitalInput(BaseModel):
    tekanan_darah_sistolik: Optional[int] = Field(default=None, ge=0, le=300)
    tekanan_darah_diastolik: Optional[int] = Field(default=None, ge=0, le=200)
    nadi: Optional[int] = Field(default=None, ge=0, le=260)
    respirasi: Optional[int] = Field(default=None, ge=0, le=80)
    suhu: Optional[float] = Field(default=None, ge=25.0, le=45.0)
    saturasi_o2: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    gcs: Optional[int] = Field(default=15, ge=0, le=15)
    gcs_e: Optional[int] = Field(default=None, ge=0, le=4)
    gcs_v: Optional[int] = Field(default=None, ge=0, le=5)
    gcs_m: Optional[int] = Field(default=None, ge=0, le=6)
    skala_nyeri: Optional[int] = Field(default=None, ge=0, le=10)
    bb_kg: Optional[float] = Field(default=None, ge=0.0, le=300.0)
    tb_cm: Optional[float] = Field(default=None, ge=0.0, le=260.0)


class HyuraRequest(BaseModel):
    unit_layanan: ServiceUnit = ServiceUnit.IGD
    poli_tujuan: Optional[str] = None
    no_rekam_medis: Optional[str] = None
    no_kunjungan_ehos: Optional[str] = None
    nama_pasien: Optional[str] = None
    usia_tahun: Optional[int] = Field(default=None, ge=0, le=130)
    jenis_kelamin: Optional[str] = None
    keluhan_utama: str = Field(..., min_length=3)
    riwayat_singkat: Optional[str] = None
    dokumen_ehos: Optional[str] = None
    ehos_user: Optional[str] = None
    vital_signs: HyuraVitalInput = Field(default_factory=HyuraVitalInput)
    use_llm: bool = False


class VitalAlert(BaseModel):
    parameter: str
    nilai: str
    severity: RiskLevel
    pesan: str


class DiagnosisRecommendation(BaseModel):
    nama_diagnosis: str
    kode_icd10: Optional[str] = None
    tipe: Literal["diagnosis_kerja", "diagnosis_banding"] = "diagnosis_kerja"
    alasan_klinis: str
    pemeriksaan_lanjutan: List[str] = Field(default_factory=list)
    rekomendasi_terapi: List[str] = Field(default_factory=list)
    checklist_klaim_bpjs: List[str] = Field(default_factory=list)
    sumber_panduan: List[str] = Field(default_factory=list)


class HyuraResponse(BaseModel):
    session_id: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    unit_layanan: ServiceUnit
    poli_tujuan: Optional[str] = None
    no_rekam_medis: Optional[str] = None
    no_kunjungan_ehos: Optional[str] = None
    nama_pasien: Optional[str] = None
    usia_tahun: Optional[int] = None
    kelompok_usia: Optional[Literal["anak", "dewasa"]] = None
    jenis_kelamin: Optional[str] = None
    keluhan_utama: str
    riwayat_singkat: Optional[str] = None
    vital_signs: HyuraVitalInput
    ews_score: int = 0
    qsofa_score: int = 0
    triage_level: Literal["merah", "kuning", "hijau"] = "hijau"
    vital_alerts: List[VitalAlert] = Field(default_factory=list)
    rekomendasi_diagnosis: List[DiagnosisRecommendation] = Field(default_factory=list)
    ringkasan_klinis: str = ""
    sumber_ppk_pnpk_cp: List[Dict[str, Any]] = Field(default_factory=list)
    disclaimer: str = (
        "Hyura adalah sistem pendukung keputusan klinis (Clinical Decision Support) berbasis PPK/PNPK/CP RS. "
        "Keputusan diagnosis, pemeriksaan, dan terapi akhir tetap berada di bawah tanggung jawab DPJP/Dokter Jaga."
    )
    used_llm: bool = False
    duration_seconds: float = 0.0
    status_case_manager: Literal["baru", "dipantau", "lengkap", "eskalasi_casemix"] = "baru"
    catatan_case_manager: Optional[str] = None
    created_by: Optional[str] = None


class HyuraStatusUpdate(BaseModel):
    status_case_manager: Literal["baru", "dipantau", "lengkap", "eskalasi_casemix"]
    catatan_case_manager: Optional[str] = None


class HyuraJobStatus(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    created_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    result: Optional[HyuraResponse] = None
    error: Optional[str] = None


class ClinicalCard(BaseModel):
    """Structured anti-hallucination clinical summary card attached to a PPK/PNPK/CP regulation."""
    regulation_id: str
    nama_diagnosis: str
    kode_icd10: Optional[str] = None
    target_usia: Literal["anak", "dewasa", "umum"] = "umum"
    diagnosis_banding: List[str] = Field(default_factory=list)
    pemeriksaan_lanjutan: List[str] = Field(default_factory=list)
    rekomendasi_terapi: List[str] = Field(default_factory=list)
    checklist_klaim_bpjs: List[str] = Field(default_factory=list)
    verified_by_rs: bool = False
    updated_by: Optional[str] = None
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class ClinicalCardUpdate(BaseModel):
    nama_diagnosis: str = Field(..., min_length=2)
    kode_icd10: Optional[str] = None
    target_usia: Literal["anak", "dewasa", "umum"] = "umum"
    diagnosis_banding: List[str] = Field(default_factory=list)
    pemeriksaan_lanjutan: List[str] = Field(default_factory=list)
    rekomendasi_terapi: List[str] = Field(default_factory=list)
    checklist_klaim_bpjs: List[str] = Field(default_factory=list)
    verified_by_rs: bool = True
