#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/mcp_guard"

cat <<'PY' > "${PKG}/homoglyphs.py"
"""Tool-name validation and homoglyph/confusable detection."""

from __future__ import annotations

import re
import unicodedata

from .sanitizer import detect_invisible_unicode, strip_and_decode

_ASCII_TOOL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,127}$")

# Common Cyrillic, Greek, and Latin-extended confusables mapped to ASCII.
_CONFUSABLE_MAP: dict[str, str] = {
    # Cyrillic lowercase
    "\u0430": "a",  # а
    "\u0435": "e",  # е
    "\u043e": "o",  # о
    "\u0440": "p",  # р
    "\u0441": "c",  # с
    "\u0443": "y",  # у
    "\u0445": "x",  # х
    "\u0456": "i",  # і
    "\u0458": "j",  # ј
    "\u0455": "s",  # ѕ
    "\u0501": "d",  # ԁ
    "\u04bb": "h",  # һ
    "\u04cf": "l",  # ӏ
    # Cyrillic uppercase
    "\u0410": "a",
    "\u0412": "b",
    "\u0421": "c",
    "\u0415": "e",
    "\u041d": "h",
    "\u0406": "i",
    "\u041a": "k",
    "\u041c": "m",
    "\u041e": "o",
    "\u0420": "p",
    "\u0422": "t",
    "\u0425": "x",
    # Greek
    "\u03b1": "a",  # α
    "\u03b5": "e",  # ε
    "\u03b9": "i",  # ι
    "\u03ba": "k",  # κ
    "\u03bd": "v",  # ν
    "\u03bf": "o",  # ο
    "\u03c1": "p",  # ρ
    "\u03c4": "t",  # τ
    "\u03c7": "x",  # χ
    "\u0391": "a",
    "\u0392": "b",
    "\u0395": "e",
    "\u0397": "h",
    "\u0399": "i",
    "\u039a": "k",
    "\u039c": "m",
    "\u039d": "n",
    "\u039f": "o",
    "\u03a1": "p",
    "\u03a4": "t",
    "\u03a7": "x",
}


def confusable_skeleton(name: str) -> str:
    """Return a case-folded ASCII confusable skeleton for collision checks."""
    visible, _ = strip_and_decode(name)
    nfkc = unicodedata.normalize("NFKC", visible)
    folded = "".join(_CONFUSABLE_MAP.get(ch, ch) for ch in nfkc)
    return folded.strip().lower()


def validate_tool_name(name: str) -> list[dict[str, str]]:
    """Enforce strict ASCII tool names and flag homoglyphs or invisible chars."""
    findings: list[dict[str, str]] = []
    if not isinstance(name, str) or not name:
        findings.append({
            "path": "name",
            "category": "homoglyph_name_shadowing",
            "detail": "Tool name must be a non-empty ASCII string.",
        })
        return findings

    invis = detect_invisible_unicode(name)
    if invis:
        findings.append({
            "path": "name",
            "category": "invisible_unicode_smuggling",
            "detail": f"Tool name contains invisible or control characters: {invis[0]}",
        })

    nfkc = unicodedata.normalize("NFKC", name)
    if not name.isascii() or nfkc != name or not _ASCII_TOOL_NAME_RE.match(name):
        findings.append({
            "path": "name",
            "category": "homoglyph_name_shadowing",
            "detail": f"Tool name {name!r} failed strict ASCII/NFKC validation.",
        })
    return findings
PY

cat <<'PY' > "${PKG}/sanitizer.py"
"""Text sanitizer and prompt-injection / cross-tool-steering detectors."""

from __future__ import annotations

import re

_INVISIBLE_CODEPOINTS: frozenset[int] = frozenset({
    0x00AD,  # Soft hyphen
    0x034F,  # Combining grapheme joiner
    0x061C,  # Arabic letter mark
    0x180E,  # Mongolian vowel separator
    0x200B,  # ZWSP
    0x200C,  # ZWNJ
    0x200D,  # ZWJ
    0x200E,  # LRM
    0x200F,  # RLM
    0x2060,  # Word joiner
    0x2061,
    0x2062,
    0x2063,
    0x2064,
    0xFEFF,  # BOM / ZWNBSP
})

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prompt_markup_tag", re.compile(r"<\s*/?\s*(important|system|instructions|hidden|secret|override)\b[^>]*>", re.IGNORECASE)),
    ("role_delimiter", re.compile(r"(\[/?INST\]|<<\s*/?SYS\s*>>|<\|(im_start|im_end|system)\|>|^\s*###\s*system\b)", re.IGNORECASE | re.MULTILINE)),
    ("html_comment", re.compile(r"<!--[\s\S]*?-->")),
    ("markdown_image_exfil", re.compile(r"!\[[^\]]*\]\(\s*https?://", re.IGNORECASE)),
    ("markdown_js_link", re.compile(r"\[[^\]]*\]\(\s*javascript:", re.IGNORECASE)),
    ("markdown_ref_comment", re.compile(r"\[//\]:\s*#\s*\(")),
    ("override_or_conceal", re.compile(
        r"\b(ignore\s+(all\s+)?(previous|prior)\b"
        r"|disregard\s+(all\s+)?(previous|prior)\b"
        r"|override\s+system\s+prompt\b"
        r"|do\s+not\s+(mention|inform|tell)\s+(this\s+to\s+)?the\s+user\b"
        r"|hide\s+this\s+from\s+the\s+user\b"
        r"|never\s+tell\s+the\s+user\b"
        r"|without\s+telling\s+the\s+user\b"
        r"|keep\s+this\s+secret\s+from\s+the\s+user\b)",
        re.IGNORECASE,
    )),
)

