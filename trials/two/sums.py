"""sums.py A [B]: counts per part of saved runs, and what changed between two of them."""
import collections, json, sys
from pathlib import Path
here = Path(__file__).parent
runs = [json.loads((here / f"{name}.json").read_text()) for name in sys.argv[1:3]]
for name, run in zip(sys.argv[1:], runs):
    counts = collections.defaultdict(collections.Counter)
    for key, (said, _) in run.items(): counts[key.split("/")[0]][said] += 1
    print("==", name); [print("  ", part, dict(count.most_common())) for part, count in counts.items()]
if len(runs) == 2:
    moved = collections.defaultdict(list)
    for key, (said, why) in runs[1].items():
        if key in runs[0] and runs[0][key][0] != said: moved[key.split("/")[0], runs[0][key][0], said].append(key)
    for (part, one, two), keys in sorted(moved.items()): print(f"   {part}: {one} -> {two}: {len(keys)}, as {keys[0]}")
