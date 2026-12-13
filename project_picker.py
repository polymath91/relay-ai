import datetime
import json
import os
import subprocess
from pathlib import Path

from rich import box
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from plan_parser import parse_markdown_plan

DEFAULT_PROJECTS_ROOT = Path.home() / "RelayProjects"
HISTORY_FILE = Path.home() / ".relay_history.json"


def _load_history_raw() -> list[dict]:
    if HISTORY_FILE.is_file():
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def _save_history_raw(items: list[dict]):
    try:
        HISTORY_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")
    except Exception:
        pass


def record_project_history(
    project_dir: str,
    chat_url: str = "",
    prompt: str = "",
    status: str = "",
    phases_done: int = 0,
    phases_total: int = 0,
):
    """Save or update a project inside ~/.relay_history.json so it appears in History."""
    try:
        resolved = str(Path(project_dir).resolve())
    except Exception:
        return
    if not Path(resolved).is_dir():
        return

    items = _load_history_raw()
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")
    existing = None
    for entry in items:
        if entry.get("project_dir", "").lower() == resolved.lower():
            existing = entry
            break

    if existing is None:
        existing = {"project_dir": resolved, "name": Path(resolved).name}
        items.append(existing)

    existing["name"] = Path(resolved).name
    existing["last_opened"] = now_iso
    if chat_url:
        existing["chat_url"] = chat_url
    if prompt:
        existing["prompt"] = prompt[:160]
    if status:
        existing["status"] = status
    if phases_total:
        existing["phases_total"] = phases_total
    if phases_done or phases_total:
        existing["phases_done"] = phases_done

    items.sort(key=lambda x: x.get("last_opened", ""), reverse=True)
    _save_history_raw(items[:40])


def inspect_project_dir(project_dir: Path, saved_meta: dict = None) -> dict:
    """Read live status, phase progress, and saved ChatGPT URL from a project folder."""
    saved_meta = saved_meta or {}
    plan_path = project_dir / "PLAN.md"
    state_path = project_dir / ".relay_state.json"
    sess_path = project_dir / ".relay_session.json"

    chat_url = saved_meta.get("chat_url", "")
    prompt = saved_meta.get("prompt", "")
    if sess_path.is_file():
        try:
            sdata = json.loads(sess_path.read_text(encoding="utf-8"))
            chat_url = sdata.get("chat_url") or chat_url
            prompt = sdata.get("prompt") or prompt
        except Exception:
            pass

    completed_ids: set[str] = set()
    if state_path.is_file():
        try:
            st = json.loads(state_path.read_text(encoding="utf-8"))
            completed_ids = set(st.get("completed_phases", []))
        except Exception:
            pass

    phases_total = 0
    phases_done = len(completed_ids)
    is_complete = False
    has_plan = plan_path.is_file()

    if has_plan:
        try:
            parsed = parse_markdown_plan(str(plan_path))
            phases_total = len(parsed)
            if phases_total > 0:
                matched_done = sum(1 for ph in parsed if ph["id"] in completed_ids)
                phases_done = matched_done
                is_complete = matched_done >= phases_total
        except Exception:
            pass

    if has_plan and is_complete:
        status_label = f"Complete ({phases_done}/{phases_total})"
        status_style = "bold bright_green"
        state_code = "complete"
    elif has_plan and phases_done > 0:
        status_label = f"In Progress ({phases_done}/{phases_total})"
        status_style = "bold yellow"
        state_code = "in_progress"
    elif has_plan:
        status_label = f"Planned (0/{phases_total})"
        status_style = "cyan"
        state_code = "in_progress"
    else:
        status_label = "External Folder"
        status_style = "dim cyan"
        state_code = "external"

    try:
        mtime = project_dir.stat().st_mtime
        for candidate in (state_path, sess_path, plan_path):
            if candidate.is_file():
                mtime = max(mtime, candidate.stat().st_mtime)
    except Exception:
        mtime = 0.0

    last_str = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else "-"

    return {
        "name": project_dir.name,
        "project_dir": str(project_dir.resolve()),
        "plan_path": str(plan_path.resolve()) if has_plan else "",
        "chat_url": chat_url,
        "prompt": prompt,
        "status_label": status_label,
        "status_style": status_style,
        "state_code": state_code,
        "mtime": mtime,
        "last_str": last_str,
    }


def list_known_projects(limit: int = 15) -> list[dict]:
    """Merge ~/.relay_history.json and ~/RelayProjects into one clean, sorted list."""
    seen: dict[str, dict] = {}

    for entry in _load_history_raw():
        pdir = Path(entry.get("project_dir", ""))
        if pdir.is_dir():
            key = str(pdir.resolve()).lower()
            seen[key] = inspect_project_dir(pdir, saved_meta=entry)

    if DEFAULT_PROJECTS_ROOT.is_dir():
        for child in DEFAULT_PROJECTS_ROOT.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                key = str(child.resolve()).lower()
                if key not in seen:
                    seen[key] = inspect_project_dir(child)

    projects = list(seen.values())
    projects.sort(key=lambda x: x["mtime"], reverse=True)
    return projects[:limit]


