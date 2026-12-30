"""Fault injection for checkpoint, browser pause and phone HTTP synchronization."""
import hashlib,io,json,os,struct,tempfile,time,threading,zipfile,zlib,sys
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from test_monitor import monitor
import model_format as f
import checkpoint_commit as c
import training_profile,benchmark,human_replay,resource_plan

def model(n):
    payload=bytearray(f.MODEL_SIZE-24);struct.pack_into(">f",payload,0,n)
    return struct.pack(">4I",0x41594e34,f.INPUTS,64,f.ACTIONS)+payload+struct.pack(">Q",zlib.crc32(payload))
def save(p,d):p.write_text(json.dumps(d))
class Opt:
    def __init__(self,n):self.model=self;self.n=n
    def export(self,p):
        data=model(self.n);p.write_bytes(data);return hashlib.sha256(data).hexdigest()
    def save(self,p,sha):p.write_bytes(("optimizer:"+sha).encode())

with tempfile.TemporaryDirectory() as d:
    root=Path(d);run=root/"runs"/"x";run.mkdir(parents=True)
    for n in (1,2):c.publish(run,Opt(n),dict(ppo_games=n*4,ppo_samples=n*100,backend="cpu"),save)
    assert c.locate(run)[1]["ppo_games"]==8
    # Incomplete replacement of weights while old optimizer and journal remain.
    p=run/"next.bin";p.write_bytes(model(3));os.replace(p,run/c.FILES[0])
    directory,data=c.locate(run);assert directory.name=="progress-previous" and data["ppo_games"]==4
    c.restore_aliases(run,directory);assert c.locate(run)[0]==run
    assert (run/c.FILES[0]).read_bytes()==model(1)
    # Different optimizer, same weights -> fallback remains available.
    p=run/"next.pt";p.write_bytes(b"bad");os.replace(p,run/c.FILES[1])
    assert c.locate(run)[0].name=="progress-previous"
    print("TRANSACTIONAL CHECKPOINT: PARTIAL WEIGHTS/ADAM RECOVERY PASS")
    p=training_profile.preset();p["reward"]["farms"]=p["events"]["farm_loss"]=0
    q,_=benchmark.experiment_profile(p,None,4);assert q["reward"]["farms"]==q["events"]["farm_loss"]==0
    ctl=monitor.browser_control.Controller(root)
    try:
        ctl.start({"model":"champion"})
        for _ in range(100):
            if not ctl.launching:break
            time.sleep(.02)
        assert ctl.error and not ctl.token and not ctl.request.exists()
    finally:ctl.close()
    print("ZERO REWARD AND FAILED AUTO PAUSE PASS")
    # Fake cgroup mount (no modification to host settings).
    cg=root/"cgroup";cg.mkdir();(cg/"memory.max").write_text(str(1024*1048576));(cg/"memory.current").write_text(str(768*1048576))
    membership=root/"membership";membership.write_text("0::/\n")
    assert resource_plan.effective_available_mib(4096,membership,cg)==256
    (root/"champion.bin").write_bytes(model(1));(root/"working-policy.bin").write_bytes(model(2))
    with monitor.server(root,0) as srv:
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        base=f"http://127.0.0.1:{srv.server_port}"
        def request(path,body=None,headers=None,code=200):
            try:
                with urlopen(Request(base+path,data=body,headers=headers or {}),timeout=10) as r:
                    assert r.status==code;return r.headers,r.read()
            except HTTPError as e:
                assert e.code==code,(e.code,code,e.read());return e.headers,b""
        _,b=request("/api/settings");ctl=json.loads(b)["control_token"]
        def configure(action,source="champion"):
            return json.loads(request("/api/settings/mobile",json.dumps(dict(action=action,source=source)).encode(),{"Content-Type":"application/json","X-Antiyoy-Token":ctl})[1])
        request("/api/mobile/model",code=401)
        token=configure("rotate")["token"];auth={"Authorization":"Bearer "+token}
        headers,b=request("/api/mobile/model",headers=auth);assert b==model(1)
        sha=hashlib.sha256(b).hexdigest();assert headers["ETag"]=='"'+sha+'"'
        request("/api/mobile/model",headers=dict(auth,**{"If-None-Match":headers["ETag"]}),code=304)
        configure("source","current");assert request("/api/mobile/model",headers=auth)[1]==model(2)
        d=dict(schema=1,outcome="won",winner=0,model_sha256=sha,size=1,bots=1,seed=8,compatible=True,eligible=True,invalid="",actions=8,turns=1,skipped=0,family_rows=4,spatial_rows=4,timestamp_ms=1)
        def archive(result,path=None):
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,"w") as z:
                z.writestr("human-result.json",json.dumps(result))
                if path:z.writestr(path,b"bad")
                else:
                    for n,w in zip(human_replay.NAMES,human_replay.WIDTHS):
                        row=bytearray(w*4);struct.pack_into("<ff",row,f.INPUTS*4,3,1)
                        z.writestr(n,bytes(row)*4)
            return buf.getvalue()
        replay="/api/mobile/replay/"+("c"*20);upload=dict(auth,**{"Content-Type":"application/zip"})
        request(replay,archive(d,"../evil"),upload,400)
        request(replay,archive(dict(d,model_sha256="b"*64)),upload,400)
        assert json.loads(request(replay,archive(d),upload)[1])["eligible"]
        assert json.loads(request(replay,archive(d),upload)[1])["duplicate"]
        rows=human_replay.manifests(root);assert len(rows)==1 and human_replay.verified(*rows[0],False)
        configure("disable");request("/api/mobile/model",headers=auth,code=401)
        srv.shutdown();th.join()
    print("MOBILE HTTP: AUTH, EXACT SHA, ETAG, UPLOAD, DEDUP, VALIDATION, REVOCATION PASS")

# Forced parent failure: a dedicated guard must retain the lock while reaping
# its own group, and must not signal the test runner.
import subprocess,signal,fcntl
with tempfile.TemporaryDirectory() as d:
    root=Path(d);guard=Path(c.__file__).with_name("process_guard.py")
    ownercode="""import fcntl,os,subprocess,sys,time
from pathlib import Path
root=Path(sys.argv[1]);guard=sys.argv[2]
with (root/'lock').open('w') as f:
 fcntl.flock(f,fcntl.LOCK_EX)
 child=subprocess.Popen([sys.executable,guard,str(os.getpid()),sys.executable,'-c','import os,time;from pathlib import Path;Path("pid").write_text(str(os.getpid()));time.sleep(60)'],cwd=root,start_new_session=True,pass_fds=(f.fileno(),))
 (root/'guard').write_text(str(child.pid))
 time.sleep(60)
"""
    owner=subprocess.Popen([sys.executable,"-c",ownercode,str(root),str(guard)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        until=time.monotonic()+5
        while not (root/"pid").exists() and time.monotonic()<until:time.sleep(.02)
        assert (root/"pid").exists()
        owner.kill();owner.wait(timeout=5)
        with (root/"lock").open("a") as lock:
            until=time.monotonic()+8
            while True:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    assert time.monotonic()<until;time.sleep(.05)
        child=int((root/"pid").read_text())
        stat=Path("/proc")/str(child)/"stat"
        if stat.exists():assert stat.read_text().rsplit(")",1)[1].split()[0]=="Z"
    finally:
        if owner.poll() is None:owner.kill();owner.wait()
        if (root/"guard").exists():
            try:os.killpg(int((root/"guard").read_text()),signal.SIGKILL)
            except ProcessLookupError:pass
    print("PARENT SIGKILL / CHILD GROUP CLEANUP / TRAINER LOCK PASS")
