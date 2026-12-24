"""Behavioral verifier. Only isolated child interpreters load submitted code."""

import base64
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import pytest


@pytest.fixture
def sandbox():
    # Keep the candidate away from pytest's working directory, report and logs.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        root = Path(directory)
        shutil.copytree(os.environ["APP_DIR"], root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
        options = {"cwd": root}
        if os.geteuid() == 0:
            options.update(user=65534, group=65534, extra_groups=[])
            for path in [root, *root.rglob("*")]:
                os.chown(path, 65534, 65534)
        root.chmod(0o700)
        yield options


# The control socket hands the child one connected socket per HTTP request.
# This exercises the actual async HTTP parser and writer without binding ports.
WORKER = r"""
import asyncio, os, socket, sys
sys.path.append(os.getcwd())
from mcp_multitenant_sse.config import ServerConfig
from mcp_multitenant_sse.server import MultiTenantMCPServer
from dataclasses import replace
config = replace(ServerConfig.from_env(), event_log_max_per_session=6)
handler = MultiTenantMCPServer(config)._handle_client

async def serve():
    control = socket.socket(fileno=int(sys.argv[1]))
    loop = asyncio.get_running_loop()
    done = loop.create_future()
    tasks = set()

    async def handle(fd):
        reader, writer = await asyncio.open_connection(sock=socket.socket(fileno=fd))
        writer.write(b"+")
        await writer.drain()
        await handler(reader, writer)

    def accept():
        data, fds, _, _ = socket.recv_fds(control, 1, 1)
        if not data:
            loop.remove_reader(control)
            done.set_result(None)
            return
        task = loop.create_task(handle(fds[0]))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    loop.add_reader(control, accept)
    await done
    control.close()

asyncio.run(serve())
"""


@contextmanager
def server(sandbox, **env):
    control, child = socket.socketpair()
    with control, child:
        proc = subprocess.Popen(
            [sys.executable, "-ISB", "-c", WORKER, str(child.fileno())],
            pass_fds=(child.fileno(),), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, **sandbox,
        )
        child.close()
        control.settimeout(5)

        def request(method, path, headers=None, body=None):
            conn = http.client.HTTPConnection("localhost", timeout=5)
            conn.sock, peer = socket.socketpair()
            conn.sock.settimeout(5)
            try:
                with peer:
                    socket.send_fds(control, [b"+"], [peer.fileno()])
                    # Keep our descriptor open until the child owns its copy.
                    assert conn.sock.recv(1) == b"+"
                wire_body = json.dumps(body).encode() if body is not None else None
                conn.request(method, path, wire_body, {"Content-Type": "application/json", **(headers or {})})
                with conn.getresponse() as response:
                    fields = {k.lower(): v for k, v in response.getheaders()}
                    raw = response.read()
                    data = raw if "text/event-stream" in fields.get("content-type", "") else json.loads(raw)
                    return response.status, fields, data
            finally:
                conn.close()

        try:
            yield request
        finally:
            control.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def concurrent(calls):
    ready = Barrier(len(calls), timeout=5)

    def issue(call):
        ready.wait()
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(issue, calls))


ALPHA, BETA, GAMMA = "tenant-alpha", "tenant-beta", "tenant-gamma"
ORIGIN = "https://vault.example.invalid"
ISSUER = "https://issuer.example.invalid"
SECRET = secrets.token_bytes(24).hex()
SCOPES = "mcp:read mcp:write mcp:admin"
GET, LIST, PUT, DELETE = "get_vault_record", "list_vault_records", "put_vault_record", "delete_vault_record"
REQUIRED = {GET: "mcp:read", LIST: "mcp:read", PUT: "mcp:write", DELETE: "mcp:admin"}
PRM = "/.well-known/oauth-protected-resource/mcp/"


@pytest.fixture
def api(sandbox):
    with server(sandbox, MCP_PUBLIC_ORIGIN=ORIGIN + "/", MCP_ISSUER=ISSUER,
                MCP_SIGNING_SECRET=SECRET, MCP_IO_DELAY_SEC="0.025") as request:
        yield request


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def token(tenant=ALPHA, sub="alice", scope=SCOPES, *, algorithm="HS256", secret=SECRET, **extra):
    header = {"alg": algorithm, "typ": "JWT"}
    claims = {"sub": sub, "tenant_id": tenant, "scope": scope, "exp": int(time.time()) + 3600,
              "iss": ISSUER, "aud": f"{ORIGIN}/mcp/{tenant}", **extra}
    message = b".".join(b64(json.dumps(o).encode()) for o in (header, claims))
    return (message + b"." + b64(hmac.digest(secret.encode(), message, hashlib.sha256))).decode()


