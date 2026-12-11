"""
Healthcare AI OS - FastAPI Application
Main API server with all healthcare endpoints
"""

import json
import os
import shutil
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException,
    Request, UploadFile, status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from loguru import logger
from pydantic import BaseModel

from backend.agents.orchestrator import orchestrator
from backend.audit.hyura_engine import hyura_engine
from backend.core.auth import (
    create_access_token, decode_token, hash_password,
    has_permission, verify_password,
)
from backend.core.config import settings
from backend.core.llm_client import ollama_client, prompt_builder
from backend.core.models import (
    AuditRequest,
    ChatRequest,
    ChatResponse,
    ClinicalCard,
    ClinicalCardUpdate,
    DocumentType,
    HyuraJobStatus,
    HyuraRequest,
    HyuraResponse,
    HyuraStatusUpdate,
    RegulationSearchRequest,
    RegulationType,
)
from backend.db.clinical_card_store import clinical_card_store
from backend.db.hyura_store import hyura_store
from backend.ingestion.regulation_pipeline import ingestion_pipeline
from backend.ocr.pipeline import document_cleaner, ocr_pipeline
from backend.processing.clinical_parser import clinical_parser
from backend.retrieval.vector_store import embedding_manager, vector_db

# ── App setup ────────────────────────────────────────────────
app = FastAPI(
    title="Healthcare AI OS",
    description="AI Healthcare Enterprise System - RAG + SLM untuk Rumah Sakit Indonesia",
    version=settings.app_version,
    docs_url="/docs",
    redoc_url="/redoc",
)

import inspect as _inspect

_cors_kwargs: Dict[str, Any] = {
    "allow_origins": settings.cors_origins,
    "allow_origin_regex": r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+)(:\d+)?$",
    "allow_credentials": True,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
}
if "allow_private_network" in _inspect.signature(CORSMiddleware.__init__).parameters:
    _cors_kwargs["allow_private_network"] = True

app.add_middleware(CORSMiddleware, **_cors_kwargs)


@app.middleware("http")
async def add_private_network_access_header(request: Request, call_next):
    """Ensure Private Network Access header is present for LAN EHOS -> local Hyura AI."""
    response = await call_next(request)
    if request.headers.get("access-control-request-private-network") == "true":
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

# In-memory store for dev (replace with PostgreSQL in production)
_users_db: Dict[str, dict] = {
    "admin": {
        "id": str(uuid.uuid4()),
        "username": "admin",
        "full_name": "Administrator",
        "email": "admin@rs.id",
        "hashed_password": hash_password("admin123"),
        "role": "admin",
        "is_active": True,
    },
    "verifikator": {
        "id": str(uuid.uuid4()),
        "username": "verifikator",
        "full_name": "Verifikator BPJS",
        "email": "verif@rs.id",
        "hashed_password": hash_password("verif123"),
        "role": "verifikator",
        "is_active": True,
    },
    "casemix": {
        "id": str(uuid.uuid4()),
        "username": "casemix",
        "full_name": "Tim Casemix",
        "email": "casemix@rs.id",
        "hashed_password": hash_password("casemix123"),
        "role": "casemix",
        "is_active": True,
    },
    "casemanager": {
        "id": str(uuid.uuid4()),
        "username": "casemanager",
        "full_name": "Tim Case Manager (MPP)",
        "email": "casemanager@rs.id",
        "hashed_password": hash_password("cm123"),
        "role": "case_manager",
        "is_active": True,
    },
    "dokter": {
        "id": str(uuid.uuid4()),
        "username": "dokter",
        "full_name": "Dokter IGD / Poli",
        "email": "dokter@rs.id",
        "hashed_password": hash_password("dokter123"),
        "role": "dokter",
        "is_active": True,
    },
}

_documents_db: Dict[str, dict] = {}
_audit_db: Dict[str, dict] = {}
_conversations_db: Dict[str, list] = {}
_hyura_jobs_db: Dict[str, HyuraJobStatus] = {}


# ── Dependencies ─────────────────────────────────────────────
async def get_current_user(token: str = Depends(oauth2_scheme)) -> dict:
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = _users_db.get(payload.get("sub", ""))
    if not user or not user["is_active"]:
        raise HTTPException(status_code=401, detail="User not found")
    return user


async def get_hyura_caller(
    token: Optional[str] = Depends(oauth2_scheme),
    x_ehos_key: Optional[str] = Header(default=None, alias="X-EHOS-Key"),
) -> dict:
    """Allow either logged-in JWT user OR authenticated EHOS bridge widget via X-EHOS-Key."""
    if token:
        payload = decode_token(token)
        if payload:
            user = _users_db.get(payload.get("sub", ""))
            if user and user["is_active"] and has_permission(user["role"], "hyura:write"):
                return user
    if x_ehos_key and x_ehos_key == settings.ehos_bridge_api_key:
        return {"username": "ehos_bridge", "role": "dokter", "is_active": True}
    raise HTTPException(status_code=401, detail="Not authenticated (JWT atau X-EHOS-Key diperlukan)")


def require_permission(permission: str):
    async def checker(user: dict = Depends(get_current_user)):
        if not has_permission(user["role"], permission):
            raise HTTPException(status_code=403, detail=f"Permission denied: {permission}")
        return user
    return checker


# ── Startup ──────────────────────────────────────────────────
@app.on_event("startup")
async def startup_event():
    logger.info("Healthcare AI OS starting up...")
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.output_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.regulations_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
    Path("./logs").mkdir(exist_ok=True)
    logger.info("Startup complete")


# ── Health ───────────────────────────────────────────────────
@app.get("/health", tags=["System"])
async def health_check():
    """System health and status check."""
    ollama_ok = await ollama_client.check_model_available()
    reg_count = vector_db.get_collection_count("regulations")
    return {
        "status": "healthy",
        "version": settings.app_version,
        "services": {
            "api": True,
            "ollama": ollama_ok,
            "ollama_model": settings.ollama_model,
            "vector_db": settings.vector_db_type,
            "regulations_indexed": reg_count,
        },
        "timestamp": time.time(),
    }


