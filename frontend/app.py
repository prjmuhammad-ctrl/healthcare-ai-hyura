"""
RUMAH SAKIT PUSURA CANDI AI OS - Streamlit Frontend
Full-featured dashboard for medical audit, chat, and regulation search
"""

import base64
import json
import os
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
import streamlit as st

# ── Config ────────────────────────────────────────────────────
API_BASE = os.environ.get("API_BASE") or f"http://localhost:{os.environ.get('BACKEND_PORT', '8000')}"
_HYURA_LOGO_PATH = Path(__file__).resolve().parent.parent / "backend" / "static" / "hyura-logo.png"


@st.cache_data
def get_hyura_logo_data_uri() -> str:
    if _HYURA_LOGO_PATH.exists():
        b64 = base64.b64encode(_HYURA_LOGO_PATH.read_bytes()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    return ""


HYURA_LOGO_URI = get_hyura_logo_data_uri()

st.set_page_config(
    page_title="RUMAH SAKIT PUSURA CANDI AI OS · HYURA",
    page_icon=str(_HYURA_LOGO_PATH) if _HYURA_LOGO_PATH.exists() else "🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ────────────────────────────────────────────────
st.markdown("""
<style>
/* Main colors */
:root {
    --primary: #1B6CA8;
    --success: #1E8F4E;
    --warning: #C47A1E;
    --danger: #B83232;
    --bg-card: #F8FAFC;
}
.main-header {
    background: linear-gradient(135deg, #1B6CA8, #0F4C75);
    color: white;
    padding: 1.5rem 2rem;
    border-radius: 12px;
    margin-bottom: 1.5rem;
}
.main-header h1 { margin: 0; font-size: 1.8rem; }
.main-header p { margin: 0.3rem 0 0; opacity: 0.85; font-size: 0.95rem; }

.metric-card {
    background: white;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 1.2rem;
    text-align: center;
}
.metric-card .value { font-size: 2rem; font-weight: 700; color: #1B6CA8; }
.metric-card .label { color: #64748B; font-size: 0.85rem; margin-top: 4px; }

.risk-high { background: #FEF2F2; border-left: 4px solid #EF4444; padding: 10px 14px; border-radius: 6px; margin: 6px 0; }
.risk-medium { background: #FFFBEB; border-left: 4px solid #F59E0B; padding: 10px 14px; border-radius: 6px; margin: 6px 0; }
.risk-low { background: #F0FDF4; border-left: 4px solid #22C55E; padding: 10px 14px; border-radius: 6px; margin: 6px 0; }

.finding-card { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; margin: 8px 0; }
.regulation-card { background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 8px; padding: 12px; margin: 8px 0; }

.badge-high { background: #FEE2E2; color: #991B1B; padding: 2px 8px; border-radius: 12px; font-size: 0.75rem; font-weight: 600; }
.badge-medium { background: #FEF3C7; color: #92400E; padding: 2px 8px; border-radius: 12px; font-size: 0.75rem; font-weight: 600; }
.badge-low { background: #D1FAE5; color: #065F46; padding: 2px 8px; border-radius: 12px; font-size: 0.75rem; font-weight: 600; }

.stButton>button[kind=primary] {
    background: #1B6CA8;
    border: none;
    border-radius: 8px;
    font-weight: 500;
}
</style>
""", unsafe_allow_html=True)


# ── Session State ─────────────────────────────────────────────
if "token" not in st.session_state:
    st.session_state.token = None
if "user" not in st.session_state:
    st.session_state.user = None
if "conversation_id" not in st.session_state:
    st.session_state.conversation_id = None
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []
if "current_document_id" not in st.session_state:
    st.session_state.current_document_id = None
if "current_audit" not in st.session_state:
    st.session_state.current_audit = None
if "current_hyura" not in st.session_state:
    st.session_state.current_hyura = None
if "hyura_preset" not in st.session_state:
    st.session_state.hyura_preset = {}
if "last_upload_reg_result" not in st.session_state:
    st.session_state.last_upload_reg_result = None
if "last_sample_reg_result" not in st.session_state:
    st.session_state.last_sample_reg_result = None
if "active_card_reg_id" not in st.session_state:
    st.session_state.active_card_reg_id = None
if "active_card_draft" not in st.session_state:
    st.session_state.active_card_draft = None


# ── API Helpers ───────────────────────────────────────────────
_http = requests.Session()
if "localhost" in API_BASE or "127.0.0.1" in API_BASE:
    _http.trust_env = False


def api_headers():
    h = {"Content-Type": "application/json"}
    if st.session_state.token:
        h["Authorization"] = f"Bearer {st.session_state.token}"
    return h


def api_get(path: str) -> Optional[dict]:
    try:
        r = _http.get(f"{API_BASE}{path}", headers=api_headers(), timeout=30)
        if r.status_code == 200:
            return r.json()
        return None
    except Exception as e:
        st.error(f"API Error: {e}")
        return None


def api_post(path: str, data: dict = None, files=None, timeout=120) -> Optional[dict]:
    try:
        headers = {}
        if st.session_state.token:
            headers["Authorization"] = f"Bearer {st.session_state.token}"
        if files:
            r = _http.post(f"{API_BASE}{path}", headers=headers, data=data, files=files, timeout=timeout)
        else:
            headers["Content-Type"] = "application/json"
            r = _http.post(f"{API_BASE}{path}", headers=headers, json=data, timeout=timeout)
        if r.status_code in [200, 201]:
            return r.json()
        st.error(f"API Error {r.status_code}: {r.text[:200]}")
        return None
    except requests.exceptions.ConnectionError:
        st.error(f"❌ Tidak dapat terhubung ke server ({API_BASE}). Pastikan backend berjalan.")
        return None
    except Exception as e:
        st.error(f"API Error: {e}")
        return None


def api_patch(path: str, data: dict, timeout=30) -> Optional[dict]:
    try:
        headers = {"Content-Type": "application/json"}
        if st.session_state.token:
            headers["Authorization"] = f"Bearer {st.session_state.token}"
        r = _http.patch(f"{API_BASE}{path}", headers=headers, json=data, timeout=timeout)
        if r.status_code in [200, 201]:
            return r.json()
        st.error(f"API Error {r.status_code}: {r.text[:200]}")
        return None
    except requests.exceptions.ConnectionError:
        st.error(f"❌ Tidak dapat terhubung ke server ({API_BASE}). Pastikan backend berjalan.")
        return None
    except Exception as e:
        st.error(f"API Error: {e}")
        return None


def api_put(path: str, data: dict, timeout=30) -> Optional[dict]:
    try:
        headers = {"Content-Type": "application/json"}
        if st.session_state.token:
            headers["Authorization"] = f"Bearer {st.session_state.token}"
        r = _http.put(f"{API_BASE}{path}", headers=headers, json=data, timeout=timeout)
        if r.status_code in [200, 201]:
            return r.json()
        st.error(f"API Error {r.status_code}: {r.text[:200]}")
        return None
    except requests.exceptions.ConnectionError:
        st.error(f"❌ Tidak dapat terhubung ke server ({API_BASE}). Pastikan backend berjalan.")
        return None
    except Exception as e:
        st.error(f"API Error: {e}")
        return None


def api_delete(path: str, timeout=30) -> Optional[dict]:
    try:
        headers = {}
        if st.session_state.token:
            headers["Authorization"] = f"Bearer {st.session_state.token}"
        r = _http.delete(f"{API_BASE}{path}", headers=headers, timeout=timeout)
        if r.status_code in [200, 201]:
            return r.json()
        st.error(f"API Error {r.status_code}: {r.text[:200]}")
        return None
    except requests.exceptions.ConnectionError:
        st.error(f"❌ Tidak dapat terhubung ke server ({API_BASE}). Pastikan backend berjalan.")
        return None
    except Exception as e:
        st.error(f"API Error: {e}")
        return None


def risk_badge(level: str) -> str:
    level = (level or "").lower()
    if level == "high":
        return '<span class="badge-high">⚠️ TINGGI</span>'
    elif level == "medium":
        return '<span class="badge-medium">⚡ SEDANG</span>'
    return '<span class="badge-low">✅ RENDAH</span>'


def risk_color_class(level: str) -> str:
    level = (level or "").lower()
    if level == "high":
        return "risk-high"
    elif level == "medium":
        return "risk-medium"
    return "risk-low"


# ── Login Page ────────────────────────────────────────────────
def render_login():
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        logo_html = (
            f'<img src="{HYURA_LOGO_URI}" alt="Hyura" style="width:110px;height:110px;border-radius:50%;'
            'object-fit:cover;border:3px solid #1B6CA8;box-shadow:0 8px 24px rgba(27,108,168,0.28);background:#e0f2fe" />'
            if HYURA_LOGO_URI else '<div style="font-size:3rem">🏥</div>'
        )
        st.markdown(f"""
        <div style="text-align:center; padding: 1.5rem 0 1rem">
            {logo_html}
            <h1 style="color:#1B6CA8; margin:0.6rem 0 0.2rem">HYURA · PUSCAN AI OS</h1>
            <p style="color:#64748B">AI Verifikator Internal &amp; Realtime Clinical Audit — RS Pusura Candi</p>
        </div>
        """, unsafe_allow_html=True)

        with st.form("login_form"):
            username = st.text_input("Username", placeholder="admin / verifikator / casemix")
            password = st.text_input("Password", type="password", placeholder="Masukkan password")
            submit = st.form_submit_button("🔐 Masuk", use_container_width=True, type="primary")

        if submit:
            try:
                r = _http.post(
                    f"{API_BASE}/auth/login",
                    data={"username": username, "password": password},
                    timeout=10,
                )
                if r.status_code == 200:
                    data = r.json()
                    st.session_state.token = data["access_token"]
                    st.session_state.user = data["user"]
                    st.rerun()
                else:
                    st.error("Username atau password salah")
            except requests.exceptions.ConnectionError:
                st.error("❌ Server belum berjalan. Jalankan: `python run.py` terlebih dahulu.")

        st.markdown("---")
        st.markdown("""
        **Demo credentials:**
        - `admin` / `admin123` - Administrator
        - `dokter` / `dokter123` - Dokter IGD / Poli
        - `casemanager` / `cm123` - Tim Case Manager (MPP)
        - `verifikator` / `verif123` - Verifikator BPJS
        - `casemix` / `casemix123` - Tim Casemix
        """)


# ── Sidebar ───────────────────────────────────────────────────
def render_sidebar():
    with st.sidebar:
        user = st.session_state.user or {}
        sb_logo = (
            f'<img src="{HYURA_LOGO_URI}" alt="Hyura" style="width:42px;height:42px;border-radius:50%;'
            'object-fit:cover;border:2px solid #1B6CA8;background:#fff;flex-shrink:0" />'
            if HYURA_LOGO_URI else ""
        )
        st.markdown(f"""
        <div style="background:#EFF6FF;border-radius:10px;padding:12px;margin-bottom:1rem;display:flex;align-items:center;gap:10px">
            {sb_logo}
            <div>
                <div style="font-weight:600;color:#1E40AF">👤 {user.get('full_name','User')}</div>
                <div style="font-size:0.8rem;color:#3B82F6;margin-top:2px">{user.get('role','').upper()}</div>
            </div>
        </div>
        """, unsafe_allow_html=True)

        page = st.radio(
            "Navigasi",
            ["🏠 Dashboard", "⚡ Hyura (IGD & Poli)", "📋 Audit Resume Medis",
             "🔍 Pencarian Regulasi", "💬 Chat AI", "📁 Upload Regulasi", "📊 Riwayat Audit"],
            label_visibility="collapsed",
        )

        st.markdown("---")

        # Quick health check
        health = api_get("/health")
        if health:
            svc = health.get("services", {})
            st.markdown("**Status Sistem**")
            st.markdown(f"{'🟢' if svc.get('ollama') else '🔴'} Ollama LLM ({health['services'].get('ollama_model','?').split(':')[0]})")
            st.markdown(f"🟢 Vector DB ({svc.get('vector_db','?')})")
            st.markdown(f"🟢 Regulasi: **{svc.get('regulations_indexed', 0)}** chunk")
        else:
            st.markdown("🔴 Server offline")

        st.markdown("---")
        if st.button("🚪 Logout", use_container_width=True):
            st.session_state.token = None
            st.session_state.user = None
            st.rerun()

        return page


# ── Dashboard ─────────────────────────────────────────────────
def render_dashboard():
    st.markdown("""
    <div class="main-header">
        <h1>🏥 RUMAH SAKIT PUSURA AI OS</h1>
        <p>AI Verifikator Internal · Casemix Assistant · Audit Resume Medis · Regulatory Search Engine</p>
    </div>
    """, unsafe_allow_html=True)

    info = api_get("/system/info") or {}
    health = api_get("/health") or {}
    svc = health.get("services", {})

    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        st.markdown(f"""<div class="metric-card">
            <div class="value">{info.get('regulations_indexed', 0)}</div>
            <div class="label">PPK / Regulasi Terindeks</div></div>""", unsafe_allow_html=True)
    with col2:
        st.markdown(f"""<div class="metric-card">
            <div class="value">{info.get('hyura_sessions', 0)}</div>
            <div class="label">Sesi Hyura (IGD/Poli)</div></div>""", unsafe_allow_html=True)
    with col3:
        st.markdown(f"""<div class="metric-card">
            <div class="value">{info.get('documents_uploaded', 0)}</div>
            <div class="label">Dokumen Diupload</div></div>""", unsafe_allow_html=True)
    with col4:
        st.markdown(f"""<div class="metric-card">
            <div class="value">{info.get('audits_completed', 0)}</div>
            <div class="label">Audit Resume Selesai</div></div>""", unsafe_allow_html=True)
    with col5:
        model_ok = "🟢" if svc.get("ollama") else "🔴"
        st.markdown(f"""<div class="metric-card">
            <div class="value" style="font-size:1.5rem">{model_ok}</div>
            <div class="label">LLM {info.get('llm_model','?')}</div></div>""", unsafe_allow_html=True)

    st.markdown("---")
    col_left, col_right = st.columns(2)

    with col_left:
        st.subheader("🚀 Quick Start")
        st.info("""
        **Langkah penggunaan sistem:**
        1. **Upload Regulasi** → Indeks PMK/SOP/Panduan BPJS ke knowledge base
        2. **Audit Resume Medis** → Upload berkas pasien → Jalankan audit otomatis
        3. **Chat AI** → Tanya tentang regulasi atau kasus klinis
        4. **Pencarian Regulasi** → Semantic search di seluruh knowledge base
        """)

        if not svc.get("ollama"):
            st.error("""
            ⚠️ **Ollama belum berjalan!**

            Jalankan perintah berikut:
            ```bash
            ollama serve
            ollama pull qwen2.5:7b
            ```
            """)

        if svc.get("regulations_indexed", 0) == 0:
            st.warning("📚 Knowledge base regulasi masih kosong.")
            if st.button("📥 Load Sample Regulasi (untuk testing)", type="primary"):
                with st.spinner("Mengindeks sample regulasi..."):
                    result = api_post("/regulation/ingest-sample", {})
                if result:
                    st.success(f"✅ {len(result.get('results',[]))} regulasi berhasil diindeks!")
                    st.rerun()

    with col_right:
        st.subheader("📋 Kemampuan Sistem")
        capabilities = [
            ("⚡", "Hyura Realtime Audit IGD & Poli (Keluhan + TTV → Diagnosis, Lab, Terapi)"),
            ("🤝", "Bridge SIMRS E-hos ↔ Case Manager ↔ Tim Casemix"),
            ("🔍", "Semantic Search PPK, PNPK, Clinical Pathway, PMK/KMK/BPJS"),
            ("🩺", "Audit Evidence Klinis Resume Medis Otomatis"),
            ("📊", "Scoring Risiko Klaim BPJS (Pending & Dispute)"),
            ("⚠️", "Deteksi Missing Documentation & Red Flags TTV (EWS/qSOFA)"),
            ("💊", "Validasi Antibiotik & Terapi Berbasis PPK RS"),
            ("🤖", "AI Chat Medis 100% On-Premise"),
        ]
        for icon, cap in capabilities:
            st.markdown(f"**{icon}** {cap}")


# ── Hyura Realtime Audit (IGD & Poli + Case Manager / E-hos) ──
def _render_hyura_result(res: dict):
    triage = (res.get("triage_level") or "hijau").lower()
    triage_cfg = {
        "merah": ("#FEF2F2", "#DC2626", "🔴 TRIAGE MERAH — PRIORITAS KRITIS / SEGERA"),
        "kuning": ("#FFFBEB", "#D97706", "🟡 TRIAGE KUNING — PERLU EVALUASI SEGERA"),
        "hijau": ("#F0FDF4", "#16A34A", "🟢 TRIAGE HIJAU — STABIL / NON-EMERGENSI"),
    }
    bg, border, label = triage_cfg.get(triage, triage_cfg["hijau"])

    st.markdown(f"""
    <div style="background:{bg};border:2px solid {border};border-radius:12px;padding:1rem 1.4rem;margin:0.8rem 0">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap">
            <h3 style="margin:0;color:{border}">{label}</h3>
            <span style="font-size:0.85rem;color:#475569">
                Unit: <strong>{(res.get('unit_layanan') or '').upper()}</strong>
                {f" ({res.get('poli_tujuan')})" if res.get('poli_tujuan') else ""}
                | Durasi: {res.get('duration_seconds', 0):.2f}s
                | Mode: {'🤖 AI + PPK' if res.get('used_llm') else '⚡ PPK Rules'}
            </span>
        </div>
        <p style="margin:0.5rem 0 0;color:#1F2937">{res.get('ringkasan_klinis', '')}</p>
    </div>
    """, unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Skor EWS", res.get("ews_score", 0))
    c2.metric("Skor qSOFA", f"{res.get('qsofa_score', 0)} / 3")
    c3.metric("Alert TTV", len(res.get("vital_alerts", [])))
    c4.metric("Panduan Cocok", len(res.get("sumber_ppk_pnpk_cp", [])))

    # Vital Alerts
    alerts = res.get("vital_alerts", [])
    if alerts:
        st.subheader("🚨 Audit Tanda-Tanda Vital (TTV)")
        for a in alerts:
            sev = (a.get("severity") or "low").lower()
            st.markdown(f"""
            <div class="{risk_color_class(sev)}">
                <div style="display:flex;justify-content:space-between;align-items:center">
                    <strong>{a.get('parameter', '')}: {a.get('nilai', '')}</strong>
                    {risk_badge(sev)}
                </div>
                <div style="margin-top:4px;font-size:0.9rem">{a.get('pesan', '')}</div>
            </div>
            """, unsafe_allow_html=True)
    else:
        st.success("✅ Semua parameter Tanda-Tanda Vital yang diinput berada dalam batas stabil.")

    st.markdown("---")

    # Diagnosis & Differential Recommendations
    recs = res.get("rekomendasi_diagnosis", [])
    st.subheader(f"🩺 Rekomendasi Diagnosis, Pemeriksaan Lanjutan & Terapi ({len(recs)})")
    if not recs:
        st.warning(
            "Belum ada rekomendasi berbasis PPK/PNPK/CP karena database panduan masih kosong atau belum ada yang sesuai. "
            "Upload PPK/PNPK/CP RS di menu **Upload Regulasi** atau klik **Load Sample PPK & Regulasi** di bawah."
        )
    else:
        for i, dx in enumerate(recs, 1):
            is_primary = dx.get("tipe") == "diagnosis_kerja"
            tag = "🎯 DIAGNOSIS KERJA" if is_primary else "🔀 DIAGNOSIS BANDING"
            tag_bg = "#DBEAFE" if is_primary else "#F3E8FF"
            tag_color = "#1E40AF" if is_primary else "#6B21A8"
            icd = dx.get("kode_icd10") or "-"

            with st.container():
                st.markdown(f"""
                <div class="finding-card" style="border-left:4px solid {'#1B6CA8' if is_primary else '#7C3AED'}">
                    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
                        <span style="font-size:1.05rem;font-weight:700;color:#0F172A">
                            {i}. {dx.get('nama_diagnosis', '')}
                            <code style="background:#E2E8F0;padding:2px 6px;border-radius:4px;margin-left:6px">{icd}</code>
                        </span>
                        <span style="background:{tag_bg};color:{tag_color};padding:3px 10px;border-radius:12px;font-size:0.75rem;font-weight:700">{tag}</span>
                    </div>
                    <div style="margin-top:6px;font-size:0.9rem;color:#334155">{dx.get('alasan_klinis', '')}</div>
                </div>
                """, unsafe_allow_html=True)

                col_a, col_b, col_c = st.columns(3)
                with col_a:
                    st.markdown("**🔬 Pemeriksaan Lanjutan**")
                    for item in dx.get("pemeriksaan_lanjutan", []):
                        st.markdown(f"- {item}")
                with col_b:
                    st.markdown("**💊 Rekomendasi Terapi**")
                    for item in dx.get("rekomendasi_terapi", []):
                        st.markdown(f"- {item}")
                with col_c:
                    st.markdown("**📋 Checklist Klaim BPJS**")
                    for item in dx.get("checklist_klaim_bpjs", []):
                        st.markdown(f"- {item}")

                sumber = dx.get("sumber_panduan", [])
                if sumber:
                    st.caption(f"📖 Sumber Panduan RS: {', '.join(sumber)}")
                st.markdown("")

    # Sources & Disclaimer
    sources = res.get("sumber_ppk_pnpk_cp", [])
    if sources:
        with st.expander(f"📚 Database PPK / PNPK / CP Rujukan ({len(sources)})", expanded=False):
            for s in sources:
                nomor_txt = f", {s.get('nomor_regulasi')}" if s.get("nomor_regulasi") else ""
                st.markdown(
                    f"- **{s.get('nama_regulasi', '')}** (`{s.get('kategori', '').upper()}`{nomor_txt}) "
                    f"— Relevansi: `{s.get('relevance_score', 0):.0%}`"
                )

    st.info(f"ℹ️ **Disclaimer Klinis:** {res.get('disclaimer', '')}")


def render_hyura():
    hyura_avatar = (
        f'<img src="{HYURA_LOGO_URI}" alt="Hyura" style="width:68px;height:68px;border-radius:50%;'
        'object-fit:cover;border:3px solid rgba(255,255,255,0.9);box-shadow:0 6px 18px rgba(0,0,0,0.25);background:#e0f2fe;flex-shrink:0" />'
        if HYURA_LOGO_URI else ""
    )
    st.markdown(f"""
    <div class="main-header" style="display:flex;align-items:center;gap:16px">
        {hyura_avatar}
        <div>
            <h1>HYURA — Realtime Clinical Audit (IGD &amp; Poli)</h1>
            <p>Penghubung SIMRS EHOS · Dokter IGD/Poli · Case Manager (MPP) · Tim Casemix — Berbasis Database PPK, PNPK, &amp; Clinical Pathway RS</p>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # Check if PPK/PNPK/CP database has entries
    health = api_get("/health") or {}
    reg_total = health.get("services", {}).get("regulations_indexed", 0)
    if reg_total == 0:
        col_w1, col_w2 = st.columns([3, 1])
        with col_w1:
            st.warning("📚 Database PPK / PNPK / CP masih kosong. Muat sample PPK RS atau upload dokumen PPK terlebih dahulu agar Hyura dapat memberi rekomendasi.")
        with col_w2:
            if st.button("📥 Load Sample PPK & CP", type="primary", use_container_width=True):
                with st.spinner("Mengindeks sample PPK, PNPK, & CP RS..."):
                    r = api_post("/regulation/ingest-sample", {})
                if r:
                    st.success(f"✅ {len(r.get('results', []))} panduan berhasil diindeks!")
                    st.rerun()

    tab_realtime, tab_monitor, tab_ehos = st.tabs([
        "⚡ Realtime Audit IGD & Poli",
        "🤝 Monitoring Case Manager & Casemix",
        "🔌 Integrasi API SIMRS E-hos",
    ])

    # ── Tab 1: Realtime Audit Form ────────────────────────────
    with tab_realtime:
        st.markdown("**Contoh Cepat Kasus (1-Klik untuk Simulasi):**")
        p1, p2, p3, p4 = st.columns(4)
        if p1.button("🚨 IGD: Sesak + Demam", use_container_width=True):
            st.session_state.hyura_preset = {
                "unit": "igd", "poli": "IGD", "rm": "RM-2026-00412", "ehos": "EHOS-IGD-8812",
                "nama": "Tn. Agus Wijaya", "usia": 62, "jk": "Laki-laki",
                "keluhan": "Sesak napas memberat sejak 2 hari, batuk berdahak kuning kehijauan, demam tinggi menggigil, lemas",
                "riwayat": "Riwayat DM tipe 2, tampak gelisah",
                "sbp": 88, "dbp": 54, "hr": 124, "rr": 28, "suhu": 39.2, "spo2": 89.0, "gcs": 14, "nyeri": 3,
            }
            st.rerun()
        if p2.button("❤️ IGD: Nyeri Dada", use_container_width=True):
            st.session_state.hyura_preset = {
                "unit": "igd", "poli": "IGD", "rm": "RM-2026-00509", "ehos": "EHOS-IGD-8845",
                "nama": "Tn. Hendra Kusuma", "usia": 58, "jk": "Laki-laki",
                "keluhan": "Nyeri dada kiri seperti ditekan benda berat sejak 1 jam lalu, menjalar ke lengan kiri dan rahang, keringat dingin, mual",
                "riwayat": "Riwayat hipertensi dan perokok aktif",
                "sbp": 165, "dbp": 98, "hr": 108, "rr": 23, "suhu": 36.8, "spo2": 95.0, "gcs": 15, "nyeri": 8,
            }
            st.rerun()
        if p3.button("🩺 Poli: Demam 4 Hari", use_container_width=True):
            st.session_state.hyura_preset = {
                "unit": "poli", "poli": "Poli Penyakit Dalam", "rm": "RM-2026-00615", "ehos": "EHOS-RJ-4410",
                "nama": "Nn. Siti Rahmawati", "usia": 27, "jk": "Perempuan",
                "keluhan": "Demam tinggi mendadak sejak 4 hari lalu, nyeri kepala, nyeri belakang mata, mual muntah, nyeri ulu hati dan muncul bintik merah di lengan",
                "riwayat": "Minum paracetamol demam turun sementara lalu naik lagi",
                "sbp": 102, "dbp": 70, "hr": 106, "rr": 20, "suhu": 38.8, "spo2": 98.0, "gcs": 15, "nyeri": 4,
            }
            st.rerun()
        if p4.button("🩸 Poli: Tensi 190/110", use_container_width=True):
            st.session_state.hyura_preset = {
                "unit": "poli", "poli": "Poli Penyakit Dalam", "rm": "RM-2026-00701", "ehos": "EHOS-RJ-4502",
                "nama": "Ny. Sri Mulyani", "usia": 64, "jk": "Perempuan",
                "keluhan": "Sakit kepala hebat di tengkuk, pusing berputar, pandangan agak kabur sejak pagi",
                "riwayat": "Hipertensi lama, tidak minum obat amlodipine selama 2 minggu",
                "sbp": 190, "dbp": 115, "hr": 96, "rr": 20, "suhu": 36.7, "spo2": 98.0, "gcs": 15, "nyeri": 6,
            }
            st.rerun()

        preset = st.session_state.hyura_preset or {}

        with st.form("hyura_form"):
            st.subheader("1️⃣ Identitas Kunjungan (Sinkron E-hos)")
            c_u1, c_u2, c_u3, c_u4 = st.columns(4)
            unit_layanan = c_u1.selectbox(
                "Unit Layanan*",
                ["igd", "poli"],
                index=0 if preset.get("unit", "igd") == "igd" else 1,
                format_func=lambda x: "🚨 IGD" if x == "igd" else "🏥 Rawat Jalan (Poli)",
            )
            poli_tujuan = c_u2.text_input("Poli / Ruangan", value=preset.get("poli", "IGD" if unit_layanan == "igd" else "Poli Umum"))
            no_rm = c_u3.text_input("No. Rekam Medis", value=preset.get("rm", ""), placeholder="RM-2026-xxxxx")
            no_ehos = c_u4.text_input("No. Kunjungan E-hos", value=preset.get("ehos", ""), placeholder="EHOS-xxxx")

            c_p1, c_p2, c_p3 = st.columns([2, 1, 1])
            nama_pasien = c_p1.text_input("Nama Pasien (opsional)", value=preset.get("nama", ""), placeholder="Nama pasien")
            usia_tahun = c_p2.number_input("Usia (tahun)", min_value=0, max_value=120, value=int(preset.get("usia", 45)))
            jk_opts = ["Laki-laki", "Perempuan"]
            jenis_kelamin = c_p3.selectbox("Jenis Kelamin", jk_opts, index=0 if preset.get("jk", "Laki-laki") == "Laki-laki" else 1)

            st.subheader("2️⃣ Keluhan & Anamnesis Singkat")
            keluhan_utama = st.text_area(
                "Keluhan Utama*",
                value=preset.get("keluhan", ""),
                placeholder="Contoh: Sesak napas sejak 2 hari, batuk berdahak, demam tinggi...",
                height=85,
            )
            riwayat_singkat = st.text_input(
                "Riwayat Penyakit / Obat (opsional)",
                value=preset.get("riwayat", ""),
                placeholder="Contoh: Riwayat DM, hipertensi, asma, alergi obat...",
            )

            st.subheader("3️⃣ Tanda-Tanda Vital (TTV)")
            v1, v2, v3, v4 = st.columns(4)
            sbp = v1.number_input("TD Sistolik (mmHg)", min_value=40, max_value=280, value=int(preset.get("sbp", 120)))
            dbp = v2.number_input("TD Diastolik (mmHg)", min_value=20, max_value=180, value=int(preset.get("dbp", 80)))
            hr = v3.number_input("Nadi (x/menit)", min_value=20, max_value=240, value=int(preset.get("hr", 84)))
            rr = v4.number_input("Pernafasan / RR (x/menit)", min_value=6, max_value=60, value=int(preset.get("rr", 18)))

            v5, v6, v7, v8 = st.columns(4)
            suhu = v5.number_input("Suhu (°C)", min_value=32.0, max_value=43.0, value=float(preset.get("suhu", 36.8)), step=0.1, format="%.1f")
            spo2 = v6.number_input("Saturasi O2 / SpO2 (%)", min_value=50.0, max_value=100.0, value=float(preset.get("spo2", 98.0)), step=1.0, format="%.0f")
            gcs = v7.number_input("GCS (3–15)", min_value=3, max_value=15, value=int(preset.get("gcs", 15)))
            nyeri = v8.number_input("Skala Nyeri (0–10)", min_value=0, max_value=10, value=int(preset.get("nyeri", 0)))

            use_llm = st.checkbox(
                "🤖 Tambah Sintesis AI Ollama (lebih naratif, ±15–35 detik di CPU; matikan untuk Mode Realtime Instan < 0,2 detik berbasis PPK RS)",
                value=False,
            )
            submit_hyura = st.form_submit_button("⚡ Jalankan Realtime Audit Hyura", type="primary", use_container_width=True)

        if submit_hyura:
            if not keluhan_utama or len(keluhan_utama.strip()) < 3:
                st.error("Keluhan utama wajib diisi (minimal 3 karakter).")
            else:
                payload = {
                    "unit_layanan": unit_layanan,
                    "poli_tujuan": poli_tujuan or None,
                    "no_rekam_medis": no_rm or None,
                    "no_kunjungan_ehos": no_ehos or None,
                    "nama_pasien": nama_pasien or None,
                    "usia_tahun": int(usia_tahun),
                    "jenis_kelamin": jenis_kelamin,
                    "keluhan_utama": keluhan_utama.strip(),
                    "riwayat_singkat": riwayat_singkat.strip() or None,
                    "vital_signs": {
                        "tekanan_darah_sistolik": int(sbp),
                        "tekanan_darah_diastolik": int(dbp),
                        "nadi": int(hr),
                        "respirasi": int(rr),
                        "suhu": float(suhu),
                        "saturasi_o2": float(spo2),
                        "gcs": int(gcs),
                        "skala_nyeri": int(nyeri),
                    },
                    "use_llm": use_llm,
                }
                with st.spinner("⚡ Hyura sedang mengaudit TTV, mencocokkan database PPK/PNPK/CP RS, dan menyusun rekomendasi..."):
                    res = api_post("/hyura/analyze", payload, timeout=180)
                if res:
                    st.session_state.current_hyura = res

        if st.session_state.current_hyura:
            _render_hyura_result(st.session_state.current_hyura)

    # ── Tab 2: Case Manager & Casemix Monitoring ──────────────
    with tab_monitor:
        st.subheader("🤝 Antrean Pemantauan Case Manager (MPP) & Tim Casemix")
        st.markdown("Semua sesi audit Hyura dari **IGD** & **Poli** otomatis masuk ke sini agar Case Manager & Casemix bisa memantau kelengkapan *evidence* sebelum pasien pulang.")

        f1, f2, f3, f4 = st.columns(4)
        f_unit = f1.selectbox("Filter Unit", ["Semua", "igd", "poli"])
        f_triage = f2.selectbox("Filter Triage", ["Semua", "merah", "kuning", "hijau"])
        f_status = f3.selectbox("Filter Status", ["Semua", "baru", "dipantau", "lengkap", "eskalasi_casemix"])
        f_rm = f4.text_input("Cari No. RM / E-hos", placeholder="RM- / EHOS-")

        qs = []
        if f_unit != "Semua":
            qs.append(f"unit_layanan={f_unit}")
        if f_triage != "Semua":
            qs.append(f"triage_level={f_triage}")
        if f_status != "Semua":
            qs.append(f"status_case_manager={f_status}")
        if f_rm.strip():
            qs.append(f"no_rekam_medis={f_rm.strip()}")
        query_str = ("?" + "&".join(qs)) if qs else ""

        sessions_data = api_get(f"/hyura/sessions{query_str}") or {}
        sessions = sessions_data.get("sessions", [])

        if not sessions:
            st.info("Belum ada sesi Hyura yang tercatat. Jalankan audit di tab **Realtime Audit IGD & Poli**.")
        else:
            st.info(f"Menampilkan **{len(sessions)}** sesi kunjungan IGD/Poli")
            triage_icon = {"merah": "🔴", "kuning": "🟡", "hijau": "🟢"}
            status_label = {
                "baru": "🆕 Baru",
                "dipantau": "👀 Dipantau Case Manager",
                "lengkap": "✅ Evidence Lengkap",
                "eskalasi_casemix": "⚠️ Eskalasi Casemix",
            }
            for s in sessions:
                sid = s.get("session_id", "")
                tr = s.get("triage_level", "hijau")
                st_cm = s.get("status_case_manager", "baru")
                dx_top = (s.get("rekomendasi_diagnosis") or [{}])[0].get("nama_diagnosis", "Belum ada PPK")
                header = (
                    f"{triage_icon.get(tr, '⚪')} **{(s.get('unit_layanan') or '').upper()}** | "
                    f"{s.get('nama_pasien') or 'Anonim'} (`{s.get('no_rekam_medis') or '-'}`) | "
                    f"{dx_top} | EWS: {s.get('ews_score', 0)} | {status_label.get(st_cm, st_cm)}"
                )
                with st.expander(header):
                    v = s.get("vital_signs", {})
                    st.markdown(
                        f"**E-hos:** `{s.get('no_kunjungan_ehos') or '-'}` | "
                        f"**Poli:** {s.get('poli_tujuan') or '-'} | "
                        f"**Oleh:** `{s.get('created_by') or '-'}`"
                    )
                    st.markdown(f"**Keluhan:** {s.get('keluhan_utama', '')}")
                    st.markdown(
                        f"**TTV:** TD {v.get('tekanan_darah_sistolik', '-')}/{v.get('tekanan_darah_diastolik', '-')} mmHg · "
                        f"Nadi {v.get('nadi', '-')} · RR {v.get('respirasi', '-')} · "
                        f"Suhu {v.get('suhu', '-')}°C · SpO2 {v.get('saturasi_o2', '-')}% · GCS {v.get('gcs', 15)}"
                    )
                    for dx in s.get("rekomendasi_diagnosis", [])[:3]:
                        st.markdown(
                            f"- **{dx.get('nama_diagnosis')}** `{dx.get('kode_icd10') or '-'}` "
                            f"({dx.get('tipe', '').replace('_', ' ')}) — "
                            f"Penunjang: _{', '.join((dx.get('pemeriksaan_lanjutan') or [])[:3])}_"
                        )

                    st.markdown("---")
                    with st.form(f"cm_update_{sid}"):
                        c_s1, c_s2 = st.columns([1, 2])
                        status_opts = ["baru", "dipantau", "lengkap", "eskalasi_casemix"]
                        new_status = c_s1.selectbox(
                            "Status Tindak Lanjut",
                            status_opts,
                            index=status_opts.index(st_cm) if st_cm in status_opts else 0,
                        )
                        new_note = c_s2.text_input(
                            "Catatan Case Manager / Casemix",
                            value=s.get("catatan_case_manager") or "",
                            placeholder="Misal: Foto toraks & laktat sudah diminta ke DPJP IGD...",
                        )
                        if st.form_submit_button("💾 Simpan Status Pemantauan"):
                            upd = api_patch(
                                f"/hyura/sessions/{sid}/status",
                                {"status_case_manager": new_status, "catatan_case_manager": new_note},
                            )
                            if upd:
                                st.success("Status pemantauan diperbarui ✅")
                                st.rerun()

    # ── Tab 3: E-hos Bridge API Spec ──────────────────────────
    with tab_ehos:
        st.subheader("🔌 Integrasi SIMRS EHOS ↔ Hyura Floating AI (Siri-Style)")
        st.success(
            f"🚀 **Simulasi Langsung Form Triase Dokter EHOS + Floating Tombol Hyura (bisa digeser seperti Siri):** "
            f"[Buka Simulasi EHOS ({API_BASE}/ehos-demo)]({API_BASE}/ehos-demo)"
        )
        st.markdown("""
        **2 Cara Pasang ke Web EHOS (`192.168.30.9/rekam_medis/...`):**
        1. **Tanpa ubah kode EHOS (Chrome/Edge Extension):** Load folder `ehos_extension/` di `chrome://extensions` (Developer Mode → Load unpacked).
        2. **Embed 1 Baris di Template Triase EHOS:**
        """)
        st.code(f'<script src="{API_BASE}/widget/hyura-widget.js"></script>', language="html")
        st.markdown("**Background Job API (Non-blocking untuk EHOS):**")
        st.code(f"""POST {API_BASE}/hyura/jobs
X-EHOS-Key: ehos-pusura-bridge-2026
Content-Type: application/json

{{
  "unit_layanan": "igd",
  "poli_tujuan": "[10-12-2026] UNIT GAWAT DARURAT",
  "no_rekam_medis": "088865",
  "keluhan_utama": "Nyeri dada kiri seperti ditekan, menjalar ke lengan kiri, keringat dingin",
  "vital_signs": {{
    "tekanan_darah_sistolik": 165,
    "tekanan_darah_diastolik": 98,
    "nadi": 108,
    "respirasi": 23,
    "suhu": 36.8,
    "saturasi_o2": 95,
    "gcs_e": 4, "gcs_v": 5, "gcs_m": 6
  }},
  "use_llm": false
}}

# Ambil hasil background task:
GET {API_BASE}/hyura/jobs/{{job_id}}""", language="http")
        st.markdown(f"Dokumentasi interaktif Swagger lengkap tersedia di: `{API_BASE}/docs`")


# ── Audit Resume Medis ────────────────────────────────────────
def render_audit():
    st.header("📋 Audit Resume Medis")
    st.markdown("Upload resume medis pasien untuk audit klinis dan analisis kelayakan klaim BPJS.")

    tab1, tab2 = st.tabs(["📤 Upload & Audit", "📊 Hasil Audit"])

    with tab1:
        col1, col2 = st.columns([1, 1])

        with col1:
            st.subheader("Upload Resume Medis")
            uploaded_file = st.file_uploader(
                "Pilih file resume medis",
                type=["pdf", "jpg", "jpeg", "png", "docx", "txt"],
                help="Mendukung PDF, DOCX, gambar scan, dan file teks",
            )

            audit_depth = st.selectbox(
                "Kedalaman Audit",
                ["standard", "quick", "deep"],
                format_func=lambda x: {"standard": "Standard (Rekomendasi)", "quick": "Cepat", "deep": "Mendalam"}.get(x, x),
            )

            if uploaded_file:
                st.info(f"📄 **{uploaded_file.name}** ({uploaded_file.size // 1024} KB)")

                if st.button("🚀 Proses & Audit Dokumen", type="primary", use_container_width=True):
                    # Upload
                    with st.spinner("📤 Mengupload dan memproses dokumen (OCR + Parsing)..."):
                        result = api_post(
                            "/upload/medical-resume",
                            files={"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)},
                        )

                    if result and result.get("success"):
                        doc_id = result["document_id"]
                        st.session_state.current_document_id = doc_id
                        parsed = result.get("parsed", {})

                        st.success(f"✅ Dokumen berhasil diproses!")
                        with st.expander("📊 Hasil Parsing", expanded=True):
                            cols = st.columns(4)
                            metrics = [
                                ("Diagnosis", parsed.get("diagnosis_count", 0)),
                                ("Lab", parsed.get("lab_count", 0)),
                                ("Obat", parsed.get("medication_count", 0)),
                                ("Radiologi", parsed.get("radiology_count", 0)),
                            ]
                            for col, (label, val) in zip(cols, metrics):
                                col.metric(label, val)

                            if parsed.get("los_hari"):
                                st.info(f"🗓️ LOS: **{parsed['los_hari']} hari** | DPJP: {parsed.get('dpjp','Tidak tercatat')}")

                        # Run audit
                        with st.spinner("🤖 Menjalankan audit AI multi-agent (Regulation → Clinical → Audit → Risk → Summary)..."):
                            audit_result = api_post("/audit", {
                                "document_id": doc_id,
                                "include_regulation_search": True,
                                "audit_depth": audit_depth,
                            }, timeout=180)

                        if audit_result and audit_result.get("success"):
                            st.session_state.current_audit = audit_result
                            st.success(f"✅ Audit selesai dalam {audit_result.get('duration_seconds', 0):.1f} detik!")
                            st.info("👉 Lihat hasil lengkap di tab **Hasil Audit**")
                        else:
                            st.error("Audit gagal. Pastikan Ollama berjalan.")

        with col2:
            st.subheader("💡 Panduan Upload")
            st.markdown("""
            **Format yang didukung:**
            - 📄 PDF (text layer atau scan)
            - 📝 DOCX (Microsoft Word)
            - 🖼️ JPG/PNG (hasil foto/scan)
            - 📃 TXT (teks biasa)

            **Dokumen yang bisa diaudit:**
            - Resume Medis Pasien
            - Laporan Discharge
            - CPPT/SOAP
            - Berkas Klaim BPJS

            **Yang diperiksa:**
            - Kelengkapan diagnosis (ICD-10)
            - Evidence lab & radiologi
            - Kesesuaian terapi
            - Dokumentasi monitoring
            - Risiko pending/dispute klaim
            """)

    with tab2:
        audit = st.session_state.current_audit
        if not audit:
            st.info("📋 Belum ada hasil audit. Upload resume medis terlebih dahulu.")
            return

        report = audit.get("report", {})
        risk = report.get("claim_risk", {})
        findings = report.get("temuan_audit", [])

        # Header
        risk_level = risk.get("risk_level", "low")
        risk_colors = {"high": "#FEF2F2", "medium": "#FFFBEB", "low": "#F0FDF4"}
        risk_border = {"high": "#EF4444", "medium": "#F59E0B", "low": "#22C55E"}
        risk_label = {"high": "TINGGI ⚠️", "medium": "SEDANG ⚡", "low": "RENDAH ✅"}

        st.markdown(f"""
        <div style="background:{risk_colors.get(risk_level,'#F8FAFC')};
                    border:2px solid {risk_border.get(risk_level,'#CBD5E1')};
                    border-radius:12px;padding:1rem 1.5rem;margin-bottom:1rem">
            <h3 style="margin:0">Risiko Klaim: {risk_label.get(risk_level,'')}</h3>
            <p style="margin:0.3rem 0 0;color:#374151">{report.get('ringkasan_kasus','')}</p>
        </div>
        """, unsafe_allow_html=True)

        # Risk scores
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Risk Score", f"{risk.get('overall_score',0):.0%}")
        col2.metric("Risiko Pending", f"{risk.get('pending_probability',0):.0%}")
        col3.metric("Risiko Dispute", f"{risk.get('dispute_probability',0):.0%}")
        col4.metric("Kelengkapan Evidence", f"{risk.get('evidence_completeness_score',0):.0%}")

        st.markdown("---")

        col_left, col_right = st.columns([1, 1])

        with col_left:
            # Diagnosis
            st.subheader("🩺 Analisa Diagnosis")
            dx_utama = report.get("diagnosis_utama") or "Tidak ditemukan"
            kode = report.get("kode_icd10_utama") or "-"
            st.markdown(f"**Diagnosis Utama:** {dx_utama} `{kode}`")
            dx_sek = report.get("diagnosis_sekunder", [])
            if dx_sek:
                for dx in dx_sek:
                    st.markdown(f"- {dx}")

            # Evidence available
            st.subheader("✅ Evidence Tersedia")
            evidence = report.get("evidence_tersedia", [])
            if evidence:
                for ev_type in ["lab", "radiologi", "obat", "tindakan", "ventilator"]:
                    items = [e for e in evidence if e.get("tipe") == ev_type]
                    if items:
                        with st.expander(f"{'🧪' if ev_type=='lab' else '📡' if ev_type=='radiologi' else '💊' if ev_type=='obat' else '🔧' if ev_type=='tindakan' else '🫁'} {ev_type.title()} ({len(items)})"):
                            for item in items:
                                val = f" — {item.get('nilai','')}" if item.get('nilai') else ""
                                st.markdown(f"• {item.get('nama','')}{val}")
            else:
                st.warning("Evidence tidak terdeteksi dalam dokumen.")

        with col_right:
            # Findings
            st.subheader(f"⚠️ Temuan Audit ({len(findings)})")
            if findings:
                for f in findings:
                    sev = (f.get("severity") or "low").lower()
                    css_class = risk_color_class(sev)
                    badge = risk_badge(sev)
                    st.markdown(f"""
                    <div class="{css_class}">
                        <div style="display:flex;justify-content:space-between;align-items:center">
                            <strong>{f.get('finding_type','').replace('_',' ').title()}</strong>
                            {badge}
                        </div>
                        <div style="margin-top:6px;font-size:0.9rem">{f.get('deskripsi','')}</div>
                        <div style="margin-top:6px;color:#1E40AF;font-size:0.85rem">
                            💡 {f.get('rekomendasi','')}
                        </div>
                        {f'<div style="margin-top:4px;color:#6B7280;font-size:0.8rem">📜 {f.get("regulasi_rujukan","")}</div>' if f.get("regulasi_rujukan") else ''}
                    </div>
                    """, unsafe_allow_html=True)
            else:
                st.success("✅ Tidak ditemukan temuan audit kritis.")

        # Recommendations
        recs = report.get("rekomendasi_dokumentasi", [])
        if recs:
            st.subheader("📝 Rekomendasi Dokumentasi")
            for i, rec in enumerate(recs, 1):
                st.markdown(f"**{i}.** {rec}")

        # Regulatory basis
        regs = report.get("regulasi_digunakan", [])
        if regs:
            st.subheader("📜 Dasar Regulasi Digunakan")
            for reg in regs:
                st.markdown(f"""
                <div class="regulation-card">
                    📖 {reg}
                </div>
                """, unsafe_allow_html=True)

        # AI Narrative
        with st.expander("🤖 Analisa AI Lengkap", expanded=False):
            ai_text = report.get("ai_reasoning", "")
            if ai_text and not ai_text.startswith("[ERROR"):
                st.markdown(ai_text)
            else:
                st.warning("Analisa AI tidak tersedia (Ollama mungkin belum berjalan).")
                st.markdown("**Analisa berdasarkan rules engine:**")
                if findings:
                    for f in findings:
                        st.markdown(f"- **{f.get('finding_type','')}**: {f.get('deskripsi','')}")


# ── Regulation Search ─────────────────────────────────────────
def render_regulation_search():
    st.header("🔍 Pencarian Regulasi")
    st.markdown("Cari regulasi PMK, KMK, INA-CBG, SOP, dan guideline BPJS menggunakan semantic search.")

    col1, col2 = st.columns([3, 1])
    with col1:
        query = st.text_input(
            "Masukkan pertanyaan atau kata kunci:",
            placeholder="Contoh: persyaratan klaim sepsis BPJS, dokumentasi antibiotik, kriteria severity level 3",
        )
    with col2:
        kategori_options = {
            "Semua": None, "PPK": "ppk", "PNPK": "pnpk", "Clinical Pathway": "clinical_pathway",
            "PMK": "pmk", "KMK": "kmk", "INA-CBG": "ina_cbg",
            "SOP": "sop", "BPJS Guideline": "bpjs_guideline",
        }
        selected_kat = st.selectbox("Kategori", list(kategori_options.keys()))

    col3, col4 = st.columns([1, 4])
    with col3:
        top_k = st.slider("Jumlah hasil", 1, 10, 5)
    with col4:
        pass

    if st.button("🔍 Cari", type="primary") and query:
        with st.spinner("Mencari regulasi relevan..."):
            payload = {
                "query": query,
                "top_k": top_k,
                "include_inactive": False,
            }
            if kategori_options[selected_kat]:
                payload["kategori"] = kategori_options[selected_kat]

            result = api_post("/regulation-search", payload)

        if result:
            results = result.get("results", [])
            if not results:
                st.warning("Tidak ada regulasi ditemukan. Coba upload regulasi terlebih dahulu.")
            else:
                st.success(f"Ditemukan **{len(results)}** regulasi relevan")

                # Generate AI answer
                with st.expander("🤖 Jawaban AI berdasarkan Regulasi", expanded=True):
                    contexts = [r["content"] for r in results[:3]]
                    with st.spinner("AI merangkum jawaban..."):
                        prompt = f"""Berdasarkan regulasi berikut, jawab pertanyaan: "{query}"

REGULASI:
{chr(10).join(contexts)}

Jawab dalam bahasa Indonesia yang formal dan ringkas. Sebutkan regulasi yang relevan."""
                        chat_result = api_post("/chat", {
                            "message": prompt,
                            "include_regulation_context": False,
                        })
                    if chat_result:
                        st.markdown(chat_result.get("message", ""))

                st.markdown("---")
                st.subheader("📚 Dokumen Regulasi Relevan")
                for i, r in enumerate(results, 1):
                    score_pct = f"{r.get('relevance_score',0):.0%}"
                    st.markdown(f"""
                    <div class="regulation-card">
                        <div style="display:flex;justify-content:space-between">
                            <strong>{i}. {r.get('nama_regulasi','')}</strong>
                            <span style="color:#3B82F6;font-size:0.85rem">Relevansi: {score_pct}</span>
                        </div>
                        <div style="color:#6B7280;font-size:0.8rem;margin:4px 0">
                            {r.get('kategori','').upper()} {f'| {r.get("nomor_regulasi","")}' if r.get('nomor_regulasi') else ''} {f'| {r.get("pasal","")}' if r.get('pasal') else ''}
                        </div>
                        <div style="margin-top:8px;font-size:0.9rem">{r.get('content','')[:400]}...</div>
                    </div>
                    """, unsafe_allow_html=True)


# ── Chat AI ───────────────────────────────────────────────────
def render_chat():
    st.header("💬 Chat AI PUSCAN")
    st.markdown("Tanya tentang regulasi, kasus klinis, atau analisis medis.")

    # Context selector
    docs = api_get("/documents") or {}
    doc_list = docs.get("documents", [])
    doc_options = {"Tanpa konteks dokumen": None}
    for d in doc_list:
        doc_options[f"📄 {d.get('original_filename','?')} ({d.get('id','')[:8]})"] = d.get("id")

    selected_doc_label = st.selectbox("Konteks dokumen (opsional):", list(doc_options.keys()))
    context_doc_id = doc_options[selected_doc_label]

    # Chat history display
    chat_container = st.container()
    with chat_container:
        for msg in st.session_state.chat_history:
            if msg["role"] == "user":
                with st.chat_message("user"):
                    st.markdown(msg["content"])
            else:
                with st.chat_message("assistant", avatar="🤖"):
                    st.markdown(msg["content"])

    # Input
    if prompt := st.chat_input("Ketik pertanyaan Anda..."):
        st.session_state.chat_history.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant", avatar="🤖"):
            with st.spinner("AI sedang menganalisis..."):
                result = api_post("/chat", {
                    "message": prompt,
                    "conversation_id": st.session_state.conversation_id,
                    "context_document_id": context_doc_id,
                    "include_regulation_context": True,
                })

            if result:
                st.session_state.conversation_id = result.get("conversation_id")
                response_text = result.get("message", "Maaf, tidak ada respons.")
                st.markdown(response_text)
                st.session_state.chat_history.append({"role": "assistant", "content": response_text})

                # Show sources
                sources = result.get("sources", [])
                if sources:
                    with st.expander(f"📚 Sumber Regulasi ({len(sources)})", expanded=False):
                        for s in sources:
                            st.markdown(f"• {s.get('content','')}")
            else:
                err_msg = "❌ Gagal mendapat respons dari AI. Pastikan Ollama berjalan."
                st.error(err_msg)
                st.session_state.chat_history.append({"role": "assistant", "content": err_msg})

    if st.button("🗑️ Hapus Riwayat Chat"):
        st.session_state.chat_history = []
        st.session_state.conversation_id = None
        st.rerun()


# ── Upload Regulation ─────────────────────────────────────────
def render_upload_regulation():
    st.header("📁 Upload Regulasi ke Knowledge Base")
    st.markdown("Upload dokumen regulasi (PPK, PNPK, Clinical Pathway, PMK, SOP, BPJS) untuk diindeks ke sistem RAG & Hyura AI.")

    # Fetch current Knowledge Base inventory
    regs_resp = api_get("/regulations")
    regs_list = (regs_resp or {}).get("regulations", [])
    health = api_get("/health") or {}
    total_chunks = (regs_resp or {}).get(
        "total_chunks",
        health.get("services", {}).get("regulations_indexed", 0),
    )
    total_docs = (regs_resp or {}).get("total_documents", len(regs_list))

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Upload Dokumen Baru")
        with st.form("upload_reg_form"):
            reg_file = st.file_uploader("File Regulasi", type=["pdf", "docx", "txt"])
            nama = st.text_input("Nama Regulasi*", placeholder="PNPK Tatalaksana Infeksi Dengue ...")
            nomor = st.text_input("Nomor Regulasi", placeholder="HK.01.07/MENKES/4636/2021")
            kategori = st.selectbox("Kategori*", [
                "ppk", "pnpk", "clinical_pathway", "pmk", "kmk", "ina_cbg",
                "sop", "bpjs_guideline", "satusehat", "kebijakan_direktur",
            ])
            tahun = st.number_input("Tahun", min_value=2000, max_value=2030, value=2024)
            submit = st.form_submit_button("📤 Upload & Indeks", type="primary", use_container_width=True)

        if submit:
            if not reg_file or not nama.strip():
                st.error("File dan Nama Regulasi wajib diisi.")
            else:
                with st.spinner("Mengupload, mengekstrak teks PDF/dokumen, dan mengindeks ke Knowledge Base..."):
                    result = api_post(
                        "/upload/regulation",
                        data={
                            "nama_regulasi": nama.strip(),
                            "kategori": kategori,
                            "nomor_regulasi": nomor.strip(),
                            "tahun": int(tahun),
                        },
                        files={"file": (reg_file.name, reg_file.getvalue(), reg_file.type)},
                        timeout=300,
                    )
                if result and result.get("success"):
                    st.session_state.last_upload_reg_result = {
                        "regulation_id": result.get("regulation_id"),
                        "nama_regulasi": result.get("nama_regulasi") or nama.strip(),
                        "kategori": kategori,
                        "chunk_count": result.get("chunk_count", 0),
                        "message": result.get("message", "Regulasi berhasil diindeks."),
                        "hyura_ready": kategori in {"ppk", "pnpk", "clinical_pathway"},
                    }
                    # Open draft Clinical Card immediately so admin/Casemix can verify & lock it
                    if result.get("regulation_id"):
                        st.session_state.active_card_reg_id = result["regulation_id"]
                        st.session_state.active_card_draft = result.get("clinical_card")
                    st.rerun()

        last_up = st.session_state.last_upload_reg_result
        if last_up:
            hyura_note = (
                "⚡ **Aktif & siap digunakan** oleh Hyura AI (IGD/Poli), Pencarian Regulasi, Audit Resume, & Chat AI."
                if last_up.get("hyura_ready")
                else "📚 **Aktif & siap digunakan** oleh Pencarian Regulasi, Audit Resume, & Chat AI."
            )
            st.success(
                f"✅ **{last_up['nama_regulasi']}** berhasil diindeks (**{last_up['chunk_count']} chunk**).\n\n{hyura_note}"
            )

    with col2:
        st.subheader("📚 Atau Load Sample Regulasi")
        st.markdown("""
        Untuk testing, load sample **PPK, PNPK, Clinical Pathway, & Regulasi BPJS**:
        - **PPK** Sindrom Koroner Akut (SKA / ACS) — I21.9
        - **PPK** Demam Berdarah Dengue (DBD) — A91
        - **PPK** Hipertensi & Krisis Hipertensi — I10
        - **PPK** Diabetes Mellitus Tipe 2 — E11.9
        - **PPK** Dispepsia & Gastritis Akut — K29.7
        - **PPK** Asma Bronkial Eksaserbasi Akut — J45.9
        - **PNPK** Pneumonia 2022 & **Clinical Pathway** Sepsis RS
        - **PMK** No. 3/2023 & **Panduan Verifikasi Klaim BPJS** 2023
        """)
        if st.button("📥 Load Sample Regulasi", type="primary", use_container_width=True):
            with st.spinner("Mengindeks sample regulasi..."):
                result = api_post("/regulation/ingest-sample", {})
            if result:
                st.session_state.last_sample_reg_result = result.get("results", [])
                st.rerun()

        if st.session_state.last_sample_reg_result:
            st.success(f"✅ {len(st.session_state.last_sample_reg_result)} sample regulasi berhasil diindeks!")

        st.markdown("---")
        st.subheader("📊 Status Knowledge Base")
        m1, m2 = st.columns(2)
        m1.metric("Total Dokumen", total_docs)
        m2.metric("Total Chunk Terindeks", total_chunks)
        if total_chunks > 0:
            st.success("Knowledge base aktif & siap digunakan ✅")
        else:
            st.warning("Knowledge base masih kosong")

    # ── Live Inventory of All Indexed Regulations ─────────────
    st.markdown("---")
    st.subheader(f"📋 Daftar Semua Regulasi di Knowledge Base ({len(regs_list)} Dokumen)")

    if not regs_list:
        if regs_resp is None and total_chunks > 0:
            st.info("Restart backend agar daftar dokumen terbaru dapat dimuat.")
        else:
            st.info("Belum ada regulasi terindeks. Upload dokumen di atas atau klik **Load Sample Regulasi**.")
        return

    f_col1, f_col2 = st.columns([2, 1])
    with f_col1:
        source_filter = st.radio(
            "Filter Sumber",
            ["Semua", "📤 Upload RS", "📦 Sample Bawaan"],
            horizontal=True,
            label_visibility="collapsed",
        )
    with f_col2:
        search_reg = st.text_input(
            "Cari regulasi",
            placeholder="Cari judul / nomor / kategori...",
            label_visibility="collapsed",
        ).strip().lower()

    filtered = []
    for r in regs_list:
        if source_filter == "📤 Upload RS" and r.get("is_sample"):
            continue
        if source_filter == "📦 Sample Bawaan" and not r.get("is_sample"):
            continue
        if search_reg:
            hay = f"{r.get('nama_regulasi','')} {r.get('nomor_regulasi','')} {r.get('kategori','')}".lower()
            if search_reg not in hay:
                continue
        filtered.append(r)

    if not filtered:
        st.info("Tidak ada regulasi yang cocok dengan filter.")
        return

    for r in filtered:
        reg_id = r.get("regulation_id", "")
        is_sample = r.get("is_sample", False)
        kat = (r.get("kategori") or "").upper()
        nomor_txt = f" · `{r['nomor_regulasi']}`" if r.get("nomor_regulasi") else ""
        tahun_txt = f" ({r['tahun']})" if r.get("tahun") else ""
        icd_txt = f" · ICD-10 `{r['kode_icd10']}`" if r.get("kode_icd10") else ""
        src_badge = "📦 Sample" if is_sample else "📤 Upload RS"
        target_usia = r.get("target_usia", "umum")
        usia_badge = (
            "🧒 Anak/Remaja" if target_usia == "anak"
            else ("🧑 Dewasa" if target_usia == "dewasa" else "👥 Umum")
        )
        verif_badge = (
            "<span style='color:#0f766e;font-weight:700'>🛡️ Kartu Klinis Terverifikasi RS</span>"
            if r.get("verified_by_rs")
            else "<span style='color:#b45309;font-weight:600'>📝 Draft Otomatis (klik Kartu Klinis untuk review)</span>"
        )
        hyura_badge = " · ⚡ Aktif di Hyura" if r.get("hyura_ready") else ""

        row_c1, row_c2, row_c3 = st.columns([7.4, 1.8, 0.8])
        with row_c1:
            st.markdown(
                f"✅ **{r.get('nama_regulasi', 'Tanpa Nama')}**{tahun_txt}  \n"
                f"<span style='font-size:0.84rem;color:#475569'>"
                f"{src_badge} · `{kat}`{nomor_txt}{icd_txt} · {usia_badge} · **{r.get('chunk_count', 0)} chunk**{hyura_badge}  \n"
                f"{verif_badge}"
                f"</span>",
                unsafe_allow_html=True,
            )
        with row_c2:
            if st.button("🩺 Kartu Klinis", key=f"card_reg_{reg_id}", use_container_width=True):
                st.session_state.active_card_reg_id = reg_id
                st.session_state.active_card_draft = api_get(f"/regulations/{reg_id}/clinical-card")
                st.rerun()
        with row_c3:
            if st.button("🗑️", key=f"del_reg_{reg_id}", help="Hapus regulasi ini dari Knowledge Base"):
                del_res = api_delete(f"/regulations/{reg_id}")
                if del_res and del_res.get("success"):
                    if st.session_state.active_card_reg_id == reg_id:
                        st.session_state.active_card_reg_id = None
                        st.session_state.active_card_draft = None
                    st.toast(f"Dihapus: {r.get('nama_regulasi')}")
                    st.rerun()

    # ── Structured Clinical Card Review / Verification Editor ─
    active_reg_id = st.session_state.active_card_reg_id
    if active_reg_id:
        card_data = st.session_state.active_card_draft
        if not card_data or card_data.get("regulation_id") != active_reg_id:
            card_data = api_get(f"/regulations/{active_reg_id}/clinical-card")
            st.session_state.active_card_draft = card_data

        if card_data:
            st.markdown("---")
            st.subheader("🩺 Editor Kartu Klinis PPK / PNPK (Anti-Halusinasi)")
            st.info(
                "Review dan verifikasi ringkasan klinis dari dokumen regulasi ini sekali saja. "
                "Setelah **Simpan & Verifikasi**, Hyura AI di EHOS akan menggunakan protokol terverifikasi ini secara instan tanpa risiko salah potong kalimat PDF."
            )

            h_c1, h_c2 = st.columns([4, 1.5])
            with h_c1:
                status_txt = "🛡️ **TERVERIFIKASI RS**" if card_data.get("verified_by_rs") else "📝 **DRAFT EKSTRAKSI OTOMATIS**"
                st.markdown(f"Status saat ini: {status_txt}")
            with h_c2:
                if st.button("🔄 Ekstrak Ulang dari PDF", key=f"regen_{active_reg_id}", use_container_width=True):
                    with st.spinner("Mengekstrak ulang bagian pemeriksaan & terapi dari PDF..."):
                        st.session_state.active_card_draft = api_get(
                            f"/regulations/{active_reg_id}/clinical-card?regenerate=true"
                        )
                    st.rerun()

            with st.form(f"clinical_card_form_{active_reg_id}"):
                fc1, fc2, fc3 = st.columns([3, 1.2, 1.8])
                c_dx = fc1.text_input("Nama Diagnosis Utama*", value=card_data.get("nama_diagnosis", ""))
                c_icd = fc2.text_input("Kode ICD-10", value=card_data.get("kode_icd10") or "", placeholder="Contoh: A91 / A97")
                usia_opts = ["anak", "dewasa", "umum"]
                usia_labels = {
                    "anak": "🧒 Anak & Remaja (< 18 Thn)",
                    "dewasa": "🧑 Dewasa (≥ 18 Thn)",
                    "umum": "👥 Umum (Semua Usia)",
                }
                cur_usia = card_data.get("target_usia", "umum")
                c_usia = fc3.selectbox(
                    "Target Kelompok Usia*",
                    usia_opts,
                    index=usia_opts.index(cur_usia) if cur_usia in usia_opts else 2,
                    format_func=lambda x: usia_labels.get(x, x),
                )

                c_diff = st.text_area(
                    "Diagnosis Banding (1 item per baris)",
                    value="\n".join(card_data.get("diagnosis_banding") or []),
                    height=75,
                    placeholder="Demam tifoid (A01.0)\nChikungunya (A92.0)",
                )
                c_workup = st.text_area(
                    "🔬 Pemeriksaan Penunjang / Laboratorium Wajib (1 item per baris)",
                    value="\n".join(card_data.get("pemeriksaan_lanjutan") or []),
                    height=140,
                )
                c_therapy = st.text_area(
                    "💊 Rekomendasi Terapi / Tatalaksana (1 item per baris)",
                    value="\n".join(card_data.get("rekomendasi_terapi") or []),
                    height=150,
                )
                c_bpjs = st.text_area(
                    "📋 Checklist Dokumentasi Klaim BPJS (1 item per baris)",
                    value="\n".join(card_data.get("checklist_klaim_bpjs") or []),
                    height=100,
                )

                btn_c1, btn_c2 = st.columns([3, 1])
                save_card_btn = btn_c1.form_submit_button(
                    "💾 Simpan & Verifikasi Kartu Klinis (Aktif di Hyura)",
                    type="primary",
                    use_container_width=True,
                )
                close_card_btn = btn_c2.form_submit_button("Tutup Editor", use_container_width=True)

            if close_card_btn:
                st.session_state.active_card_reg_id = None
                st.session_state.active_card_draft = None
                st.rerun()

            if save_card_btn:
                if not c_dx.strip():
                    st.error("Nama Diagnosis Utama wajib diisi.")
                else:
                    payload = {
                        "nama_diagnosis": c_dx.strip(),
                        "kode_icd10": c_icd.strip() or None,
                        "target_usia": c_usia,
                        "diagnosis_banding": [x.strip() for x in c_diff.splitlines() if x.strip()],
                        "pemeriksaan_lanjutan": [x.strip() for x in c_workup.splitlines() if x.strip()],
                        "rekomendasi_terapi": [x.strip() for x in c_therapy.splitlines() if x.strip()],
                        "checklist_klaim_bpjs": [x.strip() for x in c_bpjs.splitlines() if x.strip()],
                        "verified_by_rs": True,
                    }
                    saved = api_put(f"/regulations/{active_reg_id}/clinical-card", payload)
                    if saved:
                        st.session_state.active_card_draft = saved
                        st.success("✅ Kartu Klinis berhasil diverifikasi & langsung aktif di Hyura AI!")
                        st.rerun()


# ── Audit History ─────────────────────────────────────────────
def render_audit_history():
    st.header("📊 Riwayat Audit")

    audits_data = api_get("/audit") or {}
    audits = audits_data.get("audits", [])

    if not audits:
        st.info("Belum ada riwayat audit.")
        return

    st.info(f"Total: **{len(audits)}** audit")

    for audit in reversed(audits):
        risk = audit.get("claim_risk", {})
        risk_level = risk.get("risk_level", "low")
        risk_emoji = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(risk_level, "⚪")

        with st.expander(f"{risk_emoji} **Audit {audit.get('id','')[:8]}** — {audit.get('diagnosis_utama','Tidak ada diagnosis')} | Risk: {risk_level.upper()}"):
            col1, col2, col3 = st.columns(3)
            col1.markdown(f"**Pending Risk:** {risk.get('pending_probability',0):.0%}")
            col2.markdown(f"**Dispute Risk:** {risk.get('dispute_probability',0):.0%}")
            col3.markdown(f"**Evidence Score:** {risk.get('evidence_completeness_score',0):.0%}")

            st.markdown(f"**Ringkasan:** {audit.get('ringkasan_kasus','')}")

            findings = audit.get("temuan_audit", [])
            if findings:
                st.markdown(f"**Temuan:** {len(findings)} masalah teridentifikasi")
                high_findings = [f for f in findings if (f.get("severity") or "").lower() == "high"]
                if high_findings:
                    for f in high_findings[:3]:
                        st.markdown(f"- ⚠️ {f.get('deskripsi','')[:100]}")


# ── Main App ──────────────────────────────────────────────────
def main():
    if not st.session_state.token:
        render_login()
        return

    page = render_sidebar()

    if "Dashboard" in page:
        render_dashboard()
    elif "Hyura" in page:
        render_hyura()
    elif "Audit Resume" in page:
        render_audit()
    elif "Pencarian Regulasi" in page:
        render_regulation_search()
    elif "Chat AI" in page:
        render_chat()
    elif "Upload Regulasi" in page:
        render_upload_regulation()
    elif "Riwayat Audit" in page:
        render_audit_history()


if __name__ == "__main__":
    main()
