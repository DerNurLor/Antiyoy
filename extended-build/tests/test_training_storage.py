"""Disk safety tests (no torch, game engine or GPU required)."""
import fcntl
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import training_storage as s
import model_format as m


def make(path,value=0):
    path.parent.mkdir(parents=True,exist_ok=True)
    payload=struct.pack('>f',value)*((m.MODEL_SIZE-24)//4)
    path.write_bytes(struct.pack('>4I',0x41594e34,m.INPUTS,64,m.ACTIONS)+payload+struct.pack('>Q',zlib.crc32(payload)))
    return m.details(path)['sha256']


def write(path,o):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(o))


def copy(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True);dst.write_bytes(src.read_bytes())


def main():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);suite='classic-v1-p8-r12';suite2='classic-v1-p16-r12'
        initial=root/'working-policy.bin';old=make(initial);champion=root/'champion.bin';copy(initial,champion)
        dest=root/'runs'/'initial'/'start-policy.bin';s.snapshot(root,initial,dest)
        obj=root/'objects'/'models'/(old+'.bin');assert s.inode(dest)==s.inode(obj) and s.inode(initial)!=s.inode(obj)
        make(initial,1);assert s.raw_hash(dest)==old # mutable source is independent
        rows=[]
        def fixture(name,value,promoted=False,valid_archive=True):
            run=root/'runs'/name;candidate=run/'neural-policy.bin';sha=make(candidate,value)
            copy(champion,run/'start-policy.bin');copy(champion,run/'reference-policy.bin');copy(candidate,run/'progress-policy.bin')
            for n in ('selected-optimizer.pt','progress-optimizer.pt','start-optimizer.pt'):(run/n).write_bytes(bytes([value])*1024*1024)
            for i in range(3):
                for n in ('start-ayn4.bin','reference-ayn4.bin','initial-ayn4.bin'):copy(champion,run/'workers'/str(i)/n)
                (run/'workers'/str(i)/'engine.log').write_text('keep log')
                (run/'workers'/str(i)/'1-family.bin').write_bytes(b'tmp')
            copy(candidate,run/'checkpoints'/'at-8.bin');(run/'checkpoints'/'at-8.pt').write_bytes(b'temp')
            ss=make(run/'checkpoints'/'at-4.bin',value+10);(run/'checkpoints'/'at-4.pt').write_bytes(b'temp')
            write(run/'neural-training-report.json',dict(benchmark_id=suite,league_shortlist=[dict(sha256=ss,ppo_games=4)]))
            if valid_archive:
                for name2 in (suite,suite2):copy(run/'checkpoints'/'at-4.bin',root/'benchmarks'/name2/'models'/(ss+'.bin'))
            copy(candidate,root/'benchmarks'/suite/'models'/(sha+'.bin'))
            rows.append(dict(event='completed',run=name,candidate_sha256=sha,promoted=promoted))
            return run,sha,ss
        a,ash,short=fixture('old',1,True);b,bsh,_=fixture('other',2);c,csh,_=fixture('recent',3);bad,_,_=fixture('missing-archive',4,False,False);active,_,_=fixture('active',5)
        recovered=root/'runs'/'recovered';sha=make(recovered/'progress-policy.bin',6);(recovered/'progress-optimizer.pt').write_bytes(b'Adam')
        copy(champion,recovered/'workers'/'0'/'start-ayn4.bin');rows.append(dict(event='recovered',run='recovered',restored_weights=True,progress=dict(model_sha256=sha)))
        (root/'history.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
        write(root/'leagues'/suite2/'index.json',dict(branches=dict(defense=dict(head=dict(path='runs/other/neural-policy.bin',optimizer='runs/other/selected-optimizer.pt',sha256=bsh),best=dict(path='runs/recovered/progress-policy.bin',optimizer='runs/recovered/progress-optimizer.pt',sha256=sha))),ratings={}))
        state=dict(active='active');write(root/'state.json',state)
        result=s.compact(root,state,s.settings(root,1e-8,0));assert result['over_limit'] and result['reclaimed_bytes']>0 and result['removed_files']>0
        for run in (a,b,c,bad):
            assert not (run/'workers'/'0'/'start-ayn4.bin').exists() and (run/'workers'/'0'/'engine.log').exists()
            assert (run/'neural-policy.bin').is_file() and not (run/'start-optimizer.pt').exists()
        assert (active/'workers'/'0'/'start-ayn4.bin').is_file() and (active/'progress-policy.bin').is_file()
        assert (a/'selected-optimizer.pt').is_file() and (b/'selected-optimizer.pt').is_file() and not (c/'selected-optimizer.pt').exists()
        assert (recovered/'progress-policy.bin').is_file() and (recovered/'progress-optimizer.pt').is_file()
        assert not (a/'checkpoints'/'at-4.bin').exists() and not (a/'checkpoints'/'at-4.pt').exists()
        assert (bad/'checkpoints'/'at-4.bin').is_file() # missing archived shortlist: do not prune
        assert s.raw_hash(a/'neural-policy.bin')==ash and s.raw_hash(b/'neural-policy.bin')==bsh and s.raw_hash(c/'neural-policy.bin')==csh
        arc=root/'benchmarks'/suite/'models'/(short+'.bin');arc2=root/'benchmarks'/suite2/'models'/(short+'.bin')
        assert s.inode(arc)==s.inode(arc2) and s.raw_hash(arc)==short
        assert s.inode(a/'neural-policy.bin')==s.inode(root/'benchmarks'/suite/'models'/(ash+'.bin'))
        assert (root/'history.jsonl').read_text().count('\n')==len(rows)
        again=s.compact(root,state,s.settings(root,0,0));assert again['removed_files']==0 and again['linked_files']==0 and not again['over_limit']
        # A corrupt/missing branch reference fails closed; active/uncommitted runs remain untouched.
        write(root/'leagues'/suite/'index.json',{'branches':{'war':{'head':{'path':'runs/missing/neural-policy.bin','sha256':ash}}}})
        copy(champion,a/'workers'/'0'/'start-ayn4.bin')
        try:s.compact(root,state,s.settings(root,0,0))
        except ValueError:pass
        else:raise AssertionError('Malformed index should prevent cleanup')
        assert (a/'workers'/'0'/'start-ayn4.bin').exists()
        (root/'leagues'/suite/'index.json').unlink()
        # Offline compaction refuses an in-use trainer lock. Report needs no lock.
        trainer=Path(__file__).resolve().parents[1]/'train-forever.py'
        cmd=[sys.executable,str(trainer),'--data-dir',str(root)]
        with (root/'.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            proc=subprocess.run(cmd+['--storage-cleanup'],capture_output=True,text=True)
            assert proc.returncode!=0 and 'Stop training' in proc.stderr
            proc=subprocess.run(cmd+['--storage-report'],capture_output=True,text=True,check=True)
            assert json.loads(proc.stdout)['allocated_bytes']>0
        # A quota does not remove any protected model or overwrite champion.
        assert s.raw_hash(champion)==old
        print('STORAGE SHA ALIASES, LIVE/RECOVERY SAFETY, ALL LEAGUE SUITES, QUOTA, LOCK, IDEMPOTENCE PASS',flush=True)

if __name__=='__main__':main()
