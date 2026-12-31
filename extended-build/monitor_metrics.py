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
        elif stage==11:self.counts['search_teacher_games']+=1
        elif stage==12:self.counts['search_duel_games']+=1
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
            eval_completed=self.counts['evaluation_games'],search_teacher_games=self.counts['search_teacher_games'],search_duel_games=self.counts['search_duel_games'])


def system_memory():
    try:
        m={line.split(':')[0]:int(line.split()[1])//1024 for line in Path('/proc/meminfo').read_text().splitlines() if len(line.split())>=2}
        return dict(ram_total_mib=m['MemTotal'],ram_available_mib=m['MemAvailable'],swap_total_mib=m['SwapTotal'],swap_used_mib=m['SwapTotal']-m['SwapFree'])
    except (OSError,ValueError,KeyError):return {}

class CPUUsage:
    """Linux jiffy deltas (not load average), with PID start-time protection."""
    def __init__(self,stat=Path('/proc/stat'),proc=Path('/proc')):
        self.stat=stat;self.proc=proc;self.previous={};self.processes={};self.last_sample=None

    @staticmethod
    def totals(line):
        values=list(map(int,line.split()[1:9]))
        return sum(values),values[3]+values[4]

    def process_ticks(self,pid):
        try:
            # comm can contain spaces and parentheses. The final ')' closes it.
            fields=(self.proc/str(pid)/'stat').read_text().rsplit(')',1)[1].split()
            return int(fields[19]),int(fields[11])+int(fields[12])
        except (OSError,ValueError,IndexError):return None

    def sample(self,trainer=None,workers=()):
        try:
            current={line.split()[0]:self.totals(line) for line in self.stat.read_text().splitlines()
                     if line.startswith('cpu ') or (line.startswith('cpu') and line.split()[0][3:].isdigit())}
            if 'cpu' not in current:raise ValueError('Missing aggregate CPU counter')
        except (OSError,ValueError,IndexError):return {}
        old=self.previous;self.previous=current
        now_time=time.monotonic();interval=round(1000*(now_time-self.last_sample)) if self.last_sample is not None else None;self.last_sample=now_time
        cpus=sorted((k for k in current if k!='cpu'),key=lambda k:int(k[3:]))
        def load(key):
            if key not in old:return None
            total,idle=current[key];dt=total-old[key][0]
            return round(max(0.,min(100.,100*(1-(idle-old[key][1])/dt))),1) if dt>0 else None
        dt=current['cpu'][0]-old.get('cpu',current['cpu'])[0]
        workers=tuple(workers)
        ids=set(workers)
        if trainer is not None:ids.add(trainer)
        now={pid:self.process_ticks(pid) for pid in ids}
        previous=self.processes;self.processes=now
        def used(pid):
            a=previous.get(pid);b=now.get(pid)
            return max(0,b[1]-a[1]) if dt>0 and a and b and a[0]==b[0] else None
        def percent(ticks):
            return round(max(0.,min(100.,100*ticks/dt)),1) if dt>0 and ticks is not None else None
        ticks={pid:used(pid) for pid in ids}
        # Only report observed process intervals. New/retired PIDs can make one
        # sample partial; never calculate from a recycled PID's lifetime total.
        engine=sum(ticks[pid] or 0 for pid in workers) if dt>0 else None
        python=ticks.get(trainer)
        training=(engine or 0)+(python or 0) if dt>0 and python is not None else None
        return dict(cpu_percent=load('cpu'),cpu_threads=[dict(id=int(k[3:]),percent=load(k)) for k in cpus],
                    cpu_logical=len(cpus),cpu_interval_ms=interval,cpu_trainer_percent=percent(python),cpu_engine_percent=percent(engine),
                    cpu_training_percent=percent(training),cpu_training_cores=round(training*len(cpus)/dt,2) if training is not None and dt>0 else None,
                    cpu_processes={str(pid):round(100*tick*len(cpus)/dt,1) for pid,tick in ticks.items() if tick is not None and dt>0},
                    cpu_sample_partial=bool(dt>0 and (any(tick is None for tick in ticks.values()) or set(previous)!=ids)))

    def read(self):
        return self.sample().get('cpu_percent')
