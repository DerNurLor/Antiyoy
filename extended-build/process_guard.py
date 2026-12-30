"""Hold the trainer's flock until its child group is reaped, even if trainer dies."""
import os,signal,subprocess,sys,time


def group_has_live_members(group):
    # The guard is intentionally excluded. Zombies cannot execute or hold locks.
    for name in os.listdir("/proc"):
        if not name.isdecimal() or int(name)==os.getpid():continue
        try:
            with open("/proc/"+name+"/stat") as f:fields=f.read().rsplit(")",1)[1].split()
            if int(fields[2])==group and fields[0]!="Z":return True
        except (OSError,ValueError,IndexError):pass
    return False


def main():
    owner=int(sys.argv[1]);command=sys.argv[2:]
    # Never signal a caller's process group if invoked without start_new_session.
    group=os.getpgrp()
    if group!=os.getpid() or os.getppid()!=owner:return 130
    stop=False
    def request(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGINT,request);signal.signal(signal.SIGTERM,request)
    child=subprocess.Popen(command)
    while child.poll() is None and not stop and os.getppid()==owner:time.sleep(.2)
    code=child.poll()
    normal=code is not None and not stop and os.getppid()==owner
    # A launcher can exit while its JVM/worker is still alive. Do not release
    # the inherited flock just because the direct child has been reaped.
    if normal and not group_has_live_members(group):return code
    result=code if normal else 130
    for sig,timeout in ((signal.SIGINT,15),(signal.SIGTERM,5)):
        # Always signal again when cleaning up an exited launcher. In other
        # cases a group interrupt may already have reached its descendants.
        if sig!=signal.SIGINT or normal or not stop:os.killpg(group,sig)
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            child.poll()
            if not group_has_live_members(group):return result
            time.sleep(.2)
    os.killpg(group,signal.SIGKILL)
    return 130

if __name__=="__main__":sys.exit(main())
