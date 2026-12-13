# api-catalog-service

Servizio backend REST (FastAPI) e CLI (Typer) per catalogazione, discovery, governance e pubblicazione federata di specifiche OpenAPI 3.0 arricchite con estensioni AWS API Gateway (`x-amazon-apigateway-*`). Completamente agnostico rispetto a MCP e AI.

## Ruolo in piattaforma

- **Bounded Context:** API Catalog & OpenAPI/API Gateway Governance.
- **Consumer:** Developer Portal web, pipeline CI/CD (pubblicazione via `POST /v1/publish` o gate CLI `api-catalog governance`), script interni e il connettore MCP separato `api-catalog-mcp-server`.
- **Entità owned:** domini API (`Domain`), file OpenAPI archiviati (`SpecFile` pubblici e overlay `raw`), operazioni indicizzate (`Operation`) e report di governance.
- **Struttura del repo:**
  - `src/api_catalog_service/domain/catalog.py` - modello di dominio, parser YAML sicuro, `$ref` resolver, ricerca e motore di governance.
  - `src/api_catalog_service/ports/storage.py` - port `CatalogStoragePort` e `StoredSpecDocument`.
  - `src/api_catalog_service/adapters/filesystem_storage.py` - adapter `FilesystemCatalogStorage`.
  - `src/api_catalog_service/application/service.py` - facade `CatalogService`, `GovernanceGateError`, staging in-memory.
  - `src/api_catalog_service/api/` (`app.py`, `schemas.py`) - REST API FastAPI, middleware sicurezza, auth Bearer, errori RFC 7807.
  - `src/api_catalog_service/cli.py` - CLI Typer (`api-catalog serve`, `api-catalog governance`).
  - `src/api_catalog_service/config.py` - `Settings` Pydantic e validazione security posture.
  - `sample-catalog/{spaces,users}/` - specifiche OpenAPI di esempio.
  - `docs/adr/` - ADR-0001 (`Proposed`).
  - `.github/workflows/doc-gate.yml` - gate CI bloccante sui file canonici `/doc`.

| File | Contenuto |
|---|---|
| [domain.md](domain.md) | Bounded context, ubiquitous language, entità/aggregati, regole governance e invarianti |
| [architecture.md](architecture.md) | Architettura esagonale, storage filesystem, controlli di sicurezza e runtime |
| [contracts.md](contracts.md) | Endpoint REST `/v1/*`, errori RFC 7807, CLI `api-catalog` e variabili d'ambiente |
| [flows.md](flows.md) | Flussi di load/reload, publish federato con staging gate, ricerca e governance |
| [dependencies.md](dependencies.md) | Storage, librerie Python, comandi locali e workflow CI |
| [decisions.md](decisions.md) | ADR-0001 e regole MUST architetturali |
| [known-pitfalls.md](known-pitfalls.md) | Trappole operative note specifiche del repo |
