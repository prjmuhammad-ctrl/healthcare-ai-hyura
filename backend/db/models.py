"""
Healthcare AI OS - Database ORM Models
SQLAlchemy async models for PostgreSQL
"""

import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey,
    Integer, JSON, String, Text, Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

Base = declarative_base()


def gen_uuid():
    return str(uuid.uuid4())


class TimestampMixin:
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    username = Column(String(64), unique=True, nullable=False, index=True)
    email = Column(String(128), unique=True, nullable=False)
    full_name = Column(String(128))
    hashed_password = Column(String(256), nullable=False)
    role = Column(String(32), nullable=False, default="verifikator")
    department = Column(String(64))
    is_active = Column(Boolean, default=True)
    last_login = Column(DateTime(timezone=True))

    documents = relationship("Document", back_populates="uploaded_by_user")
    audit_reports = relationship("AuditReportDB", back_populates="auditor")


class Document(Base, TimestampMixin):
    __tablename__ = "documents"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    original_filename = Column(String(256), nullable=False)
    stored_filename = Column(String(256), nullable=False)
    document_type = Column(String(64), nullable=False)
    file_size_bytes = Column(Integer)
    mime_type = Column(String(64))
    ocr_status = Column(String(32), default="pending")  # pending, processing, done, failed
    parse_status = Column(String(32), default="pending")
    raw_text = Column(Text)
    parsed_data = Column(JSON)
    metadata_json = Column(JSON, default={})
    uploaded_by = Column(String(36), ForeignKey("users.id"))
    is_deleted = Column(Boolean, default=False)

    uploaded_by_user = relationship("User", back_populates="documents")
    audit_reports = relationship("AuditReportDB", back_populates="document")


class Regulation(Base, TimestampMixin):
    __tablename__ = "regulations"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    nama_regulasi = Column(String(512), nullable=False)
    nomor_regulasi = Column(String(128))
    tahun = Column(Integer)
    kategori = Column(String(64), nullable=False)
    deskripsi = Column(Text)
    tanggal_berlaku = Column(String(32))
    tanggal_berakhir = Column(String(32))
    versi = Column(String(16), default="1.0")
    is_active = Column(Boolean, default=True)
    stored_filename = Column(String(256))
    embedding_status = Column(String(32), default="pending")
    chunk_count = Column(Integer, default=0)
    metadata_json = Column(JSON, default={})


class AuditReportDB(Base, TimestampMixin):
    __tablename__ = "audit_reports"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False)
    auditor_id = Column(String(36), ForeignKey("users.id"))
    status = Column(String(32), default="draft")  # draft, final, reviewed

    # Patient info (denormalized for quick access)
    no_rekam_medis = Column(String(64))
    nama_pasien = Column(String(128))
    no_bpjs = Column(String(32))
    tanggal_masuk = Column(DateTime(timezone=True))
    tanggal_keluar = Column(DateTime(timezone=True))
    los_hari = Column(Integer)

    # Diagnosis
    diagnosis_utama = Column(String(512))
    kode_icd10_utama = Column(String(32))

    # Risk scores
    overall_risk_score = Column(Float)
    risk_level = Column(String(16))
    pending_probability = Column(Float)
    dispute_probability = Column(Float)

    # Full report JSON
    report_json = Column(JSON)

    # AI metadata
    model_used = Column(String(64))
    audit_duration_seconds = Column(Float)
    tokens_used = Column(Integer)

    # Review
    reviewed_by = Column(String(36))
    reviewed_at = Column(DateTime(timezone=True))
    reviewer_notes = Column(Text)

    document = relationship("Document", back_populates="audit_reports")
    auditor = relationship("User", back_populates="audit_reports")
    feedback = relationship("AuditFeedback", back_populates="audit_report")


class AuditFeedback(Base, TimestampMixin):
    __tablename__ = "audit_feedback"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    audit_report_id = Column(String(36), ForeignKey("audit_reports.id"), nullable=False)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False)
    feedback_type = Column(String(32))  # correction, approval, dispute
    original_finding = Column(Text)
    corrected_finding = Column(Text)
    notes = Column(Text)
    is_applied = Column(Boolean, default=False)

    audit_report = relationship("AuditReportDB", back_populates="feedback")


class ConversationSession(Base, TimestampMixin):
    __tablename__ = "conversation_sessions"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    user_id = Column(String(36), ForeignKey("users.id"))
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=True)
    session_name = Column(String(256))
    messages = Column(JSON, default=[])
    is_active = Column(Boolean, default=True)


class AuditLog(Base, TimestampMixin):
    __tablename__ = "audit_logs"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    action = Column(String(128), nullable=False)
    resource_type = Column(String(64))
    resource_id = Column(String(36))
    ip_address = Column(String(45))
    user_agent = Column(String(256))
    details = Column(JSON)
    success = Column(Boolean, default=True)
