import platform
import re
import time
from pathlib import Path
from typing import Callable, Optional

from progress_tracker import compute_project_progress

MAIN_COMPOSER_SELECTORS = [
    'form #prompt-textarea[contenteditable="true"]',
    'form textarea#prompt-textarea',
    'main form #prompt-textarea',
    'form [data-testid="prompt-textarea"]',
    'form div[contenteditable="true"][role="textbox"]',
]

MAIN_SEND_BUTTON_SELECTORS = [
    'form button[data-testid="send-button"]',
    'form button[aria-label*="Send" i]',
    'main form button[type="submit"]',
]

LIMIT_BUTTON_PATTERNS = [
    re.compile(r"continue\s+in\s+(a\s+)?new\s+chat", re.IGNORECASE),
    re.compile(r"start\s+(a\s+)?new\s+chat", re.IGNORECASE),
    re.compile(r"open\s+(a\s+)?new\s+chat", re.IGNORECASE),
]

LIMIT_BANNER_PATTERNS = [
    re.compile(r"continue\s+in\s+(a\s+)?new\s+chat", re.IGNORECASE),
    re.compile(r"reached\s+the\s+maximum\s+length", re.IGNORECASE),
    re.compile(r"hit\s+the\s+free\s+plan\s+limit", re.IGNORECASE),
    re.compile(r"conversation\s+is\s+too\s+long", re.IGNORECASE),
    re.compile(r"message\s+limit", re.IGNORECASE),
]


def _is_inside_message_turn(locator) -> bool:
    try:
        return bool(locator.evaluate("el => Boolean(el.closest('article, [data-testid^=\"conversation-turn\"], [data-message-author-role]'))"))
    except Exception:
        return False


def dismiss_inline_edit_boxes(page) -> int:
    closed = 0
    try:
        closed = int(page.evaluate(
            "() => { let c = 0; const turns = document.querySelectorAll('article, [data-testid^=\"conversation-turn\"], [data-message-author-role]'); "
            "for (const t of turns) { const ed = t.querySelector('textarea, [contenteditable=\"true\"]'); if (!ed) continue; "
            "const r = ed.getBoundingClientRect(); if (r.width <= 0 || r.height <= 0) continue; "
            "const btn = Array.from(t.querySelectorAll('button')).find(b => /cancel/i.test((b.innerText || b.getAttribute('aria-label') || '').trim())); "
            "if (btn) { btn.click(); c += 1; } } return c; }"
        ) or 0)
    except Exception:
        pass
    if closed > 0:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        time.sleep(0.25)
    return closed


def locate_main_composer(page, timeout_ms: int = 12000):
    dismiss_inline_edit_boxes(page)
    end = time.time() + (timeout_ms / 1000.0)
    while time.time() < end:
        for sel in MAIN_COMPOSER_SELECTORS:
            try:
                loc = page.locator(sel)
                cnt = loc.count()
                for idx in range(cnt - 1, -1, -1):
                    cand = loc.nth(idx)
                    if cand.is_visible() and not _is_inside_message_turn(cand):
                        return cand
            except Exception:
                continue
        time.sleep(0.25)
    raise RuntimeError("Could not locate main bottom ChatGPT composer (inline edit boxes excluded).")


def safe_send_prompt(page, text: str, timeout_ms: int = 15000) -> bool:
    dismiss_inline_edit_boxes(page)
    composer = locate_main_composer(page, timeout_ms=timeout_ms)
    try:
        composer.scroll_into_view_if_needed()
    except Exception:
        pass
    composer.click()
    time.sleep(0.15)
    sel_all = "Meta+A" if platform.system().lower() == "darwin" else "Control+A"
    try:
        page.keyboard.press(sel_all)
        page.keyboard.press("Backspace")
    except Exception:
        pass
    try:
        composer.fill(text)
    except Exception:
        page.keyboard.insert_text(text)
    time.sleep(0.2)
    if _is_inside_message_turn(composer):
        raise RuntimeError("Safety abort: composer resolved inside a message turn.")
    for sel in MAIN_SEND_BUTTON_SELECTORS:
        try:
            btn = page.locator(sel)
            if btn.count() > 0:
                t = btn.last
                if t.is_visible() and t.is_enabled():
                    t.click()
                    return True
        except Exception:
            continue
    composer.press("Enter")
    return True


