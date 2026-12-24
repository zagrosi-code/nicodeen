"""Log what each Python process of a test run costs: its test, arguments, processor time, sleeps and the programs it starts."""
import atexit, json, os, sys, time
LOG = os.environ.get("SPEED_LOG") or "/private/tmp/claude-501/s/713195663019/scratchpad/speed/log"
slept = [0.0, 0]; started = {}
_sleep = time.sleep
def sleep(seconds):
    slept[0] += seconds; slept[1] += 1
    return _sleep(seconds)
time.sleep = sleep
begun = time.perf_counter()
def write(kind, row):
    try:
        fd = os.open(f"{LOG}/{kind}-{os.getpid()}.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        os.write(fd, (json.dumps(row) + "\n").encode()); os.close(fd)
    except OSError:
        pass
def usage():
    try: import resource
    except ImportError: return time.process_time(), 0.0  # Windows counts no children.
    own, kids = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime, kids.ru_utime + kids.ru_stime
def hook(event, args):
    if event == "subprocess.Popen":
        program = args[0] if isinstance(args[0], str) else None
        given = args[1]
        first = os.path.basename(str(program or (given if isinstance(given, str) else given[0] if given else "?")))
        started[first] = started.get(first, 0) + 1
def child():
    test = os.environ.get("PYTEST_CURRENT_TEST")
    if not test or os.environ.get("PYTEST_XDIST_WORKER_COUNT") and "-c" in sys.argv[:1]:
        return
    sys.addaudithook(hook)
    @atexit.register
    def end():
        own, kids = usage()
        write("python", {"test": test.rsplit(" (", 1)[0], "when": test.rsplit(" (", 1)[-1][:-1], "argv": [str(a)[-90:] for a in sys.argv[:4]], "own": round(own, 4), "kids": round(kids, 4),
                         "wall": round(time.perf_counter() - begun, 4), "slept": round(slept[0], 3), "sleeps": slept[1], "started": started, "modules": len(sys.modules)})
child()
