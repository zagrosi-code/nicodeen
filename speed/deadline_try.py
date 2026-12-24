"""deadline_try.py: can a timer of Windows end what the main thread does, also inside `re`, and what does it cost?"""
import re, signal, subprocess, sys, threading, time, _thread
print(sys.version, sys.platform)
b = time.perf_counter(); import ctypes; from ctypes import wintypes; print(f"ctypes and wintypes loaded in {1000 * (time.perf_counter() - b):.1f} ms")
class Ended(Exception): pass
def expire(*_): raise Ended
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateTimerQueueTimer.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.ULONG]
kernel.CreateTimerQueueTimer.restype = wintypes.BOOL
kernel.DeleteTimerQueueTimer.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE]; kernel.DeleteTimerQueueTimer.restype = wintypes.BOOL
trip = ctypes.cast(ctypes.pythonapi.PyErr_SetInterruptEx, ctypes.c_void_p)
def native(seconds, work):
    previous = signal.signal(signal.SIGTERM, expire); timer = wintypes.HANDLE()
    try:
        if not kernel.CreateTimerQueueTimer(ctypes.byref(timer), None, trip, signal.SIGTERM, int(1000 * seconds), 0, 0x8): raise ctypes.WinError(ctypes.get_last_error())
        return work()
    finally:
        kernel.DeleteTimerQueueTimer(None, timer, wintypes.HANDLE(-1)); signal.signal(signal.SIGTERM, previous)
def by_thread(seconds, work):
    previous = signal.signal(signal.SIGTERM, expire); timer = threading.Timer(seconds, _thread.interrupt_main, (signal.SIGTERM,)); timer.daemon = True
    try: timer.start(); return work()
    finally: timer.cancel(); signal.signal(signal.SIGTERM, previous)
def endless():
    while True: pass
def pattern(n): return lambda: re.match(r"(a+)+$", "a" * n + "b")
def wait(): subprocess.run([sys.executable, "-c", "import time; time.sleep(3)"])
WORK = {"a loop": endless, "a pattern that would take hours": pattern(60), "time.sleep(3)": lambda: time.sleep(3), "a program of 3 s": wait}
b = time.perf_counter(); pattern(24)(); print(f"the pattern on 24 letters: {time.perf_counter() - b:.2f} s; each letter more doubles it")
for name, work in WORK.items():
    b = time.perf_counter()
    try: native(.5, work); said = "went on to its end"
    except Ended: said = "was ended"
    print(f"native timer of 0.5 s: {name} {said} after {time.perf_counter() - b:.2f} s", flush=True)
b = time.perf_counter()
try: by_thread(.5, pattern(27)); said = "went on to its end"
except Ended: said = "was ended"
print(f"timer in a Python thread of 0.5 s: the pattern on 27 letters {said} after {time.perf_counter() - b:.2f} s", flush=True)
b = time.perf_counter()
for _ in range(2000): native(120, lambda: None)
print(f"native: {(time.perf_counter() - b) / 2000 * 1e6:.0f} us for each deadline that isn't reached")
b = time.perf_counter()
for _ in range(500): by_thread(120, lambda: None)
print(f"thread: {(time.perf_counter() - b) / 500 * 1e6:.0f} us")
late = 0
for turn in range(3000):  # Ends as the work ends: nothing may arrive after it.
    try: native(.001, lambda: time.sleep(.001))
    except Ended: late += 1
print(f"{late} of 3000 ended at the edge, and nothing came later:", signal.getsignal(signal.SIGTERM) == signal.SIG_DFL)
time.sleep(.2)
print("done")
