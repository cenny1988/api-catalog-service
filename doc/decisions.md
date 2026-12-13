# Decisions

## ADR-0001: Isolamento spec `raw/` e policy repository pubblico

Riferimento: [ADR - Isolamento Spec raw AWS e Policy Repo Pubblici (Opzione A)](https://app.notion.com/p/4341247bcc5781cf85f5f8d3120f0b24) su Notion Dev Hub (`Wiki & Docs`, Stato: `Proposed`, 2026-12-07).

- **Decisione pianificata (Opzione A):** mantenere il repo pubblico privo di spec `raw/` AWS API Gateway rimuovendo `sample-catalog/{spaces,users}/raw/openapi.yaml`, spostando fixture sintetiche `raw` sotto `tests/`, aggiungendo `sample-catalog/**/raw/` a `.gitignore`, introducendo un test automatico che vieta `x-amazon-apigateway*` in `sample-catalog/` e implementando `S3CatalogStorage(CatalogStoragePort)` in Fase 3 con IAM separati tra `public/` e `raw/`.
- **Stato attuale:** proposta non ancora eseguita (`sample-catalog/*/raw/openapi.yaml` sono tuttora presenti e usati dai test).

## Regole MUST

- **MUST** mantenere `domain/catalog.py` privo di import `fastapi` o `mcp` (verificato da test AST) e far passare ogni persistence da `CatalogStoragePort`.
- **MUST** rifiutare `x-amazon-apigateway*` in `public_openapi_yaml` su `POST /v1/publish` e non fare mai fallback su file `raw` in `read_public_openapi_text`.
- **MUST** mantenere `CATALOG_EXPOSE_INTEGRATIONS=false` di default.
- **MUST** applicare in `APP_MODE=prod`: disabilitazione `/docs`/`/redoc`/`/openapi.json`, HSTS, divieto CORS `*` e token distinti `>= 32` caratteri (`CATALOG_READ_TOKEN`, `CATALOG_PUBLISH_TOKEN`, opzionale `CATALOG_RELOAD_TOKEN`).
- **MUST** applicare scritture atomiche (`mkstemp` + `fsync` + `os.replace`), blocco symlink/path-traversal, limiti YAML (`32` alias / `20_000` nodi), cap body `5 MiB` ed errori RFC 7807 senza echo dell'input utente.
- **MUST** mantenere aggiornati i file canonici `/doc` a ogni modifica funzionale (verificato da `.github/workflows/doc-gate.yml`).
