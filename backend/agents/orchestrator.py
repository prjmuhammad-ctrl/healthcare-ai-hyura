"""
Healthcare AI OS - Agent Orchestrator
Multi-agent pipeline: Regulation → Clinical → Audit → Risk → Summary
"""

import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from loguru import logger

from backend.audit.audit_engine import audit_engine, risk_scorer
from backend.core.llm_client import ollama_client, prompt_builder
from backend.core.models import (
    AuditReport,
    ClinicalSummary,
    PatientInfo,
    RegulationSearchRequest,
    RiskLevel,
)
from backend.retrieval.vector_store import embedding_manager, vector_db


@dataclass
class AgentState:
    """Shared state passed between agents in the pipeline."""
    document_id: str
    clinical: Optional[ClinicalSummary] = None
    regulation_contexts: List[str] = field(default_factory=list)
    regulation_sources: List[Dict[str, Any]] = field(default_factory=list)
    audit_findings: List[Any] = field(default_factory=list)
    evidence_items: List[Any] = field(default_factory=list)
    risk_score: Optional[Any] = None
    ai_reasoning: str = ""
    errors: List[str] = field(default_factory=list)
    timing: Dict[str, float] = field(default_factory=dict)


class RegulationAgent:
    """Retrieves relevant regulations from vector DB for given clinical context."""

    async def run(self, state: AgentState) -> AgentState:
        t0 = time.time()
        logger.info("RegulationAgent: Starting retrieval")

        if not state.clinical:
            state.errors.append("RegulationAgent: No clinical data available")
            return state

        # Build search queries from diagnoses + procedures
        queries = []
        for dx in state.clinical.diagnoses[:3]:
            queries.append(dx.diagnosis)
            if dx.kode_icd10:
                queries.append(dx.kode_icd10)

        for proc in state.clinical.procedures[:2]:
            queries.append(proc.nama_tindakan)

        # Add context-specific queries
        if state.clinical.ventilator_records:
            queries.append("ventilasi mekanik ICU tarif BPJS")
        if any(m.is_antibiotic for m in state.clinical.medications):
            queries.append("pemberian antibiotik dokumentasi klaim")

        # Retrieve and deduplicate
        seen_chunks = set()
        all_results = []

        for query in queries[:5]:
            if not query.strip():
                continue
            q_emb = embedding_manager.embed_single(query)
            results = vector_db.search_regulations(q_emb, top_k=5)
            for r in results:
                if r["chunk_id"] not in seen_chunks and r["relevance_score"] > 0.3:
                    seen_chunks.add(r["chunk_id"])
                    all_results.append(r)

        # Sort by relevance and rerank if we have results
        all_results.sort(key=lambda x: x["relevance_score"], reverse=True)
        top_results = all_results[:10]

        if top_results:
            passages = [r["content"] for r in top_results]
            query_combined = " ".join(queries[:3])
            reranked = embedding_manager.rerank(query_combined, passages, top_k=5)
            top_results = [top_results[i] for i, _ in reranked]

        state.regulation_contexts = [r["content"] for r in top_results]
        state.regulation_sources = [{
            "nama": r["nama_regulasi"],
            "nomor": r.get("nomor_regulasi", ""),
            "pasal": r.get("pasal", ""),
            "relevance": r["relevance_score"],
        } for r in top_results]

        state.timing["regulation_agent"] = time.time() - t0
        logger.info(f"RegulationAgent: Found {len(state.regulation_contexts)} relevant contexts")
        return state


class ClinicalAgent:
    """Validates and enriches clinical data before audit."""

    async def run(self, state: AgentState) -> AgentState:
        t0 = time.time()
        logger.info("ClinicalAgent: Validating clinical data")

        if not state.clinical:
            state.errors.append("ClinicalAgent: No clinical data")
            return state

        # Log what was found
        logger.info(
            f"Clinical data: "
            f"{len(state.clinical.diagnoses)} dx, "
            f"{len(state.clinical.lab_results)} labs, "
            f"{len(state.clinical.medications)} meds, "
            f"{len(state.clinical.procedures)} procedures, "
            f"{len(state.clinical.radiology_results)} radiology"
        )

        state.timing["clinical_agent"] = time.time() - t0
        return state


