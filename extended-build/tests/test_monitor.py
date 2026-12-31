"""Loopback HTTP regression, and optional real-engine two-cycle live observation."""
import argparse
import fcntl
import hashlib
import struct
import zlib
import importlib.util
import json
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import threading
import time
from urllib.request import urlopen, Request
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
spec = importlib.util.spec_from_file_location("monitor", HERE/"training-monitor.py")
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


def request(base, path="/api/status", headers=None):
    with urlopen(Request(base+path, headers=headers or {}), timeout=5) as response:
        assert response.headers["Cache-Control"] == "no-store"
        payload = response.read()
        return json.loads(payload) if path == "/api/status" else payload


def post(base, path, token, body=None):
    req=Request(base+"/api/play/"+path,data=json.dumps(body or {}).encode(),
                headers={"Content-Type":"application/json","X-Antiyoy-Token":token},method="POST")
    with urlopen(req, timeout=15) as response:
        return json.loads(response.read())


def write_json(path, data):
    path.write_text(json.dumps(data))


def unit():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = root/"runs"/"test"
        run.mkdir(parents=True)
        write_json(root/"state.json", {"active":"test","ppo_games":10,"ppo_samples":20})
        write_json(run/"config.json", {"games":8})
        write_json(run/"live.json", {"timestamp_ms":int(time.time()*1000),"cells":[[1,2,0,3,0]],"nations":[{"id":0}]})
        (root/"history.jsonl").write_text('{"event":"completed","run":"older"}\n{invalid}\n')
        with monitor.server(root, 0) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True);thread.start()
            base = f"http://127.0.0.1:{httpd.server_port}"
            assert b"Antiyoy" in request(base,"/")
            assert request(base)["running"] is False
            token=request(base)["play"]["control_token"]
            profile=request(base)["profile"]
            assert profile["rules"]=="classic" and not profile["diplomacy"] and not profile["fog"]
            profile["reward"]["defense"]=2.8;profile["events"]["farm_loss"]=.39
            req=Request(base+"/api/profile",data=json.dumps({"profile":profile}).encode(),headers={"Content-Type":"application/json","X-Antiyoy-Token":token},method="POST")
            with urlopen(req,timeout=5) as response:assert json.load(response)["ok"]
            assert request(base)["profile"]["reward"]["defense"]==2.8 and request(base)["profile"]["events"]["farm_loss"]==.39
            invalid=dict(profile,maps=[])
            req=Request(base+"/api/profile",data=json.dumps({"profile":invalid}).encode(),headers={"Content-Type":"application/json","X-Antiyoy-Token":token},method="POST")
            try:urlopen(req,timeout=5)
            except HTTPError as exc:assert exc.code==400
            else:raise AssertionError("Invalid profile accepted")

            try:post(base,"pause","invalid")
            except HTTPError as exc:assert exc.code==403
            else:raise AssertionError("Unprotected control")
            post(base,"pause",token)
            assert request(base)["play"]["paused"] and (root/".play-pause").exists()
            try:post(base,"resume",token)
            except HTTPError as exc:
                assert exc.code==400 and "state.json" in json.load(exc)["error"]
            else:raise AssertionError("Training resume without weights incorrectly reported success")
            assert not (root/".play-pause").exists()
            stopped=request(base)
            assert not stopped["play"]["requested"] and not stopped["trainer"]["running"] and not stopped["trainer"]["can_start"]
            for source in ("champion","current"):
                post(base,"start",token,{"model":source,"size":1,"bots":1})
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    missing=request(base)["play"]
                    if missing["error"]:break
                    time.sleep(.05)
                else:raise AssertionError("Missing selected model did not fail")
                assert "Автоматическая подмена отключена" in missing["error"] and not missing["playing"] and not missing["model_verified"]
                post(base,"close",token)
            (root/"working-policy.bin").write_bytes(b"corrupted")
            post(base,"start",token,{"model":"current","size":1,"bots":1})
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                rejected=request(base)["play"]
                if rejected["error"]:break
                time.sleep(.05)
            else:raise AssertionError("Corrupt selected model did not fail")
            assert "Incorrect AYN" in rejected["error"] and not rejected["playing"] and not rejected["model_verified"]
            post(base,"close",token)
            (root/"working-policy.bin").unlink()
            with (root/".lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
                d = request(base)
                assert d["running"] and d["live_fresh"] and d["live"]["cells"]==[[1,2,0,3,0]]
                assert len(d["history"])==1 and (root/".monitor-heartbeat").exists()
            # Stale and path traversal states never pretend to be live or expose arbitrary files.
            write_json(root/"state.json", {"active":"../secret"})
            assert request(base)["live"] is None
            try:
                request(base, headers={"Host":"attacker.example"})
            except HTTPError as exc:
                assert exc.code==403
            else:
                raise AssertionError("Rejected host unexpectedly succeeded")
            try:
                request(base, "/../../state.json")
            except HTTPError as exc:
                assert exc.code==404
            else:
                raise AssertionError("Unexpected local-file exposure")
            httpd.shutdown();thread.join()
    print("MONITOR HTTP AND FILE SAFETY PASS",flush=True)


def integration(root):
    root.mkdir(parents=True, exist_ok=True)
    historic=root/"runs"/"historical-fixture";historic.mkdir(parents=True,exist_ok=True)
    archived_hash=proof_fixture(historic/"neural-policy.bin",False)
    (root/"history.jsonl").write_text(json.dumps({"event":"completed","run":"historical-fixture","promoted":True,"candidate_sha256":archived_hash,"candidate_quality":.3,"candidate_vs_grandmaster":.2,"total_ppo_games":0,"time":"2026-01-01T00:00:00Z"})+"\n")
    with monitor.server(root, 0) as httpd:
        t=threading.Thread(target=httpd.serve_forever,daemon=True);t.start()
        base=f"http://127.0.0.1:{httpd.server_port}"
        process=subprocess.Popen([sys.executable,str(HERE/"train-forever.py"),"--data-dir",str(root),"--cycles","2",
            "--games","8","--teacher-games","4","--rounds","12","--validation","8","--test","8","--benchmark-games","8","--benchmark-rounds","12","--nice","0","--heap","2g"])
        seen=set();stages=set();max_decisions=0;last=0;played=False;seen_intel=False
        try:
            while process.poll() is None:
                d=request(base);v=d.get("live")
                if d.get("active_run"):seen.add(d["active_run"])
                if d.get("live_fresh") and v:
                    assert not v["diplomacy"] and not v["extended_economy"]
                    assert v["format"]==1 and v["round"]<=v["round_limit"] and v["match_index"]<=v["match_total"]
                    assert v["cells"] and all(len(c)==5 for c in v["cells"])
                    assert sum(n["land"] for n in v["nations"])<=len(v["cells"])
                    assert all("events" in n and "territory_loss" in n["events"] for n in v["nations"])
                    intel=v.get("intelligence")
                    if intel:
                        seen_intel=True
                        assert intel["inputs"]==896 and len(intel["fields"])==52 and len(intel["values"])==832
                        assert intel["values"][0:2]==[1,1]
                        for x in range(0,832,52):
                            if intel["values"][x]:assert intel["values"][x+1]==1
                    seen.add(d["active_run"]);stages.add(v["stage"]);max_decisions=max(max_decisions,v["decisions"])
                    last=max(last,v["timestamp_ms"])
                    if not played and intel and v["decisions"]>0:
                        played=True;token=d["play"]["control_token"];run=d["active_run"]
                        post(base,"start",token,{"model":"current","size":1,"bots":1})
                        deadline=time.monotonic()+120
                        while time.monotonic()<deadline:
                            paused=request(base);play=paused["play"]
                            if play.get("error"):raise AssertionError(play["error"])
                            if play["paused"] and play["frame"] and play.get("game"):break
                            time.sleep(.25)
                        else:raise AssertionError("Browser match did not start")
                        assert paused["active_run"]==run and paused["running"] and play["game"]["human"]==1 and play["game"]["bots"]==1
                        expected=hashlib.sha256((root/"runs"/run/"paused-policy.bin").read_bytes()).hexdigest()
                        assert play["model_verified"] and play["model_source"]==f"runs/{run}/paused-policy.bin"
                        assert play["game"]["loaded_model_sha256"]==play["model_sha256"]==expected
                        assert hashlib.sha256((root/"play-sessions"/play["session"]/"model.bin").read_bytes()).hexdigest()==expected
                        frame=request(base,"/api/play/frame")
                        assert frame.startswith(b"\xff\xd8") and len(frame)>1000
                        (HERE/"dist").mkdir(exist_ok=True)
                        (HERE/"dist"/"browser-game.jpg").write_bytes(frame)
                        # The exact training snapshot remains unchanged while playing another process.
                        frozen=paused["live"]["timestamp_ms"]
                        time.sleep(1.0)
                        check=request(base)
                        assert check["play"]["paused"] and check["live"]["timestamp_ms"]==frozen
                        post(base,"input",token,{"events":[[4,0,1,0],[6,0,0,0]]})
                        until=time.monotonic()+15
                        while time.monotonic()<until:
                            game=request(base)["play"].get("game") or {}
                            if game.get("events",0)>=2 and game.get("ai_decisions",0)>0:break
                            # If UI transition swallowed first space, try again when ready.
                            if game.get("events",0)>=2 and game.get("turn")==0:post(base,"input",token,{"events":[[6,0,0,0]]})
                            time.sleep(.5)
                        else:raise AssertionError("Neural opponent did not respond to a human turn: "+str(game))
                        assert game["policy_decisions"]==game["ai_decisions"]+game["spatial_decisions"]>0
                        assert game["loaded_model_sha256"]==expected and game["invalid_actions"]==0
                        print("BROWSER CURRENT CHECKPOINT PASS: exact paused SHA-256",expected,"policy decisions",game["policy_decisions"],flush=True)
                        profile=paused["profile"];profile["reward"]["defense"]=2.8;profile["events"]["farm_loss"]=.39;profile["name"]="custom"
                        req=Request(base+"/api/profile",data=json.dumps({"profile":profile}).encode(),headers={"Content-Type":"application/json","X-Antiyoy-Token":token},method="POST")
                        with urlopen(req,timeout=5) as response:assert json.load(response)["ok"]
                        post(base,"resume",token)
                        after=request(base)
                        assert after["running"] and after["trainer"]["running"] and not after["play"]["requested"] and after["active_run"]==run
                        print("TRAINING RESUME PASS",flush=True)

                time.sleep(.1)
            if process.returncode:
                raise AssertionError("Engine failed: "+str(process.returncode))
            final=request(base)
            s=final["state"]
            assert s["completed_cycles"]==2 and s["ppo_games"]==16 and s["ppo_samples"]>0
            actual_history=[h for h in final["history"] if h["run"]!="historical-fixture"]
            for i,h in enumerate(actual_history):
                report=json.loads((root/"runs"/h["run"]/"neural-training-report.json").read_text())
                assert report["format"]==6 and report["model_format"]==4 and report["inputs"]==896 and report["rules"]=="classic" and not report["diplomacy"] and report["teacher_games"]==4
                assert report["benchmark_id"]=="classic-v1-p8-r12" and report["fixed_candidate"]["matches"]==8 and report["fixed_reference"]["matches"]==8
                assert len(report["fixed_archive"])==(1 if i==0 else 0)
                if i==0:assert report["fixed_archive"][0]["sha256"]==archived_hash
                m=report["fixed_candidate"]
                assert 0<=m["baseline_survivors"]<=m["baseline_seats"] and 0<=m["model_survivors"]<=m["model_seats"]
                assert (m["model_survivor_mean_quality"] is None)==(m["model_survivors"]==0)
                assert h["benchmark_id"]==report["benchmark_id"] and "fixed_gate" in h and "fixed_floors" in h
                assert report["spatial_decisions"]>0 and report["executed_actions"]>0 and report["invalid_actions"]==0 and report["teacher_samples"]==0
                assert report["training_events"]["neutral_capture"]+report["training_events"]["enemy_capture"]>0
                assert (root/"runs"/h["run"]/"neural-policy.bin").read_bytes()[:4]==b"AYN4"
                for m in (report["heldout_trained"],report["head_to_head"]):
                    assert 0<=m["model_mean_farm_density"]<=1 and 0<=m["model_mean_fortified_border"]<=1 and m["model_farms_built_per_100_rounds"]>=0
            assert final["history"][-1]["profile"]["reward"]["defense"]==2.8 and final["history"][-1]["profile"]["events"]["farm_loss"]==.39
            assert played and seen_intel and len(seen)==2 and max_decisions>0 and last and len(actual_history)==2 and not final["running"], (played,seen_intel,sorted(seen),max_decisions,last,len(actual_history),final["running"])
            assert final["benchmark"]["id"]=="classic-v1-p8-r12" and set(final["benchmark"]["records"])=={"overall","economy","defense","war"}
            for rec in final["benchmark"]["records"].values():assert hashlib.sha256((root/"benchmarks"/final["benchmark"]["id"]/"models"/(rec["sha256"]+".bin")).read_bytes()).hexdigest()==rec["sha256"]
            print("FIXED BENCHMARK & HISTORICAL RETEST PASS",json.dumps({"suite":final["benchmark"]["id"],"records":list(final["benchmark"]["records"]),"high_water":final["benchmark"]["high_water"]}),flush=True)
            print("LIVE ENGINE MONITOR PASS:",json.dumps({"runs":len(seen),"stages":sorted(stages),"decisions_seen":max_decisions,"ppo_samples":s["ppo_samples"]}),flush=True)
            # Exercise the actual browser page when the CI runner has Chrome.
            browser=shutil.which("google-chrome") or shutil.which("chromium-browser") or shutil.which("chromium")
            if browser:
                from tempfile import TemporaryDirectory
                with TemporaryDirectory() as profile:
                    flags=[browser,"--headless","--no-sandbox","--disable-dev-shm-usage",
                           "--disable-gpu","--user-data-dir="+profile,"--virtual-time-budget=4000","--window-size=1440,1080"]
                    dom=subprocess.run(flags+["--dump-dom",base],check=True,capture_output=True,text=True,timeout=45).stdout
                    assert 'id="games">16</strong>' in dom and 'class="nation"' in dom, "Browser did not render real data"
                    dest=HERE/"dist";dest.mkdir(exist_ok=True)
                    subprocess.run(flags+["--screenshot="+str(dest/"monitor-screenshot.png"),base],check=True,capture_output=True,timeout=45)
                    print("MONITOR BROWSER RENDER PASS",flush=True)
            else:
                print("Browser renderer unavailable; API and engine verified",flush=True)

        finally:
            if process.poll() is None:
                process.terminate();process.wait(timeout=45)
            httpd.shutdown();t.join()

def proof_fixture(path, buy):
    # Synthetic AYN4 test actors (not shipping weights). Hold actor always selects END;
    # purchase actor prefers legal rank-1 recruit over END. All other weights are zero.
    inputs,hidden,actions=896,64,19
    bias=inputs*hidden+hidden+hidden*(actions+1)
    count=bias+(actions+1)+24*(64+60)+24+24
    coefficients=[0.0]*count
    coefficients[bias]=8.0
    if buy:coefficients[bias+1]=20.0
    payload=struct.pack(">"+str(count)+"f",*coefficients)
    path.write_bytes(struct.pack(">4I",0x41594e34,inputs,hidden,actions)+payload+struct.pack(">Q",zlib.crc32(payload)))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def behavioral_proof(root):
    root.mkdir(exist_ok=True,parents=True)
    expected={
        "champion":proof_fixture(root/"champion.bin",False),
        "current":proof_fixture(root/"working-policy.bin",True),
    }
    # Keep terrain/starting provinces identical in the two matches.
    original_randbelow=monitor.browser_control.secrets.randbelow
    monitor.browser_control.secrets.randbelow=lambda n:12344
    try:
        with monitor.server(root,0) as httpd:
            thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
            base=f"http://127.0.0.1:{httpd.server_port}"
            token=request(base)["play"]["control_token"]
            results={}
            try:
                for source in ("champion","current"):
                    post(base,"start",token,{"model":source,"size":1,"bots":1})
                    deadline=time.monotonic()+120
                    while time.monotonic()<deadline:
                        p=request(base)["play"]
                        if p["error"]:raise AssertionError(p["error"])
                        if p["frame"] and p["model_verified"]:break
                        time.sleep(.25)
                    else:raise AssertionError("Synthetic policy match failed to start")
                    assert p["model_sha256"]==p["game"]["loaded_model_sha256"]==expected[source]
                    assert p["model_source"]==("champion.bin" if source=="champion" else "working-policy.bin")
                    deadline=time.monotonic()+20
                    game=p["game"]
                    while time.monotonic()<deadline:
                        p=request(base)["play"]
                        if p["error"]:raise AssertionError(p["error"])
                        game=p["game"] or {}
                        if game.get("end_turns",0)>=1 and (source=="champion" or game.get("executed_actions",0)>0):break
                        if game.get("turn")==0:post(base,"input",token,{"events":[[6,0,0,0]]})
                        time.sleep(.5)
                    else:raise AssertionError("Synthetic model did not finish its turn: "+str(game))
                    assert game["seed"]==12345 and game["loaded_model_sha256"]==expected[source]
                    assert game["policy_decisions"]==game["ai_decisions"]+game["spatial_decisions"]>0
                    assert game["invalid_actions"]==0 and game["neural_bots"]==1
                    results[source]=game
                    post(base,"close",token)
                assert results["champion"]["tiles"]==results["current"]["tiles"]
                assert results["champion"]["executed_actions"]==0
                assert results["current"]["executed_actions"]>0
                # A browser session must cross the neutral faction ID without
                # losing a bot or accidentally assigning a model to neutral.
                post(base,"start",token,{"model":"champion","size":9,"bots":9})
                deadline=time.monotonic()+120
                while time.monotonic()<deadline:
                    p=request(base)["play"]
                    if p["error"]:raise AssertionError(p["error"])
                    if p["frame"] and p["model_verified"]:break
                    time.sleep(.25)
                else:raise AssertionError("Nine-opponent browser game failed to start")
                assert p["game"]["bots"]==p["game"]["neural_bots"]==9
                assert p["game"]["loaded_model_sha256"]==expected["champion"]
                deadline=time.monotonic()+120
                while time.monotonic()<deadline:
                    p=request(base)["play"]
                    if p["error"]:raise AssertionError(p["error"])
                    game=p["game"] or {}
                    if game.get("review_round",0)>=2 and game.get("turn")==0:break
                    if game.get("turn")==0 and game.get("human_actions",0)==0:
                        post(base,"input",token,{"events":[[6,0,0,0]]})
                    time.sleep(.5)
                else:raise AssertionError("Nine opponents did not complete their first round: "+str(game))
                assert game["invalid_actions"]==0 and game["neural_bots"]==9
                assert game["human_actions"]>=1 and game["end_turns"]>=1
                session=p["session"]
                post(base,"close",token)
                archive=json.loads(request(base,"/api/reviews"))
                assert any(x["id"]==session and x["visual"] for x in archive["items"]),archive
                from io import BytesIO
                import match_review
                with urlopen(base+"/api/reviews/"+session,timeout=10) as response:raw=response.read()
                details=match_review.validate(BytesIO(raw));assert details["rounds"]>=2
                # The actual visual journal must contain each of the ten turn endings,
                # skipping the reserved neutral faction. No artificial END counter.
                _,cells,slots=struct.unpack_from(">3i",raw);off=12+8*cells;ended=[]
                while off<len(raw):
                    actor,kind,_,_,_,changes,*_=match_review.FRAME.unpack_from(raw,off)
                    if kind==0:ended.append(actor)
                    off+=match_review.FRAME.size+8*changes
                assert ended[:10]==[0,1,2,3,4,5,6,8,9,10],ended
                print("BROWSER 9 OPPONENTS + NEUTRAL SLOT + HUMAN JOURNAL PASS",flush=True)

                # Real browser search on the same immutable AYN4 fixture.
                # It must expand a copied position and still execute only current
                # legal engine actions. Ordinary browser games above stay unchanged.
                post(base,"start",token,{"model":"current","size":1,"bots":1,"search":48})
                deadline=time.monotonic()+120
                while time.monotonic()<deadline:
                    p=request(base)["play"]
                    if p["error"]:raise AssertionError(p["error"])
                    if p["frame"] and p["model_verified"]:break
                    time.sleep(.25)
                else:raise AssertionError("MCTS browser match failed to start")
                assert p["game"]["search_budget"]==48 and p["game"]["search_eligible"]
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    p=request(base)["play"];game=p["game"] or {}
                    if p["error"]:raise AssertionError(p["error"])
                    if game.get("end_turns",0)>=1 and game.get("search_nodes",0)>1:break
                    if game.get("turn")==0:post(base,"input",token,{"events":[[6,0,0,0]]})
                    time.sleep(.5)
                else:raise AssertionError("Real browser MCTS did not complete search: "+str(game))
                assert game["loaded_model_sha256"]==expected["current"] and game["invalid_actions"]==0
                assert game["search_calls"]>0 and game["search_simulations"]>1 and game["search_opponent_nodes"]>0 and game["search_errors"]==0
                assert game["search_nodes"]<=game["search_calls"]*48 and game["search_max_depth"]<=5
                print("REAL BROWSER MCTS LEGAL MOVES, VERIFIED MODEL AND BOUNDED SEARCH PASS:",{k:game[k] for k in ("search_calls","search_nodes","search_opponent_nodes","search_reply_nodes","search_max_depth","search_changed")},flush=True)
                post(base,"close",token)

                print("BROWSER MODEL BEHAVIOR PROOF PASS:",json.dumps({k:{f:v[f] for f in ("loaded_model_sha256","seed","policy_decisions","executed_actions","end_turns")} for k,v in results.items()}),flush=True)
            finally:
                httpd.shutdown();thread.join()
    finally:
        monitor.browser_control.secrets.randbelow=original_randbelow


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--integration",type=Path);args=p.parse_args()
    unit()
    if args.integration:
        integration(args.integration)
        behavioral_proof(args.integration/"browser-model-proof")
