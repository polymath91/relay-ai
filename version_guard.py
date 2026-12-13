import datetime
import json
import subprocess
from pathlib import Path


class VersionGuard:
    def __init__(self, project_dir: str):
        self.project_dir = str(Path(project_dir).resolve())
        self.meta_file = Path(self.project_dir) / ".relay_checkpoints.json"

    def _clear_stale_lock(self):
        lock_file = Path(self.project_dir) / ".git" / "index.lock"
        if lock_file.exists():
            try:
                lock_file.unlink()
            except Exception:
                pass

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        self._clear_stale_lock()
        return subprocess.run(
            ["git", *args],
            cwd=self.project_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=check,
        )

    def ensure_repo(self):
        git_dir = Path(self.project_dir) / ".git"
        if not git_dir.exists():
            self._git("init")
            self._git("add", "-A")
            self._git("commit", "-m", "chore: initial snapshot before Relay AI", "--allow-empty")

    def _load_history(self) -> list[dict]:
        if self.meta_file.exists():
            try:
                return json.loads(self.meta_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return []

    def _save_history(self, items: list[dict]):
        self.meta_file.write_text(json.dumps(items, indent=2), encoding="utf-8")

    def create_checkpoint(self, label: str) -> dict:
        self.ensure_repo()
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        safe_label = "".join(c if c.isalnum() or c in "-_" else "-" for c in label)[:32]
        tag_name = f"relay-ckpt-{safe_label}-{ts}"

        self._git("add", "-A")
        self._git("commit", "-m", f"relay checkpoint: {label}", "--allow-empty")
        commit_hash = self._git("rev-parse", "HEAD").stdout.strip()
        self._git("tag", "-f", tag_name, commit_hash)

        record = {"tag": tag_name, "commit": commit_hash, "label": label, "timestamp": ts}
        history = self._load_history()
        history.append(record)
        self._save_history(history)
        return record

    def rollback_to(self, ref: str = "") -> str:
        self.ensure_repo()
        target = ref
        if not target:
            history = self._load_history()
            if not history:
                raise RuntimeError("No Relay AI checkpoints found to roll back to.")
            target = history[-1]["commit"]

        self._git("reset", "--hard", target)
        self._git("clean", "-fd", "-e", ".relay_checkpoints.json", "-e", ".relay.lock")
        return target
