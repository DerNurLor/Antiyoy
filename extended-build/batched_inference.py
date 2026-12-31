"""Private Unix-socket worker inference, batched by immutable checkpoint, with shared context across both decision heads.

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

from torch_policy import DeepPolicy,load_policy,INPUTS,ACTIONS,FEATURES,CANDIDATES,digest

HEADER=struct.Struct(">32sIIf")
RESPONSE=struct.Struct(">i20f")

class ConnectionContext:
    """One bounded cache per synchronous worker connection, owned by the runner.
    Encoder inputs and immutable actor SHA must match exactly. Policy head,
    legal mask, temperature and candidate features are always evaluated anew.
    """
    def __init__(self):
        self.key=None;self.x=None;self.encoded=None;self.countries=None;self.country_state=None
        self.critic=None;self.pointer=None
    def select(self,key):
        if self.key!=key:
            self.key=key;self.x=self.encoded=self.countries=self.country_state=self.critic=self.pointer=None

class Request:
    def __init__(self,key,mask,temp,x,candidates,context=None):
        self.key=key;self.mask=mask;self.temp=temp;self.x=x;self.candidates=candidates
        self.context=context or ConnectionContext()
        self.done=threading.Event();self.result=None;self.error=None;self.queued_at=time.monotonic()

def select_rows(tensor,indices):
    if len(indices)==len(tensor):return tensor
    return tensor.index_select(0,torch.tensor(indices,device=tensor.device,dtype=torch.long))

def join_rows(rows):
    return rows[0] if len(rows)==1 else torch.cat(rows,dim=0)

def encode_cached(model,x,items):
    """Return policy trunk and exact cache statistics. No decisions cached.
    Called only under inference_mode with frozen, SHA-addressed model weights.
    A cached tensor is a slice of a bounded inference batch, never an autograd graph.
    """
    contexts=[r.context for r in items]
    for r,c in zip(items,contexts):c.select(r.key)
    misses=[i for i,(r,c) in enumerate(zip(items,contexts)) if c.x is None or not np.array_equal(c.x,r.x)]
    hits=len(items)-len(misses);country_hits=country_rows=0
    if misses:
        fresh_x=select_rows(x,misses)
        if isinstance(model,DeepPolicy):
            country_misses=[j for j,i in enumerate(misses)
                if contexts[i].countries is None or not np.array_equal(contexts[i].countries,items[i].x[64:])]
            country_rows=len(country_misses);country_hits=len(misses)-country_rows
            if country_misses:
                # The original country projection/reductions, evaluated only
                # on genuinely changed countries. Slices retain no mutable weights.
                state=model.encode_countries(select_rows(fresh_x,country_misses)[:,64:])
                for j,k in enumerate(country_misses):
                    i=misses[k];c=contexts[i];c.countries=items[i].x[64:].copy()
                    c.country_state=tuple(t[j:j+1] for t in state)
                if country_rows==len(misses):country_state=state
                else:country_state=tuple(join_rows([contexts[i].country_state[k] for i in misses]) for k in range(len(state)))
            else:
                country_state=tuple(join_rows([contexts[i].country_state[k] for i in misses]) for k in range(5))
            fresh=model.encode_local(fresh_x[:,:64],country_state)
        else:fresh=model.encode(fresh_x)
        for j,i in enumerate(misses):
            contexts[i].x=items[i].x.copy();contexts[i].encoded=fresh[j:j+1]
            contexts[i].critic=contexts[i].pointer=None
        if len(misses)==len(items):return fresh,hits,country_hits,country_rows
    return join_rows([c.encoded for c in contexts]),hits,country_hits,country_rows


def cached_projection(encoded,contexts,field,project,stats):
    missing=[i for i,c in enumerate(contexts) if getattr(c,field) is None]
    stats[field+"_hits"]+=len(contexts)-len(missing)
    if missing:
        fresh=project(select_rows(encoded,missing))
        for j,i in enumerate(missing):setattr(contexts[i],field,fresh[j:j+1])
        if len(missing)==len(contexts):return fresh
    return join_rows([getattr(c,field) for c in contexts])

def cached_heads(model,encoded,masks,candidates,items,stats):
    if not isinstance(model,DeepPolicy):return model.heads(encoded,masks,candidates)
    contexts=[r.context for r in items]
    value=cached_projection(encoded,contexts,"critic",model.value_head,stats)
    pointer=cached_projection(encoded,contexts,"pointer",model.pointer_context,stats) if candidates is not None else None
    return model.policy_head(encoded,masks,candidates,pointer),value

def infer_batch(model,items,device,head_stats=None):
    """Compute one actor group, returning predictions and cache/head statistics."""
    head_stats={} if head_stats is None else head_stats
    head_stats.update(critic_hits=0,pointer_hits=0)
    with torch.inference_mode():
        host=np.empty((len(items),INPUTS+2),dtype=np.float32)
        for i,r in enumerate(items):
            host[i,:INPUTS]=r.x;host[i,INPUTS]=r.mask;host[i,INPUTS+1]=r.temp
        tensor=torch.from_numpy(host).to(device)
        x=tensor[:,:INPUTS].contiguous()
        masks=tensor[:,INPUTS].long()
        temps=tensor[:,INPUTS+1:]
        encoded,hits,country_hits,country_rows=encode_cached(model,x,items)
        family=[i for i,r in enumerate(items) if r.candidates is None]
        spatial=[i for i,r in enumerate(items) if r.candidates is not None]
        def padded_candidates(selection):
            padded=np.zeros((len(selection),CANDIDATES,FEATURES),dtype=np.float32)
            for j,i in enumerate(selection):
                c=items[i].candidates;padded[j,:len(c)]=c
            return torch.from_numpy(padded).to(device)
        if not family or not spatial:
            # Most model-specific batches have one head. Avoid
            # device index tensors, index_select and scatter kernels.
            logits,value=cached_heads(model,encoded,masks,padded_candidates(spatial) if spatial else None,items,head_stats)
            p=(logits/temps).softmax(-1)
            raw=torch.cat((value[:,None],p),dim=1).cpu().numpy()
            if spatial:
                output=np.zeros((len(items),ACTIONS+1),dtype=np.float32)
                output[:,:raw.shape[1]]=raw
            else:output=raw
        else:
            combined=torch.zeros((len(items),ACTIONS+1),device=device,dtype=torch.float32)
            for selection in (family,spatial):
                idx=torch.tensor(selection,device=device,dtype=torch.long)
                candidates=padded_candidates(selection) if selection is spatial else None
                logits,v=cached_heads(model,encoded.index_select(0,idx),masks.index_select(0,idx),candidates,[items[i] for i in selection],head_stats)
                p=(logits/temps.index_select(0,idx)).softmax(-1)
                combined[idx,0]=v
                combined[idx,1:1+p.shape[1]]=p
            output=combined.cpu().numpy()
    if not np.isfinite(output).all() or np.any(np.abs(output[:,1:].sum(axis=1)-1)>1e-4):
        raise ValueError("Nonfinite inference")
    return output,hits,country_hits,country_rows,bool(family and spatial)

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
        self.pending=queue.Queue();self.closed=threading.Event();self.clients=set();self.handlers=[];self.last_client_change=time.monotonic()
        self.requests=0;self.batches=0;self.max_seen=0
        self.queue_wait=0.;self.service_time=0.;self.mixed_batches=0
        self.context_cache_hits=0;self.country_cache_hits=0;self.country_encoded_rows=0;self.homogeneous_batches=0
        self.critic_cache_hits=0;self.pointer_context_hits=0;self.client_limited_batches=0
        self.acceptor=threading.Thread(target=self.accept,daemon=True);self.acceptor.start()
        self.runner=threading.Thread(target=self.run,daemon=True);self.runner.start()
    def set_batch_limit(self,max_batch):
        # The runner takes a snapshot at the next batch; no request is dropped.
        if type(max_batch) is not int or not 1<=max_batch<=64:raise ValueError("Invalid inference batch limit")
        with self.lock:self.max_batch=max_batch
    def register(self,path,sha=None):
        sha=sha or digest(path)
        with self.lock:
            if sha in self.models:
                self.models.move_to_end(sha);return sha
        model=load_policy(path).to(self.device).eval()
        with self.lock:
            self.models[sha]=model
            self.models.move_to_end(sha)
            # At most two in-flight actors, two frozen actors and three rivals.
            while len(self.models)>12:self.models.popitem(last=False)
        return sha
    def accept(self):
        while not self.closed.is_set():
            try:conn,_=self.sock.accept()
            except socket.timeout:continue
            except OSError:break
            with self.lock:
                self.clients.add(conn);self.last_client_change=time.monotonic()
            self.handlers=[t for t in self.handlers if t.is_alive()]
            t=threading.Thread(target=self.client,args=(conn,),daemon=True);self.handlers.append(t);t.start()
    def client(self,conn):
        context=ConnectionContext()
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
                r=Request(key.hex(),mask,temp,values[:INPUTS],values[INPUTS:].reshape(n,FEATURES) if n else None,context)
                self.pending.put(r)
                while not r.done.wait(.2):
                    if self.closed.is_set():return
                if r.error is not None:raise RuntimeError("Inference failed") from r.error
                conn.sendall(RESPONSE.pack(0,*r.result))
        except (OSError,ValueError,RuntimeError,EOFError):
            try:conn.sendall(RESPONSE.pack(1,*([0.]*20)))
            except OSError:pass
        finally:
            with self.lock:
                self.clients.discard(conn);self.last_client_change=time.monotonic()
            conn.close()
    def run(self):
        while not self.closed.is_set():
            try:first=self.pending.get(timeout=.1)
            except queue.Empty:continue
            with self.lock:
                # A connection has at most one outstanding request. No reason
                # to wait for a tenth request when only five workers exist.
                # During connection churn let the ordinary batch window
                # collect newly accepted clients before using the stable cap.
                stable=time.monotonic()-self.last_client_change>=1.
                limit=min(self.max_batch,max(1,len(self.clients))) if stable else self.max_batch
                delay=self.delay
                client_limited=limit<self.max_batch
            batch=[first];deadline=time.monotonic()+delay
            while len(batch)<limit:
                try:batch.append(self.pending.get(timeout=max(0,deadline-time.monotonic())))
                except queue.Empty:break
            if client_limited and len(batch)==limit:self.client_limited_batches+=1
            groups=collections.defaultdict(list)
            for r in batch:groups[r.key].append(r)
            for key,items in groups.items():
                began=time.monotonic()
                try:
                    with self.lock:model=self.models[key]
                    head_stats={}
                    output,hits,country_hits,country_rows,mixed=infer_batch(model,items,self.device,head_stats)
                    self.critic_cache_hits+=head_stats["critic_hits"];self.pointer_context_hits+=head_stats["pointer_hits"]
                    for i,r in enumerate(items):r.result=output[i].tolist()
                    self.context_cache_hits+=hits;self.country_cache_hits+=country_hits;self.country_encoded_rows+=country_rows
                    self.homogeneous_batches+=not mixed
                    self.requests+=len(items);self.batches+=1;self.max_seen=max(self.max_seen,len(items))
                    self.queue_wait+=sum(max(0,began-r.queued_at) for r in items)
                    self.service_time+=time.monotonic()-began
                    self.mixed_batches+=mixed
                except Exception as exc:
                    for r in items:r.error=exc
                finally:
                    for r in items:r.done.set()
    def stats(self):
        return dict(requests=self.requests,batches=self.batches,peak_batch=self.max_seen,mean_batch=self.requests/max(1,self.batches),
                    critic_cache_hits=self.critic_cache_hits,pointer_context_hits=self.pointer_context_hits,client_limited_batches=self.client_limited_batches,
                    mixed_batches=self.mixed_batches,homogeneous_batches=self.homogeneous_batches,context_cache_hits=self.context_cache_hits,country_cache_hits=self.country_cache_hits,country_encoded_rows=self.country_encoded_rows,mean_wait_ms=1000*self.queue_wait/max(1,self.requests),
                    mean_compute_ms=1000*self.service_time/max(1,self.batches),batch_limit=self.max_batch,wait_limit_ms=self.delay*1000)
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
