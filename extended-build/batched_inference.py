"""Private Unix-socket worker inference, batched by checkpoint and decision head.

Real Java engine still computes legal actions and executes the sampled choice.
The immutable PyTorch actor returns only probabilities and the critic value.
No disk round-trip per decision; requests use fixed-size binary frames.
"""
import collections
import queue
import socket
import struct
import tempfile
import threading
import time

import numpy as np
import torch

from torch_policy import load_policy,INPUTS,ACTIONS,FEATURES,CANDIDATES,digest

HEADER=struct.Struct(">32sIIf")
RESPONSE=struct.Struct(">i20f")

class Request:
    def __init__(self,key,mask,temp,x,candidates):
        self.key=key;self.mask=mask;self.temp=temp;self.x=x;self.candidates=candidates
        self.done=threading.Event();self.result=None;self.error=None

def receive(sock,n):
    out=bytearray(n);view=memoryview(out)
    while view:
        count=sock.recv_into(view)
        if count==0:
            if len(view)==n:return None
            raise EOFError("Incomplete inference frame")
        view=view[count:]
    return out

class InferenceServer:
    def __init__(self,device,max_batch=16,delay_ms=.35):
        self.device=device;self.max_batch=max_batch;self.delay=delay_ms/1000
        self.directory=tempfile.TemporaryDirectory(prefix="antiyoy-inf-")
        self.path=self.directory.name+"/actor.sock";self.sock=socket.socket(socket.AF_UNIX)
        self.sock.bind(self.path);self.sock.listen(32);self.sock.settimeout(.2)
        self.models=collections.OrderedDict();self.lock=threading.Lock()
        self.pending=queue.Queue();self.closed=threading.Event();self.clients=set();self.handlers=[]
        self.requests=0;self.batches=0;self.max_seen=0
        self.acceptor=threading.Thread(target=self.accept,daemon=True);self.acceptor.start()
        self.runner=threading.Thread(target=self.run,daemon=True);self.runner.start()
    def register(self,path):
        sha=digest(path)
        with self.lock:
            if sha not in self.models:
                model=load_policy(path).to(self.device).eval()
                self.models[sha]=model
            self.models.move_to_end(sha)
            while len(self.models)>4:self.models.popitem(last=False)
        return sha
    def accept(self):
        while not self.closed.is_set():
            try:conn,_=self.sock.accept()
            except socket.timeout:continue
            except OSError:break
            with self.lock:self.clients.add(conn)
            t=threading.Thread(target=self.client,args=(conn,),daemon=True);self.handlers.append(t);t.start()
    def client(self,conn):
        try:
            while not self.closed.is_set():
                header=receive(conn,HEADER.size)
                if header is None:return
                key,mask,n,temp=HEADER.unpack(header)
                limit=ACTIONS if n==0 else n
                if n>CANDIDATES or mask<=0 or mask>=(1<<limit) or (n>0 and mask!=(1<<n)-1) or not .15<=temp<=10:
                    raise ValueError("Invalid inference request")
                data=receive(conn,4*(INPUTS+n*FEATURES))
                if data is None:raise EOFError("Missing inference observation")
                values=np.frombuffer(data,dtype=">f4").astype(np.float32)
                if not np.isfinite(values).all():raise ValueError("Invalid inference observations")
                r=Request(key.hex(),mask,temp,values[:INPUTS],values[INPUTS:].reshape(n,FEATURES) if n else None)
                self.pending.put(r)
                while not r.done.wait(.2):
                    if self.closed.is_set():return
                if r.error is not None:raise RuntimeError("Inference failed") from r.error
                conn.sendall(RESPONSE.pack(0,*r.result))
        except (OSError,ValueError,RuntimeError,EOFError):
            try:conn.sendall(RESPONSE.pack(1,*([0.]*20)))
            except OSError:pass
        finally:
            with self.lock:self.clients.discard(conn)
            conn.close()
    def run(self):
        while not self.closed.is_set():
            try:first=self.pending.get(timeout=.1)
            except queue.Empty:continue
            batch=[first];deadline=time.monotonic()+self.delay
            while len(batch)<self.max_batch:
                try:batch.append(self.pending.get(timeout=max(0,deadline-time.monotonic())))
                except queue.Empty:break
            groups=collections.defaultdict(list)
            for r in batch:groups[(r.key,r.candidates is not None)].append(r)
            for (key,spatial),items in groups.items():
                try:
                    with self.lock:model=self.models[key]
                    with torch.inference_mode():
                        x=torch.from_numpy(np.stack([r.x for r in items])).to(self.device)
                        masks=torch.tensor([r.mask for r in items],device=self.device,dtype=torch.long)
                        candidates=None
                        if spatial:
                            # Padding is masked by the model. Old and new formats
                            # both implement a mask over supplied candidate slots.
                            padded=np.zeros((len(items),CANDIDATES,FEATURES),dtype=np.float32)
                            for i,r in enumerate(items):padded[i,:len(r.candidates)]=r.candidates
                            candidates=torch.from_numpy(padded).to(self.device)
                        logits,v=model(x,masks,candidates)
                        temp=torch.tensor([r.temp for r in items],device=self.device)[:,None]
                        # Masked logits are kept masked after temperature scaling.
                        probs=(logits/temp).softmax(-1).cpu().numpy()
                        vals=v.cpu().numpy()
                    for i,r in enumerate(items):
                        p=np.zeros(ACTIONS,dtype=np.float32);p[:probs.shape[1]]=probs[i]
                        r.result=[float(vals[i]),*p.tolist()]
                        if not np.isfinite(r.result).all() or abs(float(p.sum())-1)>1e-4:raise ValueError("Nonfinite inference")
                    self.requests+=len(items);self.batches+=1;self.max_seen=max(self.max_seen,len(items))
                except Exception as exc:
                    for r in items:r.error=exc
                finally:
                    for r in items:r.done.set()
    def stats(self):
        return dict(requests=self.requests,batches=self.batches,peak_batch=self.max_seen,mean_batch=self.requests/max(1,self.batches))
    def close(self):
        self.closed.set()
        try:self.sock.close()
        except OSError:pass
        with self.lock:clients=list(self.clients)
        for conn in clients:
            try:conn.shutdown(socket.SHUT_RDWR);conn.close()
            except OSError:pass
        self.acceptor.join(2);self.runner.join(5)
        for t in self.handlers:t.join(.3)
        self.directory.cleanup()
