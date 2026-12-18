import datetime
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from rich import box
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from browser_registry import select_browser_interactive
from plan_parser import parse_markdown_plan

DEFAULT_PROJECTS_ROOT = Path.home() / "RelayProjects"
HISTORY_FILE = Path.home() / ".relay_history.json"


def _load_history_raw() -> list[dict]:
    if HISTORY_FILE.is_file():
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8-sig"))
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


def record_project_history(project_dir: str, chat_url: str = "", prompt: str = "", status: str = "", phases_done: int = 0, phases_total: int = 0):
    try:
        resolved = str(Path(project_dir).resolve())
    except Exception:
        return
    if not Path(resolved).is_dir():
        return
    items = _load_history_raw()
    existing = next((e for e in items if e.get("project_dir", "").lower() == resolved.lower()), None)
    if existing is None:
        existing = {"project_dir": resolved, "name": Path(resolved).name}
        items.append(existing)
    existing["name"] = Path(resolved).name
    existing["last_opened"] = datetime.datetime.now().isoformat(timespec="seconds")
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
    saved_meta = saved_meta or {}
    plan_path, state_path, sess_path = project_dir / "PLAN.md", project_dir / ".relay_state.json", project_dir / ".relay_session.json"
    chat_url, prompt = saved_meta.get("chat_url", ""), saved_meta.get("prompt", "")
    if sess_path.is_file():
        try:
            sd = json.loads(sess_path.read_text(encoding="utf-8-sig"))
            chat_url, prompt = sd.get("chat_url") or chat_url, sd.get("prompt") or prompt
        except Exception:
            pass
    completed_ids = set()
    if state_path.is_file():
        try:
            completed_ids = set(json.loads(state_path.read_text(encoding="utf-8-sig")).get("completed_phases", []))
        except Exception:
            pass
    phases_total, phases_done, is_complete, has_plan = 0, len(completed_ids), False, plan_path.is_file()
    if has_plan:
        try:
            parsed = parse_markdown_plan(str(plan_path))
            phases_total = len(parsed)
            if phases_total > 0:
                phases_done = sum(1 for ph in parsed if ph["id"] in completed_ids)
                is_complete = phases_done >= phases_total
        except Exception:
            pass
    pct = int(round((phases_done / phases_total) * 100)) if phases_total > 0 else 0
    if has_plan and is_complete:
        status_label, status_style, state_code = f"Complete 100% ({phases_done}/{phases_total})", "bold bright_green", "complete"
    elif has_plan and phases_done > 0:
        status_label, status_style, state_code = f"In Progress {pct}% ({phases_done}/{phases_total})", "bold yellow", "in_progress"
    elif has_plan:
        status_label, status_style, state_code = f"Planned 0% (0/{phases_total})", "cyan", "in_progress"
    else:
        status_label, status_style, state_code = "External Folder", "dim cyan", "external"
    try:
        mtime = max([project_dir.stat().st_mtime] + [c.stat().st_mtime for c in (state_path, sess_path, plan_path) if c.is_file()])
    except Exception:
        mtime = 0.0
    return {
        "name": project_dir.name, "project_dir": str(project_dir.resolve()),
        "plan_path": str(plan_path.resolve()) if has_plan else "", "chat_url": chat_url, "prompt": prompt,
        "status_label": status_label, "status_style": status_style, "state_code": state_code,
        "progress_pct": pct, "mtime": mtime,
        "last_str": datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else "-",
    }


def list_known_projects(limit: int = 15) -> list[dict]:
    seen = {}
    for entry in _load_history_raw():
        pdir = Path(entry.get("project_dir", ""))
        if pdir.is_dir():
            seen[str(pdir.resolve()).lower()] = inspect_project_dir(pdir, saved_meta=entry)
    if DEFAULT_PROJECTS_ROOT.is_dir():
        for child in DEFAULT_PROJECTS_ROOT.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                k = str(child.resolve()).lower()
                if k not in seen:
                    seen[k] = inspect_project_dir(child)
    return sorted(seen.values(), key=lambda x: x["mtime"], reverse=True)[:limit]