def browse_folder_native(initial_dir: str = "") -> str:
    """Open a native Windows/macOS/Linux folder picker dialog (topmost)."""
    start_dir = initial_dir if (initial_dir and Path(initial_dir).is_dir()) else (
        str(DEFAULT_PROJECTS_ROOT) if DEFAULT_PROJECTS_ROOT.is_dir() else str(Path.home())
    )

    # 1. Native Tkinter dialog (built into standard Python on Windows/macOS/Linux)
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()
        chosen = filedialog.askdirectory(
            parent=root,
            title="Select Project Folder — Relay AI",
            initialdir=start_dir,
            mustexist=True,
        )
        root.destroy()
        if chosen:
            return str(Path(chosen).resolve())
        return ""
    except Exception:
        pass

    # 2. Windows Forms FolderBrowserDialog fallback via PowerShell
    if os.name == "nt":
        try:
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$f.Description = 'Select Project Folder for Relay AI'; "
                f"$f.SelectedPath = '{start_dir.replace(chr(39), chr(39)*2)}'; "
                "$top = New-Object System.Windows.Forms.Form; $top.TopMost = $true; "
                "if ($f.ShowDialog($top) -eq 'OK') { Write-Output $f.SelectedPath }"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if out and Path(out).is_dir():
                return str(Path(out).resolve())
            return ""
        except Exception:
            pass

    return ""


def _resolve_action_for_existing(info: dict, ui) -> tuple[str, str, str, str, str]:
    """
    Decide mode ('edit', 'resume', 'new_in_folder', or 'back') for a chosen existing folder.
    Returns (mode, project_dir, prompt, plan_path, chat_url).
    """
    pdir = info["project_dir"]
    state_code = info["state_code"]

    if state_code == "complete":
        ui.console.print(
            f"\n  [bold bright_green]✔ Selected completed project:[/] [bold white]{escape(info['name'])}[/] "
            f"[dim]({escape(pdir)})[/]"
        )
        ui.console.print("  [cyan]Opening directly in Revision / Changes Mode in the same folder...[/]\n")
        return "edit", pdir, info["prompt"] or f"Improve {info['name']}", info["plan_path"], info["chat_url"]

    if state_code == "in_progress":
        ui.console.print(
            Panel(
                f"[bold white]{escape(info['name'])}[/]  [yellow]({escape(info['status_label'])})[/]\n"
                f"[dim]{escape(pdir)}[/]\n\n"
                "  [bold bright_cyan][1][/] Resume unfinished phases from PLAN.md\n"
                "  [bold magenta][2][/] Jump straight to Revision / Edit mode\n"
                "  [dim][0] Back to main menu[/]",
                title="[bold cyan]HOW DO YOU WANT TO OPEN THIS PROJECT?[/]",
                border_style="cyan",
                box=box.ROUNDED,
                padding=(0, 2),
            )
        )
        ui.console.print("[bold bright_cyan]Select [1/2/0] (Enter for [1]) ❯[/] ", end="")
        pick = input().strip()
        if pick == "0":
            return "back", "", "", "", ""
        if pick == "2":
            return "edit", pdir, info["prompt"] or f"Improve {info['name']}", info["plan_path"], info["chat_url"]
        return "resume", pdir, info["prompt"] or f"Resume {info['name']}", info["plan_path"], info["chat_url"]

    # External folder without PLAN.md
    ui.console.print(
        Panel(
            f"[bold white]Selected external folder:[/] [cyan]{escape(pdir)}[/]\n"
            "[dim]Relay AI will inspect your existing files, write PLAN.md, build, test, and keep everything inside this folder.[/]",
            title="[bold bright_green]📁 EXTERNAL WORKSPACE LOADED[/]",
            border_style="bright_green",
            box=box.ROUNDED,
            padding=(0, 2),
        )
    )
    ui.console.print("[bold bright_cyan]What do you want to build or improve here? (blank to cancel) ❯[/] ", end="")
    goal = input().strip()
    if not goal:
        return "back", "", "", "", ""
    return "new_in_folder", pdir, goal, "", ""


