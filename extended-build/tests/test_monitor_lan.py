"""Live LAN toggling, optional password login, persistent private configuration."""
import ipaddress
import json
from pathlib import Path
import tempfile
import threading
import queue
import time
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_monitor import monitor
import monitor_access
from monitor_settings import FILENAME

def test_lan():
    iface=ipaddress.IPv4Interface("192.168.9.9/24")
    access=monitor_access.Access(True,"x",interfaces=[iface])
    assert access.allowed("192.168.9.9:8765","http://192.168.9.9:8765","192.168.9.10",8765)
    assert not access.allowed("192.168.9.9:8765",None,"192.168.10.10",8765)
    assert not access.allowed("192.168.9.9:8765",None,"8.8.8.8",8765)
    assert not access.allowed("localhost:8765",None,"192.168.9.10",8765)
    https=monitor_access.Access(True,"x",secure=True,interfaces=[iface])
    assert not https.allowed("192.168.9.9:8765","http://192.168.9.9:8765","192.168.9.10",8765)
    assert https.allowed("192.168.9.9:8765","https://192.168.9.9:8765","192.168.9.10",8765)
    for _ in range(8):assert access.login("wrong","192.168.9.10")[0]=="required"
    assert access.login("x","192.168.9.10")[0]=="limited"
    with tempfile.TemporaryDirectory() as tmp, patch.object(monitor_access,"local_interfaces",return_value=(iface,)):
        root=Path(tmp)
        with monitor.server(root,0) as srv:
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            base=f"http://127.0.0.1:{srv.server_port}";remote={"Host":f"{iface.ip}:{srv.server_port}"}
            def req(path,headers=None,data=None,expected=200):
                req=Request(base+path,headers=headers or {},data=data)
                try:
                    with urlopen(req,timeout=10) as r:
                        assert r.status==expected
                        return r.read(),r.headers
                except HTTPError as e:
                    assert e.code==expected,(e.code,expected,path)
                    return e.read(),e.headers
            def decode(path,headers=None):return json.loads(req(path,headers)[0])
            def post(path,value,headers=None,expected=200):
                return req(path,{"Content-Type":"application/json",**(headers or {})},json.dumps(value).encode(),expected)
            try:
                local=decode("/api/settings");assert local["admin"] and not local["lan"]["enabled"]
                token=local["control_token"];admin={"X-Antiyoy-Token":token}
                req("/",remote,expected=403)
                # One-character password is intentionally supported.
                post("/api/settings/lan",{"enabled":True,"password_enabled":True,"password":"я"},admin)
                assert b'id="login"' in req("/",remote)[0]
                req("/api/status",remote,expected=401);req("/api/export",remote,expected=401)
                post("/api/login",{"password":"wrong"},remote,401)
                _,headers=post("/api/login",{"password":"я"},remote)
                auth=dict(remote,Cookie=headers["Set-Cookie"].split(";",1)[0])
                assert decode("/api/settings",auth)["admin"] is False
                assert "telegram" not in decode("/api/settings",auth)
                assert decode("/api/status",auth)["play"]["control_token"]==token
                post("/api/settings/telegram",{"enabled":False},dict(auth,**admin),403)
                req("/api/trainer/log",auth,expected=403)
                req("/api/status",dict(auth,Origin="http://evil.example"),expected=403)
                post("/api/play/pause",{},auth,403)
                post("/api/resources",{"resources":{"workers":4,"reserve_mib":2048,"inference_batch":8}},dict(auth,**admin))
                # Long passphrases and existing-session revocation.
                long="a"*2000+"🔑"
                post("/api/settings/lan",{"enabled":True,"password_enabled":True,"password":long},admin)
                req("/api/status",auth,expected=401)
                _,headers=post("/api/login",{"password":long},remote)
                assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
                post("/api/settings/lan",{"enabled":True,"password_enabled":False},admin)
                assert b'Antiyoy' in req("/",remote)[0];assert decode("/api/status",remote)["running"] is False
                post("/api/settings/lan",{"enabled":False,"password_enabled":False},admin)
                req("/",remote,expected=403)
                post("/api/settings/lan",{"enabled":True,"password_enabled":True,"password":"q"},admin)
                # Store token disabled; verify no secrets in any ordinary export.
                secret="123456:"+("A"*30)
                post("/api/settings/telegram",{"enabled":False,"token":secret},admin)
                assert secret.encode() not in req("/api/settings")[0]
                assert token.encode() not in req("/api/export")[0] and secret.encode() not in req("/api/export")[0]
                assert (root/FILENAME).stat().st_mode&0o777==0o600
                d=json.loads((root/FILENAME).read_text());assert set(d["password"])=={"salt","hash"}
                with patch.object(monitor,"status",side_effect=ValueError("broken telemetry")):
                    req("/api/status",expected=500)
                    assert decode("/api/settings")["admin"]
            finally:srv.shutdown();t.join()
        # Persisted preferences are restored without flags or terminal prompts.
        with monitor.server(root,0) as srv:
            assert srv.lan_interfaces==(iface,)
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            try:
                base=f"http://127.0.0.1:{srv.server_port}";d=json.loads(urlopen(base+"/api/settings").read())
                assert d["lan"]["enabled"] and d["lan"]["password_enabled"] and d["telegram"]["has_token"]
            finally:srv.shutdown();t.join()
    print("LIVE LAN / OPTIONAL PASSWORD / PERSISTENCE / INDEPENDENT SETTINGS PASS")