# ── Authentication ────────────────────────────────────────────
@app.post("/auth/login", tags=["Auth"])
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    user = _users_db.get(form_data.username)
    if not user or not verify_password(form_data.password, user["hashed_password"]):
        raise HTTPException(status_code=401, detail="Username atau password salah")
    token = create_access_token(
        data={"sub": user["username"], "role": user["role"]},
        expires_delta=timedelta(minutes=settings.jwt_access_token_expire_minutes),
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "username": user["username"],
            "full_name": user["full_name"],
            "role": user["role"],
        },
    }


@app.get("/auth/me", tags=["Auth"])
async def get_me(current_user: dict = Depends(get_current_user)):
    return {k: v for k, v in current_user.items() if k != "hashed_password"}


# ── Document Upload ───────────────────────────────────────────
@app.post("/upload/medical-resume", tags=["Documents"])
async def upload_medical_resume(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_permission("upload:write")),
):
    """Upload dan proses resume medis pasien."""
    doc_id = str(uuid.uuid4())
    ext = Path(file.filename).suffix.lower()
    stored_name = f"{doc_id}{ext}"
    file_path = Path(settings.upload_dir) / stored_name

    # Save file
    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)

    file_size = len(content)
    if file_size > settings.max_upload_size_mb * 1024 * 1024:
        file_path.unlink()
        raise HTTPException(status_code=413, detail=f"File terlalu besar. Maksimal {settings.max_upload_size_mb}MB")

    logger.info(f"Uploaded: {file.filename} → {stored_name}")

    # OCR + Parse (async in background ideally, but sync for MVP)
    try:
        raw_text = ocr_pipeline.extract_text_from_file(str(file_path))
        clean_text = document_cleaner.clean(raw_text)
        clinical_summary = clinical_parser.parse(clean_text, doc_id)

        doc_record = {
            "id": doc_id,
            "original_filename": file.filename,
            "stored_filename": stored_name,
            "file_path": str(file_path),
            "document_type": DocumentType.RESUME_MEDIS,
            "file_size_bytes": file_size,
            "ocr_status": "done",
            "parse_status": "done",
            "raw_text": clean_text,
            "clinical_summary": clinical_summary.dict(),
            "uploaded_by": current_user["username"],
        }
        _documents_db[doc_id] = doc_record

        return {
            "success": True,
            "document_id": doc_id,
            "filename": file.filename,
            "parsed": {
                "diagnosis_count": len(clinical_summary.diagnoses),
                "lab_count": len(clinical_summary.lab_results),
                "medication_count": len(clinical_summary.medications),
                "radiology_count": len(clinical_summary.radiology_results),
                "has_vitals": bool(clinical_summary.vital_signs),
                "has_ventilator": bool(clinical_summary.ventilator_records),
                "los_hari": clinical_summary.hospitalization.los_hari,
                "dpjp": clinical_summary.hospitalization.dokter_dpjp,
            },
        }
    except Exception as e:
        logger.error(f"Document processing failed: {e}")
        raise HTTPException(status_code=500, detail=f"Gagal memproses dokumen: {str(e)}")


