"""Pure filesystem and promotion-gate regression checks, independent of graphics."""
import importlib.util
import pathlib
import sys
import tempfile
import json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location('trainer',pathlib.Path(__file__).resolve().parents[1]/'train-forever.py')
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
source=pathlib.Path(sys.argv[1]).resolve();original_hash=t.model_hash(source)
def metric(w,l,m,b):
    return dict(matches=8,wins_by_territory=w,opponent_wins=l,ties=8-w-l,model_seats=8,baseline_seats=8,model_mean_territory=m,baseline_mean_territory=b)
report=dict(head_to_head=metric(6,2,.65,.35),heldout_trained=metric(5,3,.6,.4),heldout_reference=metric(4,4,.5,.5),seed_override=321,ppo_games=8,ppo_samples=1234)
assert t.promotion(report)[0]
assert not t.promotion(dict(report,head_to_head=metric(2,6,.35,.65)))[0]
assert not t.promotion(dict(report,heldout_trained=metric(0,8,.1,.9)))[0]
# A development gain can pass without an extreme territory advantage, but not with major losses.
def quality(m,model,base):
    return dict(m,model_mean_quality=model,baseline_mean_quality=base)
advanced=dict(report,head_to_head=quality(metric(4,4,.50,.50),.50,.40),
              heldout_trained=quality(metric(4,4,.50,.50),.50,.40),
              heldout_reference=quality(metric(4,4,.50,.50),.40,.40))
assert t.promotion(advanced)[0]
assert not t.promotion(dict(advanced,head_to_head=quality(metric(2,6,.35,.65),.80,.20)))[0]
with tempfile.TemporaryDirectory() as d:
    root=pathlib.Path(d);run=root/'runs'/'test';run.mkdir(parents=True)
    import struct,zlib
    new=root/'ayn3.bin';payload=bytes(t.PREVIOUS_SIZE-24)
    new.write_bytes(struct.pack('>4I',0x41594E33,t.MODEL_INPUTS,64,19)+payload+struct.pack('>Q',zlib.crc32(payload)))
    assert t.model_hash(new)
    pointer=root/"ayn4.bin";payload4=bytes(t.MODEL_SIZE-24)
    pointer.write_bytes(struct.pack(">4I",0x41594E34,t.MODEL_INPUTS,64,19)+payload4+struct.pack(">Q",zlib.crc32(payload4)))
    assert t.model_hash(pointer)
    t.copy_model(new,root/'copy-ayn3.bin');assert t.model_hash(new)==t.model_hash(root/'copy-ayn3.bin')
    t.copy_model(source,root/'champion.bin');t.copy_model(source,root/'working-policy.bin')
    t.copy_model(source,run/'progress-policy.bin')
    t.save_json(run/'progress.json',dict(ppo_games=4,ppo_samples=777))
    state=dict(active='test',completed_cycles=0,ppo_games=0,ppo_samples=0,rejections=0,champion_sha256=original_hash)
    t.recover(root,state);assert not state['active'] and state['ppo_games']==4 and state['ppo_samples']==777
    assert t.model_hash(root/'champion.bin')==original_hash
    broken=root/'invalid.bin';broken.write_bytes(source.read_bytes()[:-1])
    try:t.copy_model(broken,root/'champion.bin')
    except ValueError:pass
    else:raise AssertionError('Accepted malformed model')
    assert t.model_hash(root/'champion.bin')==original_hash
    state['active']='test';t.save_json(run/'config.json',dict(seed=321,games=8,champion_sha256=original_hash,human_ppo_offset=4))
    t.copy_model(source,run/'neural-policy.bin')
    cursor=t.human_replay.attempted(None,"f"*64,12)
    t.save_json(run/'neural-training-report.json',dict(report,head_to_head=metric(2,6,.35,.65),human_replay_schedule=cursor))
    t.finish_cycle(root,state,run);assert state['completed_cycles']==1 and state['rejections']==1 and state['ppo_games']==12
    assert t.human_replay.schedule_for(state,{})==cursor
    assert t.model_hash(root/'champion.bin')==original_hash
print('CONTINUOUS RECOVERY AND PROMOTION TEST PASS')

# Fixed gates cannot drift downward even when each new candidate is only slightly worse.
import benchmark as b
def fixed(q,land=.5):
    m=quality(metric(4,4,land,1-land),q,.25)
    m.update(model_survivors=6,baseline_survivors=6,model_mean_farm_density=.1,model_mean_fortified_border=.2,
             model_mean_economy=.4,model_mean_army_ready=.3,model_mean_profit=8)
    for k in ("quality","farm_density","fortified_border","economy","army_ready","profit"):
        m["model_survivor_mean_"+k]=m["model_mean_"+k]
    return m
