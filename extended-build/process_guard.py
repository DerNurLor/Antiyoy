"""Hold the trainer's flock until its child group is reaped, even if trainer dies."""
import os,signal,subprocess,sys,time

def main():
    owner=int(sys.argv[1]);command=sys.argv[2:]
    if os.getppid()!=owner:return 130
    stop=False
    def request(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGINT,request);signal.signal(signal.SIGTERM,request)
    child=subprocess.Popen(command)
    while child.poll() is None and not stop and os.getppid()==owner:time.sleep(.2)
    if child.poll() is not None and not stop and os.getppid()==owner:return child.returncode
    # This process is the dedicated group leader; its installed handlers keep
    # the inherited lock alive while descendants receive the same signal.
    for sig,timeout in ((signal.SIGINT,15),(signal.SIGTERM,5)):
        # On normal group interrupt, descendants already received SIGINT.
        if sig!=signal.SIGINT or not stop:os.killpg(os.getpgrp(),sig)
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            child.poll()
            # Check for other processes including stopped JVMs, not just shell.
            others=False
            for name in os.listdir("/proc"):
                if not name.isdecimal() or int(name)==os.getpid():continue
                try:
                    with open("/proc/"+name+"/stat") as f:fields=f.read().rsplit(")",1)[1].split()
                    if int(fields[2])==os.getpgrp() and fields[0]!="Z":others=True;break
                except (OSError,ValueError,IndexError):pass
            if not others:return 130
            time.sleep(.2)
    os.killpg(os.getpgrp(),signal.SIGKILL)
    return 130

if __name__=="__main__":sys.exit(main())