def _compact_files(project_dir: str, limit: int = 24) -> list[str]:
    root = Path(project_dir)
    if not root.is_dir():
        return []
    skip = {".git", "node_modules", ".venv", "venv", "__pycache__", ".chrome-profile", "dist", "build"}
    out = []
    for p in sorted(root.rglob("*")):
        if any(part in skip for part in p.parts):
            continue
        if p.is_file():
            try:
                out.append(str(p.relative_to(root)))
            except Exception:
                continue
            if len(out) >= limit:
                break
    return out


def build_compact_handoff_prompt(project_dir: str, current_phase: Optional[dict] = None, last_event: str = "") -> str:
    prog = compute_project_progress(project_dir)
    files = _compact_files(project_dir)
    cp = current_phase or prog.get("current_phase")
    p_line = f"{cp.get('id', '?')} - {cp.get('title', '')}" if cp else "Post-build / Revision Mode"
    v_line = (cp.get("verify_cmd") or "") if cp else ""
    lines = [
        "RELAY AI AUTO-CONTINUATION (New chat opened after usage/length limit).",
        f"Project: {Path(project_dir).name if project_dir else 'workspace'}",
        f"PLAN.md Progress: {prog['completed_count']}/{prog['total_phases']} phases complete ({prog['project_pct']}%), {prog['remaining_count']} remaining.",
        f"Completed phases: {', '.join(prog['completed_ids']) or 'none'}",
        f"Active phase: {p_line}",
    ]
    if v_line:
        lines.append(f"Active Verify cmd: {v_line}")
    if files:
        lines.append("Workspace files: " + ", ".join(files))
    if last_event:
        lines.append(f"Last status/error: {last_event[:400]}")
    lines.append(
        "Continue strictly from the active phase in PLAN.md using shared context + this workspace state. "
        "Minimize tokens, batch with write_files, include phase_progress (0-100) and phase_status in JSON, and emit phase_done once Verify passes."
    )
    return "\n".join(lines)


def detect_chat_limit_button(page):
    try:
        cands = page.locator("main button, main a, [role='dialog'] button, [role='alert'] button")
        for idx in range(cands.count()):
            el = cands.nth(idx)
            try:
                if el.is_visible():
                    txt = (el.inner_text() or "").strip()
                    if txt and any(p.search(txt) for p in LIMIT_BUTTON_PATTERNS):
                        return el
            except Exception:
                continue
    except Exception:
        pass
    return None


def detect_chat_limit_banner(page) -> bool:
    try:
        ml = page.locator("main")
        if ml.count() > 0:
            txt = (ml.first.inner_text() or "")[-2000:]
            return any(p.search(txt) for p in LIMIT_BANNER_PATTERNS)
    except Exception:
        pass
    return False


def handle_chat_limit_if_present(page, project_dir: str = "", current_phase: Optional[dict] = None, last_event: str = "", save_url_callback: Optional[Callable[[str], None]] = None, send_handoff: bool = True) -> dict:
    btn = detect_chat_limit_button(page)
    banner = False if btn is not None else detect_chat_limit_banner(page)
    if btn is None and not banner:
        return {"switched": False, "new_url": getattr(page, "url", "")}
    old_url = getattr(page, "url", "")
    if btn is not None:
        btn.click()
    else:
        page.goto("https://chatgpt.com/", wait_until="domcontentloaded")
    end = time.time() + 20.0
    while time.time() < end:
        cur = getattr(page, "url", "")
        if cur and cur != old_url:
            break
        time.sleep(0.4)
    locate_main_composer(page, timeout_ms=15000)
    new_url = getattr(page, "url", "")
    if save_url_callback and new_url:
        try:
            save_url_callback(new_url)
        except Exception:
            pass
    handoff = ""
    if send_handoff:
        handoff = build_compact_handoff_prompt(project_dir=project_dir, current_phase=current_phase, last_event=last_event)
        safe_send_prompt(page, handoff)
        time.sleep(0.5)
        upd = getattr(page, "url", "")
        if upd and upd != new_url:
            new_url = upd
            if save_url_callback:
                try:
                    save_url_callback(new_url)
                except Exception:
                    pass
    return {"switched": True, "old_url": old_url, "new_url": new_url, "handoff_sent": bool(handoff)}
