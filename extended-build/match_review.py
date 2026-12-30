"""Read-only visual replay archive. No imitation samples or model inputs are reconstructed."""
import re,struct,os
from pathlib import Path
import human_replay

NAME="match-review.bin"
MAGIC=0x41595231
N=17
NEUTRAL=7
MAX_BYTES=32*1024*1024
MAX_CELLS=50000
MAX_FRAMES=60000
FRAME=struct.Struct(">"+"i"*(6+N))
ID=re.compile(r"[a-f0-9]{20}")


def _read(f,n):
    data=f.read(n)
    if len(data)!=n:raise ValueError("Truncated visual replay")
    return data


def _cell(v,slots):
    f=v&31;o=(v>>5)&7;u=(v>>8)&7
    if v<0 or v>>11 or f>=N or (f>=slots and f!=NEUTRAL) or u>4:raise ValueError("Invalid visual tile")
    return f,0 if f==NEUTRAL else 10+(0,6,12,24,40)[u]+(0,0,0,3,5,0,8,10)[o]


def validate(f):
    """Strict bounded streaming validation of geometry, deltas and material estimates."""
    length=f.seek(0,os.SEEK_END);f.seek(0)
    if not 12<=length<=MAX_BYTES:raise ValueError("Invalid visual replay length")
    magic,n,slots=struct.unpack(">3i",_read(f,12))
    if magic!=MAGIC or not 1<=n<=MAX_CELLS or not 2<=slots<=N:raise ValueError("Invalid visual replay header")
    coords=list(struct.iter_unpack(">2i",_read(f,8*n)))
    if any(not (0<=x<=10000 and 0<=y<=10000) for x,y in coords) or any(a>=b for a,b in zip(coords,coords[1:])):raise ValueError("Invalid visual replay geometry")
    states=[-1]*n;material=[0]*N;land=[0]*N;frames=0;last_round=1;final=False
    while f.tell()<length:
        if final or frames>=MAX_FRAMES:raise ValueError("Invalid visual replay frame count")
        actor,kind,src,dst,round_,changes,*scores=FRAME.unpack(_read(f,FRAME.size))
        if not (1<=round_<=MAX_FRAMES and last_round<=round_<=last_round+1 and -1<=src<n and -1<=dst<n and 0<=changes<=n):raise ValueError("Invalid visual replay frame")
        if frames==0:
            if (actor,kind,src,dst,round_,changes)!=(-1,-1,-1,-1,1,n):raise ValueError("Missing initial position")
        elif kind in (20,21):
            if actor!=-1 or src!=-1 or dst!=-1:raise ValueError("Invalid automatic position")
        elif not (0<=kind<=18 and 0<=actor<slots and actor!=NEUTRAL):raise ValueError("Invalid visual replay action")
        prev=-1
        for i,v in struct.iter_unpack(">2i",_read(f,8*changes)):
            if not prev<i<n or states[i]==v:raise ValueError("Invalid visual replay delta")
            prev=i
            if states[i]>=0:
                old,weight=_cell(states[i],slots);material[old]-=weight;land[old]-=1
            new,weight=_cell(v,slots);material[new]+=weight;land[new]+=1;states[i]=v
        for j,s in enumerate(scores):
            if j==NEUTRAL or j>=slots:
                if s!=0:raise ValueError("Invalid inactive score")
            elif not material[j]<=s<=material[j]+5*land[j]:raise ValueError("Invalid material score")
        frames+=1;last_round=round_;final=kind==21
    if not final or frames<2:raise ValueError("Unfinished visual replay")
    return {"frames":frames,"cells":n,"rounds":last_round}


def available(path):
    p=path/NAME
    try:return not p.is_symlink() and p.is_file() and 12<=p.stat().st_size<=MAX_BYTES
    except OSError:return False


def listing(root,offset=0,limit=40):
    if type(offset) is not int or not 0<=offset<=1000000 or type(limit) is not int or not 1<=limit<=100:raise ValueError("Invalid replay page")
    rows=human_replay.manifests(root)
    return {"total":len(rows),"offset":offset,"items":[dict(d,id=p.name,visual=available(p)) for p,d in rows[offset:offset+limit]]}


def open_review(root,session):
    """Only a committed user's session, never live files or arbitrary paths."""
    if not isinstance(session,str) or not ID.fullmatch(session):raise ValueError("Invalid review id")
    base=Path(root)/"play-sessions";path=base/session
    if base.is_symlink() or path.is_symlink() or not available(path):raise FileNotFoundError("Review unavailable")
    # Manifest validation is shared with the archive; no incomplete sessions are exposed.
    if not any(p==path for p,_ in human_replay.manifests(root)):raise FileNotFoundError("Review not committed")
    f=(path/NAME).open("rb")
    try:validate(f);f.seek(0);return f
    except BaseException:f.close();raise
