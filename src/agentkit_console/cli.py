"""CLI entrypoint for AgentKit Console (P2 Local Mode)."""

from __future__ import annotations

import argparse
import os
import webbrowser
from pathlib import Path

import uvicorn

from agentkit_console.app import create_app


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="agentkit-console",
        description="Read-only local multi-repo web console for AgentKit ecosystems (SQLite mode=ro).",
    )
    p.add_argument(
        "--repos",
        nargs="+",
        default=None,
        help="Repository paths to watch (defaults to AGENTKIT_CONSOLE_REPOS or current directory).",
    )
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="Open the console URL in your browser on start.")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.repos:
        raw_paths = [Path(p) for p in args.repos]
    elif os.environ.get("AGENTKIT_CONSOLE_REPOS"):
        raw_paths = [Path(p.strip()) for p in os.environ["AGENTKIT_CONSOLE_REPOS"].split(",") if p.strip()]
    else:
        raw_paths = [Path.cwd()]

    app = create_app(raw_paths)
    url = f"http://{args.host}:{args.port}"
    print(f"AgentKit Console (read-only local SQLite mode) -> {url}")
    if args.open:
        webbrowser.open(url)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
