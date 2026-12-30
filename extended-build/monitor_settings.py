"""Local monitor preferences. Secrets never enter the status/export API."""
import json
import os
from pathlib import Path
import tempfile
import threading
import monitor_access
from telegram_bot import TOKEN_RE

FILENAME=".monitor-settings.json"
DEFAULT={"lan":False,"password":None,"telegram_enabled":False,"telegram_token":None}
def private_json(path,value):
    path=Path(path)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,prefix=".monitor-",delete=False) as f:
        try:
            os.fchmod(f.fileno(),0o600)
            json.dump(value,f,ensure_ascii=False);f.flush();os.fsync(f.fileno());os.replace(f.name,path)
        finally:
            if os.path.exists(f.name):os.unlink(f.name)

class Settings:
    def __init__(self,root):
        self.path=root/FILENAME;self.lock=threading.RLock();self.error=None
        self.value=dict(DEFAULT)
        try:
            if self.path.is_symlink():raise ValueError()
            d=json.loads(self.path.read_text())
            if not isinstance(d,dict) or set(d)!=set(DEFAULT):raise ValueError()
            if type(d["lan"]) is not bool or type(d["telegram_enabled"]) is not bool or not monitor_access.valid_record(d["password"]):raise ValueError()
            if d["telegram_token"] is not None and (not isinstance(d["telegram_token"],str) or not TOKEN_RE.fullmatch(d["telegram_token"])):raise ValueError()
            if d["telegram_enabled"] and not d["telegram_token"]:raise ValueError()
            self.value=d
        except FileNotFoundError:pass
        except (OSError,ValueError,TypeError,KeyError):
            self.error="Не удалось прочитать настройки. Доступ из LAN и Telegram отключены. Сохрани настройки заново."
    def save(self,d):
        private_json(self.path,d);self.value=d;self.error=None
    def update_lan(self,d):
        if type(d.get("enabled")) is not bool or type(d.get("password_enabled")) is not bool:raise ValueError("Некорректные настройки LAN")
        with self.lock:
            value=dict(self.value,lan=d["enabled"])
            if not d["password_enabled"]:value["password"]=None
            elif "password" in d:
                value["password"]=monitor_access.password_record(d["password"])
            elif value["password"] is None:raise ValueError("Введи пароль или выключи защиту паролем.")
            self.save(value);return value
    def update_telegram(self,d):
        if type(d.get("enabled")) is not bool:raise ValueError("Некорректная настройка Telegram")
        with self.lock:
            value=dict(self.value,telegram_enabled=d["enabled"])
            if "token" in d:
                token=d["token"]
                if token is not None and (not isinstance(token,str) or not TOKEN_RE.fullmatch(token)):raise ValueError("Неверный формат токена BotFather.")
                value["telegram_token"]=token
            if value["telegram_enabled"] and not value["telegram_token"]:raise ValueError("Введите токен BotFather.")
            self.save(value);return value
