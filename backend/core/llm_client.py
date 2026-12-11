"""
Healthcare AI OS - LLM Client
Ollama interface for Qwen2.5 7B with healthcare-specific prompt templates
"""

import json
import re
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx
from loguru import logger

from backend.core.config import settings


class OllamaClient:
    """
    Async client for Ollama local inference.
    Wraps Qwen2.5 7B with healthcare prompt engineering.
    """

    def __init__(self):
        self.base_url = settings.ollama_base_url
        self.model = settings.ollama_model
        self.timeout = settings.ollama_timeout
        self.max_tokens = settings.ollama_max_tokens

    def _client_kwargs(self, timeout: Optional[int] = None) -> dict:
        is_local = "localhost" in self.base_url or "127.0.0.1" in self.base_url
        return {"timeout": timeout or self.timeout, "trust_env": not is_local}

    async def _post(self, endpoint: str, payload: dict) -> dict:
        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            response = await client.post(
                f"{self.base_url}{endpoint}",
                json=payload,
            )
            response.raise_for_status()
            return response.json()

    async def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
        timeout: Optional[int] = None,
        json_mode: bool = False,
    ) -> str:
        """Non-streaming generation."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_predict": max_tokens or self.max_tokens,
                "temperature": 0.1,   # Low temp for factual medical reasoning
                "top_p": 0.9,
                "repeat_penalty": 1.1,
            },
        }
        if json_mode:
            payload["format"] = "json"

        try:
            async with httpx.AsyncClient(**self._client_kwargs(timeout=timeout)) as client:
                response = await client.post(f"{self.base_url}/api/chat", json=payload)
                response.raise_for_status()
                result = response.json()
            return result.get("message", {}).get("content", "")
        except httpx.ConnectError:
            logger.error("Ollama not reachable. Is Ollama running? (ollama serve)")
            return "[ERROR: Ollama tidak dapat dihubungi. Pastikan Ollama sudah berjalan dengan perintah: ollama serve]"
        except httpx.TimeoutException:
            logger.warning(f"Ollama generation timed out after {timeout or self.timeout}s")
            return "[ERROR: Timeout menunggu respons Ollama]"
        except Exception as e:
            logger.error(f"LLM generation error: {e}")
            return f"[ERROR: {str(e)}]"

    async def generate_stream(self, prompt: str, system: Optional[str] = None) -> AsyncGenerator[str, None]:
        """Streaming generation for UI."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            async with httpx.AsyncClient(**self._client_kwargs()) as client:
                async with client.stream("POST", f"{self.base_url}/api/chat", json={
                    "model": self.model,
                    "messages": messages,
                    "stream": True,
                    "options": {"num_predict": self.max_tokens, "temperature": 0.1},
                }) as response:
                    async for line in response.aiter_lines():
                        if line:
                            try:
                                data = json.loads(line)
                                token = data.get("message", {}).get("content", "")
                                if token:
                                    yield token
                                if data.get("done", False):
                                    break
                            except json.JSONDecodeError:
                                continue
        except Exception as e:
            yield f"[ERROR: {e}]"

    async def check_model_available(self) -> bool:
        """Check if the configured model is available in Ollama."""
        try:
            async with httpx.AsyncClient(**self._client_kwargs(timeout=5)) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                result = response.json()
            models = [m["name"] for m in result.get("models", [])]
            available = any(
                m == self.model or m == f"{self.model}:latest"
                for m in models
            )
            if not available:
                logger.warning(f"Model '{self.model}' not found. Available: {models}")
            return available
        except Exception as e:
            logger.debug(f"Cannot reach Ollama: {e}")
            return False


