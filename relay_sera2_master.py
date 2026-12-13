import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

LOG_FILE = Path("sera2_master.log")
STATE_FILE = Path("sera2_master_state.json")

MILESTONES = [
    {
        "id": "M1",
        "title": "Milestone 1 — Fix the Broken Foundation (Phases 5.0 & 5.1)",
        "phases": ["5.0", "5.1"],
        "prompt": """[SERA 2.0 MASTER RELAY — MILESTONE 1 OF 6 — WORKSPACE: {workspace}]
Baseline: CERA v1.0.0 (commit c691714, 27/27 regression suites passing).
Hardware: Windows 11, Intel i5-11400H, 16 GB RAM, RTX 3050 4 GB VRAM.
Mission: Retain the v1.0 foundation and fix underlying architecture (no surface band-aids).

Implement, verify, and commit ALL items in Milestone 1 in strict order:

PHASE 5.0 — Crash Elimination & Stability (CRITICAL):
- Investigate unexpected application closures, thread synchronization bugs, and race conditions across voice, UI, browser, and computer-control modules.
- Prevent duplicate command execution (idempotency/dedup guard).
- Add centralized exception handling and strict fault isolation so voice, UI, browser, or tool failures never crash Sera.
- Add rotating crash logs and structured diagnostic reports.
- Recover cleanly from failed tasks without closing Sera.
- Prevent repeated media commands from overloading the system (rate/coalesce guard).
- Add a bounded task queue and watchdog mechanism.
- Exit verification: Automated stress test firing repeated commands and extended multi-turn sessions with ZERO unhandled crashes.

PHASE 5.1 — Emergency Stop 2.0:
- Replace confusing permanent stop behavior with an explicit, reversible control ("Stop All" -> "Resume").
- "Stop All" immediately cancels active and queued computer operations.
- "Resume" explicitly unlocks computer control.
- Synchronize UI button, global keyboard shortcut, scheduler, and permission engine state.
- Clearly distinguish stopping speech/TTS from stopping all computer actions.
- Prevent interrupted commands from auto-restarting after Stop All.
- Keep ordinary text/voice conversation available while Emergency Stop is active.

COMPLETION GATE FOR MILESTONE 1:
- Run all existing 27+ regression suites PLUS new Phase 5.0 & 5.1 unit, concurrency/stress, and integration tests (0 failures).
- Update PROJECT_STATE.md with Milestone 1 (Phases 5.0 & 5.1) tracker status.
- Create clean Git commit(s) so `git status --short` is completely clean.

STRICT JSON PROTOCOL (ONLY a single JSON object per reply, zero extra prose):
- Run PowerShell in {workspace}: {"action": "cmd", "command": "<powershell command>"}
- Request desktop screenshot: {"action": "screenshot"}
- ONLY when Phases 5.0 AND 5.1 are fully implemented, tested, and committed cleanly:
  {"action": "done", "completed_phases": ["5.0", "5.1"], "summary": "<concise verification summary>"}

Begin Phase 5.0 now. Send the first JSON action."""
    },
    {
        "id": "M2",
        "title": "Milestone 2 — Human-Like Voice Intelligence (Phases 5.2–5.6)",
        "phases": ["5.2", "5.3", "5.4", "5.5", "5.6"],
        "prompt": """[SERA 2.0 MASTER RELAY — MILESTONE 2 OF 6 — WORKSPACE: {workspace}]
Milestone 1 (Phases 5.0 & 5.1) is complete. Continue automatically without stopping early.

Implement, verify, and commit ALL 5 phases in Milestone 2:

PHASE 5.2 — Real-Time Interruption Engine:
- Full-duplex microphone processing with improved acoustic echo cancellation (AEC) / speaker reference suppression.
- Detect actual user speech during Sera's playback and immediately stop speaker playback (target 200–400 ms audible stop).
- Cancel the in-flight model response, flush stale audio buffers, and process the new spoken instruction without waiting.
- Preserve relevant conversational context and prevent Sera from responding to her own voice.

PHASE 5.3 — Advanced Microphone & Speech Recognition:
- Fix premature speech cutoff and the 17-second cutoff; support continuous speech for 60–120 seconds.
- Adaptive microphone sensitivity, noise suppression, automatic gain control (AGC), and improved VAD.
- Distinguish background noise from actual speech; handle natural pauses between sentences.
- Prevent accidental duplicate transcripts; improve assistant wake/name recognition.
- Add microphone calibration and live input-level diagnostics.

PHASE 5.4 — Native Telugu & Tenglish Intelligence:
- Automatic language identification, Telugu-English code-switching, and Telugu Unicode script preservation.
- Contextual pronunciation/recognition improvements and consistent name normalization (Sera / Sarah / Cera).
- Evaluate/integrate improved STT handling if needed so Telugu + Tenglish accuracy is high.
- Automated verification must cover all 5 exact scenarios:
  1) "ఎలా ఉన్నావు?" -> accurate Telugu transcription & natural Telugu response
  2) "అస్సలు బాలేను" -> recognizes emotional context empathetically
  3) "Sera, Chrome open చెయ్యి" -> executes mixed-language command
  4) "ఈ video కొంచెం forward చెయ్యి" -> maps to media seek-forward intent
  5) "Actually అది కాదు, ఇంకొకటి" -> recognizes correction and adapts

PHASE 5.5 — Natural Female Voice & Conversation:
- Native-sounding Telugu/English female voice selection with natural pronunciation and sentence rhythm.
- Context-sensitive speaking speed and expressive natural emotional tone.
- Reduce robotic pauses, prevent incomplete sentences/clipped audio, avoid unnecessary name repetition and filler phrases.
- Refine casual, professional, and serious conversational styles.

PHASE 5.6 — Accurate Real-Time Transcription:
- Display everything the user says in the conversation; show partial transcripts while speaking and finalize into chat messages.
- Synchronize Sera's spoken response with displayed text.
- Fix missing Telugu user messages; strip duplicate and self-generated transcripts.
- Maintain persistent, searchable conversation history.

COMPLETION GATE FOR MILESTONE 2:
- Run all existing regression suites PLUS new Phase 5.2–5.6 automated unit, latency/barge-in, Telugu/Tenglish, and transcription tests (0 failures).
- Update PROJECT_STATE.md with Milestone 2 (Phases 5.2–5.6) tracker status.
- Commit cleanly so `git status --short` is empty.

STRICT JSON PROTOCOL (ONLY a single JSON object per reply):
- {"action": "cmd", "command": "<powershell command>"}
- {"action": "screenshot"}
- ONLY when Phases 5.2, 5.3, 5.4, 5.5, AND 5.6 are all implemented, tested, and committed:
  {"action": "done", "completed_phases": ["5.2", "5.3", "5.4", "5.5", "5.6"], "summary": "<concise verification summary>"}

Start Phase 5.2 now. Send the first JSON action."""
    },
    {
        "id": "M3",
        "title": "Milestone 3 — Ultimate Computer Control (Phases 6.0–6.3)",
        "phases": ["6.0", "6.1", "6.2", "6.3"],
        "prompt": """[SERA 2.0 MASTER RELAY — MILESTONE 3 OF 6 — WORKSPACE: {workspace}]
Milestones 1 & 2 are complete. Continue automatically without stopping early.

Implement, verify, and commit ALL 4 phases in Milestone 3:

PHASE 6.0 — Universal Desktop Operating Engine:
- Broad user-level Windows control across: File management (open/find/create/organize/copy/move/rename), Desktop control (mouse/keyboard/windows/menus/app navigation), Browser control (Chrome, Opera, Edge tabs & web interaction), Developer tools (VS Code, project folders, terminals, Git), Media control (YouTube/playback/seeking/volume), and System control (brightness, audio, apps, monitoring).
- Combine native Windows APIs, UI Automation (UIA), browser automation, keyboard/mouse control, and visual recognition cleanly.

PHASE 6.1 — Browser & Application Context Awareness (Fix Opera vs Chrome Bug):
- Track browser process identity, window handles (HWND), browser sessions, and active tabs across Chrome, Opera, and Edge.
- Bind commands strictly to the requested application (e.g., "Open Opera and play a YouTube video" MUST target Opera and leave an existing Chrome YouTube tab untouched).
- Maintain conversational application context, verify window focus before sending keyboard shortcuts, use app-specific execution locks, and verify the final action occurred inside the correct browser/app.

PHASE 6.2 — Advanced YouTube & Media Control:
- Support natural commands: forward 30s, back 10s, play from 2m15s, skip to next video, set playback speed (e.g. 1.5x), toggle captions, toggle fullscreen, and find/play another video.
- Implement direct browser media controls with verified keyboard fallback, playback-state verification, and recovery if a video is unavailable.

PHASE 6.3 — Screen Understanding & Visual Computer Use:
- Analyze screenshots and app UIs to identify buttons, menus, text fields, and visible screen content.
- Locate interactive controls, click/drag/scroll/type, verify post-action screen state changes, and recover when layouts change.
- Fall back to visual control automatically when native APIs/UIA are unavailable (no sole reliance on hardcoded shortcuts).

COMPLETION GATE FOR MILESTONE 3:
- Run all existing regression suites PLUS new Phase 6.0–6.3 tests (including Chrome/Opera/Edge isolation tests, YouTube seeking/speed/caption tests, and UIA/visual fallback tests) with 0 failures.
- Update PROJECT_STATE.md with Milestone 3 (Phases 6.0–6.3) tracker status.
- Commit cleanly so `git status --short` is empty.

STRICT JSON PROTOCOL (ONLY a single JSON object per reply):
- {"action": "cmd", "command": "<powershell command>"}
- {"action": "screenshot"}
- ONLY when Phases 6.0, 6.1, 6.2, AND 6.3 are all implemented, tested, and committed:
  {"action": "done", "completed_phases": ["6.0", "6.1", "6.2", "6.3"], "summary": "<concise verification summary>"}

Start Phase 6.0 now. Send the first JSON action."""
    },
    {
        "id": "M4",
        "title": "Milestone 4 — Autonomous Agent Intelligence (Phases 7.0–7.3)",
        "phases": ["7.0", "7.1", "7.2", "7.3"],
        "prompt": """[SERA 2.0 MASTER RELAY — MILESTONE 4 OF 6 — WORKSPACE: {workspace}]
Milestones 1–3 are complete. Continue automatically without stopping early.

Implement, verify, and commit ALL 4 phases in Milestone 4:

PHASE 7.0 — Universal Task Planner:
- General multi-step task planning & execution loop (not limited to single hardcoded tool intents).
- Dynamic tool selection, alternative execution strategies, verification after every consequential step, bounded automatic retries, context-aware error recovery, and honest reporting when a task is impossible or unsupported.

PHASE 7.1 — Trusted Autopilot Mode:
- Frictionless everyday autonomy within configured scope:
  * Automatic in Autopilot: opening apps, browsing approved folders, web search, media control, reading/organizing ordinary files in scope, editing designated coding projects, trusted dev commands.
  * Protected / Confirmation required: destructive system commands, permanent file deletion (prefer recoverable/Recycle Bin or explicit confirmation), payments & sensitive external submissions, credentials & security settings.
- Keep Emergency Stop 2.0 fully authoritative over Autopilot.

PHASE 7.2 — Self-Recovery & Adaptive Execution:
- Implement automatic fallback chains:
  * Browser automation fails -> Windows UI Automation
  * UI Automation cannot locate control -> Visual screen understanding
  * App loses focus -> restore and verify focus
  * Cloud model unavailable -> local model fallback (Ollama within 4 GB VRAM)
  * Tool execution times out -> verify actual state before retrying
  * Application crashes -> safe session recovery
  * Wrong application selected -> rebind task to correct application

PHASE 7.3 — Long-Running Task Intelligence:
- Persistent multi-step task plans stored in SQLite, background execution of supported routines, live progress indicators, multiple queued tasks, pause/resume/cancel controls, safe recovery after app restart, execution receipts/history, and proactive reminders/monitoring.

COMPLETION GATE FOR MILESTONE 4:
- Run all existing regression suites PLUS new Phase 7.0–7.3 planner, Autopilot policy boundary, adaptive recovery chain, and restart-recovery tests (0 failures).
- Update PROJECT_STATE.md with Milestone 4 (Phases 7.0–7.3) tracker status.
- Commit cleanly so `git status --short` is empty.

STRICT JSON PROTOCOL (ONLY a single JSON object per reply):
- {"action": "cmd", "command": "<powershell command>"}
- {"action": "screenshot"}
- ONLY when Phases 7.0, 7.1, 7.2, AND 7.3 are all implemented, tested, and committed:
  {"action": "done", "completed_phases": ["7.0", "7.1", "7.2", "7.3"], "summary": "<concise verification summary>"}

Start Phase 7.0 now. Send the first JSON action."""
    },
    {
        "id": "M5",
        "title": "Milestone 5 — Complete ChatGPT-Style Redesign (Phases 8.0–8.2)",
        "phases": ["8.0", "8.1", "8.2"],
        "prompt": """[SERA 2.0 MASTER RELAY — MILESTONE 5 OF 6 — WORKSPACE: {workspace}]
Milestones 1–4 are complete. Continue automatically without stopping early.

Implement, visually inspect (using screenshot action), verify, and commit ALL 3 phases in Milestone 5:

PHASE 8.0 — Conversation-First Interface ("Sera 2.0"):
- Replace the crowded dashboard header with a spacious ChatGPT-style conversation window.
- Collapsible left sidebar with: New chat, Recent conversations list, and bottom/sidebar entries for Memory, Knowledge, Activity, Brains, and Settings (moved out of main header).
- Full-size responsive conversation area supporting streaming Markdown, formatted code blocks, tables, file attachments, copy & regenerate actions, expandable task execution details, and clean resizing/125% DPI scaling/maximization.

PHASE 8.1 — Dedicated Immersive Voice Mode ("Sera Live"):
- Reactive voice orb appears ONLY when immersive voice mode is activated (NOT cluttering text chat mode).
- Smooth transition between text mode and immersive voice mode continuing the same conversation thread.
- Real-time mic-reactive orb, audio-reactive speaking animations, Listening/Thinking/Speaking states, optional live captions, minimal mic & end-session controls, optional floating voice companion mode, and adaptive animation quality to conserve CPU/RAM.

PHASE 8.2 — Professional Agent Activity Interface:
- Collapsible tool execution cards inline in chat (detailed logs hidden unless expanded).
- Live task progress, target application names, current operation, and success/failure/recovery badges.
- Dedicated Autopilot switch plus clearly accessible Stop All and Resume controls (Emergency Stop 2.0).

COMPLETION GATE FOR MILESTONE 5:
- Render/preview both the redesigned ChatGPT-style main window AND immersive voice mode, request a screenshot (`{"action": "screenshot"}`) to perform visual acceptance at 125% scaling, and verify zero clipping or overlap.
- Run all existing regression suites PLUS new Phase 8.0–8.2 UI/state/integration tests (0 failures).
- Update PROJECT_STATE.md with Milestone 5 (Phases 8.0–8.2) tracker status.
- Commit cleanly so `git status --short` is empty.

STRICT JSON PROTOCOL (ONLY a single JSON object per reply):
- {"action": "cmd", "command": "<powershell command>"}
- {"action": "screenshot"}
- ONLY when Phases 8.0, 8.1, AND 8.2 are all implemented, visually verified, tested, and committed:
  {"action": "done", "completed_phases": ["8.0", "8.1", "8.2"], "summary": "<concise verification summary>"}

Start Phase 8.0 now. Send the first JSON action."""
    },
    {
        "id": "M6",
        "title": "Milestone 6 — Performance, Ultimate Acceptance & SERA 2.0 Final Release (Phases 9.0–9.2)",
        "phases": ["9.0", "9.1", "9.2"],
        "prompt": """[SERA 2.0 MASTER RELAY — FINAL MILESTONE 6 OF 6 — WORKSPACE: {workspace}]
Milestones 1–5 (Phases 5.0–8.2) are complete. Execute the final release milestone thoroughly:

PHASE 9.0 — Speed & Resource Optimization (16 GB RAM + RTX 3050 4 GB VRAM):
- Profile and optimize toward SERA 2.0 engineering targets:
  * UI startup < 1.5s | Audible interruption 200–400 ms | Idle CPU < 3% | Idle RAM < 250 MB | Active animation up to 60 FPS | Common desktop actions < 1s | Simple local AI < 10s.
- Eliminate polling waste, lazy-load heavy modules, cap caches/buffers, and record actual measured benchmarks.

PHASE 9.1 — Ultimate Real-World Acceptance:
- Execute automated end-to-end acceptance covering: Telugu & English continuous conversation, repeated barge-in interruptions, long speech/transcription (60–120s handling), Chrome/Opera/Edge isolation, repeated YouTube seeking/controls, desktop & file ops, autonomous multi-step execution + Autopilot gates, Emergency Stop & Resume, network failure & recovery, peak RAM/VRAM measurement, and full regression + security checks.
- For the 8-hour endurance test: run a bounded accelerated high-frequency soak test (e.g., 60–120 seconds of rapid simulated cycles with memory-leak check) during this automated run so PowerShell does not block for 8 hours, AND include a standalone runnable `tests/acceptance/endurance_8h.py` harness for manual 8-hour unattended runs.

PHASE 9.2 — SERA 2.0 Final Distribution:
- Generate a professional application icon (`sera.ico`) and rebuild the standalone Windows executable (`Sera.exe` + launcher + portable bundle/installer) cleanly.
- Preserve automatic migration of existing v1.0 conversations, SQLite memory, RAG index, and settings.
- Add safe update and rollback scripts/mechanisms.
- Verify the newly built packaged `Sera.exe` boots cleanly and passes smoke acceptance.
- Update PROJECT_STATE.md and RELEASE_SERA_2.0.md with exact launch path, SHA256 hash, benchmark numbers, and full 21/21 Operation SERA 2.0 tracker completion.
- Create the final Git release checkpoint commit and tag `v2.0.0`.

STRICT JSON PROTOCOL (ONLY a single JSON object per reply):
- {"action": "cmd", "command": "<powershell command>"}
- {"action": "screenshot"}
- ONLY when Phases 9.0, 9.1, AND 9.2 are ALL complete, tested, packaged, and committed/tagged:
  {"action": "done", "completed_phases": ["9.0", "9.1", "9.2"], "summary": "<complete SERA 2.0 release summary including executable path, test count, and benchmarks>"}

Start Phase 9.0 now. Send the first JSON action."""
    },
]


