"""Real process startup, without GPU or engine, with a stub trainer entrypoint."""
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from test_monitor import monitor
import trainer_control as tc
from telegram_bot import Bot
from test_telegram_bot import FakeAPI,FakeController,message,callback

def test_start():
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp);root=base/"training";root.mkdir();here=base/"extended-build";here.mkdir()
        # Use the actual Popen path; the stub acquires the same exclusive lock
        # and verifies arguments, then exits. No real model/training is changed.
        (here/"train-forever.py").write_text("""
import fcntl,json,os,sys,time
from pathlib import Path
root=Path(sys.argv[sys.argv.index('--data-dir')+1])
with (root/'.lock').open('w') as f:
 fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
 (root/'argv.json').write_text(json.dumps(sys.argv[1:]))
 assert 'ANTIYOY_TELEGRAM_TOKEN' not in os.environ
 print('TRAINER STARTED',flush=True)
 time.sleep(1.0)
""")
        ctl=FakeController();t=tc.Trainer(root,ctl)
        try:t.start()
        except ValueError:pass
        else:raise AssertionError("Missing state allowed to initialize")
        for n in ("state.json","champion.bin","working-policy.bin"):(root/n).write_text("{}")
        old=tc.parse_options("--backend cuda --workers 2 --minibatch 2048 --rollout-games 64 --league --tf32")
        old.pop("fixed_cache")
        (root/tc.RECIPE).write_text(json.dumps(old))
        migrated,source=tc.previous_options(root)
        assert source=="saved" and migrated==dict(old,fixed_cache=True)
        t.save("--backend cuda --workers 2 --minibatch 2048 --rollout-games 64 --league --tf32 --no-fixed-cache")
        try:t.save("--data-dir /tmp/other --fresh-model")
        except ValueError:pass
        else:raise AssertionError("Unsafe options accepted")
        api=FakeAPI()
        b=Bot(root,None,ctl,lambda *a:{},threading.RLock(),api=api,trainer=t,log=lambda *a,**kw:None)
        b.bot_id=123;b.code="code";b.code_until=time.monotonic()+10
        with patch.object(tc,"HERE",here),patch.dict("os.environ",{"ANTIYOY_TELEGRAM_TOKEN":"PRIVATE"}):
            b.handle(message("/start code"));assert t.process is None
            b.handle(message("/start",chat_id=9));assert t.process is None
            ctl.playing=True;b.handle(message("/start"));assert t.process is None
            ctl.playing=False;b.handle(message("/start"));assert t.process is not None
            original=t.process
            b.handle(callback("train"));assert t.process is original
            deadline=time.monotonic()+4
            while not (root/"argv.json").exists() and time.monotonic()<deadline:time.sleep(.02)
            args=json.loads((root/"argv.json").read_text())
            assert args[:2]==["--data-dir",str(root)] and "--fresh-model" not in args and "--league" in args
            assert args[args.index("--minibatch")+1]=="2048" and "--no-fixed-cache" in args
            assert t.state()["running"]
            original.wait(timeout=5);assert t.state()["exit_code"]==0 and "TRAINER STARTED" in t.log_tail()
        assert tc.Trainer(root,ctl).options["minibatch"]==2048 and not tc.Trainer(root,ctl).options["fixed_cache"]
    print("REAL DETACHED TRAINER PROCESS / OWNER START / SAFE ARGUMENTS PASS")
if __name__=="__main__":test_start()
