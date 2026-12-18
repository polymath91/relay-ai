import argparse
import atexit
import datetime
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from playwright.sync_api import sync_playwright
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from browser_session import (
    has_chatgpt_session_cookie,
    is_chatgpt_composer_ready,
    open_fresh_chatgpt_session,
)
from plan_parser import mark_phase_complete_in_md, parse_markdown_plan
from browser_registry import kill_process_tree, resolve_active_browser, select_browser_interactive
from chatgpt_dom_guard import dismiss_inline_edit_boxes, handle_chat_limit_if_present, locate_main_composer, safe_send_prompt
from progress_tracker import STRICT_SCOPE_PROMPT_BLOCK, compute_project_progress, extract_phase_progress, render_dual_progress_hud
from project_picker import record_project_history, run_interactive_launcher
from version_guard import VersionGuard
from vscode_context import build_project_snapshot, resolve_project_path

if os.name == "nt":
    os.system("")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

VERSION = "3.0.0"
DEFAULT_PROJECTS_ROOT = Path.home() / "RelayProjects"
LAST_SESSION_FILE = Path.home() / ".relay_last_session.json"

KNOWN_ACTIONS = {
    "cmd",
    "write_file",
    "write_files",
    "read_file",
    "screenshot",
    "rollback",
    "plan_ready",
    "phase_done",
    "done",
    "complete",
}

SATISFIED_WORDS = {
    "no", "n", "nope", "none", "done", "exit", "quit", "q",
    "finish", "finished", "complete", "completed", "ok", "okay",
    "good", "all good", "satisfied", "stop", "bye", "thanks", "thank you",
}

BLOCKING_SERVER_PATTERNS = [
    r"(^|\s|;|&)(npm\s+(start|run\s+(dev|serve|preview))|yarn\s+(start|dev)|pnpm\s+(start|dev)|vite(\s|$)|next\s+dev|flask\s+run|uvicorn\s+|gunicorn\s+|python(\d)?\s+-m\s+http\.server)\b",
]

MONSTER_LOGO = r"""
 ██████╗ ███████╗██╗      █████╗ ██╗   ██╗     █████╗ ██╗
 ██╔══██╗██╔════╝██║     ██╔══██╗╚██╗ ██╔╝    ██╔══██╗██║
 ██████╔╝█████╗  ██║     ███████║ ╚████╔╝     ███████║██║
 ██╔══██╗██╔══╝  ██║     ██╔══██║  ╚██╔╝      ██╔══██║██║
 ██║  ██║███████╗███████╗██║  ██║   ██║       ██║  ██║██║
 ╚═╝  ╚═╝╚══════╝╚══════╝╚═╝  ╚═╝   ╚═╝       ╚═╝  ╚═╝╚═╝
""".strip("\n")


@dataclass
class RunMetrics:
    prior_elapsed_s: float = 0.0
    phases_total: int = 0
    phases_completed: int = 0
    change_rounds: int = 0
    retries: int = 0
    rebuilds: int = 0
    commands_run: int = 0
    files_written: int = 0
    final_checkpoint: str = ""
    how_to_run: str = ""
    last_summary: str = ""
    _session_start: float = 0.0

    def start_clock(self):
        self._session_start = time.monotonic()

    @property
    def total_elapsed_s(self) -> float:
        delta = (time.monotonic() - self._session_start) if self._session_start else 0.0
        return self.prior_elapsed_s + delta

    def formatted_duration(self) -> str:
        secs = max(0, int(self.total_elapsed_s))
        mins, rem = divmod(secs, 60)
        hrs, mins = divmod(mins, 60)
        if hrs:
            return f"{hrs}h {mins}m {rem}s ({self.total_elapsed_s / 60:.1f} min)"
        if mins:
            return f"{mins}m {rem}s ({self.total_elapsed_s / 60:.2f} min)"
        return f"{rem}s ({self.total_elapsed_s / 60:.2f} min)"

    def to_persist_dict(self) -> dict:
        data = asdict(self)
        data["prior_elapsed_s"] = round(self.total_elapsed_s, 2)
        data.pop("_session_start", None)
        return data

    @classmethod
    def from_persist_dict(cls, raw: dict) -> "RunMetrics":
        m = cls()
        if isinstance(raw, dict):
            for key in (
                "prior_elapsed_s", "phases_total", "phases_completed", "change_rounds",
                "retries", "rebuilds", "commands_run", "files_written",
                "final_checkpoint", "how_to_run", "last_summary",
            ):
                if key in raw:
                    setattr(m, key, raw[key])
        m.start_clock()
        return m


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            out = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                stderr=subprocess.DEVNULL,
                text=True,
            )
            return str(pid) in out
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def acquire_workspace_lock(project_dir: str) -> Path:
    lock_path = Path(project_dir) / ".relay.lock"
    if lock_path.exists():
        try:
            old_pid = int(lock_path.read_text(encoding="utf-8").strip())
            if old_pid != os.getpid() and _is_pid_alive(old_pid):
                raise RuntimeError(
                    f"Another Relay AI instance (PID {old_pid}) is already active in {project_dir}."
                )
        except ValueError:
            pass
    lock_path.write_text(str(os.getpid()), encoding="utf-8")

    def _release():
        try:
            if lock_path.exists() and lock_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                lock_path.unlink()
        except Exception:
            pass

    atexit.register(_release)
    return lock_path


def slugify_project_name(prompt_text: str) -> str:
    cleaned = prompt_text.strip().lower()
    cleaned = re.sub(
        r"^(please\s+)?(i\s+want\s+to\s+|can\s+you\s+|help\s+me\s+)?(build|create|make|develop|generate|write|code)\s+",
        "",
        cleaned,
    )
    cleaned = re.sub(r"^(a|an|the|my|new)\s+", "", cleaned)
    slug = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    slug = slug[:36].strip("-")
    if len(slug) < 2:
        slug = "project-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

    DEFAULT_PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
    candidate = DEFAULT_PROJECTS_ROOT / slug
    counter = 2
    while candidate.exists() and any(candidate.iterdir()):
        candidate = DEFAULT_PROJECTS_ROOT / f"{slug}-{counter}"
        counter += 1
    return str(candidate.resolve())


