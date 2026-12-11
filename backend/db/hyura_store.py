"""
Healthcare AI OS - Hyura Persistent Session Store (SQLite)
Stores realtime IGD & Poli Hyura audits for Case Manager and Casemix follow-up.
"""

import json
import sqlite3
from pathlib import Path
from typing import List, Optional

from loguru import logger

from backend.core.models import HyuraResponse


class HyuraSessionStore:
    """Zero-dependency SQLite store for Hyura sessions (IGD/Poli -> Case Manager -> Casemix)."""

    def __init__(self, db_path: str = "./data/hyura_sessions.db"):
        self.db_path = Path(db_path)
        self._initialized = False

    def _ensure_db(self):
        if self._initialized:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hyura_sessions (
                    session_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    unit_layanan TEXT NOT NULL,
                    poli_tujuan TEXT,
                    no_rekam_medis TEXT,
                    no_kunjungan_ehos TEXT,
                    nama_pasien TEXT,
                    triage_level TEXT NOT NULL,
                    ews_score INTEGER NOT NULL,
                    qsofa_score INTEGER NOT NULL,
                    status_case_manager TEXT NOT NULL DEFAULT 'baru',
                    catatan_case_manager TEXT,
                    created_by TEXT,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_hyura_created ON hyura_sessions(created_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_hyura_rm ON hyura_sessions(no_rekam_medis)"
            )
            conn.commit()
        self._initialized = True

    def save_session(self, session: HyuraResponse) -> None:
        self._ensure_db()
        payload = session.model_dump(mode="json")
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO hyura_sessions (
                    session_id, created_at, unit_layanan, poli_tujuan,
                    no_rekam_medis, no_kunjungan_ehos, nama_pasien,
                    triage_level, ews_score, qsofa_score,
                    status_case_manager, catatan_case_manager, created_by, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.session_id,
                    payload["created_at"],
                    payload["unit_layanan"],
                    session.poli_tujuan,
                    session.no_rekam_medis,
                    session.no_kunjungan_ehos,
                    session.nama_pasien,
                    session.triage_level,
                    session.ews_score,
                    session.qsofa_score,
                    session.status_case_manager,
                    session.catatan_case_manager,
                    session.created_by,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            conn.commit()

    def get_session(self, session_id: str) -> Optional[HyuraResponse]:
        self._ensure_db()
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT payload_json FROM hyura_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if not row:
            return None
        return HyuraResponse(**json.loads(row[0]))

    def list_sessions(
        self,
        unit_layanan: Optional[str] = None,
        status_case_manager: Optional[str] = None,
        triage_level: Optional[str] = None,
        no_rekam_medis: Optional[str] = None,
        limit: int = 50,
    ) -> List[HyuraResponse]:
        self._ensure_db()
        clauses = []
        params: list = []
        if unit_layanan:
            clauses.append("unit_layanan = ?")
            params.append(unit_layanan)
        if status_case_manager:
            clauses.append("status_case_manager = ?")
            params.append(status_case_manager)
        if triage_level:
            clauses.append("triage_level = ?")
            params.append(triage_level)
        if no_rekam_medis:
            clauses.append("(no_rekam_medis LIKE ? OR no_kunjungan_ehos LIKE ?)")
            params.extend([f"%{no_rekam_medis}%", f"%{no_rekam_medis}%"])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT payload_json FROM hyura_sessions {where_sql} ORDER BY created_at DESC LIMIT ?"
        params.append(limit)

        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()

        sessions: List[HyuraResponse] = []
        for (payload_str,) in rows:
            try:
                sessions.append(HyuraResponse(**json.loads(payload_str)))
            except Exception as e:
                logger.warning(f"Failed to deserialize Hyura session: {e}")
        return sessions

    def update_status(
        self,
        session_id: str,
        status_case_manager: str,
        catatan_case_manager: Optional[str] = None,
    ) -> Optional[HyuraResponse]:
        session = self.get_session(session_id)
        if not session:
            return None
        session.status_case_manager = status_case_manager
        if catatan_case_manager is not None:
            session.catatan_case_manager = catatan_case_manager
        self.save_session(session)
        return session

    def count_sessions(self) -> int:
        self._ensure_db()
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) FROM hyura_sessions").fetchone()
        return int(row[0]) if row else 0


hyura_store = HyuraSessionStore()