def run_interactive_launcher(ui, last_session: dict = None) -> tuple[str, str, str, str, str]:
    """
    Main interactive Command Center menu.
    Returns (mode, project_dir, prompt, plan_path, chat_url)
    where mode is one of: 'new', 'new_in_folder', 'resume', 'edit'.
    """
    while True:
        projects = list_known_projects(limit=15)
        last_name = ""
        if last_session and Path(last_session.get("project_dir", "")).is_dir():
            last_name = Path(last_session["project_dir"]).name

        menu_lines = [
            "  [bold bright_green][1][/] [bold white]Start a New Project[/]                  [dim](auto-creates folder in RelayProjects)[/]",
            f"  [bold bright_cyan][2][/] [bold white]Open Previous Project (History)[/]       [dim]({len(projects)} project(s) available)[/]",
            "  [bold magenta][3][/] [bold white]Browse Folder (Windows Explorer)[/]      [dim](pick any folder on your PC)[/]",
        ]
        if last_name:
            menu_lines.append(
                f"  [bold yellow][4][/] [bold white]Resume Last Session[/]                   [dim]({escape(last_name)})[/]"
            )
        menu_lines.append("")
        menu_lines.append("  [dim]Tip: Or just type what you want to build right here to start a new project immediately.[/]")

        ui.console.print(
            Panel(
                "\n".join(menu_lines),
                title="[bold bright_cyan]⚡ SELECT MODE OR TYPE A PROJECT IDEA[/]",
                border_style="cyan",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )
        ui.console.print("[bold bright_cyan]Choice [1-4] or prompt ❯[/] ", end="")
        choice = input().strip()
        if not choice:
            continue

        low = choice.lower()

        # Option 1: New project
        if low in ("1", "new", "create"):
            ui.console.print("\n[bold bright_cyan]What do you want to build? ❯[/] ", end="")
            goal = input().strip()
            if not goal:
                continue
            return "new", "", goal, "", ""

        # Option 2: History picker
        if low in ("2", "history", "edit", "--edit", "relay --edit", "open", "projects"):
            if not projects:
                ui.console.print("\n[yellow]  No previous Relay projects found yet. Choose [1] to start a new project or [3] to browse.[/]\n")
                continue

            table = Table(box=box.ROUNDED, border_style="cyan", expand=True)
            table.add_column("#", style="bold bright_cyan", width=4, justify="right")
            table.add_column("Project", style="bold white")
            table.add_column("Status", width=22)
            table.add_column("Last Active", style="dim", width=16)
            table.add_column("Location", style="dim")

            for idx, item in enumerate(projects, 1):
                table.add_row(
                    str(idx),
                    escape(item["name"]),
                    f"[{item['status_style']}]{escape(item['status_label'])}[/]",
                    item["last_str"],
                    escape(item["project_dir"]),
                )

            ui.console.print()
            ui.console.print(table)
            ui.console.print(
                "[dim]  Enter a project number, type [bold white]b[/bold white] to browse Windows Explorer, or [bold white]0[/bold white] to go back.[/]"
            )
            ui.console.print("[bold bright_cyan]Select project # ❯[/] ", end="")
            pick = input().strip().lower()

            if pick in ("0", "back", ""):
                continue
            if pick in ("b", "browse"):
                ui.console.print("[cyan]  Opening Windows Folder Picker...[/]")
                picked_dir = browse_folder_native()
                if not picked_dir:
                    ui.console.print("[dim]  Folder selection cancelled.[/]\n")
                    continue
                info = inspect_project_dir(Path(picked_dir))
                res = _resolve_action_for_existing(info, ui)
                if res[0] != "back":
                    return res
                continue

            if pick.isdigit() and 1 <= int(pick) <= len(projects):
                info = projects[int(pick) - 1]
                res = _resolve_action_for_existing(info, ui)
                if res[0] != "back":
                    return res
            else:
                ui.console.print("[yellow]  Invalid selection.[/]\n")
            continue

        # Option 3: Windows Explorer native folder picker
        if low in ("3", "browse", "explorer", "folder"):
            ui.console.print("\n[cyan]  Opening Windows Folder Picker... (check taskbar if behind terminal)[/]")
            picked_dir = browse_folder_native()
            if not picked_dir:
                ui.console.print("[dim]  No folder selected (or paste/drag a folder path below, or press Enter for menu):[/]")
                ui.console.print("[bold bright_cyan]Folder path ❯[/] ", end="")
                manual = input().strip().strip('"').strip("'")
                if manual and Path(manual).is_dir():
                    picked_dir = str(Path(manual).resolve())
                else:
                    continue

            info = inspect_project_dir(Path(picked_dir))
            res = _resolve_action_for_existing(info, ui)
            if res[0] != "back":
                return res
            continue

        # Option 4: Resume last session
        if low in ("4", "resume", "--resume", "relay --resume", "continue"):
            if not last_session or not Path(last_session.get("project_dir", "")).is_dir():
                ui.console.print("\n[yellow]  No recent session found to resume.[/]\n")
                continue
            info = inspect_project_dir(Path(last_session["project_dir"]), saved_meta=last_session)
            if info["state_code"] == "complete":
                return "edit", info["project_dir"], info["prompt"], info["plan_path"], info["chat_url"]
            return "resume", info["project_dir"], info["prompt"], info["plan_path"], info["chat_url"]

        # Direct prompt shortcut (user typed an app idea straight into the menu)
        return "new", "", choice, "", ""
