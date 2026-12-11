"""
Healthcare AI OS - Embedding & Vector Database Manager
BGE-M3 embeddings + ChromaDB/Qdrant storage with semantic retrieval
"""

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from backend.core.config import settings
from backend.core.models import RegulationChunk, RegulationSearchResult


class EmbeddingManager:
    """Manages BGE-M3 / local SentenceTransformer embeddings with safe fallback."""

    FALLBACK_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
    FALLBACK_DIM = 384

    def __init__(self):
        self._model = None
        self._reranker = None
        self._initialized = False

    def _lazy_init(self):
        if self._initialized:
            return
        try:
            from sentence_transformers import SentenceTransformer, CrossEncoder

            # 1. Try configured model from local cache first (fast, offline-safe)
            for candidate, local_only in [
                (settings.embedding_model, True),
                (self.FALLBACK_MODEL, True),
                (settings.embedding_model, False),
            ]:
                try:
                    self._model = SentenceTransformer(
                        candidate,
                        device=settings.embedding_device,
                        local_files_only=local_only,
                    )
                    logger.info(f"Embedding model loaded: {candidate} (local_only={local_only})")
                    break
                except Exception as e:
                    logger.debug(f"Could not load embedding model '{candidate}' (local_only={local_only}): {e}")

            if self._model is None:
                logger.warning("No SentenceTransformer model available; using lightweight hash embeddings")

            # Load reranker only if cached locally so queries don't stall on multi-GB downloads
            try:
                self._reranker = CrossEncoder(
                    settings.reranker_model,
                    device=settings.embedding_device,
                    local_files_only=True,
                )
                logger.info(f"Reranker loaded: {settings.reranker_model}")
            except Exception as e:
                logger.info(f"Reranker not cached locally, skipping reranker: {e}")
        except Exception as e:
            logger.error(f"Embedding model init failed: {e}")
        self._initialized = True

    def _fallback_embed(self, text: str) -> List[float]:
        """Deterministic L2-normalized token/bigram hash embedding (non-zero)."""
        vec = [0.0] * self.FALLBACK_DIM
        tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
        if not tokens:
            vec[0] = 1.0
            return vec
        features = list(tokens) + [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]
        for feat in features:
            digest = hashlib.md5(feat.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % self.FALLBACK_DIM
            sign = 1.0 if (digest[4] & 1) else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: List[str]) -> List[List[float]]:
        self._lazy_init()
        if self._model is None:
            return [self._fallback_embed(t) for t in texts]
        return self._model.encode(texts, normalize_embeddings=True).tolist()

    def embed_single(self, text: str) -> List[float]:
        return self.embed([text])[0]

    def rerank(self, query: str, passages: List[str], top_k: int = 5) -> List[Tuple[int, float]]:
        """Returns list of (original_index, score) sorted by relevance."""
        self._lazy_init()
        if self._reranker is None or not passages:
            return [(i, 1.0 / (i + 1)) for i in range(min(top_k, len(passages)))]
        pairs = [[query, p] for p in passages]
        scores = self._reranker.predict(pairs)
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        return ranked[:top_k]


