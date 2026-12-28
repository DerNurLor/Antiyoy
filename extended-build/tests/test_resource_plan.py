"""Pure logic regressions for intensive rollouts and resource policies."""
import pathlib
import sys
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
