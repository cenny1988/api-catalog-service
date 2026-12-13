# Flows

## 1. Avvio e reload (`Catalog.load` / `POST /v1/reload`)

1. Elenca le directory dominio non nascoste, non symlink e conformi a `DOMAIN_NAME_RE`.
2. Carica ricorsivamente i file `.yaml`/`.yml` validati, esegue `safe_yaml_load`, ignora file non-OpenAPI (senza mappa `paths`) e registra eventuali errori di parse/limiti in `errors` senza bloccare le spec valide.
3. Classifica ogni file come `raw` o `public`, indicizza le operazioni per `(path, method)` e aggiorna `domains`/`errors` sotto `threading.RLock`.

## 2. Publish federato con pre-write staging gate (`POST /v1/publish`)

1. `BodySizeLimitMiddleware` (cap `5 MiB`) -> `require_publish_auth` -> validazione Pydantic `PublishDomainRequest`.
2. `CatalogService.publish_domain` normalizza `domain`, esegue parse di `public_openapi_yaml` (rifiuta assenza di `paths` o presenza di `x-amazon-apigateway*`) e dell'opzionale `raw_openapi_yaml`.
3. **Staging gate prima della scrittura:** istanzia un `Catalog` effimero su `_InMemorySingleDomainStorage` e calcola `governance_report` + `blocking_issues_count(require_integration=raw_openapi_yaml is not None)`. Se `fail_on_governance_issues=True` e `blocking > 0`, solleva `GovernanceGateError` (`422`) senza scrivere su disco.
4. Sotto `RLock`: scrive `openapi.yaml` atomicamente; scrive `<raw_marker>/openapi.yaml` se presente oppure elimina l'eventuale file raw obsoleto -> esegue full `self._catalog.load()` -> restituisce `{ok, domain, written_files, governance}`.

## 3. Ricerca, dettaglio e download OpenAPI

- `GET /v1/search`: tokenizza la query su whitespace; ogni termine deve matchare almeno un campo pesato (`path: 3`, `opid: 3`, `summary: 2`, `tags: 2`, `domain: 2`, `desc: 1`, `method: 1`); ordina per `(-score, domain, path)` con `limit` in `1..100`.
- `find_operation`: lookup esatto `(path, method)` con fallback su path normalizzato (`{param}` -> `{}`, strip `/` finale).
- `details` / `usage`: risolve `$ref` interni `#/...` su parametri, `requestBody` e `responses` usando `public_root or raw_root`, oscurando dettagli AWS se `expose_integrations=False`.
- `GET /v1/domains/{domain}/openapi`: legge direttamente il primo file non-raw dallo storage senza mai fare fallback sui file `raw`.

## 4. Governance CI/CD (`GET /v1/governance` / `api-catalog governance`)

Valuta le 6 regole di governance su tutti i domini o su un dominio singolo. Via CLI con `--fail-on-issues` applica `blocking_issues_count(report, require_integration=True)` e termina con exit code `1` se `> 0`.

## 5. Gestione errori

Tutte le eccezioni (`KeyError` -> 404, `GovernanceGateError` -> 422, `ValueError` -> 422, `RequestValidationError` -> 422 sanitizzato, `HTTPException`, `_PayloadTooLargeError` -> 413) sono tradotte in RFC 7807 `application/problem+json`.
