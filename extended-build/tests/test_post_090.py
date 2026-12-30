"""Offline regression for phone archive integrity and process-group cleanup."""
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import mobile_link
import human_replay
import model_format as fmt


def model(n):
    payload=bytearray(fmt.MODEL_SIZE-24)
    struct.pack_into(">f",payload,0,n)
    return struct.pack(">4I",0x41594e34,fmt.INPUTS,64,fmt.ACTIONS)+payload+struct.pack(">Q",zlib.crc32(payload))


def rejects(action):
    try:action()
    except ValueError:return
    raise AssertionError("invalid input accepted")


with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)
    link=mobile_link.MobileLink(root)
    link.config.write_text("[]")
    assert not link.public()["enabled"]
    assert link.configure({"action":"source","source":"current"})["source"]=="current"
    assert not link.public()["enabled"]
    token=link.configure({"action":"rotate"})["token"]
    assert link.authorize("Bearer "+token)
    raw=model(1)
    (root/"champion.bin").write_bytes(raw)
    digest,archive=link.model()
    assert digest==hashlib.sha256(raw).hexdigest() and archive.read_bytes()==raw
    # Corrupted content under a hash filename must not be delivered, including
    # on the fast path (cached source file identity is unchanged).
    archive.write_bytes(model(2))
    assert link.model()==(digest,archive) and archive.read_bytes()==raw
    # Also recover after a monitor restart with the same archive.
    archive.write_bytes(model(3))
    link=mobile_link.MobileLink(root)
    assert link.model()==(digest,archive) and archive.read_bytes()==raw

    result=dict(schema=1,outcome="won",winner=0,model_sha256=digest,size=1,
        bots=1,seed=5,compatible=True,eligible=True,invalid="",actions=8,turns=1,
        skipped=0,family_rows=4,spatial_rows=4,timestamp_ms=1)
    def packet(n=0):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,"w") as z:
            z.writestr("human-result.json",json.dumps(result))
            for name,width in zip(human_replay.NAMES,human_replay.WIDTHS):
                row=bytearray(width*4)
                struct.pack_into("<f",row,0,n)
                struct.pack_into("<ff",row,fmt.INPUTS*4,3,1)
                z.writestr(name,bytes(row)*4)
        return stream.getvalue()
    session="a"*20
    def accept(data,s=session):return link.accept(s,io.BytesIO(data),len(data))
    # A model was archived, but its bytes were corrupted before upload.
    archive.write_bytes(model(2))
    rejects(lambda:accept(packet()))
    assert not (root/"play-sessions"/session).exists()
    link.model()
    assert accept(packet())==dict(ok=True,duplicate=False,eligible=True,session=session)
    assert accept(packet())==dict(ok=True,duplicate=True,eligible=True,session=session)
    # Same metadata and lengths, different actual moves, must not be ACKed.
    rejects(lambda:accept(packet(1)))
    original=root/"play-sessions"/session
    assert (original/human_replay.NAMES[0]).read_bytes()[:4]==b"\x00"*4
    rows=human_replay.manifests(root)
    assert len(rows)==1 and human_replay.verified(*rows[0],False)
    # Revision 2 packets preserve diagnostic metadata and accept clean post-undo wins.
    result.update(recording_revision=2,undo_count=2,discarded_actions=5)
    new_session="b"*20
    assert accept(packet(),new_session)==dict(ok=True,duplicate=False,eligible=True,session=new_session)
    rows=human_replay.manifests(root)
    assert len(rows)==2 and all(human_replay.verified(*row,False) for row in rows)
    assert next(d for p,d in rows if p.name==new_session)["discarded_actions"]==5
    result.update(undo_count=0)
    rejects(lambda:accept(packet(),"c"*20))
    assert not (root/"play-sessions"/("c"*20)).exists()

    # New client handles all real countries, but never retroactively qualifies
    # a legacy nine-opponent capture. The archived packet is unchanged.
    result.update(recording_revision=3,undo_count=2,discarded_actions=5,bots=9,size=9)
    assert accept(packet(),"d"*20)["eligible"]
    result.update(bots=15)
    assert accept(packet(),"e"*20)["eligible"]
    result.update(recording_revision=2)
    rejects(lambda:accept(packet(),"f"*20))
    result.update(recording_revision=3,bots=16)
    rejects(lambda:accept(packet(),"0"*20))
    rows=human_replay.manifests(root)
    assert len(rows)==4 and all(human_replay.verified(*row,False) for row in rows)

    # Malformed config, revocation and no authorization bypass.
    link.configure({"action":"disable"})
    assert not link.authorize("Bearer "+token)
    print("MOBILE ARCHIVE REPAIR / EXACT REPLAY DEDUP / REVOCATION PASS")


def live(pid):
    try:return (Path("/proc")/str(pid)/"stat").read_text().rsplit(")",1)[1].split()[0]!="Z"
    except FileNotFoundError:return False


