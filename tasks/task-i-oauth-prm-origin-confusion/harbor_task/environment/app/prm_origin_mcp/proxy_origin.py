"""Reverse-proxy origin and path resolution helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping
from urllib.parse import unquote


@dataclass(frozen=True)
class ExternalContext:
    scheme: str
    host: str
    prefix: str
    trusted_proxy: bool

    @property
    def origin(self) -> str:
        return f"{self.scheme}://{self.host}"

    def external_path(self, internal_path: str) -> str:
        if not internal_path.startswith("/"):
            internal_path = "/" + internal_path
        return f"{self.prefix}{internal_path}" if self.prefix else internal_path

    def resource_uri(self, internal_path: str) -> str:
        return f"{self.origin}{self.external_path(internal_path)}"


class PathValidationError(ValueError):
    """Raised when a request path fails canonicalization or safety checks."""


def _header(headers: Mapping[str, str], name: str) -> str:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v.strip()
    return ""


def resolve_external_context(
    headers: Mapping[str, str],
    default_host: str,
    default_scheme: str = "http",
    trusted_proxy_secret: str = "",
) -> ExternalContext:
    """Resolve external origin and mount prefix from incoming request headers."""
    # BUG: Blindly trusts X-Forwarded-Proto and X-Forwarded-Host without checking
    # X-Proxy-Secret, completely ignores X-Forwarded-Prefix, and does not
    # lowercase scheme/host or strip explicit default ports (:443 / :80).
    fwd_proto = _header(headers, "X-Forwarded-Proto")
    fwd_host = _header(headers, "X-Forwarded-Host")
    direct_host = _header(headers, "Host")

    scheme = fwd_proto or default_scheme
    host = fwd_host or direct_host or default_host
    return ExternalContext(
        scheme=scheme,
        host=host,
        prefix="",
        trusted_proxy=bool(fwd_proto or fwd_host),
    )


def canonicalize_request_path(raw_target: str) -> str:
    """Extract and normalize the URL path component from a raw HTTP request target."""
    # BUG: Splits query string and blindly calls unquote() without rejecting
    # %2F / %2E / dot segments or normalizing trailing slashes cleanly.
    path_only = raw_target.split("?", 1)[0].split("#", 1)[0]
    decoded = unquote(path_only)
    if not decoded.startswith("/"):
        decoded = "/" + decoded
    return decoded
