"""Optional, owner-only Telegram controller of the local Antiyoy monitor.

No external dependencies. Only a fixed Telegram Bot API endpoint is used.
The bot token is supplied through environment/getpass, never written to reports.
"""
import gzip
import hmac
import http.client
import json
import math
import os
from pathlib import Path
import re
import secrets
import struct
import tempfile
import threading
import time
import zlib

import monitor_export
import resource_plan as resources

MAX_UPLOAD=48*1024*1024
OWNER_FILE=".telegram-owner.json"
TOKEN_RE=re.compile(r"[0-9]{5,}:[A-Za-z0-9_-]{20,}")
PHASES={"startup":"Запуск","rollout":"Сбор PPO-партий","optimization":"Обновление PPO","evaluation":"Контрольные матчи","paused":"Пауза","complete":"Цикл завершён"}
COMMANDS=[
    ("start","Запустить или продолжить обучение"),("menu","Главное меню"),("train","Запустить тренировку"),("status","Состояние и прогресс"),("resources","CPU, GPU, RAM, swap"),
    ("models","Чемпион и лига"),("cycles","Последние циклы"),("human","Твои игры и обучение"),
    ("map","Снимок карты"),("report","Компактный JSON"),("fullreport","Полный архив .json.gz"),
    ("pause","Поставить обучение на паузу"),("resume","Продолжить обучение"),
    ("settings","Управление ресурсами"),("workers","Число процессов: /workers 6 или auto"),
    ("reserve","Резерв RAM в МиБ: /reserve 2048"),("inference","Inference batch: /inference 8"),
    ("notify","Уведомления: /notify on или off"),("help","Список команд")]
MENU={"inline_keyboard":[
    [{"text":"📊 Статус","callback_data":"status"},{"text":"🖥 Ресурсы","callback_data":"resources"}],
    [{"text":"🏆 Модели","callback_data":"models"},{"text":"📈 Циклы","callback_data":"cycles"}],
    [{"text":"🎮 Мой опыт","callback_data":"human"},{"text":"🗺 Карта","callback_data":"map"}],
    [{"text":"📄 JSON","callback_data":"report"},{"text":"📦 Полный архив","callback_data":"fullreport"}],
    [{"text":"⏸ Пауза","callback_data":"pause"},{"text":"▶ Запуск / продолжить","callback_data":"train"}],
    [{"text":"⚙ Ресурсы","callback_data":"settings"},{"text":"🔔 Уведомления","callback_data":"notify"}]]}

class TelegramError(Exception):
    def __init__(self,status=0,retry=0):
        self.status=status;self.retry=retry
        super().__init__(f"Telegram API error ({status})")

