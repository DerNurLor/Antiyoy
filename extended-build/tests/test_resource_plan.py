"""Pure logic regressions for intensive rollouts and resource policies."""
import pathlib
import sys
import tempfile
from types import SimpleNamespace
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import resource_plan as r
import model_format as f

def main():
    assert r.worker_capacity(12,8192,768,1536,"intensive")==6
    assert r.worker_capacity(12,16384,768,1536,"balanced")==6
    assert r.worker_capacity(12,16384,512,1536,"intensive")==12
    assert r.worker_capacity(12,8192,768,1536,"intensive",4)==4
    guard=r.MemoryGuard(6,1536)
    assert guard.update(500,1)==1 and guard.update(2500,2)==1
    assert guard.update(2500,5)==2
    assert guard.update(1200,6)==1
    guard.reconfigure(3,1024);assert guard.maximum==3 and guard.reserve==1024
    guard.update(9999,20);guard.update(9999,25);assert guard.limit==3
    assert guard.update(9999,26,"critical")==2
    assert guard.update(9999,27,"high")==2 and guard.update(9999,28)==2
    assert guard.update(9999,30)==3
    # Bursty requests cannot collapse the entire pool in one memory sample.
    guard=r.MemoryGuard(6,1536)
    assert guard.update(5000,100,"critical")==5
    for i in range(1,6):assert guard.update(5000,100+i*.4,"critical")==5
    assert guard.update(5000,103,"critical")==4
    for i in range(104,150):guard.update(5000,i,"critical")
    assert guard.limit==3
    for i in range(150,160):guard.update(5000,i,"high")
    assert guard.limit==3
    assert guard.update(600,160,"critical")==1
    # PSI alone, even for minutes, cannot stop a machine with headroom.
    e=r.MemoryEmergency()
    for i in range(120):
        assert not e.update(4096,i,1536,"critical")["armed"]
    # A huge user-selected soft reserve must not create an emergency.
    assert not e.update(3000,120,16384,"critical")["armed"]
    assert not e.update(1500,121,16384,"critical")["armed"]
    # Brief low-memory spikes reset on recovery, not accumulate.
    for i in range(122,130):assert not e.update(600,i,1536,"critical")["stop_requested"]
    assert not e.update(4096,130,1536,"critical")["armed"]
    for i in range(131,143):assert not e.update(600,i,1536,"critical")["stop_requested"]
    assert e.update(600,143,1536,"critical")["stop_requested"]
    assert not e.update(900,144,1536,"critical")["armed"]
    # Severe depletion with no PSI support must still protect the desktop.
    for i in range(145,149):assert not e.update(200,i,1536,"normal")["stop_requested"]
    assert e.update(200,149,1536,"normal")["stop_requested"]
    # A gap between observations (e.g. suspended process) is not evidence
    # that the condition persisted that whole time.
    assert not e.update(200,200,1536,"critical")["stop_requested"]
    assert not e.update(4096,201,1536,"normal")["armed"]
    with tempfile.TemporaryDirectory() as t:
        proc=pathlib.Path(t);(proc/"pressure").mkdir()
        (proc/"pressure/memory").write_text("some avg10=6.00 avg60=2.00 avg300=0.00 total=42\nfull avg10=1.00 avg60=0.00 avg300=0.00 total=4\n")
        (proc/"meminfo").write_text("SwapTotal: 10000 kB\nSwapFree: 500 kB\n")
        (proc/"vmstat").write_text("pswpin 10\npswpout 30\n")
        probe=r.MemoryPressure();assert probe.sample(1,proc)["level"]=="high"
        (proc/"vmstat").write_text("pswpin 10000\npswpout 30000\n")
        assert probe.sample(2,proc)["level"]=="critical"
        (proc/"pressure/memory").write_text("some avg10=0.00\nfull avg10=0.00\n")
        assert probe.sample(3,proc)["level"]=="normal" # high static swap is not active thrashing
    assert r.worker_ceiling(12,5)==12 and r.worker_ceiling(24,5)==16
    slots=[SimpleNamespace(job=None),SimpleNamespace(job={"id":1})]
    assert r.pool_action(slots,1,8192,1024,512) is None
    slots[-1].job=None;assert r.pool_action(slots,1,8192,1024,512)=="retire"
    assert r.pool_action(slots,4,1500,1024,512) is None
    assert r.pool_action(slots,4,8192,1024,512)=="grow"
    with tempfile.TemporaryDirectory() as t:
        root=pathlib.Path(t)
        assert r.load_control(root)==r.CONTROL_DEFAULT
        c=r.save_control(root,dict(workers=12,reserve_mib=1024,inference_batch=8))
        assert c==r.load_control(root) and c["revision"]!="default"
        for bad in (dict(c,workers=0),dict(c,reserve_mib=0),dict(c,workers=True),dict(c,inference_batch=65)):
            bad.pop("revision")
            try:r.save_control(root,bad)
            except ValueError:pass
            else:raise AssertionError("Invalid live control accepted")
        assert r.load_control(root)==c
    for target in r.ROLLOUT_CHOICES:
        total=384;checkpoint=max(target,8,total//16*4);start=0;packets=[]
        while start<total:
            count=r.next_rollout(start,total,checkpoint,target)
            assert 0<count<=target and start+count<=total
            packets.append(count);start+=count
        assert sum(packets)==total and target in packets
    slots=r.opponent_slots(range(64),3)
    assert set(slots.values())=={0,1,2,3} and all(list(slots.values()).count(x)==16 for x in range(4))
    # A 64-game packet has all four opponent slots, not just self-play.
    assert sorted(k for k in slots if slots[k]==1 and k%4==1)==[9,13,41,45]
    assert f.deep_weights(1024)>2_000_000 and f.deep_weights(1536)>5_000_000
    print("RESOURCE CAPACITY, RAM HYSTERESIS, LARGE PACKETS AND MIXED RIVALS PASS",flush=True)
if __name__=="__main__":main()
