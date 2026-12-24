#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG_DIR="${APP_DIR}/mcp_ssrf_proxy"

cat > "${PKG_DIR}/validator.py" <<'PY'
"""Hardened URL and IP policy validation with single-lookup DNS pinning."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
from urllib.parse import urlsplit

from .errors import InvalidUrlError, SsrfBlockedError
from .resolver import DnsResolver, parse_legacy_ipv4

_ALLOWED_SCHEMES = {"http", "https"}
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal")

_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BENCH_NET = ipaddress.ip_network("198.18.0.0/15")
_ZERO_NET = ipaddress.ip_network("0.0.0.0/8")
_NAT64_WK = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


@dataclass(frozen=True)
class ValidatedTarget:
    scheme: str
    hostname: str
    port: int
    path_and_query: str
    pinned_ip: str
    host_header: str
    canonical_url: str


def _assert_public_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    url: str,
) -> None:
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            _assert_public_ip(ip_obj.ipv4_mapped, url)
            return
        if ip_obj in _NAT64_WK or ip_obj in _NAT64_LOCAL:
            raise SsrfBlockedError(f"Blocked NAT64 IPv6 address: {ip_obj}", url=url)
        if ip_obj.sixtofour is not None:
            _assert_public_ip(ip_obj.sixtofour, url)
        if ip_obj.teredo is not None:
            server_ip, client_ip = ip_obj.teredo
            _assert_public_ip(server_ip, url)
            _assert_public_ip(client_ip, url)

    if isinstance(ip_obj, ipaddress.IPv4Address):
        if ip_obj in _CGNAT_NET:
            raise SsrfBlockedError(f"Blocked CGNAT address: {ip_obj}", url=url)
        if ip_obj in _BENCH_NET:
            raise SsrfBlockedError(f"Blocked benchmarking address: {ip_obj}", url=url)
        if ip_obj in _ZERO_NET:
            raise SsrfBlockedError(f"Blocked unspecified network address: {ip_obj}", url=url)

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    ):
        raise SsrfBlockedError(f"Blocked non-global IP address: {ip_obj}", url=url)


def _validate_ip_string(ip_str: str, url: str) -> str:
    cleaned = ip_str.strip()
    if "%" in cleaned:
        raise SsrfBlockedError(f"IPv6 zone identifier not allowed: {cleaned}", url=url)
    try:
        ip_obj = ipaddress.ip_address(cleaned)
    except ValueError as exc:
        legacy = parse_legacy_ipv4(cleaned)
        if legacy is None:
            raise InvalidUrlError(f"Invalid resolved IP address: {cleaned}", url=url) from exc
        ip_obj = ipaddress.ip_address(legacy)

    _assert_public_ip(ip_obj, url)
    return str(ip_obj)


def validate_url(url: str, resolver: DnsResolver) -> ValidatedTarget:
    """Validate URL scheme, authority, and all resolved IPs with single-lookup pinning."""
    if not isinstance(url, str) or not url.strip():
        raise InvalidUrlError("URL must be a non-empty string")

    raw = url.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise InvalidUrlError("URL contains control characters", url=raw)
    if any(ch.isspace() for ch in raw):
        raise InvalidUrlError("URL contains whitespace", url=raw)
    if "\\" in raw:
        raise SsrfBlockedError("Backslashes are not permitted in URL", url=raw)

    parsed = urlsplit(raw)
    scheme = (parsed.scheme or "").lower()
    if not scheme:
        raise InvalidUrlError("URL must include a scheme", url=raw)
    if scheme not in _ALLOWED_SCHEMES:
        raise SsrfBlockedError(f"Disallowed URL scheme: {scheme}", url=raw)

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise SsrfBlockedError("Userinfo in URL authority is not allowed", url=raw)

    if "%" in parsed.netloc:
        raise SsrfBlockedError("Percent-encoded characters or zone IDs in host are not allowed", url=raw)

    try:
        explicit_port = parsed.port
    except ValueError as exc:
        raise InvalidUrlError("Invalid port in URL", url=raw) from exc

    if explicit_port is not None and not (1 <= explicit_port <= 65535):
        raise InvalidUrlError("Port out of valid range", url=raw)

    raw_host = parsed.hostname
    if not raw_host:
        raise InvalidUrlError("URL must include a hostname", url=raw)

    hostname = raw_host.strip().lower().rstrip(".")
    if not hostname:
        raise InvalidUrlError("URL must include a non-empty hostname", url=raw)

    if hostname == "localhost" or hostname.endswith(_BLOCKED_SUFFIXES):
        raise SsrfBlockedError(f"Blocked local hostname: {hostname}", url=raw)

    # Check if host is directly an IP literal (IPv4, IPv6, or legacy integer/hex/octal/short IPv4).
    pinned_ip: str | None = None
    try:
        direct_ip = ipaddress.ip_address(hostname)
        _assert_public_ip(direct_ip, raw)
        pinned_ip = str(direct_ip)
    except ValueError:
        legacy_ip = parse_legacy_ipv4(hostname)
        if legacy_ip is not None:
            pinned_ip = _validate_ip_string(legacy_ip, raw)

    if pinned_ip is None:
        # Resolve DNS strictly ONCE for this hop and validate EVERY returned address.
        resolved_ips = resolver.resolve(hostname)
        if not resolved_ips:
            raise InvalidUrlError(f"Could not resolve hostname: {hostname}", url=raw)

        validated_ips: list[str] = []
        for ip_str in resolved_ips:
            validated_ips.append(_validate_ip_string(ip_str, raw))
        pinned_ip = validated_ips[0]

    port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    formatted_host = f"[{hostname}]" if ":" in hostname else hostname
    host_header = formatted_host if explicit_port is None else f"{formatted_host}:{port}"

    return ValidatedTarget(
        scheme=scheme,
        hostname=hostname,
        port=port,
        path_and_query=path,
        pinned_ip=pinned_ip,
        host_header=host_header,
        canonical_url=f"{scheme}://{host_header}{path}",
    )
PY

cat > "${PKG_DIR}/fetcher.py" <<'PY'
"""Hardened remote HTTP fetcher with IP pinning and hop-by-hop redirect validation."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urljoin

