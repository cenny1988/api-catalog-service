# Architecture

## Stack tecnico

Python `>=3.11` (3.12 in sviluppo), FastAPI (`>=0.115.0`), Pydantic v2 + `pydantic-settings`, PyYAML, Typer, Uvicorn, packaging `hatchling` + `uv`, test con `pytest` + `httpx`.

## Layering esagonale

1. **Domain (`src/api_catalog_service/domain/catalog.py`):** indicizzazione, ricerca, estrazione autorizzazioni e motore di governance. Dipende solo da `ports/storage.py` e `yaml`.
2. **Ports (`src/api_catalog_service/ports/storage.py`):** protocollo `CatalogStoragePort` (`list_domains`, `load_domain_specs`, `read_public_openapi_text`, `save_domain_specs`).
3. **Adapters (`src/api_catalog_service/adapters/filesystem_storage.py`):** `FilesystemCatalogStorage` su filesystem locale.
4. **Application (`src/api_catalog_service/application/service.py`):** `CatalogService` coordina letture, reload e publish con pre-write staging gate sotto `threading.RLock`.
5. **Transport (`api/app.py`, `api/schemas.py`, `cli.py`):** REST server FastAPI (`create_app` factory) e CLI Typer (`api-catalog`).
6. **Config (`config.py`):** `Settings(BaseSettings)` cachata con `get_settings()` (`@lru_cache(maxsize=1)`).

## Persistence e storage

Nessun database: le specifiche vivono su filesystem in `<CATALOG_STORAGE_DIR>[/<CATALOG_DOMAINS_SUBDIR>]/<domain>/` (`openapi.yaml` e opzionale `<raw_marker>/openapi.yaml`) e vengono caricate in memoria all'avvio e dopo ogni publish/reload.

- **Scrittura atomica:** `tempfile.mkstemp` nella directory target -> `write` -> `flush` -> `os.fsync` -> `os.replace`.
- **Hardening path/symlink:** rifiuta directory dominio e file YAML symlink, ignora directory nascoste (`.`), verifica contenimento con `is_relative_to`.

## Controlli di sicurezza

- **Autenticazione Bearer (`hmac.compare_digest`):**
  - `require_read_auth` (`CATALOG_READ_TOKEN`): opzionale se vuoto in `dev`; obbligatorio `>= 32` caratteri in `prod`.
  - `require_publish_auth` (`CATALOG_PUBLISH_TOKEN`): sempre obbligatorio (`403` se vuoto).
  - `require_reload_auth`: usa `CATALOG_RELOAD_TOKEN` se impostato (least-privilege), altrimenti fallback su `CATALOG_PUBLISH_TOKEN`.
  - In `APP_MODE=prod`, `Settings.validate_security_posture` impone token `>= 32` caratteri, diversi dal default dev e mutualmente distinti tra read, publish e (se impostato) reload.
- **Redaction integrazioni:** `CATALOG_EXPOSE_INTEGRATIONS=false` (default) rimuove `integration`, `aws_authorizer.authorizer_uri`, `aws_authorizer.provider_arns` e `resource_policy` dalle risposte.
- **Hardening HTTP & prod:** in `prod` disabilita `/docs`, `/redoc`, `/openapi.json` e aggiunge `Strict-Transport-Security`; su tutte le risposte imposta `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`.
- **CORS & payload:** origini esplicite (`CORS_ORIGINS`, `*` vietato, `allow_credentials=False`); `BodySizeLimitMiddleware` blocca payload `> 5 MiB` con HTTP `413 application/problem+json`; `RequestValidationError` espone solo `{loc, msg, type}` senza riflettere l'input utente.

## Runtime

Avvio tramite `api-catalog serve` (`uvicorn.run(..., factory=True, reload=False)`), default `127.0.0.1:8003`. Nessun Dockerfile/Helm/IaC nel repo.