def browse_folder_native(initial_dir: str = "") -> str:
    start_dir = initial_dir if (initial_dir and Path(initial_dir).is_dir()) else (
        str(DEFAULT_PROJECTS_ROOT) if DEFAULT_PROJECTS_ROOT.is_dir() else str(Path.home())
    )
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        try:
            out = subprocess.check_output(["osascript", "-e", 'POSIX path of (choose folder with prompt "Select Project Folder - Relay AI")'], text=True, stderr=subprocess.DEVNULL).strip()
            if out and Path(out).is_dir():
                return str(Path(out).resolve())
            return ""
        except Exception:
            pass
    if sys_name == "linux":
        for cmd in (["zenity", "--file-selection", "--directory", f"--filename={start_dir}/"], ["kdialog", "--getexistingdirectory", start_dir]):
            if shutil.which(cmd[0]):
                try:
                    out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()
                    if out and Path(out).is_dir():
                        return str(Path(out).resolve())
                    return ""
                except Exception:
                    pass
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()
        chosen = filedialog.askdirectory(parent=root, title="Select Project Folder - Relay AI", initialdir=start_dir, mustexist=True)
        root.destroy()
        if chosen:
            return str(Path(chosen).resolve())
        return ""
    except Exception:
        pass
    if os.name == "nt":
        try:
            d = chr(36)
            esc_dir = start_dir.replace("'", "''")
            ps = (
                f"Add-Type -AssemblyName System.Windows.Forms; {d}f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                f"{d}f.Description = 'Select Project Folder for Relay AI'; {d}f.SelectedPath = '{esc_dir}'; "
                f"{d}top = New-Object System.Windows.Forms.Form; {d}top.TopMost = {d}true; "
                f"if ({d}f.ShowDialog({d}top) -eq 'OK') {{ Write-Output {d}f.SelectedPath }}"
            )
            out = subprocess.check_output(["powershell", "-NoProfile", "-STA", "-Command", ps], text=True, stderr=subprocess.DEVNULL).strip()
            if out and Path(out).is_dir():
                return str(Path(out).resolve())
        except Exception:
            pass
    return ""


def _resolve_action_for_existing(info: dict, ui) -> tuple[str, str, str, str, str]:
    pdir, code = info["project_dir"], info["state_code"]
    if code == "complete":
        ui.console.print(f"\n  [bold bright_green]Selected completed project:[/] [bold white]{escape(info['name'])}[/] [dim]({escape(pdir)})[/]")
        ui.console.print("  [cyan]Opening directly in Revision / Changes Mode...[/]\n")
        return "edit", pdir, info["prompt"] or f"Improve {info['name']}", info["plan_path"], info["chat_url"]
    if code == "in_progress":
        ui.console.print(Panel(
            f"[bold white]{escape(info['name'])}[/]  [yellow]({escape(info['status_label'])})[/]\n[dim]{escape(pdir)}[/]\n\n"
            "  [bold bright_cyan][1][/] Resume unfinished phases from PLAN.md\n"
            "  [bold magenta][2][/] Jump straight to Revision / Edit mode\n"
            "  [dim][0] Back to main menu[/]",
            title="[bold cyan]OPEN PROJECT[/]", border_style="cyan", box=box.ROUNDED, padding=(0, 2),
        ))
        ui.console.print("[bold bright_cyan]Select [1/2/0] (Enter for [1]) >[/] ", end="")
        pick = input().strip()
        if pick == "0":
            return "back", "", "", "", ""
        if pick == "2":
            return "edit", pdir, info["prompt"] or f"Improve {info['name']}", info["plan_path"], info["chat_url"]
        return "resume", pdir, info["prompt"] or f"Resume {info['name']}", info["plan_path"], info["chat_url"]
    ui.console.print(Panel(f"[bold white]External folder:[/] [cyan]{escape(pdir)}[/]", title="[bold bright_green]EXTERNAL WORKSPACE[/]", border_style="bright_green", box=box.ROUNDED, padding=(0, 2)))
    ui.console.print("[bold bright_cyan]What do you want to build or improve here? (blank to cancel) >[/] ", end="")
    goal = input().strip()
    return ("new_in_folder", pdir, goal, "", "") if goal else ("back", "", "", "", "")


