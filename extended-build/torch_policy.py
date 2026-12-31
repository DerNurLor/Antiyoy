"""AYN4-compatible actor/critic, masked PPO, disk-backed rollout minibatches."""
import hashlib
import math
import os
from pathlib import Path
import struct
import zlib

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
import model_format as formats

INPUTS, HIDDEN, ACTIONS, CANDIDATES, FEATURES, SPATIAL = 896, 64, 19, 16, 60, 24
FIELDS = INPUTS + 6
SIZES = (FIELDS, FIELDS + CANDIDATES * FEATURES)
WEIGHTS = 61732
HEADER = struct.pack(">4I", 0x41594e34, INPUTS, HIDDEN, ACTIONS)


def atomic(path, data):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_ayn4(path):
    data = Path(path).read_bytes()
    if (len(data) != 24 + WEIGHTS * 4 or data[:16] != HEADER or
            zlib.crc32(data[16:-8]) != struct.unpack(">Q", data[-8:])[0]):
        raise ValueError(f"Invalid AYN4 checkpoint: {path}")
    values = np.frombuffer(data[16:-8], dtype=">f4").astype(np.float32)
    if not np.isfinite(values).all():
        raise ValueError("Nonfinite AYN4 weights")
    return values


def encode_ayn4(values):
    if values.shape != (WEIGHTS,) or not np.isfinite(values).all():
        raise ValueError("Invalid AYN4 weights")
    payload = values.astype(">f4").tobytes()
    return HEADER + payload + struct.pack(">Q", zlib.crc32(payload))


def read_model(path):
    data=Path(path).read_bytes()
    version,width,count=formats.inspect(data,verify=False)
    if zlib.crc32(data[16:-8])!=struct.unpack(">Q",data[-8:])[0]:raise ValueError("Invalid model checksum")
    if version in (2,3):
        data=formats.migrate_legacy(data);version,width,count=formats.inspect(data)
    values=np.frombuffer(data[16:-8],dtype=">f4").astype(np.float32)
    if not np.isfinite(values).all():raise ValueError("Nonfinite model weights")
    return version,width,values

def encode_model(values,width):
    if width==64:return encode_ayn4(values)
    if values.shape!=(formats.deep_weights(width),) or not np.isfinite(values).all():raise ValueError("Invalid AYN5 weights")
    payload=values.astype(">f4").tobytes()
    return struct.pack(">4I",0x41594E35,INPUTS,width,ACTIONS)+payload+struct.pack(">Q",zlib.crc32(payload))

class Policy(nn.Module):
    def __init__(self):
        super().__init__()
        self.hidden = nn.Linear(INPUTS, HIDDEN)
        self.head = nn.Linear(HIDDEN, ACTIONS + 1)
        self.pointer = nn.Linear(HIDDEN + FEATURES, SPATIAL)
        self.spatial_score = nn.Linear(SPATIAL, 1, bias=False)

    def components(self):
        return (self.hidden.weight, self.hidden.bias, self.head.weight, self.head.bias,
                self.pointer.weight, self.pointer.bias, self.spatial_score.weight)

    def import_weights(self, path):
        version,width,flat=read_model(path)
        if version!=4 or width!=64:raise ValueError("Wrong AYN4 architecture")
        offset = 0
        with torch.no_grad():
            for parameter in self.components():
                n = parameter.numel()
                parameter.copy_(torch.from_numpy(flat[offset:offset+n].reshape(tuple(parameter.shape))))
                offset += n
        assert offset == WEIGHTS

    def export(self, path):
        flat = np.concatenate([p.detach().cpu().numpy().reshape(-1) for p in self.components()])
        atomic(path, encode_ayn4(flat))
        return digest(path)

    def encode(self,x):
        return torch.tanh(self.hidden(x))
    def heads(self,h,mask,candidates=None):
        y = self.head(h)
        if candidates is None:
            logits = y[:, :ACTIONS]
        else:
            # Algebraically identical to Java's shared context + candidate scorer.
            context = F.linear(h, self.pointer.weight[:, :HIDDEN], self.pointer.bias)
            features = F.linear(candidates, self.pointer.weight[:, HIDDEN:])
            logits = self.spatial_score(torch.tanh(context[:, None, :] + features)).squeeze(-1)
        logits = logits.float()
        allowed = (mask[:, None] & (1 << torch.arange(logits.shape[1], device=h.device))) != 0
        return logits.masked_fill(~allowed, -1e9), y[:, ACTIONS].float()
    def forward(self,x,mask,candidates=None):return self.heads(self.encode(x),mask,candidates)


