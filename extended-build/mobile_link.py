"""Scoped phone sync: private network + separate revocable token, no trainer controls.
The server retains the exact delivered checkpoint and commits uploads atomically.
"""
import hashlib,hmac,json,os,re,secrets,shutil,tempfile,threading,zipfile
from pathlib import Path
import model_format
import human_replay
import match_review
from checkpoint_commit import syncdir,link

HEX=re.compile(r"[0-9a-f]{64}")
SESSION=re.compile(r"[0-9a-f]{20}")
MAX_UPLOAD=human_replay.MAX_BYTES+match_review.MAX_BYTES+128*1024
RESULT="human-result.json"
NAMES=(RESULT,*human_replay.NAMES,match_review.NAME)

def sha(data):return hashlib.sha256(data).hexdigest()

def identity(st):
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns

def verified_file(path,digest):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>64*1024*1024:return False
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()==digest

def same_packet(first,second):
    """Retries must match every committed replay byte, not only the manifest."""
    for name in (*human_replay.NAMES,match_review.NAME):
        a,b=first/name,second/name
        if a.is_symlink() or b.is_symlink():return False
        if a.exists()!=b.exists():return False
        if not a.exists():continue
        if not a.is_file() or not b.is_file() or a.stat().st_size!=b.stat().st_size:return False
        with a.open("rb") as left,b.open("rb") as right:
            while True:
                block=left.read(65536)
                if block!=right.read(65536):return False
                if not block:break
    return True