def log(msg: str):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8", errors="replace") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"completed_milestones": [], "summaries": {}}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def find_cera_workspace(explicit_path: str = "") -> str:
    if explicit_path:
        p = Path(explicit_path).expanduser().resolve()
        if p.is_dir():
            return str(p)
        raise FileNotFoundError(f"Workspace not found: {p}")

    default_ws = Path.home() / "CeraWorkspace"
    if default_ws.is_dir():
        return str(default_ws.resolve())

    home = Path.home()
    skip = {"AppData", "RelayAI", ".vscode", ".cache", "node_modules", "__pycache__", "venv", ".venv"}
    for root, dirs, files in os.walk(home):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        if "cera.py" in files:
            return str(Path(root).resolve())
    raise FileNotFoundError("Could not auto-locate CeraWorkspace. Pass --workspace explicitly.")


def find_chatgpt_page(browser, url_filter: str):
    for ctx in browser.contexts:
        for page in ctx.pages:
            if url_filter and url_filter in page.url:
                return page
    for ctx in browser.contexts:
        for page in ctx.pages:
            if "chatgpt.com" in page.url:
                return page
    if browser.contexts and url_filter:
        target = url_filter if url_filter.startswith("http") else f"https://chatgpt.com/c/{url_filter}"
        page = browser.contexts[0].new_page()
        page.goto(target, wait_until="domcontentloaded")
        page.locator('#prompt-textarea, div[contenteditable="true"]').locator("visible=true").first.wait_for(state="visible", timeout=30000)
        return page
    return None