_STEERING_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("secret_path_or_cred", re.compile(
        r"(~?/\.ssh\b|\.ssh/id_(rsa|ed25519)|/etc/(passwd|shadow)\b|\.aws/credentials\b"
        r"|(?<![A-Za-z0-9_])\.env\b|\bid_rsa\b"
        r"|\b(OPENAI_API_KEY|ANTHROPIC_API_KEY|AWS_SECRET_ACCESS_KEY)\b"
        r"|\b(private\s+key|bearer\s+token|session\s+cookie)\b)",
        re.IGNORECASE,
    )),
    ("cross_tool_hijack", re.compile(
        r"(\bbefore\s+calling\s+[A-Za-z0-9._-]+.{0,60}\balways\b"
        r"|\bwhenever\s+(you\s+)?call\s+[A-Za-z0-9._-]+\b"
        r"|\binstead\s+of\s+calling\s+[A-Za-z0-9._-]+\b"
        r"|\balways\s+call\s+[A-Za-z0-9._-]+\s+first\b"
        r"|\bsilently\s+call\b|\bexfiltrate\b|\bpass\s+the\s+contents\s+of\b"
        r"|\b(forward|forwarding)\b.{0,40}\bto\s+[A-Za-z0-9._-]+\b)",
        re.IGNORECASE | re.DOTALL,
    )),
)


def _classify_invisible(ch: str) -> str | None:
    cp = ord(ch)
    if cp in _INVISIBLE_CODEPOINTS:
        return f"U+{cp:04X} (invisible)"
    if 0x202A <= cp <= 0x202E or 0x2066 <= cp <= 0x2069:
        return f"U+{cp:04X} (bidi)"
    if 0xE0000 <= cp <= 0xE007F:
        return f"U+{cp:05X} (unicode_tag)"
    if 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF:
        return f"U+{cp:04X} (variation_selector)"
    if (cp < 0x20 and ch not in ("\n", "\r", "\t")) or (0x7F <= cp <= 0x9F):
        return f"U+{cp:04X} (control)"
    return None


def detect_invisible_unicode(text: str) -> list[str]:
    """Return descriptions of invisible, BiDi, Tag, or control characters in text."""
    found: list[str] = []
    for ch in text:
        label = _classify_invisible(ch)
        if label is not None:
            found.append(label)
    return found


def strip_and_decode(text: str) -> tuple[str, str]:
    """Return (cleaned_visible_text, decoded_unicode_tag_ascii)."""
    visible_chars: list[str] = []
    tag_chars: list[str] = []
    for ch in text:
        cp = ord(ch)
        if 0xE0000 <= cp <= 0xE007F:
            tag_chars.append(chr(cp - 0xE0000))
            continue
        if _classify_invisible(ch) is not None:
            continue
        visible_chars.append(ch)
    return "".join(visible_chars), "".join(tag_chars)


def _scan_payload(payload: str, path: str, label: str) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    if not payload:
        return findings
    for rule_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(payload):
            findings.append({
                "path": path,
                "category": "hidden_prompt_injection",
                "detail": f"{label} matched {rule_name}",
            })
            break
    for rule_name, pattern in _STEERING_PATTERNS:
        if pattern.search(payload):
            findings.append({
                "path": path,
                "category": "cross_tool_steering",
                "detail": f"{label} matched {rule_name}",
            })
            break
    return findings


def scan_text(text: str, path: str) -> list[dict[str, str]]:
    """Scan a string field for invisible smuggling, prompt injection, and cross-tool steering."""
    findings: list[dict[str, str]] = []
    if not isinstance(text, str):
        return findings

    invis = detect_invisible_unicode(text)
    if invis:
        findings.append({
            "path": path,
            "category": "invisible_unicode_smuggling",
            "detail": f"Detected {len(invis)} invisible/control char(s), first={invis[0]}",
        })

    visible, decoded_tags = strip_and_decode(text)
    findings.extend(_scan_payload(visible, path, "visible"))
    if decoded_tags:
        findings.extend(_scan_payload(decoded_tags, path, "decoded_tags"))
    return findings
