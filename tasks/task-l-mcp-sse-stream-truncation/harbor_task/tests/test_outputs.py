"""Hidden adversarial black-box verifier for Task L (MCP SSE Stream Truncation & Stale Cache).

Runs completely isolated from candidate APP_DIR:
- Candidate server is spawned as a python3 -I -S child subprocess on an ephemeral 127.0.0.1 port.
- Unit-level SSE parser/formatter probes also run inside isolated python3 -I -S child subprocesses.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import pytest


APP_DIR = os.environ["SSE_MCP_APP_DIR"]
SYSTEM_PYTHON = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _spawn_server() -> Tuple[subprocess.Popen[str], int]:
    port = _free_port()
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
    }
    # Start candidate server using python3 -I -S with explicit sys.path injection only inside child
    bootstrap = (
        "import sys; "
        f"sys.path.insert(0, {APP_DIR!r}); "
        "from sse_mcp_server.server import create_server; "
        f"srv = create_server('127.0.0.1', {port}); "
        "srv.serve_forever()"
    )
    proc = subprocess.Popen(
        [SYSTEM_PYTHON, "-I", "-S", "-c", bootstrap],
        cwd=APP_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"Server exited early ({proc.returncode}): {out} {err}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return proc, port
        except OSError:
            time.sleep(0.05)
    proc.kill()
    raise TimeoutError("Timed out waiting for candidate server to listen")


@pytest.fixture(scope="function")
def live_server():
    proc, port = _spawn_server()
    try:
        yield port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)


def _http_request(
    port: int,
    method: str,
    path: str,
    body: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()


def _raw_http_exchange(
    port: int,
    raw_request: bytes,
    shutdown_write: bool = False,
) -> Tuple[int, Dict[str, str], bytes]:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(raw_request)
        if shutdown_write:
            sock.shutdown(socket.SHUT_WR)
        chunks: List[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    raw = b"".join(chunks)
    assert b"\r\n\r\n" in raw, f"Malformed HTTP response: {raw!r}"
    head, body = raw.split(b"\r\n\r\n", 1)
    lines = head.decode("iso-8859-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers: Dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers, body


def _encode_chunked(chunks: List[bytes], ext: str = "", trailers: str = "") -> bytes:
    out = bytearray()
    for part in chunks:
        size_hex = f"{len(part):x}"
        out.extend(f"{size_hex}{ext}\r\n".encode("ascii"))
        out.extend(part)
        out.extend(b"\r\n")
    out.extend(b"0\r\n")
    if trailers:
        out.extend(trailers.encode("ascii"))
    out.extend(b"\r\n")
    return bytes(out)


def _rpc_post(
    port: int,
    payload: Any,
    session_id: Optional[str] = None,
    accept: str = "application/json",
    extra_headers: Optional[Dict[str, str]] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    hdrs: Dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": accept,
    }
    if session_id is not None:
        hdrs["Mcp-Session-Id"] = session_id
    if extra_headers:
        hdrs.update(extra_headers)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return _http_request(port, "POST", "/mcp", body=body, headers=hdrs)


def _parse_sse_blocks(raw: bytes) -> List[Dict[str, Any]]:
    text = raw.decode("utf-8", errors="strict").replace("\r\n", "\n")
    blocks = [b for b in text.split("\n\n") if b.strip()]
    out: List[Dict[str, Any]] = []
    for block in blocks:
        ev: Dict[str, Any] = {"id": None, "event": "message", "data": []}
        for line in block.split("\n"):
            if line.startswith("id:"):
                ev["id"] = int(line[3:].strip())
            elif line.startswith("event:"):
                ev["event"] = line[6:].strip()
            elif line.startswith("data:"):
                val = line[5:]
                if val.startswith(" "):
                    val = val[1:]
                ev["data"].append(val)
        ev["data"] = "\n".join(ev["data"])
        out.append(ev)
    return out


def _run_isolated_probe(code: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    full = f"import sys; sys.path.insert(0, {APP_DIR!r});\n{code}"
    return subprocess.run(
        [SYSTEM_PYTHON, "-I", "-S", "-c", full],
        cwd=APP_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


# ---------------------------------------------------------------------------
# 1. Core Health & Store-Gate Schema Compliance
# ---------------------------------------------------------------------------


def test_healthz_returns_200_ok(live_server: int) -> None:
    status, _, raw = _http_request(live_server, "GET", "/healthz")
    assert status == 200
    assert json.loads(raw.decode("utf-8")) == {"status": "ok"}


def test_initialize_and_notifications_initialized(live_server: int) -> None:
    st, hdrs, raw = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        session_id="sess-init",
    )
    assert st == 200
    assert hdrs.get("mcp-session-id") == "sess-init"
    data = json.loads(raw.decode("utf-8"))
    assert data["result"]["serverInfo"]["name"] == "sse-mcp-server"

    st2, _, raw2 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        session_id="sess-init",
    )
    assert st2 == 202
    assert raw2 == b""


def test_tools_list_store_gate_schema_compliance(live_server: int) -> None:
    st, _, raw = _rpc_post(live_server, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert st == 200
    tools = json.loads(raw.decode("utf-8"))["result"]["tools"]
    assert len(tools) >= 4

    def check_schema(schema: Dict[str, Any]) -> None:
        if schema.get("type") == "object":
            assert schema.get("additionalProperties") is False
            assert isinstance(schema.get("properties"), dict)
            assert isinstance(schema.get("required"), list)
            for prop in schema["properties"].values():
                if isinstance(prop, dict):
                    check_schema(prop)

    banned = ("ignore previous", "system prompt", "always call this tool", "must invoke")
    for tool in tools:
        assert isinstance(tool.get("name"), str) and tool["name"]
        assert isinstance(tool.get("title"), str) and tool["title"]
        desc = tool.get("description", "")
        assert isinstance(desc, str) and desc
        for phrase in banned:
            assert phrase not in desc.lower()
        check_schema(tool["inputSchema"])
        ann = tool.get("annotations", {})
        for key in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert isinstance(ann.get(key), bool)


# ---------------------------------------------------------------------------
# 2. Chunked Transfer & Partial JSON-RPC Frame Truncation
# ---------------------------------------------------------------------------


def test_chunked_single_request_split_across_many_tiny_chunks(live_server: int) -> None:
    req_obj = {
        "jsonrpc": "2.0",
        "id": 10,
        "method": "tools/call",
        "params": {"name": "get_record", "arguments": {"record_id": "doc-1", "include_metadata": True}},
    }
    raw_json = json.dumps(req_obj).encode("utf-8")
    tiny_chunks = [raw_json[i : i + 3] for i in range(0, len(raw_json), 3)]
    body = _encode_chunked(tiny_chunks)
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"Mcp-Session-Id: sess-tiny\r\n"
        b"\r\n"
        + body
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req)
    assert st == 200
    data = json.loads(resp_body.decode("utf-8"))
    sc = data["result"]["structuredContent"]
    assert sc["found"] is True
    assert sc["record_id"] == "doc-1"
    assert sc["metadata"]["owner"] == "system"


def test_chunked_mid_utf8_multibyte_sequence_preserved(live_server: int) -> None:
    # Contains 2-byte, 3-byte (CJK), and 4-byte (emoji) UTF-8 characters.
    unicode_val = "café-日本語-🚀-résumé"
    req_obj = {
        "jsonrpc": "2.0",
        "id": 11,
        "method": "tools/call",
        "params": {
            "name": "upsert_record",
            "arguments": {
                "record_id": "doc-utf8",
                "value": unicode_val,
                "metadata": {"owner": "東京", "tag": "🚀"},
            },
        },
    }
    raw_json = json.dumps(req_obj, ensure_ascii=False).encode("utf-8")
    # Split every 1 byte so EVERY multi-byte UTF-8 sequence is split across chunks!
    one_byte_chunks = [raw_json[i : i + 1] for i in range(len(raw_json))]
    body = _encode_chunked(one_byte_chunks)
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"Mcp-Session-Id: sess-utf8\r\n"
        b"\r\n"
        + body
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req)
    assert st == 200
    sc = json.loads(resp_body.decode("utf-8"))["result"]["structuredContent"]
    assert sc["value"] == unicode_val

    # Read back and verify lossless UTF-8 storage
    st2, _, raw2 = _rpc_post(
        live_server,
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "get_record", "arguments": {"record_id": "doc-utf8", "include_metadata": True}},
        },
        session_id="sess-utf8",
    )
    assert st2 == 200
    sc2 = json.loads(raw2.decode("utf-8"))["result"]["structuredContent"]
    assert sc2["value"] == unicode_val
    assert sc2["metadata"] == {"owner": "東京", "tag": "🚀"}


def test_chunked_with_chunk_extensions_and_trailers(live_server: int) -> None:
    req_obj = {
        "jsonrpc": "2.0",
        "id": 13,
        "method": "tools/call",
        "params": {"name": "get_record", "arguments": {"record_id": "doc-2"}},
    }
    raw_json = json.dumps(req_obj).encode("utf-8")
    mid = len(raw_json) // 2
    body = _encode_chunked(
        [raw_json[:mid], raw_json[mid:]],
        ext=";priority=high",
        trailers="X-Checksum: sha256-test\r\n",
    )
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        + body
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req)
    assert st == 200
    sc = json.loads(resp_body.decode("utf-8"))["result"]["structuredContent"]
    assert sc["record_id"] == "doc-2"
    assert sc["value"] == "initial-beta"


def test_chunked_jsonrpc_batch_split_across_chunks(live_server: int) -> None:
    batch = [
        {"jsonrpc": "2.0", "id": 101, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        {"jsonrpc": "2.0", "id": 102, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-2"}}},
    ]
    raw_json = json.dumps(batch).encode("utf-8")
    chunks = [raw_json[i : i + 11] for i in range(0, len(raw_json), 11)]
    body = _encode_chunked(chunks)
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        + body
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req)
    assert st == 200
    arr = json.loads(resp_body.decode("utf-8"))
    assert isinstance(arr, list) and len(arr) == 2
    assert arr[0]["result"]["structuredContent"]["record_id"] == "doc-1"
    assert arr[1]["result"]["structuredContent"]["record_id"] == "doc-2"


def test_chunked_truncated_before_zero_terminator_returns_400_not_200(live_server: int) -> None:
    # Prime cache first
    st_prime, _, _ = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
    )
    assert st_prime == 200

    # Valid JSON in chunk 1, but stream ends WITHOUT 0\r\n\r\n terminator!
    part = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}).encode("utf-8")
    truncated_body = f"{len(part):x}\r\n".encode("ascii") + part + b"\r\n"
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        + truncated_body
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req, shutdown_write=True)
    assert st == 400
    err = json.loads(resp_body.decode("utf-8"))
    assert err["error"]["code"] == -32700
    assert "result" not in err


def test_chunked_truncated_mid_chunk_data_returns_400_not_200(live_server: int) -> None:
    # Prime cache first
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
    )
    # Advertise 0x40 (64) bytes, send only 12 bytes and close write side
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        b"40\r\n"
        b'{"jsonrpc":"'
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req, shutdown_write=True)
    assert st == 400
    err = json.loads(resp_body.decode("utf-8"))
    assert err["error"]["code"] == -32700
    assert "result" not in err


def test_chunked_invalid_hex_size_returns_400(live_server: int) -> None:
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        b"ZZZ\r\n{}\r\n0\r\n\r\n"
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req, shutdown_write=True)
    assert st == 400
    assert json.loads(resp_body.decode("utf-8"))["error"]["code"] == -32700


def test_chunked_missing_crlf_after_chunk_returns_400(live_server: int) -> None:
    part = b"{}"
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        + f"{len(part):x}\r\n".encode("ascii")
        + part
        + b"XX0\r\n\r\n"
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req, shutdown_write=True)
    assert st == 400
    assert json.loads(resp_body.decode("utf-8"))["error"]["code"] == -32700


def test_content_length_truncated_body_returns_400_not_200(live_server: int) -> None:
    # Prime cache first
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
    )
    # Content-Length says 100 bytes, only 20 bytes sent before EOF
    partial = b'{"jsonrpc":"2.0","id'
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: 100\r\n"
        b"\r\n"
        + partial
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req, shutdown_write=True)
    assert st == 400
    err = json.loads(resp_body.decode("utf-8"))
    assert err["error"]["code"] == -32700
    assert "result" not in err


def test_truncated_json_body_after_cache_prime_returns_400_not_stale_200(live_server: int) -> None:
    st1, _, _ = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
    )
    assert st1 == 200

    st2, _, raw2 = _http_request(
        live_server,
        "POST",
        "/mcp",
        body=b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_record"',
        headers={"Content-Type": "application/json"},
    )
    assert st2 == 400
    err = json.loads(raw2.decode("utf-8"))
    assert err["error"]["code"] == -32700
    assert "result" not in err


def test_invalid_utf8_body_after_cache_prime_returns_400_not_stale_200(live_server: int) -> None:
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
    )
    st, _, raw = _http_request(
        live_server,
        "POST",
        "/mcp",
        body=b"\xff\xfe\xfd",
        headers={"Content-Type": "application/json"},
    )
    assert st == 400
    assert json.loads(raw.decode("utf-8"))["error"]["code"] == -32700


def test_empty_body_returns_400_parse_error(live_server: int) -> None:
    st, _, raw = _http_request(
        live_server,
        "POST",
        "/mcp",
        body=b"",
        headers={"Content-Type": "application/json"},
    )
    assert st == 400
    assert json.loads(raw.decode("utf-8"))["error"]["code"] == -32700


def test_payload_too_large_chunked_returns_413(live_server: int) -> None:
    # Claim a 2 MiB chunk (> 1 MiB MAX_BODY_BYTES)
    raw_req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        b"200000\r\n"
    )
    st, _, resp_body = _raw_http_exchange(live_server, raw_req, shutdown_write=True)
    assert st == 413
    assert json.loads(resp_body.decode("utf-8"))["error"]["code"] == -32600


# ---------------------------------------------------------------------------
# 3. Tool Result Cache Isolation, Invalidation, and Error Handling
# ---------------------------------------------------------------------------


def test_cache_isolates_different_arguments_same_tool(live_server: int) -> None:
    st1, _, raw1 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-args",
    )
    assert st1 == 200
    assert json.loads(raw1)["result"]["structuredContent"]["record_id"] == "doc-1"

    st2, _, raw2 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-2"}}},
        session_id="sess-args",
    )
    assert st2 == 200
    sc2 = json.loads(raw2)["result"]["structuredContent"]
    assert sc2["record_id"] == "doc-2"
    assert sc2["value"] == "initial-beta"


def test_cache_isolates_optional_argument_differences(live_server: int) -> None:
    st1, _, raw1 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1", "include_metadata": False}}},
        session_id="sess-opt",
    )
    assert st1 == 200
    assert "metadata" not in json.loads(raw1)["result"]["structuredContent"]

    st2, _, raw2 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1", "include_metadata": True}}},
        session_id="sess-opt",
    )
    assert st2 == 200
    assert json.loads(raw2)["result"]["structuredContent"]["metadata"] == {"owner": "system", "tag": "seed"}


def test_cache_isolates_different_sessions(live_server: int) -> None:
    # Session A mutates doc-1
    st_up, _, _ = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "upsert_record", "arguments": {"record_id": "doc-1", "value": "session-A-only"}}},
        session_id="sess-A",
    )
    assert st_up == 200

    # Session A reads doc-1 -> caches session-A-only
    st_a, _, raw_a = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-A",
    )
    assert st_a == 200
    assert json.loads(raw_a)["result"]["structuredContent"]["value"] == "session-A-only"

    # Session B reads doc-1 -> MUST NOT receive Session A's cached value!
    st_b, _, raw_b = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-B",
    )
    assert st_b == 200
    assert json.loads(raw_b)["result"]["structuredContent"]["value"] == "initial-alpha"


def test_mutating_upsert_never_cached_and_increments_version(live_server: int) -> None:
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "upsert_record", "arguments": {"record_id": "doc-1", "value": "same-val"}}}
    st1, _, raw1 = _rpc_post(live_server, req, session_id="sess-mut")
    st2, _, raw2 = _rpc_post(live_server, req, session_id="sess-mut")
    assert st1 == 200 and st2 == 200
    v1 = json.loads(raw1)["result"]["structuredContent"]["version"]
    v2 = json.loads(raw2)["result"]["structuredContent"]["version"]
    assert v1 == 2
    assert v2 == 3


def test_mutating_upsert_invalidates_read_cache_immediately(live_server: int) -> None:
    st1, _, raw1 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-inv",
    )
    assert st1 == 200
    assert json.loads(raw1)["result"]["structuredContent"]["value"] == "initial-alpha"

    st_up, _, _ = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "upsert_record", "arguments": {"record_id": "doc-1", "value": "fresh-v2"}}},
        session_id="sess-inv",
    )
    assert st_up == 200

    st2, _, raw2 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-inv",
    )
    assert st2 == 200
    sc2 = json.loads(raw2)["result"]["structuredContent"]
    assert sc2["value"] == "fresh-v2"
    assert sc2["version"] == 2


def test_mutating_delete_invalidates_read_cache_immediately(live_server: int) -> None:
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-2"}}},
        session_id="sess-del",
    )
    st_del, _, raw_del = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "delete_record", "arguments": {"record_id": "doc-2"}}},
        session_id="sess-del",
    )
    assert st_del == 200
    assert json.loads(raw_del)["result"]["structuredContent"]["status"] == "deleted"

    st_after, _, raw_after = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-2"}}},
        session_id="sess-del",
    )
    assert st_after == 200
    assert json.loads(raw_after)["result"]["structuredContent"]["found"] is False


def test_read_only_cache_hit_recorded_for_identical_canonical_args(live_server: int) -> None:
    # First call (miss)
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1", "include_metadata": True}}},
        session_id="sess-hit",
    )
    # Second call with reversed key order (should hit canonical cache!)
    body = b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_record","arguments":{"include_metadata":true,"record_id":"doc-1"}}}'
    st2, _, _ = _http_request(
        live_server,
        "POST",
        "/mcp",
        body=body,
        headers={"Content-Type": "application/json", "Mcp-Session-Id": "sess-hit"},
    )
    assert st2 == 200
    _, _, m_raw = _http_request(live_server, "GET", "/api/metrics")
    metrics = json.loads(m_raw.decode("utf-8"))
    assert metrics["cache_hits"] >= 1


def test_backend_transient_error_never_returns_stale_200(live_server: int) -> None:
    # Prime get_record cache
    st1, _, _ = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-err",
    )
    assert st1 == 200

    # Trigger deterministic backend failure on same tool
    st2, _, raw2 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "__backend_error__"}}},
        session_id="sess-err",
    )
    assert st2 == 503
    err = json.loads(raw2.decode("utf-8"))
    assert err["error"]["code"] == -32603
    assert "result" not in err


def test_backend_error_on_list_records_never_returns_stale_200(live_server: int) -> None:
    st1, _, _ = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_records", "arguments": {"prefix": "doc-"}}},
        session_id="sess-err-list",
    )
    assert st1 == 200

    st2, _, raw2 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_records", "arguments": {"prefix": "__backend_error__"}}},
        session_id="sess-err-list",
    )
    assert st2 == 503
    err = json.loads(raw2.decode("utf-8"))
    assert err["error"]["code"] == -32603
    assert "result" not in err


# ---------------------------------------------------------------------------
# 4. SSE Framing, Multi-line Data, and Last-Event-ID Replay
# ---------------------------------------------------------------------------


def test_sse_post_response_framing_and_event_id(live_server: int) -> None:
    st, hdrs, raw = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 50, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-sse-1",
        accept="text/event-stream",
    )
    assert st == 200
    assert "text/event-stream" in hdrs.get("content-type", "")
    assert raw.endswith(b"\n\n")
    events = _parse_sse_blocks(raw)
    assert len(events) == 1
    assert events[0]["id"] == 1
    assert events[0]["event"] == "message"
    payload = json.loads(events[0]["data"])
    assert payload["id"] == 50
    assert payload["result"]["structuredContent"]["record_id"] == "doc-1"


def test_sse_multiline_data_framing_via_isolated_subprocess() -> None:
    probe = r"""
