"""Crash-consistent PPO packet. Canonical files stay compatible with old tools.
A verified previous packet survives replacement of any subset of current files.
"""
import hashlib,json,os,shutil,tempfile
from pathlib import Path
import model_format

FILES=("progress-policy.bin","progress-optimizer.pt","progress.json")
def digest(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def syncdir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def link(src,dst):
    try:os.link(src,dst)
    except OSError:
        with open(src,"rb") as inp,open(dst,"wb") as out:
            shutil.copyfileobj(inp,out);out.flush();os.fsync(out.fileno())
def verify(directory,legacy=True):
    try:
        p=directory/FILES[0];o=directory/FILES[1]
        d=json.loads((directory/FILES[2]).read_text())
        if not isinstance(d,dict):return None
        sha=model_format.details(p)["sha256"]
        if d.get("model_sha256") not in (sha,None):return None
        if d.get("model_sha256") is None and (not legacy or d.get("backend") in ("cuda","cpu")):return None
        if any(type(d.get(k)) is not int or d[k]<0 for k in ("ppo_games","ppo_samples")):return None
        if "checkpoint_schema" in d:
            if type(d["checkpoint_schema"]) is not int or d["checkpoint_schema"]!=1:return None
            if d.get("model_sha256")!=sha or digest(o)!=d.get("optimizer_sha256"):return None
        elif not legacy:return None
        return d
    except (OSError,ValueError,TypeError,KeyError):return None
def locate(run):
    for directory in (run,run/"progress-previous",run/"progress-previous.old"):
        d=verify(directory,legacy=directory==run)
        if d is not None:return directory,d
    return None,None
def publish(run,optimizer,meta,save):
    # Stage all bytes before touching the committed packet.
    with tempfile.TemporaryDirectory(prefix=".packet-",dir=run) as t:
        temp=Path(t)
        sha=optimizer.model.export(temp/FILES[0]);optimizer.save(temp/FILES[1],sha)
        d=dict(meta,checkpoint_schema=1,model_sha256=sha,optimizer_sha256=digest(temp/FILES[1]))
        save(temp/FILES[2],d);syncdir(temp)
        if verify(run,legacy=False):
            prev=run/"progress-previous";old=run/"progress-previous.old"
            with tempfile.TemporaryDirectory(prefix=".previous-",dir=run) as b:
                backup=Path(b)/"packet";backup.mkdir()
                for name in FILES:link(run/name,backup/name)
                syncdir(backup)
                if old.exists():shutil.rmtree(old)
                if prev.exists():os.replace(prev,old)
                os.replace(backup,prev);syncdir(run)
                if old.exists():shutil.rmtree(old);syncdir(run)
        for name in FILES:os.replace(temp/name,run/name)
        syncdir(run)
    return sha

def restore_aliases(run,directory):
    if directory==run:return
    # Keep the fallback intact during alias repair, including repeated crashes.
    with tempfile.TemporaryDirectory(prefix=".repair-",dir=run) as t:
        temp=Path(t)
        for name in FILES:link(directory/name,temp/name)
        for name in FILES:os.replace(temp/name,run/name)
        syncdir(run)
