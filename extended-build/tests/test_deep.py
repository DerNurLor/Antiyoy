"""Cross-language AYN5 parity, topology, PPO and real mixed-architecture rollouts."""
import argparse
import pathlib
import tempfile
import subprocess
import sys
import hashlib
import json
import socket
import struct
import zlib
import shutil
import threading
import numpy as np
HERE=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import model_format

def fixture():
    x=np.zeros(896,dtype=np.float32);x[:64]=[(i%17-8)/9 for i in range(64)]
    for country in (0,1,3,7):
        off=64+country*52;x[off]=1
        x[off+1:off+52]=[(country*3+i%13-6)/17 for i in range(1,52)]
    x[64+2*52+5]=.75
    c=np.array([[(a*7+j%11-6)/13 for j in range(60)] for a in range(3)],dtype=np.float32)
    return x,c

def numpy_oracle(path,width):
    """Independent CPU math oracle. Runs even in a workspace without PyTorch."""
    data=path.read_bytes();model_format.inspect(data)
    flat=np.frombuffer(data[16:-8],dtype=">f4").astype(np.float32);layers=[];off=0
    for a,b in model_format.deep_layers(width):
        layers.append((flat[off:off+a*b].reshape(b,a),flat[off+a*b:off+(a+1)*b]));off+=(a+1)*b
    def linear(i,x,tanh=False,res=None):
        w,b=layers[i];y=x@w.T+b
        if res is not None:y=y+res
        return np.tanh(y) if tanh else y
    def softmax(x):
        x=np.exp(x-x.max(axis=-1,keepdims=True));return x/x.sum(axis=-1,keepdims=True)
    def attention(q,k):return softmax((q@k.T)/8)@k
    x,c=fixture();local=x[:64];states=x[64:].reshape(16,52)
    e=linear(0,states,True);e=linear(1,e,True,e);own=e[0];others=e[1:][states[1:,0]>0]
    q=linear(2,np.concatenate((local,own)),True)
    h=linear(3,np.concatenate((local,own,others.mean(0),others.max(0),attention(q,others))),True)
    h=linear(4,h,True,h);h=linear(5,h,True)
    val=float(linear(9,linear(8,h,True))[0]);logits=linear(7,linear(6,h,True));p=softmax(logits[[0,2,5]])
    t=linear(10,c,True);t=linear(11,t,True,t)
    ctx=linear(12,h,True);z=linear(13,np.concatenate((t,attention(t,t),np.repeat(ctx[None,:],len(t),axis=0)),1),True)
    prob=softmax(linear(14,z).reshape(-1))
    return np.array([val,*p,val,*prob])

