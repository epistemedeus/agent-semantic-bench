"""JSON-RPC 2.0 single and batch dispatcher."""

from __future__ import annotations

import asyncio
from typing import Any, Mapping

from .metrics import MetricsCollector
from .protocol import (
    ERR_INVALID_REQUEST,
    JSONRPC_VERSION,
    execute_method,
    is_notification,
    make_error,
    make_result,
)
from .tools import ToolRegistry


class BatchDispatcher:
    """Dispatches single and batch JSON-RPC 2.0 requests.

    Starter implementation contains deliberate async ID-confusion and
    JSON-RPC 2.0 batch protocol defects:
    1. Shared mutable self._active_request_id across await boundaries.
    2. asyncio.as_completed() completion order zipped onto original request_ids.
    3. Notifications emit null-id responses and all-notification batches return 200.
    4. Empty batch [] returns HTTP 200 with [] instead of -32600.
    5. Falsy IDs (0, "") and non-object batch elements are mishandled.
    """

    def __init__(self, tools: ToolRegistry, metrics: MetricsCollector) -> None:
        self.tools = tools
        self.metrics = metrics
        self._active_request_id: Any = None

    async def dispatch_single(
        self,
        item: Any,
        headers: Mapping[str, str],
    ) -> tuple[int, dict[str, Any] | None]:
        if not isinstance(item, dict):
            self.metrics.record_error(headers)
            return 400, make_error(None, ERR_INVALID_REQUEST, "Invalid Request: expected JSON object")

        if item.get("jsonrpc") != JSONRPC_VERSION or not isinstance(item.get("method"), str):
            self.metrics.record_error(headers)
            return 400, make_error(item.get("id"), ERR_INVALID_REQUEST, "Invalid Request")

        self._active_request_id = item.get("id")
        ok, payload = await execute_method(item, self.tools, self.metrics, headers)

        if is_notification(item):
            return 202, None

        if ok:
            return 200, make_result(self._active_request_id, payload)
        code, msg = payload
        self.metrics.record_error(headers)
        return 200, make_error(self._active_request_id, code, msg)

    async def _run_batch_item(
        self,
        item: dict[str, Any],
        headers: Mapping[str, str],
    ) -> tuple[bool, Any]:
        self._active_request_id = item.get("id")
        return await execute_method(item, self.tools, self.metrics, headers)

    async def dispatch_batch(
        self,
        items: list[Any],
        headers: Mapping[str, str],
    ) -> tuple[int, list[dict[str, Any]] | dict[str, Any] | None]:
        if len(items) == 0:
            # BUG: returns 200 [] instead of -32600 Invalid Request
            return 200, []

        request_ids: list[Any] = []
        tasks: list[asyncio.Task[tuple[bool, Any]]] = []
        for item in items:
            # BUG: crashes or mishandles non-object elements; uses item.get("id")
            request_ids.append(item.get("id") if isinstance(item, dict) else None)
            tasks.append(asyncio.create_task(self._run_batch_item(item, headers)))

        # BUG: collects results in completion order and zips with input-order IDs!
        completed: list[tuple[bool, Any]] = []
        for fut in asyncio.as_completed(tasks):
            completed.append(await fut)

        responses: list[dict[str, Any]] = []
        for req_id, (ok, payload) in zip(request_ids, completed):
            if ok:
                responses.append(make_result(req_id, payload))
            else:
                code, msg = payload
                self.metrics.record_error(headers)
                responses.append(make_error(req_id, code, msg))

        return 200, responses
