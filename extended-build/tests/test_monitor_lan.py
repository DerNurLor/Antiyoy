"""Authenticated LAN access, and unchanged loopback-only defaults."""
import base64
import ipaddress
import json
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_monitor import monitor
import monitor_access

def test_lan():
    iface=ipaddress.IPv4Interface("192.168.9.9/24")
    access=monitor_access.Access(True,"testpassword123",interfaces=[iface])
    assert access.allowed("192.168.9.9:8765","http://192.168.9.9:8765","192.168.9.10",8765)
    assert not access.allowed("192.168.9.9:8765",None,"192.168.10.10",8765)
    assert not access.allowed("192.168.9.9:8765",None,"8.8.8.8",8765)
    assert not access.allowed("evil.example:8765",None,"192.168.9.10",8765)
    https=monitor_access.Access(True,"testpassword123",secure=True,interfaces=[iface])
    assert not https.allowed("192.168.9.9:8765","http://192.168.9.9:8765","192.168.9.10",8765)
    assert https.allowed("192.168.9.9:8765","https://192.168.9.9:8765","192.168.9.10",8765)
    for _ in range(8):assert access.authenticate("Basic wrong","192.168.9.10")=="required"
    assert access.authenticate(access.authorization,"192.168.9.10")=="limited"
    with tempfile.TemporaryDirectory() as tmp, patch.object(monitor_access,"local_interfaces",return_value=(iface,)):
        root=Path(tmp)
        with monitor.server(root,0,lan=True,password="testpassword123") as srv:
            assert srv.server_address[0]=="0.0.0.0"
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            base=f"http://127.0.0.1:{srv.server_port}"
            auth={"Authorization":"Basic "+base64.b64encode(b"antiyoy:testpassword123").decode()}
            def get(path,headers=None,data=None,expected=200):
                req=Request(base+path,headers=headers or {},data=data)
                try:
                    with urlopen(req,timeout=5) as r:
                        assert r.status==expected
                        return r.read()
                except HTTPError as e:
                    assert e.code==expected,(e.code,expected,path)
                    if expected==401:assert "Basic" in e.headers["WWW-Authenticate"]
            try:
                get("/",expected=401);get("/api/status",expected=401);get("/api/export",expected=401)
                get("/api/status",{"Authorization":"Basic bad"},expected=401)
                d=json.loads(get("/api/status",auth));token=d["play"]["control_token"]
                get("/api/status",dict(auth,Host="evil.example"),expected=403)
                get("/api/status",dict(auth,Origin="http://evil.example"),expected=403)
                get("/api/play/pause",dict(auth,**{"Content-Type":"application/json"}),b"{}",403)
                headers=dict(auth,**{"Content-Type":"application/json","X-Antiyoy-Token":token,"Origin":base})
                payload=json.dumps({"resources":{"workers":4,"reserve_mib":2048,"inference_batch":8}}).encode()
                assert json.loads(get("/api/resources",headers,payload))["resources"]["workers"]==4
                raw=get("/api/export",auth)
                assert token.encode() not in raw and b"testpassword123" not in raw
            finally:srv.shutdown();t.join()
    print("MONITOR LAN AUTH PASS")
if __name__=="__main__":test_lan()
