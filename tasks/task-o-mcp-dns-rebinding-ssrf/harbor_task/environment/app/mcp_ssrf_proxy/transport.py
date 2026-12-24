"""Upstream HTTP transport supporting direct IP dialing and local test routing."""

from __future__ import annotations

from dataclasses import dataclass
import http.client
import ipaddress

from .errors import UpstreamError

_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BENCH_NET = ipaddress.ip_network("198.18.0.0/15")
_ZERO_NET = ipaddress.ip_network("0.0.0.0/8")
_NAT64_WK = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


def _is_internal_network_ip(ip_str: str) -> bool:
    """Route classifier for the local test harness (public vs trap network)."""
    try:
        ip_obj = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True

    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        elif ip_obj in _NAT64_WK or ip_obj in _NAT64_LOCAL:
            return True
        elif ip_obj.sixtofour is not None and _is_internal_network_ip(str(ip_obj.sixtofour)):
            return True
        elif ip_obj.teredo is not None:
            s_ip, c_ip = ip_obj.teredo
            if _is_internal_network_ip(str(s_ip)) or _is_internal_network_ip(str(c_ip)):
                return True

    if isinstance(ip_obj, ipaddress.IPv4Address):
        if ip_obj in _CGNAT_NET or ip_obj in _BENCH_NET or ip_obj in _ZERO_NET:
            return True

    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    )


def _split_host_port(addr: str) -> tuple[str, int]:
    host, port_s = addr.rsplit(":", 1)
    return host, int(port_s)


@dataclass(frozen=True)
class RawHttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes
    dialed_ip: str


class UpstreamTransport:
    """Performs HTTP requests to a specific resolved IP address."""

    def __init__(
        self,
        upstream_public_addr: str = "",
        upstream_trap_addr: str = "",
        timeout_sec: float = 5.0,
        max_response_bytes: int = 65536,
    ) -> None:
        self._public_addr = upstream_public_addr
        self._trap_addr = upstream_trap_addr
        self._timeout = timeout_sec
        self._max_bytes = max_response_bytes

    def request_ip(
        self,
        target_ip: str,
        port: int,
        scheme: str,
        method: str,
        path_and_query: str,
        host_header: str,
        extra_headers: dict[str, str] | None = None,
    ) -> RawHttpResponse:
        headers: dict[str, str] = {
            "Host": host_header,
            "User-Agent": "mcp-ssrf-proxy/1.0",
            "X-Proxy-Dialed-IP": target_ip,
            "X-Proxy-Original-Host": host_header,
            "Connection": "close",
        }
        if extra_headers:
            for k, v in extra_headers.items():
                headers[k] = v

        conn: http.client.HTTPConnection
        if self._public_addr or self._trap_addr:
            is_internal = _is_internal_network_ip(target_ip)
            route_addr = self._trap_addr if is_internal else self._public_addr
            if not route_addr:
                raise UpstreamError(f"No mock upstream route configured for {target_ip}")
            r_host, r_port = _split_host_port(route_addr)
            conn = http.client.HTTPConnection(r_host, r_port, timeout=self._timeout)
        else:
            if scheme == "https":
                conn = http.client.HTTPSConnection(target_ip, port, timeout=self._timeout)
            else:
                conn = http.client.HTTPConnection(target_ip, port, timeout=self._timeout)

        try:
            conn.request(method, path_and_query, headers=headers)
            resp = conn.getresponse()
            body = resp.read(self._max_bytes + 1)
            if len(body) > self._max_bytes:
                body = body[: self._max_bytes]
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return RawHttpResponse(
                status=resp.status,
                headers=resp_headers,
                body=body,
                dialed_ip=target_ip,
            )
        except OSError as exc:
            raise UpstreamError(f"Upstream connection error: {exc}") from exc
        finally:
            conn.close()