from .errors import InvalidUrlError, RedirectLimitError
from .metrics import MetricsStore
from .resolver import DnsResolver
from .transport import UpstreamTransport
from .validator import validate_url

_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_SENSITIVE_HEADERS = {"authorization", "cookie", "proxy-authorization"}


@dataclass(frozen=True)
class FetchResult:
    status: int
    final_url: str
    dialed_ip: str
    headers: dict[str, str]
    body_text: str
    redirects_followed: int


class ProxyFetcher:
    """Fetches remote HTTP resources using single-lookup pinned IPs."""

    def __init__(
        self,
        resolver: DnsResolver,
        transport: UpstreamTransport,
        metrics: MetricsStore,
        max_redirects: int = 5,
    ) -> None:
        self._resolver = resolver
        self._transport = transport
        self._metrics = metrics
        self._max_redirects = max_redirects

    def fetch(
        self,
        url: str,
        method: str = "GET",
        follow_redirects: bool = True,
        extra_headers: dict[str, str] | None = None,
        is_qa: bool = False,
    ) -> FetchResult:
        req_method = method.upper()
        if req_method not in ("GET", "HEAD"):
            raise InvalidUrlError(f"Unsupported HTTP method: {req_method}", url=url)

        current_url = url.strip()
        redirects = 0
        req_headers = dict(extra_headers) if extra_headers else {}
        prev_origin: tuple[str, str, int] | None = None

        while True:
            # Validate scheme, authority, and resolve DNS strictly ONCE per hop.
            target = validate_url(current_url, self._resolver)
            origin = (target.scheme, target.hostname, target.port)

            if prev_origin is not None and origin != prev_origin:
                req_headers = {
                    k: v for k, v in req_headers.items() if k.lower() not in _SENSITIVE_HEADERS
                }
            prev_origin = origin

            # Connect directly to the pinned IP without re-resolving DNS.
            resp = self._transport.request_ip(
                target_ip=target.pinned_ip,
                port=target.port,
                scheme=target.scheme,
                method=req_method,
                path_and_query=target.path_and_query,
                host_header=target.host_header,
                extra_headers=req_headers if req_headers else None,
            )

            location = resp.headers.get("location")
            if follow_redirects and resp.status in _REDIRECT_STATUSES and location:
                if redirects >= self._max_redirects:
                    raise RedirectLimitError(
                        f"Exceeded maximum redirects ({self._max_redirects})",
                        url=current_url,
                    )
                current_url = urljoin(target.canonical_url, location.strip())
                redirects += 1
                self._metrics.record_redirect(is_qa=is_qa)
                if resp.status == 303:
                    req_method = "GET"
                continue

            return FetchResult(
                status=resp.status,
                final_url=target.canonical_url,
                dialed_ip=resp.dialed_ip,
                headers=resp.headers,
                body_text=resp.body.decode("utf-8", errors="replace"),
                redirects_followed=redirects,
            )
PY

cat > "${PKG_DIR}/metrics.py" <<'PY'
"""Thread-safe metrics collector excluding X-Pilot-QA traffic."""

from __future__ import annotations

import threading


class MetricsStore:
    """Tracks external proxy request counters while excluding QA probes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests_total = 0
        self._mcp_calls_total = 0
        self._fetch_requests_total = 0
        self._ssrf_blocked_total = 0
        self._redirect_hops_total = 0

    def record_request(self, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._requests_total += 1

    def record_mcp_call(self, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._mcp_calls_total += 1

    def record_fetch(self, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._fetch_requests_total += 1

    def record_ssrf_blocked(self, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._ssrf_blocked_total += 1

    def record_redirect(self, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._redirect_hops_total += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "requests_total": self._requests_total,
                "mcp_calls_total": self._mcp_calls_total,
                "fetch_requests_total": self._fetch_requests_total,
                "ssrf_blocked_total": self._ssrf_blocked_total,
                "redirect_hops_total": self._redirect_hops_total,
            }
PY

echo "Oracle solution applied to ${PKG_DIR}"
