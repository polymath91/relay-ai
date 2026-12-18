# Relay AI v3.0

**Browser-connected autonomous coding orchestration framework** that turns an existing authenticated ChatGPT web session (via Chrome CDP and Playwright) into an iterative, checkpointed local software-building loop — with no separate model API key required.

> **Disclaimer & Responsible Use**
> - **No separate API key does not mean unlimited or guaranteed free usage.** Relay AI operates through your existing ChatGPT web session and remains subject to your account tier, rate limits, and platform availability.
> - **An existing authenticated browser session is required.** You must sign in to ChatGPT in the Chrome CDP browser profile yourself.
> - **Browser automation may be affected by website changes.** UI updates to `chatgpt.com` can alter DOM selectors or session behavior.
> - **Comply with applicable terms.** Users must comply with OpenAI / ChatGPT terms of service and usage limits.
> - **Autonomous command execution modifies local files.** Relay AI executes shell commands and file writes inside the target project directory; review generated code and use Git checkpoints responsibly.
> - **Never commit or share browser authentication data.** Keep `.chrome-profile/`, `cookies.json`, `storage_state.json`, and local session files private.

---

## Problem Statement

Copy-pasting prompts, code blocks, and terminal errors between a browser chat window and a local IDE breaks flow, loses context, and makes multi-file projects tedious to build and verify. Relay AI bridges that gap locally: it connects to your authenticated Chrome session over the Chrome DevTools Protocol (CDP), feeds project context and structured prompts to ChatGPT, executes returned file and shell actions in your workspace, verifies each phase independently, and saves Git checkpoints along the way.

---

## Key Features

- **5-Stage Autonomous Lifecycle (`PLAN → BUILD → TEST → POLISH → REPORT`)**: Generates `PLAN.md`, builds and verifies each phase sequentially, runs a final end-to-end audit, supports interactive post-build revisions, and prints a telemetry summary.
- **Monster TUI (`rich`)**: Terminal interface with an ASCII banner, phase HUD, color-coded event badges (`PLANNER`, `EXECUTE`, `FILE I/O`, `GIT SAVE`, `AUTH GATE`, etc.), live command output streaming, ready card, and final mission report.
- **Project Hub (`project_picker.py`)**: Interactive 4-option launcher with project history (`~/.relay_history.json` + `~/RelayProjects`), native folder picker, and last-session resume.
- **Anti-Hang Execution Engine**:
  - Writes shell commands to temporary `.relay_cmd_<pid>.ps1` (Windows) or `.relay_cmd_<pid>.sh` (POSIX) scripts to avoid Windows `WinError 206` command-length limits.
  - Direct `write_file`, `write_files`, and `read_file` JSON actions with workspace path-traversal protection.
  - Blocks foreground dev servers (e.g., `npm start`, `vite`, `next dev`, `flask run`, `uvicorn`, `python -m http.server`) before launch (`EXIT_CODE: 125`).
  - **45-second idle timeout** (`--idle-timeout`) and **120-second hard timeout** (`--cmd-timeout`) with full process-tree termination.
  - **Circuit breaker**: Automatically rolls back to the phase checkpoint if the exact same failing command repeats twice.
  - **PID workspace locking** (`.relay.lock`) to prevent concurrent Relay AI runs in the same folder.
  - **Automatic Git checkpoints** (`VersionGuard`) with `--rollback-last` recovery.
- **VS Code Sidebar Extension (`vscode-extension/`)**: Run builds, stream structured `RELAY_EVENT:` logs, stop active runs, and trigger Git rollbacks directly from the VS Code Activity Bar.

---

## Architecture

```mermaid
flowchart TD
    U[Developer / Terminal / VS Code] -->|"relay CLI or Sidebar"| R[relay.py Orchestrator]
    R -->|"Interactive Hub"| P[project_picker.py]
    R -->|"Parse & Tick Phases"| M[plan_parser.py / PLAN.md]
    R -->|"Workspace Snapshot"| V[vscode_context.py]
    R -->|"Git Checkpoints & Rollback"| G[version_guard.py]
    R -->|"CDP Connection :9222"| B[browser_session.py / Chrome]
    B <-->|"Authenticated Web Session"| C[ChatGPT Web UI]
    R -->|"Temp .ps1/.sh + Timeouts"| E[Anti-Hang Shell & File Engine]
    E -->|"Read / Write / Test"| W[Target Project Workspace]
```

### Autonomous Development Lifecycle

1. **PLAN (`STAGE 1 • ARCHITECT`)**: Inspects the workspace (`build_project_snapshot`) and asks ChatGPT to design `PLAN.md` with discrete phases, declared files, and verification commands.
2. **BUILD (`STAGE 2 • PHASE ...`)**: Creates a pre-phase Git checkpoint, sends phase instructions to ChatGPT, and executes returned JSON actions (`write_file`, `write_files`, `read_file`, `cmd`, `rollback`, `phase_done`).
3. **TEST (Verification Gate + `STAGE 3 • FINAL AUDIT`)**: Runs `--verify-cmd` or the phase `Verify:` command plus built-in syntax sanity checks (`python -m py_compile` / `node --check`), marks completed phases `[x]` in `PLAN.md`, and performs a final end-to-end audit.
4. **POLISH (`STAGE 4 • REVISION`)**: Enters an interactive post-build revision loop in the same workspace and ChatGPT conversation so you can request refinements without starting over (skipped with `--no-review` or `--json-events`).
5. **REPORT (`STAGE 5`)**: Saves session state and displays the final mission report (duration, phases completed, revisions, retries, rebuilds, commands run, files written, and final checkpoint).