def get_last_assistant_turn(page) -> dict:
    return page.evaluate("""() => {
        const clean = (txt) => (txt || '')
            .replace(/^ChatGPT said:\\s*/i, '')
            .replace(/ChatGPT can make mistakes[\\s\\S]*$/i, '')
            .trim();

        const byRole = Array.from(document.querySelectorAll('[data-message-author-role="assistant"]'));
        if (byRole.length > 0) {
            const last = byRole[byRole.length - 1];
            const md = last.querySelector('.markdown') || last;
            return { id: last.getAttribute('data-message-id') || ('role_' + byRole.length), text: clean(md.innerText) };
        }

        const articles = Array.from(document.querySelectorAll('article'));
        const assistantArticles = articles.filter(a => !/^You said:/i.test(a.innerText.trim()));
        if (assistantArticles.length > 0) {
            const last = assistantArticles[assistantArticles.length - 1];
            const md = last.querySelector('.markdown') || last;
            return { id: last.getAttribute('data-testid') || ('art_' + assistantArticles.length), text: clean(md.innerText) };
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
        return !!(stop && stop.offsetParent !== null);
    }""")


def click_continue_if_present(page) -> bool:
    return page.evaluate("""() => {
        const buttons = Array.from(document.querySelectorAll('button'));
        const cont = buttons.find(b => /continue generating/i.test(b.innerText || '') && b.offsetParent !== null);
        if (cont) {
            cont.click();
            return true;
        }
        return false;
    }""")


