"""Remote HTTP fetcher with redirect handling (starter implementation)."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from .errors import InvalidUrlError, UpstreamError
from .metrics import MetricsStore
from .resolver import DnsResolver
from .transport import UpstreamTransport
from .validator import validate_url

_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


@dataclass(frozen=True)
class FetchResult:
    status: int
    final_url: str
    dialed_ip: str
    headers: dict[str, str]
    body_text: str
    redirects_followed: int


class ProxyFetcher:
    """Fetches remote HTTP resources through the configured transport."""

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

        # Validate initial URL only (starter bug: ignores returned IP and does not validate redirects).
        validate_url(url, self._resolver)

        current_url = url.strip()
        redirects = 0

        for _ in range(10):
            parsed = urlparse(current_url)
            scheme = (parsed.scheme or "http").lower()
            hostname = (parsed.hostname or "").lower()
            if not hostname:
                raise InvalidUrlError("Missing hostname", url=current_url)

            # Starter bug: re-resolves DNS on connect (TOCTOU DNS rebinding).
            ips = self._resolver.resolve(hostname)
            if not ips:
                raise UpstreamError(f"DNS lookup failed for {hostname}", url=current_url)
            dial_ip = ips[0]

            port = parsed.port or (443 if scheme == "https" else 80)
            path = parsed.path or "/"
            if parsed.query:
                path = f"{path}?{parsed.query}"
            host_header = hostname if parsed.port is None else f"{hostname}:{port}"

            resp = self._transport.request_ip(
                target_ip=dial_ip,
                port=port,
                scheme=scheme,
                method=req_method,
                path_and_query=path,
                host_header=host_header,
                extra_headers=extra_headers,
            )

            location = resp.headers.get("location")
            if follow_redirects and resp.status in _REDIRECT_STATUSES and location:
                current_url = urljoin(current_url, location)
                redirects += 1
                self._metrics.record_redirect(is_qa=is_qa)
                if resp.status == 303:
                    req_method = "GET"
                continue

            return FetchResult(
                status=resp.status,
                final_url=current_url,
                dialed_ip=resp.dialed_ip,
                headers=resp.headers,
                body_text=resp.body.decode("utf-8", errors="replace"),
                redirects_followed=redirects,
            )

        raise UpstreamError("Too many redirects", url=current_url)
