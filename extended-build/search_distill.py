"""Bounded self-generated MCTS labels, kept strictly separate from PPO.
Paired map seeds never cross the training/holdout boundary. Only successful
real-engine teacher matches can supply labels, and a separate direct duel
is required before committing a supervised update.
"""
import human_replay as supervised

TEACHER_GAMES=8
DUEL_GAMES=8
MAX_ROWS=128

def datasets(results):
    import numpy as np
    # Hold out the last two PAIRS (both colours), not random rows of a game.
    train=[[],[]];test=[[],[]]
    stats=dict(teacher_games=len(results),qualified_games=0,actual_wins=0,
               capped_wins=0,search_calls=0,changed_actions=0,search_errors=0,
               training_games=0,heldout_games=0,recorded_samples=0)
    if sorted(r["index"] for r in results)!=list(range(TEACHER_GAMES)):
        raise ValueError("Incomplete search teacher batch")
    for r in results:
        m=r["search_teacher"]; paths=r["search_paths"]
        stats["search_calls"]+=m["calls"];stats["changed_actions"]+=m["changed"];stats["search_errors"]+=m["errors"]
        counts=[m["family"],m["spatial"]]
        if any(type(n) is not int or n<0 for n in counts) or sum(counts)>MAX_ROWS:
            raise ValueError("Search label count out of range")
        good=m["qualified"] and not m["errors"] and (m["actual_win"] or m["margin"]>=.10)
        if not good and sum(counts):raise ValueError("Labels from unqualified search match")
        split=test if r["index"]//2>=TEACHER_GAMES//4 else train
        for k,path in enumerate(paths):
            if path.stat().st_size!=counts[k]*4*supervised.WIDTHS[k]:
                raise ValueError("Search label byte count mismatch")
            a=np.fromfile(path,dtype="<f4").reshape(-1,supervised.WIDTHS[k])
            if not supervised.valid_rows(a,k):raise ValueError("Invalid search label")
            if len(a):split[k].append(a)
        if good:
            stats["qualified_games"]+=1;stats["actual_wins"]+=int(m["actual_win"]);stats["capped_wins"]+=int(not m["actual_win"])
            if sum(counts):
                stats["heldout_games" if split is test else "training_games"]+=1
                stats["recorded_samples"]+=sum(counts)
    def join(parts):
        return [np.concatenate(a) if a else np.empty((0,supervised.WIDTHS[k]),dtype=np.float32) for k,a in enumerate(parts)]
    return join(train),join(test),stats


def duel_accept(results):
    if sorted(r["index"] for r in results)!=list(range(DUEL_GAMES)):
        raise ValueError("Incomplete search distillation duel")
    m=[r["metrics"] for r in results]
    wins=sum(r["wins"] for r in m);losses=sum(r["baselineWins"] for r in m)
    actual=sum(r["actualWins"] for r in m);finished=sum(r["actualGames"] for r in m)
    margin=sum(r["modelShare"]-r["baselineShare"] for r in m)/len(m)
    stops=sum(r["safety_stops"] for r in results)
    # A non-regression screen, NOT proof of statistically significant strength.
    return dict(wins=wins,losses=losses,actual_wins=actual,actual_finishes=finished,
                territory_margin=margin,safety_stops=stops,
                accepted=wins>=losses and actual*2>=finished and margin>=-.02 and stops==0)


def improve(optimizer,rollouts,results,seed,interrupt,approve):
    import numpy as np
    train,test,stats=datasets(results)
    stats.update(accepted=False,status="not_enough_heldout_examples",samples=0)
    if not stats["training_games"] or not stats["heldout_games"]:return stats
    return supervised.improve_samples(optimizer,rollouts,np.random.default_rng(seed),
                                      train,test,stats,interrupt,approve=approve)
