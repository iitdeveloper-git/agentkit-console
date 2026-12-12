"""CLI entrypoint for AgentKit Console (P2 Local Mode + P3 Server Mode)."""

from __future__ import annotations

import argparse
import os
import webbrowser
from pathlib import Path

import uvicorn

from agentkit_console.alerts import dispatch_alerts
from agentkit_console.app import create_app
from agentkit_console.registry import get_registered_repo_paths, register_project
from agentkit_console.store import ConsoleStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    if argv and argv[0] == "add-project":
        p = argparse.ArgumentParser(prog="agentkit-console add-project")
        p.add_argument("cmd", help=argparse.SUPPRESS)
        p.add_argument("path", help="Local path to the repository")
        p.add_argument("--product", default="", help="Human-friendly product display name")
        p.add_argument("--setup", default="", choices=["", "Basic", "Standard", "Full"])
        p.add_argument("--owner", default="", help="Project owner name/email")
        return p.parse_args(argv)

    if argv and argv[0] == "create-token":
        p = argparse.ArgumentParser(prog="agentkit-console create-token")
        p.add_argument("cmd", help=argparse.SUPPRESS)
        p.add_argument("--repo", required=True, help="Repository ID (e.g. sendrin)")
        p.add_argument("--developer", required=True, help="Developer ID bound to this token")
        p.add_argument("--role", default="developer", choices=["owner", "cto", "developer"])
        p.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
        return p.parse_args(argv)

    if argv and argv[0] == "rotate-token":
        p = argparse.ArgumentParser(prog="agentkit-console rotate-token")
        p.add_argument("cmd", help=argparse.SUPPRESS)
        p.add_argument("token_id", help="Token ID to rotate")
        p.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
        return p.parse_args(argv)

    if argv and argv[0] == "revoke-token":
        p = argparse.ArgumentParser(prog="agentkit-console revoke-token")
        p.add_argument("cmd", help=argparse.SUPPRESS)
        p.add_argument("token_id", help="Token ID to revoke")
        p.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
        return p.parse_args(argv)

    if argv and argv[0] == "check-alerts":
        p = argparse.ArgumentParser(prog="agentkit-console check-alerts")
        p.add_argument("cmd", help=argparse.SUPPRESS)
        p.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
        p.add_argument("--cooldown-minutes", type=int, default=60)
        return p.parse_args(argv)

    p = argparse.ArgumentParser(
        prog="agentkit-console",
        description="Read-only local & server web console for AgentKit ecosystems.",
    )
    p.add_argument(
        "--repos",
        nargs="+",
        default=None,
        help="Repository paths to watch (defaults to ~/.agentkit/registry.json, AGENTKIT_CONSOLE_REPOS, or cwd).",
    )
    p.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="Open the console URL in your browser on start.")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    import sys
    raw_argv = sys.argv[1:] if argv is None else argv
    args = parse_args(raw_argv)

    cmd = getattr(args, "cmd", None)
    if cmd == "add-project":
        entry = register_project(
            Path(args.path),
            product_name=args.product,
            setup_level=args.setup,
            owner=args.owner,
        )
        print(f"Registered {entry['display_name']} ({entry['profile']}) -> {entry['path']}")
        return 0

    if cmd in {"create-token", "rotate-token", "revoke-token", "check-alerts"}:
        if not args.database_url:
            raise SystemExit("error: --database-url or DATABASE_URL is required")
        store = ConsoleStore(args.database_url)
        try:
            if cmd == "create-token":
                raw, rec = store.create_token(args.repo, args.developer, role=args.role)
                print(f"token_id={rec['token_id']} repo={rec['repo_id']} developer={rec['developer_id']} token={raw}")
            elif cmd == "rotate-token":
                res = store.rotate_token(args.token_id)
                if not res:
                    raise SystemExit(f"error: token {args.token_id} not found")
                raw, rec = res
                print(f"rotated -> token_id={rec['token_id']} token={raw}")
            elif cmd == "revoke-token":
                ok = store.revoke_token(args.token_id)
                print(f"revoked={ok} token_id={args.token_id}")
            elif cmd == "check-alerts":
                sent = dispatch_alerts(store, cooldown_minutes=args.cooldown_minutes)
                print(f"dispatched={len(sent)} {sent}")
        finally:
            store.close()
        return 0

    if args.database_url:
        app = create_app(database_url=args.database_url)
        url = f"http://{args.host}:{args.port}"
        print(f"AgentKit Console (read-only server mode) -> {url}")
    else:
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
