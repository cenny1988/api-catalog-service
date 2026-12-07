from __future__ import annotations

import ast
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api_catalog_service.api.app import create_app
from api_catalog_service.cli import app as cli_app
from api_catalog_service.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PUBLIC_YAML = """
openapi: 3.0.3
info:
  title: Billing API
  version: 1.0.0
  description: Gestione fatturazione.
servers:
  - url: https://api.example.com/billing
security:
  - cognito: [billing/read]
paths:
  /invoices:
    get:
      operationId: listInvoices
      summary: Elenca fatture
      tags: [billing]
      x-roles: [finance-reader]
      responses:
        '200':
          description: OK
components:
  securitySchemes:
    cognito:
      type: oauth2
      flows:
        authorizationCode:
          authorizationUrl: https://auth.example.com/authorize
          tokenUrl: https://auth.example.com/token
          scopes:
            billing/read: Lettura fatture
"""

SAMPLE_RAW_YAML = """
openapi: 3.0.3
info:
  title: Billing API
  version: 1.0.0
security:
  - cognito: [billing/read]
paths:
  /invoices:
    get:
      x-amazon-apigateway-integration:
        type: http_proxy
        httpMethod: GET
        uri: https://billing.internal/invoices
        responseTransferMode: BUFFERED
components:
  securitySchemes:
    cognito:
      type: oauth2
      x-amazon-apigateway-authtype: cognito_user_pools
"""


@pytest.fixture()
def isolated_catalog_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "catalog"
    shutil.copytree(PROJECT_ROOT / "sample-catalog", dst)
    return dst


