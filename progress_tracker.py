import json
import re
from pathlib import Path
from typing import Optional

from rich import box
from rich.markup import escape
from rich.panel import Panel

from plan_parser import parse_markdown_plan

STRICT_SCOPE_PROMPT_BLOCK = (
    "STRICT EXECUTION, PROGRESS & TOKEN EFFICIENCY RULES:\n"
    "1. Build ONLY what is specified in the current PLAN.md phase. Do NOT add unrequested features or extra files.\n"
    "2. Minimize turns and tokens: batch multiple files into one write_files JSON action, avoid re-printing unchanged files, and return pure JSON.\n"
    "3. Include \"phase_progress\": <0-100 int> and \"phase_status\": \"<3-8 word update>\" in EVERY JSON action for the Relay terminal HUD.\n"
    "4. Stop immediately and emit phase_done as soon as declared Files exist and the phase Verify command passes."
)


def _checkbox_completed_ids(plan_file: Path) -> set[str]:
    done = set()
    if not plan_file.is_file():
        return done
    try:
        text = plan_file.read_text(encoding="utf-8-sig", errors="replace")
        for m in re.finditer(r"^\s*#{1,4}\s*\[[xX]\]\s*(?:Phase\s+)?(P?\d+)\b", text, re.MULTILINE):
            pid = m.group(1).upper()
            done.add(pid if pid.startswith("P") else f"P{pid}")
    except Exception:
        pass
    return done


def compute_project_progress(project_dir: str, plan_path: str = "") -> dict:
    root = Path(project_dir) if project_dir else Path(".")
    pfile = Path(plan_path) if plan_path else (root / "PLAN.md")
    state_file = root / ".relay_state.json"
    completed_ids = set()
    if state_file.is_file():
        try:
            completed_ids.update(json.loads(state_file.read_text(encoding="utf-8-sig")).get("completed_phases", []))
        except Exception:
            pass
    completed_ids.update(_checkbox_completed_ids(pfile))
    phases = []
    if pfile.is_file():
        try:
            phases = parse_markdown_plan(str(pfile))
        except Exception:
            phases = []
    done_list, rem_list, current_phase = [], [], None
    for ph in phases:
        pid = ph.get("id", "")
        if pid in completed_ids:
            done_list.append(pid)
        else:
            rem_list.append(pid)
            if current_phase is None:
                current_phase = ph
    total = len(phases)
    pct = int(round((len(done_list) / total) * 100)) if total > 0 else 0
    return {
        "has_plan": pfile.is_file(),
        "total_phases": total,
        "completed_count": len(done_list),
        "remaining_count": len(rem_list),
        "project_pct": pct,
        "completed_ids": done_list,
        "remaining_ids": rem_list,
        "current_phase": current_phase,
    }


def extract_phase_progress(action_payload: Optional[dict], prev_pct: int = 0, step_num: int = 0, max_steps: int = 25) -> tuple[int, str]:
    status, pct = "", None
    if isinstance(action_payload, dict):
        raw_s = action_payload.get("phase_status") or action_payload.get("status_note") or ""
        if isinstance(raw_s, str):
            status = raw_s.strip()[:72]
        raw_p = action_payload.get("phase_progress")
        if isinstance(raw_p, (int, float)):
            pct = max(0, min(100, int(round(raw_p))))
        elif isinstance(raw_p, str):
            m = re.search(r"\d+", raw_p)
            if m:
                pct = max(0, min(100, int(m.group(0))))
        if str(action_payload.get("action", "")).lower() == "phase_done":
            pct = 95 if pct is None else max(pct, 95)
            status = status or "Handing off to Verification Gate"
    if pct is None:
        pct = max(prev_pct, min(90, int(round((step_num / max(1, max_steps)) * 90))))
    return pct, status


def make_bar(pct: int, width: int = 20) -> str:
    filled = int(round((max(0, min(100, int(pct))) / 100.0) * width))
    return ("#" * filled) + ("-" * (width - filled))


def render_dual_progress_hud(console, project_dir: str, phase_id: str = "", phase_title: str = "", phase_pct: int = 0, phase_status: str = "", plan_path: str = "") -> dict:
    prog = compute_project_progress(project_dir, plan_path=plan_path)
    p_label = f"{phase_id} {phase_title}".strip() or (
        f"{prog['current_phase']['id']} {prog['current_phase']['title']}" if prog.get("current_phase") else "Complete"
    )
    note = f"  [dim]| {escape(phase_status)}[/]" if phase_status else ""
    body = (
        f"[bold cyan]Project (PLAN.md):[/] [{make_bar(prog['project_pct'])}] [bold bright_green]{prog['project_pct']:3d}%[/]  "
        f"[dim]({prog['completed_count']}/{prog['total_phases']} done, {prog['remaining_count']} left)[/]\n"
        f"[bold magenta]Current Phase:    [/] [{make_bar(phase_pct)}] [bold yellow]{int(phase_pct):3d}%[/]  "
        f"[bold white]{escape(p_label[:42])}[/]{note}"
    )
    console.print(Panel(body, title="[bold bright_cyan]LIVE BUILD PROGRESS[/]", border_style="cyan", box=box.ROUNDED, padding=(0, 2)))
    return prog
