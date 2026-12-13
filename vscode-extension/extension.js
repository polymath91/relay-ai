const vscode = require("vscode");
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");

const RELAY_SCRIPT =
  process.env.RELAY_AI_SCRIPT ||
  path.resolve(__dirname, "..", "relay.py");

class RelayViewProvider {
  constructor(context) {
    this.context = context;
    this.view = null;
    this.activeProc = null;
  }

  resolveWebviewView(webviewView) {
    this.view = webviewView;
    webviewView.webview.options = { enableScripts: true };
    webviewView.webview.html = this.getHtml();

    const workspacePath = this.getWorkspacePath();
    this.post({ type: "workspace", path: workspacePath || "No folder open in VS Code" });

    webviewView.webview.onDidReceiveMessage((msg) => {
      if (msg.type === "start") {
        this.startBuild(msg.prompt, msg.verifyCmd);
      } else if (msg.type === "stop") {
        this.stopBuild();
      } else if (msg.type === "rollback") {
        this.rollbackProject();
      }
    });
  }

  getWorkspacePath() {
    const folders = vscode.workspace.workspaceFolders;
    return folders && folders.length > 0 ? folders[0].uri.fsPath : "";
  }

  post(payload) {
    if (this.view) {
      this.view.webview.postMessage(payload);
    }
  }

  startBuild(promptText, verifyCmd) {
    const projectDir = this.getWorkspacePath();
    if (!projectDir) {
      vscode.window.showErrorMessage("Relay AI: Open a project folder in VS Code first!");
      return;
    }
    if (!promptText || !promptText.trim()) {
      vscode.window.showWarningMessage("Relay AI: Enter what you want to build first.");
      return;
    }
    if (!fs.existsSync(RELAY_SCRIPT)) {
      vscode.window.showErrorMessage(`Relay AI engine not found at ${RELAY_SCRIPT}`);
      return;
    }

    this.stopBuild();
    this.post({ type: "clear" });
    this.post({ type: "status", state: "running", text: "Stage 1: Opening Chrome & designing PLAN.md..." });

    const args = ["-u", RELAY_SCRIPT, "--project", projectDir, "--prompt", promptText.trim(), "--json-events"];
    if (verifyCmd && verifyCmd.trim()) {
      args.push("--verify-cmd", verifyCmd.trim());
    }

    const proc = spawn("python", args, { cwd: path.dirname(RELAY_SCRIPT) });
    this.activeProc = proc;

    let buffer = "";
    proc.stdout.on("data", (chunk) => {
      buffer += chunk.toString("utf8");
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() || "";

      for (const line of lines) {
        if (line.startsWith("RELAY_EVENT:")) {
          try {
            const ev = JSON.parse(line.slice("RELAY_EVENT:".length));
            if (ev.event === "login_required") {
              this.post({ type: "status", state: "login", text: ev.message });
              vscode.window.showInformationMessage(ev.message);
            } else if (ev.event === "done") {
              this.post({ type: "status", state: "done", text: ev.message });
              vscode.window.showInformationMessage("Relay AI: " + ev.message);
            } else if (ev.event === "error") {
              this.post({ type: "status", state: "error", text: ev.message });
            } else {
              this.post({ type: "status", state: "running", text: ev.message });
            }
            this.post({ type: "log", line: `[${ev.event.toUpperCase()}] ${ev.message}` });
          } catch (_) {
            this.post({ type: "log", line });
          }
        } else if (line.trim()) {
          this.post({ type: "log", line });
        }
      }
    });

    proc.stderr.on("data", (chunk) => {
      const errText = chunk.toString("utf8").trim();
      if (errText) {
        this.post({ type: "log", line: `[STDERR] ${errText}` });
      }
    });

    proc.on("close", (code) => {
      this.activeProc = null;
      this.post({ type: "finished", code });
    });
  }

  stopBuild() {
    if (this.activeProc) {
      if (process.platform === "win32") { spawn("taskkill", ["/F", "/T", "/PID", String(this.activeProc.pid)]); } else { this.activeProc.kill(); }
      this.activeProc = null;
      this.post({ type: "status", state: "idle", text: "Stopped by user." });
      this.post({ type: "log", line: "[STOPPED] Execution halted." });
    }
  }

  rollbackProject() {
    const projectDir = this.getWorkspacePath();
    if (!projectDir) return;
    const proc = spawn("python", ["-u", RELAY_SCRIPT, "--project", projectDir, "--rollback-last"], {
      cwd: path.dirname(RELAY_SCRIPT),
    });
    proc.stdout.on("data", (d) => this.post({ type: "log", line: d.toString("utf8").trim() }));
    proc.on("close", () => {
      this.post({ type: "status", state: "idle", text: "Rolled back to last clean Git checkpoint." });
      vscode.window.showInformationMessage("Relay AI: Project reverted to previous checkpoint.");
    });
  }

