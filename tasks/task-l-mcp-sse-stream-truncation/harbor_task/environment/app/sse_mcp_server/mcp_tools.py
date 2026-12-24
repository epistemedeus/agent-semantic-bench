"""MCP tool definitions and deterministic in-memory record store."""

from __future__ import annotations

import threading
from typing import Any, Dict, List


class BackendTransientError(RuntimeError):
    """Raised when the record backend encounters a transient storage failure."""


class ToolValidationError(ValueError):
    """Raised when tool arguments fail schema validation."""


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "get_record",
        "title": "Get Record",
        "description": "Retrieve a single record by identifier from the workspace store.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Unique identifier of the record to fetch.",
                },
                "include_metadata": {
                    "type": "boolean",
                    "description": "Include owner and tag metadata in the response.",
                },
            },
            "required": ["record_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "list_records",
        "title": "List Records",
        "description": "List workspace records optionally filtered by identifier prefix.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prefix": {
                    "type": "string",
                    "description": "Optional identifier prefix filter.",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "upsert_record",
        "title": "Upsert Record",
        "description": "Create or update a workspace record and increment its version.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Unique identifier of the record to create or update.",
                },
                "value": {
                    "type": "string",
                    "description": "UTF-8 string value stored for the record.",
                },
                "metadata": {
                    "type": "object",
                    "description": "Optional structured metadata attached to the record.",
                    "properties": {
                        "owner": {
                            "type": "string",
                            "description": "Owner identifier for the record.",
                        },
                        "tag": {
                            "type": "string",
                            "description": "Classification tag for the record.",
                        },
                    },
                    "required": ["owner"],
                    "additionalProperties": False,
                },
            },
            "required": ["record_id", "value"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "delete_record",
        "title": "Delete Record",
        "description": "Remove a workspace record by identifier.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Unique identifier of the record to remove.",
                },
            },
            "required": ["record_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
]

TOOL_BY_NAME: Dict[str, Dict[str, Any]] = {tool["name"]: tool for tool in TOOL_DEFINITIONS}


class RecordStore:
    """Thread-safe deterministic record store partitioned by session_id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state_epoch = 1
        self._sessions: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def _session_map(self, session_id: str) -> Dict[str, Dict[str, Any]]:
        if session_id not in self._sessions:
            self._sessions[session_id] = {
                "doc-1": {
                    "record_id": "doc-1",
                    "value": "initial-alpha",
                    "version": 1,
                    "metadata": {"owner": "system", "tag": "seed"},
                },
                "doc-2": {
                    "record_id": "doc-2",
                    "value": "initial-beta",
                    "version": 1,
                    "metadata": {"owner": "system", "tag": "seed"},
                },
            }
        return self._sessions[session_id]

    @property
    def state_epoch(self) -> int:
        with self._lock:
            return self._state_epoch

    def is_read_only(self, tool_name: str) -> bool:
        tool = TOOL_BY_NAME.get(tool_name)
        if not tool:
            return False
        return bool(tool["annotations"]["readOnlyHint"])

    def call_tool(self, session_id: str, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if tool_name not in TOOL_BY_NAME:
            raise ToolValidationError(f"Unknown tool: {tool_name}")
        if not isinstance(arguments, dict):
            raise ToolValidationError("Tool arguments must be a JSON object")

        if tool_name == "get_record":
            return self._get_record(session_id, arguments)
        if tool_name == "list_records":
            return self._list_records(session_id, arguments)
        if tool_name == "upsert_record":
            return self._upsert_record(session_id, arguments)
        if tool_name == "delete_record":
            return self._delete_record(session_id, arguments)
        raise ToolValidationError(f"Unknown tool: {tool_name}")

    def _get_record(self, session_id: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {"record_id", "include_metadata"}
        extra = set(arguments.keys()) - allowed
        if extra or "record_id" not in arguments or not isinstance(arguments["record_id"], str):
            raise ToolValidationError("Invalid arguments for get_record")
        record_id = arguments["record_id"]
        if record_id == "__backend_error__":
            raise BackendTransientError("Simulated backend read failure")
        include_meta = bool(arguments.get("include_metadata", False))
        with self._lock:
            rec = self._session_map(session_id).get(record_id)
            if rec is None:
                return {"found": False, "record_id": record_id, "state_epoch": self._state_epoch}
            out: Dict[str, Any] = {
                "found": True,
                "record_id": rec["record_id"],
                "value": rec["value"],
                "version": rec["version"],
                "state_epoch": self._state_epoch,
            }
            if include_meta:
                out["metadata"] = dict(rec["metadata"])
            return out

    def _list_records(self, session_id: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {"prefix"}
        extra = set(arguments.keys()) - allowed
        if extra:
            raise ToolValidationError("Invalid arguments for list_records")
        prefix = arguments.get("prefix", "")
        if not isinstance(prefix, str):
            raise ToolValidationError("prefix must be a string")
        if prefix == "__backend_error__":
            raise BackendTransientError("Simulated backend list failure")
        with self._lock:
            items = [
                {
                    "record_id": rec["record_id"],
                    "value": rec["value"],
                    "version": rec["version"],
                }
                for rid, rec in sorted(self._session_map(session_id).items())
                if rid.startswith(prefix)
            ]
            return {"records": items, "count": len(items), "state_epoch": self._state_epoch}

    def _upsert_record(self, session_id: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {"record_id", "value", "metadata"}
        extra = set(arguments.keys()) - allowed
        if (
            extra
            or "record_id" not in arguments
            or "value" not in arguments
            or not isinstance(arguments["record_id"], str)
            or not isinstance(arguments["value"], str)
        ):
            raise ToolValidationError("Invalid arguments for upsert_record")
        record_id = arguments["record_id"]
        if record_id == "__backend_error__":
            raise BackendTransientError("Simulated backend write failure")
        metadata = arguments.get("metadata", {"owner": "anonymous", "tag": "default"})
        if not isinstance(metadata, dict) or "owner" not in metadata or not isinstance(metadata["owner"], str):
            raise ToolValidationError("Invalid metadata object for upsert_record")
        meta_extra = set(metadata.keys()) - {"owner", "tag"}
        if meta_extra:
            raise ToolValidationError("Unexpected metadata keys for upsert_record")

        with self._lock:
            smap = self._session_map(session_id)
            prev = smap.get(record_id)
            new_version = (prev["version"] + 1) if prev else 1
            smap[record_id] = {
                "record_id": record_id,
                "value": arguments["value"],
                "version": new_version,
                "metadata": {"owner": metadata["owner"], "tag": str(metadata.get("tag", "default"))},
            }
            self._state_epoch += 1
            return {
                "status": "upserted",
                "record_id": record_id,
                "value": arguments["value"],
                "version": new_version,
                "state_epoch": self._state_epoch,
            }

    def _delete_record(self, session_id: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {"record_id"}
        extra = set(arguments.keys()) - allowed
        if extra or "record_id" not in arguments or not isinstance(arguments["record_id"], str):
            raise ToolValidationError("Invalid arguments for delete_record")
        record_id = arguments["record_id"]
        if record_id == "__backend_error__":
            raise BackendTransientError("Simulated backend delete failure")
        with self._lock:
            smap = self._session_map(session_id)
            existed = record_id in smap
            if existed:
                del smap[record_id]
                self._state_epoch += 1
            return {
                "status": "deleted" if existed else "not_found",
                "record_id": record_id,
                "state_epoch": self._state_epoch,
            }