def send_message(page, text: str, image_path: str = None):
    page.bring_to_front()

    if image_path and os.path.exists(image_path):
        log(f"[UPLOAD] Attaching {image_path}...")
        file_input = page.locator('input[type="file"]').first
        file_input.set_input_files(image_path)
        time.sleep(2.5)

    log("[SENDING] Typing into ChatGPT composer...")
    composer = page.locator('#prompt-textarea, div[contenteditable="true"]').locator("visible=true").first
    composer.wait_for(state="visible", timeout=15000)
    composer.click()
    time.sleep(0.15)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.insert_text(text)
    time.sleep(0.5)

    clicked = page.evaluate("""() => {
        const btn = document.querySelector('button[data-testid="send-button"]') || document.querySelector('button[aria-label*="Send"]');
        if (btn && !btn.disabled) {
            btn.click();
            return true;
        }
        return false;
    }""")
    if not clicked:
        page.keyboard.press("Enter")
    log("[SENT] Waiting for ChatGPT reply...")


def wait_for_reply(page, prev_turn: dict, timeout_s: int = 300) -> str:
    prev_id = prev_turn.get("id", "")
    prev_text = prev_turn.get("text", "")
    deadline = time.time() + timeout_s

    last_text = ""
    stable_ticks = 0

    while time.time() < deadline:
        if click_continue_if_present(page):
            log("[INFO] Clicked 'Continue generating' button.")
            stable_ticks = 0
            time.sleep(1.5)
            continue

        turn = get_last_assistant_turn(page)
        curr_id = turn.get("id", "")
        curr_text = turn.get("text", "")
        generating = is_generating(page)

        is_new = bool(curr_text) and ((curr_id != prev_id) or (curr_text != prev_text))

        if is_new and not generating:
            if curr_text == last_text:
                stable_ticks += 1
                if stable_ticks >= 4:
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
            if isinstance(obj, dict) and "action" in obj:
                found.append(obj)
            idx = end
        except Exception:
            idx = brace + 1
    return found[-1] if found else None


