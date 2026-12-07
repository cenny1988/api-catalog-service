# API Catalog Service

Microservizio REST e CLI per il **catalogo centralizzato e la governance** delle API aziendali (OpenAPI 3.0 + estensioni AWS API Gateway), progettato con architettura esagonale (`CatalogStoragePort`) e pubblicazione federata (`POST /v1/publish`).

Completamente agnostico rispetto a MCP e AI: può essere interrogato da Developer Portal Web, pipeline CI/CD, script interni e dal connettore separato [`api-catalog-mcp-server`](https://github.com/cenny1988/api-catalog-mcp-server).

## Avvio rapido

```bash
uv sync --python 3.12
uv run api-catalog serve --port 8003
```

## Endpoint principali

- `GET /v1/health`
- `GET /v1/domains`, `GET /v1/domains/{domain}/apis`, `GET /v1/domains/{domain}/openapi`
- `GET /v1/search?query=...&domain=...&limit=25`
- `GET /v1/operations/details`, `GET /v1/operations/by-id/{operation_id}`, `GET /v1/operations/authorization`
- `GET /v1/roles`, `GET /v1/roles/apis?role=...`, `GET /v1/roles/{role}/apis`
- `GET /v1/governance`
- `POST /v1/publish` (Bearer `CATALOG_PUBLISH_TOKEN` obbligatorio)
- `POST /v1/reload` (Bearer `CATALOG_RELOAD_TOKEN` se configurato, altrimenti `CATALOG_PUBLISH_TOKEN`)

## Variabili d'ambiente principali

| Variabile | Default | Descrizione |
|---|---|---|
| `APP_MODE` | `dev` | `dev` oppure `prod` (in `prod` disabilita `/docs`, `/redoc`, `/openapi.json`, abilita HSTS e impone token distinti `>= 32` caratteri) |
| `CATALOG_EXPOSE_INTEGRATIONS` | `false` | Se `false` (default sicuro), nasconde `integration`, `authorizer_uri`, `provider_arns` e `resource_policy` |
| `CATALOG_PUBLISH_TOKEN` | `dev-catalog-publish-token-change-in-prod-32b` | Bearer token per `POST /v1/publish` |
| `CATALOG_RELOAD_TOKEN` | `""` | Bearer token least-privilege dedicato a `POST /v1/reload` |
| `CATALOG_READ_TOKEN` | `""` | Bearer token per gli endpoint `GET /v1/*` (obbligatorio in `prod`) |

## Governance CI/CD Quality Gate

```bash
uv run api-catalog governance --storage-dir sample-catalog --fail-on-issues
```

## Test

```bash
uv run pytest -v
```
