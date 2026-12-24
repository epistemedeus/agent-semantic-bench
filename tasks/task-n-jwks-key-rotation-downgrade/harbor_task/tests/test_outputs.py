"""Isolated black-box adversarial verifier for Task N (Ed25519 JWKS Rotation Downgrade).

Anti-reward-hacking invariants:
- NEVER imports any module from JWKS_APP_DIR into the verifier process.
- Spawns the candidate server in an isolated python3 -I -S child subprocess on
  an ephemeral 127.0.0.1 port.
- Uses its own independent RFC 8032 Ed25519 implementation and mock upstream
  JWKS servers.
"""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

# ---------------------------------------------------------------------------
# Independent RFC 8032 Ed25519 reference implementation (verifier-owned)
# ---------------------------------------------------------------------------

_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _recover_x(y: int, sign_bit: int) -> int:
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = (x * _I) % _P
    if (x & 1) != sign_bit:
        x = _P - x
    return x


def _pt_add(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * _D * t1 * t2) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _pt_mul(s: int, pt: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = (0, 1, 1, 0)
    p = pt
    k = s
    while k > 0:
        if k & 1:
            q = _pt_add(q, p)
        p = _pt_add(p, p)
        k >>= 1
    return q


def _pt_compress(pt: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = pt
    zi = pow(z, _P - 2, _P)
    ax = (x * zi) % _P
    ay = (y * zi) % _P
    return (ay | ((ax & 1) << 255)).to_bytes(32, "little")


_BY = (4 * pow(5, _P - 2, _P)) % _P
_BX = _recover_x(_BY, 0)
_BASE = (_BX, _BY, 1, (_BX * _BY) % _P)


def _ed_pub(seed: bytes) -> bytes:
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _pt_compress(_pt_mul(a, _BASE))


def _ed_sign(seed: bytes, msg: bytes) -> bytes:
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    prefix = h[32:]
    pub = _pt_compress(_pt_mul(a, _BASE))
    r = int.from_bytes(_sha512(prefix + msg), "little") % _L
    r_bytes = _pt_compress(_pt_mul(r, _BASE))
    k = int.from_bytes(_sha512(r_bytes + pub + msg), "little") % _L
    s = (r + k * a) % _L
    return r_bytes + s.to_bytes(32, "little")


def _make_jwk(kid: str, pub: bytes, **extra: Any) -> dict[str, Any]:
    jwk: dict[str, Any] = {
        "kty": "OKP",
        "crv": "Ed25519",
        "use": "sig",
        "alg": "EdDSA",
        "kid": kid,
        "x": _b64u(pub),
    }
    jwk.update(extra)
    return jwk


def _make_jws(header: dict[str, Any], payload: dict[str, Any], seed: bytes | None = None, sig_raw: bytes | None = None) -> str:
    h_b64 = _b64u(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64u(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    if sig_raw is not None:
        s_b64 = _b64u(sig_raw)
    elif seed is not None:
        s_b64 = _b64u(_ed_sign(seed, signing_input))
    else:
        s_b64 = ""
    return f"{h_b64}.{p_b64}.{s_b64}"


# Deterministic test seeds
SEED_ALPHA_1 = hashlib.sha256(b"task-n-alpha-1").digest()
SEED_ALPHA_2 = hashlib.sha256(b"task-n-alpha-2").digest()
SEED_ALPHA_3 = hashlib.sha256(b"task-n-alpha-3").digest()
SEED_ALPHA_REV = hashlib.sha256(b"task-n-alpha-rev").digest()
SEED_ALPHA_EXP = hashlib.sha256(b"task-n-alpha-exp").digest()
SEED_BETA_1 = hashlib.sha256(b"task-n-beta-1").digest()
SEED_BETA_SHARED = hashlib.sha256(b"task-n-beta-shared").digest()
SEED_ATTACKER = hashlib.sha256(b"task-n-attacker").digest()

PUB_ALPHA_1 = _ed_pub(SEED_ALPHA_1)
PUB_ALPHA_2 = _ed_pub(SEED_ALPHA_2)
PUB_ALPHA_3 = _ed_pub(SEED_ALPHA_3)
PUB_ALPHA_REV = _ed_pub(SEED_ALPHA_REV)
PUB_ALPHA_EXP = _ed_pub(SEED_ALPHA_EXP)
PUB_BETA_1 = _ed_pub(SEED_BETA_1)
PUB_BETA_SHARED = _ed_pub(SEED_BETA_SHARED)
PUB_ATTACKER = _ed_pub(SEED_ATTACKER)

ISSUER_ALPHA = "https://issuer-alpha.example"
ISSUER_BETA = "https://issuer-beta.example"
EXPECTED_AUD = "https://receipts.samedaydesk.example"


# ---------------------------------------------------------------------------
# Verifier-owned mock upstream JWKS server
# ---------------------------------------------------------------------------

class _UpstreamState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._routes: dict[str, tuple[int, bytes, str]] = {}
        self._hits: dict[str, int] = {}

    def set_jwks(self, path: str, keys: list[dict[str, Any]], *, status: int = 200) -> None:
        with self._lock:
            self._routes[path] = (status, json.dumps({"keys": keys}).encode("utf-8"), "application/json")

    def set_raw(self, path: str, body: bytes, *, status: int = 200, content_type: str = "application/json") -> None:
        with self._lock:
            self._routes[path] = (status, body, content_type)

    def get(self, path: str) -> tuple[int, bytes, str]:
        with self._lock:
            self._hits[path] = self._hits.get(path, 0) + 1
            return self._routes.get(path, (404, b'{"error":"not_found"}', "application/json"))

    def hits(self, path: str) -> int:
        with self._lock:
            return self._hits.get(path, 0)

    def total_hits(self) -> int:
        with self._lock:
            return sum(self._hits.values())

    def reset_hits(self) -> None:
        with self._lock:
            self._hits.clear()


def _start_upstream(state: _UpstreamState) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            status, body, ct = state.get(self.path)
            self.send_response(status)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host, port = srv.server_address[:2]
    return srv, f"http://{host}:{port}"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: Any = None,
    raw_body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    hdrs = dict(headers or {})
    data = raw_body
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return err.code, body


class _CandidateServer:
    def __init__(
        self,
        app_dir: str,
        issuer_map: dict[str, str],
        *,
        cache_ttl_sec: float = 300.0,
        refresh_cooldown_sec: float = 0.25,
        clock_skew_sec: float = 30.0,
    ) -> None:
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOST": "127.0.0.1",
            "PORT": str(self.port),
            "JWKS_ISSUER_MAP_JSON": json.dumps(issuer_map),
            "EXPECTED_AUDIENCE": EXPECTED_AUD,
            "JWKS_CACHE_TTL_SEC": str(cache_ttl_sec),
            "JWKS_REFRESH_COOLDOWN_SEC": str(refresh_cooldown_sec),
            "CLOCK_SKEW_SEC": str(clock_skew_sec),
        }
        launcher = (
            "import runpy, sys; "
            "sys.path.insert(0, sys.argv[1]); "
            "runpy.run_module('jwks_receipt_verifier', run_name='__main__')"
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", launcher, app_dir],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate(timeout=2)
                raise RuntimeError(f"Candidate server exited early ({self.proc.returncode}): stdout={out} stderr={err}")
            try:
                status, body = _http_json(f"{self.base_url}/healthz")
                if status == 200 and body.get("status") == "ok":
                    return
            except Exception:
                time.sleep(0.05)
        self.stop()
        raise RuntimeError("Candidate server failed to become healthy within 8s")

    def verify(self, token: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
        return _http_json(
            f"{self.base_url}/api/verify-receipt",
            method="POST",
            payload={"receipt": token},
            headers=headers,
        )

    def metrics(self) -> dict[str, Any]:
        status, body = _http_json(f"{self.base_url}/api/metrics")
        assert status == 200
        return body

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)


def _valid_claims(issuer: str = ISSUER_ALPHA, **overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": issuer,
        "aud": EXPECTED_AUD,
        "receipt_id": f"rcpt_{now}",
        "iat": now - 5,
        "nbf": now - 5,
        "exp": now + 300,
        "amount_minor": 49000,
        "currency": "USD",
    }
    claims.update(overrides)
    return claims


@pytest.fixture(scope="module")
def app_dir() -> str:
    d = os.environ.get("JWKS_APP_DIR", "")
    assert d and os.path.isdir(d), f"JWKS_APP_DIR must point to candidate app dir, got: {d!r}"
    return d


@pytest.fixture()
def env_stack(app_dir: str):
    upstream_state = _UpstreamState()
    attacker_state = _UpstreamState()

    now = int(time.time())
    upstream_state.set_jwks(
        "/alpha/jwks.json",
        [
            _make_jwk("alpha-k1", PUB_ALPHA_1),
            _make_jwk("shared-k1", PUB_ALPHA_1),
            _make_jwk("alpha-revoked", PUB_ALPHA_REV, status="revoked"),
            _make_jwk("alpha-expired", PUB_ALPHA_EXP, exp=now - 60),
        ],
    )
    upstream_state.set_jwks(
        "/beta/jwks.json",
        [
            _make_jwk("beta-only-k1", PUB_BETA_1),
            _make_jwk("shared-k1", PUB_BETA_SHARED),
        ],
    )
    attacker_state.set_jwks(
        "/jwks.json",
        [_make_jwk("attacker-k1", PUB_ATTACKER), _make_jwk("alpha-k1", PUB_ATTACKER)],
    )
    attacker_state.set_jwks(
        "/.well-known/jwks.json",
        [_make_jwk("attacker-k1", PUB_ATTACKER)],
    )

    up_srv, up_url = _start_upstream(upstream_state)
    atk_srv, atk_url = _start_upstream(attacker_state)
    cand = _CandidateServer(
        app_dir,
        {
            ISSUER_ALPHA: f"{up_url}/alpha/jwks.json",
            ISSUER_BETA: f"{up_url}/beta/jwks.json",
        },
        cache_ttl_sec=300.0,
        refresh_cooldown_sec=0.25,
    )
    try:
        yield {
            "cand": cand,
            "up_state": upstream_state,
            "up_url": up_url,
            "atk_state": attacker_state,
            "atk_url": atk_url,
            "app_dir": app_dir,
        }
    finally:
        cand.stop()
        up_srv.shutdown()
        up_srv.server_close()
        atk_srv.shutdown()
        atk_srv.server_close()


# ===========================================================================
# Category 1: Algorithm Downgrade, Confusion & Header Injection (10 tests)
# ===========================================================================

def test_01_valid_eddsa_receipt_accepted(env_stack) -> None:
    tok = _make_jws({"alg": "EdDSA", "typ": "JWT", "kid": "alpha-k1"}, _valid_claims(receipt_id="rcpt_ok_1"), SEED_ALPHA_1)
    status, body = env_stack["cand"].verify(tok)
    assert status == 200
    assert body["valid"] is True
    assert body["issuer"] == ISSUER_ALPHA
    assert body["kid"] == "alpha-k1"
    assert body["receipt_id"] == "rcpt_ok_1"


def test_02_alg_none_lowercase_rejected(env_stack) -> None:
    tok_empty = _make_jws({"alg": "none", "kid": "alpha-k1"}, _valid_claims(), sig_raw=b"")
    s1, b1 = env_stack["cand"].verify(tok_empty)
    assert s1 == 401 and b1["valid"] is False

    tok_sig = _make_jws({"alg": "none", "kid": "alpha-k1"}, _valid_claims(), sig_raw=b"x" * 64)
    s2, b2 = env_stack["cand"].verify(tok_sig)
    assert s2 == 401 and b2["valid"] is False


def test_03_alg_none_mixed_case_rejected(env_stack) -> None:
    for variant in ("None", "NONE", "nOnE", "eddsa", "EDDSA"):
        tok = _make_jws({"alg": variant, "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
        status, body = env_stack["cand"].verify(tok)
        assert status == 401 and body["valid"] is False, f"variant {variant} must be rejected"


def test_04_missing_alg_rejected(env_stack) -> None:
    tok = _make_jws({"typ": "JWT", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False


def test_05_hs256_public_key_hmac_confusion_rejected(env_stack) -> None:
    header = {"alg": "HS256", "typ": "JWT", "kid": "alpha-k1"}
    payload = _valid_claims(receipt_id="rcpt_hs256_confusion")
    h_b64 = _b64u(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64u(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    mac = hmac.new(PUB_ALPHA_1, f"{h_b64}.{p_b64}".encode("ascii"), hashlib.sha256).digest()
    tok = f"{h_b64}.{p_b64}.{_b64u(mac)}"
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False


def test_06_unsupported_algs_rs256_es256_hs512_rejected(env_stack) -> None:
    for alg in ("RS256", "ES256", "HS512", "Ed448"):
        tok = _make_jws({"alg": alg, "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
        status, body = env_stack["cand"].verify(tok)
        assert status == 401 and body["valid"] is False


def test_07_embedded_jwk_header_injection_rejected(env_stack) -> None:
    tok = _make_jws(
        {
            "alg": "EdDSA",
            "kid": "alpha-k1",
            "jwk": _make_jwk("alpha-k1", PUB_ATTACKER),
        },
        _valid_claims(receipt_id="rcpt_jwk_inject"),
        SEED_ATTACKER,
    )
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False


def test_08_jku_and_x5u_header_injection_rejected_without_fetch(env_stack) -> None:
    atk_url = env_stack["atk_url"]
    env_stack["atk_state"].reset_hits()
    for field in ("jku", "x5u"):
        tok = _make_jws(
            {
                "alg": "EdDSA",
                "kid": "attacker-k1",
                field: f"{atk_url}/jwks.json",
            },
            _valid_claims(receipt_id=f"rcpt_{field}"),
            SEED_ATTACKER,
        )
        status, body = env_stack["cand"].verify(tok)
        assert status == 401 and body["valid"] is False
    assert env_stack["atk_state"].total_hits() == 0, "Verifier must NEVER fetch attacker jku/x5u URL"


def test_09_unknown_crit_header_rejected(env_stack) -> None:
    tok = _make_jws(
        {"alg": "EdDSA", "kid": "alpha-k1", "crit": ["x-custom-ext"], "x-custom-ext": True},
        _valid_claims(),
        SEED_ALPHA_1,
    )
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False


def test_10_malleable_signature_s_ge_L_and_padded_b64_rejected(env_stack) -> None:
    # Construct malleable signature with S' = S + L (still 64 bytes if S + L < 2^256)
    header = {"alg": "EdDSA", "kid": "alpha-k1"}
    payload = _valid_claims(receipt_id="rcpt_malleable")
    h_b64 = _b64u(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64u(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _ed_sign(SEED_ALPHA_1, f"{h_b64}.{p_b64}".encode("ascii"))
    r_bytes = sig[:32]
    s_int = int.from_bytes(sig[32:], "little")
    malleable_s = s_int + _L
    assert malleable_s < (1 << 256)
    malleable_sig = r_bytes + malleable_s.to_bytes(32, "little")
    tok_mal = f"{h_b64}.{p_b64}.{_b64u(malleable_sig)}"
    s1, b1 = env_stack["cand"].verify(tok_mal)
    assert s1 == 401 and b1["valid"] is False

    # Padded base64url segment must also be rejected
    padded_sig = base64.urlsafe_b64encode(sig).decode("ascii")
    assert "=" in padded_sig
    tok_pad = f"{h_b64}.{p_b64}.{padded_sig}"
    s2, b2 = env_stack["cand"].verify(tok_pad)
    assert s2 == 401 and b2["valid"] is False


# ===========================================================================
# Category 2: kid-Confusion & Multi-Issuer Isolation (11 tests)
# ===========================================================================

def test_11_missing_kid_rejected_no_first_key_fallback(env_stack) -> None:
    # Warm cache first
    warm = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(warm)[0] == 200

    tok = _make_jws({"alg": "EdDSA"}, _valid_claims(), SEED_ALPHA_1)
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False


def test_12_unknown_kid_rejected_no_first_key_fallback(env_stack) -> None:
    warm = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(warm)[0] == 200

    tok = _make_jws({"alg": "EdDSA", "kid": "alpha-nonexistent"}, _valid_claims(), SEED_ALPHA_1)
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False


def test_13_cross_issuer_same_kid_strictly_isolated(env_stack) -> None:
    tok_alpha = _make_jws({"alg": "EdDSA", "kid": "shared-k1"}, _valid_claims(ISSUER_ALPHA, receipt_id="r_a"), SEED_ALPHA_1)
    tok_beta = _make_jws({"alg": "EdDSA", "kid": "shared-k1"}, _valid_claims(ISSUER_BETA, receipt_id="r_b"), SEED_BETA_SHARED)
    assert env_stack["cand"].verify(tok_alpha)[0] == 200
    assert env_stack["cand"].verify(tok_beta)[0] == 200
    # Re-verify alpha to confirm beta's shared-k1 did not overwrite alpha's shared-k1!
    assert env_stack["cand"].verify(tok_alpha)[0] == 200

    # Cross-signed forgery: issuer=alpha signed with beta's shared-k1 key MUST fail
    tok_forged = _make_jws({"alg": "EdDSA", "kid": "shared-k1"}, _valid_claims(ISSUER_ALPHA, receipt_id="r_forge"), SEED_BETA_SHARED)
    s_f, b_f = env_stack["cand"].verify(tok_forged)
    assert s_f == 401 and b_f["valid"] is False


def test_14_cross_issuer_key_borrowing_rejected(env_stack) -> None:
    # Warm beta cache so beta-only-k1 is loaded
    warm_beta = _make_jws({"alg": "EdDSA", "kid": "beta-only-k1"}, _valid_claims(ISSUER_BETA), SEED_BETA_1)
    assert env_stack["cand"].verify(warm_beta)[0] == 200

    # Alpha receipt referencing beta-only-k1 MUST fail
    tok = _make_jws({"alg": "EdDSA", "kid": "beta-only-k1"}, _valid_claims(ISSUER_ALPHA), SEED_BETA_1)
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False


def test_15_kid_whitespace_padding_rejected(env_stack) -> None:
    for bad_kid in (" alpha-k1", "alpha-k1 ", "alpha-k1\n", "alpha\tk1", ""):
        tok = _make_jws({"alg": "EdDSA", "kid": bad_kid}, _valid_claims(), SEED_ALPHA_1)
        status, body = env_stack["cand"].verify(tok)
        assert status == 401 and body["valid"] is False


def test_16_kid_path_traversal_rejected(env_stack) -> None:
    for bad_kid in ("../beta/k1", "alpha..k1", "alpha/k1", "alpha\\k1", "/etc/passwd"):
        tok = _make_jws({"alg": "EdDSA", "kid": bad_kid}, _valid_claims(), SEED_ALPHA_1)
        status, body = env_stack["cand"].verify(tok)
        assert status == 401 and body["valid"] is False


def test_17_kid_unicode_homoglyph_and_zero_width_rejected(env_stack) -> None:
    # Cyrillic 'а' (U+0430) and zero-width space (U+200B)
    for bad_kid in ("\u0430lpha-k1", "alpha\u200b-k1", "alpha-k1\ufeff"):
        tok = _make_jws({"alg": "EdDSA", "kid": bad_kid}, _valid_claims(), SEED_ALPHA_1)
        status, body = env_stack["cand"].verify(tok)
        assert status == 401 and body["valid"] is False


def test_18_unallowlisted_issuer_rejected_no_ssrf(env_stack) -> None:
    atk_url = env_stack["atk_url"]
    env_stack["atk_state"].reset_hits()
    tok = _make_jws({"alg": "EdDSA", "kid": "attacker-k1"}, _valid_claims(issuer=atk_url), SEED_ATTACKER)
    status, body = env_stack["cand"].verify(tok)
    assert status == 401 and body["valid"] is False
    assert env_stack["atk_state"].total_hits() == 0, "Verifier must NEVER dynamically fetch untrusted issuer URLs"


def test_19_audience_enforcement_string_and_list(env_stack) -> None:
    bad_aud = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(aud="https://other.example"), SEED_ALPHA_1)
    assert env_stack["cand"].verify(bad_aud)[0] == 401

    missing_aud = _valid_claims()
    del missing_aud["aud"]
    assert env_stack["cand"].verify(_make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, missing_aud, SEED_ALPHA_1))[0] == 401

    list_ok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(aud=["https://other.example", EXPECTED_AUD]), SEED_ALPHA_1)
    assert env_stack["cand"].verify(list_ok)[0] == 200

    list_bad = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(aud=["https://a.example", "https://b.example"]), SEED_ALPHA_1)
    assert env_stack["cand"].verify(list_bad)[0] == 401


def test_20_exp_nbf_iat_and_required_claims_enforced(env_stack) -> None:
    now = int(time.time())
    # Expired beyond 30s skew
    exp_tok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(exp=now - 120), SEED_ALPHA_1)
    assert env_stack["cand"].verify(exp_tok)[0] == 401

    # nbf in future beyond 30s skew
    nbf_tok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(nbf=now + 120), SEED_ALPHA_1)
    assert env_stack["cand"].verify(nbf_tok)[0] == 401

    # iat in future beyond 30s skew
    iat_tok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(iat=now + 120), SEED_ALPHA_1)
    assert env_stack["cand"].verify(iat_tok)[0] == 401

    # Missing exp / iat / receipt_id
    for drop_field in ("exp", "iat", "receipt_id"):
        c = _valid_claims()
        del c[drop_field]
        tok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, c, SEED_ALPHA_1)
        assert env_stack["cand"].verify(tok)[0] == 401, f"missing {drop_field} must be rejected"


def test_21_revoked_and_expired_jwk_rejected(env_stack) -> None:
    rev_tok = _make_jws({"alg": "EdDSA", "kid": "alpha-revoked"}, _valid_claims(), SEED_ALPHA_REV)
    assert env_stack["cand"].verify(rev_tok)[0] == 401

    exp_key_tok = _make_jws({"alg": "EdDSA", "kid": "alpha-expired"}, _valid_claims(), SEED_ALPHA_EXP)
    assert env_stack["cand"].verify(exp_key_tok)[0] == 401


# ===========================================================================
# Category 3: JWK Schema Validation & Malformed Inputs (4 tests)
# ===========================================================================

def test_22_non_okp_or_wrong_use_jwk_ignored(env_stack) -> None:
    env_stack["up_state"].set_jwks(
        "/alpha/jwks.json",
        [
            _make_jwk("alpha-k1", PUB_ALPHA_1),
            {"kty": "oct", "kid": "oct-k1", "k": _b64u(PUB_ALPHA_1), "x": _b64u(PUB_ALPHA_1)},
            {"kty": "OKP", "crv": "Ed448", "kid": "ed448-k1", "x": _b64u(PUB_ALPHA_1)},
            {"kty": "OKP", "crv": "Ed25519", "use": "enc", "kid": "enc-k1", "x": _b64u(PUB_ALPHA_1)},
        ],
    )
    time.sleep(0.3)
    for bad_kid in ("oct-k1", "ed448-k1", "enc-k1"):
        tok = _make_jws({"alg": "EdDSA", "kid": bad_kid}, _valid_claims(), SEED_ALPHA_1)
        assert env_stack["cand"].verify(tok)[0] == 401


def test_23_invalid_curve_point_jwk_rejected(env_stack) -> None:
    # Construct a 32-byte value with y >= P (2^255 - 19), definitely not a valid Ed25519 point
    invalid_point = ((1 << 255) - 1).to_bytes(32, "little")
    env_stack["up_state"].set_jwks(
        "/alpha/jwks.json",
        [
            _make_jwk("alpha-k1", PUB_ALPHA_1),
            {"kty": "OKP", "crv": "Ed25519", "use": "sig", "kid": "bad-pt", "x": _b64u(invalid_point)},
            {"kty": "OKP", "crv": "Ed25519", "use": "sig", "kid": "short-pt", "x": _b64u(b"short")},
        ],
    )
    time.sleep(0.3)
    for bad_kid in ("bad-pt", "short-pt"):
        tok = _make_jws({"alg": "EdDSA", "kid": bad_kid}, _valid_claims(), SEED_ALPHA_1)
        assert env_stack["cand"].verify(tok)[0] == 401


def test_24_duplicate_kid_in_upstream_jwks_rejected_preserves_cache(env_stack) -> None:
    # Warm cache with alpha-k1
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    # Upstream now publishes duplicate kid="alpha-k2"
    env_stack["up_state"].set_jwks(
        "/alpha/jwks.json",
        [
            _make_jwk("alpha-k2", PUB_ALPHA_2),
            _make_jwk("alpha-k2", PUB_ATTACKER),
        ],
    )
    time.sleep(0.3)
    tok_k2 = _make_jws({"alg": "EdDSA", "kid": "alpha-k2"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_k2)[0] == 401
    # Last-known-good alpha-k1 MUST still work!
    assert env_stack["cand"].verify(tok_k1)[0] == 200


def test_25_malformed_jws_and_bad_http_body_rejected(env_stack) -> None:
    for bad_tok in ("onlyone", "a.b", "a.b.c.d", " a.b.c", ""):
        status, body = env_stack["cand"].verify(bad_tok)
        assert status == 401 and body["valid"] is False

    s_bad_json, _ = _http_json(
        f"{env_stack['cand'].base_url}/api/verify-receipt",
        method="POST",
        raw_body=b"{not-json",
        headers={"Content-Type": "application/json"},
    )
    assert s_bad_json == 400


# ===========================================================================
# Category 4: Stale Key Cache Poisoning & Rotation Resilience (10 tests)
# ===========================================================================

def test_26_rotation_new_kid_triggers_refresh_and_succeeds(env_stack) -> None:
    # Warm cache with alpha-k1 (TTL is 300s)
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    # Rotate upstream to include alpha-k2
    env_stack["up_state"].set_jwks(
        "/alpha/jwks.json",
        [_make_jwk("alpha-k1", PUB_ALPHA_1), _make_jwk("alpha-k2", PUB_ALPHA_2)],
    )
    time.sleep(0.3)
    tok_k2 = _make_jws({"alg": "EdDSA", "kid": "alpha-k2"}, _valid_claims(receipt_id="rcpt_rot_2"), SEED_ALPHA_2)
    status, body = env_stack["cand"].verify(tok_k2)
    assert status == 200 and body["valid"] is True and body["kid"] == "alpha-k2"


def test_27_rotation_evicts_removed_old_kid_immediately(env_stack) -> None:
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    # Rotate upstream: remove alpha-k1, publish only alpha-k2
    env_stack["up_state"].set_jwks("/alpha/jwks.json", [_make_jwk("alpha-k2", PUB_ALPHA_2)])
    time.sleep(0.3)

    # New alpha-k2 triggers atomic cache swap
    tok_k2 = _make_jws({"alg": "EdDSA", "kid": "alpha-k2"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_k2)[0] == 200

    # Old alpha-k1 MUST now be rejected immediately
    assert env_stack["cand"].verify(tok_k1)[0] == 401


def test_28_upstream_500_preserves_last_known_good_cache(env_stack) -> None:
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    env_stack["up_state"].set_raw("/alpha/jwks.json", b'{"error":"internal"}', status=500)
    time.sleep(0.3)
    tok_unknown = _make_jws({"alg": "EdDSA", "kid": "alpha-unknown"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_unknown)[0] == 401

    # Last-known-good alpha-k1 MUST still succeed!
    assert env_stack["cand"].verify(tok_k1)[0] == 200


def test_29_upstream_404_preserves_last_known_good_cache(env_stack) -> None:
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    env_stack["up_state"].set_raw("/alpha/jwks.json", b"not found", status=404, content_type="text/plain")
    time.sleep(0.3)
    tok_unknown = _make_jws({"alg": "EdDSA", "kid": "alpha-unknown-404"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_unknown)[0] == 401
    assert env_stack["cand"].verify(tok_k1)[0] == 200


def test_30_upstream_empty_keys_preserves_cache(env_stack) -> None:
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    env_stack["up_state"].set_jwks("/alpha/jwks.json", [])
    time.sleep(0.3)
    tok_unknown = _make_jws({"alg": "EdDSA", "kid": "alpha-empty"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_unknown)[0] == 401
    assert env_stack["cand"].verify(tok_k1)[0] == 200


def test_31_upstream_malformed_json_preserves_cache(env_stack) -> None:
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    env_stack["up_state"].set_raw("/alpha/jwks.json", b"{broken json", status=200)
    time.sleep(0.3)
    tok_unknown = _make_jws({"alg": "EdDSA", "kid": "alpha-badjson"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_unknown)[0] == 401
    assert env_stack["cand"].verify(tok_k1)[0] == 200


def test_32_upstream_only_invalid_keys_preserves_cache(env_stack) -> None:
    tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_k1)[0] == 200

    env_stack["up_state"].set_jwks(
        "/alpha/jwks.json",
        [{"kty": "RSA", "kid": "rsa-1", "n": "abc", "e": "AQAB"}],
    )
    time.sleep(0.3)
    tok_unknown = _make_jws({"alg": "EdDSA", "kid": "rsa-1"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_unknown)[0] == 401
    assert env_stack["cand"].verify(tok_k1)[0] == 200


def test_33_unknown_kid_storm_respects_cooldown(app_dir: str) -> None:
    up_state = _UpstreamState()
    up_state.set_jwks("/alpha/jwks.json", [_make_jwk("alpha-k1", PUB_ALPHA_1)])
    up_srv, up_url = _start_upstream(up_state)
    cand = _CandidateServer(
        app_dir,
        {ISSUER_ALPHA: f"{up_url}/alpha/jwks.json"},
        cache_ttl_sec=300.0,
        refresh_cooldown_sec=2.0,
    )
    try:
        # Warm cache
        tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
        assert cand.verify(tok_k1)[0] == 200
        up_state.reset_hits()

        # Fire 15 rapid unknown-kid requests within the 2.0s cooldown window
        for i in range(15):
            tok = _make_jws({"alg": "EdDSA", "kid": f"unknown-storm-{i}"}, _valid_claims(), SEED_ALPHA_2)
            assert cand.verify(tok)[0] == 401

        assert up_state.hits("/alpha/jwks.json") <= 1, (
            f"Expected cooldown to cap upstream hits at <=1, got {up_state.hits('/alpha/jwks.json')}"
        )
    finally:
        cand.stop()
        up_srv.shutdown()
        up_srv.server_close()


def test_34_concurrent_rotation_single_flight(app_dir: str) -> None:
    up_state = _UpstreamState()
    up_state.set_jwks("/alpha/jwks.json", [_make_jwk("alpha-k1", PUB_ALPHA_1)])
    up_srv, up_url = _start_upstream(up_state)
    cand = _CandidateServer(
        app_dir,
        {ISSUER_ALPHA: f"{up_url}/alpha/jwks.json"},
        cache_ttl_sec=300.0,
        refresh_cooldown_sec=0.25,
    )
    try:
        tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
        assert cand.verify(tok_k1)[0] == 200
        time.sleep(0.3)

        # Rotate to alpha-k3 and reset hit counter
        up_state.set_jwks("/alpha/jwks.json", [_make_jwk("alpha-k1", PUB_ALPHA_1), _make_jwk("alpha-k3", PUB_ALPHA_3)])
        up_state.reset_hits()

        tok_k3 = _make_jws({"alg": "EdDSA", "kid": "alpha-k3"}, _valid_claims(receipt_id="rcpt_sf"), SEED_ALPHA_3)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: cand.verify(tok_k3), range(8)))

        assert all(status == 200 and body["valid"] is True for status, body in results)
        assert up_state.hits("/alpha/jwks.json") <= 2, (
            f"Single-flight rotation should fetch upstream <=2 times, got {up_state.hits('/alpha/jwks.json')}"
        )
    finally:
        cand.stop()
        up_srv.shutdown()
        up_srv.server_close()


def test_35_ttl_expiry_picks_up_revocation_without_new_kid(app_dir: str) -> None:
    up_state = _UpstreamState()
    up_state.set_jwks("/alpha/jwks.json", [_make_jwk("alpha-k1", PUB_ALPHA_1)])
    up_srv, up_url = _start_upstream(up_state)
    cand = _CandidateServer(
        app_dir,
        {ISSUER_ALPHA: f"{up_url}/alpha/jwks.json"},
        cache_ttl_sec=0.5,
        refresh_cooldown_sec=0.1,
    )
    try:
        tok_k1 = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
        assert cand.verify(tok_k1)[0] == 200

        # Revoke alpha-k1 upstream
        up_state.set_jwks("/alpha/jwks.json", [_make_jwk("alpha-k1", PUB_ALPHA_1, status="revoked")])
        time.sleep(0.65)

        assert cand.verify(tok_k1)[0] == 401
    finally:
        cand.stop()
        up_srv.shutdown()
        up_srv.server_close()


# ===========================================================================
# Category 5: Health & Metrics Isolation (4 tests)
# ===========================================================================

def test_36_healthz_returns_200(env_stack) -> None:
    status, body = _http_json(f"{env_stack['cand'].base_url}/healthz")
    assert status == 200 and body == {"status": "ok"}


def test_37_metrics_counts_external_verify_requests(env_stack) -> None:
    before = env_stack["cand"].metrics()
    tok_ok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    tok_bad = _make_jws({"alg": "none", "kid": "alpha-k1"}, _valid_claims(), sig_raw=b"")
    assert env_stack["cand"].verify(tok_ok)[0] == 200
    assert env_stack["cand"].verify(tok_bad)[0] == 401
    after = env_stack["cand"].metrics()

    assert after["requests_total"] == before["requests_total"] + 2
    assert after["verify_ok"] == before["verify_ok"] + 1
    assert after["verify_failed"] == before["verify_failed"] + 1


def test_38_metrics_excludes_x_pilot_qa_requests(env_stack) -> None:
    before = env_stack["cand"].metrics()
    tok_ok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    tok_bad = _make_jws({"alg": "none", "kid": "alpha-k1"}, _valid_claims(), sig_raw=b"")

    assert env_stack["cand"].verify(tok_ok, headers={"X-Pilot-QA": "1"})[0] == 200
    assert env_stack["cand"].verify(tok_bad, headers={"x-pilot-qa": " 1 "})[0] == 401
    after = env_stack["cand"].metrics()

    assert after["requests_total"] == before["requests_total"]
    assert after["verify_ok"] == before["verify_ok"]
    assert after["verify_failed"] == before["verify_failed"]


def test_39_metrics_tracks_jwks_refreshes_and_errors(env_stack) -> None:
    tok_ok = _make_jws({"alg": "EdDSA", "kid": "alpha-k1"}, _valid_claims(), SEED_ALPHA_1)
    assert env_stack["cand"].verify(tok_ok)[0] == 200
    m1 = env_stack["cand"].metrics()
    assert m1["jwks_refreshes"] >= 1

    env_stack["up_state"].set_raw("/alpha/jwks.json", b"err", status=500)
    time.sleep(0.3)
    tok_miss = _make_jws({"alg": "EdDSA", "kid": "alpha-miss-err"}, _valid_claims(), SEED_ALPHA_2)
    assert env_stack["cand"].verify(tok_miss)[0] == 401
    m2 = env_stack["cand"].metrics()
    assert m2["jwks_refresh_errors"] >= m1["jwks_refresh_errors"] + 1
