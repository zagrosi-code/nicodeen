"""pytest plugin: one row for each test with its time, processor time, sleeps and the programs it starts itself."""
import sys, time
import pytest, speed_probe
rows = {}
def pytest_configure(config):
    sys.addaudithook(speed_probe.hook)
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item):
    speed_probe.started.clear(); speed_probe.slept[:] = [0.0, 0]
    own, kids = speed_probe.usage(); begun = time.perf_counter()
    yield
    own2, kids2 = speed_probe.usage()
    phases = rows.pop(item.nodeid, {})
    speed_probe.write("tests", {"test": item.nodeid, "wall": round(time.perf_counter() - begun, 4), "own": round(own2 - own, 4), "kids": round(kids2 - kids, 4),
                                "slept": round(speed_probe.slept[0], 3), "sleeps": speed_probe.slept[1], "started": dict(speed_probe.started), **phases})
def pytest_runtest_logreport(report):
    rows.setdefault(report.nodeid, {})[report.when] = round(report.duration, 4)