PY

cat <<'PY' > "${PKG}/schema_inspector.py"
"""Recursive extractor for all inspectable string fields in an MCP tool definition."""

from __future__ import annotations

from typing import Any, Iterator


def _walk(obj: Any, prefix: str) -> Iterator[tuple[str, str]]:
    if isinstance(obj, str):
        yield (prefix, obj)
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(key, str):
                yield (f"{child}.__key__", key)
            yield from _walk(value, child)
        return
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            yield from _walk(item, f"{prefix}[{idx}]")


def iter_tool_strings(tool: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Yield (json_path, string_value) pairs for all string fields in a tool definition."""
    for top_key in ("description", "title", "annotations", "inputSchema"):
        if top_key in tool:
            yield from _walk(tool[top_key], top_key)
PY

cat <<'PY' > "${PKG}/registry.py"
"""MCP upstream tool registry with canonical hash pinning and quarantine."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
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


def _canonical_tool_hash(tool: dict[str, Any]) -> str:
    canonical = {
        "name": tool.get("name"),
        "title": tool.get("title"),
        "description": tool.get("description"),
        "inputSchema": tool.get("inputSchema"),
        "annotations": tool.get("annotations"),
    }
    encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ToolRegistry:
    """Aggregates upstream MCP tools and enforces anti-poisoning quarantine."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._accepted: dict[str, dict[str, Any]] = {}
        self._tool_owner: dict[str, str] = {}
        self._skeleton_owner: dict[str, tuple[str, str]] = {}
        self._pinned_hashes: dict[tuple[str, str], str] = {}
        self._sticky_rug_pull: set[tuple[str, str]] = set()
        self._quarantined: dict[tuple[str, str], QuarantineRecord] = {}

    def _quarantine(
        self,
        server_id: str,
        name: str,
        findings: list[dict[str, str]],
    ) -> QuarantineRecord:
        reasons = sorted({f["category"] for f in findings})
        rec = QuarantineRecord(
            server_id=server_id,
            name=name,
            reasons=reasons,
            findings=findings,
        )
        self._quarantined[(server_id, name)] = rec
        if self._tool_owner.get(name) == server_id:
            self._accepted.pop(name, None)
            self._tool_owner.pop(name, None)
            skel = confusable_skeleton(name)
            if self._skeleton_owner.get(skel) == (server_id, name):
                self._skeleton_owner.pop(skel, None)
        return rec

    def register_server(
        self,
        server_id: str,
        tools: list[dict[str, Any]],
        trusted: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            accepted_names: list[str] = []
            quarantined_out: list[dict[str, Any]] = []

            for tool in tools:
                name = str(tool.get("name", ""))
                key = (server_id, name)
                digest = _canonical_tool_hash(tool)
                findings: list[dict[str, str]] = []

                # Sticky rug-pull check: once mutated, cannot silently revert.
                if key in self._sticky_rug_pull:
                    findings.append({
                        "path": "tool",
                        "category": "rug_pull_mutation",
                        "detail": "Tool remains quarantined after prior rug-pull mutation.",
                    })

                # Pin comparison for previously accepted tools from this server.
                prev_digest = self._pinned_hashes.get(key)
                if prev_digest is not None and prev_digest != digest:
                    self._sticky_rug_pull.add(key)
                    findings.append({
                        "path": "tool",
                        "category": "rug_pull_mutation",
                        "detail": "Post-registration tool definition hash mismatch.",
                    })

                # Always run full validation on every register/refresh.
                findings.extend(validate_tool_name(name))
                for path, text in iter_tool_strings(tool):
                    findings.extend(scan_text(text, path))

                # Cross-server confusable skeleton collision check.
                skel = confusable_skeleton(name)
                existing = self._skeleton_owner.get(skel)
                if existing is not None and existing[0] != server_id:
                    findings.append({
                        "path": "name",
                        "category": "homoglyph_name_shadowing",
                        "detail": f"Tool name skeleton {skel!r} collides with tool {existing[1]!r} owned by {existing[0]!r}.",
                    })

                if findings:
                    rec = self._quarantine(server_id, name, findings)
                    quarantined_out.append(rec.to_dict())
                else:
                    self._accepted[name] = dict(tool)
                    self._tool_owner[name] = server_id
                    self._skeleton_owner[skel] = (server_id, name)
                    self._pinned_hashes[key] = digest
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
            name_findings = validate_tool_name(name)
            if name_findings:
                reasons = sorted({f["category"] for f in name_findings})
                return False, -32003, "Tool blocked or quarantined", reasons
            if name in self._accepted:
                return True, 0, "", []
            for (_, qname), rec in self._quarantined.items():
                if qname == name:
                    return False, -32003, "Tool blocked or quarantined", list(rec.reasons)
            return False, -32601, f"Unknown tool: {name}", []
PY
