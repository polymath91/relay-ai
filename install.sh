#!/usr/bin/env bash
set -euo pipefail

echo "Installing Relay AI v3.3.0 on Ubuntu / Linux..."

if ! command -v python3 >/dev/null 2>&1 || ! command -v git >/dev/null 2>&1; then
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update
        sudo apt-get install -y python3 python3-pip python3-venv git
    else
        echo "[ERROR] Please install python3, pip, venv, and git first."
        exit 1
    fi
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

if [ ! -d ".venv" ]; then
    echo "Creating virtual environment (.venv)..."
    python3 -m venv .venv
fi

"$REPO_ROOT/.venv/bin/python3" -m pip install --upgrade pip
"$REPO_ROOT/.venv/bin/python3" -m pip install -r requirements.txt

echo "Installing Playwright Chromium and Linux system libraries..."
"$REPO_ROOT/.venv/bin/python3" -m playwright install chromium
"$REPO_ROOT/.venv/bin/python3" -m playwright install-deps chromium || true

if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
    if ! command -v xvfb-run >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
        echo "Headless Linux server detected. Installing xvfb..."
        sudo apt-get update && sudo apt-get install -y xvfb
    fi
fi

for RC_FILE in "$HOME/.bashrc" "$HOME/.zshrc"; do
    if [ -f "$RC_FILE" ]; then
        if ! grep -q ">>> Relay AI CLI >>>" "$RC_FILE"; then
            cat <<EOF >> "$RC_FILE"

# >>> Relay AI CLI >>>
relay() {
    "$REPO_ROOT/.venv/bin/python3" -u "$REPO_ROOT/relay.py" "\$@"
}
# <<< Relay AI CLI <<<
EOF
            echo "[OK] Registered 'relay' command in $RC_FILE"
        else
            echo "[OK] 'relay' command already registered in $RC_FILE"
        fi
    fi
done

echo ""
echo "[DONE] Reload your shell: source ~/.bashrc"
echo "Desktop Ubuntu:  relay"
echo "Headless server: relay --headless   (or: xvfb-run -a relay)"
