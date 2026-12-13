# Contracts

## Endpoint REST (`/v1/*`)

Tutte le risposte sono JSON salvo `/v1/domains/{domain}/openapi`; gli errori usano RFC 7807 `application/problem+json` (`{type, title, status, detail, instance}`).

| Metodo | Path | Auth | Parametri / Body | Risposta (`200`) |
|---|---|---|---|---|
| `GET` | `/v1/health` | Nessuna | - | `{"status": "ok"}` |
| `GET` | `/v1/domains` | Read Bearer | - | `list[DomainInfo]` |
| `GET` | `/v1/domains/{domain}/apis` | Read Bearer | path: `domain` | `DomainInfo` + `operations: list[OperationBrief]` |
| `GET` | `/v1/domains/{domain}/openapi` | Read Bearer | path: `domain` | `application/yaml; charset=utf-8` (spec pubblica raw) |
| `GET` | `/v1/search` | Read Bearer | query: `query=""`, `domain?`, `limit=25` (`1..100`) | `list[OperationBrief]` |
| `GET` | `/v1/operations/details` | Read Bearer | query: `domain`, `method`, `path` | `OperationDetails` (`integration` solo se `CATALOG_EXPOSE_INTEGRATIONS=true`) |
| `GET` | `/v1/operations/by-id/{operation_id}` | Read Bearer | path: `operation_id` | `OperationDetails` |
| `GET` | `/v1/operations/authorization` | Read Bearer | query: `domain`, `method`, `path` | `{operation, domain, public, alternatives, scopes, roles, role_extensions, api_key_required, api_key_source}` |
| `GET` | `/v1/roles` | Read Bearer | query: `domain?` | `dict[role_name, operations_count]` |
| `GET` | `/v1/roles/apis` | Read Bearer | query: `role`, `domain?` | `list[OperationBrief]` |
| `GET` | `/v1/roles/{role:path}/apis` | Read Bearer | path: `role`, query: `domain?` | `list[OperationBrief]` |
| `GET` | `/v1/governance` | Read Bearer | query: `domain?` | `{summary, details, load_errors}` |
| `POST` | `/v1/publish` | Publish Bearer | `PublishDomainRequest`: `domain`, `public_openapi_yaml`, `raw_openapi_yaml?`, `fail_on_governance_issues=false` | `{ok: true, domain, written_files, governance}` |
| `POST` | `/v1/reload` | Reload Bearer (fallback Publish) | - | `{domains, errors}` |

### Codici errore (`application/problem+json`)

- `401`: Bearer header mancante/vuoto (o read token mancante in `prod`).
- `403`: Bearer token non valido o token write/reload disabilitato.
- `404`: dominio, operazione, `operationId` o spec pubblica non trovati.
- `413`: body HTTP `> 5 MiB` (`https://api-catalog.example/problems/payload-too-large`).
- `422`: validazione fallita (`ValueError`, `RequestValidationError` sanitizzata) oppure `GovernanceGateError` (`https://api-catalog.example/problems/governance-gate-failed` con report `governance` completo).

## CLI (`api-catalog`)

- `api-catalog serve [--host TEXT] [--port INT]`
- `api-catalog governance [--storage-dir PATH] [--domain TEXT] [--fail-on-issues]` (stampa JSON su `stdout`; exit `1` su dominio sconosciuto o con `--fail-on-issues` se `blocking_issues > 0`).

## Eventi asincroni

Nessun evento pubblicato o consumato su broker.

## Variabili d'ambiente (`config.py`)

| Variabile | Default | Note |
|---|---|---|
| `APP_MODE` | `dev` | `dev` \| `prod` |
| `CATALOG_STORAGE_DIR` | `sample-catalog` | Path relativi risolti rispetto a `PROJECT_ROOT` |
| `CATALOG_DOMAINS_SUBDIR` | `""` | Sottodirectory opzionale dentro `CATALOG_STORAGE_DIR` |
| `CATALOG_RAW_MARKER` | `raw` | Regex `^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}\Z` |
| `CATALOG_EXPOSE_INTEGRATIONS` | `false` | Abilita esposizione integrazioni AWS / ARN / resource policy |
| `CATALOG_PUBLISH_TOKEN` | `dev-catalog-publish-token-change-in-prod-32b` | Token publish (`>= 32` e non default in `prod`) |
| `CATALOG_RELOAD_TOKEN` | `""` | Token dedicato least-privilege per `POST /v1/reload` |
| `CATALOG_READ_TOKEN` | `""` | Opzionale in `dev`; obbligatorio `>= 32` e distinto in `prod` |
| `API_HOST` / `API_PORT` | `127.0.0.1` / `8003` | Bind server FastAPI |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Lista CSV; `*` vietato |
