from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterator

import yaml

from api_catalog_service.ports.storage import CatalogStoragePort

HTTP_METHODS = {
    "get",
    "put",
    "post",
    "delete",
    "patch",
    "head",
    "options",
    "trace",
    "x-amazon-apigateway-any-method",
}
ROLE_EXTENSION_KEYS = ("x-roles", "x-allowed-roles", "x-required-roles", "x-access-roles")
AWS_PREFIX = "x-amazon-apigateway"
DOMAIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
RAW_MARKER_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}\Z")


def validate_domain_name(domain: str) -> str:
    clean = domain.strip().lower()
    if not DOMAIN_NAME_RE.fullmatch(clean):
        raise ValueError(
            f"Nome dominio '{domain}' non valido: ammessi solo [a-z0-9_-], lunghezza 1..64."
        )
    return clean


class _SafeLimitedLoader(yaml.SafeLoader):
    max_aliases: int = 32
    max_nodes: int = 20_000

    def __init__(self, stream: Any) -> None:
        super().__init__(stream)
        self._alias_count = 0
        self._node_count = 0

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            self._alias_count += 1
            if self._alias_count > self.max_aliases:
                raise ValueError(f"Limite alias YAML superato (max {self.max_aliases}).")
        else:
            self._node_count += 1
            if self._node_count > self.max_nodes:
                raise ValueError(f"Limite nodi YAML superato (max {self.max_nodes}).")
        return super().compose_node(parent, index)


def safe_yaml_load(text: str, *, max_aliases: int = 32, max_nodes: int = 20_000) -> Any:
    loader = _SafeLimitedLoader(text)
    loader.max_aliases = max_aliases
    loader.max_nodes = max_nodes
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def contains_aws_ext(
    node: Any,
    *,
    max_depth: int = 32,
    _depth: int = 0,
    _seen: set[int] | None = None,
) -> bool:
    if _depth > max_depth:
        raise ValueError(f"Struttura OpenAPI troppo profonda (max {max_depth} livelli).")
    seen = _seen if _seen is not None else set()
    if isinstance(node, dict):
        obj_id = id(node)
        if obj_id in seen:
            return False
        seen.add(obj_id)
        return any(
            (isinstance(k, str) and k.startswith(AWS_PREFIX))
            or contains_aws_ext(v, max_depth=max_depth, _depth=_depth + 1, _seen=seen)
            for k, v in node.items()
        )
    if isinstance(node, list):
        obj_id = id(node)
        if obj_id in seen:
            return False
        seen.add(obj_id)
        return any(contains_aws_ext(v, max_depth=max_depth, _depth=_depth + 1, _seen=seen) for v in node)
    return False


def resolve_refs(
    node: Any,
    root: dict[str, Any],
    depth: int = 0,
    max_depth: int = 8,
    max_nodes: int = 5000,
    _budget: list[int] | None = None,
) -> Any:
    budget = _budget if _budget is not None else [max_nodes]
    if depth > max_depth or budget[0] <= 0:
        return node
    budget[0] -= 1
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/"):
            target: Any = root
            for part in ref[2:].split("/"):
                part = part.replace("~1", "/").replace("~0", "~")
                target = target.get(part) if isinstance(target, dict) else None
                if target is None:
                    return node
            return resolve_refs(target, root, depth + 1, max_depth, max_nodes, budget)
        return {k: resolve_refs(v, root, depth + 1, max_depth, max_nodes, budget) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve_refs(v, root, depth + 1, max_depth, max_nodes, budget) for v in node]
    return node


@dataclass
class SpecFile:
    relative_path: str
    is_raw: bool
    doc: dict[str, Any]


