"""pytest plugin: every 2 ms of processor time, note where each worker is. One file of counts for each worker: whole stacks of product and test functions."""
import collections, json, os, signal
stacks, alone, taken = collections.Counter(), collections.Counter(), [0]
def short(code):
    path = code.co_filename.replace("\\", "/")
    for mark in ("/scripts/", "/tests/"):
        if mark in path: return path.rpartition(mark)[2] + ":" + code.co_qualname
    return None
def sample(_signum, frame):
    taken[0] += 1; stack = []; code = frame.f_code
    alone[f"{code.co_filename.rpartition('/')[2]}:{code.co_qualname}"] += 1
    while frame:
        if (name := short(frame.f_code)) and (not stack or stack[-1] != name): stack.append(name)
        frame = frame.f_back
    stacks["\n".join(stack[::-1])] += 1
def pytest_configure(config):
    if hasattr(config, "workerinput") or not config.getoption("numprocesses", None):
        signal.signal(signal.SIGPROF, sample); signal.setitimer(signal.ITIMER_PROF, .002, .002)
def pytest_unconfigure(config):
    signal.setitimer(signal.ITIMER_PROF, 0)
    if taken[0]:
        with open(f"{os.environ['SPEED_LOG']}/samples-{os.getpid()}.json", "w") as f: json.dump({"taken": taken[0], "stacks": stacks, "alone": alone}, f)
