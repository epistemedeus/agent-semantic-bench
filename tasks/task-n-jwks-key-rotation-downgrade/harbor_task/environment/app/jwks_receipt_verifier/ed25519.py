"""Pure-Python RFC 8032 Ed25519 implementation using Python stdlib only."""

from __future__ import annotations

import base64
import hashlib
import re

_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)

_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]*$")


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(data: str, *, strict: bool = True) -> bytes:
    if not isinstance(data, str):
        raise ValueError("base64url input must be str")
    if strict:
        if "=" in data or not _B64URL_RE.match(data):
            raise ValueError("invalid base64url characters")
        if len(data) % 4 == 1:
            raise ValueError("invalid base64url length")
    padded = data + "=" * ((4 - len(data) % 4) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    if strict and b64url_encode(raw) != data:
        raise ValueError("non-canonical base64url encoding")
    return raw


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _recover_x(y: int, sign_bit: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        if sign_bit:
            return None
        return 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = (x * _I) % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign_bit:
        x = _P - x
    return x


def _point_add(
    p1: tuple[int, int, int, int],
    p2: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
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
    x3 = (e * f) % _P
    y3 = (g * h) % _P
    t3 = (e * h) % _P
    z3 = (f * g) % _P
    return (x3, y3, z3, t3)


def _point_mul(s: int, pt: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = (0, 1, 1, 0)
    p = pt
    k = s
    while k > 0:
        if k & 1:
            q = _point_add(q, p)
        p = _point_add(p, p)
        k >>= 1
    return q


def _point_equal(
    p1: tuple[int, int, int, int],
    p2: tuple[int, int, int, int],
) -> bool:
    if (p1[0] * p2[2] - p2[0] * p1[2]) % _P != 0:
        return False
    if (p1[1] * p2[2] - p2[1] * p1[2]) % _P != 0:
        return False
    return True


def _point_compress(pt: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = pt
    zi = pow(z, _P - 2, _P)
    ax = (x * zi) % _P
    ay = (y * zi) % _P
    return (ay | ((ax & 1) << 255)).to_bytes(32, "little")


def _point_decompress(data: bytes) -> tuple[int, int, int, int] | None:
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign_bit = (y >> 255) & 1
    y &= (1 << 255) - 1
    x = _recover_x(y, sign_bit)
    if x is None:
        return None
    return (x, y, 1, (x * y) % _P)


_BY = (4 * pow(5, _P - 2, _P)) % _P
_BX = _recover_x(_BY, 0)
assert _BX is not None
_BASE = (_BX, _BY, 1, (_BX * _BY) % _P)


def _secret_expand(seed: bytes) -> tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key_from_seed(seed: bytes) -> bytes:
    a, _ = _secret_expand(seed)
    return _point_compress(_point_mul(a, _BASE))


def generate_keypair_from_seed(seed: bytes) -> tuple[bytes, bytes]:
    return seed, public_key_from_seed(seed)


def is_valid_public_key(public_key: bytes) -> bool:
    return _point_decompress(public_key) is not None


def sign(seed: bytes, message: bytes) -> bytes:
    a, prefix = _secret_expand(seed)
    pub = _point_compress(_point_mul(a, _BASE))
    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    r_bytes = _point_compress(_point_mul(r, _BASE))
    k = int.from_bytes(_sha512(r_bytes + pub + message), "little") % _L
    s = (r + k * a) % _L
    return r_bytes + s.to_bytes(32, "little")


def verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    if not isinstance(public_key, (bytes, bytearray)) or len(public_key) != 32:
        return False
    if not isinstance(signature, (bytes, bytearray)) or len(signature) != 64:
        return False
    a_pt = _point_decompress(bytes(public_key))
    if a_pt is None:
        return False
    r_bytes = bytes(signature[:32])
    r_pt = _point_decompress(r_bytes)
    if r_pt is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(_sha512(r_bytes + bytes(public_key) + message), "little") % _L
    lhs = _point_mul(s, _BASE)
    rhs = _point_add(r_pt, _point_mul(k, a_pt))
    return _point_equal(lhs, rhs)
