"""Monotonic training counters; no sampling or game logic lives here."""
from collections import Counter, deque
from pathlib import Path
import time

class CycleMetrics:
    def __init__(self, clock=time.monotonic):
        self.clock=clock; self.started=clock(); self.since=self.started
        self.phase='startup'; self.durations=Counter(); self.counts=Counter()
        self.recent=deque([(0.,0,0)])

    def switch(self,phase):
        if phase==self.phase:return
        now=self.clock();self.durations[self.phase]+=max(0.,now-self.since)
        self.phase=phase;self.since=now

    def result(self,stage,samples=0):
        if stage==0:self.counts['warmup_games']+=1
        elif stage==1:self.counts['ppo_games']+=1
        else:self.counts['evaluation_games']+=1
        if stage<2:self.counts['collected_samples']+=samples

    def snapshot(self):
        now=self.clock();times=dict(self.durations)
        times[self.phase]=times.get(self.phase,0)+max(0.,now-self.since)
        elapsed=sum(v for k,v in times.items() if k!='paused')
        rollout=times.get('rollout',0.);games=self.counts['ppo_games']+self.counts['warmup_games'];samples=self.counts['collected_samples']
        if rollout>self.recent[-1][0]:self.recent.append((rollout,games,samples))
        while len(self.recent)>1 and self.recent[1][0]<=rollout-60:self.recent.popleft()
        t,g,s=self.recent[0];delta=rollout-t
        def rate(n,d,f=1):return round(n*f/d,1) if d>=5 else None
        return dict(active_seconds=round(elapsed,2),phase_seconds=round(max(0.,now-self.since),2),
            phase_durations={k:round(v,2) for k,v in times.items()},collected_ppo_games=self.counts['ppo_games'],
            collected_warmup_games=self.counts['warmup_games'],collected_samples=samples,
            collected_games_per_hour=rate(games,rollout,3600),recent_rollout_games_per_hour=rate(games-g,delta,3600),
            recent_rollout_samples_per_second=rate(samples-s,delta),rollout_window_seconds=round(delta,1),
            effective_games_per_hour=rate(self.counts['ppo_games'],elapsed,3600),
            eval_completed=self.counts['evaluation_games'])


def system_memory():
    try:
        m={line.split(':')[0]:int(line.split()[1])//1024 for line in Path('/proc/meminfo').read_text().splitlines() if len(line.split())>=2}
        return dict(ram_total_mib=m['MemTotal'],ram_available_mib=m['MemAvailable'],swap_total_mib=m['SwapTotal'],swap_used_mib=m['SwapTotal']-m['SwapFree'])
    except (OSError,ValueError,KeyError):return {}

class CPUUsage:
    def __init__(self):self.previous=None
    def read(self):
        try:
            vals=list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
            total=sum(vals);idle=vals[3]+vals[4];old=self.previous;self.previous=(total,idle)
            if old and total>old[0]:return round(max(0.,min(100.,100*(1-(idle-old[1])/(total-old[0])))),1)
        except (OSError,ValueError,IndexError):pass
        return None