---

## Repository Structure

```text
relay_ai/
├── .github/
│   └── workflows/
│       └── ci.yml           # Syntax checks and safe safeguard/parser CI
├── relay.py                 # Main orchestrator, Monster TUI, anti-hang engine, CLI
├── project_picker.py        # 4-option Project Hub, history, native folder picker
├── plan_parser.py           # Markdown PLAN.md parser and phase completion tracker
├── browser_session.py       # Chrome CDP launcher and ChatGPT session readiness checks
├── version_guard.py         # Automatic Git checkpointing and rollback manager
├── vscode_context.py        # VS Code recent workspace reader and project snapshotter
├── context_reader.py        # AST-based Python symbol reader for tracked files
├── install.ps1              # Windows PowerShell dependency installer & `relay` alias
├── start-browser.ps1        # Helper script to launch Chrome with CDP enabled
├── requirements.txt         # Runtime Python dependencies (playwright, rich)
├── SECURITY.md              # Security policy, vulnerability reporting & safeguards
├── LICENSE                  # MIT License
├── .gitignore               # Exclusions for profiles, logs, secrets, and archives
└── vscode-extension/        # VS Code sidebar extension (v3.0.1)
    ├── extension.js
    ├── package.json
    └── media/
```

---

## System Requirements

- **OS**: Windows 10/11 (primary target; PowerShell, Windows Explorer picker, `taskkill` process-tree cleanup). POSIX (`bash` / `os.killpg`) paths are also present in `relay.py`, though primary testing and `install.ps1` target Windows.
- **Python**: 3.10 or newer
- **Browser**: Google Chrome (for Chrome DevTools Protocol on `127.0.0.1:9222`)
- **Git**: Required for automatic checkpoints and `--rollback-last`
- **Node.js / VS Code** *(optional)*: Required only if using or packaging `vscode-extension/`

---

## Installation

### 1. Clone the repository

```powershell
git clone https://github.com/polymath91/relay-ai.git
cd relay-ai
```

### 2. Install via PowerShell (`install.ps1`)

```powershell
.\install.ps1
```

`install.ps1`:
- Checks that `python` (or `py`) is available on `PATH`.
- Installs dependencies from `requirements.txt` (`playwright>=1.48.0`, `rich>=13.7.0`).
- Registers a global `relay` function in your PowerShell `$PROFILE` (idempotently, preserving existing profile content).

### Manual installation

```powershell
python -m pip install --upgrade -r requirements.txt
python relay.py --help
```

---

## Chrome CDP Configuration

Relay AI connects to Chrome over `http://127.0.0.1:9222` (configurable with `--cdp`).

- When you run `relay`, `browser_session.py` checks if CDP is already listening on port `9222`.
- If not, it launches Google Chrome with `--remote-debugging-port=9222` and `--user-data-dir=<repo>/.chrome-profile` opening `https://chatgpt.com/`.
- Sign in to your ChatGPT account in that Chrome window on first run. Subsequent runs reuse `.chrome-profile/`.

---

## Quick-Start Examples

Launch the interactive Project Hub:

```powershell
relay
```

Start a new project directly from the CLI:

```powershell
relay --project "C:\Projects\my-app" --prompt "Build a FastAPI task manager with pytest tests" --verify-cmd "pytest"
```

Resume the last interrupted session:

```powershell
relay --resume
```

---

## Project Hub (`project_picker.py`)

Running `relay` without `--prompt`, `--resume`, or `--edit` opens the interactive launcher with four options:

1. **Start a New Project** — Auto-creates a slugged folder under `~/RelayProjects`.
2. **Open Previous Project (History)** — Lists known projects from `~/.relay_history.json` and `~/RelayProjects` with live `PLAN.md` phase status.
3. **Browse Folder (Windows Explorer)** — Opens a native folder picker (Tkinter `filedialog`, with PowerShell `FolderBrowserDialog` fallback on Windows) or accepts a pasted path.
4. **Resume Last Session** — Shown when `~/.relay_last_session.json` points to an existing workspace.

You can also type a project idea directly at the menu prompt to start a new project immediately.

---

## CLI Reference