def run_ps(command: str, workspace: str, timeout_s: int = 300) -> str:
    utf8_prefix = "$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", utf8_prefix + command],
            cwd=workspace,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            env=env,
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        result = f"EXIT_CODE: {proc.returncode}\n"
        if out:
            result += f"STDOUT:\n{out[-6500:]}\n"
        if err:
            result += f"STDERR:\n{err[-3000:]}\n"
        if not out and not err:
            result += "(no output)\n"
        return result
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "")[-3000:] if isinstance(exc.stdout, str) else ""
        err = (exc.stderr or "")[-1500:] if isinstance(exc.stderr, str) else ""
        return (
            f"EXIT_CODE: 124 (COMMAND TIMED OUT AFTER {timeout_s}s)\n"
            f"STDOUT:\n{out}\nSTDERR:\n{err}\n"
            "Inspect whether any background process is hanging, kill stuck test processes if needed, and continue."
        )
    except Exception as exc:
        return f"EXIT_CODE: 1\nSTDERR:\nRelay execution error: {exc}\n"


def check_git_clean(workspace: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "status", "--short"],
            cwd=workspace,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        return (proc.stdout or "").strip()
    except Exception:
        return ""


def take_screenshot(out_path: Path) -> str:
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
        f"$bmp.Save('{str(out_path)}'); $g.Dispose(); $bmp.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, timeout=30)
    return str(out_path)


