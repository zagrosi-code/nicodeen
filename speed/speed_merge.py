"""speed_merge.py LOGDIR: one file of each kind out of those that the processes wrote; Git's rows without what nobody reads."""
import glob, lzma, os, sys
log = sys.argv[1]
for kind in ("tests", "python"):
    parts = glob.glob(f"{log}/{kind}-*.jsonl")
    with open(f"{log}/{kind}.jsonl", "wb") as whole:
        for part in parts:
            with open(part, "rb") as source: whole.write(source.read())
            os.unlink(part)
if os.path.exists(f"{log}/git-all.jsonl"):
    with open(f"{log}/git-all.jsonl", "rb") as source, lzma.open(f"{log}/git.jsonl.xz", "wb", preset=1) as kept:
        for line in source:
            if b'"event":"start"' in line or b'"PYTEST_CURRENT_TEST"' in line or b'"event":"exit"' in line: kept.write(line)
    os.unlink(f"{log}/git-all.jsonl")
print({name: os.path.getsize(f"{log}/{name}") for name in sorted(os.listdir(log))[:40]})
