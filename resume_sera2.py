import copy
import json
import sys
import time
from playwright.sync_api import sync_playwright
import relay_sera2_master as m

CHAT_ID = "6b17992f-47e8-83e8-a791-26eacc0ed265"
CDP_URL = "http://127.0.0.1:9222"
MAX_STEPS = 140

workspace = m.find_cera_workspace("")
state = m.load_state()
m.log(f"[RESUME] Workspace: {workspace}")
m.log(f"[RESUME] Completed milestones in state: {state.get('completed_milestones', [])}")

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp(CDP_URL)
    page = m.find_chatgpt_page(browser, CHAT_ID)
    if not page:
        m.log("[ERROR] ChatGPT tab not found in Chrome CDP. Open it in the debug Chrome window and re-run.")
        sys.exit(1)

    m.log(f"[CONNECTED] {page.title()} | {page.url}")
    while m.is_generating(page):
        time.sleep(0.5)

    resumed_first = False
    for milestone in m.MILESTONES:
        mid = milestone["id"]
        if mid in state["completed_milestones"]:
            m.log(f"[SKIP] {mid} already completed.")
            continue

        ms = copy.deepcopy(milestone)
        if not resumed_first:
            resumed_first = True
            req_phases = json.dumps(ms["phases"])
            ms["prompt"] = (
                f"[SERA 2.0 MASTER RELAY RESUMED — {mid}: {ms['title']} — WORKSPACE: {{workspace}}]\n"
                "The automated relay was paused overnight and is now reconnected. "
                "Any preview process from yesterday (including PREVIEW_PID=13656) is closed.\n"
                f"Do NOT redo already completed work in {mid}. First inspect `git status --short`, recent commits, "
                "and current workspace files to confirm where you stopped, relaunch the UI preview window if visual "
                "screenshot verification is still pending, then complete all remaining requirements, tests, "
                f"PROJECT_STATE.md updates, and clean Git commit for phases {ms['phases']}.\n\n"
                "STRICT JSON PROTOCOL (ONLY a single JSON object per reply, zero extra prose):\n"
                '- Run PowerShell in {workspace}: {"action": "cmd", "command": "<powershell command>"}\n'
                '- Request desktop screenshot: {"action": "screenshot"}\n'
                f'- ONLY when ALL phases {ms["phases"]} are verified and committed cleanly:\n'
                f'  {{"action": "done", "completed_phases": {req_phases}, "summary": "<concise verification summary>"}}\n\n'
                "Inspect the current workspace state and resume right where you left off. Send the next JSON action."
            )

        summary = m.run_milestone(page, workspace, ms, MAX_STEPS)
        state["completed_milestones"].append(mid)
        state["summaries"][mid] = summary
        m.save_state(state)
        time.sleep(3)

    m.log("\n============================================================")
    m.log("OPERATION SERA 2.0 COMPLETE — ALL 6 MILESTONES / 21 PHASES DONE!")
    for mid, s in state["summaries"].items():
        m.log(f"  * {mid}: {s}")
    m.log("============================================================")
