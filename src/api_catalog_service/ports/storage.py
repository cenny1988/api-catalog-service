from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class StoredSpecDocument:
    relative_path: str
    content: str


class CatalogStoragePort(Protocol):
    def list_domains(self) -> list[str]: ...

    def load_domain_specs(self, domain: str) -> list[StoredSpecDocument]: ...

    def read_public_openapi_text(self, domain: str) -> str: ...

    def save_domain_specs(
        self,
        domain: str,
        *,
        public_openapi_yaml: str,
        raw_openapi_yaml: str | None = None,
    ) -> list[str]: ...
