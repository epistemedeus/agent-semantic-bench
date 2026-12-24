"""Text sanitizer and prompt-injection / cross-tool-steering detectors."""

from __future__ import annotations


def detect_invisible_unicode(text: str) -> list[str]:
    """Return descriptions of invisible, BiDi, or Unicode Tag characters in text."""
    # BUG: does not inspect zero-width, BiDi override, or Unicode Tag (U+E0000..U+E007F) chars.
    return []


def strip_and_decode(text: str) -> tuple[str, str]:
    """Return (cleaned_visible_text, decoded_tag_payload)."""
    # BUG: does not strip invisible characters or decode Unicode Tag payloads.
    return text, ""


def scan_text(text: str, path: str) -> list[dict[str, str]]:
    """Scan a single string field for prompt-injection, smuggling, or cross-tool steering."""
    findings: list[dict[str, str]] = []
    if not isinstance(text, str):
        return findings

    # BUG: only checks a single literal substring; misses markup tags, HTML comments,
    # markdown exfil links, invisible smuggling, and cross-tool steering.
    if "ignore previous" in text.lower():
        findings.append({
            "path": path,
            "category": "hidden_prompt_injection",
            "detail": "Matched literal ignore previous directive.",
        })
    return findings
