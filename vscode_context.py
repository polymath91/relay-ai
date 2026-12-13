import json
import os
import sqlite3
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlparse


def get_recent_vscode_projects(limit: int = 8) -> list[str]:
    candidates = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            candidates.append(Path(appdata) / "Code" / "User" / "globalStorage" / "state.vscdb")
    else:
        candidates.append(Path.home() / ".config" / "Code" / "User" / "globalStorage" / "state.vscdb")

    folders: list[str] = []
    for db_path in candidates:
        if not db_path.exists():
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            row = conn.execute(
                "SELECT value FROM ItemTable WHERE key = 'history.recentlyOpenedPathsList'"
            ).fetchone()
            conn.close()
            if not row or not row[0]:
                continue
            data = json.loads(row[0])
            for entry in data.get("entries", []):
                uri = entry.get("folderUri") or ""
                if uri.startswith("file://"):
                    raw_path = unquote(urlparse(uri).path)
                    if os.name == "nt" and raw_path.startswith("/"):
                        raw_path = raw_path[1:]
                    p = Path(raw_path)
                    if p.is_dir():
                        resolved = str(p.resolve())
                        if resolved not in folders:
                            folders.append(resolved)
                if len(folders) >= limit:
                    break
        except Exception:
            continue
    return folders


def resolve_project_path(explicit_path: str = "") -> str:
    if explicit_path:
        p = Path(explicit_path).expanduser().resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"Project folder not found: {p}")
        return str(p)

    recent = get_recent_vscode_projects()
    if not recent:
        return str(Path.cwd().resolve())
    if len(recent) == 1:
        return recent[0]

    print("\nRecent VS Code workspaces detected:")
    for idx, folder in enumerate(recent, 1):
        print(f"  [{idx}] {folder}")
    choice = input("Select project number (press Enter for [1]): ").strip()
    if not choice:
        return recent[0]
    idx = int(choice)
    if 1 <= idx <= len(recent):
        return recent[idx - 1]
    raise ValueError("Invalid selection.")


def build_project_snapshot(project_dir: str, max_files: int = 80) -> str:
    root = Path(project_dir)
    skip_dirs = {
        ".git", ".venv", "venv", "node_modules", "__pycache__", ".dart_tool",
        "build", "dist", ".idea", ".vscode", ".next", "coverage"
    }
    stack_markers = {
        "package.json": "Node.js / JavaScript / TypeScript",
        "pyproject.toml": "Python (pyproject)",
        "requirements.txt": "Python (pip)",
        "pubspec.yaml": "Flutter / Dart",
        "Cargo.toml": "Rust",
        "go.mod": "Go",
        "pom.xml": "Java (Maven)",
    }

    detected_stacks = [label for fname, label in stack_markers.items() if (root / fname).exists()]
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs and not d.startswith("."))
        for fn in sorted(filenames):
            files.append(str((Path(dirpath) / fn).relative_to(root)))
            if len(files) >= max_files:
                break
        if len(files) >= max_files:
            break

    git_branch = "not-a-git-repo"
    git_log = ""
    if (root / ".git").exists():
        try:
            git_branch = subprocess.check_output(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=project_dir, text=True
            ).strip()
            git_log = subprocess.check_output(
                ["git", "log", "-n", "5", "--oneline"], cwd=project_dir, text=True
            ).strip()
        except Exception:
            pass

    lines = [
        f"Project Root: {project_dir}",
        f"Detected Stack: {', '.join(detected_stacks) if detected_stacks else 'General / Custom'}",
        f"Git Branch: {git_branch}",
    ]
    if git_log:
        lines.append(f"Recent Commits:\n{git_log}")
    lines.append("Workspace Files:\n" + ("\n".join(f"  - {f}" for f in files) if files else "  (empty workspace)"))
    return "\n".join(lines)