class HealthcarePromptBuilder:
    """
    Builds structured prompts for healthcare AI tasks.
    Implements evidence-based, non-hallucination principles.
    """

    SYSTEM_PROMPT = """Anda adalah Healthcare AI Auditor untuk rumah sakit Indonesia.

PERAN ANDA:
- Verifikator internal BPJS dan casemix
- Auditor resume medis klinis
- Expert regulasi kesehatan Indonesia (PMK, KMK, INA-CBG, BPJS)

PRINSIP YANG WAJIB DIPATUHI:
1. HANYA gunakan evidence yang tersedia dalam konteks yang diberikan
2. JANGAN mengarang diagnosis, tindakan, atau regulasi
3. JANGAN membuat kesimpulan tanpa dasar evidence yang jelas
4. Setiap temuan HARUS disertai regulasi atau evidence yang spesifik
5. Gunakan terminologi medis Indonesia yang standar
6. Jika data tidak ada atau tidak jelas, nyatakan "tidak ditemukan dalam dokumen"
7. Fokus pada patient safety dan kepatuhan klaim BPJS

FORMAT RESPONS:
- Gunakan bahasa Indonesia yang formal dan profesional
- Strukturkan respons dengan jelas dan mudah dibaca
- Sertakan referensi regulasi dengan format: [Nama PMK/KMK, Pasal X]"""

    def build_audit_prompt(
        self,
        clinical_summary: dict,
        regulation_contexts: List[str],
        audit_depth: str = "standard",
    ) -> str:
        reg_context = "\n---\n".join(regulation_contexts[:5]) if regulation_contexts else "Tidak ada regulasi yang ditemukan"

        return f"""TUGAS: Lakukan audit klinis dan analisis kelayakan klaim BPJS berdasarkan data berikut.

====== DATA KLINIS PASIEN ======
{json.dumps(clinical_summary, ensure_ascii=False, indent=2)}

====== REGULASI RELEVAN ======
{reg_context}

====== INSTRUKSI AUDIT ======
Lakukan analisis KOMPREHENSIF meliputi:

1. RINGKASAN KASUS
   - Identifikasi pasien, diagnosis utama, LOS, cara keluar

2. ANALISA DIAGNOSIS
   - Kesesuaian ICD-10 dengan manifestasi klinis
   - Kelengkapan diagnosis sekunder/komorbid
   - Potensi undercoding atau upcoding

3. EVALUASI EVIDENCE KLINIS
   Untuk setiap diagnosis, periksa:
   - Apakah ada hasil lab yang mendukung?
   - Apakah ada pemeriksaan radiologi yang relevan?
   - Apakah terapi/tindakan sesuai dengan diagnosis?
   - Apakah monitoring pasien terdokumentasi?

4. MISSING EVIDENCE
   Daftarkan secara SPESIFIK evidence apa yang kurang berdasarkan regulasi/guideline

5. RISIKO KLAIM
   - Risiko pending (Rendah/Sedang/Tinggi) dengan alasan spesifik
   - Risiko dispute dengan verifikator BPJS
   - Potensi masalah severity level

6. REKOMENDASI DOKUMENTASI
   Tindakan konkret yang harus dilakukan sebelum pengajuan klaim

7. DASAR REGULASI
   Sebutkan PMK/KMK/Panduan BPJS yang menjadi acuan temuan

Audit depth: {audit_depth}
PENTING: Hanya laporkan temuan yang didukung data aktual. Jika data tidak ada, nyatakan "tidak ditemukan"."""

    def build_regulation_search_prompt(self, query: str, contexts: List[str]) -> str:
        context_text = "\n\n---\n\n".join(contexts[:5])
        return f"""Berdasarkan regulasi kesehatan Indonesia berikut, jawab pertanyaan dengan akurat.

REGULASI YANG RELEVAN:
{context_text}

PERTANYAAN: {query}

INSTRUKSI:
- Jawab berdasarkan teks regulasi yang ada di atas
- Sebutkan nama regulasi dan pasal yang relevan
- Jika pertanyaan tidak terjawab dari regulasi yang ada, katakan demikian
- Gunakan bahasa Indonesia yang formal"""

    def build_chat_prompt(
        self,
        message: str,
        contexts: List[str],
        conversation_history: List[Dict[str, str]],
    ) -> str:
        context_text = "\n\n".join(contexts[:3]) if contexts else ""
        history_text = ""
        for msg in conversation_history[-6:]:
            role = "Pengguna" if msg["role"] == "user" else "AI"
            history_text += f"{role}: {msg['content']}\n\n"

        prompt_header = ""
        if context_text:
            prompt_header += "KONTEKS REGULASI/KLINIS:\n" + context_text + "\n\n"
        if history_text:
            prompt_header += "RIWAYAT PERCAKAPAN:\n" + history_text

        return f"""{prompt_header}PERTANYAAN SAAT INI: {message}

Jawab dengan informatif, berbasis evidence, dan dalam bahasa Indonesia."""


# Singletons
ollama_client = OllamaClient()
prompt_builder = HealthcarePromptBuilder()