@app.post("/upload/regulation", tags=["Documents"])
async def upload_regulation(
    file: UploadFile = File(...),
    nama_regulasi: str = Form(...),
    kategori: str = Form(...),
    nomor_regulasi: Optional[str] = Form(None),
    tahun: Optional[int] = Form(None),
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Upload dan index dokumen regulasi ke knowledge base."""
    reg_id = str(uuid.uuid4())
    ext = Path(file.filename).suffix.lower()
    stored_name = f"reg_{reg_id}{ext}"
    file_path = Path(settings.regulations_dir) / stored_name

    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)

    try:
        kat = RegulationType(kategori)
    except ValueError:
        kat = RegulationType.SOP

    result = ingestion_pipeline.ingest_file(
        file_path=str(file_path),
        nama_regulasi=nama_regulasi,
        kategori=kat,
        nomor_regulasi=nomor_regulasi,
        tahun=tahun,
        regulation_id=reg_id,
    )

    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Gagal indexing regulasi: {result.get('error')}")

    # Auto-generate draft Clinical Card from section-targeted chunks for review/verification
    draft_card = hyura_engine.extract_clinical_card(
        regulation_id=reg_id,
        nama_regulasi=nama_regulasi,
    )
    draft_card.updated_by = current_user["username"]
    clinical_card_store.save_card(draft_card)

    return {
        "success": True,
        "regulation_id": reg_id,
        "nama_regulasi": nama_regulasi,
        "chunk_count": result["chunk_count"],
        "clinical_card": draft_card.model_dump(mode="json"),
        "message": f"Regulasi '{nama_regulasi}' berhasil diindeks dengan {result['chunk_count']} chunk.",
    }


# ── Audit ─────────────────────────────────────────────────────
@app.post("/audit", tags=["Audit"])
async def run_audit(
    request: AuditRequest,
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Jalankan audit klinis lengkap untuk resume medis."""
    doc = _documents_db.get(request.document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan")

    from backend.core.models import ClinicalSummary
    try:
        clinical = ClinicalSummary(**doc["clinical_summary"])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal membaca data klinis: {e}")

    logger.info(f"Running audit for document {request.document_id}")
    t0 = time.time()

    try:
        audit_report = await orchestrator.run_full_audit(clinical)
        duration = time.time() - t0

        report_dict = audit_report.dict()
        report_dict["audit_duration_seconds"] = duration

        _audit_db[str(audit_report.id)] = report_dict

        return {
            "success": True,
            "audit_id": str(audit_report.id),
            "document_id": request.document_id,
            "duration_seconds": round(duration, 2),
            "report": report_dict,
        }
    except Exception as e:
        logger.error(f"Audit failed: {e}")
        raise HTTPException(status_code=500, detail=f"Audit gagal: {str(e)}")


@app.get("/audit/{audit_id}", tags=["Audit"])
async def get_audit(
    audit_id: str,
    current_user: dict = Depends(require_permission("audit:read")),
):
    audit = _audit_db.get(audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Laporan audit tidak ditemukan")
    return audit


@app.get("/audit", tags=["Audit"])
async def list_audits(
    current_user: dict = Depends(require_permission("audit:read")),
):
    return {
        "audits": list(_audit_db.values()),
        "total": len(_audit_db),
    }


# ── Regulation Search ─────────────────────────────────────────
@app.get("/regulations", tags=["Regulations"])
async def list_regulations(
    current_user: dict = Depends(require_permission("regulation:read")),
):
    """Daftar seluruh dokumen regulasi (upload & sample) yang terindeks di Knowledge Base."""
    regs = vector_db.list_regulations()
    card_statuses = clinical_card_store.list_card_statuses()
    for r in regs:
        st_card = card_statuses.get(r["regulation_id"], {})
        r["has_clinical_card"] = bool(st_card.get("has_card", False))
        r["verified_by_rs"] = bool(st_card.get("verified_by_rs", False))
        r["target_usia"] = st_card.get("target_usia") or hyura_engine.classify_guideline_target_age(
            r.get("nama_regulasi", "")
        )
        r["kode_icd10"] = st_card.get("kode_icd10")
    return {
        "regulations": regs,
        "total_documents": len(regs),
        "total_chunks": sum(r.get("chunk_count", 0) for r in regs),
    }


@app.get("/regulations/{regulation_id}/clinical-card", response_model=ClinicalCard, tags=["Regulations"])
async def get_regulation_clinical_card(
    regulation_id: str,
    regenerate: bool = False,
    current_user: dict = Depends(require_permission("regulation:read")),
):
    """Ambil Kartu Klinis terstruktur milik regulasi (atau ekstrak otomatis dari chunk bila belum tersimpan)."""
    if not regenerate:
        existing = clinical_card_store.get_card(regulation_id)
        if existing:
            return existing
    regs = {r["regulation_id"]: r for r in vector_db.list_regulations()}
    meta = regs.get(regulation_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Regulasi tidak ditemukan di Knowledge Base")
    draft = hyura_engine.extract_clinical_card(
        regulation_id=regulation_id,
        nama_regulasi=meta.get("nama_regulasi", "PPK/PNPK RS"),
    )
    return draft


@app.put("/regulations/{regulation_id}/clinical-card", response_model=ClinicalCard, tags=["Regulations"])
async def save_regulation_clinical_card(
    regulation_id: str,
    payload: ClinicalCardUpdate,
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Simpan & verifikasi Kartu Klinis PPK/PNPK agar Hyura 100% akurat tanpa halusinasi."""
    regs = {r["regulation_id"]: r for r in vector_db.list_regulations()}
    if regulation_id not in regs:
        raise HTTPException(status_code=404, detail="Regulasi tidak ditemukan di Knowledge Base")
    card = ClinicalCard(
        regulation_id=regulation_id,
        nama_diagnosis=payload.nama_diagnosis.strip(),
        kode_icd10=payload.kode_icd10.strip().upper() if payload.kode_icd10 and payload.kode_icd10.strip() else None,
        target_usia=payload.target_usia,
        diagnosis_banding=[x.strip() for x in payload.diagnosis_banding if x.strip()],
        pemeriksaan_lanjutan=[x.strip() for x in payload.pemeriksaan_lanjutan if x.strip()],
        rekomendasi_terapi=[x.strip() for x in payload.rekomendasi_terapi if x.strip()],
        checklist_klaim_bpjs=[x.strip() for x in payload.checklist_klaim_bpjs if x.strip()],
        verified_by_rs=payload.verified_by_rs,
        updated_by=current_user["username"],
    )
    return clinical_card_store.save_card(card)


@app.delete("/regulations/{regulation_id}", tags=["Regulations"])
async def delete_regulation(
    regulation_id: str,
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Hapus dokumen regulasi dari Knowledge Base."""
    deleted_chunks = vector_db.delete_regulation(regulation_id)
    if deleted_chunks == 0:
        raise HTTPException(status_code=404, detail="Regulasi tidak ditemukan di Knowledge Base")
    clinical_card_store.delete_card(regulation_id)
    # Also remove stored file if present
    for stored in Path(settings.regulations_dir).glob(f"reg_{regulation_id}.*"):
        try:
            stored.unlink()
        except Exception:
            pass
    return {
        "success": True,
        "regulation_id": regulation_id,
        "deleted_chunks": deleted_chunks,
        "message": f"Regulasi berhasil dihapus ({deleted_chunks} chunk).",
    }


@app.post("/regulation-search", tags=["Regulations"])
async def search_regulations(
    request: RegulationSearchRequest,
    current_user: dict = Depends(require_permission("regulation:read")),
):
    """Semantic search pada knowledge base regulasi."""
    q_emb = embedding_manager.embed_single(request.query)
    results = vector_db.search_regulations(
        query_embedding=q_emb,
        top_k=request.top_k,
        kategori=request.kategori.value if request.kategori else None,
        query_text=request.query,
    )

    if results:
        passages = [r["content"] for r in results]
        reranked = embedding_manager.rerank(request.query, passages, top_k=request.top_k)
        results = [results[i] for i, _ in reranked]

    return {
        "query": request.query,
        "results": results,
        "total": len(results),
    }


# ── Chat ──────────────────────────────────────────────────────
@app.post("/chat", tags=["Chat"])
async def chat(
    request: ChatRequest,
    current_user: dict = Depends(require_permission("chat:read")),
):
    """AI chat dengan konteks regulasi dan klinis."""
    conv_id = request.conversation_id or str(uuid.uuid4())
    history = _conversations_db.get(conv_id, [])

    # Retrieve regulation context
    contexts = []
    if request.include_regulation_context:
        q_emb = embedding_manager.embed_single(request.message)
        reg_results = vector_db.search_regulations(q_emb, top_k=3, query_text=request.message)
        contexts = [r["content"] for r in reg_results]

    # Add clinical context if document specified
    if request.context_document_id:
        doc = _documents_db.get(request.context_document_id)
        if doc and doc.get("raw_text"):
            contexts.insert(0, f"DATA KLINIS PASIEN:\n{doc['raw_text'][:1500]}")

    prompt = prompt_builder.build_chat_prompt(request.message, contexts, history)
    response_text = await ollama_client.generate(prompt, system=prompt_builder.SYSTEM_PROMPT)

    # Update conversation history
    history.append({"role": "user", "content": request.message})
    history.append({"role": "assistant", "content": response_text})
    _conversations_db[conv_id] = history[-20:]  # Keep last 20 messages

    return ChatResponse(
        message=response_text,
        conversation_id=conv_id,
        sources=[{"content": c[:100] + "..."} for c in contexts[:3]],
    )


@app.get("/chat/stream", tags=["Chat"])
async def chat_stream(
    message: str,
    conversation_id: Optional[str] = None,
    current_user: dict = Depends(require_permission("chat:read")),
):
    """Streaming chat response."""
    q_emb = embedding_manager.embed_single(message)
    reg_results = vector_db.search_regulations(q_emb, top_k=3)
    contexts = [r["content"] for r in reg_results]

    history = _conversations_db.get(conversation_id or "", [])
    prompt = prompt_builder.build_chat_prompt(message, contexts, history)

    async def stream_gen():
        async for token in ollama_client.generate_stream(prompt, system=prompt_builder.SYSTEM_PROMPT):
            yield f"data: {json.dumps({'token': token})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream_gen(), media_type="text/event-stream")


# ── Documents ─────────────────────────────────────────────────
@app.get("/documents", tags=["Documents"])
async def list_documents(current_user: dict = Depends(get_current_user)):
    docs = [
        {k: v for k, v in d.items() if k not in ["raw_text", "clinical_summary"]}
        for d in _documents_db.values()
    ]
    return {"documents": docs, "total": len(docs)}


@app.get("/documents/{doc_id}", tags=["Documents"])
async def get_document(doc_id: str, current_user: dict = Depends(get_current_user)):
    doc = _documents_db.get(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan")
    return doc


@app.get("/documents/{doc_id}/clinical", tags=["Documents"])
async def get_clinical_summary(doc_id: str, current_user: dict = Depends(get_current_user)):
    doc = _documents_db.get(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan")
    return doc.get("clinical_summary", {})


# ── Hyura Realtime Clinical Audit (IGD & Poli + E-hos Bridge) ─
async def _execute_hyura_job(job_id: str, request: HyuraRequest, created_by: str):
    job = _hyura_jobs_db.get(job_id)
    if not job:
        return
    job.status = "running"
    try:
        result = await hyura_engine.analyze(request, created_by=created_by)
        hyura_store.save_session(result)
        job.result = result
        job.status = "completed"
        job.completed_at = datetime.utcnow()
    except Exception as e:
        logger.error(f"Hyura background job {job_id} failed: {e}")
        job.status = "failed"
        job.error = str(e)
        job.completed_at = datetime.utcnow()


@app.post("/hyura/jobs", response_model=HyuraJobStatus, tags=["Hyura"])
async def create_hyura_background_job(
    request: HyuraRequest,
    background_tasks: BackgroundTasks,
    caller: dict = Depends(get_hyura_caller),
):
    """
    Mulai audit Hyura sebagai background task (non-blocking) untuk integrasi realtime EHOS.
    Mengembalikan job_id segera (<50ms); widget EHOS lalu mengambil hasil via GET /hyura/jobs/{job_id}.
    """
    job_id = str(uuid.uuid4())
    actor = request.ehos_user or caller["username"]
    job = HyuraJobStatus(job_id=job_id, status="queued")
    _hyura_jobs_db[job_id] = job
    # Keep bounded in-memory job cache (last 200 jobs)
    if len(_hyura_jobs_db) > 200:
        oldest_key = next(iter(_hyura_jobs_db))
        _hyura_jobs_db.pop(oldest_key, None)

    background_tasks.add_task(_execute_hyura_job, job_id, request, actor)
    return job


@app.get("/hyura/jobs/{job_id}", response_model=HyuraJobStatus, tags=["Hyura"])
async def get_hyura_background_job(
    job_id: str,
    caller: dict = Depends(get_hyura_caller),
):
    """Ambil status dan hasil audit Hyura background task."""
    job = _hyura_jobs_db.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job Hyura tidak ditemukan")
    return job


@app.get("/widget/hyura-widget.js", tags=["Hyura"])
async def serve_hyura_widget():
    """Serve embeddable Siri-style floating draggable Hyura widget for Web EHOS."""
    widget_path = Path(__file__).resolve().parent.parent / "static" / "hyura-widget.js"
    if not widget_path.exists():
        raise HTTPException(status_code=404, detail="hyura-widget.js tidak ditemukan")
    return FileResponse(widget_path, media_type="application/javascript")


@app.get("/widget/hyura-logo.png", tags=["Hyura"])
async def serve_hyura_logo():
    """Serve Hyura mascot logo (RS Pusura Candi)."""
    logo_path = Path(__file__).resolve().parent.parent / "static" / "hyura-logo.png"
    if not logo_path.exists():
        raise HTTPException(status_code=404, detail="hyura-logo.png tidak ditemukan")
    return FileResponse(logo_path, media_type="image/png")


@app.get("/ehos-demo", tags=["Hyura"])
async def serve_ehos_demo():
    """Halaman simulasi Form Triase Dokter EHOS dengan floating Hyura Siri-style widget."""
    demo_path = Path(__file__).resolve().parent.parent / "static" / "ehos-demo.html"
    if not demo_path.exists():
        raise HTTPException(status_code=404, detail="ehos-demo.html tidak ditemukan")
    return HTMLResponse(demo_path.read_text(encoding="utf-8"))


@app.post("/hyura/analyze", response_model=HyuraResponse, tags=["Hyura"])
async def hyura_analyze(
    request: HyuraRequest,
    current_user: dict = Depends(require_permission("hyura:write")),
):
    """
    Realtime clinical audit untuk IGD & Rawat Jalan (Poli) serta bridge SIMRS E-hos.
    Mengaudit keluhan & TTV lalu merekomendasikan diagnosis, pemeriksaan lanjutan, dan terapi
    berdasarkan database PPK, PNPK, dan Clinical Pathway RS.
    """
    logger.info(
        f"Hyura realtime analyze: unit={request.unit_layanan.value}, "
        f"rm={request.no_rekam_medis or '-'}, by={current_user['username']}"
    )
    result = await hyura_engine.analyze(request, created_by=current_user["username"])
    hyura_store.save_session(result)
    return result


@app.get("/hyura/sessions", tags=["Hyura"])
async def list_hyura_sessions(
    unit_layanan: Optional[str] = None,
    status_case_manager: Optional[str] = None,
    triage_level: Optional[str] = None,
    no_rekam_medis: Optional[str] = None,
    limit: int = 50,
    current_user: dict = Depends(require_permission("hyura:read")),
):
    """Daftar sesi audit Hyura dari IGD & Poli untuk pemantauan Case Manager & Tim Casemix."""
    sessions = hyura_store.list_sessions(
        unit_layanan=unit_layanan,
        status_case_manager=status_case_manager,
        triage_level=triage_level,
        no_rekam_medis=no_rekam_medis,
        limit=min(max(1, limit), 200),
    )
    return {
        "sessions": [s.model_dump(mode="json") for s in sessions],
        "total": len(sessions),
    }


@app.get("/hyura/sessions/{session_id}", response_model=HyuraResponse, tags=["Hyura"])
async def get_hyura_session(
    session_id: str,
    current_user: dict = Depends(require_permission("hyura:read")),
):
    session = hyura_store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesi Hyura tidak ditemukan")
    return session


@app.patch("/hyura/sessions/{session_id}/status", response_model=HyuraResponse, tags=["Hyura"])
async def update_hyura_session_status(
    session_id: str,
    payload: HyuraStatusUpdate,
    current_user: dict = Depends(require_permission("hyura:write")),
):
    """Update status pemantauan Case Manager / Casemix pada sesi Hyura."""
    updated = hyura_store.update_status(
        session_id=session_id,
        status_case_manager=payload.status_case_manager,
        catatan_case_manager=payload.catatan_case_manager,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Sesi Hyura tidak ditemukan")
    return updated


# ── System Info ───────────────────────────────────────────────
@app.get("/system/info", tags=["System"])
async def system_info(current_user: dict = Depends(get_current_user)):
    return {
        "app_name": settings.app_name,
        "version": settings.app_version,
        "env": settings.app_env,
        "llm_model": settings.ollama_model,
        "embedding_model": settings.embedding_model,
        "vector_db": settings.vector_db_type,
        "regulations_indexed": vector_db.get_collection_count("regulations"),
        "documents_uploaded": len(_documents_db),
        "audits_completed": len(_audit_db),
        "hyura_sessions": hyura_store.count_sessions(),
    }


@app.post("/regulation/ingest-sample", tags=["Regulations"])
async def ingest_sample_regulation(
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Ingest sample regulation text for testing."""
    sample_regulations = [
        {
            "text": """PERATURAN MENTERI KESEHATAN REPUBLIK INDONESIA
NOMOR 3 TAHUN 2023 TENTANG STANDAR PELAYANAN KEFARMASIAN DI RUMAH SAKIT

Pasal 1 - Ketentuan Umum
Dalam Peraturan Menteri ini yang dimaksud dengan Pelayanan Kefarmasian adalah suatu pelayanan langsung dan bertanggung jawab kepada pasien yang berkaitan dengan sediaan farmasi.

Pasal 15 - Penggunaan Antibiotik
(1) Penggunaan antibiotik harus berdasarkan indikasi yang jelas dengan didukung bukti klinis.
(2) Pemberian antibiotik empiris harus didokumentasikan dalam rekam medis meliputi nama obat, dosis, rute pemberian, frekuensi, dan durasi.
(3) Pengambilan kultur sebelum pemberian antibiotik empiris sangat dianjurkan untuk kasus sepsis.
(4) De-eskalasi antibiotik dilakukan berdasarkan hasil kultur dan sensitivitas.

Pasal 22 - Dokumentasi Terapi
Setiap pemberian terapi obat wajib dicatat dalam rekam medis pasien mencakup: nama generik obat, dosis, bentuk sediaan, rute pemberian, frekuensi, tanggal mulai dan selesai pemberian.""",
            "nama": "PMK No. 3 Tahun 2023 - Standar Pelayanan Kefarmasian",
            "kategori": RegulationType.PMK,
            "nomor": "PMK No. 3/2023",
            "tahun": 2023,
        },
        {
            "text": """PANDUAN VERIFIKASI KLAIM BPJS KESEHATAN - RAWAT INAP

BAB III - PERSYARATAN DOKUMEN KLAIM

Pasal 8 - Kelengkapan Berkas Klaim Sepsis
(1) Klaim dengan diagnosis sepsis wajib disertai:
   a. Hasil pemeriksaan laktat darah
   b. Hasil kultur darah (blood culture) meskipun hasilnya negatif
   c. Penilaian skor SOFA atau qSOFA yang terdokumentasi
   d. Dokumentasi antibiotik empiris dalam 1 jam setelah diagnosis
   e. Monitoring urine output per jam

(2) Tanpa kelengkapan dokumen di atas, klaim berpotensi di-pending atau dikembalikan.

Pasal 12 - Verifikasi INA-CBG Severity Level
(1) Severity level 3 (berat) mensyaratkan adanya komplikasi atau komorbiditas berat yang terdokumentasi
(2) Dokumentasi komorbiditas harus disertai evidence klinis berupa hasil laboratorium atau pemeriksaan penunjang
(3) Ketidaksesuaian antara severity yang diklaim dengan evidence klinis merupakan dasar dispute klaim""",
            "nama": "Panduan Verifikasi Klaim BPJS Rawat Inap 2023",
            "kategori": RegulationType.BPJS_GUIDELINE,
            "nomor": "SE BPJS/2023",
            "tahun": 2023,
        },
        {
            "text": """PEDOMAN NASIONAL PELAYANAN KEDOKTERAN (PNPK) PNEUMONIA

BAB II - DIAGNOSIS PNEUMONIA

2.1 Kriteria Diagnosis
Diagnosis pneumonia komunitas ditegakkan berdasarkan:
1. Gejala klinis: demam, batuk produktif, sesak napas
2. Pemeriksaan fisik: ronkhi basah, pekak pada perkusi
3. Foto toraks: infiltrat atau konsolidasi baru

2.2 Pemeriksaan Penunjang Wajib
a. Foto toraks (PA atau AP) - WAJIB untuk konfirmasi diagnosis
b. Darah lengkap (leukosit, diff count)
c. CRP atau Procalcitonin (untuk menilai berat penyakit)
d. Kultur sputum (pada kasus berat atau tidak respons terapi)
e. Saturasi oksigen (SpO2)

2.3 Penilaian Derajat Keparahan - Skor PSI/PORT atau CURB-65
Penilaian wajib didokumentasikan untuk menentukan keputusan rawat inap vs rawat jalan

BAB III - TERAPI
3.1 Antibiotik Empiris
- Ringan-sedang: Amoksisilin-Klavulanat atau Sefalosporin generasi 3 oral
- Berat: Sefalosporin generasi 3 IV + Azitromisin atau Fluorokuinolon respirasi
- Durasi: 5-7 hari untuk ringan-sedang, 7-14 hari untuk berat""",
            "nama": "PNPK Pneumonia 2022",
            "kategori": RegulationType.PNPK,
            "nomor": "KMK No. HK.01.07/2022",
            "tahun": 2022,
        },
        {
            "text": """PANDUAN CLINICAL PATHWAY SEPSIS RUMAH SAKIT

Definisi: Sepsis adalah disfungsi organ yang mengancam jiwa akibat respons host yang tidak teratur terhadap infeksi (Sepsis-3, 2016).

KRITERIA DIAGNOSIS SEPSIS (A41.9):
- Infeksi yang dicurigai atau terkonfirmasi (demam > 38 C atau hipotermia < 36 C, menggigil, lemas)
- PLUS kenaikan skor SOFA >= 2 poin dari baseline atau qSOFA >= 2 (RR >= 22, TD sistolik <= 100, GCS < 15)

DIAGNOSIS BANDING:
- Syok hipovolemik
- Pneumonia berat (J18.9)
- Infeksi saluran kemih berkomplikasi (N39.0)

PEMERIKSAAN LANJUTAN:
- Laktat serum serial (wajib)
- Kultur darah 2 sisi sebelum antibiotik
- Darah lengkap, CRP, Procalcitonin (PCT)
- Fungsi ginjal (ureum, kreatinin), fungsi hati (SGOT/SGPT, bilirubin), elektrolit
- Analisa Gas Darah (AGD) dan foto toraks sesuai fokus infeksi

TERAPI / TATALAKSANA:
- Oksigenasi untuk target SpO2 >= 94%
- Resusitasi cairan kristaloid 30 mL/kgBB pada hipotensi atau laktat >= 4 mmol/L
- Antibiotik empiris spektrum luas IV dalam 1 jam (mis. Meropenem 1g IV atau Ceftriaxone 2g IV sesuai pola kuman RS)
- Vasopressor (Norepinephrine) jika hipotensi tidak respons cairan untuk target MAP >= 65 mmHg

DOKUMENTASI KLAIM BPJS:
- Skor SOFA atau qSOFA dengan nilai dan waktu penilaian
- Hasil laktat serum dan bukti pengambilan kultur darah
- Waktu pemberian antibiotik pertama dan balance cairan / urine output per jam""",
            "nama": "Clinical Pathway Sepsis RS (A41.9)",
            "kategori": RegulationType.CLINICAL_PATHWAY,
            "nomor": "CP-SEP-001",
            "tahun": 2024,
        },
        {
            "text": """PANDUAN PRAKTIK KLINIS (PPK) SINDROM KORONER AKUT (SKA / ACS)

KRITERIA DIAGNOSIS & KELUHAN (I21.9 / I20.0):
- Nyeri dada tipikal substernal seperti ditekan/diremas > 20 menit, menjalar ke lengan kiri, bahu, leher, atau rahang
- Dapat disertai keringat dingin (diaforesis), mual, muntah, sesak napas, atau pusing
- Faktor risiko: hipertensi, diabetes mellitus, merokok, dislipidemia, usia > 45 tahun

DIAGNOSIS BANDING:
- Diseksi aorta akut (I71.0)
- Emboli paru (I26.9)
- GERD / Dispepsia akut (K21 / K30)
- Perikarditis akut (I30)

PEMERIKSAAN LANJUTAN:
- EKG 12 sadapan segera (< 10 menit sejak tiba di IGD) dan serial
- Biomarker jantung: Troponin I / High-sensitivity Troponin T dan CK-MB
- Foto toraks (PA/AP) untuk menyingkirkan penyebab non-kardiak dan edema paru
- Darah lengkap, GDS, profil lipid, fungsi ginjal (ureum, kreatinin), elektrolit (Na, K)

TERAPI / TATALAKSANA:
- Oksigen suplementasi bila SpO2 < 94% atau sesak napas
- Aspirin loading 160-320 mg kunyah (bila tidak ada kontraindikasi)
- Clopidogrel loading 300 mg atau Ticagrelor 180 mg sesuai protokol DPJP Jantung
- Nitrat sublingual (ISDN 5 mg) bila nyeri dada berlangsung dan TD sistolik > 90 mmHg
- Pemantauan monitor EKG kontinu dan konsultasi segera dokter spesialis jantung untuk strategi reperfusi (PCI / fibrinolitik)

DOKUMENTASI KLAIM BPJS:
- Lampirkan rekaman EKG 12 sadapan dengan jam pemeriksaan
- Lampirkan hasil Troponin / CK-MB dan dokumentasi onset nyeri dada
- Catat terapi antiplatelet loading dose beserta jam pemberian di IGD""",
            "nama": "PPK Sindrom Koroner Akut (I21.9)",
            "kategori": RegulationType.PPK,
            "nomor": "PPK-JTG-001",
            "tahun": 2024,
        },
        {
            "text": """PANDUAN PRAKTIK KLINIS (PPK) DEMAM BERDARAH DENGUE (DBD / DHF)

KRITERIA DIAGNOSIS & KELUHAN (A91):
- Demam tinggi mendadak 2-7 hari (suhu 38.5-40 C), bersifat bifasik
- Keluhan penyerta: nyeri kepala, nyeri retro-orbita, mialgia, artralgia, mual, muntah, nyeri ulu hati
- Tanda kebocoran plasma / warning signs: nyeri perut hebat, muntah persisten, petekie, perdarahan mukosa, ekstremitas dingin, nadi cepat lemah

DIAGNOSIS BANDING:
- Demam tifoid (A01.0)
- Demam dengue tanpa kebocoran plasma (A90)
- Chikungunya (A92.0) atau infeksi virus akut lain

PEMERIKSAAN LANJUTAN:
- Darah lengkap serial (Hemoglobin, Hematokrit, Trombosit, Leukosit) tiap 12-24 jam
- NS1 Antigen Dengue (hari 1-3 demam) atau IgM/IgG Anti-Dengue (hari >= 5 demam)
- SGOT/SGPT bila ada nyeri perut kanan atas atau kecurigaan keterlibatan hepar
- Foto toraks dekubitus / USG abdomen bila dicurigai efusi pleura atau asites

TERAPI / TATALAKSANA:
- Terapi cairan kristaloid (RL / NaCl 0.9%) sesuai protokol derajat DBD dan pemantauan hematokrit serta diuresis
- Antipiretik Paracetamol 500 mg tiap 6-8 jam bila demam (HINDARI NSAID/Ibuprofen/Aspirin karena risiko perdarahan)
- Antiemetik (Ondansetron atau Metoklopramid) bila mual/muntah mengganggu asupan oral
- Pemantauan ketat tanda vital (TD, nadi, tekanan nadi, perfusi perifer) dan tanda syok (DSS)

DOKUMENTASI KLAIM BPJS:
- Lampirkan hasil laboratorium trombositopenia (< 100.000/uL) dan hemokonsentrasi (kenaikan Ht >= 20%) atau NS1/IgM positif
- Dokumentasikan hari demam, tanda warning signs, serta monitoring cairan dan TTV berkala""",
            "nama": "PPK Demam Berdarah Dengue - DBD (A91)",
            "kategori": RegulationType.PPK,
            "nomor": "PPK-PD-002",
            "tahun": 2024,
        },
        {
            "text": """PANDUAN PRAKTIK KLINIS (PPK) HIPERTENSI & KRISIS HIPERTENSI

KRITERIA DIAGNOSIS & KELUHAN (I10 / I16):
- Hipertensi esensial: Tekanan darah >= 140/90 mmHg pada 2 kali pengukuran
- Krisis Hipertensi (Urgensi vs Emergensi): TD >= 180/120 mmHg
- Keluhan penyerta: sakit kepala oksipital, pusing berputar, tengkuk terasa berat, pandangan kabur, nyeri dada, atau sesak napas (curiga kerusakan organ target)

DIAGNOSIS BANDING:
- Stroke iskemik / hemoragik (I63 / I61) bila disertai defisit neurologis fokal
- Sindrom koroner akut (I21.9) bila disertai nyeri dada tipikal
- Edema paru akut (J81) bila disertai sesak berat dan ronkhi bilateral

PEMERIKSAAN LANJUTAN:
- Pengukuran tekanan darah ulang di kedua lengan dan evaluasi neurologis/funduskopi
- EKG 12 sadapan untuk menilai hipertrofi ventrikel kiri (LVH) atau iskemia
- Laboratorium: ureum, kreatinin, elektrolit (Na, K), GDS, urinalisis (proteinuria)
- Foto toraks dan CT-Scan kepala bila ada indikasi nyeri dada/sesak atau defisit neurologis

TERAPI / TATALAKSANA:
- Hipertensi rawat jalan / poli: Amlodipine 5-10 mg 1x1, atau Candesartan 8-16 mg 1x1, atau Lisinopril/Captopril sesuai komorbid
- Hipertensi urgensi di IGD: Captopril 12.5-25 mg oral atau Amlodipine 5-10 mg oral, observasi penurunan TD bertahap 20-25% dalam 24 jam
- Hipertensi emergensi (dengan kerusakan organ target): Nicardipine IV titrasi di IGD/ICU dengan pemantauan TTV ketat
- Edukasi diet rendah garam (< 5 g/hari) dan kepatuhan minum obat

DOKUMENTASI KLAIM BPJS:
- Catat hasil pengukuran TD serial (sebelum dan sesudah terapi)
- Dokumentasikan ada/tidaknya kerusakan organ target (HMOD) untuk membedakan urgensi vs emergensi""",
            "nama": "PPK Hipertensi & Krisis Hipertensi (I10)",
            "kategori": RegulationType.PPK,
            "nomor": "PPK-PD-003",
            "tahun": 2024,
        },
        {
            "text": """PANDUAN PRAKTIK KLINIS (PPK) DIABETES MELLITUS TIPE 2 & HIPERGLIKEMIA

KRITERIA DIAGNOSIS & KELUHAN (E11.9):
- Keluhan klasik: poliuria (sering BAK), polidipsia (sering haus), polifagia, penurunan berat badan, lemas, kesemutan, pandangan kabur, atau luka sulit sembuh
- Hiperglikemia akut / curiga KAD-HHS di IGD: mual muntah, nyeri perut, napas cepat dalam (Kussmaul), dehidrasi berat, penurunan kesadaran

DIAGNOSIS BANDING:
- Ketoasidosis Diabetikum / KAD (E11.1)
- Status Hiperglikemia Hiperosmolar / HHS (E11.0)
- Hipoglikemia (E16.2) bila lemas, keringat dingin, gemetar

PEMERIKSAAN LANJUTAN:
- Glukosa Darah Sewaktu (GDS) segera (stik & vena)
- GDP, GD2PP, dan HbA1c untuk evaluasi kontrol glikemik di Poli
- Bila curiga KAD/HHS di IGD: AGD (Analisa Gas Darah), keton darah/urin, elektrolit (Na, K), ureum, kreatinin, darah lengkap

TERAPI / TATALAKSANA:
- Rawat jalan / Poli: Metformin 500 mg 2x1 sesudah makan sebagai lini pertama; kombinasi Glimepiride 1-2 mg 1x1 atau insulin basal bila HbA1c tinggi
- Hiperglikemia akut / KAD di IGD: Rehidrasi NaCl 0.9% IV, koreksi kalium, dan insulin regular IV sesuai protokol pemantauan GDS per jam
- Edukasi 4 pilar DM (edukasi, terapi nutrisi medis, aktivitas fisik, terapi farmakologis)

DOKUMENTASI KLAIM BPJS:
- Lampirkan hasil GDS/GDP/HbA1c dan bila KAD sertakan hasil AGD/keton serta kurva pemantauan glukosa darah""",
            "nama": "PPK Diabetes Mellitus Tipe 2 & Hiperglikemia (E11.9)",
            "kategori": RegulationType.PPK,
            "nomor": "PPK-PD-004",
            "tahun": 2024,
        },
        {
            "text": """PANDUAN PRAKTIK KLINIS (PPK) DISPEPSIA & GASTRITIS AKUT

KRITERIA DIAGNOSIS & KELUHAN (K30 / K29.7):
- Nyeri atau rasa terbakar di ulu hati (epigastrium), rasa penuh setelah makan, cepat kenyang, mual, muntah, kembung
- Wajib skrining tanda bahaya (alarm symptoms): usia > 50 tahun onset baru, hematemesis/melena, penurunan berat badan progresif, disfagia, anemia

DIAGNOSIS BANDING:
- Sindrom Koroner Akut (I21.9) terutama pada nyeri epigastrium pasien usia > 45 tahun / DM / hipertensi
- Kolelitiasis / Kolesistitis akut (K80 / K81)
- Pankreatitis akut (K85)
- GERD (K21.9)

PEMERIKSAAN LANJUTAN:
- EKG 12 sadapan di IGD bila nyeri epigastrium pada usia >= 45 tahun atau memiliki faktor risiko kardiovaskular
- Darah lengkap bila curiga perdarahan saluran cerna (anemia)
- USG abdomen bila nyeri menjalar ke kuadran kanan atas / punggung
- Endoskopi (EGD) direkomendasikan di Poli bila ada alarm symptoms atau tidak respons terapi PPI 4-8 minggu

TERAPI / TATALAKSANA:
- Proton Pump Inhibitor (Omeprazole 20-40 mg oral/IV atau Lansoprazole 30 mg 1x1 sebelum makan)
- Antasida / Sukralfat sirup untuk proteksi mukosa lambung
- Antiemetik (Ondansetron 4 mg IV/oral atau Domperidone 10 mg) bila mual/muntah berat
- Rehidrasi cairan IV bila muntah persisten dengan tanda dehidrasi

DOKUMENTASI KLAIM BPJS:
- Catat skala nyeri epigastrium, status hidrasi, hasil eksklusi kardiak (EKG bila indikasi), dan respons terapi di IGD/Poli""",
            "nama": "PPK Dispepsia & Gastritis Akut (K29.7)",
            "kategori": RegulationType.PPK,
            "nomor": "PPK-PD-005",
            "tahun": 2024,
        },
        {
            "text": """PANDUAN PRAKTIK KLINIS (PPK) ASMA BRONKIAL EKSASEBASI AKUT

KRITERIA DIAGNOSIS & KELUHAN (J45.9):
- Sesak napas episodik, napas berbunyi mengi (wheezing), batuk terutama malam/dini hari, dada terasa berat
- Riwayat asma atau atopi sebelumnya; pemicu debu, dingin, infeksi saluran napas
- Tanda serangan berat di IGD: RR > 25-30 x/menit, nadi > 110-120 x/menit, SpO2 < 92%, berbicara terputus-putus, penggunaan otot bantu napas

DIAGNOSIS BANDING:
- PPOK eksaserbasi akut (J44.1)
- Pneumonia komunitas (J18.9)
- Gagal jantung akut / edema paru (I50 / J81)

PEMERIKSAAN LANJUTAN:
- Pulse oximetry (SpO2) kontinu dan penilaian Peak Expiratory Flow (PEF) bila memungkinkan
- Foto toraks (bila curiga pneumonia, pneumotoraks, atau tidak membaik dengan terapi awal)
- Analisa Gas Darah (AGD) pada serangan berat / SpO2 < 92% / ancaman gagal napas
- Darah lengkap bila dicurigai infeksi sekunder

TERAPI / TATALAKSANA:
- Oksigenasi untuk mempertahankan SpO2 93-95%
- Bronkodilator inhalasi / nebulisasi SABA (Salbutamol 2.5 mg) +/- Ipratropium bromide (Combivent) tiap 20 menit pada 1 jam pertama untuk serangan sedang-berat
- Kortikosteroid sistemik dini (Metilprednisolon 40-62.5 mg IV atau Prednison 30-50 mg oral)
- Evaluasi respons klinis (wheezing, RR, SpO2) 1 jam pasca nebulisasi untuk keputusan pulang vs rawat inap

DOKUMENTASI KLAIM BPJS:
- Dokumentasikan SpO2 dan RR sebelum serta sesudah nebulisasi
- Catat jumlah siklus nebulisasi, pemberian kortikosteroid sistemik, dan alasan rawat inap bila respons inkomplit""",
            "nama": "PPK Asma Bronkial Eksaserbasi Akut (J45.9)",
            "kategori": RegulationType.PPK,
            "nomor": "PPK-PARU-001",
            "tahun": 2024,
        },
    ]

    results = []
    for idx, reg in enumerate(sample_regulations, start=1):
        result = ingestion_pipeline.ingest_text(
            text=reg["text"],
            nama_regulasi=reg["nama"],
            kategori=reg["kategori"],
            nomor_regulasi=reg["nomor"],
            tahun=reg["tahun"],
            regulation_id=f"sample-reg-{idx}",
        )
        results.append({"nama": reg["nama"], **result})

    total_indexed = vector_db.get_collection_count("regulations")
    return {
        "success": True,
        "message": f"Sample regulasi berhasil diindeks",
        "results": results,
        "total_regulations_indexed": total_indexed,
    }
