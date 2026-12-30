"""Scoped phone sync: private network + separate revocable token, no trainer controls.
The server retains the exact delivered checkpoint and commits uploads atomically.
"""
import hashlib,hmac,json,os,re,secrets,shutil,tempfile,threading,zipfile
from pathlib import Path
import model_format
import human_replay
from checkpoint_commit import syncdir,link

HEX=re.compile(r"[0-9a-f]{64}")
SESSION=re.compile(r"[0-9a-f]{20}")
MAX_UPLOAD=human_replay.MAX_BYTES+128*1024
RESULT="human-result.json"
NAMES=(RESULT,*human_replay.NAMES)

def sha(data):return hashlib.sha256(data).hexdigest()

class MobileLink:
    def __init__(self,root):
        self.root=Path(root);self.lock=threading.RLock();self.cache=None
        self.config=self.root/"mobile-link.json"
    def state(self):
        try:
            d=json.loads(self.config.read_text())
            if d.get("source") in ("champion","current") and HEX.fullmatch(d.get("digest","")):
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
                st=os.fstat(f.fileno());key=(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)
                if self.cache and self.cache[0]==key and self.cache[2].is_file():return self.cache[1:]
                if st.st_size>64*1024*1024:raise ValueError("Model too large")
                data=f.read(64*1024*1024+1)
            model_format.inspect(data);digest=sha(data)
            folder=self.root/"mobile-models";folder.mkdir(exist_ok=True)
            dest=folder/(digest+".bin")
            if not dest.exists():
                fd,name=tempfile.mkstemp(prefix=".model-",dir=folder)
                try:
                    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
                    os.replace(name,dest);syncdir(folder)
                finally:Path(name).unlink(missing_ok=True)
            self.cache=(key,digest,dest)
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
                if sum(i.file_size for i in infos)>human_replay.MAX_BYTES+8192:raise ValueError("Replay too large")
                if z.getinfo(RESULT).file_size>8192:raise ValueError("Invalid manifest size")
                d=json.loads(z.read(RESULT))
                if not isinstance(d,dict) or d.get("schema")!=1 or d.get("outcome") not in ("won","lost","abandoned"):raise ValueError("Invalid replay result")
                sha256=d.get("model_sha256","")
                if not isinstance(sha256,str) or not HEX.fullmatch(sha256):raise ValueError("Invalid model hash")
                for k in ("actions","turns","skipped","family_rows","spatial_rows","timestamp_ms"):
                    if type(d.get(k)) is not int or not 0<=d[k]<=10**15:raise ValueError("Invalid replay counters")
                for k in ("size","bots","seed","winner"):
                    if type(d.get(k)) is not int:raise ValueError("Invalid replay metadata")
                if d["size"] not in (1,2,4,9,16,36,64) or not 1<=d["bots"]<=15 or not isinstance(d.get("invalid"),str) or len(d["invalid"])>120:raise ValueError("Invalid match")
                if type(d.get("compatible")) is not bool or type(d.get("eligible")) is not bool:raise ValueError("Invalid eligibility")
                if d["eligible"] and (not d["compatible"] or d["outcome"]!="won" or d["winner"]!=0 or d["invalid"] or d["skipped"]*20>d["actions"] or min(d["family_rows"],d["spatial_rows"])<4):raise ValueError("Invalid eligible replay")
                source=self.root/"mobile-models"/(sha256+".bin")
                if not source.is_file() or source.is_symlink():raise ValueError("Unknown phone checkpoint; sync model first")
                sizes=[d[k]*w*4 for k,w in zip(("family_rows","spatial_rows"),human_replay.WIDTHS)]
                if sum(sizes)>human_replay.MAX_BYTES:raise ValueError("Replay too large")
                for name,size in zip(human_replay.NAMES,sizes):
                    if name not in names:
                        if size:raise ValueError("Missing replay")
                        continue
                    if z.getinfo(name).file_size!=size:raise ValueError("Wrong replay length")
                    with z.open(name) as inp,(packet/name).open("wb") as out:
                        shutil.copyfileobj(inp,out,65536);out.flush();os.fsync(out.fileno())
                link(source,packet/"model.bin")
                d["source"]="android"
                with (packet/RESULT).open("w") as out:json.dump(d,out,separators=(",",":"));out.flush();os.fsync(out.fileno())
            syncdir(packet)
            with self.lock:
                target=base/session
                if target.exists():
                    if target.is_symlink() or not (target/RESULT).is_file() or json.loads((target/RESULT).read_text())!=d:raise ValueError("Conflicting session")
                    return {"ok":True,"duplicate":True,"session":session}
                os.rename(packet,target);syncdir(base)
            return {"ok":True,"duplicate":False,"eligible":d["eligible"],"session":session}
