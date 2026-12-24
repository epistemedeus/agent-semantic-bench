"""CLI entry point for mcp_ssrf_proxy."""

from __future__ import annotations

import argparse
import sys

from .config import ProxyConfig, load_config_from_env
from .server import create_server


def main(argv: list[str] | None = None) -> int:
    env_cfg = load_config_from_env()
    parser = argparse.ArgumentParser(description="Remote MCP SSRF Proxy Server")
    parser.add_argument("--host", default=env_cfg.host)
    parser.add_argument("--port", type=int, default=env_cfg.port)
    args = parser.parse_args(argv)

    cfg = ProxyConfig(
        host=args.host,
        port=args.port,
        dns_map=env_cfg.dns_map,
        upstream_public_addr=env_cfg.upstream_public_addr,
        upstream_trap_addr=env_cfg.upstream_trap_addr,
        max_redirects=env_cfg.max_redirects,
        request_timeout_sec=env_cfg.request_timeout_sec,
        max_response_bytes=env_cfg.max_response_bytes,
    )
    server = create_server(cfg)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
