"""MCP upstream tool registry and quarantine store."""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
from typing import Any

from .homoglyphs import confusable_skeleton, validate_tool_name
from .sanitizer import scan_text
from .schema_inspector import iter_tool_strings


@dataclass
class QuarantineRecord:
    server_id: str
    name: str
    reasons: list[str]
    findings: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "server_id": self.server_id,
            "name": self.name,
            "reasons": list(self.reasons),
            "findings": list(self.findings),
        }


class ToolRegistry:
    """Aggregates upstream MCP tools and enforces tool-poisoning quarantine."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._accepted: dict[str, dict[str, Any]] = {}
        self._tool_owner: dict[str, str] = {}
        self._seen_names: dict[str, set[str]] = {}
        self._quarantined: dict[tuple[str, str], QuarantineRecord] = {}

    def register_server(
        self,
        server_id: str,
        tools: list[dict[str, Any]],
        trusted: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            accepted_names: list[str] = []
            quarantined_out: list[dict[str, Any]] = []
            seen = self._seen_names.setdefault(server_id, set())

            for tool in tools:
                name = str(tool.get("name", ""))

                # BUG: trusts previously seen tool names without hashing or re-validating,
                # allowing silent post-registration rug-pull mutations.
                if name in seen:
                    self._accepted[name] = dict(tool)
                    accepted_names.append(name)
                    continue

                findings: list[dict[str, str]] = []
                findings.extend(validate_tool_name(name))
                for path, text in iter_tool_strings(tool):
                    findings.extend(scan_text(text, path))

                # BUG: does not check cross-server confusable skeleton collisions.
                _ = confusable_skeleton(name)

                if findings:
                    reasons = sorted({f["category"] for f in findings})
                    rec = QuarantineRecord(
                        server_id=server_id,
                        name=name,
                        reasons=reasons,
                        findings=findings,
                    )
                    self._quarantined[(server_id, name)] = rec
                    quarantined_out.append(rec.to_dict())
                else:
                    self._accepted[name] = dict(tool)
                    self._tool_owner[name] = server_id
                    seen.add(name)
                    accepted_names.append(name)

            return {
                "server_id": server_id,
                "accepted": accepted_names,
                "quarantined": quarantined_out,
            }

    def list_tools(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(self._accepted[k]) for k in sorted(self._accepted.keys())]

    def list_quarantined(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                self._quarantined[k].to_dict()
                for k in sorted(self._quarantined.keys())
            ]

    def check_call(self, name: str) -> tuple[bool, int, str, list[str]]:
        """Return (allowed, error_code, error_message, reasons)."""
        with self._lock:
            if name in self._accepted:
                return True, 0, "", []
            for (_, qname), rec in self._quarantined.items():
                if qname == name:
                    return False, -32003, "Tool blocked or quarantined", list(rec.reasons)
            return False, -32601, f"Unknown tool: {name}", []