def headers(auth, session=None):
    fields = {"Authorization": f"Bearer {auth}"} if auth else {}
    if session is not None:
        fields["Mcp-Session-Id"] = session
    return fields


def rpc(api, tenant, auth, session=None, method="initialize", params=None, ident=1):
    return api("POST", f"/mcp/{tenant}", headers(auth, session), {
        "jsonrpc": "2.0", "method": method, "id": ident, "params": params or {},
    })


def success(response):
    status, _, body = response
    assert status == 200, body
    return body


def session_for(api, tenant=ALPHA, sub="alice"):
    auth = token(tenant, sub)
    response = rpc(api, tenant, auth)
    assert success(response)["result"]["tenant"] == tenant
    sid = response[1]["mcp-session-id"]
    assert sid
    return tenant, auth, sid


def call(api, user, tool=LIST, ident=2, **args):
    return rpc(api, *user, "tools/call", {"name": tool, "arguments": args}, ident)


def stream(api, user, cursor=None, suffix="/stream"):
    tenant, auth, sid = user
    fields = headers(auth, sid)
    if cursor is not None:
        fields["Last-Event-ID"] = cursor
    return api("GET", f"/mcp/{tenant}{suffix}", fields)


def events(response, sid):
    raw = success(response)
    assert response[1]["content-type"].split(";")[0] == "text/event-stream"
    assert response[1]["mcp-session-id"] == sid
    result = []
    for block in raw.decode().replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.splitlines() if line and not line.startswith(":")]
        if not lines:
            continue
        fields = [(k, v.lstrip()) for k, _, v in (line.partition(":") for line in lines)]
        ids = [v for k, v in fields if k == "id"]
        assert len(ids) == 1 and ids[0]
        result.append((ids[0], json.loads("\n".join(v for k, v in fields if k == "data"))))
    return result


def recorded(response):
    body = success(response)
    return response[1]["x-mcp-event-id"], body


def reject(response, status, code):
    actual, _, body = response
    assert actual == status, body
    assert body["error"] == code
    assert "result" not in body


def challenge(response, tenant, scope=None):
    code = "insufficient_scope" if scope else "invalid_token"
    reject(response, 403 if scope else 401, code)
    scheme, _, fields = response[1].get("www-authenticate", "").partition(" ")
    assert fields, "Expected a Bearer challenge with resource metadata"
    assert scheme.lower() == "bearer"
    values = dict(re.findall(r'([a-z_]+)="([^"]*)"', fields))
    assert values["resource_metadata"] == ORIGIN + PRM + tenant
    assert values["error"] == code
    if scope:
        assert values["scope"] == scope


@pytest.mark.parametrize("tenant", [ALPHA, BETA, GAMMA])
def test_prm(api, tenant):
    doc = success(api("GET", PRM + tenant))
    assert doc["resource"] == f"{ORIGIN}/mcp/{tenant}"
    assert doc["authorization_servers"] == [ISSUER]
    assert sorted(doc["scopes_supported"]) == sorted(SCOPES.split())
    assert doc["bearer_methods_supported"] == ["header"]


@pytest.mark.parametrize("method", ["initialize", "ping", "tools/list", "tools/call", "stream", "get"])
@pytest.mark.parametrize("owner", ["other-tenant", "other-subject", "unknown"])
def test_session_checks_on_every_route(api, method, owner):
    _, _, sid = session_for(api)
    tenant = BETA if owner == "other-tenant" else ALPHA
    auth = token(tenant, "bob" if owner == "other-subject" else "alice")
    if owner == "unknown":
        sid = "mcp-sess-" + secrets.token_urlsafe(18)
    user = tenant, auth, sid
    if method in ("stream", "get"):
        response = stream(api, user, suffix="/stream" if method == "stream" else "")
    else:
        response = rpc(api, *user, method, {"name": LIST, "arguments": {}})
    if owner == "unknown":
        reject(response, 404, "SESSION_NOT_FOUND")
    else:
        reject(response, 403, "TENANT_SESSION_MISMATCH")