class RelayUI:
    BADGES = {
        "status": ("STATUS", "bold cyan"),
        "plan": ("PLANNER", "bold magenta"),
        "login_required": ("AUTH GATE", "bold black on yellow"),
        "checkpoint": ("GIT SAVE", "dim cyan"),
        "step": ("THINKING", "bold white on blue"),
        "cmd": ("EXECUTE", "bold green"),
        "file": ("FILE I/O", "bold bright_green"),
        "stream": ("OUTPUT", "dim white"),
        "heartbeat": ("RUNNING", "bold yellow"),
        "verify": ("TEST GATE", "bold black on bright_cyan"),
        "retry": ("RETRY", "bold yellow"),
        "rollback": ("ROLLBACK", "bold black on yellow"),
        "error": ("FAILED", "bold white on red"),
        "phase_done": ("VERIFIED", "bold black on green"),
        "revision": ("REVISION", "bold black on magenta"),
        "done": ("READY", "bold black on bright_green"),
    }

    def __init__(self, json_events: bool, log_file: Path = None):
        self.json_events = json_events
        self.log_file = log_file
        self.console = Console(highlight=False)

    def set_log_file(self, log_file: Path):
        self.log_file = log_file

    def draw_monster_launch_screen(self):
        if self.json_events:
            return
        os.system("cls" if os.name == "nt" else "clear")

        logo_text = Text()
        palette = ["bright_cyan", "cyan", "dodger_blue1", "deep_sky_blue1", "medium_purple1", "magenta"]
        for idx, line in enumerate(MONSTER_LOGO.splitlines()):
            logo_text.append(line + "\n", style=f"bold {palette[idx % len(palette)]}")

        subtitle = Text.assemble(
            ("  AUTONOMOUS CODING ENGINE ", "bold white"),
            (f"v{VERSION}", "bold bright_cyan"),
            ("  •  ", "dim"),
            ("PLAN → BUILD → TEST → POLISH → REPORT", "bold magenta"),
        )

        pipeline = Table.grid(expand=True, padding=(0, 1))
        pipeline.add_column(justify="center", ratio=1)
        pipeline.add_column(justify="center", ratio=1)
        pipeline.add_column(justify="center", ratio=1)
        pipeline.add_column(justify="center", ratio=1)
        pipeline.add_row(
            "[bold magenta]1. ARCHITECT[/]\n[dim]Writes PLAN.md[/]",
            "[bold cyan]2. BUILDER[/]\n[dim]Writes & runs code[/]",
            "[bold green]3. TEST GATE[/]\n[dim]Independently verifies[/]",
            "[bold yellow]4. POLISH LOOP[/]\n[dim]Edits till satisfied[/]",
        )

        self.console.print(
            Panel(
                logo_text,
                title="[bold bright_cyan]⚡ RELAY AI COMMAND CENTER ⚡[/]",
                subtitle=subtitle,
                border_style="bright_cyan",
                box=box.DOUBLE_EDGE,
                padding=(1, 2),
            )
        )
        self.console.print(
            Panel(
                pipeline,
                border_style="magenta",
                box=box.ROUNDED,
                padding=(0, 1),
            )
        )
        self.console.print(
            f"  [dim]Workspaces:[/] [cyan]{escape(str(DEFAULT_PROJECTS_ROOT))}[/]   "
            f"[dim]|  Resume last:[/] [bold white]relay --resume[/]   "
            f"[dim]|  Undo:[/] [bold white]relay --rollback-last[/]\n"
        )

    def draw_phase_hud(self, stage_label: str, phase_idx: int, total: int, title: str, metrics: RunMetrics):
        if self.json_events:
            return
        total_safe = max(1, total)
        filled = int(round((phase_idx / total_safe) * 20))
        bar = f"[bright_green]{'█' * filled}[/][dim]{'░' * (20 - filled)}[/]"

        hud = Table.grid(expand=True)
        hud.add_column(ratio=3)
        hud.add_column(justify="right", ratio=2)
        hud.add_row(
            f"[bold bright_cyan]{escape(stage_label)}[/]  [bold white]{escape(title)}[/]",
            f"{bar}  [bold]{phase_idx}/{total_safe}[/]  [dim]|[/]  "
            f"[cyan]⏱ {metrics.formatted_duration().split(' ')[0]}[/]  "
            f"[yellow]↻ {metrics.retries} retries[/]  "
            f"[magenta]⟲ {metrics.rebuilds} rebuilds[/]",
        )
        self.console.print()
        self.console.print(Panel(hud, border_style="cyan", box=box.HEAVY, padding=(0, 1)))

    def emit(self, event: str, message: str, **extra):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        if self.log_file:
            try:
                with open(self.log_file, "a", encoding="utf-8", errors="replace") as f:
                    f.write(f"[{ts}] [{event.upper()}] {message}\n")
            except Exception:
                pass

        if self.json_events:
            payload = {"event": event, "message": message, "ts": ts, **extra}
            print("RELAY_EVENT:" + json.dumps(payload, ensure_ascii=False), flush=True)
            return

        if event == "stream":
            self.console.print(f"[dim]   │ {escape(message)}[/]")
            return

        label, style = self.BADGES.get(event, (event.upper(), "white"))
        msg_style = "bold white" if event in ("plan", "verify", "phase_done", "done", "revision") else "white"
        if event == "error":
            msg_style = "bold red"
        elif event == "login_required":
            msg_style = "bold yellow"
        elif event == "cmd":
            msg_style = "green"
        elif event == "checkpoint":
            msg_style = "dim cyan"

        line = Text()
        line.append(f"[{ts}] ", style="dim")
        line.append(f" {label:<9} ", style=style)
        line.append(" ")
        line.append(message, style=msg_style)
        self.console.print(line)

    def show_ready_card(self, project_dir: str, summary: str, how_to_run: str):
        if self.json_events:
            return
        body = (
            f"[bold bright_green]✔ Build verified and ready to test![/]\n\n"
            f"[bold white]Summary:[/]\n{escape(summary)}\n\n"
            f"[bold cyan]Project Folder:[/]  {escape(project_dir)}\n"
            f"[bold cyan]How to Run/Open:[/] {escape(how_to_run)}"
        )
        self.console.print()
        self.console.print(
            Panel(
                body,
                title="[bold bright_green]🚀 PROJECT READY FOR REVIEW[/]",
                border_style="bright_green",
                box=box.DOUBLE,
                padding=(1, 2),
            )
        )

    def ask_post_build_changes(self, round_num: int) -> str:
        self.console.print()
        title = "🛠  POST-BUILD REVIEW" if round_num == 1 else f"🛠  REVISION #{round_num - 1} COMPLETE — REVIEW AGAIN"
        self.console.print(
            Panel(
                "[bold white]Test your project now![/]\n"
                "[cyan]Do you want any changes, fixes, or new features in this same folder?[/]\n"
                "[dim]• Type what you want changed and press Enter (Relay AI edits & re-tests automatically).\n"
                "• Or type [bold white]no[/bold white] / [bold white]done[/bold white] when you are satisfied to view your final summary.[/]",
                title=f"[bold magenta]{title}[/]",
                border_style="magenta",
                box=box.ROUNDED,
                padding=(0, 2),
            )
        )
        while True:
            self.console.print("[bold bright_cyan]Changes (or 'no' to finish) ❯[/] ", end="")
            try:
                ans = input().strip()
            except EOFError:
                return "no"
            if ans:
                return ans
            self.console.print("[dim]  Please describe a change, or type 'no' / 'done' to finish.[/]")

    def show_final_mission_report(self, project_dir: str, metrics: RunMetrics):
        if self.json_events:
            return
        table = Table(box=box.SIMPLE_HEAVY, show_header=False, expand=True, padding=(0, 2))
        table.add_column("Metric", style="bold cyan", width=26)
        table.add_column("Value", style="bold white")

        table.add_row("Project Workspace", escape(project_dir))
        table.add_row("Total Time Taken", f"[bright_green]{escape(metrics.formatted_duration())}[/]")
        table.add_row("Planned Phases Completed", f"{metrics.phases_completed} / {max(metrics.phases_total, metrics.phases_completed)}")
        table.add_row("User Change Rounds", str(metrics.change_rounds))
        table.add_row("Auto-Retries / Fixes", str(metrics.retries))
        table.add_row("Rebuilds / Rollbacks", str(metrics.rebuilds))
        table.add_row("Commands Executed", str(metrics.commands_run))
        table.add_row("Files Written Directly", str(metrics.files_written))
        if metrics.final_checkpoint:
            table.add_row("Final Git Checkpoint", f"[cyan]{escape(metrics.final_checkpoint)}[/]")
        if metrics.how_to_run:
            table.add_row("How to Run / Open", f"[bright_green]{escape(metrics.how_to_run)}[/]")

        self.console.print()
        self.console.print(Rule("[bold bright_cyan]FINAL MISSION REPORT[/]", style="bright_cyan"))
        self.console.print(
            Panel(
                table,
                title="[bold bright_green]🏁 BUILD COMPLETE — TELEMETRY SUMMARY[/]",
                border_style="bright_green",
                box=box.DOUBLE_EDGE,
                padding=(1, 1),
            )
        )
        if metrics.last_summary:
            self.console.print(
                Panel(
                    escape(metrics.last_summary),
                    title="[bold white]What Was Built[/]",
                    border_style="dim cyan",
                    box=box.ROUNDED,
                    padding=(0, 2),
                )
            )

        self.console.print(
            Panel(
                f"[bold bright_cyan]Thank you for building with Relay AI! ⚡[/]\n"
                f"[dim]Open folder anytime:[/] [bold white]explorer \"{escape(project_dir)}\"[/]\n"
                f"[dim]Returning control to your computer terminal...[/]",
                border_style="magenta",
                box=box.ROUNDED,
                padding=(0, 2),
            )
        )
        self.console.print()