suite=b.suite_id(8,12)
def result(c,r):
    return dict(report,format=6,benchmark_id=suite,fixed_candidate=c,fixed_reference=r,fixed_archive=[])
okay,index,first=b.evaluate(result(fixed(.28),fixed(.30)),None,suite,"a"*64,"b"*64,"one",True,False,[])
assert okay and index["high_water"]["quality"]==.30
okay,new,second=b.evaluate(result(fixed(.26),fixed(.28)),index,suite,"c"*64,"a"*64,"two",True,False,[])
assert not okay and not second["fixed_gate"]["quality"] and new["high_water"]["quality"]==.30
import training_profile as p
base=p.preset();tuned,focus=b.experiment_profile(base,index,4)
assert tuned!=base and base==p.preset() and focus in ("economy","defense","war");p.validate(tuned)
# A passed experiment is recorded, never overwrites either active checkpoint.
with tempfile.TemporaryDirectory() as d:
    root=pathlib.Path(d);run=root/"runs"/"experiment";run.mkdir(parents=True)
    import struct,zlib
    payload=bytes(t.MODEL_SIZE-24);candidate=run/"neural-policy.bin"
    candidate.write_bytes(struct.pack(">4I",0x41594e34,t.MODEL_INPUTS,64,19)+payload+struct.pack(">Q",zlib.crc32(payload)))
    t.copy_model(source,root/"champion.bin");t.copy_model(source,root/"working-policy.bin");t.copy_model(source,run/"reference-policy.bin")
    state=dict(active=run.name,completed_cycles=3,ppo_games=24,ppo_samples=100,rejections=0,champion_sha256=original_hash)
    t.save_json(run/"config.json",dict(seed=321,games=8,champion_sha256=original_hash,experiment=True,experiment_focus="economy",benchmark_id=suite,benchmark_archive=[]))
    t.save_json(run/"neural-training-report.json",result(fixed(.4),fixed(.3)))
    t.finish_cycle(root,state,run)
    assert t.model_hash(root/"champion.bin")==t.model_hash(root/"working-policy.bin")==original_hash
    h=json.loads((root/"history.jsonl").read_text().splitlines()[-1])
    assert h["experiment"] and not h["promoted"] and h["candidate_passed"]
    assert t.benchmark_index(root,suite)["high_water"]["quality"]==.3
    assert (t.benchmark_dir(root,suite)/"models"/(t.model_hash(candidate)+".bin")).is_file()
    # Interrupted experimental weights are counted and archived in their run, but not resumed as main lineage.
    interrupted=root/"runs"/"interrupted";interrupted.mkdir()
    t.copy_model(candidate,interrupted/"progress-policy.bin")
    t.save_json(interrupted/"config.json",{"experiment":True})
    t.save_json(interrupted/"progress.json",{"ppo_games":4,"ppo_samples":20})
    state["active"]="interrupted";t.recover(root,state)
    assert t.model_hash(root/"working-policy.bin")==original_hash
print("FIXED BENCHMARK ANTI-RATCHET AND EXPERIMENT ISOLATION PASS")
# Two consecutive fixed-benchmark failures restore the archived overall leader, not the bad working weights.
with tempfile.TemporaryDirectory() as d:
    root=pathlib.Path(d)
    def synthetic(path,value):
        payload=bytes([value])*(t.MODEL_SIZE-24)
        path.write_bytes(struct.pack(">4I",0x41594e34,t.MODEL_INPUTS,64,19)+payload+struct.pack(">Q",zlib.crc32(payload)))
        return t.model_hash(path)
    champion_sha=synthetic(root/"champion.bin",0)
    t.copy_model(root/"champion.bin",root/"working-policy.bin")
    state=dict(active=None,completed_cycles=0,ppo_games=0,ppo_samples=0,rejections=0,champion_sha256=champion_sha)
    for i in (1,2):
        run=root/"runs"/str(i);run.mkdir(parents=True)
        candidate_sha=synthetic(run/"neural-policy.bin",i)
        t.copy_model(root/"champion.bin",run/"reference-policy.bin")
        t.save_json(run/"config.json",dict(seed=321,games=8,champion_sha256=champion_sha,benchmark_id=suite,benchmark_archive=[]))
        t.save_json(run/"neural-training-report.json",result(fixed(.1),fixed(.3)))
        state["active"]=run.name
        t.finish_cycle(root,state,run)
        assert t.model_hash(root/"champion.bin")==champion_sha
        assert t.model_hash(root/"working-policy.bin")== (candidate_sha if i==1 else champion_sha)
        assert t.benchmark_index(root,suite)["high_water"]["quality"]==.3
    assert state["rejections"]==state["degradation_streak"]==0
    assert json.loads((root/"history.jsonl").read_text().splitlines()[-1])["rollback_sha256"]==champion_sha
print("FIXED BENCHMARK ROLLBACK PASS")