def test_bot_settings():
    # The real polling thread receives fake Telegram API updates, allowing
    # dynamic enable, pairing, disable/re-enable and owner reset to be tested.
    import telegram_bot
    from test_telegram_bot import message
    class API:
        def __init__(self,token):
            self.updates=queue.Queue();self.calls=[]
            apis.append(self)
        def call(self,method,**payload):
            self.calls.append((method,payload))
            if method=="getMe":return {"id":123,"username":"test_bot"}
            if method=="getUpdates":
                if payload.get("offset")==-1:return []
                try:return [self.updates.get(timeout=.05)]
                except queue.Empty:return []
            return True
    apis=[]
    with tempfile.TemporaryDirectory() as tmp,patch.object(telegram_bot,"TelegramAPI",API):
        root=Path(tmp)
        with monitor.server(root,0) as srv:
            th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
            base=f"http://127.0.0.1:{srv.server_port}"
            def get():return json.loads(urlopen(base+"/api/settings",timeout=3).read())
            token=get()["control_token"]
            def post(path,d):
                req=Request(base+"/api/settings/"+path,data=json.dumps(d).encode(),headers={"Content-Type":"application/json","X-Antiyoy-Token":token})
                return json.loads(urlopen(req,timeout=3).read())
            def wait(pred):
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    d=get()["telegram"]
                    if pred(d):return d
                    time.sleep(.025)
                raise AssertionError("Telegram status did not change")
            try:
                post("telegram",{"enabled":True,"token":"123456:"+("A"*30)})
                d=wait(lambda x:x.get("pairing_code"))
                apis[-1].updates.put(dict(message("/start "+d["pairing_code"]),update_id=10))
                wait(lambda x:x.get("paired"))
                post("telegram",{"enabled":False});assert get()["telegram"]["connection"]=="disabled"
                post("telegram",{"enabled":True});wait(lambda x:x.get("paired"))
                post("telegram-pair",{});d=wait(lambda x:x.get("pairing_code") and not x["paired"])
                apis[-1].updates.put(dict(message("/start "+d["pairing_code"],chat_id=77),update_id=11))
                wait(lambda x:x.get("paired"))
                assert json.loads((root/telegram_bot.OWNER_FILE).read_text())["chat_id"]==77
            finally:srv.shutdown();th.join()
    print("LIVE TELEGRAM CONFIG / PAIR / RESET PASS")

if __name__=="__main__":test_lan();test_bot_settings()