def save_session_state(data: dict):
    try:
        LAST_SESSION_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        proj = data.get("project_dir")
        if proj and Path(proj).is_dir():
            (Path(proj) / ".relay_session.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
            record_project_history(
                project_dir=proj,
                chat_url=data.get("chat_url", ""),
                prompt=data.get("prompt", ""),
            )
    except Exception:
        pass


def load_session_state(project_dir: str = "") -> dict:
    candidates = []
    if project_dir:
        candidates.append(Path(project_dir) / ".relay_session.json")
    candidates.append(LAST_SESSION_FILE)
    for c in candidates:
        if c.is_file():
            try:
                return json.loads(c.read_text(encoding="utf-8"))
            except Exception:
                continue
    raise FileNotFoundError("No previous Relay AI session found to resume.")


def save_progress_state(state_file: Path, prog_state: dict, metrics: RunMetrics):
    prog_state["metrics"] = metrics.to_persist_dict()
    try:
        state_file.write_text(json.dumps(prog_state, indent=2), encoding="utf-8")
        record_project_history(
            project_dir=str(state_file.parent),
            status="complete" if (metrics.phases_total and metrics.phases_completed >= metrics.phases_total) else "in_progress",
            phases_done=metrics.phases_completed,
            phases_total=metrics.phases_total,
        )
    except Exception:
        pass


def _safe_resolve_inside(project_dir: str, rel_path: str) -> Path:
    root = Path(project_dir).resolve()
    target = (root / rel_path).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Blocked path traversal outside workspace: {rel_path}")
    return target


def execute_file_action(action: dict, project_dir: str, ui: RelayUI, metrics: RunMetrics) -> str:
    kind = action.get("action")
    if kind == "write_file":
        rel = str(action.get("path", "")).strip()
        content = str(action.get("content", ""))
        if not rel:
            return "EXIT_CODE: 1\nMissing 'path' in write_file action."
        target = _safe_resolve_inside(project_dir, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        metrics.files_written += 1
        ui.emit("file", f"Wrote {rel} ({len(content)} bytes)")
        return f"EXIT_CODE: 0\nWrote {rel} ({len(content)} bytes)."

    if kind == "write_files":
        entries = action.get("files") or []
        if not isinstance(entries, list) or not entries:
            return "EXIT_CODE: 1\n'files' must be a non-empty list of {path, content} objects."
        written = []
        for item in entries:
            rel = str(item.get("path", "")).strip()
            content = str(item.get("content", ""))
            if not rel:
                continue
            target = _safe_resolve_inside(project_dir, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
            metrics.files_written += 1
            written.append(f"{rel} ({len(content)}B)")
        ui.emit("file", f"Wrote {len(written)} file(s): {', '.join(written)}")
        return "EXIT_CODE: 0\nWrote files:\n" + "\n".join(f"  - {w}" for w in written)

    if kind == "read_file":
        rel = str(action.get("path", "")).strip()
        target = _safe_resolve_inside(project_dir, rel)
        if not target.is_file():
            return f"EXIT_CODE: 1\nFile not found: {rel}"
        txt = target.read_text(encoding="utf-8", errors="replace")
        ui.emit("file", f"Read {rel} ({len(txt)} bytes)")
        return f"EXIT_CODE: 0\nFILE: {rel}\n{txt[:6500]}"

    return "EXIT_CODE: 1\nUnknown file action."


def get_last_assistant_turn(page) -> dict:
    return page.evaluate("""() => {
        const clean = (txt) => (txt || '')
            .replace(/^ChatGPT said:\\s*/i, '')
            .replace(/ChatGPT can make mistakes[\\s\\S]*$/i, '')
            .trim();

        const extractCleanText = (el) => {
            const clone = el.cloneNode(true);
            clone.querySelectorAll('button, svg, [aria-hidden="true"]').forEach(n => n.remove());
            return clean(clone.innerText || clone.textContent || '');
        };

        const byRole = Array.from(document.querySelectorAll('[data-message-author-role="assistant"]'));
        if (byRole.length > 0) {
            const last = byRole[byRole.length - 1];
            const md = last.querySelector('.markdown') || last;
            return {
                id: last.getAttribute('data-message-id') || ('role_' + byRole.length),
                text: extractCleanText(md)
            };
        }

        const articles = Array.from(document.querySelectorAll('article'));
        const assistantArticles = articles.filter(a => {
            const raw = (a.innerText || '').trim();
            return raw && !/^You said:/i.test(raw) && !a.querySelector('[data-message-author-role="user"]');
        });
        if (assistantArticles.length > 0) {
            const last = assistantArticles[assistantArticles.length - 1];
            const md = last.querySelector('.markdown') || last;
            return {
                id: last.getAttribute('data-testid') || ('art_' + assistantArticles.length),
                text: extractCleanText(md)
            };
        }

        const bodyTxt = document.body.innerText || '';
        const parts = bodyTxt.split(/ChatGPT said:\\s*/i);
        if (parts.length > 1) {
            return { id: 'split_' + parts.length, text: clean(parts[parts.length - 1]) };
        }
        return { id: 'empty', text: '' };
    }""")


def is_generating(page) -> bool:
    return page.evaluate("""() => {
        const stop = document.querySelector('button[data-testid="stop-button"], button[aria-label*="Stop"]');
        if (stop && stop.offsetParent !== null) return true;
        const streaming = document.querySelector('.result-streaming');
        return !!(streaming && streaming.offsetParent !== null);
    }""")


def click_continue_or_retry_if_present(page) -> str:
    return page.evaluate("""() => {
        const buttons = Array.from(document.querySelectorAll('button'));
        const cont = buttons.find(b => /continue generating/i.test(b.innerText || '') && b.offsetParent !== null);
        if (cont) { cont.click(); return 'continue'; }

        const body = document.body.innerText || '';
        if (/something went wrong|error generating a response|error in body stream/i.test(body)) {
            const retry = buttons.find(b => /^(retry|regenerate)$/i.test((b.innerText || '').trim()) && b.offsetParent !== null);
            if (retry) { retry.click(); return 'retry'; }
        }
        return '';
    }""")


def parse_action(reply: str):
    decoder = json.JSONDecoder()
    found = []
    idx = 0
    while idx < len(reply):
        brace = reply.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end = decoder.raw_decode(reply, brace)
            if isinstance(obj, dict) and obj.get("action") in KNOWN_ACTIONS:
                found.append(obj)
            idx = end
        except Exception:
            idx = brace + 1
    return found[-1] if found else None


def send_message(page, text: str, image_path: str = None):
    handle_chat_limit_if_present(page, send_handoff=False)
    return safe_send_prompt(page, text)


def wait_for_reply(page, prev_turn: dict, ui: RelayUI, metrics: RunMetrics, timeout_s: int = 360) -> str:
    prev_id = prev_turn.get("id", "")
    prev_text = prev_turn.get("text", "")
    deadline = time.time() + timeout_s
    last_text = ""
    stable_ticks = 0
    retries = 0

    while time.time() < deadline:
        if not has_chatgpt_session_cookie(page.context) and not is_chatgpt_composer_ready(page):
            ui.emit("login_required", "ChatGPT session expired. Please log in again in Chrome to continue...")
            while not (has_chatgpt_session_cookie(page.context) and is_chatgpt_composer_ready(page)):
                time.sleep(1.5)
            ui.emit("status", "Session restored! Resuming...")

        recovery = click_continue_or_retry_if_present(page)
        if recovery == "continue":
            stable_ticks = 0
            time.sleep(1.5)
            continue
        if recovery == "retry" and retries < 3:
            retries += 1
            metrics.retries += 1
            stable_ticks = 0
            ui.emit("retry", f"ChatGPT stream hiccup detected — auto-clicked Retry ({retries}/3)...")
            time.sleep(2.5)
            continue

        turn = get_last_assistant_turn(page)
        curr_id = turn.get("id", "")
        curr_text = turn.get("text", "")
        generating = is_generating(page)
        is_new = bool(curr_text) and ((curr_id != prev_id) or (curr_text != prev_text))

        if is_new and not generating:
            if curr_text == last_text:
                stable_ticks += 1
                needed_ticks = 4 if parse_action(curr_text) is not None else 12
                if stable_ticks >= needed_ticks:
                    return curr_text
            else:
                stable_ticks = 0
                last_text = curr_text
        else:
            stable_ticks = 0
            if is_new:
                last_text = curr_text
        time.sleep(0.5)

    return get_last_assistant_turn(page).get("text", "")


UNSAFE_SHELL_PATTERNS = [
    (r"(?:^|\s|;|&)(?:rm\s+-rf\s+(?:/|~|\$HOME|[A-Za-z]:\\?\s*$)|del\s+/[^\n]*\s+[A-Za-z]:\\|remove-item\b[^\n]*-recurse[^\n]*[A-Za-z]:\\)", "destructive root/drive deletion"),
    (r"\b(?:format\s+[A-Za-z]:|diskpart|bcdedit|cipher\s+/w|reg\s+delete\s+hklm)\b", "destructive system command"),
    (r"(?:\.chrome-profile|[/\\]\.ssh\b|[/\\]\.aws\b|credentials\.json|secrets\.json|cookies\.json|storage_state\.json)", "sensitive credential or browser profile access"),
]


def is_blocking_server_command(command: str) -> bool:
    low = command.lower()
    if any(tok in low for tok in ("start-process", "start-job", "--help", "--version", "stop-process")):
        return False
    return any(re.search(pat, low) for pat in BLOCKING_SERVER_PATTERNS)


def is_unsafe_shell_command(command: str) -> str:
    low = command.lower()
    for pat, reason in UNSAFE_SHELL_PATTERNS:
        if re.search(pat, low):
            return reason
    return ""


def kill_process_tree(proc: subprocess.Popen):
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def build_non_interactive_env() -> dict:
    env = os.environ.copy()
    env.update({
        "CI": "true",
        "DEBIAN_FRONTEND": "noninteractive",
        "GIT_TERMINAL_PROMPT": "0",
        "PIP_NO_INPUT": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "npm_config_yes": "true",
        "NPM_CONFIG_YES": "true",
        "YARN_ENABLE_IMMUTABLE_INSTALLS": "false",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def _format_captured_output(lines: list[str], max_chars: int = 6500) -> str:
    joined = "\n".join(lines).strip()
    if not joined:
        return "(no output)"
    if len(joined) <= max_chars:
        return joined
    head = joined[:2200]
    tail = joined[-(max_chars - 2400):]
    return f"{head}\n... [truncated {len(joined) - max_chars} chars] ...\n{tail}"


def run_shell_streaming(
    command: str,
    project_dir: str,
    ui: RelayUI,
    metrics: RunMetrics = None,
    idle_timeout_s: int = 45,
    hard_timeout_s: int = 120,
) -> tuple[int, str]:
    if metrics is not None:
        metrics.commands_run += 1

    if is_blocking_server_command(command):
        msg = (
            "EXIT_CODE: 125 (BLOCKED FOREGROUND SERVER COMMAND)\n"
            f"Rejected command: {command}\n"
            "Foreground dev servers never exit on their own. Run a finite unit test or headless logic check instead."
        )
        ui.emit("error", "Blocked foreground server command before execution.")
        return 125, msg

    unsafe_reason = is_unsafe_shell_command(command)
    if unsafe_reason:
        msg = (
            f"EXIT_CODE: 125 (BLOCKED UNSAFE COMMAND: {unsafe_reason})\n"
            f"Rejected command: {command}\n"
            "Generated commands cannot access sensitive credential/profile files or run destructive system operations."
        )
        ui.emit("error", f"Blocked unsafe command ({unsafe_reason}) before execution.")
        return 125, msg

    tmp_script = None
    try:
        if os.name == "nt":
            tmp_script = Path(project_dir) / f".relay_cmd_{os.getpid()}.ps1"
            script_body = (
                "$ProgressPreference = 'SilentlyContinue'\r\n"
                "$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8\r\n"
                + command
                + "\r\n"
            )
            tmp_script.write_text(script_body, encoding="utf-8-sig")
            shell = [
                "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(tmp_script),
            ]
            popen_kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            tmp_script = Path(project_dir) / f".relay_cmd_{os.getpid()}.sh"
            tmp_script.write_text("#!/usr/bin/env bash\n" + command + "\n", encoding="utf-8")
            shell = ["bash", str(tmp_script)]
            popen_kwargs = {"start_new_session": True}

        proc = subprocess.Popen(
            shell,
            cwd=project_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=build_non_interactive_env(),
            **popen_kwargs,
        )
    except OSError as exc:
        if tmp_script and tmp_script.exists():
            tmp_script.unlink(missing_ok=True)
        ui.emit("error", f"Process launch error: {exc}")
        return 126, (
            f"EXIT_CODE: 126 (OS PROCESS LAUNCH ERROR: {exc})\n"
            "Use `write_file` / `write_files` JSON actions instead of huge inline shell commands."
        )

    ring: deque[str] = deque(maxlen=600)
    lock = threading.Lock()
    state = {"last_activity": time.monotonic()}

    def reader():
        try:
            if proc.stdout:
                for raw_line in iter(proc.stdout.readline, ""):
                    clean_line = raw_line.rstrip("\r\n")
                    with lock:
                        ring.append(clean_line)
                        state["last_activity"] = time.monotonic()
                    if clean_line.strip():
                        ui.emit("stream", clean_line[:220])
        except Exception:
            pass

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    start_ts = time.monotonic()
    last_heartbeat = start_ts
    timed_out_reason = ""

    try:
        while proc.poll() is None:
            now = time.monotonic()
            elapsed = int(now - start_ts)
            with lock:
                idle = int(now - state["last_activity"])

            if idle >= idle_timeout_s:
                timed_out_reason = f"IDLE TIMEOUT ({idle}s with zero output)"
                break
            if elapsed >= hard_timeout_s:
                timed_out_reason = f"HARD TIMEOUT ({elapsed}s max command limit)"
                break

            if now - last_heartbeat >= 12:
                last_heartbeat = now
                ui.emit("heartbeat", f"Still running ({elapsed}s elapsed, {idle}s quiet)...")

            time.sleep(0.4)

        if timed_out_reason:
            ui.emit("error", f"{timed_out_reason}. Terminating process tree...")
            kill_process_tree(proc)
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass
            t.join(timeout=2)
            with lock:
                captured = _format_captured_output(list(ring), max_chars=4000)
            return 124, (
                f"EXIT_CODE: 124 ({timed_out_reason})\n"
                f"OUTPUT BEFORE TIMEOUT:\n{captured}\n"
                "Use non-interactive flags, skip browser binary downloads, and keep test commands fast (<45s)."
            )

        t.join(timeout=3)
        rc = proc.returncode if proc.returncode is not None else 0
        with lock:
            captured = _format_captured_output(list(ring), max_chars=6500)
        return rc, f"EXIT_CODE: {rc}\nOUTPUT:\n{captured}\n"
    finally:
        if tmp_script and tmp_script.exists():
            try:
                tmp_script.unlink()
            except Exception:
                pass


def run_builtin_sanity_check(project_dir: str, ui: RelayUI, required_files: list[str] = None) -> tuple[int, str]:
    root = Path(project_dir)
    issues: list[str] = []
    checked: list[str] = []

    for rel in required_files or []:
        target = root / rel
        checked.append(f"exists {rel}")
        if not target.exists():
            issues.append(f"Declared phase file missing on disk: {rel}")

    py_files = [p for p in root.rglob("*.py") if not {".venv", "venv", "node_modules", ".git"}.intersection(p.relative_to(root).parts)]
    js_files = [p for p in root.rglob("*.js") if not {".venv", "venv", "node_modules", ".git"}.intersection(p.relative_to(root).parts) and not p.name.startswith(".relay_")]
    html_files = [p for p in root.rglob("*.html") if not {".venv", "venv", "node_modules", ".git"}.intersection(p.relative_to(root).parts)]

    for pyf in py_files:
        rc, out = run_shell_streaming(f'python -m py_compile "{pyf}"', project_dir, ui, idle_timeout_s=20, hard_timeout_s=30)
        checked.append(f"py_compile {pyf.relative_to(root)}")
        if rc != 0:
            issues.append(out)

    for jsf in js_files:
        rc, out = run_shell_streaming(f'node --check "{jsf}"', project_dir, ui, idle_timeout_s=20, hard_timeout_s=30)
        checked.append(f"node --check {jsf.relative_to(root)}")
        if rc != 0:
            issues.append(out)

    for hf in html_files:
        txt = hf.read_text(encoding="utf-8", errors="replace")
        checked.append(f"html-audit {hf.relative_to(root)}")
        if re.search(r'<script[^>]*type=["\']module["\']', txt, re.I):
            issues.append(
                f"{hf.name} uses <script type=\"module\"> which fails over file:// due to browser CORS. "
                "Bundle into a classic <script src=\"dist/bundle.js\"></script> so double-clicking index.html works offline."
            )

    if not checked and not any(p.is_file() and not p.name.startswith(".") and p.name != "PLAN.md" for p in root.iterdir()):
        return 1, "EXIT_CODE: 1\nNo source files have been created in the workspace yet."

    if issues:
        return 1, "EXIT_CODE: 1 (SANITY CHECK FAILED)\n" + "\n".join(issues)

    return 0, "EXIT_CODE: 0 (SANITY CHECK PASSED)\nVerified: " + (", ".join(checked) if checked else "workspace files present")


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def build_planning_prompt(project_dir: str, snapshot: str, user_goal: str) -> str:
    return (
        f"[RELAY AI — STAGE 1: ARCHITECT & PLANNER | WORKSPACE: {project_dir}]\n"
        "You are an autonomous software architect connected to my local terminal.\n"
        "DO NOT build the whole application yet. Your ONLY job in Stage 1 is to design the architecture and write a concrete `PLAN.md` file in the project root.\n\n"
        f"=== USER GOAL ===\n{user_goal}\n\n"
        f"=== WORKSPACE CONTEXT ===\n{snapshot}\n\n"
        "=== PLAN.md REQUIREMENTS ===\n"
        "1. Write `PLAN.md` in the project root using `write_file`.\n"
        "2. Divide the build into 3 to 5 sequential phases using `## Phase 1: <Title>`, `## Phase 2: <Title>`, etc.\n"
        "3. Every phase MUST include:\n"
        "   - Checklist tasks (`- [ ] ...`)\n"
        "   - `Files:` listing exact source and test files to create/edit in that phase\n"
        "   - `Verify:` a single fast, non-interactive terminal test command (e.g., `node --test tests/*.test.cjs`, `pytest -q`, `python -m unittest`) that proves that phase works.\n"
        "4. If building a web/HTML project, design it so `index.html` runs directly over `file://` (classic `<script src=\"dist/bundle.js\"></script>` or self-contained bundle—NEVER unbundled `<script type=\"module\">`), AND include headless Node tests verifying UI buttons, input, and state.\n\n"
        "=== RESPONSE FORMAT (JSON ONLY) ===\n"
        '- Write file directly: {"action": "write_file", "path": "PLAN.md", "content": "<markdown>"}\n'
        '- Run terminal command: {"action": "cmd", "command": "<command>"}\n'
        '- Once `PLAN.md` is saved: {"action": "plan_ready", "plan_file": "PLAN.md", "summary": "<brief architecture overview>"}'
    )


def build_phase_execution_prompt(
    project_dir: str,
    snapshot: str,
    phase: dict,
    idx: int,
    total: int,
    verify_cmd: str,
    prev_report: str = "",
    resumed: bool = False,
) -> str:
    report_banner = f"=== PREVIOUS PHASE REPORT ===\n{prev_report}\n\n" if prev_report else ""
    resume_banner = (
        "=== RESUMED PHASE NOTICE ===\n"
        "This phase was interrupted mid-run earlier. Inspect existing workspace files shown below, "
        "complete any remaining files for this phase, and run the verification tests.\n\n"
        if resumed else ""
    )
    return (
        f"[RELAY AI — STAGE 2: BUILD & TEST PHASE {idx}/{total} | WORKSPACE: {project_dir}]\n"
        f"{report_banner}{resume_banner}"
        "Follow `PLAN.md` strictly. Implement ONLY the current phase below, write its automated tests, run them, and verify they pass before reporting this phase complete.\n\n"
        f"=== CURRENT WORKSPACE STATE ===\n{snapshot}\n\n"
        f"=== TARGET PHASE ({phase['id']}): {phase['title']} ===\n{phase['content']}\n\n"
        "=== MANDATORY VERIFICATION GATE ===\n"
        f"- After creating/editing the files for {phase['id']}, Relay AI will independently run: `{verify_cmd}`\n"
        "- Prefer `write_file` / `write_files` JSON actions for creating or updating source files cleanly.\n"
        "- Do NOT report `phase_done` until all real implementation + test files exist and pass.\n"
        "- Never run interactive `(y/n)` prompts, `npx playwright` browser downloads, or blocking foreground servers.\n\n"
        "=== RESPONSE FORMAT (JSON ONLY) ===\n"
        '- Write single file: {"action": "write_file", "path": "<relative/path>", "content": "<file text>"}\n'
        '- Write multiple files: {"action": "write_files", "files": [{"path": "...", "content": "..."}]}\n'
        '- Read file: {"action": "read_file", "path": "<relative/path>"}\n'
        '- Run terminal command: {"action": "cmd", "command": "<command>"}\n'
        '- Roll back phase to clean checkpoint if stuck: {"action": "rollback", "reason": "<why>"}\n'
        f'- Signal phase ready for verification: {{"action": "phase_done", "phase_id": "{phase["id"]}", "verify_cmd": "{verify_cmd}", "summary": "<files created & test results>"}}'
    )


def build_final_audit_prompt(project_dir: str, snapshot: str, audit_output: str) -> str:
    return (
        f"[RELAY AI — STAGE 3: FINAL END-TO-END VERIFICATION REPORT | WORKSPACE: {project_dir}]\n"
        "All phases in `PLAN.md` have been executed and passed their individual phase tests.\n"
        "Relay AI just ran the final end-to-end project verification:\n\n"
        f"=== FINAL VERIFICATION RESULT ===\n{audit_output}\n\n"
        f"=== FINAL WORKSPACE FILES ===\n{snapshot}\n\n"
        "If anything is missing or needs a quick README update, run `write_file` or `cmd`; otherwise confirm final completion with:\n"
        '{"action": "complete", "summary": "<concise final summary of what was built>", "how_to_run": "<exact file path or command to open/run>"}'
    )


def build_revision_prompt(
    project_dir: str,
    snapshot: str,
    change_request: str,
    round_num: int,
    verify_cmd: str,
) -> str:
    verify_text = verify_cmd or "built-in syntax & file:// audit"
    return (
        f"[RELAY AI — STAGE 4: USER REVISION ROUND #{round_num} | WORKSPACE: {project_dir}]\n"
        "The user tested the completed project in this EXACT same folder and requested the following changes:\n\n"
        f"=== USER CHANGE REQUEST ===\n{change_request}\n\n"
        f"=== CURRENT WORKSPACE STATE ===\n{snapshot}\n\n"
        "=== REVISION RULES ===\n"
        "- Modify the existing project cleanly in place (do NOT create a separate folder).\n"
        "- Rebuild any bundles (e.g., `npm run build`) and update/run automated tests so zero regressions occur.\n"
        f"- Relay AI will independently verify your edits with: `{verify_text}`\n"
        "- Reply with ONLY a single valid JSON object:\n"
        '  • {"action": "read_file", "path": "<relative/path>"}\n'
        '  • {"action": "write_file", "path": "<relative/path>", "content": "<text>"}\n'
        '  • {"action": "write_files", "files": [{"path": "...", "content": "..."}]}\n'
        '  • {"action": "cmd", "command": "<command>"}\n'
        '  • {"action": "rollback", "reason": "<why>"}\n'
        f'  • When edits are rebuilt & tested: {{"action": "complete", "verify_cmd": "{verify_cmd}", "summary": "<what changed & test results>", "how_to_run": "<exact command or file>"}}'
    )


def run_revision_round(
    page,
    project_dir: str,
    change_request: str,
    round_num: int,
    default_verify_cmd: str,
    guard: VersionGuard,
    ui: RelayUI,
    metrics: RunMetrics,
    args,
):
    rid = f"REV-{round_num}"
    ui.draw_phase_hud(f"STAGE 4 • REVISION #{round_num}", round_num, round_num, change_request[:50], metrics)

    ckpt = None
    if not args.no_auto_version:
        ckpt = guard.create_checkpoint(f"before-{rid}")
        ui.emit("checkpoint", f"[{rid}] Saved pre-edit Git checkpoint {ckpt['tag']} ({ckpt['commit'][:7]})")

    snapshot = build_project_snapshot(project_dir)
    next_msg = build_revision_prompt(project_dir, snapshot, change_request, round_num, default_verify_cmd)
    repeat_counts: dict[str, int] = {}

    for step in range(1, args.max_steps + 1):
        ui.emit("step", f"[{rid}] Step {step}/{args.max_steps} — Applying requested changes...", step=step)
        prev = get_last_assistant_turn(page)
        send_message(page, next_msg)
        reply = wait_for_reply(page, prev, ui, metrics)
        action = parse_action(reply)

        if not action:
            metrics.retries += 1
            ui.emit("retry", f"[{rid}] Non-JSON reply — nudging ChatGPT to reply in JSON...")
            next_msg = (
                "Invalid format. Reply with ONLY JSON: "
                '{"action": "write_file", ...}, {"action": "cmd", "command": "..."}, or {"action": "complete", "summary": "...", "how_to_run": "..."}'
            )
            continue

        kind = action.get("action")
        if kind in ("write_file", "write_files", "read_file"):
            output = execute_file_action(action, project_dir, ui, metrics)
            next_msg = f"[FILE ACTION OUTPUT]\n{output}\nRespond with next JSON action."

        elif kind == "cmd":
            cmd = action.get("command", "").strip()
            ui.emit("cmd", cmd)
            rc, output = run_shell_streaming(cmd, project_dir, ui, metrics, args.idle_timeout, args.cmd_timeout)

            sig = hashlib.sha1(f"{rc}:{cmd}".encode("utf-8", errors="replace")).hexdigest()
            if rc != 0:
                repeat_counts[sig] = repeat_counts.get(sig, 0) + 1
            if rc != 0 and repeat_counts.get(sig, 0) >= 2:
                metrics.rebuilds += 1
                ui.emit("rollback", f"[{rid}] Circuit breaker: repeated failure. Rolling back revision...")
                if ckpt and not args.no_auto_version:
                    rev = guard.rollback_to(ckpt["commit"])
                    next_msg = f"[CIRCUIT BREAKER — ROLLED BACK TO {rev[:7]}] Do NOT repeat that failing command. Apply the change cleanly and test it."
                else:
                    next_msg = "[CIRCUIT BREAKER] Do NOT repeat that failing command. Apply the change cleanly and test it."
                repeat_counts.clear()
                continue

            next_msg = f"[COMMAND OUTPUT]\n{output}\nRespond with next JSON action."

        elif kind == "rollback" and ckpt:
            metrics.rebuilds += 1
            rev = guard.rollback_to(ckpt["commit"])
            ui.emit("rollback", f"[{rid}] Rolled back to {rev[:7]}: {action.get('reason', '')}")
            next_msg = f"[ROLLED BACK TO {rev[:7]}] Try a cleaner revision approach and verify it."

        elif kind in ("complete", "phase_done", "done"):
            active_verify = (args.verify_cmd or action.get("verify_cmd") or default_verify_cmd or "").strip()
            ui.emit("verify", f"[{rid}] Running verification gate after revision...")

            if active_verify:
                v_rc, v_out = run_shell_streaming(active_verify, project_dir, ui, metrics, args.idle_timeout, args.cmd_timeout)
                if v_rc == 0:
                    s_rc, s_out = run_builtin_sanity_check(project_dir, ui)
                    if s_rc != 0:
                        v_rc, v_out = s_rc, s_out
            else:
                v_rc, v_out = run_builtin_sanity_check(project_dir, ui)

            if v_rc != 0:
                metrics.retries += 1
                ui.emit("error", f"[{rid}] Verification FAILED — sending errors back to ChatGPT...")
                next_msg = (
                    f"[VERIFICATION FAILED FOR {rid}]\n{v_out}\n"
                    "Fix the errors, re-run tests until EXIT_CODE is 0, and then reply with `complete`."
                )
                continue

            if not args.no_auto_version:
                done_ckpt = guard.create_checkpoint(f"done-{rid}")
                metrics.final_checkpoint = f"{done_ckpt['tag']} ({done_ckpt['commit'][:7]})"
                ui.emit("checkpoint", f"[{rid}] Verified revision commit {metrics.final_checkpoint}")

            metrics.change_rounds += 1
            metrics.last_summary = action.get("summary", f"Applied requested changes: {change_request}")
            if action.get("how_to_run"):
                metrics.how_to_run = action["how_to_run"]

            ui.emit("revision", f"[{rid} VERIFIED] {metrics.last_summary}")
            ui.show_ready_card(project_dir, metrics.last_summary, metrics.how_to_run or project_dir)
            break


def resolve_inputs(args, ui: RelayUI) -> tuple[str, str, str, str]:
    if args.resume:
        saved = load_session_state(args.project)
        ui.draw_monster_launch_screen()
        if not args.json_events:
            select_browser_interactive(ui, cli_browser=getattr(args, 'browser', ''))
        return (
            saved["project_dir"],
            saved.get("prompt", "Resume and complete the project according to PLAN.md."),
            saved.get("plan_path", ""),
            saved.get("chat_url", args.chat_url),
        )

    if args.project or args.plan or args.json_events or args.edit:
        project_dir = (
            resolve_project_path(args.project)
            if args.project
            else (load_session_state("").get("project_dir", "") if args.edit else slugify_project_name(args.prompt or "project"))
        )
        if not args.json_events:
            ui.draw_monster_launch_screen()
        if not args.json_events:
            select_browser_interactive(ui, cli_browser=getattr(args, 'browser', ''))
        resolved_chat = args.chat_url
        resolved_plan = args.plan
        sess_file = Path(project_dir) / ".relay_session.json"
        if not resolved_chat and sess_file.is_file():
            try:
                resolved_chat = json.loads(sess_file.read_text(encoding="utf-8")).get("chat_url", "")
            except Exception:
                pass
        if not resolved_plan and (Path(project_dir) / "PLAN.md").is_file():
            resolved_plan = str((Path(project_dir) / "PLAN.md").resolve())
        return project_dir, args.prompt, resolved_plan, resolved_chat

    ui.draw_monster_launch_screen()
    if args.prompt:
        goal = args.prompt.strip()
        ui.console.print(f"[bold bright_cyan]What do you want to build? ❯[/] [bold white]{escape(goal)}[/]")
        project_dir = slugify_project_name(goal)
        Path(project_dir).mkdir(parents=True, exist_ok=True)
        ui.console.print(f"\n  [bold bright_green]✔ Workspace created:[/] [bold white]{escape(project_dir)}[/]\n")
        return project_dir, goal, "", args.chat_url

    last_sess = None
    try:
        last_sess = load_session_state("")
    except Exception:
        pass

    mode, chosen_dir, goal, plan_path, saved_chat = run_interactive_launcher(ui, last_session=last_sess, cli_browser=getattr(args, 'browser', ''))

    if mode == "edit":
        args.edit = True
        return chosen_dir, goal, plan_path, saved_chat or args.chat_url
    if mode == "resume":
        args.resume = True
        return chosen_dir, goal, plan_path, saved_chat or args.chat_url
    if mode == "new_in_folder":
        return chosen_dir, goal, "", args.chat_url

    project_dir = slugify_project_name(goal)
    Path(project_dir).mkdir(parents=True, exist_ok=True)
    ui.console.print(f"\n  [bold bright_green]✔ Workspace created:[/] [bold white]{escape(project_dir)}[/]\n")
    return project_dir, goal, "", args.chat_url



def _v32_enhance_phase_prompt(prompt_text: str) -> str:
    return prompt_text if STRICT_SCOPE_PROMPT_BLOCK in prompt_text else (prompt_text.rstrip() + '\n\n' + STRICT_SCOPE_PROMPT_BLOCK)

def main():
    if "--headless" in sys.argv:
        os.environ["RELAY_HEADLESS"] = "1"
    parser = argparse.ArgumentParser(description="Relay AI v3.0 — Monster TUI Autonomous Coding Agent")
    parser.add_argument("--project", default="", help="Optional existing project folder path")
    parser.add_argument("--prompt", default="", help="Optional project goal prompt")
    parser.add_argument("--plan", default="", help="Optional existing PLAN.md path")
    parser.add_argument("--chat-url", default="", help="Optional existing ChatGPT conversation URL or ID")
    parser.add_argument("--resume", action="store_true", help="Resume the last interrupted Relay AI session")
    parser.add_argument("--browser", default="", help="Browser ID or executable path (chrome, edge, brave, opera, firefox, etc.)")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode (Ubuntu / Linux server)")
    parser.add_argument("--edit", action="store_true", help="Open an existing project directly in the post-build revision loop")
    parser.add_argument("--cdp", default="http://127.0.0.1:9222", help="Chrome remote debugging URL")
    parser.add_argument("--verify-cmd", default="", help="Optional global test command")
    parser.add_argument("--idle-timeout", type=int, default=45, help="Max seconds of zero output before killing command")
    parser.add_argument("--cmd-timeout", type=int, default=120, help="Max total seconds per command")
    parser.add_argument("--no-auto-version", action="store_true", help="Disable automatic Git checkpoints")
    parser.add_argument("--rollback-last", action="store_true", help="Roll back project to previous checkpoint")
    parser.add_argument("--no-review", action="store_true", help="Skip interactive post-build revision prompt")
    parser.add_argument("--json-events", action="store_true", help="Emit structured JSON events for VS Code plugin")
    parser.add_argument("--max-steps", type=int, default=40, help="Max steps per stage/phase")
    args = parser.parse_args()

    if args.rollback_last:
        project_dir = resolve_project_path(args.project)
        guard = VersionGuard(project_dir)
        rev = guard.rollback_to()
        print(f"[ROLLBACK] Reverted {project_dir} to checkpoint {rev[:7]}")
        return

    ui = RelayUI(args.json_events)
    project_dir, user_prompt, explicit_plan, chat_url = resolve_inputs(args, ui)
    Path(project_dir).mkdir(parents=True, exist_ok=True)
    acquire_workspace_lock(project_dir)

    log_file = Path(project_dir) / ".relay.log"
    state_file = Path(project_dir) / ".relay_state.json"
    ui.set_log_file(log_file)
    guard = VersionGuard(project_dir)

    prog_state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {"completed_phases": []}
    metrics = RunMetrics.from_persist_dict(prog_state.get("metrics", {}))
    plan_file = Path(explicit_plan).resolve() if explicit_plan else (Path(project_dir) / "PLAN.md")

    ui.emit("status", f"Workspace: {project_dir}")
    ui.emit("status", "Opening Chrome & checking ChatGPT session cookies...")

    with sync_playwright() as p:
        _, page = open_fresh_chatgpt_session(p, args.cdp, ui.emit, chat_url=chat_url)
        save_session_state({
            "project_dir": project_dir,
            "prompt": user_prompt,
            "plan_path": str(plan_file) if plan_file.exists() else "",
            "chat_url": page.url,
        })
        ui.emit("status", f"Connected to ChatGPT ({page.url})")

        already_finished = False
        if plan_file.is_file():
            try:
                _existing_phases = parse_markdown_plan(str(plan_file))
                _done_ids = set(prog_state.get("completed_phases", []))
                if _existing_phases and all(ph["id"] in _done_ids for ph in _existing_phases):
                    already_finished = True
            except Exception:
                pass

        jump_to_revisions = bool(args.edit or (args.resume and already_finished))
        phases = parse_markdown_plan(str(plan_file)) if plan_file.is_file() else []
        final_verify_cmd = args.verify_cmd or (phases[-1].get("verify_cmd") if phases else "")

        if jump_to_revisions:
            if metrics.phases_total == 0:
                metrics.phases_total = len(phases)
            if metrics.phases_completed == 0:
                metrics.phases_completed = len(prog_state.get("completed_phases", [])) or len(phases)
            ui.emit("status", f"Opening existing project directly in Revision Mode: {project_dir}")
        else:
            # ===================================================================
            # STAGE 1: ARCHITECT — Generate PLAN.md
            # ===================================================================
            if not plan_file.is_file():
                ui.draw_phase_hud("STAGE 1 • ARCHITECT", 1, 1, "Designing PLAN.md roadmap", metrics)
                snapshot = build_project_snapshot(project_dir)
                next_msg = build_planning_prompt(project_dir, snapshot, user_prompt or "Build the requested application.")

                for step in range(1, args.max_steps + 1):
                    ui.emit("step", f"[PLAN] Step {step}/{args.max_steps} — Architecting PLAN.md...", step=step)
                    prev = get_last_assistant_turn(page)
                    send_message(page, next_msg)
                    reply = wait_for_reply(page, prev, ui, metrics)
                    action = parse_action(reply)

                    if not action:
                        metrics.retries += 1
                        ui.emit("retry", "[PLAN] Non-JSON reply — requesting strict JSON...")
                        next_msg = 'Invalid format. Reply with ONLY JSON: {"action": "write_file", "path": "PLAN.md", "content": "..."} or {"action": "plan_ready", "plan_file": "PLAN.md", "summary": "..."}'
                        continue

                    kind = action.get("action")
                    if kind in ("write_file", "write_files", "read_file"):
                        output = execute_file_action(action, project_dir, ui, metrics)
                        next_msg = f"[FILE ACTION OUTPUT]\n{output}\nRespond with next JSON action."
                    elif kind == "cmd":
                        cmd = action.get("command", "").strip()
                        ui.emit("cmd", cmd)
                        _, output = run_shell_streaming(cmd, project_dir, ui, metrics, args.idle_timeout, args.cmd_timeout)
                        next_msg = f"[COMMAND OUTPUT]\n{output}\nRespond with next JSON action."
                    elif kind in ("plan_ready", "done", "phase_done"):
                        if not plan_file.is_file():
                            metrics.retries += 1
                            next_msg = "PLAN.md does not exist on disk yet. Use `write_file` to write PLAN.md with `## Phase 1`, `## Phase 2`, `Files:`, and `Verify:` commands first."
                            continue
                        parsed_check = parse_markdown_plan(str(plan_file))
                        if len(parsed_check) < 1:
                            metrics.retries += 1
                            next_msg = "PLAN.md has no `## Phase` sections. Format PLAN.md with `## Phase 1: ...` headings and `Verify:` commands."
                            continue
                        ui.emit("plan", f"PLAN.md created with {len(parsed_check)} phase(s): {action.get('summary', '')}")
                        break

            phases = parse_markdown_plan(str(plan_file))
            metrics.phases_total = len(phases)
            save_session_state({
                "project_dir": project_dir,
                "prompt": user_prompt,
                "plan_path": str(plan_file),
                "chat_url": page.url,
            })

            # ===================================================================
            # STAGE 2: EXECUTE & VERIFY EACH PHASE IN PLAN.md
            # ===================================================================
            ui.emit("plan", f"Stage 2: Executing {len(phases)} planned phase(s) from {plan_file.name}...")
            last_phase_report = ""
            first_incomplete_handled = False

            for idx, phase in enumerate(phases, 1):
                pid = phase["id"]
                if pid in prog_state.get("completed_phases", []):
                    metrics.phases_completed = max(metrics.phases_completed, len(prog_state["completed_phases"]))
                    ui.emit("status", f"[{pid}] Already verified & completed — skipping.")
                    continue

                ui.draw_phase_hud(f"STAGE 2 • PHASE {pid}", idx, len(phases), phase["title"], metrics)
                is_resumed_phase = bool(args.resume and not first_incomplete_handled)
                first_incomplete_handled = True

                phase_verify = args.verify_cmd or phase.get("verify_cmd", "")
                ckpt = None
                if not args.no_auto_version:
                    ckpt = guard.create_checkpoint(f"before-{pid}")
                    ui.emit("checkpoint", f"[{pid}] Saved Git checkpoint {ckpt['tag']} ({ckpt['commit'][:7]})")

                snapshot = build_project_snapshot(project_dir)
                next_msg = build_phase_execution_prompt(
                    project_dir, snapshot, phase, idx, len(phases),
                    phase_verify or "built-in syntax & file:// audit",
                    prev_report=last_phase_report,
                    resumed=is_resumed_phase,
                )
                repeat_counts: dict[str, int] = {}

                for step in range(1, args.max_steps + 1):
                    ui.emit("step", f"[{pid}] Step {step}/{args.max_steps} — Building & testing...", step=step)
                    prev = get_last_assistant_turn(page)
                    send_message(page, next_msg)
                    reply = wait_for_reply(page, prev, ui, metrics)
                    action = parse_action(reply)

                    if not action:
                        metrics.retries += 1
                        ui.emit("retry", f"[{pid}] Non-JSON reply — requesting strict JSON...")
                        next_msg = (
                            "Invalid format. Reply with ONLY a single JSON object: "
                            '{"action": "write_file", ...}, {"action": "cmd", "command": "..."}, or {"action": "phase_done", "phase_id": "' + pid + '", "verify_cmd": "...", "summary": "..."}'
                        )
                        continue

                    kind = action.get("action")
                    if kind in ("write_file", "write_files", "read_file"):
                        output = execute_file_action(action, project_dir, ui, metrics)
                        next_msg = f"[FILE ACTION OUTPUT]\n{output}\nRespond with next JSON action."

                    elif kind == "cmd":
                        cmd = action.get("command", "").strip()
                        ui.emit("cmd", cmd)
                        rc, output = run_shell_streaming(cmd, project_dir, ui, metrics, args.idle_timeout, args.cmd_timeout)

                        sig = hashlib.sha1(f"{rc}:{cmd}".encode("utf-8", errors="replace")).hexdigest()
                        if rc != 0:
                            repeat_counts[sig] = repeat_counts.get(sig, 0) + 1
                        if rc != 0 and repeat_counts.get(sig, 0) >= 2:
                            metrics.rebuilds += 1
                            ui.emit("rollback", f"[{pid}] Circuit breaker: repeated failing command. Rolling back...")
                            if ckpt and not args.no_auto_version:
                                rev = guard.rollback_to(ckpt["commit"])
                                next_msg = f"[CIRCUIT BREAKER — ROLLED BACK TO {rev[:7]}] Do NOT repeat that failing command. Implement a cleaner solution and test it."
                            else:
                                next_msg = "[CIRCUIT BREAKER] Do NOT repeat that failing command. Implement a cleaner solution and test it."
                            repeat_counts.clear()
                            continue

                        next_msg = f"[COMMAND OUTPUT]\n{output}\nRespond with next JSON action."

                    elif kind == "rollback" and ckpt:
                        metrics.rebuilds += 1
                        rev = guard.rollback_to(ckpt["commit"])
                        ui.emit("rollback", f"[{pid}] Rolled back to {rev[:7]}: {action.get('reason', '')}")
                        next_msg = f"[ROLLED BACK TO {rev[:7]}] Try a cleaner implementation for {pid} and test it."

                    elif kind in ("phase_done", "done"):
                        active_verify = (args.verify_cmd or phase.get("verify_cmd") or action.get("verify_cmd") or "").strip()
                        ui.emit("verify", f"[{pid}] Running independent verification gate...")

                        if active_verify:
                            v_rc, v_out = run_shell_streaming(active_verify, project_dir, ui, metrics, args.idle_timeout, args.cmd_timeout)
                            if v_rc == 0:
                                s_rc, s_out = run_builtin_sanity_check(project_dir, ui, required_files=phase.get("files"))
                                if s_rc != 0:
                                    v_rc, v_out = s_rc, s_out
                        else:
                            v_rc, v_out = run_builtin_sanity_check(project_dir, ui, required_files=phase.get("files"))

                        if v_rc != 0:
                            metrics.retries += 1
                            ui.emit("error", f"[{pid}] Verification FAILED — reporting errors back to ChatGPT...")
                            next_msg = (
                                f"[VERIFICATION FAILED FOR {pid} — DO NOT MARK DONE]\n"
                                f"{v_out}\n"
                                "Fix the missing files or errors above, re-run tests until EXIT_CODE is 0, and only then send `phase_done`."
                            )
                            continue

                        used_cmd_label = active_verify or "built-in sanity check"
                        mark_phase_complete_in_md(str(plan_file), phase, verify_note=used_cmd_label)

                        if not args.no_auto_version:
                            done_ckpt = guard.create_checkpoint(f"done-{pid}")
                            metrics.final_checkpoint = f"{done_ckpt['tag']} ({done_ckpt['commit'][:7]})"
                            ui.emit("checkpoint", f"[{pid}] Verified commit {metrics.final_checkpoint}")

                        completed = prog_state.setdefault("completed_phases", [])
                        if pid not in completed:
                            completed.append(pid)
                        metrics.phases_completed = len(completed)
                        save_progress_state(state_file, prog_state, metrics)

                        summary = action.get("summary", f"{phase['title']} implemented and verified.")
                        last_phase_report = (
                            f"Phase {pid} ({phase['title']}) PASSED verification (`{used_cmd_label}`) and was ticked [x] in PLAN.md.\n"
                            f"Summary: {summary}"
                        )
                        ui.emit("phase_done", f"[{pid} VERIFIED] {summary}")
                        break

            # ===================================================================
            # STAGE 3: FINAL END-TO-END AUDIT
            # ===================================================================
            ui.draw_phase_hud("STAGE 3 • FINAL AUDIT", len(phases), len(phases), "End-to-end verification", metrics)
            final_verify_cmd = args.verify_cmd or (phases[-1].get("verify_cmd") if phases else "")
            if final_verify_cmd:
                _, f_out = run_shell_streaming(final_verify_cmd, project_dir, ui, metrics, args.idle_timeout, args.cmd_timeout)
                _, s_out = run_builtin_sanity_check(project_dir, ui)
                audit_summary = f"{f_out}\n{s_out}"
            else:
                _, audit_summary = run_builtin_sanity_check(project_dir, ui)

            snapshot = build_project_snapshot(project_dir)
            final_msg = build_final_audit_prompt(project_dir, snapshot, audit_summary)

            for _ in range(10):
                prev = get_last_assistant_turn(page)
                send_message(page, final_msg)
                reply = wait_for_reply(page, prev, ui, metrics)
                action = parse_action(reply)
                if action and action.get("action") in ("write_file", "write_files", "read_file"):
                    out = execute_file_action(action, project_dir, ui, metrics)
                    final_msg = f"[FILE ACTION OUTPUT]\n{out}\nSend final `complete` JSON when ready."
                    continue
                if action and action.get("action") == "cmd":
                    cmd = action.get("command", "").strip()
                    ui.emit("cmd", cmd)
                    _, out = run_shell_streaming(cmd, project_dir, ui, metrics, args.idle_timeout, args.cmd_timeout)
                    final_msg = f"[COMMAND OUTPUT]\n{out}\nSend final `complete` JSON when ready."
                    continue

                if not args.no_auto_version:
                    fin_ckpt = guard.create_checkpoint("project-complete")
                    metrics.final_checkpoint = f"{fin_ckpt['tag']} ({fin_ckpt['commit'][:7]})"
                    ui.emit("checkpoint", f"Final release checkpoint {metrics.final_checkpoint}")

                metrics.last_summary = (action or {}).get("summary", "All planned phases built and verified.")
                metrics.how_to_run = (action or {}).get("how_to_run", project_dir)
                save_progress_state(state_file, prog_state, metrics)
                ui.emit("done", f"Initial build verified! Open/Run: {metrics.how_to_run}")
                ui.show_ready_card(project_dir, metrics.last_summary, metrics.how_to_run)
                break


        # ===================================================================
        # STAGE 4: INTERACTIVE POST-BUILD REVISION LOOP (SAME FOLDER & CHAT)
        # ===================================================================
        if not args.json_events and not args.no_review:
            rev_round = 1
            while True:
                user_reply = ui.ask_post_build_changes(rev_round)
                if user_reply.strip().lower().rstrip(".!?") in SATISFIED_WORDS:
                    break

                run_revision_round(
                    page=page,
                    project_dir=project_dir,
                    change_request=user_reply,
                    round_num=rev_round,
                    default_verify_cmd=final_verify_cmd,
                    guard=guard,
                    ui=ui,
                    metrics=metrics,
                    args=args,
                )
                save_progress_state(state_file, prog_state, metrics)
                rev_round += 1

        # ===================================================================
        # STAGE 5: FINAL TELEMETRY REPORT + THANK YOU + RETURN TO TERMINAL
        # ===================================================================
        save_progress_state(state_file, prog_state, metrics)
        if args.json_events:
            ui.emit(
                "done",
                f"PROJECT COMPLETE in {metrics.formatted_duration()} | "
                f"Phases: {metrics.phases_completed} | Revisions: {metrics.change_rounds} | "
                f"Retries: {metrics.retries} | Rebuilds: {metrics.rebuilds} | {metrics.how_to_run}",
            )
        else:
            ui.show_final_mission_report(project_dir, metrics)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        Console().print("\n[bold yellow][PAUSED][/] Stopped by user. Run [bold white]relay --resume[/] anytime to continue.")
        sys.exit(130)
