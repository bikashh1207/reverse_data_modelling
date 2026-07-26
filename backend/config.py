"""Application settings, loaded from environment variables or a .env file."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Claude (phase 3) ---
    anthropic_api_key: str | None = None
    claude_model: str = "claude-sonnet-4-6"
    claude_ldm_max_tokens: int = 8192
    claude_cdm_max_tokens: int = 4096

    # --- Storage ---
    # SQLite holds glossary terms and generated models only. Service-account
    # credentials are never written here; see services/session_store.py.
    database_path: Path = BASE_DIR / "data" / "sessions.db"
    log_dir: Path = BASE_DIR / "logs"

    # --- Local data for offline profiling ---
    # `data_dir` is the only directory the CSV profiler will read from. A
    # request may name a subdirectory of it, but nothing outside it, so the
    # profiling endpoint cannot be turned into a general file-read primitive.
    data_dir: Path = BASE_DIR / "data"
    demo_data_dir: Path = BASE_DIR / "data" / "demo"

    # --- Sessions ---
    # A session pins a live BigQuery client (and therefore a decrypted private
    # key) in memory. Keep the window short.
    session_ttl_seconds: int = 3600

    # --- CORS ---
    # Vite dev server defaults.
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # --- Introspection limits ---
    # Guards against someone pointing this at a 5,000-table dataset and waiting
    # for 5,000 sequential metadata round-trips.
    max_tables_per_pdm: int = 200


settings = Settings()
