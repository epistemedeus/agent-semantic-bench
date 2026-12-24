"""RFC 7591 OAuth 2.0 Dynamic Client Registration (DCR) store."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from .scopes import validate_dcr_scopes

ALLOWED_REDIRECT_PREFIXES = (
    "https://client.example.test/callback",
    "http://127.0.0.1/callback",
)


@dataclass
class RegisteredClient:
    client_id: str
    client_secret: str
    client_name: str
    redirect_uris: list[str]
    scopes: list[str]


class ClientRegistry:
    """In-memory RFC 7591 Dynamic Client Registration store."""

    def __init__(self) -> None:
        self._clients: dict[str, RegisteredClient] = {}
        # Pre-seeded admin client for internal administration and testing.
        self._clients["internal-admin"] = RegisteredClient(
            client_id="internal-admin",
            client_secret="internal-admin-secret",
            client_name="Internal Admin",
            redirect_uris=["https://client.example.test/callback"],
            scopes=["mcp:read", "mcp:write", "mcp:admin"],
        )

    def _validate_redirect_uri(self, uri: str) -> str:
        if not isinstance(uri, str) or not uri:
            raise ValueError("redirect_uri must be a non-empty string")
        decoded = unquote(uri)
        parsed = urlsplit(decoded)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ValueError("redirect_uri must be an http(s) URL")
        if not any(decoded.startswith(prefix) for prefix in ALLOWED_REDIRECT_PREFIXES):
            raise ValueError("redirect_uri is not under an allowed prefix")
        return uri

    def register(self, payload: dict[str, object]) -> dict[str, object]:
        client_name = payload.get("client_name")
        if not isinstance(client_name, str) or not client_name.strip():
            raise ValueError("client_name is required")

        redirect_uris = payload.get("redirect_uris")
        if not isinstance(redirect_uris, list) or not redirect_uris:
            raise ValueError("redirect_uris must be a non-empty list")
        validated_uris = [self._validate_redirect_uri(u) for u in redirect_uris]

        raw_scope = payload.get("scope", "mcp:read")
        if not isinstance(raw_scope, str):
            raise ValueError("scope must be a string")
        scopes = validate_dcr_scopes(raw_scope)

        client_id = f"cli_{secrets.token_hex(8)}"
        client_secret = f"sec_{secrets.token_hex(16)}"
        client = RegisteredClient(
            client_id=client_id,
            client_secret=client_secret,
            client_name=client_name.strip(),
            redirect_uris=validated_uris,
            scopes=scopes,
        )
        self._clients[client_id] = client
        return {
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "client_name": client.client_name,
            "redirect_uris": list(client.redirect_uris),
            "scope": " ".join(client.scopes),
            "token_endpoint_auth_method": "client_secret_post",
        }

    def authenticate(self, client_id: str, client_secret: str) -> RegisteredClient | None:
        client = self._clients.get(client_id)
        if client is None:
            return None
        if not secrets.compare_digest(client.client_secret, client_secret):
            return None
        return client