class TelegramAPI:
    def __init__(self, token):
        if not isinstance(token,str) or not TOKEN_RE.fullmatch(token):raise ValueError("Неверный формат токена Telegram")
        self.path="/bot"+token+"/"
    def _decode(self,body,status):
        try:d=json.loads(body)
        except (ValueError,TypeError):raise TelegramError(status) from None
        if not isinstance(d,dict):raise TelegramError(status)
        if status!=200 or not d.get("ok"):
            params=d.get("parameters") or {}
            retry=params.get("retry_after",0) if isinstance(params,dict) else 0
            error=d.get("error_code",status)
            raise TelegramError(error if type(error) is int else status,retry if type(retry) is int else 0)
        return d.get("result")
    def call(self,method,**payload):
        # http.client never follows redirects and doesn't include a token-bearing URL in exceptions we expose.
        connection=http.client.HTTPSConnection("api.telegram.org",timeout=22)
        try:
            body=json.dumps({k:v for k,v in payload.items() if v is not None},ensure_ascii=False,separators=(",",":")).encode()
            connection.request("POST",self.path+method,body,{"Content-Type":"application/json"})
            response=connection.getresponse();data=response.read(4*1024*1024+1)
            if len(data)>4*1024*1024:raise TelegramError(response.status)
            return self._decode(data,response.status)
        except (OSError,http.client.HTTPException):
            raise TelegramError() from None
        finally:connection.close()
    def upload(self,method,field,chat_id,filename,mime,file,caption=""):
        """Stream a bounded multipart upload from disk; never allocate the archive in RAM."""
        size=file.seek(0,2);file.seek(0)
        if not 0<size<=MAX_UPLOAD:raise ValueError("Архив слишком большой для Telegram (лимит 48 МиБ). Скачай его в браузере.")
        boundary="AntiYoy"+secrets.token_hex(16)
        parts=[]
        for key,val in (("chat_id",str(chat_id)),("caption",caption[:1000])):
            parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{val}\r\n").encode())
        head=b"".join(parts)+(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n").encode()
        tail=f"\r\n--{boundary}--\r\n".encode()
        c=http.client.HTTPSConnection("api.telegram.org",timeout=60)
        try:
            c.putrequest("POST",self.path+method)
            c.putheader("Content-Type","multipart/form-data; boundary="+boundary)
            c.putheader("Content-Length",str(len(head)+size+len(tail)));c.endheaders()
            c.send(head)
            while chunk:=file.read(65536):c.send(chunk)
            c.send(tail);r=c.getresponse()
            return self._decode(r.read(1024*1024),r.status)
        except (OSError,http.client.HTTPException):raise TelegramError() from None
        finally:c.close()

def owner_read(root,bot_id):
    p=root/OWNER_FILE
    try:
        if p.is_symlink() or p.stat().st_size>4096:return None
        d=json.loads(p.read_text())
        if d.get("bot_id")==bot_id and type(d.get("chat_id")) is int and d["chat_id"]>0 and type(d.get("notifications")) is bool:return d
    except (OSError,ValueError,AttributeError):pass
    return None

def owner_write(root,owner):
    with tempfile.NamedTemporaryFile(mode="w",dir=root,prefix=".telegram-",delete=False) as f:
        try:
            json.dump(owner,f);f.flush();os.fsync(f.fileno());os.replace(f.name,root/OWNER_FILE)
        finally:
            if os.path.exists(f.name):os.unlink(f.name)

def num(x,dec=0):
    return f"{x:,.{dec}f}".replace(","," ") if type(x) in (float,int) and math.isfinite(x) else "—"
def percent(x):
    return num(x*100,1)+"%" if type(x) in (float,int) and math.isfinite(x) else "—"
def fmt_counts(x,total):return num(x)+" / "+num(total)
def short_hash(x):return x[:12] if isinstance(x,str) and x else "—"
def duration(x):
    if type(x) not in (float,int) or not math.isfinite(x) or x<0:return "—"
    return f"{int(x//3600)} ч {int(x%3600//60):02} мин" if x>=3600 else f"{int(x//60)} мин {int(x%60):02} с"
def history_text(r):
    return (f"{str(r.get('time',''))[:16].replace('T',' ')} · {num(r.get('total_ppo_games'))} партий\n"
            f"{'🏆 Новый чемпион' if r.get('promoted') else 'Кандидат не принят'} · дуэли {num(r.get('duel_wins'))}/{num(r.get('duel_losses'))}/{num(r.get('duel_ties'))}\n"
            f"Сила {num(r.get('candidate_vs_grandmaster'),3)} · развитие {percent(r.get('candidate_quality'))}")

def status_text(d):
    p=d.get("parallel") or {};s=d.get("state") or {};prog=d.get("progress") or {};cfg=d.get("config") or {};play=d.get("play") or {}
    fresh=d.get("parallel_fresh")
    phase=PHASES.get(p.get("phase"),str(p.get("phase") or "подготовка"))
    trainer=d.get("trainer") or {}
    if trainer.get("starting"):phase="Тренер запускается"
    elif not d.get("running"):
        phase="Обучение не запущено"
        if trainer.get("exit_code") is not None:phase+=f" (код {trainer['exit_code']}; см. журнал в панели)"
        elif trainer.get("error"):phase+=" · "+str(trainer["error"])
    elif fresh and p.get("phase")=="paused" and not play.get("requested"):phase="Возобновление: ждём игровые процессы"
    elif play.get("paused"):phase="⏸ Пауза подтверждена"
    elif play.get("requested"):phase="Ожидание безопасной паузы"
    elif not fresh and p:phase+=" (телеметрия устарела)"
    total=s.get("ppo_games",0)+(prog.get("ppo_games",0) if d.get("active_run") else 0)
    perf=p.get("performance") or {}
    lines=[f"🤖 {phase}",f"Партий PPO: {num(total)} · циклов: {num(s.get('completed_cycles',0))}",
           f"Текущий цикл: {fmt_counts(prog.get('ppo_games',0),cfg.get('games'))}",
           f"Примеры PPO: {num(s.get('ppo_samples',0)+(prog.get('ppo_samples',0) if d.get('active_run') else 0))}",
           f"Процессы: {fmt_counts(p.get('busy'),p.get('target_workers',p.get('workers')))}"]
    if fresh:
        lines.extend([f"Скорость сбора: {num(perf.get('recent_rollout_games_per_hour',p.get('games_per_hour')),1)} партий/ч",
                      f"Эффективная: {num(perf.get('effective_games_per_hour'),1)} партий/ч"])
        seconds=perf.get("effective_games_per_hour")
        if type(seconds) in (int,float) and seconds>0 and type(cfg.get("games")) is int:
            lines.append("Ориентировочно до конца (по эффективной скорости): "+duration(max(0,cfg["games"]-prog.get("ppo_games",0))/seconds*3600))
    if p.get("phase")=="evaluation":lines.append("Контроль: "+fmt_counts(p.get("eval_collected"),p.get("eval_target")))
    cached=p.get("fixed_evaluation_cache") or {}
    if cached.get("reused"):lines.append("Фиксированные проверки: "+str(cached.get("fresh",0))+" сыграно, "+str(cached["reused"])+" из архива")
    if p.get("phase")=="rollout":lines.append("Пакет: "+fmt_counts(p.get("rollout_collected"),p.get("rollout_target")))
    if p.get("phase")=="optimization":lines.append("PPO: "+fmt_counts(p.get("optimization_samples"),p.get("optimization_target")))
    lines.extend(["Чемпион: "+short_hash(s.get("champion_sha256")),
                  "Снимок: "+duration(max(0,d["parallel_age_ms"])/1000) if type(d.get("parallel_age_ms")) is int else "Снимок: —"])
    return "\n".join(lines)

def resource_text(d):
    p=d.get("parallel") or {};hw=p.get("hardware") or {};g=p.get("gpu") or {};ctrl=p.get("resource_control") or d.get("resource_control") or {}
    pressure=hw.get("memory_pressure") or {}
    emergency=pressure.get("emergency") or {}
    protection=("остановка по нехватке RAM" if emergency.get("stop_requested") else
                f"защита {num(emergency.get('elapsed_seconds'))}/{num(emergency.get('stop_after_seconds'))} с" if emergency.get("armed") else
                "снижение нагрузки" if pressure.get("level") in ("high","critical") else "нормально" if pressure.get("level")=="normal" else "—")
    return "\n".join(["🖥 Ресурсы"+(" · последний снимок" if not d.get("parallel_fresh") else ""),
        f"CPU: {num(hw.get('cpu_percent'),1)}% · обучение: {num(hw.get('cpu_training_percent'),1)}%",
        f"GPU: {num(g.get('utilization'),1)}% · {num(g.get('temperature'))} °C",
        f"VRAM: {fmt_counts(g.get('vram_used_mib'),g.get('vram_total_mib'))} МиБ",
        f"Свободно RAM: {fmt_counts(hw.get('ram_available_mib',p.get('available_ram_mib')),hw.get('ram_total_mib'))} МиБ",
        f"Swap: {fmt_counts(hw.get('swap_used_mib'),hw.get('swap_total_mib'))} МиБ",
        f"RAM: {protection} · PSI full {num(pressure.get('full_avg10'),2)}% · swap I/O {num(pressure.get('swap_io_mib_s'),2)} МиБ/с",
        f"Процессы: {fmt_counts(p.get('busy'),p.get('workers'))} · лимит {num(p.get('memory_limit'))}",
        f"Резерв RAM: {num(ctrl.get('reserve_mib',p.get('ram_reserve_mib')))} МиБ · Inference {num(ctrl.get('inference_batch'))}",
        f"Свободно на диске: {num(hw.get('disk_free_mib'))} МиБ"])

def models_text(d):
    bench=d.get("benchmark") or {};league=d.get("league") or {};s=d.get("state") or {}
    text=["🏆 Чемпион "+short_hash(s.get("champion_sha256"))]
    for k,title in (("overall","Общий рекорд"),("economy","Экономика"),("defense","Оборона"),("war","Война")):
        r=(bench.get("records") or {}).get(k) or {};metrics=r.get("metrics") or {}
        if r:text.append(f"{title}: {short_hash(r.get('sha256'))} · {num(r.get('score'),3)} · выживаемость {percent(metrics.get('survival'))}")
    a=league.get("autonomous") or {}
    if a: text.append(f"Автономная эволюция: {num(a.get('cycles',0))} циклов · архив {len(a.get('archive',[]))}/12")
    for k,b in {**(league.get("branches") or {}),**(a.get("branches") or {})}.items():
        if isinstance(b,dict):text.append(f"Ветка {k}: {num(b.get('attempts',0))} циклов · {short_hash((b.get('head') or {}).get('sha256'))}")
    return "\n".join(text)

def human_text(d):
    h=d.get("human_experience") or {};p=d.get("parallel") or {};l=p.get("human_learning") or (d.get("progress") or {}).get("human_learning") or {}
    lines=["🎮 Человеческий опыт",f"Побед {num(h.get('wins',0))} · поражений {num(h.get('losses',0))} · прервано {num(h.get('abandoned',0))}",
         f"Подходящих побед: {num(h.get('qualified_games',h.get('victories_available',0)))} · примеров: {num(h.get('rows',0))}",
         f"Последнее обновление: {l.get('status','ожидание')} · использовано {num(l.get('samples',0))} примеров"]
    if l.get("status")=="autonomous_disabled":lines.append("Автономная эволюция: реплеи сохраняются, но не используются для дообучения.")
    if "training_pool" in h:
        lines.append(f"Архив: обучение {num(h['training_pool'])} · контроль {num(h.get('holdout_pool',0))} · сценариев {num(h.get('scenario_count',0))}")
    if "legacy_undo_matches" in h:
        lines.append(f"Откаты: очищенных партий {num(h.get('cleaned_undo_matches',0))} · удалено действий {num(h.get('discarded_actions',0))} · старых неполных {num(h['legacy_undo_matches'])}")
    if h.get("legacy_opponent_limit_matches",0):
        lines.append(f"Старые матчи без опыта из-за лимита 5 соперников: {num(h['legacy_opponent_limit_matches'])}")
    if "training_games" in l:
        mode={"whole_game":"отдельные сценарии","reserved_tail":"отложенный хвост"}.get(l.get("holdout_mode"),"нет")
        lines.append(f"Выбрано: обучение {num(l['training_games'])} · контроль {num(l.get('holdout_games',0))} ({mode})")
    if isinstance(l.get("training_sources"),dict):
        src=l["training_sources"]
        lines.append(f"Источники: Android {num(src.get('android',0))} · браузер {num(src.get('browser',0))}")
    if "line_search_trials" in l:
        scale=l.get("applied_scale",0)
        lines.append(f"Проб шага: {num(l['line_search_trials'])} · применено {scale:.1%}" if l.get("accepted") else f"Проб шага: {num(l['line_search_trials'])} · обновление отменено")
    if "retry_in_ppo_games" in l:
        lines.append(f"Повтор без новых побед через {num(l['retry_in_ppo_games'])} PPO-игр")
    return "\n".join(lines)

def png_map(live):
    """Dependency-free, bounded flat-top hex raster. Unit/building markers only;
    live snapshot coordinates and colors are used, not a simulated game."""
    cells=live.get("cells")
    if not isinstance(cells,list) or not 1<=len(cells)<=50000:raise ValueError("Нет подходящего снимка карты")
    valid=[p for p in cells if isinstance(p,list) and len(p)>=5 and all(type(x) is int for x in p[:5]) and abs(p[0])<10000 and abs(p[1])<10000]
    if not valid:raise ValueError("Нет клеток на снимке")
    sq=math.sqrt(3);points=[(1.5*p[1],-sq*(p[0]+p[1]/2),p) for p in valid]
    minx=min(p[0] for p in points);maxx=max(p[0] for p in points);miny=min(p[1] for p in points);maxy=max(p[1] for p in points)
    r=min(720/(maxx-minx+2.6),720/(maxy-miny+2.6),26)
    w=max(80,min(760,math.ceil((maxx-minx+2.6)*r)+12));h=max(80,min(760,math.ceil((maxy-miny+2.6)*r)+12))
    ox=w/2-(minx+maxx)*r/2;oy=h/2-(miny+maxy)*r/2
    bg=bytes.fromhex("142830");pixels=bytearray(bg*(w*h))
    palette=[bytes.fromhex(x) for x in ("d9aa67","6bc6ab","8ca9df","d6869d","b2a1e5","dce38b","e6ac8b","75d2e0","b3c9a1","c597db")]
    def span(y,x0,x1,color):
        x0=max(0,x0);x1=min(w-1,x1)
        if 0<=y<h and x1>=x0:pixels[(y*w+x0)*3:(y*w+x1+1)*3]=color*(x1-x0+1)
    for x,y,p in points:
        cx=ox+x*r;cy=oy+y*r;rr=r*.94
        c=palette[p[2]%len(palette)] if p[2]>=0 and p[2]<len(live.get("nations",[])) else bytes.fromhex("82908c")
        for yy in range(math.ceil(cy-sq*rr/2),math.floor(cy+sq*rr/2)+1):
            half=rr-abs(yy-cy)/sq
            span(yy,math.ceil(cx-half),math.floor(cx+half),c)
        if r>=4 and (p[3] or p[4]):
            mark=bytes.fromhex("1a353d");s=max(1,int(r*.30))
            for yy in range(round(cy)-s,round(cy)+s+1):
                half=s if p[3] in (3,6) and not p[4] else max(0,int(math.sqrt(max(0,s*s-(yy-cy)**2))))
                span(yy,round(cx)-half,round(cx)+half,mark)
            if p[4] and r>=9:
                for i in range(min(4,p[4])):
                    xx=round(cx-(min(4,p[4])-1)*1.5+i*3)
                    span(round(cy),xx,xx,bytes.fromhex("ffffff"))
    def chunk(name,data):return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data)&0xffffffff)
    rows=b"".join(b"\0"+pixels[y*w*3:(y+1)*w*3] for y in range(h))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(rows,6))+chunk(b"IEND",b"")