with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);lock_path=root/"lock";pid_file=root/"worker"
    # The immediate child exits normally while a real worker sleeps in the
    # same session. The guard must not exit until it has stopped that worker.
    child_code="""
import subprocess,sys,time
from pathlib import Path
p=subprocess.Popen([sys.executable,'-c','import os,time;from pathlib import Path;Path("worker").write_text(str(os.getpid()));time.sleep(60)'])
until=time.monotonic()+3
while not Path("worker").exists() and time.monotonic()<until:time.sleep(.02)
"""
    with lock_path.open("w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        guard=subprocess.Popen([sys.executable,str(HERE/"process_guard.py"),str(os.getpid()),
            sys.executable,"-c",child_code],cwd=root,start_new_session=True,
            pass_fds=(lock.fileno(),),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            assert guard.wait(timeout=25)==0
            assert pid_file.exists() and not live(int(pid_file.read_text()))
        finally:
            if guard.poll() is None:
                try:os.killpg(guard.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                guard.wait(timeout=5)
    print("EXITED LAUNCHER / ORPHAN WORKER CLEANUP PASS")

# No HTTP requests: maintenance thread owns startup-failure cleanup.
from test_monitor import monitor

def wait_for(predicate,timeout=8):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.025)
    raise AssertionError("Browser lifecycle timeout")

with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);ctl=monitor.browser_control.Controller(root)
    try:
        # Simulate the asynchronous part of launch after Popen succeeds.
        with ctl.lock:
            ctl.launch_owned_pause=True;ctl.request_pause()
            ctl.process=subprocess.Popen([sys.executable,"-c","raise SystemExit(7)"],start_new_session=True)
            ctl.startup_deadline=time.monotonic()+120
        def stopped():
            with ctl.lock:return ctl.process is None
        wait_for(stopped)
        assert not ctl.request.exists() and ctl.token is None and "7" in ctl.error
        # Explicit pause during an automatic launch transfers ownership to
        # the user; a later asynchronous failure must preserve that pause.
        with ctl.lock:
            ctl.launch_owned_pause=True;ctl.request_pause()
            ctl.process=subprocess.Popen([sys.executable,"-c","raise SystemExit(9)"],start_new_session=True)
            ctl.startup_deadline=time.monotonic()+120
            ctl.pause()
        wait_for(stopped)
        assert ctl.request.exists() and ctl.token and "9" in ctl.error
        ctl.resume()
        # Live but hung startup without an attestation; write the graceful
        # stop marker and release just the match's own pause lease.
        session=root/"play-sessions"/("b"*20);session.mkdir(parents=True)
        with ctl.lock:
            ctl.launch_owned_pause=True;ctl.request_pause();ctl.session=session
            ctl.process=subprocess.Popen([sys.executable,"-c",
                "import time;from pathlib import Path;\nwhile not Path('stop').exists():time.sleep(.02)"],
                cwd=session,start_new_session=True)
            ctl.startup_deadline=time.monotonic()-.01
        def stopped():
            with ctl.lock:return ctl.process is None
        wait_for(stopped)
        assert (session/"stop").exists() and not ctl.request.exists() and "вовремя" in ctl.error
        ctl.resume()
        # A live process that attests to the wrong model/protocol must stop
        # automatically even when nobody queries the monitor's HTTP status.
        session=root/"play-sessions"/("c"*20);session.mkdir(parents=True)
        (session/"game.json").write_text(json.dumps({"play_protocol":-1}))
        with ctl.lock:
            ctl.launch_owned_pause=True;ctl.request_pause();ctl.session=session
            ctl.process=subprocess.Popen([sys.executable,"-c",
                "import time;from pathlib import Path;\nwhile not Path('stop').exists():time.sleep(.02)"],
                cwd=session,start_new_session=True)
            ctl.startup_deadline=time.monotonic()+120
        wait_for(stopped)
        assert not ctl.request.exists() and "не подтвердил точную модель" in ctl.error
    finally:ctl.close()
    print("BROWSER EXIT / EXPLICIT PAUSE / STARTUP WATCHDOG PASS")

# A malformed checkpoint schema must not bypass Adam digest verification.
import checkpoint_commit
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);raw=model(1)
    (root/"progress-policy.bin").write_bytes(raw)
    (root/"progress-optimizer.pt").write_bytes(b"adam")
    meta=dict(checkpoint_schema=1,ppo_games=1,ppo_samples=3,
        model_sha256=hashlib.sha256(raw).hexdigest(),
        optimizer_sha256=hashlib.sha256(b"adam").hexdigest())
    journal=root/"progress.json";journal.write_text(json.dumps(meta))
    assert checkpoint_commit.verify(root) is not None
    for invalid in (2,True,None,"1"):
        journal.write_text(json.dumps(dict(meta,checkpoint_schema=invalid)))
        assert checkpoint_commit.verify(root) is None
    print("CHECKPOINT SCHEMA / ADAM VERIFICATION PASS")