class VectorDBManager:
    """
    Unified interface for ChromaDB (dev) and Qdrant (prod).
    Handles regulation and clinical document collections.
    """

    REGULATION_COLLECTION = "regulations"
    CLINICAL_COLLECTION = "clinical_docs"

    def __init__(self):
        self._client = None
        self._db_type = "local"
        self._local_path = Path(settings.chroma_persist_dir) / "local_vector_store.json"
        self._local_store: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._initialized = False

    def _lazy_init(self):
        if self._initialized:
            return
        if settings.vector_db_type == "chroma":
            self._init_chroma()
        else:
            self._init_qdrant()
        if self._client is None:
            self._init_local_fallback()
        self._initialized = True

    def _init_chroma(self):
        try:
            import chromadb
            Path(settings.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
            self._db_type = "chroma"
            logger.info(f"ChromaDB initialized at {settings.chroma_persist_dir}")
        except Exception as e:
            logger.warning(f"ChromaDB init failed ({e}); falling back to local vector store")
            self._client = None

    def _init_local_fallback(self):
        """Lightweight persistent JSON vector store fallback when Chroma/Qdrant unavailable."""
        self._db_type = "local"
        self._local_path.parent.mkdir(parents=True, exist_ok=True)
        if self._local_path.exists():
            try:
                self._local_store = json.loads(self._local_path.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"Could not read local vector store: {e}")
                self._local_store = {}
        self._client = "local"
        logger.info(f"Local persistent vector store active at {self._local_path}")

    def _save_local_store(self):
        try:
            self._local_path.parent.mkdir(parents=True, exist_ok=True)
            self._local_path.write_text(
                json.dumps(self._local_store, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as e:
            logger.error(f"Failed to persist local vector store: {e}")

    def _init_qdrant(self):
        try:
            from qdrant_client import QdrantClient
            from qdrant_client.models import Distance, VectorParams
            self._client = QdrantClient(
                host=settings.qdrant_host,
                port=settings.qdrant_port,
                api_key=settings.qdrant_api_key or None,
            )
            self._db_type = "qdrant"
            # Ensure collections exist
            for col in [self.REGULATION_COLLECTION, self.CLINICAL_COLLECTION]:
                try:
                    self._client.get_collection(col)
                except Exception:
                    self._client.create_collection(
                        collection_name=col,
                        vectors_config=VectorParams(size=1024, distance=Distance.COSINE),
                    )
            logger.info("Qdrant initialized")
        except Exception as e:
            logger.error(f"Qdrant init failed: {e}")
            self._client = None

    # ── Add documents ────────────────────────────────────────
    def add_regulation_chunks(
        self,
        chunks: List[RegulationChunk],
        embeddings: List[List[float]],
    ) -> bool:
        self._lazy_init()
        if self._client is None:
            logger.warning("Vector DB not available, skipping add")
            return False
        try:
            if self._db_type == "chroma":
                return self._chroma_add(self.REGULATION_COLLECTION, chunks, embeddings)
            elif self._db_type == "qdrant":
                return self._qdrant_add(self.REGULATION_COLLECTION, chunks, embeddings)
            else:
                return self._local_add(self.REGULATION_COLLECTION, chunks, embeddings)
        except Exception as e:
            logger.error(f"add_regulation_chunks failed: {e}")
            return False

    def _local_add(self, collection_name: str, chunks: List[RegulationChunk], embeddings: List[List[float]]) -> bool:
        col = self._local_store.setdefault(collection_name, {})
        for c, emb in zip(chunks, embeddings):
            kat = c.kategori.value if hasattr(c.kategori, "value") else str(c.kategori)
            col[c.chunk_id] = {
                "chunk_id": c.chunk_id,
                "regulation_id": c.regulation_id,
                "nama_regulasi": c.nama_regulasi,
                "nomor_regulasi": c.nomor_regulasi or "",
                "tahun": c.tahun or 0,
                "kategori": kat,
                "pasal": c.pasal or "",
                "versi": c.versi,
                "is_active": c.is_active,
                "content": c.content,
                "embedding": emb,
            }
        self._save_local_store()
        return True

    def _chroma_add(self, collection_name: str, chunks: List[RegulationChunk], embeddings: List[List[float]]) -> bool:
        col = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        col.upsert(
            ids=[c.chunk_id for c in chunks],
            embeddings=embeddings,
            documents=[c.content for c in chunks],
            metadatas=[{
                "regulation_id": c.regulation_id,
                "nama_regulasi": c.nama_regulasi,
                "nomor_regulasi": c.nomor_regulasi or "",
                "tahun": c.tahun or 0,
                "kategori": c.kategori.value if hasattr(c.kategori, "value") else str(c.kategori),
                "pasal": c.pasal or "",
                "versi": c.versi,
                "is_active": str(c.is_active),
            } for c in chunks],
        )
        return True

    def _qdrant_add(self, collection_name: str, chunks: List[RegulationChunk], embeddings: List[List[float]]) -> bool:
        from qdrant_client.models import PointStruct
        points = [
            PointStruct(
                id=abs(hash(c.chunk_id)) % (2**63),
                vector=emb,
                payload={
                    "chunk_id": c.chunk_id,
                    "regulation_id": c.regulation_id,
                    "nama_regulasi": c.nama_regulasi,
                    "nomor_regulasi": c.nomor_regulasi or "",
                    "tahun": c.tahun or 0,
                    "kategori": c.kategori.value if hasattr(c.kategori, "value") else str(c.kategori),
                    "pasal": c.pasal or "",
                    "content": c.content,
                    "is_active": c.is_active,
                },
            )
            for c, emb in zip(chunks, embeddings)
        ]
        self._client.upsert(collection_name=collection_name, points=points)
        return True

    # ── Search ───────────────────────────────────────────────
    def search_regulations(
        self,
        query_embedding: List[float],
        top_k: int = 10,
        kategori: Optional[str] = None,
        kategoris: Optional[List[str]] = None,
        query_text: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._lazy_init()
        if self._client is None:
            return []
        cat_filter = list(kategoris) if kategoris else ([kategori] if kategori else None)
        try:
            if self._db_type == "chroma":
                results = self._chroma_search(query_embedding, max(top_k * 2, top_k), cat_filter)
            elif self._db_type == "qdrant":
                results = self._qdrant_search(query_embedding, max(top_k * 2, top_k), cat_filter)
            else:
                results = self._local_search(query_embedding, top_k, cat_filter, query_text=query_text)
                return results

            if query_text and results:
                for r in results:
                    lex = self._lexical_score(query_text, f"{r.get('nama_regulasi', '')} {r.get('content', '')}")
                    r["relevance_score"] = min(1.0, 0.55 * r["relevance_score"] + 0.45 * lex)
                results.sort(key=lambda x: x["relevance_score"], reverse=True)
            return results[:top_k]
        except Exception as e:
            logger.error(f"search_regulations failed: {e}")
            return []

    @staticmethod
    def _cosine_similarity(a: List[float], b: List[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        if na == 0.0 or nb == 0.0:
            return 0.0
        return max(0.0, dot / (na * nb))

    _STOPWORDS_ID = {
        "yang", "dan", "di", "ke", "dari", "pada", "dengan", "untuk", "atau",
        "adalah", "ini", "itu", "pasien", "mengeluh", "keluhan", "sejak", "hari",
        "tidak", "ada", "sudah", "bisa", "oleh", "dalam", "sebagai", "jika", "bila",
    }

    @classmethod
    def _lexical_score(cls, query_text: str, doc_text: str) -> float:
        """Compute Indonesian medical keyword + bigram overlap score in [0, 1]."""
        if not query_text or not doc_text:
            return 0.0
        q_tokens = [t for t in re.findall(r"[a-z0-9]+", query_text.lower()) if len(t) >= 2 and t not in cls._STOPWORDS_ID]
        if not q_tokens:
            return 0.0
        doc_lower = doc_text.lower()
        d_tokens = set(re.findall(r"[a-z0-9]+", doc_lower))

        unique_q = list(dict.fromkeys(q_tokens))
        token_hits = sum(1 for t in unique_q if t in d_tokens or (len(t) >= 4 and t in doc_lower))
        token_ratio = token_hits / len(unique_q)

        q_bigrams = [f"{q_tokens[i]} {q_tokens[i+1]}" for i in range(len(q_tokens) - 1)]
        bigram_bonus = 0.0
        if q_bigrams:
            bi_hits = sum(1 for bg in q_bigrams if bg in doc_lower)
            bigram_bonus = min(0.35, (bi_hits / len(q_bigrams)) * 0.5)

        return min(1.0, token_ratio + bigram_bonus)

    def _local_search(
        self,
        query_embedding: List[float],
        top_k: int,
        kategoris: Optional[List[str]],
        query_text: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        col = self._local_store.get(self.REGULATION_COLLECTION, {})
        scored = []
        for item in col.values():
            if not item.get("is_active", True):
                continue
            if kategoris and item.get("kategori") not in kategoris:
                continue
            vec_score = self._cosine_similarity(query_embedding, item.get("embedding", []))
            if query_text:
                lex_score = self._lexical_score(query_text, f"{item.get('nama_regulasi', '')} {item.get('content', '')}")
                score = min(1.0, 0.45 * vec_score + 0.55 * lex_score)
            else:
                score = vec_score
            scored.append((score, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{
            "chunk_id": item["chunk_id"],
            "regulation_id": item.get("regulation_id", ""),
            "content": item["content"],
            "nama_regulasi": item.get("nama_regulasi", ""),
            "nomor_regulasi": item.get("nomor_regulasi", ""),
            "tahun": item.get("tahun", 0),
            "kategori": item.get("kategori", ""),
            "pasal": item.get("pasal", ""),
            "relevance_score": float(score),
        } for score, item in scored[:top_k]]

    def get_regulation_full_text(self, regulation_id: str) -> str:
        """Reassemble all chunks for a given regulation_id (useful for full PPK/CP context)."""
        self._lazy_init()
        if self._client is None or not regulation_id:
            return ""
        try:
            if self._db_type == "local":
                col = self._local_store.get(self.REGULATION_COLLECTION, {})
                parts = [item["content"] for item in col.values() if item.get("regulation_id") == regulation_id]
                return "\n\n".join(parts)
            elif self._db_type == "chroma":
                col = self._client.get_collection(self.REGULATION_COLLECTION)
                res = col.get(where={"regulation_id": regulation_id}, include=["documents"])
                return "\n\n".join(res.get("documents", []) or [])
        except Exception as e:
            logger.debug(f"get_regulation_full_text error: {e}")
        return ""

    def search_within_regulation(
        self,
        regulation_id: str,
        query_text: str,
        query_embedding: Optional[List[float]] = None,
        top_k: int = 6,
    ) -> List[Dict[str, Any]]:
        """Section-targeted search restricted to chunks of a single regulation_id."""
        self._lazy_init()
        if self._client is None or not regulation_id:
            return []
        try:
            items: List[Dict[str, Any]] = []
            if self._db_type == "local":
                col = self._local_store.get(self.REGULATION_COLLECTION, {})
                for item in col.values():
                    if item.get("regulation_id") == regulation_id and item.get("is_active", True):
                        items.append(item)
            elif self._db_type == "chroma":
                col = self._client.get_collection(self.REGULATION_COLLECTION)
                res = col.get(where={"regulation_id": regulation_id}, include=["documents", "metadatas"])
                docs = res.get("documents") or []
                metas = res.get("metadatas") or []
                for doc, meta in zip(docs, metas):
                    items.append({
                        "content": doc,
                        "nama_regulasi": (meta or {}).get("nama_regulasi", ""),
                        "pasal": (meta or {}).get("pasal", ""),
                    })
            elif self._db_type == "qdrant":
                from qdrant_client.models import Filter, FieldCondition, MatchValue
                points, _ = self._client.scroll(
                    collection_name=self.REGULATION_COLLECTION,
                    scroll_filter=Filter(
                        must=[FieldCondition(key="regulation_id", match=MatchValue(value=regulation_id))]
                    ),
                    limit=256,
                    with_payload=True,
                    with_vectors=False,
                )
                for pt in points:
                    if isinstance(pt.payload, dict):
                        items.append(pt.payload)

            scored = []
            for item in items:
                content = item.get("content", "")
                lex = self._lexical_score(query_text, content)
                if query_embedding and item.get("embedding"):
                    vec = self._cosine_similarity(query_embedding, item["embedding"])
                    score = 0.35 * vec + 0.65 * lex
                else:
                    score = lex
                if score > 0.0:
                    scored.append((score, item))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [
                {
                    "content": item.get("content", ""),
                    "pasal": item.get("pasal", ""),
                    "score": float(score),
                }
                for score, item in scored[:top_k]
            ]
        except Exception as e:
            logger.debug(f"search_within_regulation error: {e}")
            return []

    def _chroma_search(self, query_embedding: List[float], top_k: int, kategoris: Optional[List[str]]) -> List[Dict[str, Any]]:
        try:
            col = self._client.get_collection(self.REGULATION_COLLECTION)
        except Exception:
            return []

        count = col.count()
        if count == 0:
            return []

        if kategoris and len(kategoris) == 1:
            where = {"$and": [{"is_active": "True"}, {"kategori": kategoris[0]}]}
        elif kategoris and len(kategoris) > 1:
            where = {"$and": [{"is_active": "True"}, {"kategori": {"$in": kategoris}}]}
        else:
            where = {"is_active": "True"}

        results = col.query(
            query_embeddings=[query_embedding],
            n_results=min(top_k, count),
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        output = []
        if results["ids"] and results["ids"][0]:
            for i, doc_id in enumerate(results["ids"][0]):
                meta = results["metadatas"][0][i]
                distance = results["distances"][0][i]
                output.append({
                    "chunk_id": doc_id,
                    "regulation_id": meta.get("regulation_id", ""),
                    "content": results["documents"][0][i],
                    "nama_regulasi": meta.get("nama_regulasi", ""),
                    "nomor_regulasi": meta.get("nomor_regulasi", ""),
                    "tahun": meta.get("tahun", 0),
                    "kategori": meta.get("kategori", ""),
                    "pasal": meta.get("pasal", ""),
                    "relevance_score": max(0.0, 1.0 - distance),
                })
        return output

    def _qdrant_search(self, query_embedding: List[float], top_k: int, kategoris: Optional[List[str]]) -> List[Dict[str, Any]]:
        from qdrant_client.models import Filter, FieldCondition, MatchAny, MatchValue
        query_filter = None
        if kategoris and len(kategoris) == 1:
            query_filter = Filter(must=[FieldCondition(key="kategori", match=MatchValue(value=kategoris[0]))])
        elif kategoris and len(kategoris) > 1:
            query_filter = Filter(must=[FieldCondition(key="kategori", match=MatchAny(any=kategoris))])

        results = self._client.search(
            collection_name=self.REGULATION_COLLECTION,
            query_vector=query_embedding,
            limit=top_k,
            query_filter=query_filter,
        )
        return [{
            "chunk_id": r.payload.get("chunk_id", str(r.id)),
            "regulation_id": r.payload.get("regulation_id", ""),
            "content": r.payload.get("content", ""),
            "nama_regulasi": r.payload.get("nama_regulasi", ""),
            "nomor_regulasi": r.payload.get("nomor_regulasi", ""),
            "tahun": r.payload.get("tahun", 0),
            "kategori": r.payload.get("kategori", ""),
            "pasal": r.payload.get("pasal", ""),
            "relevance_score": r.score,
        } for r in results]

    def get_collection_count(self, collection_name: str) -> int:
        self._lazy_init()
        if self._client is None:
            return 0
        try:
            if self._db_type == "chroma":
                col = self._client.get_collection(collection_name)
                return col.count()
            elif self._db_type == "qdrant":
                info = self._client.get_collection(collection_name)
                return info.points_count or 0
            else:
                return len(self._local_store.get(collection_name, {}))
        except Exception:
            return 0

    def list_regulations(self) -> List[Dict[str, Any]]:
        """Return unique indexed regulations with chunk counts and metadata."""
        self._lazy_init()
        if self._client is None:
            return []

        grouped: Dict[str, Dict[str, Any]] = {}

        def _accumulate(meta: Dict[str, Any]):
            reg_id = str(meta.get("regulation_id") or meta.get("nama_regulasi") or "")
            if not reg_id:
                return
            is_active = meta.get("is_active", True)
            if isinstance(is_active, str):
                is_active = is_active.lower() != "false"
            if not is_active:
                return
            entry = grouped.get(reg_id)
            if entry is None:
                grouped[reg_id] = {
                    "regulation_id": reg_id,
                    "nama_regulasi": meta.get("nama_regulasi", "Tanpa Nama"),
                    "nomor_regulasi": meta.get("nomor_regulasi") or "",
                    "kategori": meta.get("kategori") or "",
                    "tahun": int(meta.get("tahun") or 0) or None,
                    "chunk_count": 1,
                    "is_sample": reg_id.startswith("sample-reg-"),
                    "hyura_ready": (meta.get("kategori") or "") in {"ppk", "pnpk", "clinical_pathway"},
                }
            else:
                entry["chunk_count"] += 1

        try:
            if self._db_type == "local":
                col = self._local_store.get(self.REGULATION_COLLECTION, {})
                for item in col.values():
                    _accumulate(item)
            elif self._db_type == "chroma":
                col = self._client.get_collection(self.REGULATION_COLLECTION)
                res = col.get(include=["metadatas"])
                for meta in res.get("metadatas") or []:
                    if isinstance(meta, dict):
                        _accumulate(meta)
            elif self._db_type == "qdrant":
                offset = None
                while True:
                    points, offset = self._client.scroll(
                        collection_name=self.REGULATION_COLLECTION,
                        limit=256,
                        offset=offset,
                        with_payload=True,
                        with_vectors=False,
                    )
                    for pt in points:
                        if isinstance(pt.payload, dict):
                            _accumulate(pt.payload)
                    if offset is None:
                        break
        except Exception as e:
            logger.warning(f"list_regulations error: {e}")
            return []

        # Put user-uploaded documents first, then sample regulations
        regs = list(grouped.values())
        regs.sort(key=lambda r: (r["is_sample"], (r["nama_regulasi"] or "").lower()))
        return regs

    def delete_regulation(self, regulation_id: str) -> int:
        """Delete all indexed chunks belonging to regulation_id. Returns deleted chunk count."""
        self._lazy_init()
        if self._client is None or not regulation_id:
            return 0
        try:
            if self._db_type == "local":
                col = self._local_store.get(self.REGULATION_COLLECTION, {})
                to_remove = [
                    cid for cid, item in col.items()
                    if item.get("regulation_id") == regulation_id
                ]
                for cid in to_remove:
                    col.pop(cid, None)
                if to_remove:
                    self._save_local_store()
                return len(to_remove)
            elif self._db_type == "chroma":
                col = self._client.get_collection(self.REGULATION_COLLECTION)
                res = col.get(where={"regulation_id": regulation_id})
                ids = res.get("ids") or []
                if ids:
                    col.delete(ids=ids)
                return len(ids)
            elif self._db_type == "qdrant":
                from qdrant_client.models import Filter, FieldCondition, MatchValue
                self._client.delete(
                    collection_name=self.REGULATION_COLLECTION,
                    points_selector=Filter(
                        must=[FieldCondition(key="regulation_id", match=MatchValue(value=regulation_id))]
                    ),
                )
                return 1
        except Exception as e:
            logger.error(f"delete_regulation failed: {e}")
        return 0


# Singletons
embedding_manager = EmbeddingManager()
vector_db = VectorDBManager()
