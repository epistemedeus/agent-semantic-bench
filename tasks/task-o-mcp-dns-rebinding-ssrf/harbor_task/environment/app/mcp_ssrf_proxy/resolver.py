"""Pluggable DNS resolver supporting static and sequential rebinding tables."""

from __future__ import annotations

import ipaddress
import socket
import threading
from typing import Any


def parse_legacy_ipv4(host: str) -> str | None:
    """Parse standard, integer, hex, octal, or shortened IPv4 literals."""
    raw = host.strip()
    if not raw or ":" in raw:
        return None
    parts = raw.split(".")
    if not (1 <= len(parts) <= 4):
        return None

    nums: list[int] = []
    for part in parts:
        if not part:
            return None
        try:
            if part.startswith(("0x", "0X")):
                val = int(part, 16)
            elif len(part) > 1 and part.startswith("0"):
                val = int(part, 8)
            else:
                val = int(part, 10)
        except ValueError:
            return None
        if val < 0:
            return None
        nums.append(val)

    if len(nums) == 1:
        if nums[0] > 0xFFFFFFFF:
            return None
        packed = nums[0]
    elif len(nums) == 2:
        if nums[0] > 0xFF or nums[1] > 0xFFFFFF:
            return None
        packed = (nums[0] << 24) | nums[1]
    elif len(nums) == 3:
        if nums[0] > 0xFF or nums[1] > 0xFF or nums[2] > 0xFFFF:
            return None
        packed = (nums[0] << 24) | (nums[1] << 16) | nums[2]
    else:
        if any(n > 0xFF for n in nums):
            return None
        packed = (nums[0] << 24) | (nums[1] << 16) | (nums[2] << 8) | nums[3]

    return str(ipaddress.IPv4Address(packed))


class DnsResolver:
    """Thread-safe DNS resolver with optional deterministic test table."""

    def __init__(self, dns_map: dict[str, Any] | None = None) -> None:
        self._lock = threading.Lock()
        self._dns_map: dict[str, Any] = {}
        self._counts: dict[str, int] = {}
        if dns_map:
            for key, value in dns_map.items():
                norm = key.strip().lower().rstrip(".")
                self._dns_map[norm] = value

    def lookup_count(self, hostname: str) -> int:
        norm = hostname.strip().lower().rstrip(".")
        with self._lock:
            return self._counts.get(norm, 0)

    def resolve(self, hostname: str) -> list[str]:
        raw = hostname.strip()
        if raw.startswith("[") and raw.endswith("]"):
            raw = raw[1:-1]
        norm = raw.lower().rstrip(".")

        with self._lock:
            self._counts[norm] = self._counts.get(norm, 0) + 1
            call_idx = self._counts[norm] - 1
            entry = self._dns_map.get(norm)

        if entry is not None:
            if isinstance(entry, list) and entry and isinstance(entry[0], list):
                round_idx = min(call_idx, len(entry) - 1)
                return [str(ip) for ip in entry[round_idx]]
            if isinstance(entry, list):
                return [str(ip) for ip in entry]
            return [str(entry)]

        # Standard IPv4 or IPv6 literal
        try:
            ip_obj = ipaddress.ip_address(raw)
            return [str(ip_obj)]
        except ValueError:
            pass

        # Legacy integer/hex/octal/shortened IPv4 literal
        legacy = parse_legacy_ipv4(raw)
        if legacy is not None:
            return [legacy]

        # Fallback to system resolver
        try:
            infos = socket.getaddrinfo(norm, None, proto=socket.IPPROTO_TCP)
        except OSError:
            return []

        seen: list[str] = []
        for info in infos:
            addr = info[4][0]
            if addr not in seen:
                seen.append(addr)
        return seen
