"""Offline browser MCTS parameter/attestation checks."""
import importlib.util
import json
from pathlib import Path
import tempfile
import sys
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
spec=importlib.util.spec_from_file_location('browser_search_control',HERE/'browser-control.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

ctrl=object.__new__(m.Controller)
for bad in (True,1,17,100000,-1,"48",None):
    try:ctrl.start({"search":bad})
    except ValueError:pass
    else:raise AssertionError("Invalid budget accepted")
for opts in ({"search":16,"fog":True},{"search":48,"rules":"extended"}):
    try:ctrl.start(opts)
    except ValueError:pass
    else:raise AssertionError("Unsupported rule set accepted")

class Live:
    def poll(self):return None
with tempfile.TemporaryDirectory() as td:
    ctrl.session=Path(td);ctrl.process=Live();ctrl.search_budget=48
    ctrl.model_hash="a"*64;ctrl.expected_policy_format="AYN5"
    ctrl.error=None;events=[]
    ctrl.stop_game=lambda:events.append("stop")
    ctrl.release_launch_pause=lambda:events.append("release")
    valid=dict(play_protocol=m.PLAY_PROTOCOL,loaded_model_sha256=ctrl.model_hash,model_verified=True,policy_format="AYN5",neural_bots=1,bots=1,
        policy_decisions=9,ai_decisions=7,spatial_decisions=2,executed_actions=5,end_turns=2,invalid_actions=0,
        search_budget=48,search_eligible=True,search_calls=2,search_nodes=64,search_simulations=70,
        search_opponent_nodes=10,search_reply_nodes=5,search_changed=1,search_fallbacks=1,search_errors=0,search_nanos=10000,search_max_depth=5)
    def write(v):(ctrl.session/"game.json").write_text(json.dumps(v))
    write(valid);assert ctrl.verified_game()==valid and not events
    for changes in (dict(search_budget=16),dict(search_budget=True),dict(search_nodes=100),dict(search_simulations=97),
                    dict(search_reply_nodes=65),dict(search_changed=2),dict(search_calls=8),dict(search_max_depth=6),
                    dict(search_eligible=1),dict(search_fallbacks=-1),dict(search_errors=2),dict(play_protocol=5)):
        events.clear();write(dict(valid,**changes));assert ctrl.verified_game() is None and events==["stop","release"],changes
    ctrl.search_budget=0
    off=dict(valid,search_budget=0);off.update({k:0 for k in off if k.startswith("search_") and k not in ("search_budget","search_eligible")})
    events.clear();write(off);assert ctrl.verified_game()==off
    write(dict(off,search_calls=1));assert ctrl.verified_game() is None
print("BROWSER SEARCH: VALIDATED BUDGET, RULE RESTRICTIONS, VERIFIED COUNTERS AND OFF MODE PASS")