  getHtml() {
    return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<style>
  body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); padding: 12px; margin: 0; }
  h2 { margin: 0 0 6px 0; font-size: 15px; letter-spacing: 0.5px; }
  .ws { font-size: 11px; opacity: 0.8; margin-bottom: 10px; word-break: break-all; }
  textarea, input {
    width: 100%; box-sizing: border-box;
    background: var(--vscode-input-background); color: var(--vscode-input-foreground);
    border: 1px solid var(--vscode-input-border); border-radius: 4px;
    padding: 8px; font-family: inherit; font-size: 12px; margin-bottom: 8px;
  }
  textarea { min-height: 92px; resize: vertical; }
  .row { display: flex; gap: 6px; margin-bottom: 10px; }
  button {
    flex: 1; padding: 8px 10px; border: none; border-radius: 4px; cursor: pointer;
    font-weight: 600; font-size: 12px;
    background: var(--vscode-button-background); color: var(--vscode-button-foreground);
  }
  button:hover { background: var(--vscode-button-hoverBackground); }
  button.secondary { background: var(--vscode-button-secondaryBackground); color: var(--vscode-button-secondaryForeground); }
  .banner {
    padding: 8px 10px; border-radius: 4px; font-size: 12px; margin-bottom: 10px;
    background: var(--vscode-editorWidget-background); border-left: 3px solid #3b82f6;
  }
  .banner.login { border-left-color: #f59e0b; font-weight: 600; }
  .banner.done { border-left-color: #10b981; font-weight: 600; }
  .banner.error { border-left-color: #ef4444; }
  pre {
    background: var(--vscode-terminal-background, #111); color: var(--vscode-terminal-foreground, #ddd);
    padding: 8px; border-radius: 4px; font-size: 11px; max-height: 340px;
    overflow-y: auto; white-space: pre-wrap; word-break: break-word;
  }
</style>
</head>
<body>
  <h2>RELAY AI</h2>
  <div class="ws" id="ws">Workspace: detecting...</div>
  <textarea id="prompt" placeholder="What do you want to build? (ChatGPT will write PLAN.md, build each phase, test, and verify)"></textarea>
  <input id="verify" type="text" placeholder="Optional global test command (e.g., pytest or npm test)" />
  <div class="row">
    <button id="sendBtn">Plan, Build &amp; Test</button>
    <button id="stopBtn" class="secondary">Stop</button>
  </div>
  <div class="row">
    <button id="undoBtn" class="secondary">Undo Last Phase (Git Rollback)</button>
  </div>
  <div class="banner" id="status">Ready. Type a prompt and click Plan, Build &amp; Test.</div>
  <pre id="logs">Waiting to start...</pre>

<script>
  const vscode = acquireVsCodeApi();
  const statusEl = document.getElementById("status");
  const logsEl = document.getElementById("logs");

  document.getElementById("sendBtn").onclick = () => {
    vscode.postMessage({
      type: "start",
      prompt: document.getElementById("prompt").value,
      verifyCmd: document.getElementById("verify").value
    });
  };
  document.getElementById("stopBtn").onclick = () => vscode.postMessage({ type: "stop" });
  document.getElementById("undoBtn").onclick = () => vscode.postMessage({ type: "rollback" });

  window.addEventListener("message", (event) => {
    const msg = event.data;
    if (msg.type === "workspace") {
      document.getElementById("ws").textContent = "Workspace: " + msg.path;
    } else if (msg.type === "clear") {
      logsEl.textContent = "";
    } else if (msg.type === "status") {
      statusEl.className = "banner " + (msg.state || "");
      statusEl.textContent = msg.text;
    } else if (msg.type === "log") {
      logsEl.textContent += msg.line + "\\n";
      logsEl.scrollTop = logsEl.scrollHeight;
    }
  });
</script>
</body>
</html>`;
  }
}

function activate(context) {
  const provider = new RelayViewProvider(context);
  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider("relayAi.panel", provider, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.commands.registerCommand("relayAi.openPanel", () => {
      vscode.commands.executeCommand("workbench.view.extension.relay-ai-sidebar");
    }),
    vscode.commands.registerCommand("relayAi.rollbackLast", () => {
      provider.rollbackProject();
    })
  );
}

function deactivate() {}

module.exports = { activate, deactivate };

