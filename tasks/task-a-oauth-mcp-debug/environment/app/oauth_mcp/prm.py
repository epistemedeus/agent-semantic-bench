"""RFC 9728 OAuth 2.0 Protected Resource Metadata (PRM) helpers."""

from __future__ import annotations

from urllib.parse import unquote, urlsplit

from .scopes import SUPPORTED_SCOPES


def canonicalize_resource_uri(uri: str) -> str:
    """Normalize a resource URI for metadata and audience comparison."""
    if not isinstance(uri, str) or not uri.strip():
        raise ValueError("resource URI must be a non-empty string")
    raw = unquote(uri.strip())
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("resource URI must use http or https with a host")
    scheme = parsed.scheme.lower()
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    return f"{scheme}://{host}{path}"


def well_known_path_for_resource(resource_uri: str) -> str:
    """Build the RFC 9728 path-inserted well-known path for a resource URI."""
    parsed = urlsplit(canonicalize_resource_uri(resource_uri))
    suffix = parsed.path.lstrip("/")
    if not suffix:
        return "/.well-known/oauth-protected-resource"
    return f"/.well-known/oauth-protected-resource/{suffix}/"


def resource_metadata_url(resource_uri: str) -> str:
    """Return the full PRM metadata URL advertised in WWW-Authenticate."""
    canonical = canonicalize_resource_uri(resource_uri)
    parsed = urlsplit(canonical)
    wk_path = well_known_path_for_resource(canonical)
    return f"{parsed.scheme}://{parsed.netloc}{wk_path}"


def build_prm_document(resource_uri: str, issuer: str) -> dict[str, object]:
    """Construct the RFC 9728 Protected Resource Metadata JSON document."""
    canonical = canonicalize_resource_uri(resource_uri)
    return {
        "resource": canonical,
        "authorization_servers": [issuer.rstrip("/")],
        "scopes_supported": list(SUPPORTED_SCOPES),
        "bearer_methods_supported": ["header"],
    }


def matches_prm_request_path(raw_path: str, resource_uri: str) -> bool:
    """Check whether an incoming HTTP request path matches the PRM endpoint."""
    expected = well_known_path_for_resource(resource_uri).rstrip("/")
    candidate = unquote(raw_path).rstrip("/")
    return candidate == expected or candidate == "/.well-known/oauth-protected-resource"
