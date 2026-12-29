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