class DeepPolicy(nn.Module):
    """AYN5. Full relational world encoding and permutation-equivariant target scoring."""
    def __init__(self,width=256):
        super().__init__()
        self.width=width
        self.layers=nn.ModuleList(nn.Linear(a,b) for a,b in formats.deep_layers(width))
        for i,layer in enumerate(self.layers):
            nn.init.xavier_uniform_(layer.weight,gain=.1 if i in (7,9,14) else 1.)
            nn.init.zeros_(layer.bias)
    def components(self):
        return tuple(p for layer in self.layers for p in (layer.weight,layer.bias))
    def import_weights(self,path):
        version,width,flat=read_model(path)
        if version!=5 or width!=self.width:raise ValueError("Wrong AYN5 architecture")
        off=0
        with torch.no_grad():
            for p in self.components():
                n=p.numel();p.copy_(torch.from_numpy(flat[off:off+n].reshape(tuple(p.shape))));off+=n
        assert off==formats.deep_weights(self.width)
    def export(self,path):
        flat=np.concatenate([p.detach().cpu().numpy().reshape(-1) for p in self.components()])
        atomic(path,encode_model(flat,self.width));return digest(path)
    @staticmethod
    def attention(q,keys,valid):
        # q=[B,Q,64]; keys=[B,K,64]; invalid/padded keys never influence the answer.
        z=((q.float() @ keys.float().transpose(1,2))/8.).float()
        z=z.masked_fill(~valid[:,None,:],-1e9)
        w=z.softmax(-1)*valid[:,None,:]
        w=w/w.sum(-1,keepdim=True).clamp_min(1e-8)
        return (w @ keys.float()).to(keys.dtype)
    def encode_countries(self,country_inputs):
        """Independent of local action, mask and pointer. The inference server
        can reuse these exact immutable features between engine decisions."""
        l=self.layers;countries=country_inputs.reshape(-1,16,52)
        present=countries[:,:,0]>0
        a=torch.tanh(l[0](countries));e=torch.tanh(l[1](a)+a)
        own=e[:,0]*present[:,0,None];others=e[:,1:];valid=present[:,1:]
        mean=(others*valid[:,:,None]).sum(1)/valid.sum(1,keepdim=True).clamp_min(1)
        maxv=others.float().masked_fill(~valid[:,:,None],-1e9).amax(1)
        maxv=torch.where(valid.any(1,keepdim=True),maxv,0.).to(others.dtype)
        return own,mean,maxv,others,valid
    def encode_local(self,local,country_state):
        l=self.layers;own,mean,maxv,others,valid=country_state
        q=torch.tanh(l[2](torch.cat((local,own),-1)))
        attended=self.attention(q[:,None],others,valid).squeeze(1)
        h=torch.tanh(l[3](torch.cat((local,own,mean,maxv,attended),-1)))
        h=torch.tanh(l[4](h)+h);return torch.tanh(l[5](h))
    def encode(self,x):
        return self.encode_local(x[:,:64],self.encode_countries(x[:,64:]))
    def value_head(self,h):
        return self.layers[9](torch.tanh(self.layers[8](h))).squeeze(-1).float()
    def pointer_context(self,h):
        return torch.tanh(self.layers[12](h))
    def policy_head(self,h,mask,candidates=None,pointer=None):
        l=self.layers
        if candidates is None:
            logits=l[7](torch.tanh(l[6](h))).float()
        else:
            c=torch.tanh(l[10](candidates));c=torch.tanh(l[11](c)+c)
            valid=(mask[:,None] & (1 << torch.arange(c.shape[1],device=h.device)))!=0
            peers=self.attention(c,c,valid)
            context=(self.pointer_context(h) if pointer is None else pointer)[:,None,:].expand(-1,c.shape[1],-1)
            logits=l[14](torch.tanh(l[13](torch.cat((c,peers,context),-1)))).squeeze(-1).float()
        allowed=(mask[:,None] & (1 << torch.arange(logits.shape[1],device=h.device)))!=0
        return logits.masked_fill(~allowed,-1e9)
    def heads(self,h,mask,candidates=None):
        value=self.value_head(h)
        return self.policy_head(h,mask,candidates),value
    def forward(self,x,mask,candidates=None):return self.heads(self.encode(x),mask,candidates)

