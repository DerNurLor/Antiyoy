import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import training_profile as p
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    for name in p.WEIGHTS:
        value=p.preset(name)
        assert not value["diplomacy"] and value["rules"]=="classic" and not value["fog"]
        p.save(root,value);assert p.load(root)==value
    for bad in (dict(value,maps=[]),dict(value,teacher_games=3),dict(value,rounds=0),dict(value,diplomacy=0),dict(value,reward=dict(value["reward"],farms=float("nan")))):
        try:p.save(root,bad)
        except ValueError:pass
        else:raise AssertionError("Accepted invalid profile")
    assert p.load(root)==value
print("TRAINING PROFILE TEST PASS")
