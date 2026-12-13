import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

RESUME_HANDSHAKE = """[RELAY CONNECTED — CERA WORKSPACE: {workspace}]
You are connected directly to my local Windows PowerShell terminal inside {workspace} via an automated relay.
Current baseline: Phases 1.0–4.1 complete and committed (commit e1033fb, 26/26 regression suites passing).
Hardware target: Windows 11 laptop (MSI GF63 Thin, Intel i5-11400H, 16 GB RAM, RTX 3050 4 GB VRAM).

Execute the final roadmap phase — Phase 4.2 (Final Evolution) — thoroughly and cleanly:

1. Performance, Latency & Resource Optimization:
   - Audit startup time, voice turn latency, background thread polling, and memory/CPU/VRAM footprint so Cera stays lightweight alongside everyday apps on 16 GB RAM / 4 GB VRAM.
   - Add lazy loading / resource caps where needed without breaking any existing features.

2. Reliability & Automatic Recovery:
   - Implement automatic reconnection and graceful recovery for network drops, Gemini Live / cloud provider timeouts, local Ollama unavailability, and browser CDP disconnects.
   - Ensure interrupted background tasks and scheduler state recover safely without data corruption.

3. Offline Mode & Security Hardening:
   - Ensure seamless degraded offline operation (local desktop/file tools, cached/SQLite memory & RAG lookup, and local Ollama text responses when internet is offline).
   - Harden permission boundaries, approval gate enforcement, path traversal checks, and credential/secret redaction across logs, memory, and RAG.

4. Observability, Diagnostics & Updates:
   - Add structured error diagnostics, latency/health metrics, and a self-check diagnostic command/panel view in Settings so issues can be inspected in one place.
   - Add a safe, controlled update/version-check mechanism and optional Windows auto-start registration (user-controlled toggle/script, cleanly reversible).

5. Windows Packaging & Final Verification:
   - Configure and test building a standalone Windows executable/package (e.g., PyInstaller spec/build script and installer/launcher bundle) and verify the packaged build launches cleanly without missing assets or hidden import errors.
   - Run the full regression suite plus new Phase 4.2 unit, integration, security, offline-recovery, and packaging tests.
   - Update `PROJECT_STATE.md` with the final v1.0 / Phase 4.2 completion report and create a clean `git commit`.

STRICT EXECUTION PROTOCOL:
Reply with ONLY a single valid JSON object (no prose or Telugu/English commentary outside JSON):
1) Run a PowerShell command in {workspace}:
{{"action": "cmd", "command": "<powershell command>"}}
2) Capture and attach a desktop screenshot:
{{"action": "screenshot"}}
3) ONLY after all Phase 4.2 items are implemented, verified, and committed:
{{"action": "done", "summary": "<short summary of Phase 4.2 completion>"}}

Start Phase 4.2 now. Send the first JSON action."""


def find_cera_workspace(explicit_path: str = "") -> str:
    if explicit_path:
        p = Path(explicit_path).expanduser().resolve()
        if p.is_dir():
            return str(p)
        raise FileNotFoundError(f"Workspace not found: {p}")

    home = Path.home()
    skip = {"AppData", "RelayAI", ".vscode", ".cache", "node_modules", "__pycache__", "venv", ".venv"}
    for root, dirs, files in os.walk(home):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        if "cera.py" in files:
            return str(Path(root).resolve())
    raise FileNotFoundError("Could not auto-locate cera.py. Pass --workspace <path> explicitly.")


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


def send_message(page, text: str, image_path: str = None):
    page.bring_to_front()

    if image_path and os.path.exists(image_path):
        print(f"[UPLOAD] Attaching {image_path}...", flush=True)
        file_input = page.locator('input[type="file"]').first
        file_input.set_input_files(image_path)
        time.sleep(2.5)

    print("[SENDING] Typing into ChatGPT composer...", flush=True)
    composer = page.locator('#prompt-textarea, div[contenteditable="true"]').locator("visible=true").first
    composer.wait_for(state="visible", timeout=10000)
    composer.click()
    time.sleep(0.15)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.insert_text(text)
    time.sleep(0.4)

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
    print("[SENT] Waiting for ChatGPT reply...", flush=True)


