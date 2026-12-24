"""ways.py CHECKOUT: ms to read all sources by each way of reading one, least of many rounds."""
import hashlib, io, os, stat, sys, time
root = os.path.abspath(sys.argv[1]); files = []
for folder, _, names in os.walk(os.path.join(root, "scripts/forge")):
    files += [os.path.join(folder, name) for name in names if name.endswith(".py")]
FLAGS = os.O_RDONLY | getattr(os, "O_BINARY", 0)
def buffered(fd):
    with os.fdopen(fd, "rb") as source:
        size = os.fstat(fd).st_size; data = source.read(size + 1); os.fstat(fd); return data
def raw(fd):
    with os.fdopen(fd, "rb", 0) as source:
        size = os.fstat(fd).st_size; data = b""
        while part := source.read(size + 1 - len(data)): data += part
        os.fstat(fd); return data
def fileio(fd):
    with io.FileIO(fd, "rb") as source:
        size = os.fstat(fd).st_size; data = b""
        while part := source.read(size + 1 - len(data)): data += part
        os.fstat(fd); return data
def direct(fd):
    try:
        size = os.fstat(fd).st_size; data = b""
        while part := os.read(fd, size + 1 - len(data)): data += part
        os.fstat(fd); return data
    finally: os.close(fd)
def nothing(fd): os.close(fd)
def twice(fd): os.fstat(fd); os.fstat(fd); os.close(fd)
def spend(way, times=25):
    rows = []
    for _ in range(times):
        kept = []; begun = time.perf_counter()
        for file in files: kept.append(way(os.open(file, FLAGS)))
        rows.append(1000 * (time.perf_counter() - begun))
    return sorted(rows)
want = [open(file, "rb").read() for file in files]
for way in (nothing, twice, buffered, raw, fileio, direct):
    rows = spend(way); same = way in (nothing, twice) or [way(os.open(file, FLAGS)) for file in files] == want
    print(f"  {way.__name__:10} {rows[len(rows) // 2]:7.2f} {rows[0]:7.2f}  {'same bytes' if same else 'OTHER BYTES'}")
begun = time.perf_counter(); [os.lstat(file) for file in files]; print(f"  lstat      {1000 * (time.perf_counter() - begun):7.2f}")
begun = time.perf_counter(); [os.path.join(root, "scripts/forge", os.path.basename(file)) for file in files]; print(f"  join       {1000 * (time.perf_counter() - begun):7.2f}")
