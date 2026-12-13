"""Relay 5.0 preview: resumable milestone orchestration with reviewed corrections."""
import argparse, difflib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
import relay_apply_v43 as editor
BASE=Path(__file__).resolve().parent
MILESTONES=[('noise','Improve speech recognition, noise rejection and adaptive voice loop cooldown. Preserve uncertain-transcript safeguards. Add focused regression tests.'),('ptt','Fix push-to-talk spoken responses in text mode when speech is enabled. Preserve explicit mute and permission settings. Add focused regression tests.'),('tts','Improve natural speech cleanup and pacing without changing voice selection or mute settings. Add focused regression tests.'),('browser','Reuse existing intended browser windows and matching tabs; avoid duplicate launches. Preserve browser permissions and verify fallback behavior with mocked tests.'),('tasks','Stop dependent fast-path actions after a prerequisite fails. Preserve permission checks and accurate reporting. Add focused regression tests.')]
def save(path,state):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.relay-state-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(state,f,indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally: Path(tmp).unlink(missing_ok=True)
def yes(s): return input(s+' [y/N]: ').strip().lower()=='y'
def diff(changes):
    for n,(old,new) in changes.items():
        print(''.join(difflib.unified_diff(old.decode('utf-8-sig').splitlines(True),new.decode('utf-8-sig').splitlines(True),fromfile='original/'+n,tofile='candidate/'+n)))
def feedback(output):
    # Keep only short test summary; raw output never sent automatically.
    lines=[x.strip() for x in output.splitlines() if re.match(r'^(FAIL:|ERROR:|Ran \d+ tests|FAILED \(|OK$|AssertionError:|[A-Za-z]+Error:)',x.strip())]
    return '\n'.join(lines)[-1600:]
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--project',required=True); p.add_argument('--steps',type=int,default=20,choices=range(2,61)); p.add_argument('--context-budget',type=int,default=8000,choices=[1000,2000,4000,8000,12000,16000]); p.add_argument('--corrections',type=int,default=2,choices=range(0,4)); p.add_argument('--chat'); p.add_argument('--status',action='store_true'); a=p.parse_args()
    root=Path(a.project).resolve(strict=True)
    if Path(editor.git(root,'rev-parse','--show-toplevel')).resolve()!=root: raise SystemExit('Wrong Git root.')
    import hashlib
    key=hashlib.sha256(str(root).encode()).hexdigest()[:16]; statepath=BASE/('v50_'+key+'.json'); lock=BASE/('v50_'+key+'.lock')
    state=json.loads(statepath.read_text(encoding='utf-8')) if statepath.exists() else {'project':str(root),'completed':{},'pending':None}
    if state['project']!=str(root): raise SystemExit('State project mismatch.')
    if a.status: print(json.dumps(state,indent=2)); return
    try: fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError: raise SystemExit('Another session or stale lock exists. Verify no Relay process is running before manually removing '+str(lock))
    os.close(fd)
    try:
        if editor.git(root,'status','--porcelain'): raise SystemExit('Workspace dirty. Review pending changes before restarting.')
        head=editor.git(root,'rev-parse','HEAD')
        for rev in state['completed'].values():
            if subprocess.call(['git','merge-base','--is-ancestor',rev,head],cwd=root): raise SystemExit('Completed milestone history changed; review state.')
        exe=root/'.venv'/'Scripts'/'python.exe'
        if not exe.is_file(): raise SystemExit('Project Python missing.')
        folder=BASE/'v38_candidates'; folder.mkdir(exist_ok=True)
        for name,goal in MILESTONES:
            if name in state['completed']: continue
            prior=None; extra=''
            pending=state.get('pending')
            if pending and pending.get('name')==name and pending.get('revision')==head and pending.get('candidate'):
                prior=Path(pending['candidate']); extra=pending.get('feedback','')
                if not yes('Reuse saved candidate for '+name+'?'): raise SystemExit('Resume declined; state preserved.')
            for attempt in range(a.corrections+1):
                print('\n[V5] Milestone:',name,'attempt',attempt+1,flush=True)
                objective=BASE/('v50_'+key+'_objective.txt')
                objective.write_text(goal+'\nBaseline test isolation already fixed. Work only on this milestone. Read exact source, use small batch reads and targeted batch patches. Preserve all assertions and permissions. Do not execute shell commands. Return actual edits, not roadmap. Do not claim runtime tests passed.\n'+extra,encoding='utf-8')
                before=set(folder.iterdir()); cmd=[sys.executable,str(BASE/'relay_v42.py'),'--project',str(root),'--objective-file',str(objective),'--steps',str(a.steps),'--context-budget',str(a.context_budget),'--scope',*sorted(editor.SCOPE)]
                if prior: cmd+=['--continue-from',str(prior)]
                if a.chat: cmd+=['--chat',a.chat]
                rc=subprocess.call(cmd,cwd=BASE); created=[x for x in set(folder.iterdir())-before if x.is_dir() and (x/'report.json').is_file()]
                if rc or len(created)!=1: raise SystemExit('No unique completed candidate. Existing state retained.')
                prior=created[0].resolve(); report=json.loads((prior/'report.json').read_text(encoding='utf-8'))
                state['pending']={'name':name,'revision':head,'candidate':str(prior),'feedback':extra,'status':report['status']}; save(statepath,state)
                changes=editor.prepare(root,prior)
                print('Candidate status:',report['status'], '\n',report['summary'])
                if not changes: raise SystemExit('No edits; inspect report. No milestone marked complete.')
                diff(changes)
                if report['status']!='candidate_ready': raise SystemExit('Partial or blocked candidate saved. Review report before resuming; no original changes applied.')
                if not yes('Apply reviewed diff and run local Cera tests? Tests execute code on your host, not in a sandbox'): raise SystemExit('Review declined; candidate retained.')
                if editor.prepare(root,prior)!=changes: raise SystemExit('Candidate changed after review.')
                editor.apply(root,changes)
                try:
                    r=subprocess.run([str(exe),'-m','unittest','discover','-s','tests','-q'],cwd=root,capture_output=True,text=True,errors='replace',timeout=180)
                except subprocess.TimeoutExpired: raise SystemExit('Test timeout; original edits retained for review.')
                output=r.stdout+'\n'+r.stderr; print(output)
                log=prior/'v50_tests.txt'; log.write_text(output,encoding='utf-8')
                expected=set(changes); actual=set(editor.git(root,'diff','--name-only').splitlines())
                if actual!=expected or editor.git(root,'diff','--cached','--name-only') or editor.git(root,'ls-files','--others','--exclude-standard') or not all((root/n).read_bytes()==new for n,(_,new) in changes.items()): raise SystemExit('Unexpected workspace changes; manual review required.')
                if r.returncode==0:
                    if not yes('Tests passed. Confirm milestone behavior reviewed and commit these exact files locally'): raise SystemExit('Changes retained uncommitted.')
                    editor.git(root,'commit','-m','Relay V5: '+name,'--',*sorted(changes)); head=editor.git(root,'rev-parse','HEAD')
                    state['completed'][name]=head; state['pending']=None; save(statepath,state); break
                extra=feedback(output); print('Proposed correction feedback:\n'+extra)
                if attempt==a.corrections or not extra or not yes('Restore only reviewed edits to baseline and share this test summary for correction?'):
                    raise SystemExit('Tests failed; edits retained for manual review.')
                if editor.git(root,'rev-parse','HEAD')!=head or not all((root/n).read_bytes()==new for n,(_,new) in changes.items()): raise SystemExit('Workspace changed; rollback refused.')
                editor.apply(root,{n:(new,old) for n,(old,new) in changes.items()}); extra='Previous candidate failed tests. Correct it without weakening assertions. Reviewed test feedback:\n'+extra
                state['pending']['feedback']=extra; save(statepath,state)
        print('All configured milestones reviewed and committed. Manual voice/browser acceptance tests still required.')
    finally: lock.unlink(missing_ok=True)
if __name__=='__main__': main()
