"""HTTP body reading and chunked transfer framing."""

from __future__ import annotations

from typing import BinaryIO, Mapping


MAX_BODY_BYTES = 1024 * 1024


class FrameTruncationError(ValueError):
    """Raised when an HTTP or JSON-RPC frame is truncated or malformed."""


class PayloadTooLargeError(ValueError):
    """Raised when a request payload exceeds MAX_BODY_BYTES."""


def read_request_body(
    rfile: BinaryIO,
    headers: Mapping[str, str],
    max_bytes: int = MAX_BODY_BYTES,
) -> bytes:
    """Read an HTTP/1.1 request body supporting Content-Length or Transfer-Encoding: chunked."""
    te = ""
    for key, val in headers.items():
        if key.lower() == "transfer-encoding":
            te = val.lower()
            break

    if "chunked" in te:
        return read_chunked_body(rfile, max_bytes=max_bytes)

    cl_raw = None
    for key, val in headers.items():
        if key.lower() == "content-length":
            cl_raw = val.strip()
            break

    if cl_raw is None:
        return b""

    try:
        length = int(cl_raw)
    except ValueError as exc:
        raise FrameTruncationError("Invalid Content-Length header") from exc
    if length < 0:
        raise FrameTruncationError("Negative Content-Length header")
    if length > max_bytes:
        raise PayloadTooLargeError("Request body exceeds maximum size")

    # BUG: single read() may return fewer bytes than Content-Length on partial TCP frames
    # without raising FrameTruncationError.
    return rfile.read(length)


def read_chunked_body(rfile: BinaryIO, max_bytes: int = MAX_BODY_BYTES) -> bytes:
    """Decode an HTTP/1.1 chunked body.

    BUGS in starter implementation:
    1. Decodes each chunk independently as UTF-8 with errors='ignore', corrupting
       multi-byte UTF-8 sequences split across chunk boundaries.
    2. Stops after the first non-empty chunk or silently returns partial data on EOF
       instead of looping to the 0-length terminator and rejecting truncated streams.
    """
    pieces: list[str] = []
    size_line = rfile.readline()
    if not size_line:
        return b""

    raw_size = size_line.strip().split(b";", 1)[0]
    try:
        chunk_size = int(raw_size, 16)
    except ValueError:
        return b""

    if chunk_size == 0:
        return b""

    data = rfile.read(chunk_size)
    # Consume trailing CRLF if present
    rfile.readline()
    pieces.append(data.decode("utf-8", errors="ignore"))
    return "".join(pieces).encode("utf-8")
