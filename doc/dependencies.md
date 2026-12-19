# Dependencies

## Storage e servizi esterni

- **Database:** nessuno (storage su filesystem via `FilesystemCatalogStorage`; adapter S3 pianificato in ADR-0001 Fase 3 ma non implementato).
- **Servizi esterni chiamati:** nessuno (zero chiamate outbound).
- **Consumer noti:** `api-catalog-mcp-server`, `real-estate-crm-agent-poc` (CI publish via `POST /v1/publish`), Developer Portal web e pipeline CI/CD.

## Librerie principali (`pyproject.toml`)

- **Runtime:** `fastapi>=0.115.0`, `pydantic>=2.10.0`, `pydantic-settings>=2.7.0`, `pyyaml>=6.0`, `typer>=0.15.0`, `uvicorn>=0.34.0`.
- **Dev / Test:** `pytest>=8.3.0`, `httpx>=0.28.0`.
- **Build & packaging:** `hatchling`, Python `>=3.11`, `uv`, console script `api-catalog = "api_catalog_service.cli:app"`.

## Comandi locali

- Installazione: `uv sync --python 3.12`
- Avvio server: `uv run api-catalog serve --port 8003`
- Governance CLI: `uv run api-catalog governance --storage-dir sample-catalog --fail-on-issues`
- Test: `uv run pytest -v`

## CI/CD

- `.github/workflows/doc-gate.yml`: job bloccante `doc-gate` su `pull_request` (`main`, `master`, `develop`, `release/*`), `push` (`main`, `master`, `release/*`, tag `v*`), `workflow_call` e `workflow_dispatch`. Applica struttura chiusa `/doc` e richiede aggiornamento canonico su change di codice/config (salvo label `skip-doc-check` o trailer `Docs-Impact: none - <motivo>`).
- `.github/workflows/sync-notion.yml`: inoltra eventi PR e push verso `cenny1988/infra-dev-hub` (`sync-notion-tasks.yml`) tramite `secrets.DEV_HUB_DISPATCH_TOKEN`.
- Non è ancora presente un workflow CI dedicato per `pytest`/lint.