@dataclass
class Operation:
    domain: str
    path: str
    method: str
    public: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    public_root: dict[str, Any] = field(default_factory=dict)
    raw_root: dict[str, Any] = field(default_factory=dict)
    path_level_params: list[Any] = field(default_factory=list)

    @property
    def merged(self) -> dict[str, Any]:
        return {**self.raw, **self.public}

    @property
    def key(self) -> str:
        return f"{self.method.upper()} {self.path}"

    @property
    def summary(self) -> str:
        return str(self.merged.get("summary", ""))

    @property
    def description(self) -> str:
        return str(self.merged.get("description", ""))

    @property
    def operation_id(self) -> str | None:
        val = self.merged.get("operationId")
        return str(val) if val is not None else None

    @property
    def tags(self) -> list[str]:
        return list(self.merged.get("tags", []) or [])

    @property
    def deprecated(self) -> bool:
        return bool(self.merged.get("deprecated", False))

    def _security_requirements(self) -> list[dict[str, Any]]:
        for src in (self.raw, self.public):
            if "security" in src:
                return src["security"] or []
        for root in (self.raw_root, self.public_root):
            if "security" in root:
                return root["security"] or []
        return []

    def _scheme_def(self, name: str) -> dict[str, Any]:
        for root in (self.raw_root, self.public_root):
            sd = root.get("components", {}).get("securitySchemes", {}).get(name)
            if sd is None:
                sd = root.get("securityDefinitions", {}).get(name)
            if sd:
                return sd
        return {}

    def authorization(self, *, expose_integrations: bool = False) -> dict[str, Any]:
        reqs = self._security_requirements()
        alternatives: list[list[dict[str, Any]]] = []
        scopes_all: set[str] = set()
        api_key_required = False
        for req in reqs:
            schemes: list[dict[str, Any]] = []
            for name, scopes in (req or {}).items():
                sd = self._scheme_def(name)
                authz = sd.get(f"{AWS_PREFIX}-authorizer", {})
                if sd.get("type") == "apiKey" and not authz:
                    api_key_required = True
                scopes_all.update(scopes or [])
                aws_authorizer: dict[str, Any] | None = None
                if authz or sd.get(f"{AWS_PREFIX}-authtype"):
                    aws_authorizer = {
                        "type": authz.get("type") or sd.get(f"{AWS_PREFIX}-authtype"),
                        "identity_source": authz.get("identitySource"),
                        "ttl_seconds": authz.get("authorizerResultTtlInSeconds"),
                        "jwt_configuration": authz.get("jwtConfiguration"),
                    }
                    if expose_integrations:
                        aws_authorizer["authorizer_uri"] = authz.get("authorizerUri")
                        aws_authorizer["provider_arns"] = authz.get("providerARNs")
                schemes.append(
                    {
                        "scheme": name,
                        "type": sd.get("type"),
                        "in": sd.get("in"),
                        "header_name": sd.get("name"),
                        "description": sd.get("description"),
                        "scopes": scopes or [],
                        "aws_authorizer": aws_authorizer,
                        "flows": sd.get("flows"),
                    }
                )
            alternatives.append(schemes)

        roles = set(scopes_all)
        role_ext: dict[str, Any] = {}
        for src in (self.public, self.raw, self.public_root, self.raw_root):
            for k in ROLE_EXTENSION_KEYS:
                if k in src:
                    vals = src[k] if isinstance(src[k], list) else [src[k]]
                    roles.update(map(str, vals))
                    role_ext[k] = src[k]

        result: dict[str, Any] = {
            "public": len(reqs) == 0 or any(not r for r in reqs),
            "alternatives": alternatives,
            "scopes": sorted(scopes_all),
            "roles": sorted(roles),
            "role_extensions": role_ext,
            "api_key_required": api_key_required or bool(self.raw.get(f"{AWS_PREFIX}-api-key-required")),
            "api_key_source": self.raw_root.get(f"{AWS_PREFIX}-api-key-source"),
        }
        if expose_integrations:
            result["resource_policy"] = self.raw_root.get(f"{AWS_PREFIX}-policy")
        return result

    @property
    def roles(self) -> list[str]:
        return self.authorization()["roles"]

    def integration(self) -> dict[str, Any] | None:
        integ = self.raw.get(f"{AWS_PREFIX}-integration") or self.public.get(f"{AWS_PREFIX}-integration")
        if not integ:
            return None
        return {
            "type": integ.get("type"),
            "uri": integ.get("uri"),
            "http_method": integ.get("httpMethod"),
            "connection_type": integ.get("connectionType"),
            "connection_id": integ.get("connectionId"),
            "response_transfer_mode": integ.get("responseTransferMode"),
            "integration_subtype": integ.get("integrationSubtype"),
            "payload_format_version": integ.get("payloadFormatVersion"),
            "timeout_ms": integ.get("timeoutInMillis"),
            "passthrough_behavior": integ.get("passthroughBehavior"),
            "request_parameters": integ.get("requestParameters"),
            "request_templates": integ.get("requestTemplates"),
            "responses": integ.get("responses"),
        }

    def extensions(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for src in (self.raw, self.public):
            for k, v in src.items():
                if k.startswith("x-") and not k.startswith(AWS_PREFIX) and k not in ROLE_EXTENSION_KEYS:
                    out[k] = v
        return out

    def usage(self) -> dict[str, Any]:
        root = self.public_root or self.raw_root
        params = resolve_refs(self.path_level_params + (self.merged.get("parameters") or []), root)
        body = resolve_refs(self.merged.get("requestBody"), root)
        responses = resolve_refs(self.merged.get("responses") or {}, root)
        servers = self.merged.get("servers") or root.get("servers") or []
        return {
            "servers": [s.get("url") for s in servers if isinstance(s, dict)],
            "parameters": params,
            "request_body": body,
            "responses": responses,
        }

    def brief(self) -> dict[str, Any]:
        auth = self.authorization()
        return {
            "domain": self.domain,
            "method": self.method.upper(),
            "path": self.path,
            "operationId": self.operation_id,
            "summary": self.summary,
            "tags": self.tags,
            "deprecated": self.deprecated,
            "public": auth["public"],
            "roles": auth["roles"],
        }

    def details(self, *, expose_integrations: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            **self.brief(),
            "description": self.description,
            "usage": self.usage(),
            "authorization": self.authorization(expose_integrations=expose_integrations),
            "extensions": self.extensions(),
            "documented_in_public_spec": bool(self.public),
            "present_in_raw_spec": bool(self.raw),
        }
        if expose_integrations:
            payload["integration"] = self.integration()
        return payload


@dataclass
class Domain:
    name: str
    files: list[SpecFile] = field(default_factory=list)
    operations: dict[tuple[str, str], Operation] = field(default_factory=dict)

    def info(self) -> dict[str, Any]:
        pub = next((f for f in self.files if not f.is_raw), None)
        doc = pub or (self.files[0] if self.files else None)
        info = doc.doc.get("info", {}) if doc else {}
        return {
            "domain": self.name,
            "title": info.get("title"),
            "version": info.get("version"),
            "description": info.get("description"),
            "servers": [s.get("url") for s in (doc.doc.get("servers") or [])] if doc else [],
            "operations_count": len(self.operations),
            "spec_files": [
                {"file": f.relative_path, "kind": "raw" if f.is_raw else "public"}
                for f in self.files
            ],
        }


class Catalog:
    def __init__(self, storage: CatalogStoragePort, *, raw_marker: str = "raw") -> None:
        self.storage = storage
        self.raw_marker = raw_marker.lower()
        self.domains: dict[str, Domain] = {}
        self.errors: list[str] = []

    def load(self) -> "Catalog":
        new_domains: dict[str, Domain] = {}
        new_errors: list[str] = []
        for domain_name in self.storage.list_domains():
            dom = Domain(name=domain_name)
            for spec in self.storage.load_domain_specs(domain_name):
                try:
                    doc = safe_yaml_load(spec.content)
                    if not isinstance(doc, dict) or not isinstance(doc.get("paths"), dict):
                        continue
                    is_raw = self.raw_marker in spec.relative_path.lower() or contains_aws_ext(doc)
                except Exception as exc:
                    new_errors.append(f"{domain_name}/{spec.relative_path}: {exc}")
                    continue
                dom.files.append(SpecFile(spec.relative_path, is_raw, doc))
                self._index(dom, doc, is_raw)
            if dom.files:
                new_domains[dom.name] = dom
        self.domains = new_domains
        self.errors = new_errors
        return self

    def _index(self, dom: Domain, doc: dict[str, Any], is_raw: bool) -> None:
        paths = doc.get("paths")
        if not isinstance(paths, dict):
            return
        for p, item in paths.items():
            if not isinstance(item, dict):
                continue
            path_params = item.get("parameters") or []
            for m, op in item.items():
                if m.lower() not in HTTP_METHODS or not isinstance(op, dict):
                    continue
                method = "ANY" if m.lower() == "x-amazon-apigateway-any-method" else m.lower()
                key = (p, method)
                o = dom.operations.get(key) or Operation(domain=dom.name, path=p, method=method)
                if is_raw:
                    o.raw, o.raw_root = op, doc
                else:
                    o.public, o.public_root = op, doc
                    o.path_level_params = path_params
                if not o.path_level_params:
                    o.path_level_params = path_params
                dom.operations[key] = o

    def all_operations(self, domain: str | None = None) -> Iterator[Operation]:
        doms = [self.get_domain(domain)] if domain else self.domains.values()
        for d in doms:
            yield from d.operations.values()

    def get_domain(self, name: str) -> Domain:
        d = self.domains.get(name) or next(
            (v for k, v in self.domains.items() if k.lower() == name.lower()),
            None,
        )
        if not d:
            raise KeyError(f"Dominio '{name}' non trovato. Disponibili: {', '.join(self.domains)}")
        return d

    def find_operation(self, domain: str, method: str, path: str) -> Operation:
        d = self.get_domain(domain)
        m = method.lower()
        op = d.operations.get((path, m))
        if op:
            return op
        norm = lambda s: re.sub(r"\{[^}]+\}", "{}", s.rstrip("/"))
        for (p, mm), o in d.operations.items():
            if mm == m and norm(p) == norm(path):
                return o
        raise KeyError(f"Operazione {method.upper()} {path} non trovata nel dominio '{d.name}'")

    def find_by_operation_id(self, operation_id: str) -> Operation | None:
        return next((o for o in self.all_operations() if o.operation_id == operation_id), None)

    def search(self, query: str, domain: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(limit, 100))
        terms = [t for t in re.split(r"\s+", query.lower().strip()) if t]
        if not terms:
            return [o.brief() for o in list(self.all_operations(domain))[:bounded_limit]]
        scored: list[tuple[int, Operation]] = []
        for o in self.all_operations(domain):
            fields = {
                "path": (o.path.lower(), 3),
                "opid": ((o.operation_id or "").lower(), 3),
                "summary": (o.summary.lower(), 2),
                "tags": (" ".join(o.tags).lower(), 2),
                "domain": (o.domain.lower(), 2),
                "desc": (o.description.lower(), 1),
                "method": (o.method.lower(), 1),
            }
            score = 0
            for t in terms:
                hit = [w for txt, w in fields.values() if t in txt]
                if not hit:
                    score = 0
                    break
                score += max(hit)
            if score:
                scored.append((score, o))
        scored.sort(key=lambda x: (-x[0], x[1].domain, x[1].path))
        return [o.brief() for _, o in scored[:bounded_limit]]

    def find_by_role(self, role: str, domain: str | None = None) -> list[dict[str, Any]]:
        needle = role.lower()
        return [o.brief() for o in self.all_operations(domain) if any(needle in x.lower() for x in o.roles)]

    def list_roles(self, domain: str | None = None) -> dict[str, int]:
        counts: dict[str, int] = {}
        for o in self.all_operations(domain):
            for x in o.roles:
                counts[x] = counts.get(x, 0) + 1
        return dict(sorted(counts.items()))

    def governance_report(self, domain: str | None = None) -> dict[str, Any]:
        rep: dict[str, list[str]] = {
            k: []
            for k in (
                "public_no_auth",
                "missing_summary",
                "missing_operation_id",
                "deprecated",
                "undocumented_in_public_spec",
                "missing_integration",
            )
        }
        for o in self.all_operations(domain):
            k = f"{o.domain}: {o.key}"
            if o.authorization()["public"]:
                rep["public_no_auth"].append(k)
            if not o.summary:
                rep["missing_summary"].append(k)
            if not o.operation_id:
                rep["missing_operation_id"].append(k)
            if o.deprecated:
                rep["deprecated"].append(k)
            if o.raw and not o.public:
                rep["undocumented_in_public_spec"].append(k)
            if o.public and not o.integration():
                rep["missing_integration"].append(k)
        return {
            "summary": {k: len(v) for k, v in rep.items()},
            "details": rep,
            "load_errors": list(self.errors),
        }

    @staticmethod
    def blocking_issues_count(report: dict[str, Any], *, require_integration: bool = False) -> int:
        summary = report.get("summary", {})
        return (
            int(summary.get("missing_summary", 0))
            + int(summary.get("missing_operation_id", 0))
            + int(summary.get("undocumented_in_public_spec", 0))
            + (int(summary.get("missing_integration", 0)) if require_integration else 0)
            + len(report.get("load_errors", []))
        )
