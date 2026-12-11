"""
Healthcare AI OS - Core Configuration
Centralized settings management using Pydantic Settings
"""

from functools import lru_cache
from typing import List, Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Healthcare AI OS"
    app_version: str = "1.0.0"
    app_env: Literal["development", "staging", "production"] = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    debug: bool = True
    secret_key: str = "dev-secret-key-change-in-production-minimum-32-chars"

    # Database
    database_url: str = "postgresql+asyncpg://healthcare_user:healthcare_pass@localhost:5432/healthcare_ai"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "healthcare_ai"
    postgres_user: str = "healthcare_user"
    postgres_password: str = "healthcare_pass"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    redis_host: str = "localhost"
    redis_port: int = 6379

    # Vector DB
    vector_db_type: Literal["chroma", "qdrant"] = "chroma"
    chroma_host: str = "localhost"
    chroma_port: int = 8001
    chroma_persist_dir: str = "./data/chroma"
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_api_key: str = ""

    # Ollama / LLM
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout: int = 120
    ollama_max_tokens: int = 4096

    # Embedding
    embedding_model: str = "BAAI/bge-m3"
    embedding_device: str = "cpu"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"

    # OCR
    ocr_engine: str = "paddleocr"
    ocr_language: str = "id"
    ocr_gpu: bool = False

    # File Storage
    upload_dir: str = "./data/uploads"
    output_dir: str = "./data/outputs"
    regulations_dir: str = "./data/regulations"
    max_upload_size_mb: int = 50

    # JWT
    jwt_secret_key: str = "jwt-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 480
    jwt_refresh_token_expire_days: int = 30

    # CORS
    cors_origins: List[str] = [
        "http://localhost:3000",
        "http://localhost:8501",
        "http://localhost:8000",
        "http://192.168.30.9",
    ]
    ehos_bridge_api_key: str = "ehos-pusura-bridge-2026"

    # Logging
    log_level: str = "INFO"
    log_file: str = "./logs/healthcare_ai.log"

    # Celery
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Chunking
    chunk_size: int = 512
    chunk_overlap: int = 64
    retrieval_top_k: int = 10
    rerank_top_k: int = 5

    # Audit Thresholds
    audit_max_missing_evidence_threshold: int = 3
    claim_risk_high_threshold: float = 0.7
    claim_risk_medium_threshold: float = 0.4

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def database_url_sync(self) -> str:
        """Synchronous database URL for Alembic migrations"""
        return self.database_url.replace(
            "postgresql+asyncpg://", "postgresql+psycopg2://"
        )


@lru_cache()
def get_settings() -> Settings:
    """Cache settings instance - loaded once at startup"""
    return Settings()


settings = get_settings()