def new_policy(width):
    return Policy() if width==64 else DeepPolicy(width)

def load_policy(path):
    version,width,values=read_model(path)
    model=new_policy(width)
    offset=0
    with torch.no_grad():
        for parameter in model.components():
            n=parameter.numel()
            parameter.copy_(torch.from_numpy(values[offset:offset+n].reshape(tuple(parameter.shape))))
            offset+=n
    if offset!=len(values):raise ValueError("Incorrect checkpoint parameter count")
    return model

def random_checkpoint(path,width,seed):
    # A true random initial actor and critic, independent of all existing weights.
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed)
        model=new_policy(width)
        return model.export(path)

def grow_checkpoint(source,destination,width,seed):
    """Expand AYN5 without changing the existing policy at initialization.

    Added neurons have random incoming connections. Old outputs initially ignore
    new channels, so the expanded policy matches the old one; gradients can then
    train the added channels. Adam must be freshly initialized for this layout.
    """
    version,old_width,_=read_model(source)
    if version!=5 or width<=old_width:raise ValueError("Growth requires a strictly wider AYN5 architecture")
    old=load_policy(source)
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed);new=DeepPolicy(width)
    with torch.no_grad():
        for a,b in zip(old.layers,new.layers):
            b.weight[:a.out_features,:].zero_()
            b.weight[:a.out_features,:a.in_features].copy_(a.weight)
            b.bias[:a.out_features].copy_(a.bias)
    return new.export(destination)

class Rollouts:
    """Only minibatches in RAM/VRAM; each immutable match file stays memory-mapped."""
    def __init__(self, paths):
        self.groups = [[], []]
        self.counts = [0, 0]
        self.paths = []
        sum_adv = sq_adv = 0.0
        for path, kind in paths:
            path = Path(path)
            width = SIZES[kind]
            length = path.stat().st_size
            if length % (width * 4):
                raise ValueError(f"Truncated rollout {path}")
            self.paths.append(path)
            n = length // (width * 4)
            if not n:
                continue
            data = np.memmap(path, dtype="<f4", mode="r", shape=(n, width))
            # Validate compact decision metadata in chunks, without copying observations.
            for off in range(0, n, 8192):
                meta = np.asarray(data[off:off+8192, INPUTS:FIELDS])
                if not np.isfinite(meta).all():
                    raise ValueError("Nonfinite rollout metadata")
                mask, action = meta[:,0].astype(np.int64), meta[:,1].astype(np.int64)
                max_actions = ACTIONS if kind == 0 else CANDIDATES
                if (np.any(mask <= 0) or np.any(mask >= 1 << max_actions) or
                        np.any(action < 0) or np.any(action >= max_actions) or
                        np.any((mask & (1 << action)) == 0) or np.any(meta[:,2] < 0) or np.any(meta[:,2] > 1.00001)):
                    raise ValueError("Illegal policy sample")
                advantage = meta[:,3].astype(np.float64)
                sum_adv += advantage.sum()
                sq_adv += np.dot(advantage, advantage)
            self.groups[kind].append((self.counts[kind], self.counts[kind]+n, data))
            self.counts[kind] += n
        self.ends=[np.array([hi for _,hi,_ in group],dtype=np.int64) for group in self.groups]
        self.total = sum(self.counts)
        self.mean = sum_adv / max(1, self.total)
        self.sd = math.sqrt(max(1e-5, sq_adv / max(1, self.total) - self.mean**2))

    def batches(self, size, rng):
        # Shuffle all samples, then divide each optimizer step into homogeneous heads.
        order = rng.permutation(self.total)
        for start in range(0, self.total, size):
            idx = order[start:start+size]
            heads = []
            for kind, selection in enumerate((idx[idx < self.counts[0]], idx[idx >= self.counts[0]]-self.counts[0])):
                if not len(selection):
                    continue
                batch = np.empty((len(selection), SIZES[kind]), dtype=np.float32)
                # Cumulative file ranges are monotonic: one sort of the
                # global indices yields the same per-file ascending offsets.
                # Scatter back into the ORIGINAL randomized minibatch order.
                positions=np.argsort(selection)
                sorted_ids=np.searchsorted(self.ends[kind],selection[positions],side="right")
                boundaries=np.flatnonzero(sorted_ids[1:]!=sorted_ids[:-1])+1
                for take in np.split(positions,boundaries):
                    group_id=np.searchsorted(self.ends[kind],selection[take[0]],side="right")
                    lo,_,data=self.groups[kind][group_id]
                    batch[take]=data[selection[take]-lo]
                if not np.isfinite(batch).all():
                    raise ValueError("Nonfinite rollout input")
                heads.append((kind, batch))
            yield len(idx), heads

    def close(self):
        self.groups = [[], []]
        for path in self.paths:
            path.unlink(missing_ok=True)