class AuditAgent:
    """Runs rules-based clinical audit."""

    async def run(self, state: AgentState) -> AgentState:
        t0 = time.time()
        logger.info("AuditAgent: Running clinical audit rules")

        if not state.clinical:
            state.errors.append("AuditAgent: No clinical data")
            return state

        findings, evidence_items = audit_engine.run_audit(state.clinical)
        state.audit_findings = findings
        state.evidence_items = evidence_items

        high = sum(1 for f in findings if f.severity == RiskLevel.HIGH)
        med = sum(1 for f in findings if f.severity == RiskLevel.MEDIUM)
        logger.info(f"AuditAgent: {len(findings)} findings ({high} high, {med} medium)")

        state.timing["audit_agent"] = time.time() - t0
        return state


class RiskAgent:
    """Calculates claim risk score."""

    async def run(self, state: AgentState) -> AgentState:
        t0 = time.time()
        logger.info("RiskAgent: Calculating claim risk score")

        if not state.clinical:
            state.errors.append("RiskAgent: No clinical data")
            return state

        state.risk_score = risk_scorer.calculate_risk(state.audit_findings, state.clinical)
        logger.info(f"RiskAgent: Risk level = {state.risk_score.risk_level}, Score = {state.risk_score.overall_score:.2f}")

        state.timing["risk_agent"] = time.time() - t0
        return state


class SummaryAgent:
    """Uses LLM to generate narrative audit summary and recommendations."""

    async def run(self, state: AgentState) -> AgentState:
        t0 = time.time()
        logger.info("SummaryAgent: Generating AI narrative summary")

        if not state.clinical:
            state.errors.append("SummaryAgent: No clinical data")
            return state

        # Prepare clinical summary dict for prompt
        clinical_dict = {
            "pasien": {
                "no_rm": state.clinical.patient.no_rekam_medis or "Tidak tercatat",
                "nama": state.clinical.patient.nama or "Tidak tercatat",
                "no_bpjs": state.clinical.patient.no_bpjs or "Tidak tercatat",
                "kelas": state.clinical.patient.kelas_perawatan or "Tidak tercatat",
            },
            "rawat_inap": {
                "tanggal_masuk": str(state.clinical.hospitalization.tanggal_masuk) if state.clinical.hospitalization.tanggal_masuk else "Tidak tercatat",
                "tanggal_keluar": str(state.clinical.hospitalization.tanggal_keluar) if state.clinical.hospitalization.tanggal_keluar else "Tidak tercatat",
                "los_hari": state.clinical.hospitalization.los_hari or "Tidak tercatat",
                "dpjp": state.clinical.hospitalization.dokter_dpjp or "Tidak tercatat",
                "ruangan": state.clinical.hospitalization.ruang_rawat or "Tidak tercatat",
                "cara_keluar": state.clinical.hospitalization.cara_keluar or "Tidak tercatat",
            },
            "diagnosis": [
                {"dx": d.diagnosis, "icd10": d.kode_icd10, "tipe": d.tipe}
                for d in state.clinical.diagnoses
            ],
            "pemeriksaan_lab": [l.nama_pemeriksaan for l in state.clinical.lab_results],
            "radiologi": [r.jenis_pemeriksaan for r in state.clinical.radiology_results],
            "obat": [m.nama_obat for m in state.clinical.medications],
            "tindakan": [p.nama_tindakan for p in state.clinical.procedures],
            "ventilator": len(state.clinical.ventilator_records) > 0,
            "temuan_audit": [
                {
                    "tipe": f.finding_type,
                    "diagnosis": f.diagnosis_terkait,
                    "deskripsi": f.deskripsi,
                    "risk": f.severity,
                    "rekomendasi": f.rekomendasi,
                }
                for f in state.audit_findings
            ],
            "risk_score": {
                "level": state.risk_score.risk_level if state.risk_score else "unknown",
                "score": state.risk_score.overall_score if state.risk_score else 0,
                "pending_probability": state.risk_score.pending_probability if state.risk_score else 0,
            },
        }

        prompt = prompt_builder.build_audit_prompt(clinical_dict, state.regulation_contexts)
        state.ai_reasoning = await ollama_client.generate(
            prompt=prompt,
            system=prompt_builder.SYSTEM_PROMPT,
        )

        state.timing["summary_agent"] = time.time() - t0
        logger.info("SummaryAgent: AI reasoning complete")
        return state


