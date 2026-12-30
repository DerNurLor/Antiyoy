"""Private LAN admission and optional password login, configurable live."""
import collections
import hashlib
import hmac
import ipaddress
import json
import secrets
import subprocess
import threading
import time
from http.cookies import SimpleCookie, CookieError

LOCAL_NETS=tuple(ipaddress.IPv4Network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16","100.64.0.0/10"))
COOKIE="antiyoy_session"

def private_ip(address):return any(address in n for n in LOCAL_NETS)

def local_interfaces():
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

def password_record(password):
    if not isinstance(password,str) or not password:raise ValueError("Введи пароль или выключи защиту паролем.")
    salt=secrets.token_bytes(16)
    return {"salt":salt.hex(),"hash":hashlib.scrypt(password.encode(),salt=salt,n=16384,r=8,p=1).hex()}

def valid_record(record):
    if record is None:return True
    try:return set(record)=={"salt","hash"} and len(bytes.fromhex(record["salt"]))==16 and len(bytes.fromhex(record["hash"]))==64
    except (ValueError,TypeError,KeyError):return False

def verify_password(password,record):
    if not isinstance(password,str) or not valid_record(record) or record is None:return False
    expected=hashlib.scrypt(password.encode(),salt=bytes.fromhex(record["salt"]),n=16384,r=8,p=1)
    return hmac.compare_digest(expected,bytes.fromhex(record["hash"]))

class Access:
    def __init__(self,lan=False,password=None,secure=False,interfaces=None,record=None):
        self.secure=secure;self.lock=threading.RLock()
        self.interfaces=tuple(local_interfaces() if interfaces is None else interfaces)
        self.failed=collections.OrderedDict();self.sessions=collections.OrderedDict()
        self.lan=bool(lan);self.record=password_record(password) if password else record
        if not valid_record(self.record):raise ValueError("Некорректная запись пароля")
    def update(self,lan,record):
        if not valid_record(record):raise ValueError("Некорректная запись пароля")
        with self.lock:
            if bool(lan)!=self.lan or record!=self.record:
                self.sessions.clear();self.failed.clear()
            self.lan=bool(lan);self.record=record
    def refresh_interfaces(self):
        found=local_interfaces()
        with self.lock:self.interfaces=found
    @staticmethod
    def local_admin(host,peer,port):
        try:return ipaddress.IPv4Address(peer).is_loopback and host.lower() in (f"127.0.0.1:{port}",f"localhost:{port}")
        except ValueError:return False
    def allowed(self,host,origin,peer,port):
        try:a=ipaddress.IPv4Address(peer)
        except ValueError:return False
        host=host.lower()
        with self.lock:
            local=self.local_admin(host,peer,port)
            if not local:
                if not (self.lan and (a.is_loopback or (private_ip(a) and any(a in i.network for i in self.interfaces)))):return False
                if host not in {f"{i.ip}:{port}" for i in self.interfaces}:return False
            scheme="https" if self.secure else "http"
            return not origin or origin==f"{scheme}://{host}"
    def authenticate(self,cookie,host,peer,port):
        if self.local_admin(host,peer,port):return True
        with self.lock:
            if not self.lan:return False
            if self.record is None:return True
            try:
                cookies=SimpleCookie();cookies.load(cookie or "")
                entry=cookies.get(COOKIE);key=entry.value if entry else ""
            except (CookieError,ValueError):return False
            row=self.sessions.get(key)
            return bool(row and row[0]==peer and row[1]>time.monotonic())
    def login(self,password,peer):
        # Serialize password checks and throttle guessing, including malformed attempts.
        with self.lock:
            if not self.lan or self.record is None:return "disabled",None
            now=time.monotonic()
            for k,(stamp,n) in list(self.failed.items()):
                if now-stamp>=60:self.failed.pop(k,None)
            row=self.failed.get(peer)
            if row and row[1]>=8:return "limited",None
            if not verify_password(password,self.record):
                if len(self.failed)>=256 and peer not in self.failed:self.failed.popitem(last=False)
                self.failed[peer]=(row[0] if row else now,(row[1] if row else 0)+1)
                return "required",None
            self.failed.pop(peer,None)
            key=secrets.token_urlsafe(32)
            for k,v in list(self.sessions.items()):
                if v[1]<=now:self.sessions.pop(k,None)
            if len(self.sessions)>=128:self.sessions.popitem(last=False)
            self.sessions[key]=(peer,now+86400*7)
            return "ok",key
    def cookie(self,key):
        return f"{COOKIE}={key}; Path=/; HttpOnly; SameSite=Strict; Max-Age=604800"+("; Secure" if self.secure else "")
