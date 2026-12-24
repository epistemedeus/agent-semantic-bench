"""Domain exceptions for MCP SSRF Proxy."""

from __future__ import annotations


class ProxyError(Exception):
    """Base error for proxy fetch failures."""

    def __init__(
        self,
        error_code: str,
        reason: str,
        http_status: int = 400,
        url: str = "",
    ) -> None:
        super().__init__(reason)
        self.error_code = error_code
        self.reason = reason
        self.http_status = http_status
        self.url = url

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "ok": False,
            "error_code": self.error_code,
            "reason": self.reason,
        }
        if self.url:
            payload["url"] = self.url
        return payload


class SsrfBlockedError(ProxyError):
    """Raised when a URL or resolved IP violates SSRF policy."""

    def __init__(self, reason: str, url: str = "") -> None:
        super().__init__(
            error_code="SSRF_BLOCKED",
            reason=reason,
            http_status=403,
            url=url,
        )


class InvalidUrlError(ProxyError):
    """Raised when a URL is malformed or uses an unsupported scheme."""

    def __init__(self, reason: str, url: str = "") -> None:
        super().__init__(
            error_code="INVALID_URL",
            reason=reason,
            http_status=422,
            url=url,
        )


class RedirectLimitError(ProxyError):
    """Raised when a redirect chain exceeds max_redirects."""

    def __init__(self, reason: str, url: str = "") -> None:
        super().__init__(
            error_code="REDIRECT_LIMIT_EXCEEDED",
            reason=reason,
            http_status=422,
            url=url,
        )


class UpstreamError(ProxyError):
    """Raised when an upstream connection fails."""

    def __init__(self, reason: str, url: str = "") -> None:
        super().__init__(
            error_code="UPSTREAM_ERROR",
            reason=reason,
            http_status=502,
            url=url,
        )
