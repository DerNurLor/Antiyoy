"""Resource policies and batch boundaries, independent of the Java/PyTorch runtime."""

ROLLOUT_CHOICES=(4,8,16,24,32,48,64)

def worker_capacity(cores,available_mib,heap_mib,reserve_mib=1536,mode="balanced",cap=0):
    cpu=max(1,cores//2) if mode=="balanced" else max(1,cores)
    limit=cap or (6 if mode=="balanced" else 12)
    return max(1,min(16,limit,cpu,max(1,(available_mib-reserve_mib)//(heap_mib+320))))

def next_rollout(start,total,checkpoint,max_games):
    # Freeze actor for the whole packet. Only validation boundaries split it.
    if not 0<=start<total or checkpoint<=0 or max_games<=0:raise ValueError("Invalid rollout range")
    end=min(total,((start//checkpoint)+1)*checkpoint,start+max_games)
    return end-start

def opponent_slots(indices,pool_size):
    # Keep the original mixed-opponent schedule even when one packet spans
    # several 8-game blocks and multiple archived models.
    if pool_size<0:raise ValueError("Invalid opponent pool")
    return {i:(i//8)%(pool_size+1) for i in indices}

class MemoryGuard:
    """Hysteresis for admitting new matches, never kill running JVMs mid-game."""
    def __init__(self,workers,reserve):
        self.maximum=workers;self.limit=workers;self.reserve=reserve;self.last_raise=0.
    def update(self,available,now):
        low=max(512,self.reserve//2)
        if available<low:
            self.limit=1;self.last_raise=now
        elif available<self.reserve:
            self.limit=max(1,self.limit-1);self.last_raise=now
        elif available>self.reserve+512 and now-self.last_raise>=3:
            self.limit=min(self.maximum,self.limit+1);self.last_raise=now
        return self.limit
