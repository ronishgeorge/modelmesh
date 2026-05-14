"""Centralized configuration loaded from environment variables.

All settings are namespaced under the ``MODELMESH_`` prefix so they can
safely coexist with other services in the same process / container.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
    _HAS_PYDANTIC_SETTINGS = True
except ImportError:  # pragma: no cover - fall back for minimal envs
    from pydantic import BaseModel as BaseSettings  # type: ignore

    SettingsConfigDict = dict  # type: ignore
    _HAS_PYDANTIC_SETTINGS = False


class Settings(BaseSettings):
    """Runtime configuration. Read once at startup and cached."""

    # --- core ---
    environment: str = "development"
    log_level: str = "INFO"
    service_name: str = "modelmesh"
    enable_metrics: bool = True

    # --- storage ---
    database_url: str = "sqlite:///./modelmesh.db"
    artifact_dir: str = "./artifacts"

    # --- cache ---
    redis_url: Optional[str] = None
    cache_ttl_seconds: int = 300
    cache_max_keys: int = 10_000

    # --- batching ---
    batch_max_size: int = 32
    batch_max_wait_ms: int = 10

    # --- reliability ---
    circuit_failure_threshold: int = 5
    circuit_recovery_seconds: int = 30
    retry_max_attempts: int = 3
    retry_initial_backoff_ms: int = 50

    # --- canary ---
    canary_window_size: int = 100
    canary_default_threshold: float = 0.10  # 10% error rate
    canary_min_samples_for_decision: int = 20

    # --- drift ---
    drift_window_size: int = 1000
    drift_psi_threshold: float = 0.2

    if _HAS_PYDANTIC_SETTINGS:
        model_config = SettingsConfigDict(  # type: ignore[misc]
            env_prefix="MODELMESH_",
            env_file=".env",
            env_file_encoding="utf-8",
            case_sensitive=False,
            extra="ignore",
        )

    def artifact_path(self) -> Path:
        p = Path(self.artifact_dir).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance.

    Cached so that import-time changes to the environment do not silently
    create a parallel configuration in different modules.
    """
    return Settings()


def reload_settings() -> Settings:
    """Force a reload of the settings singleton (useful in tests)."""
    get_settings.cache_clear()
    return get_settings()
