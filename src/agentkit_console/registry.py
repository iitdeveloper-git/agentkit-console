"""Global project registry (~/.agentkit/registry.json) for AgentKit Console."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agentkit_console.reader import PRODUCT_MAP, _infer_setup_level, _read_project_name, _read_yaml_scalar


def get_registry_path() -> Path:
    override = os.environ.get("AGENTKIT_REGISTRY_FILE")
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / ".agentkit" / "registry.json").resolve()


def load_registry(registry_path: Path | None = None) -> dict[str, Any]:
    path = registry_path or get_registry_path()
    if not path.is_file():
        return {"schema_version": "1.0", "projects": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("projects"), list):
            return data
    except json.JSONDecodeError:
        pass
    return {"schema_version": "1.0", "projects": []}


def get_registered_repo_paths(registry_path: Path | None = None, *, include_pending: bool = False) -> list[Path]:
    data = load_registry(registry_path)
    out: list[Path] = []
    for item in data.get("projects", []):
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "approved").lower()
        if not include_pending and status != "approved":
            continue
        raw_path = item.get("path")
        if raw_path:
            out.append(Path(str(raw_path)))
    return out


def register_project(
    repo_path: Path,
    *,
    product_name: str = "",
    setup_level: str = "",
    owner: str = "",
    status: str = "approved",
    registry_path: Path | None = None,
) -> dict[str, Any]:
    resolved = repo_path.expanduser().resolve()
    if not resolved.is_dir():
        raise ValueError(f"Repository directory does not exist: {resolved}")

    eco_path = resolved / "ecosystem.yaml"
    eco_txt = eco_path.read_text(encoding="utf-8", errors="replace") if eco_path.is_file() else ""
    dir_name = resolved.name
    proj_name = _read_project_name(eco_txt) or dir_name
    product = product_name or PRODUCT_MAP.get(dir_name.lower()) or PRODUCT_MAP.get(proj_name.lower()) or proj_name
    profile = (setup_level or _infer_setup_level(resolved, _read_yaml_scalar(eco_txt, "profile"))).lower()
    if profile == "basic":
        profile_norm = "basic"
    elif profile == "full":
        profile_norm = "full"
    else:
        profile_norm = "standard"

    owner_str = owner or _read_yaml_scalar(eco_txt, "git_name") or _read_yaml_scalar(eco_txt, "name") or "owner"
    proj_id = re.sub(r"[^a-z0-9._-]+", "-", product.lower()).strip("-") or "project"

    reg_file = registry_path or get_registry_path()
    reg_file.parent.mkdir(parents=True, exist_ok=True)
    data = load_registry(reg_file)
    projects: list[dict[str, Any]] = [p for p in data.get("projects", []) if isinstance(p, dict)]

    entry = {
        "id": proj_id,
        "display_name": product,
        "product": product,
        "profile": profile_norm,
        "owner": owner_str,
        "path": str(resolved),
        "status": status,
        "added_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    updated = False
    for idx, existing in enumerate(projects):
        if Path(str(existing.get("path", ""))).expanduser().resolve() == resolved or existing.get("id") == proj_id:
            projects[idx] = entry
            updated = True
            break
    if not updated:
        projects.append(entry)

    payload = {"schema_version": "1.0", "projects": projects}
    fd, tmp_name = tempfile.mkstemp(prefix=".registry.", dir=str(reg_file.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_name, reg_file)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise

    return entry