class Optimizer:
    def __init__(self, path, device, minibatch=512, epochs=2, amp=False, seed=0):
        self.device = torch.device(device)
        if self.device.type == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable in this PyTorch installation; install CUDA PyTorch or choose CPU.")
        self.model = load_policy(path).to(self.device)
        self.deep=isinstance(self.model,DeepPolicy)
        self.adam = torch.optim.Adam(self.model.parameters(), lr=.00015 if self.deep else .00030, betas=(.9,.999), eps=1e-8)
        self.rng = np.random.default_rng(seed)
        self.minibatch, self.epochs = minibatch, epochs
        self.amp = bool(amp and self.device.type == "cuda")
        self.scaler = torch.amp.GradScaler("cuda", enabled=self.amp)
        self.last_loss = None
        self.last_kl=None;self.last_clip=None;self.last_epochs=0;self.last_optimized=0;self.last_steps=0
        self.entropy_coefficient=.012 if self.deep else .006
        self.last_entropy=None;self.last_critic_mae=None;self.last_explained_variance=None

    def restore(self, path, model_sha):
        if not Path(path).is_file():
            return False
        state = torch.load(path, map_location="cpu", weights_only=True)
        if state.get("format") != 1 or state.get("model_sha256") != model_sha:
            return False
        self.adam.load_state_dict(state["adam"])
        if self.amp and state.get("scaler"):
            self.scaler.load_state_dict(state["scaler"])
        return True

    def save(self, path, model_sha):
        path = Path(path)
        tmp = path.with_suffix(path.suffix+".tmp")
        with tmp.open("wb") as f:
            torch.save(dict(format=1, model_sha256=model_sha, adam=self.adam.state_dict(),
                            scaler=self.scaler.state_dict()), f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    @torch.inference_mode()
    def behavior_kl(self,paths,max_per_head=256):
        """Deterministic sample of stale *actual* behavior likelihoods, before PPO."""
        total=0.;n=0
        for path,kind in paths:
            width=SIZES[kind];length=Path(path).stat().st_size
            if length%(4*width):raise ValueError("Truncated prefetched experience")
            count=length//(4*width)
            if not count:continue
            mm=np.memmap(path,dtype="<f4",mode="r",shape=(count,width))
            idx=np.linspace(0,count-1,min(count,max_per_head),dtype=np.int64)
            t=torch.from_numpy(np.array(mm[idx],dtype=np.float32)).to(self.device)
            del mm
            x,meta=t[:,:INPUTS],t[:,INPUTS:FIELDS]
            mask=meta[:,0].long();action=meta[:,1].long();old=meta[:,2].clamp_min(1e-8)
            candidates=t[:,FIELDS:].reshape(-1,CANDIDATES,FEATURES) if kind else None
            logits,_=self.model(x,mask,candidates)
            logratio=(F.log_softmax(logits,dim=-1).gather(1,action[:,None]).squeeze(1)-old.log()).clamp(-30,20)
            total+=float((logratio.exp()-1-logratio).sum());n+=len(idx)
        return total/n if n and math.isfinite(total) else None

    def train(self, data, on_step=lambda: None):
        if not data.total:
            return 0
        total_loss=torch.zeros((),device=self.device);seen=0
        self.last_epochs=0;self.last_optimized=0;self.last_steps=0;stop=False
        for _ in range(self.epochs):
            epoch_kl=torch.zeros((),device=self.device);epoch_clip=torch.zeros((),device=self.device);epoch_seen=0
            # Entropy is normalized by the number of legal choices. Critic error is
            # measured against actual return targets, not a classification accuracy.
            metrics=torch.zeros(6,device=self.device,dtype=torch.float64);metric_count=0
            step_count=0
            for count, heads in data.batches(self.minibatch, self.rng):
                on_step()
                self.adam.zero_grad(set_to_none=True)
                step_count+=1
                for kind, array in heads:
                    t = torch.from_numpy(array).to(self.device)
                    x, meta = t[:, :INPUTS], t[:, INPUTS:FIELDS]
                    mask, action, old, advantage, target, teaching = (meta[:,0].long(), meta[:,1].long(),
                        meta[:,2].clamp_min(1e-8), ((meta[:,3]-data.mean)/data.sd).clamp(-4,4),
                        meta[:,4], meta[:,5].long())
                    candidates = t[:, FIELDS:].reshape(-1,CANDIDATES,FEATURES) if kind else None
                    with torch.autocast(self.device.type, dtype=torch.float16, enabled=self.amp):
                        logits, value = self.model(x, mask, candidates)
                    logp = F.log_softmax(logits, dim=-1)
                    prob = logp.exp()
                    selected = logp.gather(1, action[:,None]).squeeze(1)
                    ratio = (selected - old.log()).clamp(-30,20).exp()
                    if self.deep:
                        with torch.no_grad():
                            epoch_kl+=((ratio-1)-(selected-old.log())).sum()
                            epoch_clip+=((ratio-1).abs()>.2).sum()
                            epoch_seen+=len(array)
                    policy_loss = -torch.minimum(ratio*advantage, ratio.clamp(.8,1.2)*advantage)
                    entropy = -(prob*logp).sum(-1)
                    with torch.no_grad():
                        choices=(logits>-1e8).sum(-1).clamp_min(2)
                        residual=(target-value).detach().double();target_d=target.double()
                        metrics+=torch.stack(((entropy.detach()/choices.float().log()).double().sum(),
                                  residual.abs().sum(),target_d.sum(),target_d.square().sum(),
                                  residual.sum(),residual.square().sum())).double()
                        metric_count+=len(array)
                    critic = .35*F.huber_loss(value,target,reduction="none",delta=4.)
                    loss = policy_loss + critic - self.entropy_coefficient*entropy
                    if not kind:
                        label = teaching.clamp(0,ACTIONS-1)
                        valid = (teaching>=0)&(teaching<ACTIONS)&((mask & (1 << label))!=0)
                        loss = loss - .16*torch.where(valid,logp.gather(1,label[:,None]).squeeze(1),0.)
                    self.scaler.scale(loss.sum()/count).backward()
                    total_loss += policy_loss.detach().sum()
                    seen += len(array)
                self.scaler.unscale_(self.adam)
                if self.deep:
                    torch.nn.utils.clip_grad_norm_(self.model.parameters(),.8,error_if_nonfinite=not self.amp)
                else:
                    if not self.amp:
                        checks=[torch.isfinite(p.grad).all() for p in self.model.parameters() if p.grad is not None]
                        if checks and not bool(torch.stack(checks).all()):raise FloatingPointError("Nonfinite PPO gradient")
                    torch.nn.utils.clip_grad_value_(self.model.parameters(),2.)
                self.scaler.step(self.adam)
                self.scaler.update()
                self.last_optimized=seen;self.last_steps+=1
                if self.deep and step_count%16==0:
                    # Long rollouts can have hundreds of optimizer steps in one
                    # epoch; stop policy drift before spending the full epoch.
                    if float(epoch_kl/max(1,epoch_seen))>.025:
                        stop=True;break
            self.last_epochs+=1
            if metric_count:
                ent,mae,y,y2,e,e2=(metrics/metric_count).cpu().tolist()
                self.last_entropy=max(0.,min(1.,ent));self.last_critic_mae=mae
                variance=max(0.,y2-y*y)
                ev=1.-max(0.,e2-e*e)/variance if variance>1e-8 else None
                self.last_explained_variance=ev if ev is not None and math.isfinite(ev) else None
            if self.deep:
                self.last_kl=float(epoch_kl/max(1,epoch_seen));self.last_clip=float(epoch_clip/max(1,epoch_seen))
                # Too large a change in policy means later passes over the same old
                # trajectories are unsafe. Fresh real games are more valuable.
                if stop or self.last_kl>.025:break
        self.last_loss = float(total_loss/max(1,seen));self.last_optimized=seen
        return data.total
