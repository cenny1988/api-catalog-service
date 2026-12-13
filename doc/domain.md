# Domain

## Bounded Context

**API Catalog & OpenAPI/API Gateway Governance.** Centralizza la lettura, la ricerca, l'audit di governance e la ricezione federata delle specifiche OpenAPI dei microservizi. Non ha alcuna conoscenza di MCP, LLM o canali client specifici.

## Ubiquitous Language

| Termine | Significato nel contesto |
|---|---|
| **Domain** | Gruppo logico API identificato da uno slug normalizzato (`^[a-z0-9][a-z0-9_-]{0,63}\Z`), proprietario di `files` e `operations`. |
| **Public Spec (`is_raw=False`)** | Specifica OpenAPI YAML consumer-facing (`openapi.yaml`). Deve contenere la mappa `paths` e **nessuna** estensione `x-amazon-apigateway*` in pubblicazione. |
| **Raw Spec (`is_raw=True`)** | Overlay OpenAPI AWS API Gateway (`<raw_marker>/openapi.yaml`). Classificata raw se `raw_marker` compare nel path relativo (case-insensitive) oppure se `contains_aws_ext(doc)` rileva chiavi `x-amazon-apigateway*`. |
| **Operation** | Singolo endpoint `(path, method)` nel dominio (metodi standard HTTP + `x-amazon-apigateway-any-method` normalizzato a `ANY`). Il payload `merged` sovrascrive `raw` con `public` su metadati/parametri/risposte; `security` e `securitySchemes` (o Swagger 2.0 `securityDefinitions`) danno precedenza a `raw` con fallback su `public` e root. |
| **Roles & Scopes** | Unione di scope `security` ed estensioni ruolo (`x-roles`, `x-allowed-roles`, `x-required-roles`, `x-access-roles`) raccolti da `public`, `raw`, `public_root` e `raw_root`. |
| **Shadow API (`undocumented_in_public_spec`)** | Operazione presente nella spec `raw` ma assente nella spec `public`. |
| **Governance Report** | Report suddiviso in 6 bucket (`public_no_auth`, `missing_summary`, `missing_operation_id`, `deprecated`, `undocumented_in_public_spec`, `missing_integration`) più `load_errors`. |
| **Blocking Governance Issues** | Somma di `missing_summary`, `missing_operation_id`, `undocumented_in_public_spec`, `load_errors` e (se `require_integration=True`) `missing_integration`. `public_no_auth` e `deprecated` non sono bloccanti. |

## Aggregati ed entità

- `Catalog` (aggregate root in-memory): `domains: dict[str, Domain]`, `errors: list[str]`.
- `Domain(name, files, operations)`.
- `SpecFile(relative_path, is_raw, doc)`.
- `Operation(domain, path, method, public, raw, public_root, raw_root, path_level_params)`.
- `StoredSpecDocument(relative_path, content)` (dataclass immutabile sul port `CatalogStoragePort`).

## Versioning e invarianti

- **Versioning:** nessuna cronologia multi-versione o diff tra versioni; `Domain.info()["version"]` legge `info.version` dalla spec pubblica corrente. Ogni publish sovrascrive `<domain>/openapi.yaml` e `<domain>/<raw_marker>/openapi.yaml`.
- **Validazione nomi:** `domain` rispetta `^[a-z0-9][a-z0-9_-]{0,63}\Z`; `raw_marker` rispetta `^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}\Z`.
- **Safe YAML & `$ref`:** `_SafeLimitedLoader` impone massimo `32` alias e `20_000` nodi; `contains_aws_ext` limita la ricorsione a profondità `32` con cycle guard; `resolve_refs` risolve solo puntatori interni `#/...` (RFC 6901) con profondità max `8` e budget `5_000` nodi.
- **Separazione public/raw:** `POST /v1/publish` rifiuta `x-amazon-apigateway*` in `public_openapi_yaml`; ripubblicare con `raw_openapi_yaml=None` elimina l'eventuale `<raw_marker>/openapi.yaml` obsoleto.
- **Purezza dominio:** `domain/catalog.py` non deve importare `fastapi` né `mcp` (verificato da test AST).
