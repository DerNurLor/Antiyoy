"""Regression: finishing browser play must resume or really launch training."""
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from test_monitor import monitor, post, request
import trainer_control as tc

def wait_for(predicate,timeout=8):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        val=predicate()
        if val:return val
        time.sleep(.025)
    raise AssertionError("Timed out")

def test_resume():
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp);root=base/"training";root.mkdir();here=base/"extended-build";here.mkdir()
        (root/"state.json").write_text("{}")
        (root/"champion.bin").write_bytes(b"test-champion")
        (root/"working-policy.bin").write_bytes(b"test-working")
        session=root/"play-sessions"/("a"*20);session.mkdir(parents=True)
        record=dict(schema=1,outcome="won",winner=0,model_sha256="b"*64,size=1,bots=1,seed=5,
            compatible=True,eligible=True,invalid="",actions=9,turns=4,skipped=0,family_rows=5,spatial_rows=8,timestamp_ms=int(time.time()*1000))
        # Stub browser render thread writes its final manifest only when the
        # monitor requests a clean stop. The trainer must not race that write.
        game_script=base/"game.py"
        game_script.write_text("""import json,sys,time
from pathlib import Path
p=Path(sys.argv[1])
while not (p/'stop').exists():time.sleep(.02)
(p/'human-result.json').write_text(sys.argv[2])
""")
        (here/"train-forever.py").write_text("""import fcntl,json,sys,time
from pathlib import Path
root=Path(sys.argv[sys.argv.index('--data-dir')+1])
# Deliberately delay lock acquisition to exercise the 'starting' state.
time.sleep(.4)
with (root/'.lock').open('w') as f:
 fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
 assert not (root/'.play-pause').exists()
 assert (root/'play-sessions'/('a'*20)/'human-result.json').exists()
 with (root/'starts').open('a') as log:log.write('1\\n')
 print('RESUMED TRAINER',flush=True)
 while not (root/'test-stop').exists():time.sleep(.02)
 # Inject an actual nonzero exit so the monitor cannot claim success.
 sys.exit(7)
""")
        captured=[]
        original=monitor.browser_control.Controller
        def factory(r):
            c=original(r);captured.append(c);return c
        with patch.object(tc,"HERE",here),patch.object(monitor.browser_control,"Controller",factory):
            with monitor.server(root,0) as srv:
                th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
                url=f"http://127.0.0.1:{srv.server_port}"
                ctl=captured[0]
                game=None
                try:
                    d=request(url);token=d["play"]["control_token"]
                    assert not d["trainer"]["running"] and d["trainer"]["can_start"]
                    # Case 1: the existing trainer is active. No second process
                    # may be created; release the pause only.
                    with (root/".lock").open("w") as lock:
                        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        post(url,"pause",token)
                        result=post(url,"resume",token)
                        assert result["trainer"]["running"] and not result["play"]["requested"]
                        assert not (root/"monitor-trainer.log").exists()
                    # Case 2: the trainer died while we were in a browser game.
                    with ctl.lock:
                        ctl.request_pause()
                        ctl.session=session
                        game=subprocess.Popen([sys.executable,str(game_script),str(session),json.dumps(record)],
                            start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                        ctl.process=game
                    d=request(url)
                    assert d["play"]["playing"] and d["play"]["paused"] and not d["trainer"]["running"]
                    assert not (session/"human-result.json").exists()
                    result=post(url,"resume",token)
                    assert result["ok"] and not result["play"]["requested"] and not result["play"]["playing"]
                    assert game.poll()==0 and json.loads((session/"human-result.json").read_text())==record
                    assert result["trainer"]["starting"] or result["trainer"]["running"]
                    # Another click, even before lock acquisition, must not
                    # spawn duplicate training. Starting is distinct from running.
                    again=post(url,"resume",token)
                    assert again["trainer"]["starting"] or again["trainer"]["running"]
                    wait_for(lambda:request(url)["trainer"]["running"])
                    wait_for(lambda:(root/"starts").exists())
                    assert (root/"starts").read_text()=="1\n"
                    d=request(url)
                    assert d["running"] and d["human_experience"]["wins"]==1 and d["human_experience"]["victories_available"]==1
                    assert (root/"working-policy.bin").read_bytes()==b"test-working"
                    (root/"test-stop").touch()
                    failed=wait_for(lambda:(d if (d:=request(url))["trainer"]["exit_code"]==7 else None))
                    assert not failed["trainer"]["running"] and not failed["trainer"]["starting"] and failed["trainer"]["can_start"]
                    assert "RESUMED TRAINER" in (root/"monitor-trainer.log").read_text()
                    print("FINISH MATCH / FLUSH HUMAN RESULT / REAL RESUME / NO DUPLICATE / EXIT DIAGNOSTICS PASS")
                finally:
                    (root/"test-stop").touch()
                    if game is not None and game.poll() is None:game.terminate();game.wait(timeout=5)
                    srv.shutdown();th.join()
if __name__=="__main__":test_resume()
