from __future__ import annotations

import hmac
import json
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from api_catalog_service.adapters.filesystem_storage import FilesystemCatalogStorage
from api_catalog_service.api.schemas import ProblemDetail, PublishDomainRequest
from api_catalog_service.application.service import CatalogService, GovernanceGateError
from api_catalog_service.config import Settings, get_settings

MAX_REQUEST_BODY_BYTES = 5 * 1024 * 1024


class _PayloadTooLargeError(Exception):
    pass


class BodySizeLimitMiddleware:
    def __init__(self, app: Any, *, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def _send_413(self, scope: dict[str, Any], send: Any) -> None:
        body = json.dumps(
            {
                "type": "https://api-catalog.example/problems/payload-too-large",
                "title": "Payload Too Large",
                "status": 413,
                "detail": f"Il corpo della richiesta supera il limite massimo di {self.max_bytes} byte.",
                "instance": str(scope.get("path", "/")),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/problem+json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                    (b"cache-control", b"no-store"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        for raw_k, raw_v in scope.get("headers") or []:
            if raw_k.decode("latin-1").lower() == "content-length":
                try:
                    if int(raw_v.decode("latin-1").strip()) > self.max_bytes:
                        await self._send_413(scope, send)
                        return
                except ValueError:
                    pass

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> dict[str, Any]:
            nonlocal received, exceeded
            message = await receive()
            if message.get("type") == "http.request":
                chunk = message.get("body", b"")
                received += len(chunk)
                if received > self.max_bytes:
                    exceeded = True
                    raise _PayloadTooLargeError()
            return message

        async def tracked_send(message: dict[str, Any]) -> None:
            nonlocal response_started
            if exceeded:
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _PayloadTooLargeError:
            exceeded = True
        if exceeded and not response_started:
            await self._send_413(scope, send)


def _extract_bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        return ""
    return authorization[7:].strip()


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    storage = FilesystemCatalogStorage(
        cfg.resolve_storage_dir(),
        domains_subdir=cfg.catalog_domains_subdir,
        raw_marker=cfg.catalog_raw_marker,
    )
    service = CatalogService(
        storage,
        raw_marker=cfg.catalog_raw_marker,
        expose_integrations=cfg.catalog_expose_integrations,
    )

    is_prod = cfg.app_mode == "prod"
    app = FastAPI(
        title="API Catalog Service",
        version="0.1.0",
        description="Servizio di catalogo, discovery e governance OpenAPI / AWS API Gateway.",
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'",
        )
        if is_prod:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_REQUEST_BODY_BYTES)

    def problem_response(
        status: int,
        title: str,
        detail: str,
        request: Request,
        ptype: str,
        *,
        extra: dict[str, Any] | None = None,
    ) -> JSONResponse:
        body = ProblemDetail(
            type=ptype,
            title=title,
            status=status,
            detail=detail,
            instance=str(request.url.path),
        ).model_dump()
        if extra:
            body.update(extra)
        return JSONResponse(
            status_code=status,
            content=body,
            media_type="application/problem+json",
        )

    @app.exception_handler(KeyError)
    async def key_error_handler(request: Request, exc: KeyError) -> JSONResponse:
        msg = exc.args[0] if exc.args else str(exc)
        return problem_response(404, "Resource Not Found", str(msg), request, "https://api-catalog.example/problems/not-found")

    @app.exception_handler(GovernanceGateError)
    async def governance_gate_handler(request: Request, exc: GovernanceGateError) -> JSONResponse:
        return problem_response(
            422,
            "Governance Gate Failed",
            str(exc),
            request,
            "https://api-catalog.example/problems/governance-gate-failed",
            extra={"governance": exc.report},
        )

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
        return problem_response(422, "Validation Error", str(exc), request, "https://api-catalog.example/problems/validation")

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        sanitized = [
            {"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return problem_response(
            422,
            "Invalid Request Payload",
            "Payload richiesta non valido.",
            request,
            "https://api-catalog.example/problems/validation",
            extra={"errors": sanitized},
        )

    @app.exception_handler(HTTPException)
    async def http_exc_handler(request: Request, exc: HTTPException) -> JSONResponse:
        return problem_response(
            exc.status_code,
            "Request Error",
            str(exc.detail),
            request,
            f"https://api-catalog.example/problems/http-{exc.status_code}",
        )

    def require_read_auth(authorization: str | None = Header(default=None, alias="Authorization")) -> None:
        expected = cfg.catalog_read_token.strip()
        if not expected:
            if cfg.app_mode == "prod":
                raise HTTPException(status_code=401, detail="Read token non configurato in modalità prod.")
            return
        token = _extract_bearer(authorization)
        if not token:
            raise HTTPException(status_code=401, detail="Header Authorization Bearer richiesto.")
        if not hmac.compare_digest(token, expected):
            raise HTTPException(status_code=403, detail="Bearer token di lettura non valido.")

    def require_publish_auth(authorization: str | None = Header(default=None, alias="Authorization")) -> None:
        expected = cfg.catalog_publish_token.strip()
        if not expected:
            raise HTTPException(status_code=403, detail="Pubblicazione disabilitata: CATALOG_PUBLISH_TOKEN non configurato.")
        token = _extract_bearer(authorization)
        if not token:
            raise HTTPException(status_code=401, detail="Header Authorization Bearer richiesto per operazioni di scrittura.")
        if not hmac.compare_digest(token, expected):
            raise HTTPException(status_code=403, detail="Bearer token di pubblicazione non valido.")

    def require_reload_auth(authorization: str | None = Header(default=None, alias="Authorization")) -> None:
        reload_tok = cfg.catalog_reload_token.strip()
        expected = reload_tok if reload_tok else cfg.catalog_publish_token.strip()
        if not expected:
            raise HTTPException(status_code=403, detail="Reload disabilitato: token non configurato.")
        token = _extract_bearer(authorization)
        if not token:
            raise HTTPException(status_code=401, detail="Header Authorization Bearer richiesto per il reload.")
        if not hmac.compare_digest(token, expected):
            raise HTTPException(status_code=403, detail="Bearer token di reload non valido.")

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/domains", dependencies=[Depends(require_read_auth)])
    def list_domains() -> list[dict[str, Any]]:
        return service.list_domains()

    @app.get("/v1/domains/{domain}/apis", dependencies=[Depends(require_read_auth)])
    def list_apis(domain: str) -> dict[str, Any]:
        return service.list_apis(domain)

    @app.get("/v1/domains/{domain}/openapi", dependencies=[Depends(require_read_auth)])
    def get_domain_openapi(domain: str) -> PlainTextResponse:
        return PlainTextResponse(
            content=service.read_public_openapi_text(domain),
            media_type="application/yaml; charset=utf-8",
        )

    @app.get("/v1/search", dependencies=[Depends(require_read_auth)])
    def search_apis(
        query: str = Query(default=""),
        domain: str | None = Query(default=None),
        limit: int = Query(default=25, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        return service.search_apis(query, domain=domain, limit=limit)

    @app.get("/v1/operations/details", dependencies=[Depends(require_read_auth)])
    def get_operation_details(
        domain: str = Query(...),
        method: str = Query(...),
        path: str = Query(...),
    ) -> dict[str, Any]:
        return service.get_api_details(domain, method, path)

    @app.get("/v1/operations/by-id/{operation_id}", dependencies=[Depends(require_read_auth)])
    def get_operation_by_id(operation_id: str) -> dict[str, Any]:
        return service.get_api_by_operation_id(operation_id)

    @app.get("/v1/operations/authorization", dependencies=[Depends(require_read_auth)])
    def get_operation_authorization(
        domain: str = Query(...),
        method: str = Query(...),
        path: str = Query(...),
    ) -> dict[str, Any]:
        return service.get_api_authorization(domain, method, path)

    @app.get("/v1/roles", dependencies=[Depends(require_read_auth)])
    def list_roles(domain: str | None = Query(default=None)) -> dict[str, int]:
        return service.list_roles(domain=domain)

    @app.get("/v1/roles/apis", dependencies=[Depends(require_read_auth)])
    def find_apis_by_role_query(
        role: str = Query(...),
        domain: str | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        return service.find_apis_by_role(role, domain=domain)

    @app.get("/v1/roles/{role:path}/apis", dependencies=[Depends(require_read_auth)])
    def find_apis_by_role(role: str, domain: str | None = Query(default=None)) -> list[dict[str, Any]]:
        return service.find_apis_by_role(role, domain=domain)

    @app.get("/v1/governance", dependencies=[Depends(require_read_auth)])
    def governance_report(domain: str | None = Query(default=None)) -> dict[str, Any]:
        return service.governance_report(domain=domain)

    @app.post("/v1/publish", dependencies=[Depends(require_publish_auth)])
    def publish_domain(body: PublishDomainRequest) -> dict[str, Any]:
        return service.publish_domain(
            body.domain,
            public_openapi_yaml=body.public_openapi_yaml,
            raw_openapi_yaml=body.raw_openapi_yaml,
            fail_on_governance_issues=body.fail_on_governance_issues,
        )

    @app.post("/v1/reload", dependencies=[Depends(require_reload_auth)])
    def reload_catalog() -> dict[str, Any]:
        return service.reload()

    return app
