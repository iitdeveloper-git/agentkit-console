"""CLI entrypoint for AgentKit Console (P2 Local Mode)."""

from __future__ import annotations

import argparse
import os
import webbrowser
from pathlib import Path

import uvicorn

from agentkit_console.app import create_app
from agentkit_console.registry import get_registered_repo_paths, register_project


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    if argv and argv[0] == "add-project":
        p = argparse.ArgumentParser(prog="agentkit-console add-project")
        p.add_argument("cmd", help=argparse.SUPPRESS)
        p.add_argument("path", help="Local path to the repository")
        p.add_argument("--product", default="", help="Human-friendly product display name")
        p.add_argument("--setup", default="", choices=["", "Basic", "Standard", "Full"])
        p.add_argument("--owner", default="", help="Project owner name/email")
        return p.parse_args(argv)

    p = argparse.ArgumentParser(
        prog="agentkit-console",
        description="Read-only local multi-repo web console for AgentKit ecosystems (SQLite mode=ro).",
    )
    p.add_argument(
        "--repos",
        nargs="+",
        default=None,
        help="Repository paths to watch (defaults to ~/.agentkit/registry.json, AGENTKIT_CONSOLE_REPOS, or cwd).",
    )
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="Open the console URL in your browser on start.")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    import sys
    raw_argv = sys.argv[1:] if argv is None else argv
    args = parse_args(raw_argv)

    if getattr(args, "cmd", None) == "add-project":
        entry = register_project(
            Path(args.path),
            product_name=args.product,
            setup_level=args.setup,
            owner=args.owner,
        )
        print(f"Registered {entry['display_name']} ({entry['profile']}) -> {entry['path']}")
        return 0

    if args.repos:
        raw_paths = [Path(p) for p in args.repos]
    elif os.environ.get("AGENTKIT_CONSOLE_REPOS"):
        raw_paths = [Path(p.strip()) for p in os.environ["AGENTKIT_CONSOLE_REPOS"].split(",") if p.strip()]
    else:
        raw_paths = get_registered_repo_paths() or [Path.cwd()]

    app = create_app(raw_paths)
    url = f"http://{args.host}:{args.port}"
    print(f"AgentKit Console (read-only local SQLite mode, {len(raw_paths)} repos) -> {url}")
    if args.open:
        webbrowser.open(url)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
