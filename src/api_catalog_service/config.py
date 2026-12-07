from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from api_catalog_service.domain.catalog import RAW_MARKER_RE

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEV_PUBLISH_DEFAULT = "dev-catalog-publish-token-change-in-prod-32b"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_mode: Literal["dev", "prod"] = Field(default="dev")
    catalog_storage_dir: Path = Field(default=Path("sample-catalog"))
    catalog_domains_subdir: str = Field(default="")
    catalog_raw_marker: str = Field(default="raw")
    catalog_expose_integrations: bool = Field(default=False)
    catalog_publish_token: str = Field(default=DEV_PUBLISH_DEFAULT)
    catalog_reload_token: str = Field(default="")
    catalog_read_token: str = Field(default="")
    api_host: str = Field(default="127.0.0.1")
    api_port: int = Field(default=8003)
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    @model_validator(mode="after")
    def validate_security_posture(self) -> "Settings":
        if "*" in self.cors_origin_list:
            raise ValueError("CORS_ORIGINS non può contenere wildcard '*'.")
        marker = self.catalog_raw_marker.strip()
        if not RAW_MARKER_RE.fullmatch(marker):
            raise ValueError(
                "CATALOG_RAW_MARKER non valido: ammessi solo [a-zA-Z0-9_-], lunghezza 1..32."
            )
        self.catalog_raw_marker = marker
        if self.app_mode == "prod":
            pub = self.catalog_publish_token.strip()
            read = self.catalog_read_token.strip()
            reload_tok = self.catalog_reload_token.strip()
            if not pub or pub == DEV_PUBLISH_DEFAULT or len(pub) < 32:
                raise ValueError(
                    "CATALOG_PUBLISH_TOKEN obbligatorio (>= 32 caratteri, non default dev) in modalità prod."
                )
            if not read or len(read) < 32:
                raise ValueError(
                    "CATALOG_READ_TOKEN obbligatorio (>= 32 caratteri) in modalità prod."
                )
            if read == pub:
                raise ValueError(
                    "CATALOG_READ_TOKEN e CATALOG_PUBLISH_TOKEN devono essere distinti in modalità prod."
                )
            if reload_tok:
                if len(reload_tok) < 32 or reload_tok == DEV_PUBLISH_DEFAULT:
                    raise ValueError(
                        "CATALOG_RELOAD_TOKEN deve avere almeno 32 caratteri (non default dev) in modalità prod."
                    )
                if reload_tok in {pub, read}:
                    raise ValueError(
                        "CATALOG_RELOAD_TOKEN deve essere distinto da CATALOG_PUBLISH_TOKEN e CATALOG_READ_TOKEN in modalità prod."
                    )
        return self

    def resolve_storage_dir(self) -> Path:
        if self.catalog_storage_dir.is_absolute():
            return self.catalog_storage_dir
        return PROJECT_ROOT / self.catalog_storage_dir

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
