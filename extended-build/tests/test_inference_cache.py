"""Parity of cached inference, both heads, changing masks/actors/country inputs."""
import pathlib
import sys
import time

import numpy as np
import torch

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from batched_inference import ConnectionContext,Request,infer_batch
from torch_policy import DeepPolicy,Policy,INPUTS,ACTIONS,FEATURES

def request(ctx,x,mask=37,c=None,temp=.7,key="a"):
    return Request(key,mask,temp,x.copy(),c,ctx)

def reference(model,items):
    out=np.zeros((len(items),ACTIONS+1),np.float32)
    with torch.inference_mode():
        for i,r in enumerate(items):
            x=torch.from_numpy(r.x[None]);mask=torch.tensor([r.mask])
            c=torch.from_numpy(r.candidates[None]) if r.candidates is not None else None
            logits,v=model(x,mask,c)
            p=(logits/r.temp).softmax(-1)[0].numpy()
            out[i,0]=v[0];out[i,1:1+len(p)]=p
    return out

def check(model,items,stats):
    out,*actual=infer_batch(model,items,"cpu")
    assert tuple(actual)==stats,(actual,stats)
    np.testing.assert_allclose(out,reference(model,items),rtol=3e-5,atol=3e-6)

def main():
    torch.set_num_threads(1);torch.manual_seed(7)
    rng=np.random.default_rng(42)
    x=rng.uniform(-1,1,INPUTS).astype(np.float32)
    x[64::52]=0;x[64+52*np.array([0,2,7])]=1
    y=x.copy();y[4]=.125
    z=y.copy();z[77]=.99
    c=rng.uniform(-1,1,(3,FEATURES)).astype(np.float32)
    for model in (Policy(),DeepPolicy(256),DeepPolicy(1536)):
        model.eval();deep=isinstance(model,DeepPolicy)
        a,b=ConnectionContext(),ConnectionContext()
        check(model,[request(a,x),request(b,z,7,c)],(0,0,2 if deep else 0,True))
        check(model,[request(a,x,7,c*2,.4),request(b,z,18,temp=1.3)],(2,0,0,True))
        check(model,[request(a,y),request(b,z,18)],(1,int(deep),0,False))
        check(model,[request(a,z,7,c),request(b,x,7,c*.5)],(0,0,2 if deep else 0,False))
        check(model,[request(a,z,key="b"),request(b,x,key="b")],(0,0,2 if deep else 0,False))
        check(model,[request(a,z),request(b,x)],(0,0,2 if deep else 0,False))
        # Two country states: all countries absent, then only own present.
        empty=np.zeros_like(x);own=empty.copy();own[64]=1
        check(model,[request(a,empty),request(b,own)],(0,0,2 if deep else 0,False))
        check(model,[request(a,empty,7,c),request(b,own,7,c)],(2,0,0,False))
        # Separate immutable checkpoints must never share cached activations.
        other=DeepPolicy(model.width) if deep else Policy();other.eval()
        check(other,[request(a,empty,key="other"),request(b,own,key="other")],(0,0,2 if deep else 0,False))
        print(type(model).__name__,getattr(model,"width",64),"CACHE PARITY PASS",flush=True)
    # Microbenchmark: fixed 3-worker homogeneous family batches, warmed CPU,
    # same observations, varying legal masks. Not a real-game or GPU estimate.
    model=DeepPolicy(1536).eval()
    a=[ConnectionContext() for _ in range(3)]
    def batches(cached):
        start=time.perf_counter()
        for i in range(150):
            contexts=a if cached else [ConnectionContext() for _ in range(3)]
            infer_batch(model,[request(ctx,x,37 if i%2 else 18) for ctx in contexts],"cpu")
        return time.perf_counter()-start
    batches(True);batches(False)
    raw=min(batches(False),batches(False));cached=min(batches(True),batches(True))
    print(f"SYNTHETIC CPU REPEATED-OBSERVATION BENCHMARK {raw:.3f}s uncached / {cached:.3f}s cached ({raw/cached:.2f}x)",flush=True)

if __name__=="__main__":main()
