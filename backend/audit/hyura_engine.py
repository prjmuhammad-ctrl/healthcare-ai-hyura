"""
Healthcare AI OS - Hyura Realtime Clinical Audit Engine
Realtime IGD & Poli clinical decision support grounded strictly in RS PPK, PNPK, and Clinical Pathway DB.
"""

import json
import re
import time
import uuid
from typing import Any, Dict, List, Literal, Optional, Tuple

from loguru import logger

from backend.core.llm_client import ollama_client
from backend.core.models import (
    ClinicalCard,
    DiagnosisRecommendation,
    HyuraRequest,
    HyuraResponse,
    HyuraVitalInput,
    RegulationType,
    RiskLevel,
    VitalAlert,
)
from backend.db.clinical_card_store import clinical_card_store
from backend.retrieval.vector_store import embedding_manager, vector_db


HYURA_GUIDELINE_CATEGORIES = [
    RegulationType.PPK.value,
    RegulationType.PNPK.value,
    RegulationType.CLINICAL_PATHWAY.value,
]


class HyuraEngine:
    """
    2-Tier Realtime Clinical Auditor for IGD & Rawat Jalan (Poli):
    - Tier 1 (Instant): Vital sign audit, NEWS2-inspired EWS, qSOFA, Triage level.
    - Tier 2 (RAG PPK/PNPK/CP): Diagnosis & differential recommendations + workup + therapy
      strictly grounded in the hospital's uploaded PPK, PNPK, and Clinical Pathway database.
    """

    ICD10_PATTERN = re.compile(r"\b([A-Z]\d{2}(?:\.\d{1,2})?)\b")

    PEDIATRIC_TITLE_RE = re.compile(
        r"\b(anak|remaja|pediatr\w*|neonat\w*|bayi|balita|idai)\b", re.IGNORECASE
    )
    ADULT_TITLE_RE = re.compile(
        r"\b(dewasa|geriatr\w*|lansia|papdi)\b", re.IGNORECASE
    )
    PEDIATRIC_CONTEXT_RE = re.compile(
        r"\b(poli\s*anak|pediatr\w*|perina\w*|nicu|picu|tumbuh\s*kembang|neonat\w*)\b",
        re.IGNORECASE,
    )
    PEDIATRIC_NAME_RE = re.compile(r"(?:^|\s|,)(?:an\.?|by\.?|anak|bayi)(?:\s|,|$)", re.IGNORECASE)

    def classify_age_group(self, req: HyuraRequest) -> Optional[Literal["anak", "dewasa"]]:
        """Classify patient into 'anak' (< 18 tahun / pediatric unit) or 'dewasa' (>= 18 tahun)."""
        if req.usia_tahun is not None:
            return "anak" if req.usia_tahun < 18 else "dewasa"
        unit_ctx = f"{req.poli_tujuan or ''} {req.dokumen_ehos or ''}"
        if self.PEDIATRIC_CONTEXT_RE.search(unit_ctx):
            return "anak"
        if req.nama_pasien and self.PEDIATRIC_NAME_RE.search(req.nama_pasien):
            return "anak"
        return None

    def classify_guideline_target_age(
        self, nama_regulasi: str, content: str = ""
    ) -> Literal["anak", "dewasa", "umum"]:
        """Determine whether a PPK/PNPK/CP guideline is specifically pediatric, adult, or general."""
        title = nama_regulasi or ""
        has_ped = bool(self.PEDIATRIC_TITLE_RE.search(title))
        has_adult = bool(self.ADULT_TITLE_RE.search(title))
        if has_ped and not has_adult:
            return "anak"
        if has_adult and not has_ped:
            return "dewasa"
        # Fallback check on opening header lines of content when title is generic
        head = (content or "")[:300]
        if self.PEDIATRIC_TITLE_RE.search(head) and not self.ADULT_TITLE_RE.search(head):
            return "anak"
        if self.ADULT_TITLE_RE.search(head) and not self.PEDIATRIC_TITLE_RE.search(head):
            return "dewasa"
        return "umum"

    # ── Tier 1: Vital Signs & Triage Audit ────────────────────
    def evaluate_vitals(
        self, vitals: HyuraVitalInput
    ) -> Tuple[int, int, Literal["merah", "kuning", "hijau"], List[VitalAlert]]:
        ews = 0
        qsofa = 0
        alerts: List[VitalAlert] = []
        critical_flag = False

        # 1. Tekanan Darah (TD)
        sbp = vitals.tekanan_darah_sistolik
        dbp = vitals.tekanan_darah_diastolik
        if sbp is not None:
            bp_str = f"{sbp}/{dbp} mmHg" if dbp is not None else f"{sbp} mmHg"
            if sbp <= 90:
                ews += 3
                qsofa += 1
                critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Tekanan Darah",
                    nilai=bp_str,
                    severity=RiskLevel.HIGH,
                    pesan="Hipotensi berat (Sistolik ≤ 90 mmHg) — waspadai syok / sepsis, evaluasi resusitasi cairan segera.",
                ))
            elif sbp <= 100:
                ews += 2
                qsofa += 1
                alerts.append(VitalAlert(
                    parameter="Tekanan Darah",
                    nilai=bp_str,
                    severity=RiskLevel.MEDIUM,
                    pesan="Tekanan darah sistolik rendah (91–100 mmHg) — masuk kriteria qSOFA, pantau perfusi.",
                ))
            elif sbp <= 110:
                ews += 1
            elif sbp >= 180 or (dbp is not None and dbp >= 120):
                ews += 2
                critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Tekanan Darah",
                    nilai=bp_str,
                    severity=RiskLevel.HIGH,
                    pesan="Krisis Hipertensi (TD ≥ 180/120 mmHg) — evaluasi kerusakan organ target (emergensi vs urgensi).",
                ))
            elif sbp >= 160 or (dbp is not None and dbp >= 100):
                ews += 1
                alerts.append(VitalAlert(
                    parameter="Tekanan Darah",
                    nilai=bp_str,
                    severity=RiskLevel.MEDIUM,
                    pesan="Hipertensi derajat 2 (TD ≥ 160/100 mmHg) — periksa keluhan organ target & riwayat antihipertensi.",
                ))
            elif sbp >= 140 or (dbp is not None and dbp >= 90):
                alerts.append(VitalAlert(
                    parameter="Tekanan Darah",
                    nilai=bp_str,
                    severity=RiskLevel.LOW,
                    pesan="Tekanan darah meningkat (≥ 140/90 mmHg) — konfirmasi ulang & evaluasi hipertensi.",
                ))

        # 2. Nadi (Heart Rate)
        hr = vitals.nadi
        if hr is not None:
            if hr >= 131:
                ews += 3
                critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Nadi",
                    nilai=f"{hr} x/menit",
                    severity=RiskLevel.HIGH,
                    pesan="Takikardia berat (> 130 x/menit) — evaluasi aritmia, syok, demam tinggi, atau hipoksia.",
                ))
            elif hr >= 111:
                ews += 2
                alerts.append(VitalAlert(
                    parameter="Nadi",
                    nilai=f"{hr} x/menit",
                    severity=RiskLevel.MEDIUM,
                    pesan="Takikardia sedang (111–130 x/menit) — evaluasi dehidrasi, infeksi, nyeri, atau gangguan jantung.",
                ))
            elif hr >= 91:
                ews += 1
            elif hr <= 40:
                ews += 3
                critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Nadi",
                    nilai=f"{hr} x/menit",
                    severity=RiskLevel.HIGH,
                    pesan="Bradikardia berat (≤ 40 x/menit) — segera lakukan EKG & evaluasi perfusi.",
                ))
            elif hr <= 50:
                ews += 1
                alerts.append(VitalAlert(
                    parameter="Nadi",
                    nilai=f"{hr} x/menit",
                    severity=RiskLevel.MEDIUM,
                    pesan="Bradikardia ringan (41–50 x/menit) — pantau gejala pusing/sinkop & riwayat obat.",
                ))

        # 3. Pernafasan (RR)
        rr = vitals.respirasi
        if rr is not None:
            if rr >= 25:
                ews += 3
                qsofa += 1
                if rr >= 30:
                    critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Pernafasan (RR)",
                    nilai=f"{rr} x/menit",
                    severity=RiskLevel.HIGH,
                    pesan="Takipnea berat (RR ≥ 25 x/menit) — distress napas, evaluasi oksigenasi & penyebab paru/metabolik.",
                ))
            elif rr >= 22:
                ews += 2
                qsofa += 1
                alerts.append(VitalAlert(
                    parameter="Pernafasan (RR)",
                    nilai=f"{rr} x/menit",
                    severity=RiskLevel.MEDIUM,
                    pesan="Takipnea (RR 22–24 x/menit) — memenuhi kriteria qSOFA, pantau kerja napas.",
                ))
            elif rr <= 8:
                ews += 3
                critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Pernafasan (RR)",
                    nilai=f"{rr} x/menit",
                    severity=RiskLevel.HIGH,
                    pesan="Bradipnea berat (RR ≤ 8 x/menit) — risiko gagal napas, evaluasi jalan napas segera.",
                ))
            elif rr <= 11:
                ews += 1

        # 4. Suhu
        temp = vitals.suhu
        if temp is not None:
            if temp >= 39.1:
                ews += 2
                alerts.append(VitalAlert(
                    parameter="Suhu",
                    nilai=f"{temp:.1f} °C",
                    severity=RiskLevel.HIGH,
                    pesan="Demam tinggi / hiperpireksia (≥ 39.1 °C) — evaluasi sumber infeksi berat & terapi antipiretik.",
                ))
            elif temp >= 38.1:
                ews += 1
                alerts.append(VitalAlert(
                    parameter="Suhu",
                    nilai=f"{temp:.1f} °C",
                    severity=RiskLevel.MEDIUM,
                    pesan="Demam (38.1–39.0 °C) — cari fokus infeksi & dokumentasikan lama demam.",
                ))
            elif temp <= 35.0:
                ews += 3
                critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Suhu",
                    nilai=f"{temp:.1f} °C",
                    severity=RiskLevel.HIGH,
                    pesan="Hipotermia (≤ 35.0 °C) — waspadai sepsis berat / gangguan metabolik.",
                ))
            elif temp <= 36.0:
                ews += 1

        # 5. Saturasi Oksigen (SpO2)
        spo2 = vitals.saturasi_o2
        if spo2 is not None:
            if spo2 <= 91:
                ews += 3
                critical_flag = True
                alerts.append(VitalAlert(
                    parameter="Saturasi O2 (SpO2)",
                    nilai=f"{spo2:.0f}%",
                    severity=RiskLevel.HIGH,
                    pesan="Hipoksemia berat (SpO2 ≤ 91%) — segera berikan suplementasi oksigen & evaluasi AGD/foto toraks.",
                ))
            elif spo2 <= 93:
                ews += 2
                alerts.append(VitalAlert(
                    parameter="Saturasi O2 (SpO2)",
                    nilai=f"{spo2:.0f}%",
                    severity=RiskLevel.HIGH,
                    pesan="Hipoksemia sedang (SpO2 92–93%) — pertimbangkan terapi oksigen & monitoring ketat.",
                ))
            elif spo2 <= 95:
                ews += 1
                alerts.append(VitalAlert(
                    parameter="Saturasi O2 (SpO2)",
                    nilai=f"{spo2:.0f}%",
                    severity=RiskLevel.MEDIUM,
                    pesan="Saturasi O2 borderline (94–95%) — pantau ulang dan nilai usaha napas.",
                ))

        # 6. GCS (auto-sum E+V+M from EHOS if provided)
        gcs = vitals.gcs
        if vitals.gcs_e is not None or vitals.gcs_v is not None or vitals.gcs_m is not None:
            e = vitals.gcs_e or 0
            v_g = vitals.gcs_v or 0
            m = vitals.gcs_m or 0
            gcs = e + v_g + m
            vitals.gcs = gcs
        if gcs is not None and gcs < 15:
            ews += 3
            qsofa += 1
            if gcs <= 12:
                critical_flag = True
            gcs_detail = f" (E{vitals.gcs_e}V{vitals.gcs_v}M{vitals.gcs_m})" if vitals.gcs_e is not None else ""
            alerts.append(VitalAlert(
                parameter="Kesadaran (GCS)",
                nilai=f"GCS {gcs}{gcs_detail}",
                severity=RiskLevel.HIGH if gcs <= 12 else RiskLevel.MEDIUM,
                pesan=(
                    "Penurunan kesadaran (GCS < 15) — evaluasi patensi jalan napas, GDS, neurologi, dan sepsis."
                    if gcs > 0
                    else "GCS 0 / tidak ada respons (curiga henti jantung/DOA) — verifikasi kondisi klinis segera."
                ),
            ))

        # 7. Composite qSOFA alert
        if qsofa >= 2:
            critical_flag = True
            alerts.append(VitalAlert(
                parameter="Skor qSOFA",
                nilai=f"{qsofa}/3",
                severity=RiskLevel.HIGH,
                pesan="Skor qSOFA ≥ 2 — risiko tinggi sepsis/disfungsi organ. Pertimbangkan evaluasi skor SOFA, laktat, dan kultur darah sesuai PPK/CP Sepsis.",
            ))

        # Triage level
        has_high = any(a.severity == RiskLevel.HIGH for a in alerts)
        has_med = any(a.severity == RiskLevel.MEDIUM for a in alerts)
        if critical_flag or ews >= 7 or qsofa >= 2:
            triage: Literal["merah", "kuning", "hijau"] = "merah"
        elif ews >= 4 or has_high or has_med:
            triage = "kuning"
        else:
            triage = "hijau"

        return ews, qsofa, triage, alerts

    # ── Tier 2: Strict PPK / PNPK / CP RAG Retrieval ──────────
    def _build_clinical_query(
        self,
        req: HyuraRequest,
        alerts: List[VitalAlert],
        qsofa: int,
        age_group: Optional[Literal["anak", "dewasa"]] = None,
    ) -> str:
        parts = [req.keluhan_utama]
        if req.riwayat_singkat:
            parts.append(req.riwayat_singkat)
        if req.poli_tujuan:
            parts.append(req.poli_tujuan)

        if age_group == "anak":
            parts.append("anak remaja pediatri")
        elif age_group == "dewasa":
            parts.append("dewasa")

        v = req.vital_signs
        if v.suhu is not None and v.suhu >= 38.0:
            parts.append("demam infeksi")
        if (v.saturasi_o2 is not None and v.saturasi_o2 < 95) or (v.respirasi is not None and v.respirasi >= 22):
            parts.append("sesak napas hipoksia respirasi")
        if v.tekanan_darah_sistolik is not None and v.tekanan_darah_sistolik >= 160:
            parts.append("hipertensi tekanan darah tinggi krisis hipertensi")
        if (v.tekanan_darah_sistolik is not None and v.tekanan_darah_sistolik <= 95) or qsofa >= 2:
            parts.append("hipotensi syok sepsis")
        if v.nadi is not None and v.nadi >= 110:
            parts.append("takikardia")
        return " ".join(parts)

    def retrieve_guidelines(
        self,
        req: HyuraRequest,
        alerts: List[VitalAlert],
        qsofa: int,
        max_docs: int = 4,
        age_group: Optional[Literal["anak", "dewasa"]] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve relevant PPK, PNPK, and Clinical Pathway documents from the vector DB (age-aware)."""
        resolved_age = age_group or self.classify_age_group(req)
        query_text = self._build_clinical_query(req, alerts, qsofa, age_group=resolved_age)
        q_emb = embedding_manager.embed_single(query_text)

        raw_results = vector_db.search_regulations(
            query_embedding=q_emb,
            top_k=40,
            kategoris=HYURA_GUIDELINE_CATEGORIES,
            query_text=query_text,
        )

        # Group by regulation document (preserve highest relevance score per PPK/PNPK/CP)
        docs_by_key: Dict[str, Dict[str, Any]] = {}
        for r in raw_results:
            key = r.get("regulation_id") or r.get("nama_regulasi", "")
            if not key:
                continue
            existing = docs_by_key.get(key)
            if existing is None or r["relevance_score"] > existing["relevance_score"]:
                docs_by_key[key] = dict(r)

        # Apply age-group alignment scoring (Anak/Remaja <18 vs Dewasa >=18)
        candidates: List[Dict[str, Any]] = []
        for doc in docs_by_key.values():
            reg_id = doc.get("regulation_id", "")
            saved_card = clinical_card_store.get_card(reg_id) if reg_id else None
            if saved_card and saved_card.target_usia:
                target_age = saved_card.target_usia
            else:
                target_age = self.classify_guideline_target_age(
                    doc.get("nama_regulasi", ""), doc.get("content", "")
                )
            doc["target_usia"] = target_age
            doc["has_verified_card"] = bool(saved_card and saved_card.verified_by_rs)
            base_score = float(doc.get("relevance_score", 0.0))
            adjusted = base_score
            if resolved_age == "anak":
                if target_age == "anak":
                    adjusted = min(1.0, base_score + 0.22)
                elif target_age == "dewasa":
                    adjusted = max(0.0, base_score - 0.35)
            elif resolved_age == "dewasa":
                if target_age == "dewasa":
                    adjusted = min(1.0, base_score + 0.18)
                elif target_age == "umum":
                    adjusted = min(1.0, base_score + 0.06)
                elif target_age == "anak":
                    adjusted = max(0.0, base_score - 0.35)
            doc["raw_relevance_score"] = base_score
            doc["relevance_score"] = adjusted
            candidates.append(doc)

        ranked_docs = sorted(candidates, key=lambda x: x["relevance_score"], reverse=True)

        # Avoid recommending pediatric-only guidelines to adult patients (and vice versa) when compatible guidelines exist
        compatible = [
            d for d in ranked_docs
            if d["relevance_score"] >= 0.14
            and not (resolved_age == "dewasa" and d.get("target_usia") == "anak")
            and not (resolved_age == "anak" and d.get("target_usia") == "dewasa")
        ]
        if compatible:
            selected = compatible[:max_docs]
        else:
            selected = [d for d in ranked_docs if d["relevance_score"] >= 0.14][:max_docs]

        # Reassemble full text of each selected PPK/PNPK/CP so workup & therapy sections aren't lost
        for d in selected:
            full_text = vector_db.get_regulation_full_text(d.get("regulation_id", ""))
            if full_text and len(full_text) > len(d.get("content", "")):
                d["full_content"] = full_text
            else:
                d["full_content"] = d.get("content", "")

        return selected

    # ── Grounded PPK Parser & Section-Targeted PDF Extractor ──
    _EXPLICIT_ICD_RE = re.compile(
        r"(?:\bICD[\s\-]*10?\s*[:\-]?\s*|\()([A-Z]\d{2}(?:\.\d{1,2})?)(?:\s*[/,\)]|\b)",
        re.IGNORECASE,
    )
    _NOISE_PHRASES = (
        "daftar isi", "daftar pustaka", "halaman ", "tabel ", "gambar ", "sumber:",
        "kementerian kesehatan", "menteri kesehatan", "menimbang", "mengingat", "menetapkan",
        "keputusan menteri", "belum semua", "sarana dan prasarana", "seluruh fasilitas pelayanan kesehatan",
        "fasilitas pelayanan kesehatan memiliki", "latar belakang", "pendahuluan",
        "tujuan umum", "tujuan khusus", "ruang lingkup", "metodologi", "peringkat bukti",
        "derajat rekomendasi", "kata pengantar", "tim penyusun", "kontributor", "singkatan",
        "http://", "https://", "www.", "et al", "who.", "world health organization",
    )

    def _clean_diagnosis_title(self, nama_doc: str) -> str:
        dx_name = re.sub(r"^(?:PPK|PNPK|Clinical\s+Pathway|CP)\s*[:\-]?\s*", "", nama_doc, flags=re.IGNORECASE)
        dx_name = re.sub(r"\s*\(\s*[A-Z]\d{2}[^\)]*\)\s*", " ", dx_name)
        dx_name = re.sub(r"\s*[\-\–]\s*(?:RS|20\d{2}|ICD.*).*$", "", dx_name, flags=re.IGNORECASE).strip()
        return dx_name or nama_doc

    def _extract_icd10_safe(self, nama_doc: str, full_text: str) -> Optional[str]:
        """Extract ICD-10 only from title parentheses or explicit ICD-10 context (avoids figure/table codes)."""
        m = self._EXPLICIT_ICD_RE.search(nama_doc or "")
        if m:
            return m.group(1).upper()
        # Check explicit 'ICD-10' mentions anywhere in document
        m_icd = re.search(r"ICD[\s\-]*10?\s*[:\-]?\s*\(?([A-Z]\d{2}(?:\.\d{1,2})?)\)?", full_text or "", re.IGNORECASE)
        if m_icd:
            return m_icd.group(1).upper()
        # Check criteria header line in structured PPKs (e.g. "KRITERIA DIAGNOSIS & KELUHAN (A91):")
        m_crit = re.search(
            r"(?:KRITERIA\s+DIAGNOSIS|DIAGNOSIS\s+UTAMA)[^\n]{0,60}\(([A-Z]\d{2}(?:\.\d{1,2})?)",
            (full_text or "")[:2000],
            re.IGNORECASE,
        )
        if m_crit:
            return m_crit.group(1).upper()
        return None

    def _extract_bullets(self, text: str, header_patterns: List[str], max_items: int = 6) -> List[str]:
        """
        Strict start-of-line section bullet extractor for structured PPK/PNPK/CP templates.
        Requires the section header to sit on its own line AND lines beneath to be genuine bullets/items,
        preventing false matches inside narrative paragraphs of long Kemenkes PDFs.
        """
        for pat in header_patterns:
            m = re.search(
                rf"(?im)^\s*(?:{pat})\s*[:\-]?\s*$\n(.*?)(?:\n\s*(?:BAB\s+[IVX]+|KRITERIA|DIAGNOSIS|PEMERIKSAAN|TERAPI|TATALAKSANA|DOKUMENTASI|BUNDLE|PENILAIAN|Pasal\s+\d+)\b|\Z)",
                text,
                re.DOTALL,
            )
            if not m:
                continue
            block = m.group(1)
            bullet_items: List[str] = []
            for line in block.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if re.match(r"^(?:[\-\*\•]|\d+[\.\)]|[a-zA-Z][\.\)])\s+", stripped):
                    item = re.sub(r"^(?:[\-\*\•]|\d+[\.\)]|[a-zA-Z][\.\)])\s+", "", stripped).strip()
                    if len(item) >= 6 and not item.isupper():
                        bullet_items.append(item)
            if bullet_items:
                return bullet_items[:max_items]
        return []

    def _reconstruct_pdf_sentences(self, chunks: List[str]) -> List[str]:
        """Join PDF line-wraps into clean, complete Indonesian sentences and drop headers/tables/captions."""
        sentences: List[str] = []
        for raw in chunks:
            if not raw:
                continue
            lines = []
            short_line_count = 0
            total_nonempty = 0
            for ln in raw.splitlines():
                s = ln.strip()
                if not s:
                    continue
                total_nonempty += 1
                if len(s) < 28:
                    short_line_count += 1
                # Drop standalone PDF headers / page markers / figure & table captions
                if re.match(r"^(\[Halaman\s+\d+\]|BAB\s+[IVXLCDM]+|Bagian\s+\w+|Gambar\s+\d+|Tabel\s+\d+|Sumber\s*:|\d{1,3})$", s, re.IGNORECASE):
                    continue
                if s.lower().startswith(("sumber:", "gambar ", "tabel ", "catatan:", "modifikasi")):
                    continue
                lines.append(s)

            # Skip chunks that are mostly narrow table cells (e.g. >65% very short lines)
            if total_nonempty >= 8 and (short_line_count / total_nonempty) > 0.65:
                continue

            joined = re.sub(r"-\s+", "", " ".join(lines))
            joined = re.sub(r"\s+", " ", joined).strip()
            for sent in re.split(r"(?<=[\.\!\?])\s+", joined):
                s = sent.strip()
                # Must start with an uppercase letter (rules out broken mid-sentence chunks)
                if not s or not s[0].isupper():
                    continue
                if len(s) < 42 or len(s) > 280:
                    continue
                if not s.endswith((".", "!", "?")):
                    continue
                s_lower = s.lower()
                if any(bad in s_lower for bad in self._NOISE_PHRASES):
                    continue
                # Reject sentences with too many stray numbers/table metrics
                if len(re.findall(r"\b\d+\b", s)) > 10:
                    continue
                sentences.append(s)
        return sentences

    def _pick_section_sentences(
        self,
        chunks: List[str],
        positive_keywords: List[str],
        action_keywords: List[str],
        max_items: int = 4,
    ) -> List[str]:
        """Rank reconstructed clinical sentences from targeted PDF chunks by clinical actionability."""
        sentences = self._reconstruct_pdf_sentences(chunks)
        scored: List[Tuple[int, str]] = []
        seen = set()
        for s in sentences:
            s_lower = s.lower()
            pos_hits = sum(1 for kw in positive_keywords if kw in s_lower)
            act_hits = sum(1 for kw in action_keywords if kw in s_lower)
            if pos_hits >= 2 or (pos_hits >= 1 and act_hits >= 1):
                key = s_lower[:55]
                if key not in seen:
                    seen.add(key)
                    scored.append((pos_hits * 2 + act_hits * 3, s))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [s for _, s in scored[:max_items]]

    def extract_clinical_card(
        self,
        regulation_id: str,
        nama_regulasi: str,
        full_text: str = "",
    ) -> ClinicalCard:
        """
        Build a structured ClinicalCard from a PPK/PNPK/CP regulation.
        - Uses strict start-of-line bullet parsing for clean PPK templates.
        - Uses Section-Targeted RAG chunk search + PDF sentence reconstruction for long Kemenkes PDFs.
        """
        text = full_text or vector_db.get_regulation_full_text(regulation_id)
        dx_name = self._clean_diagnosis_title(nama_regulasi)
        icd_code = self._extract_icd10_safe(nama_regulasi, text)
        target_usia = self.classify_guideline_target_age(nama_regulasi, text)

        # 1. Try strict structured bullets first (instant & exact for formatted PPK/CP documents)
        workup = self._extract_bullets(
            text,
            [
                r"PEMERIKSAAN\s+LANJUTAN",
                r"PEMERIKSAAN\s+PENUNJANG(?:\s+WAJIB)?",
                r"PEMERIKSAAN\s+LABORATORIUM",
                r"2\.2\s+Pemeriksaan\s+Penunjang(?:\s+Wajib)?",
            ],
            max_items=6,
        )
        therapy = self._extract_bullets(
            text,
            [
                r"TERAPI\s*/?\s*TATALAKSANA",
                r"TATALAKSANA\s+AWAL",
                r"3\.1\s+Antibiotik(?:\s+Empiris)?",
                r"BUNDLE\s+SEPSIS",
                r"BAB\s+III\s*-\s*TERAPI",
            ],
            max_items=6,
        )
        bpjs_checks = self._extract_bullets(
            text,
            [
                r"DOKUMENTASI\s+(?:WAJIB|KLAIM\s+BPJS)",
                r"SYARAT\s+KLAIM\s+BPJS",
            ],
            max_items=5,
        )
        diff_mentions = self._extract_bullets(text, [r"DIAGNOSIS\s+BANDING"], max_items=4)

        # 2. Section-Targeted RAG fallback for long official PDFs (e.g. Kemenkes PNPK)
        if not workup and regulation_id:
            lab_query = (
                f"{dx_name} pemeriksaan laboratorium penunjang darah perifer lengkap hematokrit "
                "trombosit leukosit NS1 IgM IgG serologi radiologi foto toraks EKG troponin laktat kultur"
            )
            lab_chunks = [
                c["content"] for c in vector_db.search_within_regulation(regulation_id, lab_query, top_k=10)
            ]
            workup = self._pick_section_sentences(
                lab_chunks,
                positive_keywords=[
                    "pemeriksaan", "laboratorium", "darah", "hematokrit", "trombosit", "leukosit",
                    "ns1", "igm", "igg", "serologi", "antigen", "pcr", "foto toraks", "usg",
                    "ekg", "troponin", "laktat", "kultur", "agd", "sgot", "sgpt", "ureum", "kreatinin",
                ],
                action_keywords=[
                    "dilakukan", "diperiksa", "dianjurkan", "direkomendasikan", "serial",
                    "pemantauan", "wajib", "segera", "konfirmasi", "menilai", "mendeteksi",
                ],
                max_items=5,
            )

        if not therapy and regulation_id:
            tx_query = (
                f"{dx_name} tata laksana tatalaksana terapi cairan kristaloid ringer laktat NaCl "
                "ml/kgBB dosis parasetamol antipiretik antibiotik oksigen resusitasi rawat inap"
            )
            tx_chunks = [
                c["content"] for c in vector_db.search_within_regulation(regulation_id, tx_query, top_k=12)
            ]
            therapy = self._pick_section_sentences(
                tx_chunks,
                positive_keywords=[
                    "cairan", "kristaloid", "koloid", "ringer", "nacl", "parasetamol", "paracetamol",
                    "antipiretik", "antibiotik", "oksigen", "infus", "bolus", "resusitasi",
                    "ml/kg", "mg/kg", "dosis", "rawat inap", "antiemetik", "vasopressor", "aspirin",
                    "salbutamol", "nebulisasi", "insulin", "amlodipine", "captopril", "omeprazole",
                ],
                action_keywords=[
                    "diberikan", "pemberian", "tata laksana", "tatalaksana", "terapi", "dosis",
                    "hindari", "target", "pantau", "evaluasi", "segera", "indikasi", "dianjurkan",
                ],
                max_items=5,
            )

        if not bpjs_checks:
            bpjs_checks = [
                "Dokumentasikan anamnesis, TTV lengkap, usia/BB pasien, serta hasil pemeriksaan penunjang yang relevan.",
                "Cantumkan kode ICD-10 sesuai diagnosis akhir dan catat terapi/monitoring yang diberikan DPJP.",
            ]

        return ClinicalCard(
            regulation_id=regulation_id,
            nama_diagnosis=dx_name,
            kode_icd10=icd_code,
            target_usia=target_usia,
            diagnosis_banding=diff_mentions,
            pemeriksaan_lanjutan=workup or ["Belum terekstrak otomatis — lengkapi melalui editor Kartu Klinis di menu Upload Regulasi."],
            rekomendasi_terapi=therapy or ["Belum terekstrak otomatis — lengkapi melalui editor Kartu Klinis di menu Upload Regulasi."],
            checklist_klaim_bpjs=bpjs_checks,
            verified_by_rs=False,
        )

    def _build_grounded_recommendations(
        self, req: HyuraRequest, guidelines: List[Dict[str, Any]], alerts: List[VitalAlert]
    ) -> List[DiagnosisRecommendation]:
        recs: List[DiagnosisRecommendation] = []
        for idx, doc in enumerate(guidelines[:3]):
            reg_id = doc.get("regulation_id", "")
            full_text = doc.get("full_content") or doc.get("content", "")
            nama_doc = doc.get("nama_regulasi", "PPK/PNPK RS")

            # Priority 1: Use stored Clinical Card (verified RS card eliminates PDF parsing noise/hallucination)
            card = clinical_card_store.get_card(reg_id) if reg_id else None
            if card is None:
                # Priority 2: Section-Targeted RAG extraction from the regulation
                card = self.extract_clinical_card(reg_id, nama_doc, full_text)

            alert_summary = ", ".join(f"{a.parameter} ({a.nilai})" for a in alerts[:2])
            target_usia = card.target_usia or doc.get("target_usia", "umum")
            age_tag = (
                " [Panduan Anak/Remaja]" if target_usia == "anak"
                else (" [Panduan Dewasa]" if target_usia == "dewasa" else "")
            )
            verified_tag = " [Kartu Klinis Terverifikasi RS]" if card.verified_by_rs else ""
            alasan = (
                f"Relevan dengan keluhan '{req.keluhan_utama[:90]}'"
                + (f" dan temuan TTV: {alert_summary}" if alert_summary else "")
                + f" berdasarkan {nama_doc}{age_tag}{verified_tag} (skor kesesuaian {doc.get('relevance_score', 0):.0%})."
            )
            if card.diagnosis_banding and idx == 0:
                alasan += f" Pertimbangkan diagnosis banding sesuai panduan: {', '.join(card.diagnosis_banding[:3])}."

            recs.append(DiagnosisRecommendation(
                nama_diagnosis=card.nama_diagnosis,
                kode_icd10=card.kode_icd10,
                tipe="diagnosis_kerja" if idx == 0 else "diagnosis_banding",
                alasan_klinis=alasan,
                pemeriksaan_lanjutan=card.pemeriksaan_lanjutan,
                rekomendasi_terapi=card.rekomendasi_terapi,
                checklist_klaim_bpjs=card.checklist_klaim_bpjs,
                sumber_panduan=[f"{nama_doc} ({doc.get('kategori', '').upper()})"],
            ))
        return recs

    # ── LLM Synthesis (Strict Grounding on Retrieved PPK/PNPK/CP) ──
    def _build_hyura_prompt(
        self,
        req: HyuraRequest,
        ews: int,
        qsofa: int,
        triage: str,
        alerts: List[VitalAlert],
        guidelines: List[Dict[str, Any]],
    ) -> str:
        v = req.vital_signs
        vitals_text = (
            f"TD: {v.tekanan_darah_sistolik or '-'}/{v.tekanan_darah_diastolik or '-'} mmHg, "
            f"Nadi: {v.nadi or '-'} x/mnt, RR: {v.respirasi or '-'} x/mnt, "
            f"Suhu: {v.suhu or '-'} °C, SpO2: {v.saturasi_o2 or '-'}%, GCS: {v.gcs or 15}"
        )
        alerts_text = "\n".join(f"- [{a.severity.value.upper()}] {a.parameter} ({a.nilai}): {a.pesan}" for a in alerts) or "- TTV dalam batas relatif stabil"

        guideline_blocks = []
        for i, g in enumerate(guidelines[:2], 1):
            reg_id = g.get("regulation_id", "")
            saved_card = clinical_card_store.get_card(reg_id) if reg_id else None
            if saved_card and saved_card.verified_by_rs:
                content = (
                    f"Diagnosis: {saved_card.nama_diagnosis} ({saved_card.kode_icd10 or '-'})\n"
                    f"Target Usia: {saved_card.target_usia}\n"
                    f"Pemeriksaan Penunjang: {'; '.join(saved_card.pemeriksaan_lanjutan)}\n"
                    f"Terapi/Tatalaksana: {'; '.join(saved_card.rekomendasi_terapi)}\n"
                    f"Checklist BPJS: {'; '.join(saved_card.checklist_klaim_bpjs)}"
                )
            else:
                # Pull top relevant clinical chunks instead of page-1 cover text!
                top_chunks = vector_db.search_within_regulation(
                    reg_id,
                    f"{req.keluhan_utama} pemeriksaan penunjang laboratorium tatalaksana terapi dosis",
                    top_k=3,
                ) if reg_id else []
                if top_chunks:
                    content = "\n---\n".join(c["content"][:420] for c in top_chunks)
                else:
                    content = (g.get("content") or g.get("full_content", ""))[:1100]
            guideline_blocks.append(
                f"=== PANDUAN {i}: {g.get('nama_regulasi', '')} [{g.get('kategori', '').upper()}] ===\n{content}"
            )
        guides_str = "\n\n".join(guideline_blocks)

        return f"""Anda adalah HYURA, sistem Clinical Decision Support & Audit Realtime untuk {req.unit_layanan.value.upper()} Rumah Sakit Indonesia.

DATA PASIEN:
- Unit: {req.unit_layanan.value.upper()} {f'({req.poli_tujuan})' if req.poli_tujuan else ''}
- Usia/JK: {req.usia_tahun or '-'} tahun / {req.jenis_kelamin or '-'}
- Keluhan Utama: {req.keluhan_utama}
- Riwayat Singkat: {req.riwayat_singkat or '-'}
- Tanda Vital: {vitals_text}
- Skor EWS: {ews} | qSOFA: {qsofa}/3 | Triage: {triage.upper()}
- Alert TTV:
{alerts_text}

DATABASE PPK / PNPK / CLINICAL PATHWAY RS (GUNAKAN HANYA SUMBER INI):
{guides_str}

TUGAS:
Berikan rekomendasi klinis terstruktur dalam format JSON VALID SAJA (tanpa teks tambahan di luar JSON) dengan skema:
{{
  "ringkasan_klinis": "Ringkasan singkat kondisi pasien, urgensi TTV, dan fokus evaluasi awal (2-3 kalimat).",
  "rekomendasi_diagnosis": [
    {{
      "nama_diagnosis": "Nama diagnosis sesuai PPK/PNPK/CP",
      "kode_icd10": "Kode ICD-10 (contoh: J18.9) atau null",
      "tipe": "diagnosis_kerja atau diagnosis_banding",
      "alasan_klinis": "Alasan singkat berdasarkan keluhan & TTV pasien",
      "pemeriksaan_lanjutan": ["item 1 dari PPK/PNPK/CP", "item 2"],
      "rekomendasi_terapi": ["terapi 1 dari PPK/PNPK/CP", "terapi 2"],
      "checklist_klaim_bpjs": ["syarat dokumentasi klaim 1"],
      "sumber_panduan": ["Nama persis dokumen PPK/PNPK/CP yang dikutip"]
    }}
  ]
}}

ATURAN KETAT:
1. Berikan 1 "diagnosis_kerja" dan 1-2 "diagnosis_banding" yang PALING COCOK dengan keluhan & TTV pasien.
2. SETIAP pemeriksaan lanjutan dan terapi WAJIB berasal dari teks PANDUAN di atas. JANGAN mengarang obat/dosis yang tidak ada di PANDUAN.
3. Jawab HANYA dalam bahasa Indonesia dan HANYA output JSON valid."""

    def _parse_llm_json(
        self, raw: str, allowed_sources: List[str]
    ) -> Optional[Tuple[str, List[DiagnosisRecommendation]]]:
        if not raw or raw.startswith("[ERROR"):
            return None
        # Strip markdown fences if present
        cleaned = raw.strip()
        fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
        if fence:
            cleaned = fence.group(1)
        else:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end != -1 and end > start:
                cleaned = cleaned[start : end + 1]

        try:
            data = json.loads(cleaned)
        except Exception as e:
            logger.debug(f"Hyura LLM JSON parse failed: {e}")
            return None

        raw_recs = data.get("rekomendasi_diagnosis")
        if not isinstance(raw_recs, list) or not raw_recs:
            return None

        parsed_recs: List[DiagnosisRecommendation] = []
        for idx, item in enumerate(raw_recs[:4]):
            if not isinstance(item, dict) or not item.get("nama_diagnosis"):
                continue
            tipe = item.get("tipe", "diagnosis_kerja" if idx == 0 else "diagnosis_banding")
            if tipe not in ("diagnosis_kerja", "diagnosis_banding"):
                tipe = "diagnosis_kerja" if idx == 0 else "diagnosis_banding"
            sources = item.get("sumber_panduan") or []
            if isinstance(sources, str):
                sources = [sources]
            if not sources and allowed_sources:
                sources = [allowed_sources[0]]
            parsed_recs.append(DiagnosisRecommendation(
                nama_diagnosis=str(item["nama_diagnosis"]).strip(),
                kode_icd10=str(item["kode_icd10"]).strip() if item.get("kode_icd10") else None,
                tipe=tipe,
                alasan_klinis=str(item.get("alasan_klinis") or "Sesuai keluhan dan tanda vital pasien.").strip(),
                pemeriksaan_lanjutan=[str(x).strip() for x in (item.get("pemeriksaan_lanjutan") or []) if str(x).strip()][:6],
                rekomendasi_terapi=[str(x).strip() for x in (item.get("rekomendasi_terapi") or []) if str(x).strip()][:6],
                checklist_klaim_bpjs=[str(x).strip() for x in (item.get("checklist_klaim_bpjs") or []) if str(x).strip()][:5],
                sumber_panduan=[str(x).strip() for x in sources if str(x).strip()][:3],
            ))

        if not parsed_recs:
            return None
        ringkasan = str(data.get("ringkasan_klinis") or "").strip()
        return ringkasan, parsed_recs

    # ── Main Realtime Entry Point ─────────────────────────────
    async def analyze(self, req: HyuraRequest, created_by: Optional[str] = None) -> HyuraResponse:
        t0 = time.time()
        session_id = str(uuid.uuid4())

        # Tier 1: Instant Vital Signs & Triage Audit
        ews, qsofa, triage, alerts = self.evaluate_vitals(req.vital_signs)
        age_group = self.classify_age_group(req)

        # Tier 2: Strict PPK / PNPK / CP RAG Retrieval (Age-Aware)
        guidelines = self.retrieve_guidelines(req, alerts, qsofa, max_docs=4, age_group=age_group)
        sources_meta = [
            {
                "nama_regulasi": g.get("nama_regulasi", ""),
                "kategori": g.get("kategori", ""),
                "nomor_regulasi": g.get("nomor_regulasi", ""),
                "target_usia": g.get("target_usia", "umum"),
                "relevance_score": round(float(g.get("relevance_score", 0.0)), 3),
            }
            for g in guidelines
        ]

        used_llm = False
        ringkasan = ""
        recommendations: List[DiagnosisRecommendation] = []

        if not guidelines:
            ringkasan = (
                f"Audit TTV selesai (Triage {triage.upper()}, EWS {ews}, qSOFA {qsofa}/3). "
                "Belum ditemukan dokumen PPK/PNPK/Clinical Pathway yang sesuai di database RS. "
                "Silakan upload PPK/PNPK/CP RS pada menu Upload Regulasi atau muat Sample PPK terlebih dahulu."
            )
        else:
            # Build deterministic PPK-grounded baseline first (instant & guaranteed)
            baseline_recs = self._build_grounded_recommendations(req, guidelines, alerts)
            recommendations = baseline_recs
            allowed_sources = [f"{g.get('nama_regulasi', '')} ({g.get('kategori', '').upper()})" for g in guidelines]

            if req.use_llm:
                ollama_ok = await ollama_client.check_model_available()
                if ollama_ok:
                    prompt = self._build_hyura_prompt(req, ews, qsofa, triage, alerts, guidelines)
                    llm_raw = await ollama_client.generate(
                        prompt=prompt,
                        system=(
                            "Anda adalah Hyura, asisten Clinical Decision Support RS Indonesia. "
                            "Patuhi ketat PPK/PNPK/CP yang diberikan, jangan berhalusinasi, dan keluarkan JSON valid saja."
                        ),
                        max_tokens=550,
                        timeout=45,
                        json_mode=True,
                    )
                    parsed = self._parse_llm_json(llm_raw, allowed_sources)
                    if parsed:
                        ringkasan, llm_recs = parsed
                        recommendations = llm_recs
                        used_llm = True

            if not ringkasan:
                top_dx = recommendations[0].nama_diagnosis if recommendations else "-"
                age_desc = ""
                if age_group == "anak":
                    age_desc = f" [Anak/Remaja{f', {req.usia_tahun} thn' if req.usia_tahun is not None else ''}]"
                elif age_group == "dewasa":
                    age_desc = f" [Dewasa{f', {req.usia_tahun} thn' if req.usia_tahun is not None else ''}]"
                ringkasan = (
                    f"Pasien {req.unit_layanan.value.upper()}{age_desc} dengan keluhan '{req.keluhan_utama[:100]}'. "
                    f"Status Triage: {triage.upper()} (EWS {ews}, qSOFA {qsofa}/3, {len(alerts)} alert TTV). "
                    f"Rekomendasi utama berdasarkan database PPK/PNPK/CP RS: {top_dx}."
                )

        duration = round(time.time() - t0, 2)
        return HyuraResponse(
            session_id=session_id,
            unit_layanan=req.unit_layanan,
            poli_tujuan=req.poli_tujuan,
            no_rekam_medis=req.no_rekam_medis,
            no_kunjungan_ehos=req.no_kunjungan_ehos,
            nama_pasien=req.nama_pasien,
            usia_tahun=req.usia_tahun,
            kelompok_usia=age_group,
            jenis_kelamin=req.jenis_kelamin,
            keluhan_utama=req.keluhan_utama,
            riwayat_singkat=req.riwayat_singkat,
            vital_signs=req.vital_signs,
            ews_score=ews,
            qsofa_score=qsofa,
            triage_level=triage,
            vital_alerts=alerts,
            rekomendasi_diagnosis=recommendations,
            ringkasan_klinis=ringkasan,
            sumber_ppk_pnpk_cp=sources_meta,
            used_llm=used_llm,
            duration_seconds=duration,
            status_case_manager="eskalasi_casemix" if triage == "merah" else "baru",
            created_by=created_by,
        )


hyura_engine = HyuraEngine()