def proof(root,source,torch_test=True):
    javac=[shutil.which("javac")] if shutil.which("javac") else ["java","-m","jdk.compiler/com.sun.tools.javac.Main"]
    subprocess.run([*javac,"-d",str(root),str(source/"NeuralPolicy.java"),str(source/"TerritoryGraph.java"),str(HERE/"tests/DeepPolicyTest.java"),str(HERE/"tests/RemotePolicyTest.java")],check=True)
    for version,size,inputs in ((2,model_format.LEGACY_SIZE,64),(3,model_format.PREVIOUS_SIZE,896)):
        payload=np.linspace(-.2,.2,(size-24)//4,dtype=np.float32).astype(">f4").tobytes()
        data=struct.pack(">4I",0x41594E30+version,inputs,64,19)+payload+struct.pack(">Q",zlib.crc32(payload))
        src=root/f"legacy-{version}.bin";src.write_bytes(data);dst=root/f"converted-{version}.bin"
        subprocess.run(["java","-cp",str(root),"DeepPolicyTest","convert",str(src),str(dst)],check=True)
        assert model_format.migrate_legacy(data)==dst.read_bytes()
        print("EXACT AYN"+str(version)+" TO AYN4 MIGRATION FOR BATCHED OPPONENTS PASS",flush=True)
        for checkpoint in (src,dst):subprocess.run(["java","-Xmx16m","-cp",str(root),"RemotePolicyTest",str(checkpoint),"64"],check=True)
    for width in model_format.WIDTHS:
        path=root/f"java-{width}.bin"
        cmd=["java","-cp",str(root),"DeepPolicyTest",str(width)]
        expected=np.fromstring(subprocess.check_output([*cmd,str(path)],text=True),sep=" ")
        actual=numpy_oracle(path,width)
        assert np.allclose(actual,expected,rtol=3e-5,atol=3e-6),(width,expected,actual)
        subprocess.run(["java","-Xmx16m","-cp",str(root),"RemotePolicyTest",str(path),str(width)],check=True)
        print("AYN5 JAVA / NUMPY PARITY, GRAPH, MASKS AND PERMUTATION PASS",width,flush=True)
        if not torch_test:continue
        import torch
        from torch_policy import DeepPolicy,Optimizer,Rollouts,SIZES,FIELDS,INPUTS,random_checkpoint,read_model,digest
        torch.set_num_threads(1)
        x,c=fixture();x=torch.from_numpy(x[None]);c=torch.from_numpy(c[None])
        actor=DeepPolicy(width);actor.import_weights(path)
        logits,value=actor(x,torch.tensor([37]));q,v=actor(x,torch.tensor([7]),c)
        exact=np.array([value.item(),*logits.softmax(-1)[0,[0,2,5]].tolist(),v.item(),*q.softmax(-1)[0].tolist()])
        assert np.allclose(exact,expected,rtol=3e-5,atol=3e-6),(width,expected,exact)
        # Match masked padded target slots as in worker rollout batches.
        cp=torch.zeros((1,16,60));cp[:,:3]=c
        pad,_=actor(x,torch.tensor([7]),cp)
        assert torch.allclose(pad[:,:3],q,atol=2e-6) and pad[0,3]<-1e8
        roundtrip=root/f"roundtrip-{width}.bin";actor.export(roundtrip);assert roundtrip.read_bytes()==path.read_bytes()
        files=[]
        for kind,n in enumerate((32,32)):
            arr=np.zeros((n,SIZES[kind]),dtype="<f4");arr[:,:INPUTS]=x.numpy()
            arr[:,INPUTS:INPUTS+2]=([37,2] if kind==0 else [7,1])
            arr[:,INPUTS+2]=exact[2] if kind==0 else exact[6]
            arr[:,INPUTS+3]=np.linspace(-1,1,n);arr[:,INPUTS+4]=.3;arr[:,INPUTS+5]=-1
            if kind:arr[:,FIELDS:FIELDS+180]=c.numpy().reshape(-1)
            roll=root/f"{width}-{kind}.bin";arr.tofile(roll);files.append((roll,kind))
        opt=Optimizer(path,"cpu",32,2,False,4);samples=Rollouts(files);assert opt.train(samples)==64;samples.close()
        trained=root/f"trained-{width}.bin";sha=opt.model.export(trained)
        assert not np.array_equal(read_model(path)[2],read_model(trained)[2])
        adam=root/f"{width}.pt";opt.save(adam,sha);assert Optimizer(trained,"cpu",32,2).restore(adam,sha)
        # Load the *trained PyTorch* checkpoint on Java, not just Java-initialized weights.
        expected2=np.fromstring(subprocess.check_output([*cmd,str(root/f"trained-roundtrip-{width}.bin"),str(trained)],text=True),sep=" ")
        assert np.allclose(numpy_oracle(trained,width),expected2,rtol=3e-5,atol=3e-6)
        assert opt.last_kl is not None
        print("AYN5 PYTORCH PPO, ADAM AND EXPORT TO JAVA PASS",width,flush=True)
    if torch_test:
        from batched_inference import InferenceServer,HEADER,RESPONSE,receive
        from torch_policy import load_policy,grow_checkpoint
        import torch
        source=root/"trained-256.bin";grown=root/"grown-1024.bin"
        grow_checkpoint(source,grown,1024,173)
        old,new=load_policy(source),load_policy(grown)
        x,c=fixture();x=torch.from_numpy(x[None]);c=torch.from_numpy(c[None])
        for mask,candidates in ((torch.tensor([37]),None),(torch.tensor([7]),c)):
            a,v=old(x,mask,candidates);b,w=new(x,mask,candidates)
            assert torch.allclose(a,b,rtol=3e-5,atol=3e-6) and torch.allclose(v,w,rtol=3e-5,atol=3e-6)
        print("FUNCTION-PRESERVING AYN5 GROWTH 256 TO 1024 PASS",flush=True)
        path=root/"trained-256.bin";srv=InferenceServer("cpu",4,50.)
        try:
            sha=srv.register(path);x,c=fixture();model=load_policy(path)
            s=socket.socket(socket.AF_UNIX);s.connect(srv.path)
            with s:
                for mask,candidates in ((37,None),(7,c)):
                    n=0 if candidates is None else len(candidates)
                    data=x if n==0 else np.concatenate((x,candidates.reshape(-1)))
                    s.sendall(HEADER.pack(bytes.fromhex(sha),mask,n,1.)+data.astype(">f4").tobytes())
                    status,val,*prob=RESPONSE.unpack(receive(s,RESPONSE.size))
                    logits,expected=model(torch.from_numpy(x[None]),torch.tensor([mask]),None if n==0 else torch.from_numpy(c[None]))
                    assert status==0 and abs(val-expected.item())<2e-6
                    assert np.allclose(prob[:logits.shape[1]],logits.softmax(-1).detach().numpy()[0],atol=2e-6)
                assert srv.stats()["requests"]==2
            # Simultaneous family and spatial requests must share a single encode.
            barrier=threading.Barrier(2);responses=[]
            def simultaneous(mask,candidates):
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.connect(srv.path);n=0 if candidates is None else len(candidates)
                    data=x if n==0 else np.concatenate((x,candidates.reshape(-1)))
                    barrier.wait()
                    sock.sendall(HEADER.pack(bytes.fromhex(sha),mask,n,1.)+data.astype(">f4").tobytes())
                    responses.append(RESPONSE.unpack(receive(sock,RESPONSE.size))[0])
            threads=[threading.Thread(target=simultaneous,args=(37,None)),threading.Thread(target=simultaneous,args=(7,c))]
            for t in threads:t.start()
            for t in threads:t.join(5)
            assert responses==[0,0] and srv.stats()["mixed_batches"]>=1
        finally:srv.close()
        print("PRIVATE BATCHED INFERENCE PROTOCOL PASS",flush=True)

def integration(root,rival):
    # A real random AYN5 compact learner, mixed with previous AYN4 model.
    cmd=[sys.executable,str(HERE/"train-forever.py"),"--data-dir",str(root),"--backend","cpu","--architecture","compact",
         "--fresh-model","--model-seed","5157","--cycles","1","--workers","2","--worker-heap","512m",
         "--minibatch","128","--epochs","1","--games","32","--rollout-games","32","--teacher-games","0","--rounds","12","--validation","8","--test","8",
         "--benchmark-games","8","--benchmark-rounds","12","--nice","0","--league","--shortlist","1","--league-games","4",
         "--league-rival",str(rival),"--inference","batched"]
    subprocess.run(cmd,check=True,timeout=600)
    state=json.loads((root/"state.json").read_text());assert state["ppo_games"]==32
    runs=list((root/"runs").iterdir());assert len(runs)==1
    run=runs[0];report=json.loads((run/"neural-training-report.json").read_text())
    assert report["model_format"]==5 and report["model_width"]==128 and report["parameters"]==model_format.deep_weights(128)
    assert report["invalid_actions"]==0 and report["ppo_samples"]>100 and report["spatial_decisions"]>0
    assert report["inference"]["requests"]>0 and report["inference"]["batches"]>0
    assert report["weightless_matches"]>=32, "Real desktop workers retained local model weights"
    assert len(report["rollout_packets"])==1 and report["rollout_packets"][0]["games"]==32
    assert report["optimized_samples"]>0
    assert report["performance"]["collected_ppo_games"]==32 and report["performance"]["collected_samples"]==report["ppo_samples"]
    sha=hashlib.sha256(rival.read_bytes()).hexdigest()
    assert any(x["opponent"]==sha for x in report["league_matches"])
    assert report["league_rollout_opponents"].get(sha,0)>0
    assert (root/"initial-policy.bin").read_bytes()[:4]==b"AYN5" and (run/"neural-policy.bin").read_bytes()[:4]==b"AYN5"
    print("REAL AYN5 32-GAME PPO PACKET, OLD RIVAL ROLLOUTS AND BATCHED INFERENCE PASS",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=pathlib.Path,default=HERE.parent/"core/src/yio/tro/antiyoy/ai/neural")
    p.add_argument("--numpy-only",action="store_true");p.add_argument("--integration",type=pathlib.Path);p.add_argument("--rival",type=pathlib.Path)
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as d:proof(pathlib.Path(d),args.source,not args.numpy_only)
    if args.integration:integration(args.integration,args.rival.resolve())