def wait_for_reply(page, prev_turn: dict, timeout_s: int = 240) -> str:
    prev_id = prev_turn.get("id", "")
    prev_text = prev_turn.get("text", "")
    deadline = time.time() + timeout_s

    last_text = ""
    stable_ticks = 0

    while time.time() < deadline:
        turn = get_last_assistant_turn(page)
        curr_id = turn.get("id", "")
        curr_text = turn.get("text", "")
        generating = is_generating(page)

        is_new = bool(curr_text) and ((curr_id != prev_id) or (curr_text != prev_text))

        if is_new and not generating:
            if curr_text == last_text:
                stable_ticks += 1
                if stable_ticks >= 3:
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


def run_ps(command: str, workspace: str, timeout_s: int = 240) -> str:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    result = f"EXIT_CODE: {proc.returncode}\n"
    if out:
        result += f"STDOUT:\n{out[-6000:]}\n"
    if err:
        result += f"STDERR:\n{err[-3000:]}\n"
    if not out and not err:
        result += "(no output)\n"
    return result


def take_screenshot(out_path: Path) -> str:
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
        f"$bmp.Save('{str(out_path)}'); $g.Dispose(); $bmp.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    return str(out_path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cdp", default="http://127.0.0.1:9222")
    parser.add_argument("--chat-url", default="6b17992f-47e8-83e8-a791-26eacc0ed265")
    parser.add_argument("--workspace", default="")
    parser.add_argument("--max-steps", type=int, default=90)
    args = parser.parse_args()

    workspace = find_cera_workspace(args.workspace)
    print(f"[WORKSPACE] {workspace}", flush=True)

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(args.cdp)
        page = find_chatgpt_page(browser, args.chat_url)
        if not page:
            print("[ERROR] ChatGPT tab not found in Chrome CDP.", flush=True)
            sys.exit(1)

        print(f"[CONNECTED] {page.title()} | {page.url}", flush=True)

        while is_generating(page):
            time.sleep(0.5)

        latest = get_last_assistant_turn(page)
        pending_action = parse_action(latest.get("text", ""))
        if pending_action and pending_action.get("action") == "done":
            pending_action = None

        next_msg = RESUME_HANDSHAKE.format(workspace=workspace)
        next_img = None

        for step in range(1, args.max_steps + 1):
            print(f"\n--- STEP {step}/{args.max_steps} ---", flush=True)

            if step == 1 and pending_action:
                reply = latest["text"]
                action = pending_action
                print(f"[PICKUP] Executing pending chat command:\n{reply}\n", flush=True)
            else:
                prev = get_last_assistant_turn(page)
                send_message(page, next_msg, image_path=next_img)
                next_img = None
                reply = wait_for_reply(page, prev)
                print(f"[CHATGPT]\n{reply}\n", flush=True)
                action = parse_action(reply)

            if not action:
                print("[WARN] Non-JSON reply. Enforcing JSON format...", flush=True)
                next_msg = (
                    'Invalid format. Reply with ONLY a single JSON object: '
                    '{"action": "cmd", "command": "..."} or {"action": "screenshot"} or {"action": "done", "summary": "..."}'
                )
                continue

            kind = action.get("action")
            if kind == "done":
                print(f"[DONE] {action.get('summary', '')}", flush=True)
                break
            elif kind == "cmd":
                cmd = action.get("command", "").strip()
                print(f"[EXEC] {cmd}", flush=True)
                output = run_ps(cmd, workspace)
                print(output, flush=True)
                next_msg = f"[COMMAND OUTPUT]\n{output}\nRespond with next JSON action."
            elif kind == "screenshot":
                shot_path = Path("screenshots") / f"chatgpt_step_{step}.png"
                shot_path.parent.mkdir(exist_ok=True)
                take_screenshot(shot_path)
                print(f"[SCREENSHOT] {shot_path}", flush=True)
                next_img = str(shot_path.resolve())
                next_msg = "[SCREENSHOT ATTACHED] Analyze it and respond with next JSON action."
            else:
                next_msg = f'Unknown action "{kind}". Use "cmd", "screenshot", or "done".'


if __name__ == "__main__":
    main()
