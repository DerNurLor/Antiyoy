"""Conservative disk compaction for Antiyoy training. Call under the trainer lock.

Only immutable snapshots are linked. The mutable learner and public champion
files are independent; writes to progress/frozen/checkpoints during a cycle
are never deduplicated. Existing paths remain valid for league and browser.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
import model_format

GIB=1024**3
DEFAULT_LIMIT=30.0
DEFAULT_KEEP=2
HEX=re.compile(r'[0-9a-f]{64}\Z')
WORK_FILE=re.compile(r'(?:[0-9]+-(?:family|spatial)\.bin|(?:start|reference|initial)-ayn4\.bin)\Z')
CHECKPOINT=re.compile(r'at-[0-9]+\.(?:bin|pt)\Z')
OPPONENT=re.compile(r'league-opponent-[0-9]+\.bin\Z')


def atomic_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,prefix='.storage-',delete=False) as f:
        tmp=Path(f.name)
        try:
            json.dump(value,f,ensure_ascii=False,allow_nan=False);f.write('\n');f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:tmp.unlink(missing_ok=True)


def read_json(path):
    with path.open(encoding='utf-8') as f:return json.load(f)


def settings(root,limit=None,keep=None):
    p=root/'storage-settings.json'
    old=read_json(p) if p.exists() else {}
    limit=old.get('limit_gib',DEFAULT_LIMIT) if limit is None else limit
    keep=old.get('keep_recent',DEFAULT_KEEP) if keep is None else keep
    if type(limit) not in (int,float) or not math.isfinite(limit) or not 0<=limit<=100000 or type(keep) is not int or not 0<=keep<=100:
        raise ValueError('Invalid storage limit or retention')
    return dict(limit_gib=float(limit),keep_recent=keep)


def safe(root,path):
    # Never follow symlinks, even if a link points back into the training root.
    root=root.resolve();path=Path(path)
    try:parts=path.absolute().relative_to(root).parts
    except ValueError:raise ValueError(f'Unsafe storage path: {path}')
    if '..' in parts:raise ValueError(f'Unsafe storage path: {path}')
    cur=root
    for part in parts:
        cur=cur/part
        if cur.is_symlink():raise ValueError(f'Symbolic link in storage: {cur}')
    return cur


def raw_hash(path):
    with Path(path).open('rb') as f:
        sha=hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024),b''):sha.update(chunk)
    return sha.hexdigest()


def regular(path):
    try:return stat.S_ISREG(path.lstat().st_mode)
    except FileNotFoundError:return False


def inode(path):
    s=path.stat();return s.st_dev,s.st_ino


def allocated(root):
    """du-like allocated bytes. A hard-linked object counts once, not per alias."""
    root=Path(root);seen=set();total=logical=files=0
    if not root.exists():return dict(allocated_bytes=0,logical_bytes=0,files=0,free_bytes=None)
    for directory,dirs,names in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if not (Path(directory)/d).is_symlink()]
        for name in names:
            try:s=(Path(directory)/name).lstat()
            except OSError:continue
            if not stat.S_ISREG(s.st_mode):continue
            logical+=s.st_size;files+=1;key=(s.st_dev,s.st_ino)
            if key not in seen:
                seen.add(key);total+=getattr(s,'st_blocks',(s.st_size+511)//512)*512
    try:free=shutil.disk_usage(root).free
    except OSError:free=None
    return dict(allocated_bytes=total,logical_bytes=logical,files=files,free_bytes=free)


def _atomic_copy(src,dest):
    # New inode: source may be an external or independently mutable file.
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,nt=tempfile.mkstemp(prefix='.copy-',dir=dest.parent);tmp=Path(nt)
    try:
        with os.fdopen(fd,'wb') as out,Path(src).open('rb') as inp:
            shutil.copyfileobj(inp,out,length=1024*1024);out.flush();os.fsync(out.fileno())
        os.replace(tmp,dest)
    finally:tmp.unlink(missing_ok=True)


def _atomic_alias(obj,dest):
    if dest.exists() and os.path.samefile(obj,dest):return True
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,nt=tempfile.mkstemp(prefix='.link-',dir=dest.parent);os.close(fd);tmp=Path(nt);tmp.unlink()
    try:
        try:os.link(obj,tmp)
        except OSError:
            # Filesystems without hardlinks still preserve exact content.
            _atomic_copy(obj,dest);return False
        os.replace(tmp,dest);return True
    finally:tmp.unlink(missing_ok=True)


def snapshot(root,source,dest,kind='models',expected=None,verified=False):
    """Content-addressed immutable model/optimizer, with an atomic alias.

    Source model format is checked when ingesting new weights. Exact hash is
    checked for existing objects, never silently replacing corrupt archives.
    Optimizers are opaque bytes, never unpickled by housekeeping.
    """
    root=Path(root).resolve();source=Path(source);dest=safe(root,dest)
    if kind not in ('models','optimizers'):raise ValueError('Unknown storage object kind')
    if not regular(source):raise ValueError(f'Not a regular checkpoint: {source}')
    sha=(raw_hash(source) if kind=='optimizers' or verified else model_format.details(source)['sha256'])
    if expected is not None and sha!=expected:raise ValueError(f'Checkpoint checksum mismatch: {source}')
    ext='.bin' if kind=='models' else '.pt'
    obj=safe(root,root/'objects'/kind/(sha+ext))
    if obj.exists():
        if not regular(obj) or raw_hash(obj)!=sha:raise ValueError(f'Corrupt storage object: {obj}')
    else:
        _atomic_copy(source,obj)
        if raw_hash(obj)!=sha:
            obj.unlink(missing_ok=True);raise ValueError('Storage copy checksum mismatch')
        # All paths linked to this object are immutable. Replacements use rename.
        obj.chmod(0o444)
    linked=_atomic_alias(obj,dest)
    return sha,linked


def history(root):
    rows={}
    try:
        with (root/'history.jsonl').open(encoding='utf-8') as f:
            for line in f:
                try:r=json.loads(line)
                except ValueError:continue
                if not isinstance(r,dict) or r.get('event') not in ('completed','recovered'):continue
                name=r.get('run')
                if isinstance(name,str) and Path(name).name==name and name not in ('.','..'):
                    rows[name]=r
    except FileNotFoundError:pass
    return rows


def protected(root):
    """Every referenced model and optimizer, across *all* league suites."""
    paths=set();hashes=set()
    def walk(v):
        if isinstance(v,dict):
            for k,x in v.items():
                if k in ('path','optimizer') and isinstance(x,str):
                    # Reject malformed index references, rather than deleting by mistake.
                    rel=Path(x)
                    if rel.is_absolute() or '..' in rel.parts:raise ValueError('Unsafe league reference')
                    p=safe(root,root/rel)
                    if not regular(p):raise ValueError(f'Missing protected checkpoint: {p}')
                    paths.add(p)
                elif k=='sha256' and isinstance(x,str) and HEX.fullmatch(x):hashes.add(x)
                elif isinstance(x,(dict,list)):walk(x)
        elif isinstance(v,list):
            for x in v:walk(x)
    for parent in ('leagues','benchmarks'):
        base=safe(root,root/parent)
        if not base.exists():continue
        for suite in base.iterdir():
            if suite.is_symlink():raise ValueError('Symlinked training index')
            p=suite/'index.json'
            if p.exists():
                d=read_json(safe(root,p))
                if not isinstance(d,dict):raise ValueError(f'Invalid index: {p}')
                # Ratings' keys refer to archived weights, not Adam states.
                if parent=='leagues':
                    walk(d.get('branches',{}));walk(d.get('autonomous',{}))
                else:walk(d.get('records',{}))
    return paths,hashes


class Compactor:
    def __init__(self,root,config):
        self.root=Path(root).resolve();self.config=config
        self.before=allocated(self.root);self.removed=0;self.linked=0;self.errors=[];self._objects=set()
        for kind in ('models','optimizers'):
            base=safe(self.root,self.root/'objects'/kind)
            if base.is_dir():
                for p in base.iterdir():
                    if regular(p) and HEX.fullmatch(p.stem):self._objects.add(inode(p))

    def seal(self,p,kind='models',expected=None):
        if not regular(p):return
        try:
            p=safe(self.root,p)
            if inode(p) in self._objects:
                # Named archives also carry a required content identity.
                if expected:
                    obj=safe(self.root,self.root/'objects'/kind/(expected+('.bin' if kind=='models' else '.pt')))
                    if not regular(obj) or not os.path.samefile(p,obj):raise ValueError('Archived model checksum mismatch')
                return
            sha,linked=snapshot(self.root,p,p,kind,expected)
            if linked:
                self._objects.add(inode(p));self.linked+=1
        except (ValueError,OSError) as exc:self.errors.append(str(exc))

    def remove(self,p,keep):
        try:
            p=safe(self.root,p)
            if p not in keep and regular(p):p.unlink();self.removed+=1
        except (OSError,ValueError) as exc:self.errors.append(str(exc))

    def archive_shortlist_verified(self,run):
        try:
            report=read_json(run/'neural-training-report.json')
            items=report.get('league_shortlist')
            if not isinstance(items,list) or not items:return False
            suite=report.get('benchmark_id')
            if not isinstance(suite,str) or not re.fullmatch(r'classic-v1-p[0-9]+-r[0-9]+',suite):return False
            for row in items:
                sha=row['sha256']
                if not isinstance(sha,str) or not HEX.fullmatch(sha):return False
                archive=safe(self.root,self.root/'benchmarks'/suite/'models'/(sha+'.bin'))
                if not regular(archive) or raw_hash(archive)!=sha:return False
            return True
        except (OSError,ValueError,TypeError,KeyError):return False

    def run(self,state):
        root=self.root;active=state.get('active');rows=history(root)
        keep,important=protected(root) # Fail closed on damaged index or unsafe reference.
        recent=set(list(rows)[-self.config['keep_recent']:]) if self.config['keep_recent'] else set()
        # Archives are never removed. Coalesce physical copies across benchmark suites/rivals.
        for base in (root/'benchmarks',root/'rivals',root/'mobile-models'):
            if not base.exists() or base.is_symlink():continue
            files=base.glob('*/models/*.bin') if base.name=='benchmarks' else base.glob('*.bin')
            for p in files:
                if HEX.fullmatch(p.stem):self.seal(p,expected=p.stem)
        sessions=root/"play-sessions"
        if sessions.is_dir() and not sessions.is_symlink():
            for session in sessions.iterdir():
                if not re.fullmatch(r"[a-f0-9]{20}",session.name) or session.is_symlink() or not (session/"human-result.json").is_file():continue
                try:
                    manifest=read_json(session/"human-result.json")
                    sha=manifest.get("model_sha256")
                    if isinstance(sha,str) and HEX.fullmatch(sha):self.seal(session/"model.bin",expected=sha)
                except (OSError,ValueError,TypeError,AttributeError):pass
        for name,row in rows.items():
            if name==active:continue
            try:run=safe(root,root/'runs'/name)
            except ValueError as exc:self.errors.append(str(exc));continue
            if not run.is_dir():continue
            if row['event']=='recovered':
                if not row.get('restored_weights'):continue
                p=run/'progress-policy.bin';saved=(row.get('progress') or {}).get('model_sha256')
                try:
                    if not regular(p) or (saved and raw_hash(p)!=saved):raise ValueError(f'Unverified recovered run, skipped: {name}')
                    if not saved:model_format.details(p)
                except (ValueError,OSError) as exc:self.errors.append(str(exc));continue
            completed=row['event']=='completed';recovered=row['event']=='recovered'
            candidate=run/'neural-policy.bin'
            # Verify completed candidate against journal before pruning intermediate data.
            if completed:
                try:
                    sha=row.get('candidate_sha256')
                    if not isinstance(sha,str) or not HEX.fullmatch(sha) or not regular(candidate):raise ValueError(f'Unverified completed run, skipped: {name}')
                    st=candidate.stat();key=[st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns]
                    mark=run/'storage-compacted.json'
                    previous=read_json(mark) if regular(mark) else {}
                    if not isinstance(previous,dict):previous={}
                    if previous.get('verified_candidate')!=sha or previous.get('file_identity')!=key:
                        if raw_hash(candidate)!=sha:raise ValueError(f'Unverified completed run, skipped: {name}')
                except (ValueError,OSError) as exc:self.errors.append(str(exc));continue
            # Worker files and rollout fragments are disposable only after commit/recovery.
            workers=run/'workers'
            if workers.is_dir() and not workers.is_symlink():
                for worker in workers.iterdir():
                    if not worker.name.isdecimal() or not worker.is_dir() or worker.is_symlink():continue
                    for p in worker.iterdir():
                        if WORK_FILE.fullmatch(p.name):self.remove(p,keep)
            checkpoints=run/'checkpoints'
            if checkpoints.is_dir() and not checkpoints.is_symlink():
                # All shortlisted weights already exist in verified immutable archives.
                # Other candidates were never published; no partial-cycle pruning happens.
                remaining=[p for p in checkpoints.iterdir() if CHECKPOINT.fullmatch(p.name) and regular(p) and p not in keep]
                can_prune=bool(remaining and completed and self.archive_shortlist_verified(run))
                if can_prune:
                    for p in checkpoints.iterdir():
                        if CHECKPOINT.fullmatch(p.name):self.remove(p,keep)
            # Starting policies and historical opponents remain reproducible via aliases.
            for p in run.iterdir():
                if p.name in ('start-policy.bin','reference-policy.bin','neural-policy.bin','paused-policy.bin') or OPPONENT.fullmatch(p.name):self.seal(p)
            # Keep completed candidate, every recovered checkpoint and all referenced files.
            # Last-N nonessential final-progress snapshots are convenient diagnostics.
            preserve_progress=recovered or name in recent or (run/'progress-policy.bin') in keep or (run/'progress-optimizer.pt') in keep
            for p in (run/'progress-policy.bin',run/'progress-optimizer.pt'):
                if preserve_progress:self.seal(p,'optimizers' if p.suffix=='.pt' else 'models')
                else:self.remove(p,keep)
            for folder in ("progress-previous","progress-previous.old"):
                backup=run/folder
                if backup.is_dir() and not backup.is_symlink():
                    for filename in ("progress.json","progress-policy.bin","progress-optimizer.pt"):
                        self.remove(backup/filename,keep)
                    try:backup.rmdir()
                    except OSError:pass
            selected=run/'selected-optimizer.pt'
            if name in recent or row.get('promoted') or row.get('candidate_sha256') in important or selected in keep:
                self.seal(selected,'optimizers')
            else:self.remove(selected,keep)
            for p in run.glob('pipeline-*.bin'):self.remove(p,keep)
            for name2 in ('start-optimizer.pt','frozen-ayn4.bin','imitation-ayn4.bin'):
                self.remove(run/name2,keep)
            if completed and regular(candidate):
                st=candidate.stat();key=[st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns]
                value=dict(verified_candidate=sha,file_identity=key)
                if previous!=value:atomic_json(safe(root,run/'storage-compacted.json'),value)
        # Objects without aliases are redundant, never delete an object still linked
        # from a protected snapshot; filesystems without links retain copied aliases.
        for kind,ext in (('models','.bin'),('optimizers','.pt')):
            base=safe(root,root/'objects'/kind)
            if not base.is_dir():continue
            for p in base.iterdir():
                if regular(p) and p.suffix==ext and HEX.fullmatch(p.stem) and p.stat().st_nlink==1:self.remove(p,keep)
        # Report actual allocated size, not the sum of logical alias sizes.
        after=allocated(root);limit_bytes=int(self.config['limit_gib']*GIB)
        result=dict(**after,limit_bytes=limit_bytes,keep_recent=self.config['keep_recent'],
            reclaimed_bytes=max(0,self.before['allocated_bytes']-after['allocated_bytes']),removed_files=self.removed,linked_files=self.linked,
            over_limit=bool(limit_bytes and after['allocated_bytes']>=limit_bytes),warnings=self.errors[:30],timestamp_ms=int(time.time()*1000))
        atomic_json(root/'storage-status.json',result)
        return result


def compact(root,state,config):
    return Compactor(root,config).run(state)