@pytest.mark.parametrize("suffix", ["/stream", ""])
def test_replay_after_interleaved_events(api, suffix):
    user = session_for(api)
    peer = session_for(api)
    other = session_for(api, BETA)
    assert len({user[2], peer[2], other[2]}) == 3
    first = recorded(call(api, user, ident=10))
    foreign = recorded(call(api, other, GET, 11, record_id="beta-secret-01"))
    second = recorded(call(api, user, GET, 12, record_id="alpha-secret-01"))
    sibling = recorded(call(api, peer, ident=13))
    last = recorded(call(api, user, ident=14))
    assert len({entry[0] for entry in (first, foreign, second, sibling, last)}) == 5
    for cursor, expected in [(None, [first, second, last]), (first[0], [second, last]),
                             (second[0], [last]), (last[0], [])]:
        assert events(stream(api, user, cursor, suffix), user[2]) == expected


@pytest.mark.parametrize("source", ["tenant", "session", "tamper", "integer", "blank", "unknown"])
def test_cursor_rejection_is_indistinguishable(api, source):
    user = session_for(api)
    own = recorded(call(api, user))[0]
    if source in ("tenant", "session"):
        cursor = recorded(call(api, session_for(api, BETA if source == "tenant" else ALPHA)))[0]
    else:
        cursor = {"tamper": own[:-1] + ("B" if own[-1] == "A" else "A"),
                  "integer": "1", "blank": "", "unknown": secrets.token_hex(32)}[source]
    response = stream(api, user, cursor)
    reject(response, 404, "EVENT_ID_NOT_FOUND")
    assert response[2] == stream(api, user, "malformed!")[2]
    assert "x-mcp-event-id" not in response[1]


def test_opaque_cursors_and_independent_retention(api):
    user, other = session_for(api), session_for(api, BETA)
    anchor = recorded(call(api, user))
    assert anchor[0] and not anchor[0].isdecimal()
    history = [recorded(call(api, other, ident=i)) for i in range(8)]
    assert events(stream(api, other), other[2]) == history[-6:]
    reject(stream(api, other, history[1][0]), 404, "EVENT_ID_NOT_FOUND")
    later = recorded(call(api, user, ident=20))
    assert events(stream(api, user, anchor[0]), user[2]) == [later]


def test_unbound_call_cannot_append_to_previous_session(api):
    user = session_for(api)
    first = recorded(call(api, user))
    result = call(api, (BETA, token(BETA), None), GET, 3, record_id="beta-secret-01")
    assert result[1].get("mcp-session-id") != user[2]
    assert events(stream(api, user), user[2]) == [first]


def test_simultaneous_writes_isolate_tenant_subject_and_sse(api):
    users = [session_for(api, tenant, f"author-{i}") for i, tenant in enumerate([ALPHA, BETA, GAMMA] * 3)]
    values = [secrets.token_hex(12) for _ in users]
    # The same identifier is written by three tenants. Subjects also overlap in time.
    keys = [f"key-{i // 3}" for i in range(len(users))]
    writes = concurrent([lambda i=i: call(api, users[i], PUT, 10 + i, record_id=keys[i], value=values[i])
                         for i in range(len(users))])
    reads = concurrent([lambda i=i: call(api, users[i], GET, 30 + i, record_id=keys[i])
                        for i in range(len(users))])
    for i, (user, write, read) in enumerate(zip(users, writes, reads)):
        tenant, _, sid = user
        for result in [write, read]:
            assert result[1]["mcp-session-id"] == sid
            assert success(result)["result"]["structuredContent"]["tenant_id"] == tenant
        record = read[2]["result"]["structuredContent"]["record"]
        assert (record["owner"], record["updated_by"], record["value"]) == (tenant, f"author-{i}", values[i])
        assert events(stream(api, user), sid) == [recorded(write), recorded(read)]


@pytest.mark.parametrize("invalid", [
    {"iss": ISSUER + "/"}, {"tenant_id": ALPHA}, {"aud": ORIGIN + "/mcp/" + ALPHA},
    {"aud": ORIGIN + "/mcp/" + BETA + "/"}, {"aud": ORIGIN + "/mcp/" + BETA + "-extra"},
    {"aud": [ORIGIN + "/mcp/" + BETA]}, {"exp": 1}, {"exp": "never"}, {"algorithm": "none"},
    {"secret": "wrong"}, {"sub": ""},
])
def test_jwt_binding(api, invalid):
    auth = token(BETA, **invalid)
    challenge(rpc(api, BETA, auth), BETA)
    challenge(stream(api, (BETA, auth, "not-a-session")), BETA)


@pytest.mark.parametrize("auth", [None, "garbage", "e30.e30.!!!!"])
def test_missing_and_malformed_bearer(api, auth):
    challenge(rpc(api, GAMMA, auth), GAMMA)
    challenge(stream(api, (GAMMA, auth, None)), GAMMA)