class Bot:
    def __init__(self,root,token,controller,snapshot,resource_lock,reset=False,api=None,log=print,trainer=None):
        self.root=Path(root);self.api=api or TelegramAPI(token);self.ctl=controller;self.snapshot=snapshot
        self.resource_lock=resource_lock;self.reset=reset;self.log=log;self.trainer=trainer
        self.connection="connecting";self.username=None;self.last_contact=None;self.last_error=None
        self.done=threading.Event();self.owner=None;self.bot_id=None;self.code=None;self.code_until=0
        self.thread=None;self.last_notify=0;self.previous=None;self.stop_since=None;self.stale_since=None;self.last_pressure=False
    def start(self,after=None):
        def target():
            if after is not None:
                self.connection="switching"
                after.join()
            if self.done.is_set():return
            self.connection="connecting"
            if self.reset:
                try:(self.root/OWNER_FILE).unlink(missing_ok=True)
                except OSError:
                    self.connection="error";self.last_error="Не удалось сбросить владельца.";return
            self.run()
        self.thread=threading.Thread(target=target,name="antiyoy-telegram",daemon=True);self.thread.start()
    def public_state(self):
        return dict(connection=self.connection,username=self.username,paired=self.owner is not None,
                    pairing_code=self.code if self.code and time.monotonic()<self.code_until else None,
                    pairing_seconds=max(0,int(self.code_until-time.monotonic())) if self.code else 0,
                    last_contact=self.last_contact,error=self.last_error)
    def new_code(self):
        self.code=secrets.token_urlsafe(16);self.code_until=time.monotonic()+900
        self.connection="pairing"
    def close(self):
        self.done.set()
        if self.thread:self.thread.join(timeout=1)
    def send(self,text,keyboard=None):
        if not self.owner or self.done.is_set():return
        body=dict(chat_id=self.owner["chat_id"],text=text[:3900])
        if keyboard:body["reply_markup"]=keyboard
        self.api.call("sendMessage",**body)
    def pair(self,update):
        m=update.get("message") or {};chat=m.get("chat") or {};sender=m.get("from") or {}
        chat_id=chat.get("id")
        if chat.get("type")!="private" or type(chat_id) is not int or chat_id<=0 or sender.get("id")!=chat_id:return
        if not self.code or time.monotonic()>self.code_until:return
        text=m.get("text") or ""
        if text in ("/start","/start@"+str(self.username)):
            self.api.call("sendMessage",chat_id=chat_id,text="Для первой привязки открой панель Antiyoy на ПК → Подключения и запуск → Telegram. Отправь команду /start с кодом из панели. Код никому больше не передавай.")
            return
        if isinstance(text,str) and text.startswith("/start ") and hmac.compare_digest(text.split(" ",1)[1].strip().encode(),self.code.encode()):
            owner=dict(bot_id=self.bot_id,chat_id=chat_id,notifications=True);owner_write(self.root,owner)
            self.owner=owner;self.code=None;self.previous=None;self.connection="connected"
            self.send("✅ Бот привязан. Доступ есть только у этого аккаунта. Нажми «Запуск / продолжить» или отправь /start для запуска обучения.",MENU)
            self.log("Telegram: владелец подтверждён.",flush=True)
    def auth(self,chat,sender):
        return bool(self.owner and chat.get("type")=="private" and chat.get("id")==self.owner["chat_id"] and sender.get("id")==self.owner["chat_id"])
    def handle(self,update):
        if self.done.is_set():return
        if not self.owner:self.pair(update);return
        cb=update.get("callback_query")
        if isinstance(cb,dict):
            m=cb.get("message") or {}
            if not self.auth(m.get("chat") or {},cb.get("from") or {}):return
            self.api.call("answerCallbackQuery",callback_query_id=cb["id"])
            cmd=cb.get("data") or ""
            if not isinstance(cmd,str) or len(cmd)>64:return
            if cmd.startswith("set:"):
                a=cmd.split(":")
                if len(a)==3:self.command(a[1],a[2])
            else:self.command(cmd,"")
            return
        m=update.get("message") or {}
        if not self.auth(m.get("chat") or {},m.get("from") or {}):return
        text=m.get("text")
        if not isinstance(text,str) or not text.startswith("/") or len(text)>200:return
        command,_,arg=text[1:].partition(" ");self.command(command.split("@",1)[0].lower(),arg.strip())
    def change_resource(self,cmd,arg):
        key={"workers":"workers","reserve":"reserve_mib","inference":"inference_batch"}[cmd]
        if not arg:
            allowed={"workers":[("Авто","auto"),("2","2"),("4","4"),("6","6"),("8","8"),("10","10"),("12","12")],
                     "reserve":[("Авто","auto"),("1024","1024"),("1536","1536"),("2048","2048"),("3072","3072"),("4096","4096")],
                     "inference":[("Авто","auto"),("4","4"),("8","8"),("12","12"),("16","16"),("32","32"),("64","64")]}[cmd]
            buttons=[{"text":label,"callback_data":f"set:{cmd}:{value}"} for label,value in allowed]
            self.send("Выбери значение. Изменение применится безопасно, без перезапуска тренера.",{"inline_keyboard":[buttons[i:i+3] for i in range(0,len(buttons),3)]});return
        try:value=None if arg=="auto" else int(arg)
        except ValueError:raise ValueError("Укажи целое число или auto") from None
        with self.resource_lock:
            c=resources.load_control(self.root);c={k:c[k] for k in ("workers","reserve_mib","inference_batch")};c[key]=value
            resources.save_control(self.root,c)
        self.send(f"✅ Настройка сохранена: {key} = {arg}. Фактический лимит зависит от RAM и CPU.",MENU)
    def command(self,cmd,arg):
        try:
            if cmd in ("start","train","resume") and self.trainer is not None:
                if self.done.is_set():return
                # A pairing command never launches a process; later owner-only
                # /start or the explicit Train button can start/resume.
                self.send("▶ "+self.trainer.start(),MENU);return
            if cmd in ("start","menu","help"):
                self.send("Antiyoy · управление обучением\n"+"\n".join("/"+c+" — "+desc for c,desc in COMMANDS),MENU);return
            if cmd in ("workers","reserve","inference"):self.change_resource(cmd,arg);return
            if cmd=="settings":
                self.send("Управление ресурсами",{"inline_keyboard":[[{"text":"Процессы","callback_data":"workers"},{"text":"Резерв RAM","callback_data":"reserve"},{"text":"Inference","callback_data":"inference"}]]});return
            if cmd=="notify":
                if not arg:
                    self.send("Уведомления "+("включены" if self.owner["notifications"] else "выключены"),
                              {"inline_keyboard":[[{"text":"Включить","callback_data":"set:notify:on"},{"text":"Выключить","callback_data":"set:notify:off"}]]});return
                if arg not in ("on","off"):raise ValueError("Используй /notify on или /notify off")
                owner=dict(self.owner,notifications=arg=="on");owner_write(self.root,owner);self.owner=owner;self.previous=None
                self.send("Уведомления "+("включены" if owner["notifications"] else "выключены"),MENU);return
            if cmd in ("pause","resume"):
                with self.ctl.lock:
                    if cmd=="resume":
                        p=self.ctl.state()
                        if p.get("playing") or p.get("launching"):raise ValueError("Сначала закончи браузерную партию. Бот не закрывает её удалённо.")
                        self.ctl.resume()
                    else:self.ctl.pause()
                self.send("⏸ Запрошена безопасная пауза. /status покажет подтверждение." if cmd=="pause" else "▶ Пауза снята. Если тренер остановлен, запусти его на ПК.",MENU);return
            d=self.snapshot(False,False)
            if cmd in ("status","resources","models","human"):
                self.send({"status":status_text,"resources":resource_text,"models":models_text,"human":human_text}[cmd](d),MENU);return
            if cmd=="cycles":
                rows=d.get("history") or [];self.send("📈 Последние циклы\n\n"+"\n\n".join(history_text(r) for r in rows[-5:]) if rows else "Завершённых циклов пока нет.",MENU);return
            if cmd in ("report","fullreport"):
                full=cmd=="fullreport"
                if full:d=self.snapshot(False,True,True)
                self.send("Готовлю "+("полный сжатый архив…" if full else "компактный отчёт…"))
                with tempfile.SpooledTemporaryFile(max_size=512*1024,mode="w+b") as f:
                    if full:
                        with gzip.GzipFile(fileobj=f,mode="wb",mtime=0) as z:monitor_export.write_report(z,self.root,d,d.get("play"),mode="full")
                    else:monitor_export.write_report(f,self.root,d,d.get("play"),mode="compact")
                    name="antiyoy-report-"+time.strftime("%Y%m%dT%H%M%SZ",time.gmtime())+(".json.gz" if full else ".json")
                    self.api.upload("sendDocument","document",self.owner["chat_id"],name,"application/gzip" if full else "application/json",f,"Полная история (gzip)" if full else "Компактная диагностика. Исходная история сохранена.")
                return
            if cmd=="map":
                import io
                # A live human match can be shown as its real, already verified JPEG.
                frame=self.ctl.frame()
                if frame:
                    self.api.upload("sendPhoto","photo",self.owner["chat_id"],"antiyoy-play.jpg","image/jpeg",io.BytesIO(frame),"Текущая браузерная партия");return
                d=self.snapshot(True,True);live=d.get("live")
                # Give the selected worker a short chance to publish its next snapshot.
                for _ in range(4):
                    if d.get("live_fresh") or self.done.wait(.4):break
                    d=self.snapshot(False,True);live=d.get("live")
                if not live:raise ValueError("Снимка пока нет. Попробуй во время сбора партий или проверки.")
                image=png_map(live);age=d.get("snapshot_age_ms")
                caption=f"{'🟢 Актуальный снимок' if d.get('live_fresh') else '⚠ Последний сохранённый снимок'} · процесс {num((d.get('selected_worker') or 0)+1)}\nРаунд {fmt_counts(live.get('round'),live.get('round_limit'))} · возраст {duration(max(0,age)/1000) if type(age) is int else '—'}"
                self.api.upload("sendPhoto","photo",self.owner["chat_id"],"antiyoy-map.png","image/png",io.BytesIO(image),caption);return
            self.send("Неизвестная команда. /help",MENU)
        except (ValueError,OSError) as exc:self.send(str(exc)[:400],MENU)
    def notify(self):
        if not self.owner or not self.owner.get("notifications") or time.monotonic()-self.last_notify<12:return
        now=time.monotonic();self.last_notify=now
        d=self.snapshot(False,False);s=d.get("state") or {};p=d.get("parallel") or {};h=d.get("human_experience") or {};play=d.get("play") or {}
        pressure=(p.get("hardware") or {}).get("memory_pressure") or {}
        current=dict(cycles=s.get("completed_cycles",0),champion=s.get("champion_sha256"),running=bool(d.get("running")),
                     wins=h.get("wins",0),losses=h.get("losses",0),human=h.get("matches",0))
        prev=self.previous
        if prev is None:self.previous=current;return
        messages=[]
        if current["cycles"]>prev["cycles"]:
            row=(d.get("history") or [])[-1:] 
            messages.append("✅ Цикл завершён!\n"+(history_text(row[0]) if row else f"Циклов: {current['cycles']}"))
        if current["champion"] and prev["champion"] and current["champion"]!=prev["champion"]:
            messages.append("🏆 Новый чемпион: "+short_hash(current["champion"]))
        if current["human"]>prev["human"]:
            messages.append(human_text(d))
        # A normal transition between cycles holds the training lock. Wait for
        # two observations before notifying about a stopped trainer.
        if current["running"]:self.stop_since=None
        elif prev["running"] and self.stop_since is None:self.stop_since=now
        if self.stop_since is not None and now-self.stop_since>=12:
            messages.append("⚠ Обучение остановилось. Сохранённые веса остаются на ПК. /status");self.stop_since=None
        emergency=pressure.get("emergency") or {}
        alarm=bool(d.get("parallel_fresh")) and ("emergency" if emergency.get("armed") else "throttle" if pressure.get("level")=="critical" else False)
        if alarm and alarm!=self.last_pressure:
            messages.append("⚠ Мало доступной RAM: "+num(emergency.get("available_mib"))+" МиБ. Если нехватка сохранится, тренер безопасно остановится. /resources" if alarm=="emergency" else "⚠ Сильное давление памяти: тренер уменьшает нагрузку без остановки обучения. /resources")
        self.last_pressure=alarm
        age=d.get("parallel_age_ms")
        stale=current["running"] and not play.get("requested") and type(age) is int and age>30000
        if stale and self.stale_since is None:self.stale_since=now
        elif not stale:self.stale_since=None
        elif self.stale_since>=0 and now-self.stale_since>=12:
            messages.append("⚠ Телеметрия тренера не обновляется более 30 секунд. Проверь ПК. /status");self.stale_since=-1
        self.previous=current
        for message in messages:self.send(message,MENU)
    def run(self):
        offset=None;backoff=2
        while not self.done.is_set():
            try:
                if self.bot_id is None:
                    me=self.api.call("getMe");bot_id=me["id"]
                    # Never execute commands queued before this monitor started.
                    old=self.api.call("getUpdates",offset=-1,timeout=0,limit=1,allowed_updates=["message","callback_query"])
                    offset=old[-1]["update_id"]+1 if old else None
                    if self.done.is_set():break
                    self.bot_id=bot_id;self.username=me.get("username");self.last_contact=time.time()
                    self.owner=None if self.reset else owner_read(self.root,self.bot_id)
                    if self.owner:
                        self.connection="connected"
                        self.log(f"Telegram: @{me.get('username','bot')} подключён.",flush=True)
                    else:
                        self.new_code()
                        self.log(f"Telegram: открой @{me.get('username','bot')} и отправь /start {self.code} (код на 15 мин).",flush=True)
                    try:self.api.call("setMyCommands",commands=[dict(command=k,description=v) for k,v in COMMANDS])
                    except TelegramError:pass
                if not self.owner and (not self.code or time.monotonic()>=self.code_until):self.new_code()
                updates=self.api.call("getUpdates",offset=offset,timeout=10,limit=20,allowed_updates=["message","callback_query"])
                self.last_contact=time.time();self.last_error=None;self.connection="connected" if self.owner else "pairing"
                for u in updates or []:
                    offset=u["update_id"]+1
                    if self.done.is_set():break
                    try:self.handle(u)
                    except (TelegramError,ValueError,OSError,KeyError,TypeError):
                        if self.done.is_set():break
                        self.log("Telegram: команда не выполнена; проверь связь или формат.",flush=True)
                self.notify();backoff=2
            except TelegramError as exc:
                if self.done.is_set():break
                self.connection="retrying";self.last_error=f"Telegram API: {exc.status or 'ошибка сети'}"
                if exc.status in (401,403):
                    self.connection="error"
                    self.log("Telegram: неверный/отозванный токен либо доступ запрещён. Монитор продолжает работу.",flush=True);return
                if exc.status==409:self.log("Telegram: конфликт polling/webhook. Используй только один экземпляр бота.",flush=True)
                else:self.log("Telegram: временная ошибка связи; повторяем без остановки обучения.",flush=True)
                self.done.wait(min(120,max(backoff,exc.retry)));backoff=min(60,backoff*2)
            except (OSError,ValueError,KeyError,TypeError):
                self.connection="retrying";self.last_error="Временная ошибка данных."
                self.log("Telegram: временная ошибка данных; монитор продолжает работу.",flush=True);self.done.wait(backoff);backoff=min(60,backoff*2)