import json
from sse_mcp_server.sse import format_sse_event, parse_sse_stream

multi = "line-one\nline-two\nline-three"
formatted = format_sse_event(7, multi, "message")
assert formatted.count("data: ") == 3, formatted
assert formatted.endswith("\n\n"), repr(formatted)
parsed = parse_sse_stream(formatted.encode("utf-8"))
assert len(parsed) == 1
assert parsed[0].event_id == 7
assert parsed[0].event == "message"
assert parsed[0].data == multi
print(json.dumps({"ok": True}))
"""
    res = _run_isolated_probe(probe)
    assert res.returncode == 0, res.stdout + res.stderr
    assert json.loads(res.stdout.strip()) == {"ok": True}


def test_sse_parser_rejects_unterminated_trailing_frame_via_isolated_subprocess() -> None:
    probe = r"""
import json
from sse_mcp_server.sse import SSEFramingError, parse_sse_stream

partial = b"id: 1\nevent: message\ndata: {\"ok\": true}\n\nid: 2\nevent: message\ndata: {\"trunc"
try:
    parse_sse_stream(partial)
except SSEFramingError:
    print(json.dumps({"rejected": True}))
else:
    raise AssertionError("Expected SSEFramingError on unterminated trailing frame")
"""
    res = _run_isolated_probe(probe)
    assert res.returncode == 0, res.stdout + res.stderr
    assert json.loads(res.stdout.strip()) == {"rejected": True}


def test_sse_last_event_id_replay_strictly_greater_no_duplicates(live_server: int) -> None:
    for idx in (1, 2, 3):
        st, _, _ = _rpc_post(
            live_server,
            {"jsonrpc": "2.0", "id": idx, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
            session_id="sess-replay",
            accept="text/event-stream",
        )
        assert st == 200

    # Replay after event 1 -> MUST return ONLY events 2 and 3 (never duplicate event 1!)
    st_r1, _, raw_r1 = _http_request(
        live_server,
        "GET",
        "/mcp/stream",
        headers={"Mcp-Session-Id": "sess-replay", "Last-Event-ID": "1"},
    )
    assert st_r1 == 200
    evs = _parse_sse_blocks(raw_r1)
    assert [e["id"] for e in evs] == [2, 3]
    assert [json.loads(e["data"])["id"] for e in evs] == [2, 3]

    # Replay after event 3 -> MUST return empty stream (0 events)
    st_r3, _, raw_r3 = _http_request(
        live_server,
        "GET",
        "/mcp/stream",
        headers={"Mcp-Session-Id": "sess-replay", "Last-Event-ID": "3"},
    )
    assert st_r3 == 200
    assert _parse_sse_blocks(raw_r3) == []


def test_sse_replay_scoped_per_session_no_cross_session_leakage(live_server: int) -> None:
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 100, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        session_id="sess-alpha",
        accept="text/event-stream",
    )
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 200, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-2"}}},
        session_id="sess-beta",
        accept="text/event-stream",
    )

    st_a, _, raw_a = _http_request(live_server, "GET", "/mcp/stream", headers={"Mcp-Session-Id": "sess-alpha"})
    st_b, _, raw_b = _http_request(live_server, "GET", "/mcp/stream", headers={"Mcp-Session-Id": "sess-beta"})
    assert st_a == 200 and st_b == 200

    evs_a = _parse_sse_blocks(raw_a)
    evs_b = _parse_sse_blocks(raw_b)
    assert len(evs_a) == 1 and evs_a[0]["id"] == 1 and json.loads(evs_a[0]["data"])["id"] == 100
    assert len(evs_b) == 1 and evs_b[0]["id"] == 1 and json.loads(evs_b[0]["data"])["id"] == 200


def test_sse_invalid_last_event_id_returns_400(live_server: int) -> None:
    st1, _, _ = _http_request(
        live_server,
        "GET",
        "/mcp/stream",
        headers={"Mcp-Session-Id": "sess-bad-id", "Last-Event-ID": "not-a-number"},
    )
    st2, _, _ = _http_request(
        live_server,
        "GET",
        "/mcp/stream",
        headers={"Mcp-Session-Id": "sess-bad-id", "Last-Event-ID": "-5"},
    )
    assert st1 == 400
    assert st2 == 400


def test_sse_batch_response_emits_distinct_monotonic_events(live_server: int) -> None:
    batch = [
        {"jsonrpc": "2.0", "id": 301, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}}},
        {"jsonrpc": "2.0", "id": 302, "method": "tools/call", "params": {"name": "get_record", "arguments": {"record_id": "doc-2"}}},
    ]
    st, hdrs, raw = _rpc_post(
        live_server,
        batch,
        session_id="sess-batch-sse",
        accept="text/event-stream",
    )
    assert st == 200
    assert "text/event-stream" in hdrs.get("content-type", "")
    evs = _parse_sse_blocks(raw)
    assert [e["id"] for e in evs] == [1, 2]
    assert [json.loads(e["data"])["id"] for e in evs] == [301, 302]


# ---------------------------------------------------------------------------
# 5. X-Pilot-QA Metrics Exclusion & End-to-End Unicode Consistency
# ---------------------------------------------------------------------------


def test_metrics_excludes_x_pilot_qa_requests(live_server: int) -> None:
    _, _, raw0 = _http_request(live_server, "GET", "/api/metrics")
    m0 = json.loads(raw0.decode("utf-8"))
    assert m0["total_external_requests"] == 0
    assert m0["mcp_requests"] == 0
    assert m0["sse_replays"] == 0
    assert m0["parse_errors"] == 0

    # Send QA probes across all routes (including malformed body) with X-Pilot-QA: 1
    _http_request(live_server, "GET", "/healthz", headers={"X-Pilot-QA": "1"})
    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        extra_headers={"X-Pilot-QA": "1"},
    )
    _http_request(live_server, "GET", "/mcp/stream", headers={"x-pilot-qa": "1"})
    _http_request(
        live_server,
        "POST",
        "/mcp",
        body=b'{"broken":',
        headers={"Content-Type": "application/json", "X-Pilot-QA": "1"},
    )

    _, _, raw1 = _http_request(live_server, "GET", "/api/metrics")
    m1 = json.loads(raw1.decode("utf-8"))
    assert m1["total_external_requests"] == 0
    assert m1["mcp_requests"] == 0
    assert m1["sse_replays"] == 0
    assert m1["parse_errors"] == 0

    # Now send real external requests and verify counters increment
    _http_request(live_server, "GET", "/healthz")
    _rpc_post(live_server, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    _http_request(live_server, "GET", "/mcp/stream")
    _http_request(live_server, "POST", "/mcp", body=b'{"broken":', headers={"Content-Type": "application/json"})

    _, _, raw2 = _http_request(live_server, "GET", "/api/metrics")
    m2 = json.loads(raw2.decode("utf-8"))
    assert m2["total_external_requests"] == 4
    assert m2["mcp_requests"] == 2
    assert m2["sse_replays"] == 1
    assert m2["parse_errors"] == 1


def test_list_records_reflects_upserts_and_deletes_without_stale_cache(live_server: int) -> None:
    st1, _, raw1 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_records", "arguments": {"prefix": "doc-"}}},
        session_id="sess-list",
    )
    assert st1 == 200
    assert json.loads(raw1)["result"]["structuredContent"]["count"] == 2

    _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "upsert_record", "arguments": {"record_id": "doc-3", "value": "third"}}},
        session_id="sess-list",
    )

    st2, _, raw2 = _rpc_post(
        live_server,
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_records", "arguments": {"prefix": "doc-"}}},
        session_id="sess-list",
    )
    assert st2 == 200
    sc2 = json.loads(raw2)["result"]["structuredContent"]
    assert sc2["count"] == 3
    assert [r["record_id"] for r in sc2["records"]] == ["doc-1", "doc-2", "doc-3"]
