from __future__ import annotations

import threading
from typing import Any

from api_catalog_service.domain.catalog import (
    Catalog,
    contains_aws_ext,
    safe_yaml_load,
    validate_domain_name,
)
from api_catalog_service.ports.storage import CatalogStoragePort, StoredSpecDocument


class GovernanceGateError(ValueError):
    def __init__(self, message: str, report: dict[str, Any]) -> None:
        super().__init__(message)
        self.report = report


class _InMemorySingleDomainStorage:
    def __init__(
        self,
        domain: str,
        public_yaml: str,
        raw_yaml: str | None,
        *,
        raw_marker: str = "raw",
    ) -> None:
        self._domain = domain
        self._docs = [StoredSpecDocument("openapi.yaml", public_yaml)]
        if raw_yaml is not None:
            self._docs.append(StoredSpecDocument(f"{raw_marker}/openapi.yaml", raw_yaml))

    def list_domains(self) -> list[str]:
        return [self._domain]

    def load_domain_specs(self, domain: str) -> list[StoredSpecDocument]:
        return list(self._docs) if domain == self._domain else []

    def read_public_openapi_text(self, domain: str) -> str:
        return self._docs[0].content

    def save_domain_specs(
        self,
        domain: str,
        *,
        public_openapi_yaml: str,
        raw_openapi_yaml: str | None = None,
    ) -> list[str]:
        return []


class CatalogService:
    def __init__(
        self,
        storage: CatalogStoragePort,
        *,
        raw_marker: str = "raw",
        expose_integrations: bool = False,
    ) -> None:
        self.storage = storage
        self.raw_marker = raw_marker
        self.expose_integrations = expose_integrations
        self._lock = threading.RLock()
        self._catalog = Catalog(storage, raw_marker=raw_marker).load()

    def reload(self) -> dict[str, Any]:
        with self._lock:
            self._catalog.load()
            return {"domains": list(self._catalog.domains), "errors": list(self._catalog.errors)}

    def list_domains(self) -> list[dict[str, Any]]:
        with self._lock:
            return [d.info() for d in self._catalog.domains.values()]

    def list_apis(self, domain: str) -> dict[str, Any]:
        with self._lock:
            d = self._catalog.get_domain(domain)
            return {**d.info(), "operations": [o.brief() for o in d.operations.values()]}

    def search_apis(self, query: str, domain: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
        with self._lock:
            return self._catalog.search(query, domain, limit)

    def get_api_details(self, domain: str, method: str, path: str) -> dict[str, Any]:
        with self._lock:
            op = self._catalog.find_operation(domain, method, path)
            return op.details(expose_integrations=self.expose_integrations)

    def get_api_by_operation_id(self, operation_id: str) -> dict[str, Any]:
        with self._lock:
            op = self._catalog.find_by_operation_id(operation_id)
            if not op:
                raise KeyError(f"operationId '{operation_id}' non trovato.")
            return op.details(expose_integrations=self.expose_integrations)

    def get_api_authorization(self, domain: str, method: str, path: str) -> dict[str, Any]:
        with self._lock:
            op = self._catalog.find_operation(domain, method, path)
            return {
                "operation": op.key,
                "domain": op.domain,
                **op.authorization(expose_integrations=self.expose_integrations),
            }

    def find_apis_by_role(self, role: str, domain: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return self._catalog.find_by_role(role, domain)

    def list_roles(self, domain: str | None = None) -> dict[str, int]:
        with self._lock:
            return self._catalog.list_roles(domain)

    def governance_report(self, domain: str | None = None) -> dict[str, Any]:
        with self._lock:
            return self._catalog.governance_report(domain)

    def read_public_openapi_text(self, domain: str) -> str:
        with self._lock:
            d = self._catalog.get_domain(domain)
            return self.storage.read_public_openapi_text(d.name)

    def publish_domain(
        self,
        domain: str,
        *,
        public_openapi_yaml: str,
        raw_openapi_yaml: str | None = None,
        fail_on_governance_issues: bool = False,
    ) -> dict[str, Any]:
        normalized = validate_domain_name(domain)
        try:
            public_doc = safe_yaml_load(public_openapi_yaml)
        except Exception as exc:
            raise ValueError(f"YAML pubblico non valido: {exc}") from exc
        if not isinstance(public_doc, dict) or not isinstance(public_doc.get("paths"), dict):
            raise ValueError(
                "La specifica OpenAPI pubblica deve essere un oggetto YAML con mappa 'paths'."
            )
        if contains_aws_ext(public_doc):
            raise ValueError(
                "La specifica OpenAPI pubblica non deve contenere estensioni x-amazon-apigateway-* (inseriscile in raw_openapi_yaml)."
            )

        if raw_openapi_yaml is not None:
            try:
                raw_doc = safe_yaml_load(raw_openapi_yaml)
            except Exception as exc:
                raise ValueError(f"YAML raw non valido: {exc}") from exc
            if not isinstance(raw_doc, dict) or not isinstance(raw_doc.get("paths"), dict):
                raise ValueError(
                    "La specifica OpenAPI raw deve essere un oggetto YAML con mappa 'paths'."
                )

        staging_catalog = Catalog(
            _InMemorySingleDomainStorage(
                normalized,
                public_openapi_yaml,
                raw_openapi_yaml,
                raw_marker=self.raw_marker,
            ),
            raw_marker=self.raw_marker,
        ).load()
        staging_report = staging_catalog.governance_report(normalized)
        blocking_issues = Catalog.blocking_issues_count(
            staging_report,
            require_integration=raw_openapi_yaml is not None,
        )
        if fail_on_governance_issues and blocking_issues > 0:
            raise GovernanceGateError(
                f"Governance gate fallito per dominio '{normalized}': {blocking_issues} problemi bloccanti.",
                staging_report,
            )

        with self._lock:
            written = self.storage.save_domain_specs(
                normalized,
                public_openapi_yaml=public_openapi_yaml,
                raw_openapi_yaml=raw_openapi_yaml,
            )
            self._catalog.load()
            info = self._catalog.get_domain(normalized).info()
            report = self._catalog.governance_report(normalized)
        return {
            "ok": True,
            "domain": info,
            "written_files": written,
            "governance": report["summary"],
        }