| Flag | Description |
| :--- | :--- |
| `--resume` | Resume the last interrupted Relay AI session (`~/.relay_last_session.json`). |
| `--edit` | Open an existing project directly in the post-build revision loop (Stage 4). |
| `--plan <path>` | Use an existing `PLAN.md` file instead of generating a new plan. |
| `--rollback-last` | Roll back the target `--project` to its latest Relay AI Git checkpoint and exit. |
| `--verify-cmd <cmd>` | Global verification command executed during phase gates and final audit. |
| `--project <dir>` | Target project folder path. |
| `--prompt <text>` | Project goal prompt. |
| `--chat-url <url>` | Existing ChatGPT conversation URL or ID. |
| `--cdp <url>` | Chrome remote debugging URL (default: `http://127.0.0.1:9222`). |
| `--idle-timeout <sec>` | Max seconds of zero output before killing a command (default: `45`). |
| `--cmd-timeout <sec>` | Max total seconds per command (default: `120`). |
| `--no-auto-version` | Disable automatic Git checkpoints. |
| `--no-review` | Skip the interactive post-build revision prompt. |
| `--json-events` | Emit `RELAY_EVENT:` JSON lines for the VS Code extension. |
| `--max-steps <n>` | Maximum action steps per stage/phase (default: `40`). |

---

## VS Code Extension Setup

The sidebar extension lives in `vscode-extension/` (`package.json` version `3.0.1`).

### Locating `relay.py`

`vscode-extension/extension.js` resolves the Relay orchestrator using:

```javascript
const RELAY_SCRIPT =
  process.env.RELAY_AI_SCRIPT ||
  path.resolve(__dirname, "..", "relay.py");
```

- **In development** (opening `vscode-extension/` directly from the cloned repository): `path.resolve(__dirname, "..", "relay.py")` automatically finds `relay.py` in the parent folder.
- **When packaged/installed elsewhere**: Set the `RELAY_AI_SCRIPT` environment variable to the absolute path of `relay.py` before launching VS Code.

### Running in Extension Development Host

1. Open `vscode-extension/` in VS Code.
2. Press `F5` to launch an Extension Development Host window.
3. Open a target workspace folder, click the **Relay AI** icon in the Activity Bar, enter your prompt and optional verify command, and click **Plan, Build & Test**.

---

## Historical Demonstration (Unverified)

- **Neon Overdrive**: Reported as a 3D Three.js WebGL game built autonomously across seven development phases with 65/65 passing tests.
- *Verification note*: This demonstration is **historical and unverified** within this repository — no Neon Overdrive source files, test logs, or run transcripts are included here.

---

## Security & Privacy Considerations

- `.chrome-profile/`, `user-data/`, `storage_state.json`, `cookies.json`, `.env*`, `*.pem`, `*.key`, `credentials.json`, `secrets.json`, `.relay.log`, `.relay.lock`, `.relay_state.json`, `.relay_session.json`, `.relay_checkpoints.json`, `.relay_cmd_*`, and `.relay_shot_*` are excluded by `.gitignore`.
- `execute_file_action()` enforces workspace containment via `_safe_resolve_inside()` so model-issued file writes cannot escape the target project directory.
- `run_shell_streaming()` enforces `is_unsafe_shell_command()` and `is_blocking_server_command()` before execution to block destructive system/root commands, direct access to sensitive credential/profile files, and hanging foreground servers.
- See [SECURITY.md](SECURITY.md) for the full security policy and vulnerability reporting process.
- Do not run Relay AI against untrusted repositories or sensitive system directories.

---

## Known Limitations

- Relies on ChatGPT web DOM selectors in `relay.py` and `browser_session.py`, which may break if `chatgpt.com` changes its frontend markup.
- Foreground interactive servers are intentionally blocked (`EXIT_CODE: 125`); tests must be finite and non-interactive.
- `install.ps1` and `start-browser.ps1` are Windows PowerShell scripts; macOS/Linux users should install dependencies via `pip install -r requirements.txt` and launch Chrome with `--remote-debugging-port=9222`.

---

## Troubleshooting

- **Chrome CDP connection timeout**: Ensure no other Chrome instance is locking the same `--user-data-dir`, or start Chrome manually with `--remote-debugging-port=9222`.
- **Auth gate / login required**: Sign in to `https://chatgpt.com/` in the opened Chrome window and ensure the message composer is visible.
- **Command timed out (`EXIT_CODE: 124`)**: Increase `--idle-timeout` or `--cmd-timeout`, or pass non-interactive flags to test commands.

---

## Contributing

1. Fork the repository and create a feature branch.
2. Keep changes focused and verify syntax (`python -m py_compile`, `node --check`).
3. Ensure `.gitignore` exclusions are respected and no personal paths, logs, or credentials are committed.
4. Open a Pull Request describing your changes and verification steps.

---

## License & Author

- **License**: [MIT License](LICENSE)
- **Author**: Nihar Thatikonda ([polymath91](https://github.com/polymath91))
- **Repository**: https://github.com/polymath91/relay-ai

### Ubuntu & Linux Server Setup

```bash
git clone [https://github.com/polymath91/relay-ai.git](https://github.com/polymath91/relay-ai.git)
cd relay-ai
chmod +x install.sh
./install.sh
source ~/.bashrc
relay
```

For headless Ubuntu servers (no GUI), run `relay --headless` or `xvfb-run -a relay`.