class AuditOrchestrator:
    """
    Orchestrates the full multi-agent audit pipeline.
    Runs agents sequentially with shared state.
    """

    def __init__(self):
        self.regulation_agent = RegulationAgent()
        self.clinical_agent = ClinicalAgent()
        self.audit_agent = AuditAgent()
        self.risk_agent = RiskAgent()
        self.summary_agent = SummaryAgent()

    async def run_full_audit(self, clinical: ClinicalSummary) -> AuditReport:
        """Execute full 5-agent audit pipeline."""
        t_start = time.time()
        logger.info(f"Orchestrator: Starting full audit for document {clinical.document_id}")

        state = AgentState(document_id=clinical.document_id, clinical=clinical)

        # Sequential agent pipeline
        state = await self.clinical_agent.run(state)
        state = await self.regulation_agent.run(state)
        state = await self.audit_agent.run(state)
        state = await self.risk_agent.run(state)
        state = await self.summary_agent.run(state)

        total_time = time.time() - t_start
        logger.info(f"Orchestrator: Audit complete in {total_time:.1f}s")

        # Compile final report
        return self._compile_report(state)

    def _compile_report(self, state: AgentState) -> AuditReport:
        clinical = state.clinical
        risk = state.risk_score

        # Build recommendations list
        recommendations = list({f.rekomendasi for f in state.audit_findings if f.rekomendasi})

        # Build regulation list
        reg_names = list({s["nama"] for s in state.regulation_sources if s.get("nama")})

        # Find primary diagnosis
        dx_utama = next((d for d in clinical.diagnoses if d.tipe == "utama"), None)
        dx_sekunder = [d.diagnosis for d in clinical.diagnoses if d.tipe != "utama"]

        return AuditReport(
            document_id=state.document_id,
            ringkasan_kasus=(
                f"Pasien {clinical.patient.nama or 'Tidak tercatat'}, "
                f"No. RM {clinical.patient.no_rekam_medis or '-'}, "
                f"Diagnosis: {dx_utama.diagnosis if dx_utama else 'Tidak ditemukan'}, "
                f"LOS: {clinical.hospitalization.los_hari or '?'} hari, "
                f"DPJP: {clinical.hospitalization.dokter_dpjp or 'Tidak tercatat'}"
            ),
            pasien_info=clinical.patient,
            hospitalization_info=clinical.hospitalization,
            diagnosis_utama=dx_utama.diagnosis if dx_utama else None,
            kode_icd10_utama=dx_utama.kode_icd10 if dx_utama else None,
            diagnosis_sekunder=dx_sekunder,
            evidence_tersedia=state.evidence_items,
            missing_evidence=[f for f in state.audit_findings if "missing" in f.finding_type.lower() or "lab" in f.finding_type.lower()],
            claim_risk=risk or risk_scorer.calculate_risk([], clinical),
            temuan_audit=state.audit_findings,
            rekomendasi_dokumentasi=recommendations,
            regulasi_digunakan=reg_names,
            dasar_regulasi_detail=state.regulation_sources,
            ai_reasoning=state.ai_reasoning,
            retrieved_contexts=state.regulation_contexts,
            status="draft",
        )


# Singleton
orchestrator = AuditOrchestrator()
