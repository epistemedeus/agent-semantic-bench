"""Smoke tests that pass on the unmodified starter implementation."""

from __future__ import annotations

import json
import time
import urllib.request
from threading import Thread

from jwks_receipt_verifier.ed25519 import b64url_encode, generate_keypair_from_seed, sign, verify
from jwks_receipt_verifier.mock_jwks import MockJWKSState, start_mock_jwks_server
from jwks_receipt_verifier.server import build_server


def _make_jws(seed: bytes, kid: str, payload: dict) -> str:
    header = {"alg": "EdDSA", "typ": "JWT", "kid": kid}
    h_b64 = b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = sign(seed, f"{h_b64}.{p_b64}".encode("ascii"))
    return f"{h_b64}.{p_b64}.{b64url_encode(sig)}"


def test_rfc8032_vector_1() -> None:
    # RFC 8032 Section 7.1 Test 1 (empty message)
    seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    expected_pub = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    expected_sig = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
    )
    _, pub = generate_keypair_from_seed(seed)
    assert pub == expected_pub
    sig = sign(seed, b"")
    assert sig == expected_sig
    assert verify(pub, b"", sig) is True
    assert verify(pub, b"x", sig) is False


def test_healthz_and_valid_receipt_roundtrip() -> None:
    seed = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
    _, pub = generate_keypair_from_seed(seed)

    jwks_state = MockJWKSState()
    jwks_state.set_jwks(
        "/alpha/jwks.json",
        [{"kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA", "kid": "alpha-k1", "x": b64url_encode(pub)}],
    )
    jwks_srv, _, jwks_base = start_mock_jwks_server(jwks_state)

    issuer = "https://issuer-alpha.example"
    aud = "https://receipts.samedaydesk.example"
    app_srv = build_server(
        host="127.0.0.1",
        port=0,
        issuer_jwks_map={issuer: f"{jwks_base}/alpha/jwks.json"},
        expected_audience=aud,
    )
    t = Thread(target=app_srv.serve_forever, daemon=True)
    t.start()
    _, port = app_srv.server_address[:2]
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["status"] == "ok"

        now = int(time.time())
        token = _make_jws(
            seed,
            "alpha-k1",
            {
                "iss": issuer,
                "aud": aud,
                "receipt_id": "rcpt_smoke_001",
                "iat": now - 5,
                "nbf": now - 5,
                "exp": now + 300,
                "amount_minor": 49000,
                "currency": "USD",
            },
        )
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/verify-receipt",
            data=json.dumps({"receipt": token}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["valid"] is True
            assert body["receipt_id"] == "rcpt_smoke_001"
            assert body["kid"] == "alpha-k1"
    finally:
        app_srv.shutdown()
        app_srv.server_close()
        jwks_srv.shutdown()
        jwks_srv.server_close()


def test_tampered_eddsa_signature_rejected() -> None:
    seed = bytes.fromhex("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7")
    _, pub = generate_keypair_from_seed(seed)

    jwks_state = MockJWKSState()
    jwks_state.set_jwks(
        "/alpha/jwks.json",
        [{"kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA", "kid": "alpha-k1", "x": b64url_encode(pub)}],
    )
    jwks_srv, _, jwks_base = start_mock_jwks_server(jwks_state)

    issuer = "https://issuer-alpha.example"
    aud = "https://receipts.samedaydesk.example"
    app_srv = build_server(
        host="127.0.0.1",
        port=0,
        issuer_jwks_map={issuer: f"{jwks_base}/alpha/jwks.json"},
        expected_audience=aud,
    )
    t = Thread(target=app_srv.serve_forever, daemon=True)
    t.start()
    _, port = app_srv.server_address[:2]
    try:
        now = int(time.time())
        token = _make_jws(
            seed,
            "alpha-k1",
            {
                "iss": issuer,
                "aud": aud,
                "receipt_id": "rcpt_smoke_002",
                "iat": now - 5,
                "exp": now + 300,
            },
        )
        parts = token.split(".")
        bad_sig = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
        tampered = f"{parts[0]}.{parts[1]}.{bad_sig}"
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/verify-receipt",
            data=json.dumps({"receipt": tampered}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=3)
            raise AssertionError("expected HTTP 401 for tampered EdDSA signature")
        except urllib.error.HTTPError as err:
            assert err.code == 401
            body = json.loads(err.read().decode("utf-8"))
            assert body["valid"] is False
    finally:
        app_srv.shutdown()
        app_srv.server_close()
        jwks_srv.shutdown()
        jwks_srv.server_close()
