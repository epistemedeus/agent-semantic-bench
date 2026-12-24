"""URL and IP policy validation (starter implementation)."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from .errors import InvalidUrlError, SsrfBlockedError
from .resolver import DnsResolver

_BLOCKED_HOSTS = {
    "localhost",
    "127.0.0.1",
    "169.254.169.254",
}


@dataclass(frozen=True)
class ValidatedTarget:
    scheme: str
    hostname: str
    port: int
    path_and_query: str
    pinned_ip: str
    host_header: str
    canonical_url: str


def validate_url(url: str, resolver: DnsResolver) -> ValidatedTarget:
    """Validate URL before fetching.

    NOTE: Starter implementation performs naive hostname string checks and
    discards the resolved IP instead of pinning it.
    """
    if not isinstance(url, str) or not url.strip():
        raise InvalidUrlError("URL must be a non-empty string")

    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "").lower()
    if scheme == "file":
        raise InvalidUrlError("file scheme is not supported", url=url)
    if not scheme:
        raise InvalidUrlError("URL must include a scheme", url=url)

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise InvalidUrlError("URL must include a hostname", url=url)

    if hostname in _BLOCKED_HOSTS or hostname.startswith("192.168."):
        raise SsrfBlockedError(f"Blocked host: {hostname}", url=url)

    # Starter resolves DNS once here for a naive check, but fetcher re-resolves later.
    ips = resolver.resolve(hostname)
    if not ips:
        raise InvalidUrlError(f"Could not resolve hostname: {hostname}", url=url)

    first_ip = ips[0]
    if first_ip in ("127.0.0.1", "169.254.169.254"):
        raise SsrfBlockedError(f"Blocked resolved IP: {first_ip}", url=url)

    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    host_header = hostname if parsed.port is None else f"{hostname}:{port}"

    return ValidatedTarget(
        scheme=scheme,
        hostname=hostname,
        port=port,
        path_and_query=path,
        pinned_ip="",
        host_header=host_header,
        canonical_url=url.strip(),
    )