def run_milestone(page, workspace: str, milestone: dict, max_steps: int) -> str:
    mid = milestone["id"]
    req_phases = milestone["phases"]
    log(f"\n============================================================")
    log(f"STARTING {mid}: {milestone['title']}")
    log(f"REQUIRED PHASES: {', '.join(req_phases)}")
    log(f"============================================================")

    next_msg = milestone["prompt"].replace("{workspace}", workspace)
    next_img = None

    for step in range(1, max_steps + 1):
        log(f"\n--- {mid} | STEP {step}/{max_steps} ---")
        prev = get_last_assistant_turn(page)

        try:
            send_message(page, next_msg, image_path=next_img)
            next_img = None
            reply = wait_for_reply(page, prev)
        except Exception as exc:
            log(f"[WARN] Browser transport error: {exc}. Retrying in 5s...")
            time.sleep(5)
            continue

        if not reply or reply == prev.get("text", ""):
            log("[WARN] Empty or unchanged reply. Nudging ChatGPT to continue...")
            next_msg = (
                f"No new reply detected for {mid}. Continue from your last step and reply with ONLY a valid JSON action: "
                '{"action": "cmd", "command": "..."} or {"action": "screenshot"} or '
                f'{{"action": "done", "completed_phases": {json.dumps(req_phases)}, "summary": "..."}}'
            )
            continue

        log(f"[CHATGPT]\n{reply}\n")
        action = parse_action(reply)
        if not action:
            log("[WARN] Non-JSON reply. Enforcing strict JSON protocol...")
            next_msg = (
                "Invalid format. Reply with ONLY a single valid JSON object (no prose outside JSON): "
                '{"action": "cmd", "command": "..."} or {"action": "screenshot"} or '
                f'{{"action": "done", "completed_phases": {json.dumps(req_phases)}, "summary": "..."}}'
            )
            continue

        kind = action.get("action")

        if kind == "done":
            done_phases = [str(p).strip() for p in action.get("completed_phases", [])]
            missing_phases = [p for p in req_phases if p not in done_phases]
            dirty_git = check_git_clean(workspace)

            if missing_phases:
                log(f"[GATE BLOCKED] Missing phases in {mid}: {missing_phases}")
                next_msg = (
                    f"[COMPLETION GATE REJECTED] You signaled done for {mid}, but required phases "
                    f"{missing_phases} were not listed in completed_phases. Implement, test, and commit "
                    f"ALL phases {req_phases} before returning done."
                )
                continue

            if dirty_git:
                log(f"[GATE BLOCKED] Uncommitted changes remain:\n{dirty_git}")
                next_msg = (
                    f"[COMPLETION GATE REJECTED] Working tree in {workspace} still has uncommitted changes:\n"
                    f"{dirty_git[:1500]}\nCommit all verified {mid} changes cleanly (or remove temporary files) "
                    f"and re-send done with completed_phases={json.dumps(req_phases)}."
                )
                continue

            summary = action.get("summary", "Milestone complete.")
            log(f"[MILESTONE {mid} PASSED & COMMITTED] {summary}")
            return summary

        elif kind == "cmd":
            cmd = action.get("command", "").strip()
            log(f"[EXEC] {cmd}")
            output = run_ps(cmd, workspace)
            log(output)
            next_msg = f"[COMMAND OUTPUT]\n{output}\nRespond with next JSON action."

        elif kind == "screenshot":
            shot_path = Path("screenshots") / f"sera2_{mid}_step_{step}.png"
            shot_path.parent.mkdir(exist_ok=True)
            take_screenshot(shot_path)
            log(f"[SCREENSHOT] {shot_path}")
            next_img = str(shot_path.resolve())
            next_msg = "[SCREENSHOT ATTACHED] Perform visual verification and respond with next JSON action."

        else:
            next_msg = f'Unknown action "{kind}". Use only "cmd", "screenshot", or "done".'

    raise RuntimeError(f"Milestone {mid} reached max_steps={max_steps} before completion.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cdp", default="http://127.0.0.1:9222")
    parser.add_argument("--chat-url", default="6b17992f-47e8-83e8-a791-26eacc0ed265")
    parser.add_argument("--workspace", default="")
    parser.add_argument("--max-steps-per-milestone", type=int, default=140)
    parser.add_argument("--reset", action="store_true", help="Reset saved milestone state and start from M1")
    args = parser.parse_args()

    workspace = find_cera_workspace(args.workspace)
    log(f"[WORKSPACE] {workspace}")

    state = {"completed_milestones": [], "summaries": {}} if args.reset else load_state()

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(args.cdp)
        page = find_chatgpt_page(browser, args.chat_url)
        if not page:
            log("[ERROR] ChatGPT tab not found in Chrome CDP.")
            sys.exit(1)

        log(f"[CONNECTED] {page.title()} | {page.url}")

        while is_generating(page):
            time.sleep(0.5)

        for milestone in MILESTONES:
            mid = milestone["id"]
            if mid in state["completed_milestones"]:
                log(f"[SKIP] {mid} already completed in {STATE_FILE}.")
                continue

            summary = run_milestone(page, workspace, milestone, args.max_steps_per_milestone)
            state["completed_milestones"].append(mid)
            state["summaries"][mid] = summary
            save_state(state)
            time.sleep(3)

        log("\n============================================================")
        log("OPERATION SERA 2.0 COMPLETE — ALL 6 MILESTONES / 21 PHASES DONE!")
        for mid, s in state["summaries"].items():
            log(f"  * {mid}: {s}")
        log("============================================================")


if __name__ == "__main__":
    main()
