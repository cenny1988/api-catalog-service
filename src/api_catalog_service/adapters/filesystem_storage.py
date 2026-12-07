from __future__ import annotations

import os
import tempfile
from pathlib import Path

from api_catalog_service.domain.catalog import (
    DOMAIN_NAME_RE,
    RAW_MARKER_RE,
    validate_domain_name,
)
from api_catalog_service.ports.storage import StoredSpecDocument


class FilesystemCatalogStorage:
    def __init__(
        self,
        storage_dir: Path | str,
        *,
        domains_subdir: str = "",
        raw_marker: str = "raw",
    ) -> None:
        marker = raw_marker.strip()
        if not RAW_MARKER_RE.fullmatch(marker):
            raise ValueError(
                f"raw_marker '{raw_marker}' non valido: ammessi solo [a-zA-Z0-9_-], lunghezza 1..32."
            )
        self.root_dir = Path(storage_dir).expanduser().resolve()
        self.base_dir = (self.root_dir / domains_subdir).resolve() if domains_subdir else self.root_dir
        if not self.base_dir.is_relative_to(self.root_dir):
            raise ValueError(f"domains_subdir '{domains_subdir}' esce da storage_dir.")
        self.raw_marker = marker.lower()

    def _safe_domain_dir(self, domain: str) -> Path:
        clean = validate_domain_name(domain)
        target = (self.base_dir / clean).resolve()
        if target.parent != self.base_dir:
            raise ValueError(f"Path traversal rilevato per il dominio '{domain}'.")
        return target

    def _safe_yaml_files(self, domain_dir: Path) -> list[Path]:
        candidates = sorted(list(domain_dir.rglob("*.yaml")) + list(domain_dir.rglob("*.yml")))
        safe: list[Path] = []
        for f in candidates:
            if f.is_symlink() or not f.is_file():
                continue
            resolved = f.resolve()
            if not resolved.is_relative_to(domain_dir):
                continue
            safe.append(resolved)
        return safe

    def list_domains(self) -> list[str]:
        if not self.base_dir.is_dir():
            return []
        return sorted(
            p.name
            for p in self.base_dir.iterdir()
            if not p.is_symlink()
            and p.is_dir()
            and not p.name.startswith(".")
            and DOMAIN_NAME_RE.fullmatch(p.name.lower())
        )

    def load_domain_specs(self, domain: str) -> list[StoredSpecDocument]:
        domain_dir = self._safe_domain_dir(domain)
        if not domain_dir.is_dir():
            raise KeyError(f"Dominio '{domain}' non trovato nello storage.")
        docs: list[StoredSpecDocument] = []
        for resolved in self._safe_yaml_files(domain_dir):
            docs.append(
                StoredSpecDocument(
                    relative_path=str(resolved.relative_to(domain_dir)),
                    content=resolved.read_text(encoding="utf-8"),
                )
            )
        return docs

    def read_public_openapi_text(self, domain: str) -> str:
        domain_dir = self._safe_domain_dir(domain)
        if not domain_dir.is_dir():
            raise KeyError(f"Dominio '{domain}' non trovato.")
        files = self._safe_yaml_files(domain_dir)
        public_file = next(
            (f for f in files if self.raw_marker not in str(f.relative_to(domain_dir)).lower()),
            None,
        )
        if public_file is None:
            raise KeyError(f"Specifica OpenAPI pubblica non trovata per dominio '{domain}'.")
        return public_file.read_text(encoding="utf-8")

    def _atomic_write_text(self, target: Path, content: str) -> None:
        if not target.parent.resolve().is_relative_to(self.base_dir):
            raise ValueError(f"Percorso di scrittura non consentito fuori da base_dir: '{target}'.")
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.parent.resolve().is_relative_to(self.base_dir):
            raise ValueError(f"Percorso di scrittura non consentito fuori da base_dir: '{target}'.")
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def save_domain_specs(
        self,
        domain: str,
        *,
        public_openapi_yaml: str,
        raw_openapi_yaml: str | None = None,
    ) -> list[str]:
        domain_dir = self._safe_domain_dir(domain)
        written: list[str] = []
        public_path = domain_dir / "openapi.yaml"
        self._atomic_write_text(public_path, public_openapi_yaml)
        written.append("openapi.yaml")

        raw_path = domain_dir / self.raw_marker / "openapi.yaml"
        if raw_openapi_yaml is not None:
            self._atomic_write_text(raw_path, raw_openapi_yaml)
            written.append(f"{self.raw_marker}/openapi.yaml")
        elif raw_path.exists() and not raw_path.is_symlink() and raw_path.resolve().is_relative_to(domain_dir):
            raw_path.unlink()
        return written