def run_interactive_launcher(ui, last_session: dict = None, cli_browser: str = "") -> tuple[str, str, str, str, str]:
    selected = None
    while selected is None:
        projects = list_known_projects(limit=15)
        last_name = Path(last_session["project_dir"]).name if (last_session and Path(last_session.get("project_dir", "")).is_dir()) else ""
        exp_lbl = "Windows Explorer" if platform.system().lower() == "windows" else ("Finder" if platform.system().lower() == "darwin" else "File Manager")
        lines = [
            "  [bold bright_green][1][/] [bold white]Start a New Project[/]                  [dim](auto-creates folder in RelayProjects)[/]",
            f"  [bold bright_cyan][2][/] [bold white]Open Previous Project (History)[/]       [dim]({len(projects)} project(s) available)[/]",
            f"  [bold magenta][3][/] [bold white]Browse Folder ({exp_lbl})[/]        [dim](pick any folder on your PC)[/]",
        ]
        if last_name:
            lines.append(f"  [bold yellow][4][/] [bold white]Resume Last Session[/]                   [dim]({escape(last_name)})[/]")
        lines.append("\n  [dim]Tip: Or type a project idea directly here to start immediately.[/]")
        ui.console.print(Panel("\n".join(lines), title="[bold bright_cyan]SELECT MODE OR TYPE A PROJECT IDEA[/]", border_style="cyan", box=box.ROUNDED, padding=(1, 2)))
        ui.console.print("[bold bright_cyan]Choice [1-4] or prompt >[/] ", end="")
        choice = input().strip()
        if not choice:
            continue
        low = choice.lower()
        if low in ("1", "new", "create"):
            ui.console.print("\n[bold bright_cyan]What do you want to build? >[/] ", end="")
            goal = input().strip()
            if goal:
                selected = ("new", "", goal, "", "")
        elif low in ("2", "history", "edit", "--edit", "open", "projects"):
            if not projects:
                ui.console.print("\n[yellow]  No previous projects found yet.[/]\n")
                continue
            tbl = Table(box=box.ROUNDED, border_style="cyan", expand=True)
            tbl.add_column("#", style="bold bright_cyan", width=4, justify="right")
            tbl.add_column("Project", style="bold white")
            tbl.add_column("Progress / Status", width=26)
            tbl.add_column("Last Active", style="dim", width=16)
            tbl.add_column("Location", style="dim")
            for idx, item in enumerate(projects, 1):
                tbl.add_row(str(idx), escape(item["name"]), f"[{item['status_style']}]{escape(item['status_label'])}[/]", item["last_str"], escape(item["project_dir"]))
            ui.console.print()
            ui.console.print(tbl)
            ui.console.print("[bold bright_cyan]Select project # (or 'b' to browse, '0' back) >[/] ", end="")
            pick = input().strip().lower()
            if pick in ("b", "browse"):
                p = browse_folder_native()
                if p:
                    res = _resolve_action_for_existing(inspect_project_dir(Path(p)), ui)
                    if res[0] != "back":
                        selected = res
            elif pick.isdigit() and 1 <= int(pick) <= len(projects):
                res = _resolve_action_for_existing(projects[int(pick) - 1], ui)
                if res[0] != "back":
                    selected = res
        elif low in ("3", "browse", "explorer", "folder"):
            ui.console.print("\n[cyan]  Opening Folder Picker...[/]")
            p = browse_folder_native()
            if not p:
                ui.console.print("[bold bright_cyan]Or paste folder path (Enter for menu) >[/] ", end="")
                m = input().strip().strip('"').strip("'")
                p = str(Path(m).resolve()) if (m and Path(m).is_dir()) else ""
            if p:
                res = _resolve_action_for_existing(inspect_project_dir(Path(p)), ui)
                if res[0] != "back":
                    selected = res
        elif low in ("4", "resume", "--resume", "continue"):
            if not last_session or not Path(last_session.get("project_dir", "")).is_dir():
                ui.console.print("\n[yellow]  No recent session found.[/]\n")
                continue
            info = inspect_project_dir(Path(last_session["project_dir"]), saved_meta=last_session)
            mode = "edit" if info["state_code"] == "complete" else "resume"
            selected = (mode, info["project_dir"], info["prompt"], info["plan_path"], info["chat_url"])
        else:
            selected = ("new", "", choice, "", "")

    select_browser_interactive(ui, cli_browser=cli_browser)
    return selected
