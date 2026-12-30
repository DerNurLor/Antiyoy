"""Owner-only Telegram commands with a fake network API, real report/resource writes."""
import gzip
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from test_monitor import monitor
from telegram_bot import Bot, TelegramAPI, TelegramError, OWNER_FILE, png_map
import resource_plan as resources

class FakeAPI:
    def __init__(self):self.calls=[];self.uploads=[]
    def call(self,method,**payload):self.calls.append((method,payload));return True
    def upload(self,method,field,chat_id,filename,mime,file,caption=""):
        file.seek(0)
        self.uploads.append((method,chat_id,filename,mime,file.read(),caption))

class FakeController:
    def __init__(self):self.lock=threading.RLock();self.pauses=0;self.resumes=0;self.playing=False
    def pause(self):self.pauses+=1
    def resume(self):self.resumes+=1
    def state(self):return {"playing":self.playing,"launching":False,"control_token":"PRIVATE-CONTROL"}
    def frame(self):return None

def message(text,chat_id=42,sender=None,kind="private"):
    return {"message":{"text":text,"chat":{"type":kind,"id":chat_id},"from":{"id":chat_id if sender is None else sender}}}

def callback(text,chat_id=42):
    return {"callback_query":{"data":text,"id":"cb1","from":{"id":chat_id},"message":{"chat":{"type":"private","id":chat_id}}}}

def test_bot():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);api=FakeAPI();ctl=FakeController()
        state={"running":True,"active_run":"run","state":{"completed_cycles":1,"ppo_games":768,"champion_sha256":"a"*64},
               "config":{"games":768},"progress":{"ppo_games":64,"ppo_samples":12000},
               "parallel_fresh":True,"parallel_age_ms":100,"parallel":{"phase":"rollout","workers":6,"busy":5,"rollout_target":64,"rollout_collected":6},
               "live":{"cells":[[1,2,0,3,0],[1,3,0,0,1]],"nations":[{"id":0}],"round":2,"round_limit":120},
               "live_fresh":True,"snapshot_age_ms":100,"selected_worker":0,
               "history":[{"event":"completed","run":"old","total_ppo_games":768}],
               "human_experience":{"matches":1,"wins":1,"victories_available":1,"rows":100}}
        (root/"history.jsonl").write_text(json.dumps(state["history"][0])+"\n")
        b=Bot(root,None,ctl,lambda *args:dict(state,play=ctl.state()),threading.RLock(),api=api,log=lambda *a,**kw:None)
        b.bot_id=123;b.code="code";b.code_until=time.monotonic()+10
        b.handle(message("/start code",kind="group"));b.handle(message("/start code",sender=7));b.handle(message("/start wrong"))
        assert b.owner is None
        b.handle(message("/start code"));assert b.owner["chat_id"]==42
        assert (root/OWNER_FILE).stat().st_mode&0o777==0o600
        b.handle(message("/pause",chat_id=19));b.handle(callback("set:workers:16",chat_id=19));b.handle(message("/pause",kind="group"))
        assert ctl.pauses==0 and resources.load_control(root)["workers"] is None
        b.handle(message("/status"));assert "832" in api.calls[-1][1]["text"]
        b.handle(message("/workers 6"));b.handle(callback("set:reserve:2048"));b.handle(message("/inference 12"))
        c=resources.load_control(root);assert [c[k] for k in ("workers","reserve_mib","inference_batch")]==[6,2048,12]
        b.handle(message("/workers 999"));assert resources.load_control(root)["workers"]==6
        b.handle(message("/inference auto"));assert resources.load_control(root)["inference_batch"] is None
        b.handle(message("/pause"));assert ctl.pauses==1
        ctl.playing=True;b.handle(message("/resume"));assert ctl.resumes==0
        ctl.playing=False;b.handle(message("/resume"));assert ctl.resumes==1
        b.handle(message("/report"));assert api.uploads[-1][2].endswith(".json")
        d=json.loads(api.uploads[-1][4]);assert d["mode"]=="compact" and b"PRIVATE-CONTROL" not in api.uploads[-1][4]
        b.handle(message("/fullreport"));assert api.uploads[-1][2].endswith(".json.gz")
        assert json.loads(gzip.decompress(api.uploads[-1][4]))["history"]==state["history"]
        b.handle(message("/map"));assert api.uploads[-1][4].startswith(b"\x89PNG\r\n\x1a\n")
        b.handle(message("/notify off"));assert not b.owner["notifications"]
        b.handle(message("/notify on"));assert b.owner["notifications"]
        with patch("telegram_bot.time.monotonic",return_value=100):
            b.notify()
        state["state"]["completed_cycles"]=2;state["state"]["champion_sha256"]="b"*64
        n=len(api.calls)
        with patch("telegram_bot.time.monotonic",return_value=120):b.notify()
        assert len(api.calls)==n+2 and "Новый чемпион" in api.calls[-1][1]["text"]
        state["running"]=False
        with patch("telegram_bot.time.monotonic",return_value=140):b.notify()
        with patch("telegram_bot.time.monotonic",return_value=160):b.notify()
        assert "остановилось" in api.calls[-1][1]["text"]
        api_real=TelegramAPI("123456:"+("A"*30))
        try:api_real._decode(b'[]',200)
        except TelegramError:pass
        else:raise AssertionError("Invalid response accepted")
        try:api_real._decode(b'{"ok":false,"error_code":429,"parameters":{"retry_after":15}}',200)
        except TelegramError as e:assert e.status==429 and e.retry==15
        else:raise AssertionError("API error accepted")
    print("TELEGRAM OWNER / CONTROLS / REPORTS / NOTIFICATIONS PASS")

if __name__=="__main__":test_bot()
