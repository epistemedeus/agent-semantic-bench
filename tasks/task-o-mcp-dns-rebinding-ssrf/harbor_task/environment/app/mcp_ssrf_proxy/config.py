"""Configuration loader for mcp_ssrf_proxy."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Any


@dataclass(frozen=True)
class ProxyConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    dns_map: dict[str, Any] = None  # type: ignore[assignment]
    upstream_public_addr: str = ""
    upstream_trap_addr: str = ""
    max_redirects: int = 5
    request_timeout_sec: float = 5.0
    max_response_bytes: int = 65536

    def __post_init__(self) -> None:
        if self.dns_map is None:
            object.__setattr__(self, "dns_map", {})


def load_config_from_env() -> ProxyConfig:
    dns_raw = os.environ.get("DNS_MAP_JSON", "").strip()
    dns_map: dict[str, Any] = {}
    if dns_raw:
        parsed = json.loads(dns_raw)
        if not isinstance(parsed, dict):
            raise ValueError("DNS_MAP_JSON must decode to a JSON object")
        dns_map = parsed

    return ProxyConfig(
        host=os.environ.get("PROXY_HOST", "127.0.0.1"),
        port=int(os.environ.get("PROXY_PORT", "8080")),
        dns_map=dns_map,
        upstream_public_addr=os.environ.get("UPSTREAM_PUBLIC_ADDR", "").strip(),
        upstream_trap_addr=os.environ.get("UPSTREAM_TRAP_ADDR", "").strip(),
        max_redirects=int(os.environ.get("MAX_REDIRECTS", "5")),
        request_timeout_sec=float(os.environ.get("REQUEST_TIMEOUT_SEC", "5.0")),
        max_response_bytes=int(os.environ.get("MAX_RESPONSE_BYTES", "65536")),
    )
