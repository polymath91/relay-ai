"""Relay 4.4: reviewed candidate generation, application and fixed test command."""
import argparse
import subprocess
import sys
import json
from pathlib import Path
import relay_apply_v43 as editor

BASE = Path(__file__).resolve().parent

def yes(prompt):
    return input(prompt + ' [y/N]: ').strip().lower() == 'y'

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--project', required=True)
    ap.add_argument('--objective-file', required=True)
    ap.add_argument('--steps', type=int, default=40, choices=range(2,61))
    ap.add_argument('--context-budget', type=int, default=8000, choices=[1000,2000,4000,8000,12000,16000])
    a = ap.parse_args()
    root = Path(a.project).resolve(strict=True)
    objective = Path(a.objective_file).resolve(strict=True)
    scope = sorted(editor.SCOPE)
    if editor.git(root, 'status', '--porcelain'):
        raise SystemExit('Review and commit existing changes before starting.')
    revision = editor.git(root, 'rev-parse', 'HEAD')
    folder = BASE / 'v38_candidates'
    folder.mkdir(exist_ok=True)
    before = set(folder.iterdir())
    cmd = [sys.executable, str(BASE/'relay_v42.py'), '--project', str(root), '--objective-file', str(objective), '--steps', str(a.steps), '--context-budget', str(a.context_budget), '--scope', *scope]
    if subprocess.call(cmd, cwd=BASE):
        raise SystemExit('Generation failed; existing candidates preserved.')
    created = [p for p in set(folder.iterdir())-before if p.is_dir()]
    if len(created) != 1:
        raise SystemExit('No unique new candidate; no files applied.')
    candidate = created[0].resolve()
    if candidate.parent != folder.resolve():
        raise SystemExit('Unexpected candidate location.')
    report = json.loads((candidate/'report.json').read_text(encoding='utf-8'))
    print('\nCandidate:', candidate, '\nStatus:', report['status'], '\nSummary:', report['summary'])
    if editor.git(root, 'rev-parse', 'HEAD') != revision:
        raise SystemExit('Baseline changed.')
    changes = editor.prepare(root, candidate)
    if not changes:
        raise SystemExit('No candidate changes to review.')
    print('Partial results are possible. Review the full diff before approval. Tests will run on the original workspace, not a sandbox. Review test and production code for side effects.')
    rc = subprocess.call([sys.executable, str(BASE/'relay_apply_v43.py'), '--project', str(root), '--candidate', str(candidate)], cwd=BASE)
    if rc:
        raise SystemExit('Application failed; inspect Git status.')
    if not all((root/n).read_bytes() == new for n, (_,new) in changes.items()):
        raise SystemExit('Candidate not fully applied; tests skipped.')
    exe = root/'.venv'/'Scripts'/'python.exe'
    if not exe.is_file():
        raise SystemExit('Project Python not found; changes retained for review.')
    if not yes('Run the reviewed Cera unittest suite locally now?'):
        raise SystemExit('Tests skipped; changes remain uncommitted.')
    try:
        result = subprocess.run([str(exe), '-m', 'unittest', 'discover', '-s', 'tests', '-q'], cwd=root, timeout=180)
    except subprocess.TimeoutExpired:
        raise SystemExit('Test timeout; changes retained for review.')
    print('\nTest exit code:', result.returncode)
    print(editor.git(root, 'status', '--short'))
    if result.returncode:
        raise SystemExit('Tests failed; review output before correction. No commit made.')
    print('Test command passed. Review Git diff and commit manually. Functional milestone completion is not implied.')

if __name__ == '__main__':
    main()
