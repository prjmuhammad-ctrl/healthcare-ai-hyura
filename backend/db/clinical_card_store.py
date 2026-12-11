"""
Healthcare AI OS - Structured Clinical Card Store (SQLite)
Stores verified anti-hallucination clinical summary cards per PPK/PNPK/CP regulation.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

from loguru import logger

from backend.core.models import ClinicalCard


class ClinicalCardStore:
    """Zero-dependency SQLite store mapping regulation_id -> verified ClinicalCard."""

    def __init__(self, db_path: str = "./data/clinical_cards.db"):
        self.db_path = Path(db_path)
        self._initialized = False

    def _ensure_db(self):
        if self._initialized:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS clinical_cards (
                    regulation_id TEXT PRIMARY KEY,
                    verified_by_rs INTEGER NOT NULL DEFAULT 0,
                    target_usia TEXT NOT NULL DEFAULT 'umum',
                    updated_by TEXT,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()
        self._initialized = True

    def save_card(self, card: ClinicalCard) -> ClinicalCard:
        self._ensure_db()
        card.updated_at = datetime.utcnow()
        payload = card.model_dump(mode="json")
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO clinical_cards (
                    regulation_id, verified_by_rs, target_usia,
                    updated_by, updated_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    card.regulation_id,
                    1 if card.verified_by_rs else 0,
                    card.target_usia,
                    card.updated_by,
                    payload["updated_at"],
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            conn.commit()
        return card

    def get_card(self, regulation_id: str) -> Optional[ClinicalCard]:
        if not regulation_id:
            return None
        self._ensure_db()
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT payload_json FROM clinical_cards WHERE regulation_id = ?",
                (regulation_id,),
            ).fetchone()
        if not row:
            return None
        try:
            return ClinicalCard(**json.loads(row[0]))
        except Exception as e:
            logger.warning(f"Failed to deserialize ClinicalCard {regulation_id}: {e}")
            return None

    def list_card_statuses(self) -> Dict[str, Dict[str, object]]:
        """Return lightweight map: regulation_id -> {has_card, verified_by_rs, target_usia, kode_icd10}."""
        self._ensure_db()
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT regulation_id, verified_by_rs, target_usia, payload_json FROM clinical_cards"
            ).fetchall()
        out: Dict[str, Dict[str, object]] = {}
        for reg_id, verified, target_usia, payload_str in rows:
            kode_icd10 = None
            try:
                kode_icd10 = json.loads(payload_str).get("kode_icd10")
            except Exception:
                pass
            out[reg_id] = {
                "has_card": True,
                "verified_by_rs": bool(verified),
                "target_usia": target_usia,
                "kode_icd10": kode_icd10,
            }
        return out

    def delete_card(self, regulation_id: str) -> bool:
        if not regulation_id:
            return False
        self._ensure_db()
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "DELETE FROM clinical_cards WHERE regulation_id = ?",
                (regulation_id,),
            )
            conn.commit()
        return cur.rowcount > 0


clinical_card_store = ClinicalCardStore()