def test_when_inspecting_domain_module_has_no_mcp_or_fastapi_dependencies() -> None:
    src = (PROJECT_ROOT / "src" / "api_catalog_service" / "domain" / "catalog.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "mcp" not in imported
    assert "fastapi" not in imported


def test_when_querying_catalog_endpoints_returns_domains_search_auth_and_governance(
    isolated_catalog_dir: Path,
) -> None:
    cfg = Settings(app_mode="dev", catalog_storage_dir=isolated_catalog_dir)
    client = TestClient(create_app(cfg))

    health = client.get("/v1/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["cache-control"] == "no-store"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "no-referrer"
    assert health.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"

    domains = client.get("/v1/domains")
    assert domains.status_code == 200
    names = {d["domain"] for d in domains.json()}
    assert {"spaces", "users"}.issubset(names)

    search = client.get("/v1/search", params={"query": "spaces create"})
    assert search.status_code == 200
    assert any(op["operationId"] == "createSpace" for op in search.json())

    details = client.get(
        "/v1/operations/details",
        params={"domain": "spaces", "method": "get", "path": "/spaces/{id}"},
    )
    assert details.status_code == 200
    details_json = details.json()
    assert details_json["operationId"] == "getSpace"
    assert "integration" not in details_json
    assert "resource_policy" not in details_json["authorization"]

    authz = client.get(
        "/v1/operations/authorization",
        params={"domain": "spaces", "method": "get", "path": "/spaces/{id}"},
    )
    assert authz.status_code == 200
    authz_json = authz.json()
    assert "resource_policy" not in authz_json
    for alt in authz_json["alternatives"]:
        for scheme in alt:
            if scheme.get("aws_authorizer"):
                assert "authorizer_uri" not in scheme["aws_authorizer"]
                assert "provider_arns" not in scheme["aws_authorizer"]

    by_role_query = client.get("/v1/roles/apis", params={"role": "spaces/admin"})
    assert by_role_query.status_code == 200
    assert any(op["operationId"] == "createSpace" for op in by_role_query.json())

    by_role = client.get("/v1/roles/spaces/admin/apis")
    assert by_role.status_code == 200
    assert any(op["operationId"] == "createSpace" for op in by_role.json())

    openapi_text = client.get("/v1/domains/spaces/openapi")
    assert openapi_text.status_code == 200
    assert "Spaces API" in openapi_text.text

    not_found = client.get("/v1/domains/unknown-domain/apis")
    assert not_found.status_code == 404
    assert not_found.headers["content-type"].startswith("application/problem+json")


def test_when_publishing_domain_enforces_bearer_auth_path_safety_and_governance_gate(
    isolated_catalog_dir: Path,
) -> None:
    pub_token = "super-secret-publish-token-at-least-32-chars"
    read_token = "super-secret-read-token-at-least-32-chars-01"
    cfg = Settings(
        app_mode="prod",
        catalog_storage_dir=isolated_catalog_dir,
        catalog_publish_token=pub_token,
        catalog_read_token=read_token,
    )
    client = TestClient(create_app(cfg))

    assert client.get("/v1/domains").status_code == 401
    assert client.get("/v1/domains", headers={"Authorization": "Bearer wrong"}).status_code == 403
    assert client.get("/v1/domains", headers={"Authorization": f"Bearer {read_token}"}).status_code == 200

    assert client.post(
        "/v1/publish",
        json={"domain": "billing", "public_openapi_yaml": SAMPLE_PUBLIC_YAML},
    ).status_code == 401

    traversal = client.post(
        "/v1/publish",
        headers={"Authorization": f"Bearer {pub_token}"},
        json={"domain": "../escape", "public_openapi_yaml": SAMPLE_PUBLIC_YAML},
    )
    assert traversal.status_code == 422

    aws_in_public = client.post(
        "/v1/publish",
        headers={"Authorization": f"Bearer {pub_token}"},
        json={"domain": "billing", "public_openapi_yaml": SAMPLE_RAW_YAML},
    )
    assert aws_in_public.status_code == 422

    published = client.post(
        "/v1/publish",
        headers={"Authorization": f"Bearer {pub_token}"},
        json={
            "domain": "billing",
            "public_openapi_yaml": SAMPLE_PUBLIC_YAML,
            "raw_openapi_yaml": SAMPLE_RAW_YAML,
            "fail_on_governance_issues": True,
        },
    )
    assert published.status_code == 200
    body = published.json()
    assert body["ok"] is True
    assert body["governance"]["undocumented_in_public_spec"] == 0
    assert body["governance"]["missing_integration"] == 0

    listed = client.get("/v1/domains/billing/apis", headers={"Authorization": f"Bearer {read_token}"})
    assert listed.status_code == 200
    assert listed.json()["operations_count"] == 1

    reloaded = client.post("/v1/reload", headers={"Authorization": f"Bearer {pub_token}"})
    assert reloaded.status_code == 200
    assert "billing" in reloaded.json()["domains"]


def test_when_settings_in_prod_rejects_missing_or_dev_tokens(isolated_catalog_dir: Path) -> None:
    with pytest.raises(ValueError):
        Settings(app_mode="prod", catalog_storage_dir=isolated_catalog_dir)


def test_when_running_cli_governance_gate_detects_shadow_api_and_passes_clean_domain(
    isolated_catalog_dir: Path,
) -> None:
    runner = CliRunner()
    res_fail = runner.invoke(
        cli_app,
        ["governance", "--storage-dir", str(isolated_catalog_dir), "--domain", "spaces", "--fail-on-issues"],
    )
    assert res_fail.exit_code == 1

    clean_dir = isolated_catalog_dir / "clean-billing"
    (clean_dir / "raw").mkdir(parents=True)
    (clean_dir / "openapi.yaml").write_text(SAMPLE_PUBLIC_YAML, encoding="utf-8")
    (clean_dir / "raw" / "openapi.yaml").write_text(SAMPLE_RAW_YAML, encoding="utf-8")

    res_ok = runner.invoke(
        cli_app,
        ["governance", "--storage-dir", str(isolated_catalog_dir), "--domain", "clean-billing", "--fail-on-issues"],
    )
    assert res_ok.exit_code == 0

    res_missing = runner.invoke(
        cli_app,
        ["governance", "--storage-dir", str(isolated_catalog_dir), "--domain", "nonexistent"],
    )
    assert res_missing.exit_code == 1


def test_when_storage_has_symlinks_or_raw_only_rejects_symlinks_and_refuses_raw_fallback(
    isolated_catalog_dir: Path,
    tmp_path: Path,
) -> None:
    from api_catalog_service.adapters.filesystem_storage import FilesystemCatalogStorage

    secret_file = tmp_path / "secret.yaml"
    secret_file.write_text("openapi: 3.0.3\npaths: {}\n", encoding="utf-8")

    raw_only_dir = isolated_catalog_dir / "rawonly"
    (raw_only_dir / "raw").mkdir(parents=True)
    (raw_only_dir / "raw" / "openapi.yaml").write_text(SAMPLE_RAW_YAML, encoding="utf-8")
    (raw_only_dir / "leak.yaml").symlink_to(secret_file)

    storage = FilesystemCatalogStorage(isolated_catalog_dir)
    docs = storage.load_domain_specs("rawonly")
    assert all(d.relative_path != "leak.yaml" for d in docs)

    with pytest.raises(KeyError, match="pubblica"):
        storage.read_public_openapi_text("rawonly")

    with pytest.raises(ValueError):
        FilesystemCatalogStorage(isolated_catalog_dir, domains_subdir="../escape")

    with pytest.raises(ValueError):
        FilesystemCatalogStorage(isolated_catalog_dir, raw_marker="../raw")


def test_when_republishing_without_raw_removes_stale_raw_spec_and_returns_governance_detail_on_gate_fail(
    isolated_catalog_dir: Path,
) -> None:
    pub_token = "super-secret-publish-token-at-least-32-chars"
    cfg = Settings(
        app_mode="dev",
        catalog_storage_dir=isolated_catalog_dir,
        catalog_publish_token=pub_token,
    )
    client = TestClient(create_app(cfg))
    headers = {"Authorization": f"Bearer {pub_token}"}

    first = client.post(
        "/v1/publish",
        headers=headers,
        json={
            "domain": "billing",
            "public_openapi_yaml": SAMPLE_PUBLIC_YAML,
            "raw_openapi_yaml": SAMPLE_RAW_YAML,
            "fail_on_governance_issues": True,
        },
    )
    assert first.status_code == 200
    raw_file = isolated_catalog_dir / "billing" / "raw" / "openapi.yaml"
    assert raw_file.exists()

    second = client.post(
        "/v1/publish",
        headers=headers,
        json={
            "domain": "billing",
            "public_openapi_yaml": SAMPLE_PUBLIC_YAML,
            "raw_openapi_yaml": None,
            "fail_on_governance_issues": True,
        },
    )
    assert second.status_code == 200
    assert not raw_file.exists()

    incomplete_yaml = """
openapi: 3.0.3
info:
  title: Incomplete
  version: 1.0.0
paths:
  /items:
    get:
      responses:
        '200':
          description: OK
"""
    failed = client.post(
        "/v1/publish",
        headers=headers,
        json={
            "domain": "incomplete",
            "public_openapi_yaml": incomplete_yaml,
            "fail_on_governance_issues": True,
        },
    )
    assert failed.status_code == 422
    assert failed.headers["content-type"].startswith("application/problem+json")
    body = failed.json()
    assert "governance" in body
    assert body["governance"]["summary"]["missing_operation_id"] == 1
    assert body["governance"]["summary"]["missing_summary"] == 1


def test_when_receiving_yaml_bomb_bad_paths_or_oversized_payload_rejects_safely(
    isolated_catalog_dir: Path,
) -> None:
    from api_catalog_service.domain.catalog import safe_yaml_load

    pub_token = "super-secret-publish-token-at-least-32-chars"
    cfg = Settings(
        app_mode="dev",
        catalog_storage_dir=isolated_catalog_dir,
        catalog_publish_token=pub_token,
    )
    client = TestClient(create_app(cfg))
    headers = {"Authorization": f"Bearer {pub_token}"}

    aliases = "\n".join(f"  k{i}: *a" for i in range(40))
    yaml_bomb = f"openapi: 3.0.3\nx-base: &a [1, 2]\npaths:\n{aliases}\n"
    with pytest.raises(ValueError):
        safe_yaml_load(yaml_bomb)

    bomb_resp = client.post(
        "/v1/publish",
        headers=headers,
        json={"domain": "bomb", "public_openapi_yaml": yaml_bomb},
    )
    assert bomb_resp.status_code == 422

    bad_paths = client.post(
        "/v1/publish",
        headers=headers,
        json={"domain": "badpaths", "public_openapi_yaml": "openapi: 3.0.3\npaths: bad\n"},
    )
    assert bad_paths.status_code == 422

    validation_err = client.post(
        "/v1/publish",
        headers=headers,
        json={"domain": "../secret-input", "public_openapi_yaml": "tinyval"},
    )
    assert validation_err.status_code == 422
    assert "../secret-input" not in validation_err.text
    assert "tinyval" not in validation_err.text
    for err in validation_err.json()["errors"]:
        assert set(err.keys()) == {"loc", "msg", "type"}

    huge_body = b"{" + b" " * (5 * 1024 * 1024 + 64) + b"}"
    oversized = client.post(
        "/v1/publish",
        headers={**headers, "Content-Type": "application/json"},
        content=huge_body,
    )
    assert oversized.status_code == 413
    assert oversized.headers["content-type"].startswith("application/problem+json")

    def stream_chunks() -> object:
        chunk = b" " * (1024 * 1024)
        for _ in range(6):
            yield chunk

    oversized_stream = client.post(
        "/v1/publish",
        headers={**headers, "Content-Type": "application/json"},
        content=stream_chunks(),
    )
    assert oversized_stream.status_code == 413
    assert oversized_stream.headers["content-type"].startswith("application/problem+json")


def test_when_in_prod_hides_docs_enforces_distinct_tokens_and_reload_least_privilege(
    isolated_catalog_dir: Path,
) -> None:
    pub_token = "super-secret-publish-token-at-least-32-chars"
    read_token = "super-secret-read-token-at-least-32-chars-01"
    reload_token = "super-secret-reload-token-at-least-32-chars0"

    with pytest.raises(ValueError):
        Settings(
            app_mode="prod",
            catalog_storage_dir=isolated_catalog_dir,
            catalog_publish_token=pub_token,
            catalog_read_token=pub_token,
        )

    with pytest.raises(ValueError):
        Settings(
            app_mode="prod",
            catalog_storage_dir=isolated_catalog_dir,
            catalog_publish_token="   short   " + " " * 30,
            catalog_read_token=read_token,
        )

    with pytest.raises(ValueError):
        Settings(
            app_mode="prod",
            catalog_storage_dir=isolated_catalog_dir,
            catalog_publish_token=pub_token,
            catalog_read_token=read_token,
            catalog_reload_token=pub_token,
        )

    with pytest.raises(ValueError):
        Settings(
            app_mode="dev",
            catalog_storage_dir=isolated_catalog_dir,
            catalog_raw_marker="../evil",
        )

    cfg = Settings(
        app_mode="prod",
        catalog_storage_dir=isolated_catalog_dir,
        catalog_publish_token=pub_token,
        catalog_read_token=read_token,
        catalog_reload_token=reload_token,
    )
    client = TestClient(create_app(cfg))

    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    health = client.get("/v1/health")
    assert health.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"

    assert client.post("/v1/reload", headers={"Authorization": f"Bearer {reload_token}"}).status_code == 200
    assert client.post("/v1/reload", headers={"Authorization": f"Bearer {pub_token}"}).status_code == 403
    assert (
        client.post(
            "/v1/publish",
            headers={"Authorization": f"Bearer {reload_token}"},
            json={"domain": "billing", "public_openapi_yaml": SAMPLE_PUBLIC_YAML},
        ).status_code
        == 403
    )


def test_when_expose_integrations_enabled_includes_authorizer_uris_and_resource_policy(
    isolated_catalog_dir: Path,
) -> None:
    cfg_hidden = Settings(
        app_mode="dev",
        catalog_storage_dir=isolated_catalog_dir,
        catalog_expose_integrations=False,
    )
    cfg_exposed = Settings(
        app_mode="dev",
        catalog_storage_dir=isolated_catalog_dir,
        catalog_expose_integrations=True,
    )
    hidden_client = TestClient(create_app(cfg_hidden))
    exposed_client = TestClient(create_app(cfg_exposed))

    hidden_auth = hidden_client.get(
        "/v1/operations/authorization",
        params={"domain": "spaces", "method": "get", "path": "/spaces/{id}"},
    ).json()
    exposed_auth = exposed_client.get(
        "/v1/operations/authorization",
        params={"domain": "spaces", "method": "get", "path": "/spaces/{id}"},
    ).json()

    assert "resource_policy" not in hidden_auth
    assert "resource_policy" in exposed_auth
    hidden_schemes = [s for alt in hidden_auth["alternatives"] for s in alt if s.get("aws_authorizer")]
    exposed_schemes = [s for alt in exposed_auth["alternatives"] for s in alt if s.get("aws_authorizer")]
    assert hidden_schemes and exposed_schemes
    assert "authorizer_uri" not in hidden_schemes[0]["aws_authorizer"]
    assert "provider_arns" not in hidden_schemes[0]["aws_authorizer"]
    assert "authorizer_uri" in exposed_schemes[0]["aws_authorizer"]
    assert "provider_arns" in exposed_schemes[0]["aws_authorizer"]
