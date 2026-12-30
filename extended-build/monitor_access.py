"""Private LAN access for the monitor. Default is still loopback-only."""
import base64
import collections
import hmac
import ipaddress
import json
import subprocess
import threading
import time

# Explicit local-only ranges. No public-address interfaces or WAN clients.
LOCAL_NETS=tuple(ipaddress.IPv4Network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16","100.64.0.0/10"))

def private_ip(address):
    return any(address in n for n in LOCAL_NETS)

def local_interfaces():
    """Read actual connected IPv4 networks; don't infer /24 or trust Host."""
    try:
        raw=subprocess.check_output(["ip","-j","-4","addr","show","up"],timeout=3,text=True,stderr=subprocess.DEVNULL)
        result=[]
        for iface in json.loads(raw):
            for entry in iface.get("addr_info",[]):
                if entry.get("family")!="inet":continue
                addr=ipaddress.IPv4Address(entry["local"]);prefix=entry["prefixlen"]
                if private_ip(addr) and type(prefix) is int and 8<=prefix<=32:
                    result.append(ipaddress.IPv4Interface(f"{addr}/{prefix}"))
        return tuple(sorted(set(result),key=str))
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):return ()

class Access:
    def __init__(self,lan=False,password=None,secure=False,interfaces=None):
        self.lan=lan;self.secure=secure
        self.interfaces=tuple(local_interfaces() if interfaces is None else interfaces) if lan else ()
        self.hosts={"127.0.0.1","localhost"}|{str(i.ip) for i in self.interfaces}
        if lan:
            if not isinstance(password,str) or not 12<=len(password)<=128 or any(ord(c)<32 for c in password):
                raise ValueError("LAN password must contain 12–128 printable characters")
            self.authorization="Basic "+base64.b64encode(("antiyoy:"+password).encode("utf-8")).decode("ascii")
        else:self.authorization=None
        self.failed=collections.OrderedDict();self.lock=threading.Lock()
    def allowed(self,host,origin,peer,port):
        try:a=ipaddress.IPv4Address(peer)
        except ValueError:return False
        if not (a.is_loopback or (self.lan and private_ip(a) and any(a in i.network for i in self.interfaces))):return False
        hosts={f"{x}:{port}" for x in self.hosts}
        if host.lower() not in hosts:return False
        scheme="https" if self.secure else "http"
        return not origin or origin in {f"{scheme}://{x}" for x in hosts}
    def authenticate(self,header,peer):
        if self.authorization is None:return "ok"
        now=time.monotonic()
        with self.lock:
            for k,(stamp,n) in list(self.failed.items()):
                if now-stamp>=60:self.failed.pop(k,None)
            row=self.failed.get(peer)
            if row and row[1]>=8:return "limited"
            match=isinstance(header,str) and len(header)<=1024 and hmac.compare_digest(header.encode("utf-8"),self.authorization.encode("ascii"))
            if match:self.failed.pop(peer,None);return "ok"
            if header:
                if len(self.failed)>=256 and peer not in self.failed:self.failed.popitem(last=False)
                self.failed[peer]=(row[0] if row else now,(row[1] if row else 0)+1)
            return "required"