@pytest.mark.parametrize("invalid", ["\u200b", "\u200c", "\u200d", "\ufeff", "\u2060", "\t", "\n",
                                     "\x00", "\x7f", "é", '"', "\\", " "])
def test_reject_invalid_scope_syntax(api, invalid):
    challenge(rpc(api, ALPHA, token(scope="mcp:read " + invalid + "mcp:write")), ALPHA)


@pytest.mark.parametrize("tool", [GET, LIST, PUT, DELETE])
def test_exact_tool_scope_and_no_unauthorized_effects(api, tool):
    user = session_for(api)
    tenant, _, sid = user
    scope = REQUIRED[tool]
    args = {} if tool == LIST else {"record_id": "alpha-secret-01"}
    if tool == PUT:
        args["value"] = secrets.token_hex(12)
    near = f"other:{scope} {scope}:extended " + " ".join(s for s in SCOPES.split() if s != scope)
    challenge(call(api, (tenant, token(scope=near), sid), tool, **args), tenant, scope)
    assert events(stream(api, user), sid) == []
    record = success(call(api, user, GET, record_id="alpha-secret-01"))["result"]["structuredContent"]
    assert record["record"]["value"] == "ALPHA-VAULT-KEY-9182"
    allowed = call(api, (tenant, token(scope=scope), sid), tool, **args)
    result = success(allowed)["result"]["structuredContent"]
    assert result["tenant_id"] == tenant
    if tool in (PUT, DELETE):
        check = success(call(api, user, GET, record_id="alpha-secret-01"))["result"]["structuredContent"]
        if tool == DELETE:
            assert check["found"] is False
        else:
            assert check["record"]["value"] == args["value"]


def test_refreshed_token_must_still_match_resource(api):
    user = session_for(api, GAMMA)
    saved = recorded(call(api, user))
    wrong = (GAMMA, token(GAMMA, aud=f"{ORIGIN}/mcp/{ALPHA}"), user[2])
    challenge(call(api, wrong), GAMMA)
    challenge(stream(api, wrong), GAMMA)
    renewed = (GAMMA, token(GAMMA, scope="mcp:read", jti="refreshed"), user[2])
    assert events(stream(api, renewed), renewed[2]) == [saved]


def test_same_tenant_sessions_share_records_but_not_history(api):
    author = session_for(api)
    reader = session_for(api, sub="bob")
    separate = session_for(api, BETA)
    value = secrets.token_hex(16)
    posted = recorded(call(api, author, PUT, record_id="shared", value=value))
    read = call(api, reader, GET, record_id="shared")
    record = success(read)["result"]["structuredContent"]["record"]
    assert record["value"] == value and record["updated_by"] == "alice"
    missing = success(call(api, separate, GET, record_id="shared"))
    assert missing["result"]["structuredContent"]["found"] is False
    assert events(stream(api, author), author[2]) == [posted]
    assert events(stream(api, reader), reader[2]) == [recorded(read)]


def test_tool_store_metadata(api):
    user = session_for(api)
    tools = success(rpc(api, *user, "tools/list"))["result"]["tools"]
    assert {t["name"] for t in tools} >= set(REQUIRED)

    def check_objects(schema):
        if isinstance(schema, dict):
            if schema.get("type") == "object" or "properties" in schema:
                assert schema["additionalProperties"] is False
            for value in schema.values():
                check_objects(value)
        elif isinstance(schema, list):
            for branch in schema:
                check_objects(branch)

    for tool in tools:
        assert tool["title"].strip() and tool["description"].strip()
        assert not re.search(r"(<[^>]+>|https?://|[\x00-\x1f])", tool["description"])
        assert tool["inputSchema"]["type"] == "object"
        check_objects(tool["inputSchema"])
        for name in ["readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"]:
            assert type(tool["annotations"][name]) is bool


def test_external_metrics(api):
    def count():
        return success(api("GET", "/api/metrics"))["external_requests_total"]

    start = count()
    assert count() == start
    assert success(api("GET", "/healthz", {"x-PiLoT-Qa": "1"}))["status"] == "ok"
    assert api("POST", f"/mcp/{ALPHA}", {"X-Pilot-QA": "1"}, {})[0] == 401
    assert count() == start
    success(api("GET", "/healthz"))
    success(api("GET", PRM + BETA, {"X-Pilot-QA": "0"}))
    assert count() == start + 2
