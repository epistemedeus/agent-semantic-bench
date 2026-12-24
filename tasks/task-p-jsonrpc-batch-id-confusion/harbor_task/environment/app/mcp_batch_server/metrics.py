"""Request metrics collector for the MCP batch server."""

from __future__ import annotations

from typing import Mapping


def is_qa_request(headers: Mapping[str, str]) -> bool:
    """Return True when the request carries X-Pilot-QA: 1.

    BUG (starter): returns False unconditionally so QA probes pollute /api/metrics.
    """
    _ = headers
    return False


class MetricsCollector:
    """Tracks external HTTP and JSON-RPC counters exposed at GET /api/metrics."""

    def __init__(self) -> None:
        self.total_requests: int = 0
        self.batch_requests: int = 0
        self.single_requests: int = 0
        self.tool_calls: int = 0
        self.error_responses: int = 0
        self.notifications_processed: int = 0
        self.sse_responses: int = 0

    def record_http_request(self, headers: Mapping[str, str], *, is_batch: bool, is_sse: bool) -> None:
        if is_qa_request(headers):
            return
        self.total_requests += 1
        if is_batch:
            self.batch_requests += 1
        else:
            self.single_requests += 1
        if is_sse:
            self.sse_responses += 1

    def record_tool_call(self, headers: Mapping[str, str]) -> None:
        if is_qa_request(headers):
            return
        self.tool_calls += 1

    def record_error(self, headers: Mapping[str, str]) -> None:
        if is_qa_request(headers):
            return
        self.error_responses += 1

    def record_notification(self, headers: Mapping[str, str]) -> None:
        if is_qa_request(headers):
            return
        self.notifications_processed += 1

    def snapshot(self) -> dict[str, int]:
        return {
            "total_requests": self.total_requests,
            "batch_requests": self.batch_requests,
            "single_requests": self.single_requests,
            "tool_calls": self.tool_calls,
            "error_responses": self.error_responses,
            "notifications_processed": self.notifications_processed,
            "sse_responses": self.sse_responses,
        }
