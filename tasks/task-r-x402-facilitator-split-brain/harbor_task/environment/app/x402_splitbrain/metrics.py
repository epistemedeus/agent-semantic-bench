"""Gateway request metrics tracker."""

from __future__ import annotations


class MetricsTracker:
    """Starter defect: counts X-Pilot-QA: 1 requests in external counters."""

    def __init__(self) -> None:
        self.total_requests = 0
        self.paid_requests = 0
        self.payment_required_402 = 0
        self.settled_count = 0
        self.conflict_count = 0
        self.reconciliation_pending_count = 0

    def is_qa_request(self, headers: dict[str, str]) -> bool:
        return False

    def record_request(self, headers: dict[str, str], path: str, status_code: int) -> None:
        self.total_requests += 1
        if path.startswith("/api/v1/audit/") or path.startswith("/api/v1/settlement/"):
            self.paid_requests += 1
        if status_code == 402:
            self.payment_required_402 += 1
        elif status_code == 200 and (
            path.startswith("/api/v1/audit/") or path.startswith("/api/v1/settlement/")
        ):
            self.settled_count += 1
        elif status_code == 409:
            self.conflict_count += 1
        elif status_code == 504:
            self.reconciliation_pending_count += 1

    def snapshot(self) -> dict[str, int]:
        return {
            "total_requests": self.total_requests,
            "paid_requests": self.paid_requests,
            "payment_required_402": self.payment_required_402,
            "settled_count": self.settled_count,
            "conflict_count": self.conflict_count,
            "reconciliation_pending_count": self.reconciliation_pending_count,
        }
