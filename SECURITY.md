# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `3.0.x` | Yes |
| `< 3.0.0` | No |

---

## Reporting a Vulnerability

If you discover a security vulnerability in Relay AI, **please do not open a public GitHub issue**.

Instead, report it privately via **GitHub Security Advisories** on `https://github.com/polymath91/relay-ai/security/advisories/new` (or contact the maintainer `polymath91` directly with reproduction steps and impact details).

Please include:
- A clear description of the issue and affected file(s)
- Minimal reproduction steps (without sharing personal cookies, session tokens, or private keys)
- Suggested remediation if available

---

## Security Architecture & Safeguards

Relay AI executes local file operations and shell commands driven by model responses. The following safeguards are built in:

1. **Workspace Path Containment (`_safe_resolve_inside`)**:
   - `write_file`, `write_files`, and `read_file` JSON actions resolve paths strictly inside the target project directory and raise `ValueError` on path traversal attempts.
2. **Pre-Execution Shell Guards (`is_unsafe_shell_command`, `is_blocking_server_command`)**:
   - Rejects destructive root/drive deletion or system-level commands (`rm -rf /`, `format`, `diskpart`, `bcdedit`, etc.) before execution (`EXIT_CODE: 125`).
   - Rejects commands referencing sensitive credential or browser profile paths (`.chrome-profile`, `.ssh`, `.aws`, `credentials.json`, `secrets.json`, `cookies.json`, `storage_state.json`).
   - Rejects foreground dev servers (`npm start`, `vite`, `next dev`, `flask run`, `uvicorn`, `python -m http.server`, etc.) that would hang the runner.
3. **Browser Session & Credential Isolation (`.gitignore`)**:
   - `.chrome-profile/`, `user-data/`, `storage_state.json`, `cookies.json`, `.env*`, `*.pem`, `*.key`, `credentials.json`, `secrets.json`, runtime logs, and state files are excluded from version control.
4. **Workspace Locking & Git Rollback**:
   - `.relay.lock` prevents concurrent Relay AI processes from mutating the same workspace.
   - `VersionGuard` creates Git checkpoints before and after phases so changes can be reverted with `--rollback-last`.
