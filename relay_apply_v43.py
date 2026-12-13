"""Review and apply existing Relay candidate changes locally; never executes model code."""
import argparse, difflib, hashlib, json, os, subprocess, tempfile
from pathlib import Path

BASE=Path(__file__).resolve().parent
SCOPE={'cera.py','test_cera.py','tests/test_recognition.py','tools/stt_engine.py','tools/voice_engine.py','tools/tts_engine.py','tools/browser_cdp.py','tools/commander.py'}
def sha(b): return hashlib.sha256(b).hexdigest()
def git(root,*args):
    return subprocess.check_output(['git',*args],cwd=root,stderr=subprocess.STDOUT).decode('utf-8','replace').strip()
def direct(root,name):
    p=root/name
    if p.resolve()!=p or not p.is_file(): raise ValueError('Missing or linked file: '+name)
    return p

def prepare(root,folder):
    if Path(git(root,'rev-parse','--show-toplevel')).resolve()!=root: raise ValueError('Wrong Git root')
    if git(root,'status','--porcelain'): raise ValueError('Git workspace must be clean; review existing changes first')
    m=json.loads(direct(folder,'manifest.json').read_text(encoding='utf-8'))
    r=json.loads(direct(folder,'report.json').read_text(encoding='utf-8'))
    if Path(m['project']).resolve()!=root or r['revision']!=m['revision'] or git(root,'rev-parse','HEAD')!=m['revision']: raise ValueError('Baseline mismatch')
    if not set(m['files'])<=SCOPE: raise ValueError('Unexpected scope')
    changes={}
    reported={c['file']:c for c in r['changes']}
    if len(reported)!=len(r['changes']) or not set(reported)<=set(m['files']): raise ValueError('Invalid report scope')
    for name,h in m['files'].items():
        p=direct(root,name); old=p.read_bytes(); new=direct(folder,'files/'+name).read_bytes()
        git(root,'ls-files','--error-unmatch','--',name)
        if sha(old)!=h: raise ValueError('Original changed: '+name)
        if old==new:
            if name in reported: raise ValueError('Unexpected report entry')
            continue
        c=reported.get(name,{})
        if c.get('original_sha256')!=h or c.get('candidate_sha256')!=sha(new): raise ValueError('Candidate report mismatch: '+name)
        if len(new)>2000000: raise ValueError('Candidate too large')
        compile(new,name,'exec')
        changes[name]=(old,new)
    return changes

def apply(root,changes):
    staged={}; published=[]
    try:
        for name,(old,new) in changes.items():
            p=direct(root,name)
            if p.read_bytes()!=old: raise ValueError('Original changed: '+name)
            fd,tmp=tempfile.mkstemp(prefix='.relay-',dir=p.parent)
            staged[name]=Path(tmp)
            with os.fdopen(fd,'wb') as f: f.write(new)
        for name,(old,new) in changes.items():
            p=direct(root,name)
            if p.read_bytes()!=old: raise ValueError('Original changed: '+name)
            os.replace(staged[name],p); published.append(name)
    except BaseException:
        for name in reversed(published):
            p=direct(root,name)
            if p.read_bytes()==changes[name][1]: p.write_bytes(changes[name][0])
            else: print('Manual recovery needed:',name)
        raise
    finally:
        for p in staged.values(): p.unlink(missing_ok=True)

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--project',required=True); ap.add_argument('--candidate',required=True); a=ap.parse_args()
    root=Path(a.project).resolve(strict=True); folder=Path(a.candidate).resolve(strict=True)
    if folder.parent!=(BASE/'v38_candidates').resolve(): raise ValueError('Expected local candidate folder')
    changes=prepare(root,folder)
    if not changes: print('No changes to apply.'); return
    for name,(old,new) in changes.items():
        print(''.join(difflib.unified_diff(old.decode('utf-8-sig').splitlines(True),new.decode('utf-8-sig').splitlines(True),fromfile='original/'+name,tofile='candidate/'+name)))
    print('Runtime tests NOT run. Review every diff, including permission changes. Close other editing processes before applying.')
    if input('Apply these reviewed changes to original files? [y/N]: ').strip().lower()!='y': print('No files modified.'); return
    if prepare(root,folder)!=changes: raise ValueError('Changes differ from reviewed snapshot')
    apply(root,changes)
    print('Applied:', ', '.join(changes)); print(git(root,'diff','--stat')); print('Not committed. Run reviewed tests before committing.')
if __name__=='__main__': main()
