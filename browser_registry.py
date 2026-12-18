import glob
import json
import os
import platform
import shutil
import signal
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Optional

from rich import box
from rich.markup import escape
from rich.table import Table

CONFIG_FILE = Path.home() / ".relay_config.json"

BROWSER_SPECS = [
    {"id": "chrome", "name": "Google Chrome", "engine": "cdp",
     "win_paths": [r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe", r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe", r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"],
     "win_reg": ["chrome.exe"],
     "mac_paths": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
     "linux_bins": ["google-chrome", "google-chrome-stable"]},
    {"id": "edge", "name": "Microsoft Edge", "engine": "cdp",
     "win_paths": [r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe", r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe", r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"],
     "win_reg": ["msedge.exe"],
     "mac_paths": ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "~/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
     "linux_bins": ["microsoft-edge", "microsoft-edge-stable"]},
    {"id": "brave", "name": "Brave Browser", "engine": "cdp",
     "win_paths": [r"%PROGRAMFILES%\BraveSoftware\Brave-Browser\Application\brave.exe", r"%PROGRAMFILES(X86)%\BraveSoftware\Brave-Browser\Application\brave.exe", r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"],
     "win_reg": ["brave.exe"],
     "mac_paths": ["/Applications/Brave Browser.app/Contents/MacOS/Brave Browser", "~/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"],
     "linux_bins": ["brave-browser", "brave-browser-stable", "brave"]},
    {"id": "opera", "name": "Opera", "engine": "cdp",
     "win_paths": [r"%LOCALAPPDATA%\Programs\Opera\opera.exe", r"%PROGRAMFILES%\Opera\opera.exe", r"%LOCALAPPDATA%\Programs\Opera\launcher.exe"],
     "win_reg": ["opera.exe"],
     "mac_paths": ["/Applications/Opera.app/Contents/MacOS/Opera"],
     "linux_bins": ["opera"]},
    {"id": "operagx", "name": "Opera GX", "engine": "cdp",
     "win_paths": [r"%LOCALAPPDATA%\Programs\Opera GX\opera.exe", r"%LOCALAPPDATA%\Programs\Opera GX\launcher.exe"],
     "win_reg": [],
     "mac_paths": ["/Applications/Opera GX.app/Contents/MacOS/Opera"],
     "linux_bins": ["opera-gx"]},
    {"id": "vivaldi", "name": "Vivaldi", "engine": "cdp",
     "win_paths": [r"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe", r"%PROGRAMFILES%\Vivaldi\Application\vivaldi.exe"],
     "win_reg": ["vivaldi.exe"],
     "mac_paths": ["/Applications/Vivaldi.app/Contents/MacOS/Vivaldi"],
     "linux_bins": ["vivaldi", "vivaldi-stable"]},
    {"id": "arc", "name": "Arc Browser", "engine": "cdp",
     "win_paths": [r"%LOCALAPPDATA%\Microsoft\WindowsApps\Arc.exe"],
     "win_reg": [],
     "mac_paths": ["/Applications/Arc.app/Contents/MacOS/Arc"],
     "linux_bins": []},
    {"id": "chromium", "name": "Chromium", "engine": "cdp",
     "win_paths": [r"%LOCALAPPDATA%\Chromium\Application\chrome.exe", r"%PROGRAMFILES%\Chromium\Application\chrome.exe"],
     "win_reg": [],
     "mac_paths": ["/Applications/Chromium.app/Contents/MacOS/Chromium"],
     "linux_bins": ["chromium", "chromium-browser"]},
    {"id": "firefox", "name": "Mozilla Firefox", "engine": "firefox",
     "win_paths": [r"%PROGRAMFILES%\Mozilla Firefox\firefox.exe", r"%PROGRAMFILES(X86)%\Mozilla Firefox\firefox.exe", r"%LOCALAPPDATA%\Mozilla Firefox\firefox.exe"],
     "win_reg": ["firefox.exe"],
     "mac_paths": ["/Applications/Firefox.app/Contents/MacOS/firefox", "~/Applications/Firefox.app/Contents/MacOS/firefox"],
     "linux_bins": ["firefox"]},
]


def is_headless_environment() -> bool:
    """Return True only when explicitly requested via RELAY_HEADLESS=1 or on a display-less Linux server."""
    if os.environ.get("RELAY_HEADLESS", "").strip().lower() in ("1", "true", "yes"):
        return True
    if platform.system().lower() == "linux":
        if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            return True
    return False


def load_relay_config() -> dict:
    if CONFIG_FILE.is_file():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_relay_config(updates: dict) -> dict:
    cfg = load_relay_config()
    cfg.update(updates)
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass
    return cfg


def _lookup_win_reg(exe_name: str) -> Optional[str]:
    if os.name != "nt":
        return None
    try:
        import winreg
        subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    if val:
                        cleaned = os.path.expandvars(val.strip().strip('"'))
                        if Path(cleaned).is_file():
                            return str(Path(cleaned).resolve())
            except OSError:
                continue
    except Exception:
        pass
    return None


def _find_browser_exe(spec: dict) -> Optional[str]:
    sys_name = platform.system().lower()
    if sys_name == "windows":
        for raw in spec.get("win_paths", []):
            exp = os.path.expandvars(raw)
            if "%" not in exp and Path(exp).is_file():
                return str(Path(exp).resolve())
        for reg_exe in spec.get("win_reg", []):
            hit = _lookup_win_reg(reg_exe) or shutil.which(reg_exe)
            if hit and Path(hit).is_file():
                return str(Path(hit).resolve())
        return None
    if sys_name == "darwin":
        for raw in spec.get("mac_paths", []):
            exp = os.path.expanduser(raw)
            if Path(exp).is_file():
                return str(Path(exp).resolve())
        return None
    for b in spec.get("linux_bins", []):
        hit = shutil.which(b)
        if hit and Path(hit).is_file():
            return str(Path(hit).resolve())
        for pref in ("/usr/bin", "/usr/local/bin", "/snap/bin"):
            cand = Path(pref) / b
            if cand.is_file():
                return str(cand.resolve())
    return None


def _find_playwright_chromium() -> Optional[str]:
    """Detect Playwright-managed Chromium (especially useful on Ubuntu Server after ./install.sh)."""
    sys_name = platform.system().lower()
    patterns = []
    if sys_name == "linux":
        base = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or str(Path.home() / ".cache" / "ms-playwright")
        patterns = [
            f"{base}/chromium-*/chrome-linux/chrome",
            f"{base}/chromium-*/chrome-linux64/chrome",
        ]
    elif sys_name == "darwin":
        base = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or str(Path.home() / "Library" / "Caches" / "ms-playwright")
        patterns = [f"{base}/chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"]
    elif sys_name == "windows":
        base = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.expandvars(r"%LOCALAPPDATA%\ms-playwright")
        patterns = [f"{base}\\chromium-*\\chrome-win*\\chrome.exe"]

    for pat in patterns:
        matches = sorted(glob.glob(pat), reverse=True)
        for m in matches:
            if Path(m).is_file():
                return str(Path(m).resolve())
    return None


def detect_installed_browsers() -> list[dict]:
    found, seen = [], set()
    for spec in BROWSER_SPECS:
        exe = _find_browser_exe(spec)
        if exe:
            norm = exe.lower() if os.name == "nt" else exe
            if norm not in seen:
                seen.add(norm)
                found.append({"id": spec["id"], "name": spec["name"], "engine": spec["engine"], "path": exe})

    pw_chrome = _find_playwright_chromium()
    if pw_chrome:
        norm = pw_chrome.lower() if os.name == "nt" else pw_chrome
        if norm not in seen:
            seen.add(norm)
            found.append({"id": "playwright-chromium", "name": "Playwright Chromium", "engine": "cdp", "path": pw_chrome})
    return found


def get_profile_dir_for_browser(browser_id: str, base_dir: Optional[Path] = None) -> Path:
    root = (base_dir or Path(__file__).resolve().parent) / ".chrome-profile"
    bid = (browser_id or "chrome").lower().strip()
    target = root if bid in ("chrome", "playwright-chromium") else (root / bid)
    target.mkdir(parents=True, exist_ok=True)
    return target


def apply_browser_env(browser: dict) -> dict:
    os.environ["RELAY_BROWSER_ID"] = browser.get("id", "chrome")
    os.environ["RELAY_BROWSER_NAME"] = browser.get("name", "Google Chrome")
    os.environ["RELAY_BROWSER_PATH"] = browser.get("path", "")
    os.environ["RELAY_BROWSER_ENGINE"] = browser.get("engine", "cdp")
    save_relay_config({
        "default_browser_id": browser.get("id", "chrome"),
        "default_browser_name": browser.get("name", "Google Chrome"),
        "default_browser_path": browser.get("path", ""),
        "default_browser_engine": browser.get("engine", "cdp"),
    })
    return browser


def resolve_active_browser(cli_browser: str = "") -> Optional[dict]:
    installed = detect_installed_browsers()
    raw = (cli_browser or os.environ.get("RELAY_BROWSER_ID", "")).strip()
    if raw:
        if Path(raw).is_file():
            eng = "firefox" if "firefox" in Path(raw).name.lower() else "cdp"
            return {"id": Path(raw).stem.lower(), "name": Path(raw).stem, "engine": eng, "path": str(Path(raw).resolve())}
        low = raw.lower()
        for b in installed:
            if b["id"] == low or low in b["name"].lower():
                return b
    env_path = os.environ.get("RELAY_BROWSER_PATH", "").strip()
    if env_path and Path(env_path).is_file():
        return {
            "id": os.environ.get("RELAY_BROWSER_ID", "chrome"),
            "name": os.environ.get("RELAY_BROWSER_NAME", "Browser"),
            "engine": os.environ.get("RELAY_BROWSER_ENGINE", "cdp"),
            "path": env_path,
        }
    saved_id = load_relay_config().get("default_browser_id", "")
    for b in installed:
        if b["id"] == saved_id:
            return b
    return installed[0] if installed else None


def select_browser_interactive(ui, cli_browser: str = "") -> dict:
    installed = detect_installed_browsers()
    if cli_browser:
        res = resolve_active_browser(cli_browser)
        if res:
            return apply_browser_env(res)
    saved_id = load_relay_config().get("default_browser_id", "")
    def_idx = next((i for i, b in enumerate(installed) if b["id"] == saved_id), 0)
    if not installed:
        ui.console.print("\n[bold yellow]No browser auto-detected. Paste executable path:[/]")
        ui.console.print("[bold bright_cyan]Browser path >[/] ", end="")
        manual = input().strip().strip('"').strip("'")
        if not manual or not Path(manual).is_file():
            raise FileNotFoundError("No valid browser executable found.")
        eng = "firefox" if "firefox" in Path(manual).name.lower() else "cdp"
        return apply_browser_env({"id": Path(manual).stem.lower(), "name": Path(manual).stem, "engine": eng, "path": str(Path(manual).resolve())})

    table = Table(title=f"[bold bright_cyan]DETECTED BROWSERS ({platform.system()})[/]", box=box.ROUNDED, border_style="cyan", expand=True)
    table.add_column("#", style="bold bright_cyan", width=4, justify="right")
    table.add_column("Browser", style="bold white", width=24)
    table.add_column("Engine", width=16)
    table.add_column("Executable Path", style="dim")
    for i, b in enumerate(installed, 1):
        lbl = f"{escape(b['name'])} [bold bright_green](default)[/]" if (i - 1) == def_idx else escape(b["name"])
        eb = "[cyan]Chromium CDP[/]" if b["engine"] == "cdp" else "[magenta]Firefox Native[/]"
        table.add_row(str(i), lbl, eb, escape(b["path"]))
    ui.console.print()
    ui.console.print(table)
    ui.console.print(f"[bold bright_cyan]Choose browser [1-{len(installed)}] (Enter for [{def_idx + 1}] {escape(installed[def_idx]['name'])}, or custom path) >[/] ", end="")
    raw = input().strip().strip('"').strip("'")
    if not raw:
        chosen = installed[def_idx]
    elif raw.isdigit() and 1 <= int(raw) <= len(installed):
        chosen = installed[int(raw) - 1]
    elif Path(raw).is_file():
        eng = "firefox" if "firefox" in Path(raw).name.lower() else "cdp"
        chosen = {"id": Path(raw).stem.lower(), "name": Path(raw).stem, "engine": eng, "path": str(Path(raw).resolve())}
    else:
        chosen = installed[def_idx]
    mode_tag = "HEADLESS" if is_headless_environment() else chosen["engine"].upper()
    ui.console.print(f"  [bold bright_green]Browser selected:[/] [bold white]{escape(chosen['name'])}[/] [dim]({mode_tag})[/]\n")
    return apply_browser_env(chosen)


def is_cdp_ready(port: int = 9222, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def launch_cdp_browser(browser: dict, port: int = 9222, start_url: str = "https://chatgpt.com/", base_dir: Optional[Path] = None, wait_seconds: int = 25) -> bool:
    if is_cdp_ready(port):
        return True
    exe = browser.get("path", "")
    if not exe or not Path(exe).is_file():
        raise FileNotFoundError(f"Browser executable not found: {exe}")
    prof = get_profile_dir_for_browser(browser.get("id", "chrome"), base_dir=base_dir)
    cmd = [
        exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={prof}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if platform.system().lower() == "linux":
        cmd.extend(["--no-sandbox", "--disable-dev-shm-usage"])
    if is_headless_environment():
        cmd.extend(["--headless=new", "--disable-gpu"])
    cmd.append(start_url)

    kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        kw["start_new_session"] = True
    subprocess.Popen(cmd, **kw)
    end = time.time() + wait_seconds
    while time.time() < end:
        if is_cdp_ready(port, timeout=1.0):
            return True
        time.sleep(0.5)
    return False


def kill_process_tree(pid: int) -> None:
    if not pid or pid <= 0:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return
    try:
        pgid = os.getpgid(pid)
        os.killpg(pgid, signal.SIGTERM)
        time.sleep(0.3)
        os.killpg(pgid, signal.SIGKILL)
    except Exception:
        try:
            os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
