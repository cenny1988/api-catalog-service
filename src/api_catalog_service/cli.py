from __future__ import annotations

import json
from pathlib import Path

import typer
import uvicorn

from api_catalog_service.adapters.filesystem_storage import FilesystemCatalogStorage
from api_catalog_service.application.service import CatalogService
from api_catalog_service.config import get_settings
from api_catalog_service.domain.catalog import Catalog

app = typer.Typer(
    name="api-catalog",
    help="API Catalog Service CLI (server REST + governance quality gate per CI/CD).",
    no_args_is_help=True,
)


@app.command()
def serve(
    host: str | None = typer.Option(default=None),
    port: int | None = typer.Option(default=None),
) -> None:
    cfg = get_settings()
    uvicorn.run(
        "api_catalog_service.api.app:create_app",
        host=host or cfg.api_host,
        port=port if port is not None else cfg.api_port,
        factory=True,
        reload=False,
    )


@app.command()
def governance(
    storage_dir: Path | None = typer.Option(default=None, help="Cartella domini OpenAPI da verificare."),
    domain: str | None = typer.Option(default=None, help="Singolo dominio da verificare."),
    fail_on_issues: bool = typer.Option(False, help="Termina con exit code 1 in caso di violazioni governance."),
) -> None:
    cfg = get_settings()
    resolved_dir = storage_dir.expanduser().resolve() if storage_dir else cfg.resolve_storage_dir()
    storage = FilesystemCatalogStorage(
        resolved_dir,
        domains_subdir=cfg.catalog_domains_subdir,
        raw_marker=cfg.catalog_raw_marker,
    )
    service = CatalogService(storage, raw_marker=cfg.catalog_raw_marker)
    try:
        report = service.governance_report(domain=domain)
    except KeyError as exc:
        msg = exc.args[0] if exc.args else str(exc)
        typer.echo(str(msg), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(report, indent=2, ensure_ascii=False))

    blocking = Catalog.blocking_issues_count(report, require_integration=True)
    if fail_on_issues and blocking > 0:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
