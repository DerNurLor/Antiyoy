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
    state['active']='test';t.save_json(run/'config.json',dict(seed=321,games=8,champion_sha256=original_hash))
    t.copy_model(source,run/'neural-policy.bin')
    t.save_json(run/'neural-training-report.json',dict(report,head_to_head=metric(2,6,.35,.65)))
    t.finish_cycle(root,state,run);assert state['completed_cycles']==1 and state['rejections']==1 and state['ppo_games']==12
    assert t.model_hash(root/'champion.bin')==original_hash
print('CONTINUOUS RECOVERY AND PROMOTION TEST PASS')
