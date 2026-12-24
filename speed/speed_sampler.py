"""pytest plugin: every 5 ms, note where each worker's main thread is, whether it computes or waits. One file for each worker: seconds by
test module and stack of product and test functions, and the function in which it stands, whose ever it is."""
import collections, json, os, sys, threading, time
stacks, over, now = collections.Counter(), threading.Event(), ["?"]
names = {}
def short(code):
    if code not in names:
        path = code.co_filename.replace("\\", "/"); names[code] = None
        for mark in ("/scripts/", "/tests/"):
            if mark in path: names[code] = path.rpartition(mark)[2] + ":" + code.co_qualname
    return names[code]
def watch(main):
    last = time.perf_counter()
    while not over.wait(.005):
        frame = sys._current_frames().get(main); time_now = time.perf_counter(); spent, last = time_now - last, time_now
        if frame is None: continue
        code, stack = frame.f_code, []
        file = code.co_filename.replace("\\", "/").rpartition("/")[2]
        while frame:
            if (name := short(frame.f_code)) and (not stack or stack[-1] != name): stack.append(name)
            frame = frame.f_back
        stacks["\n".join([now[0], *stack[14::-1], f"| {file}:{code.co_qualname}"])] += spent
def pytest_runtest_logstart(nodeid, location):
    now[0] = nodeid.partition("::")[0]
def pytest_configure(config):
    if hasattr(config, "workerinput") or not config.getoption("numprocesses", None):
        threading.Thread(target=watch, args=(threading.get_ident(),), daemon=True, name="sampler").start()
def pytest_unconfigure(config):
    over.set()
    if stacks:
        with open(f"{os.environ['SPEED_LOG']}/samples-{os.getpid()}.json", "w") as f: json.dump(stacks, f)
