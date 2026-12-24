"""loader_parts.py CHECKOUT: the loader's time under the profiler and by the parts of it that can be left out, ms, median and least."""
import cProfile, importlib.util, io, os, pstats, re, stat, sys, time
root = os.path.abspath(sys.argv[1]); script = os.path.join(root, "scripts/zagrosi_skills.py")
spec = importlib.util.spec_from_file_location("entry_probe", script); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
from pathlib import Path
number = iter(range(10 ** 6))
def load():
    name = f"probe_{next(number)}"
    module.bootstrap(module.RUNTIME_MANIFEST, Path(script), name)
    sys.meta_path[:] = [finder for finder in sys.meta_path if type(finder).__name__ != "BoundModules"]; sys.modules.pop(name, None)
def show(name, work, times=21):
    rows = []
    for _ in range(times):
        begun = time.perf_counter(); work(); rows.append(1000 * (time.perf_counter() - begun))
    rows.sort(); print(f"  {name:52} {rows[len(rows) // 2]:7.2f} {rows[0]:7.2f}")
show("bootstrap as it is", load)
real = module._regular_bytes
def direct(descriptor, path):
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > module._SOURCE_LIMIT: raise ImportError(path)
        data = b""
        while part := os.read(descriptor, before.st_size + 1 - len(data)): data += part
        after = os.fstat(descriptor)
        def signature(item): return (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns)
        if len(data) != before.st_size or signature(before) != signature(after): raise ImportError(path)
        return data
    finally: os.close(descriptor)
module._regular_bytes = direct; show("with os.read", load); module._regular_bytes = real
unlinked = module._unlinked
module._unlinked = lambda *paths: [None] * len(paths); show("without lstat of files and folders", load); module._unlinked = unlinked
class Once:
    seen = {}
def once(*paths): return [Once.seen.setdefault(str(path), None) or Once.seen.__setitem__(str(path), unlinked(path)[0]) or Once.seen[str(path)] for path in paths]
sha = module.hashlib
class Fake:
    @staticmethod
    def sha256(data): return sha.sha256(data)
folders = sorted({name.rpartition("/")[0] for name in module.RUNTIME_MANIFEST}); print(len(folders), "folders,", len(Path(root, "scripts/forge/core").parents), "folders above each")
show("lstat of every folder's way, twice", lambda: [unlinked(Path(root, "scripts", folder), *Path(root, "scripts", folder).parents) for folder in folders for _ in (1, 2)])
show("lstat of every file, twice", lambda: [unlinked(os.path.join(root, "scripts", name)) for name in module.RUNTIME_MANIFEST for _ in (1, 2)])
out = io.StringIO(); profile = cProfile.Profile()
for _ in range(20): profile.enable(); load(); profile.disable()
pstats.Stats(profile, stream=out).sort_stats("tottime").print_stats(22); print("20 loads under the profiler"); print("\n".join(line[:150] for line in out.getvalue().splitlines() if line.strip()))
