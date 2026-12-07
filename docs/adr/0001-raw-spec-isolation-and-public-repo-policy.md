# ADR-0001: Isolamento delle Spec `raw` AWS dallo Storage Pubblico del Repository

- Stato: Proposed
- Data: 2026-12-07
- Decisori: Gennaro (Solution Architect / Platform Owner)
- Tag: api, catalog, security, storage, aws

## Contesto

`api-catalog-service` è ospitato in un repository GitHub `public` e include attualmente una directory dimostrativa `sample-catalog/` con due file `raw/openapi.yaml` sintetici (`spaces/raw/openapi.yaml` e `users/raw/openapi.yaml`, con placeholder finti `123456789012` e `spaces-svc.internal`) usati per illustrare la governance delle shadow API e il parsing delle integrazioni AWS API Gateway.

Anche se i dati in `sample-catalog/` sono fittizi, mantenere file `raw/` versionati in un repository pubblico trasmette un anti-pattern pericoloso: in produzione le specifiche `raw` descrivono la topologia interna AWS (URI backend, Lambda ARN, VPC Link, Cognito User Pool ARN, resource policy) e non devono mai stare in un repository pubblico.

## Driver della decisione

- **Zero `raw` nei repo `public`**: la directory demo del repository deve contenere solo OpenAPI pubbliche pulite.
- **Fixture di test esplicite e isolate**: i casi di test su `raw` (shadow API, authorizer AWS, `CATALOG_EXPOSE_INTEGRATIONS`) devono risiedere esclusivamente sotto `tests/` come fixture sintetiche.
- **Separazione storage in produzione**: mantenere il pieno supporto a `raw_openapi_yaml` su `POST /v1/publish` e sulla governance, ma backing su storage privato (S3 privato con policy IAM separate tra `public/` e `raw/`).

## Alternative considerate

| Alternativa | Pro | Contro | Costo operativo | Reversibilità |
|---|---|---|---|---|
| **A - Rimuovere `raw/` da `sample-catalog/`, spostare le fixture sintetiche in `tests/` + `.gitignore`/CI guard (Consigliata)** | Repository pubblico 100% pulito da topologia AWS; motore di governance invariato e testato; pattern sicuro by-example | La demo out-of-the-box senza publish mostra solo OpenAPI pubbliche (nessuna shadow API di esempio finché non si pubblica un dominio con `raw`) | Molto basso | Alta |
| **B - Mantenere i `raw` sintetici in `sample-catalog/` con disclaimer nel README** | Demo `governance_report` con shadow API visibile subito al primo avvio | Mantiene file `x-amazon-apigateway-*` in un repo pubblico e non blocca via `.gitignore` l'aggiunta accidentale di `raw` reali | Nullo | Alta |

## Decisione (Evolutiva Tracciata - Opzione A)

Quando si affronterà questa evolutiva:

1. **Pulizia `sample-catalog/`**: rimuovere `sample-catalog/spaces/raw/openapi.yaml` e `sample-catalog/users/raw/openapi.yaml`; `sample-catalog/` conterrà esclusivamente OpenAPI pubbliche.
2. **Fixture di test confinate**: spostare le fixture sintetiche `raw` in `tests/fixtures/` (o costruirle in memoria nei test) per mantenere invariata la copertura su shadow API, `expose_integrations`, symlink e stale cleanup.
3. **Guardrail `.gitignore` e test**:
   - aggiungere `sample-catalog/**/raw/` a `.gitignore`;
   - aggiungere un test in `tests/test_catalog_service.py` che fallisce se qualsiasi file sotto `sample-catalog/` contiene chiavi `x-amazon-apigateway-*`.
4. **Storage S3 privato (Fase 3)**: implementare `S3CatalogStorage(CatalogStoragePort)` con prefissi/bucket separati e permessi IAM least-privilege per `public/` e `raw/`.

## Conseguenze

- **Positive:**
  - Chiarezza totale sul confine pubblico vs privato: il codice di piattaforma resta `public`, i dati `raw` vivono solo in storage privati.
  - Prevenzione automatica di commit accidentali di file `raw` nella directory demo.
- **Negative / compromessi:**
  - Per dimostrare il blocco `integration` o le shadow API in locale servirà pubblicare un dominio di test via `POST /v1/publish` (o usare `CATALOG_STORAGE_DIR` puntato a una cartella locale fuori dal repo).

## Controlli automatici (da introdurre con l'evolutiva)

- Test in `tests/test_catalog_service.py`: nessun file in `sample-catalog/` contiene `x-amazon-apigateway`.

## Riferimenti

- [sample-catalog/](../../sample-catalog/)
- [src/api_catalog_service/ports/storage.py](../../src/api_catalog_service/ports/storage.py)
- [tests/test_catalog_service.py](../../tests/test_catalog_service.py)
- `real-estate-crm-agent-poc/docs/adr/0002-public-openapi-and-private-gateway-overlay.md`
