from browser_registry import is_headless_environment, get_profile_dir_for_browser, is_cdp_ready, launch_cdp_browser, resolve_active_browser
from chatgpt_dom_guard import dismiss_inline_edit_boxes, handle_chat_limit_if_present, locate_main_composer, safe_send_prompt
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

CHATGPT_HOME = "https://chatgpt.com/"


def find_chrome_executable() -> str:
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
    for name in ("google-chrome", "google-chrome-stable", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError("Google Chrome executable was not found on this machine.")


def is_cdp_alive(cdp_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{cdp_url}/json/version", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_chrome_cdp(cdp_url: str = "http://127.0.0.1:9222", profile_dir: str = ""):
    if is_cdp_alive(cdp_url):
        return

    chrome_exe = find_chrome_executable()
    if not profile_dir:
        profile_dir = str((Path(__file__).resolve().parent / ".chrome-profile").resolve())
    Path(profile_dir).mkdir(parents=True, exist_ok=True)

    port = cdp_url.rsplit(":", 1)[-1].split("/")[0]
    args = [
        chrome_exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        CHATGPT_HOME,
    ]
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    for _ in range(40):
        if is_cdp_alive(cdp_url):
            return
        time.sleep(0.5)
    raise RuntimeError("Timed out waiting for Google Chrome remote debugging port to start.")


def has_chatgpt_session_cookie(context) -> bool:
    try:
        cookies = context.cookies([CHATGPT_HOME, "https://chat.openai.com/"])
        for c in cookies:
            name = c.get("name", "")
            val = c.get("value", "")
            if val and (name.startswith("__Secure-next-auth.session-token") or name == "oai-sid"):
                return True
    except Exception:
        pass
    return False


def is_chatgpt_composer_ready(page) -> bool:
    try:
        if page.is_closed():
            return False
        url = page.url or ""
        if "auth.openai.com" in url or "auth0.openai.com" in url:
            return False
        return bool(page.evaluate("""() => {
            const composer = document.querySelector('#prompt-textarea, div[contenteditable="true"]');
            if (!composer || composer.offsetParent === null) return false;
            const buttons = Array.from(document.querySelectorAll('button, a'));
            const loginBtn = buttons.find(el =>
                el.offsetParent !== null &&
                /^(log in|sign up)$/i.test((el.innerText || '').trim())
            );
            return !loginBtn;
        }"""))
    except Exception:
        return False


def open_fresh_chatgpt_session(playwright_instance, cdp_url: str, emit_fn, chat_url: str = ""):
    ensure_chrome_cdp(cdp_url)
    browser = playwright_instance.chromium.connect_over_cdp(cdp_url)
    context = browser.contexts[0] if browser.contexts else browser.new_context()

    page = None
    if chat_url:
        for ctx in browser.contexts:
            for p in ctx.pages:
                if not p.is_closed() and chat_url in (p.url or ""):
                    page = p
                    break
            if page:
                break

    if page is None:
        page = context.new_page()
        target = (
            chat_url if chat_url.startswith("http")
            else f"https://chatgpt.com/c/{chat_url}" if chat_url
            else CHATGPT_HOME
        )
        page.goto(target, wait_until="domcontentloaded")

    page.bring_to_front()

    notified = False
    while True:
        cookie_ok = has_chatgpt_session_cookie(context)
        ui_ok = is_chatgpt_composer_ready(page)
        if cookie_ok and ui_ok:
            if notified:
                emit_fn("status", "ChatGPT login detected! Continuing...")
            break

        if not notified:
            notified = True
            emit_fn(
                "login_required",
                "Please log in to ChatGPT in the opened Chrome window to continue...",
            )
        time.sleep(1.5)

    if not chat_url and "/c/" in (page.url or ""):
        page.goto(CHATGPT_HOME, wait_until="domcontentloaded")
        page.locator('#prompt-textarea, div[contenteditable="true"]').locator("visible=true").first.wait_for(
            state="visible", timeout=20000
        )

    return browser, page

def connect_active_browser(playwright_obj, cdp_port: int = 9222, start_url: str = "https://chatgpt.com/"):
    b = resolve_active_browser()
    if not b:
        raise RuntimeError("No supported browser detected.")
    if b.get("engine") == "firefox":
        ctx = playwright_obj.firefox.launch_persistent_context(
            user_data_dir=str(get_profile_dir_for_browser("firefox")),
            executable_path=b["path"],
            headless=is_headless_environment(),
        )
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        if "chatgpt.com" not in (pg.url or ""):
            pg.goto(start_url, wait_until="domcontentloaded")
        return None, ctx, pg
    launch_cdp_browser(b, port=cdp_port, start_url=start_url)
    br = playwright_obj.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
    ctx = br.contexts[0] if br.contexts else br.new_context()
    pg = next((x for x in ctx.pages if "chatgpt.com" in (x.url or "")), None)
    if pg is None:
        pg = ctx.new_page()
        pg.goto(start_url, wait_until="domcontentloaded")
    return br, ctx, pg