class MobileLink:
    def __init__(self,root):
        self.root=Path(root);self.lock=threading.RLock();self.cache=None
        self.config=self.root/"mobile-link.json"
    def state(self):
        try:
            d=json.loads(self.config.read_text())
            if isinstance(d,dict) and d.get("source") in ("champion","current") and isinstance(d.get("digest"),str) and (not d["digest"] or HEX.fullmatch(d["digest"])):
                return d
        except (OSError,ValueError,TypeError):pass
        return {"source":"champion","digest":""}
    def public(self):
        d=self.state();return {"enabled":bool(d["digest"]),"source":d["source"]}
    def configure(self,data):
        action=data.get("action");source=data.get("source","champion")
        if action not in ("rotate","disable","source") or source not in ("champion","current"):raise ValueError("Invalid mobile settings")
        with self.lock:
            d=self.state();token=None
            if action=="rotate":
                token=secrets.token_urlsafe(32);d["digest"]=sha(token.encode())
            if action=="disable":d["digest"]=""
            d["source"]=source
            fd,name=tempfile.mkstemp(prefix=".mobile-",dir=self.root)
            try:
                with os.fdopen(fd,"w") as f:json.dump(d,f);f.flush();os.fsync(f.fileno())
                os.replace(name,self.config);syncdir(self.root)
            finally:Path(name).unlink(missing_ok=True)
            return dict(self.public(),token=token)
    def authorize(self,header):
        if not isinstance(header,str) or not header.startswith("Bearer ") or len(header)>120:return False
        digest=self.state()["digest"]
        return bool(digest and hmac.compare_digest(digest,sha(header[7:].encode())))
    def model(self):
        with self.lock:
            d=self.state();path=self.root/("champion.bin" if d["source"]=="champion" else "working-policy.bin")
            # open once: trainer replaces the pathname atomically.
            with path.open("rb") as f:
                st=os.fstat(f.fileno());key=identity(st)
                if self.cache and self.cache[0]==key:
                    _,digest,dest,archived=self.cache
                    if not dest.is_symlink() and dest.is_file() and identity(dest.stat())==archived:return digest,dest
                if st.st_size>64*1024*1024:raise ValueError("Model too large")
                data=f.read(64*1024*1024+1)
            model_format.inspect(data);digest=sha(data)
            folder=self.root/"mobile-models";folder.mkdir(exist_ok=True)
            if folder.is_symlink():raise ValueError("Unsafe model archive")
            dest=folder/(digest+".bin")
            # A damaged existing archive must not be sent with a valid-looking ETag.
            if not verified_file(dest,digest):
                fd,name=tempfile.mkstemp(prefix=".model-",dir=folder)
                try:
                    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
                    os.replace(name,dest);syncdir(folder)
                finally:Path(name).unlink(missing_ok=True)
            self.cache=(key,digest,dest,identity(dest.stat()))
            return digest,dest
    def accept(self,session,stream,length):
        if not SESSION.fullmatch(session) or not 1<=length<=MAX_UPLOAD:raise ValueError("Invalid upload")
        base=self.root/"play-sessions";base.mkdir(exist_ok=True)
        if base.is_symlink():raise ValueError("Unsafe replay directory")
        # No unbounded allocations, ZIP paths, or executable content.
        with tempfile.TemporaryDirectory(prefix=".mobile-",dir=base) as tmp:
            tmp=Path(tmp);archive=tmp/"upload.zip";remaining=length
            with archive.open("wb") as out:
                while remaining:
                    data=stream.read(min(remaining,65536))
                    if not data:raise ValueError("Incomplete upload")
                    out.write(data);remaining-=len(data)
            packet=tmp/"packet";packet.mkdir()
            with zipfile.ZipFile(archive) as z:
                infos=z.infolist();names=[i.filename for i in infos]
                if len(names)!=len(set(names)) or RESULT not in names or not set(names)<=set(NAMES):raise ValueError("Invalid replay files")
                if sum(i.file_size for i in infos)>human_replay.MAX_BYTES+match_review.MAX_BYTES+8192:raise ValueError("Replay too large")
                if z.getinfo(RESULT).file_size>8192:raise ValueError("Invalid manifest size")
                d=json.loads(z.read(RESULT))
                if not isinstance(d,dict) or d.get("schema")!=1 or d.get("outcome") not in ("won","lost","abandoned"):raise ValueError("Invalid replay result")
                sha256=d.get("model_sha256","")
                if not isinstance(sha256,str) or not HEX.fullmatch(sha256):raise ValueError("Invalid model hash")
                for k in ("actions","turns","skipped","family_rows","spatial_rows","timestamp_ms"):
                    if type(d.get(k)) is not int or not 0<=d[k]<=10**15:raise ValueError("Invalid replay counters")
                for k in ("size","bots","seed","winner"):
                    if type(d.get(k)) is not int:raise ValueError("Invalid replay metadata")
                if d["size"] not in (1,2,4,9,16,36,64) or not 1<=d["bots"]<=human_replay.MAX_OPPONENTS or not isinstance(d.get("invalid"),str) or len(d["invalid"])>120:raise ValueError("Invalid match")
                if type(d.get("compatible")) is not bool or type(d.get("eligible")) is not bool:raise ValueError("Invalid eligibility")
                if not human_replay.recording_metadata_valid(d):raise ValueError("Invalid undo journal metadata")
                if d["eligible"] and not human_replay.qualified(d):raise ValueError("Invalid eligible replay")
                source=self.root/"mobile-models"/(sha256+".bin")
                if source.parent.is_symlink() or not verified_file(source,sha256):raise ValueError("Unknown or damaged phone checkpoint; sync model first")
                sizes=[d[k]*w*4 for k,w in zip(("family_rows","spatial_rows"),human_replay.WIDTHS)]
                if sum(sizes)>human_replay.MAX_BYTES:raise ValueError("Replay too large")
                for name,size in zip(human_replay.NAMES,sizes):
                    if name not in names:
                        if size:raise ValueError("Missing replay")
                        continue
                    if z.getinfo(name).file_size!=size:raise ValueError("Wrong replay length")
                    with z.open(name) as inp,(packet/name).open("wb") as out:
                        shutil.copyfileobj(inp,out,65536);out.flush();os.fsync(out.fileno())
                if match_review.NAME in names:
                    if not 12<=z.getinfo(match_review.NAME).file_size<=match_review.MAX_BYTES:raise ValueError("Visual replay too large")
                    with z.open(match_review.NAME) as inp,(packet/match_review.NAME).open("wb") as out:
                        shutil.copyfileobj(inp,out,65536);out.flush();os.fsync(out.fileno())
                    with (packet/match_review.NAME).open("rb") as inp:match_review.validate(inp)
                link(source,packet/"model.bin")
                # Verify the exact archived bytes in the committed packet.
                if not verified_file(packet/"model.bin",sha256):raise ValueError("Phone checkpoint changed during upload")
                d["source"]="android"
                with (packet/RESULT).open("w") as out:json.dump(d,out,separators=(",",":"));out.flush();os.fsync(out.fileno())
            syncdir(packet)
            with self.lock:
                target=base/session
                if target.exists():
                    manifest=target/RESULT
                    if (target.is_symlink() or manifest.is_symlink() or not manifest.is_file()
                        or manifest.stat().st_size>8192 or json.loads(manifest.read_text())!=d
                        or not same_packet(target,packet) or not verified_file(target/"model.bin",sha256)):
                        raise ValueError("Conflicting session")
                    return {"ok":True,"duplicate":True,"eligible":d["eligible"],"session":session}
                os.rename(packet,target);syncdir(base)
            return {"ok":True,"duplicate":False,"eligible":d["eligible"],"session":session}
