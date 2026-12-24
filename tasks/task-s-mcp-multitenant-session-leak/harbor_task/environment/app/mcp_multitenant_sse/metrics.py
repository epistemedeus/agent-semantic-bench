"""Request metrics tracker for GET /api/metrics."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class MetricsCollector:
    """In-memory request counters.

    NOTE: Starter implementation counts X-Pilot-QA: 1 probes and /api/metrics
    self-reads in external_requests_total.
    """

    external_requests_total: int = 0
    qa_requests_excluded: int = 0
    by_path: dict[str, int] = field(default_factory=dict)

    def record(self, path: str, headers: dict[str, str]) -> None:
        self.external_requests_total += 1
        self.by_path[path] = self.by_path.get(path, 0) + 1

    def snapshot(self) -> dict[str, object]:
        return {
            "external_requests_total": self.external_requests_total,
            "qa_requests_excluded": self.qa_requests_excluded,
            "by_path": dict(self.by_path),
        }
