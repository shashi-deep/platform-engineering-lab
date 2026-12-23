"""Compare the manifests with objects recorded from a real API server, in two ways."""

import difflib
import os
from pathlib import Path

import drift
import yaml

HERE = Path(os.path.relpath(Path(__file__).parent))


def plain_diff(live: str) -> int:
    """Changed lines in a text diff of the same objects as sorted YAML."""
    sides = [drift.load_desired(HERE / "desired"), drift.load_live(HERE / "live" / live)]
    text = [yaml.safe_dump(side).splitlines() for side in sides]
    lines = list(difflib.unified_diff(*text, lineterm="", n=0))[2:]
    return sum(line[0] in "+-" for line in lines)


print("=== 1. Nobody has touched the cluster. A plain text diff:")
print(f"{plain_diff('clean.json')} changed lines")
print("\n=== 2. The same objects through the detector:")
drift.main([str(HERE / "desired"), str(HERE / "live" / "clean.json")])
print(f"\n=== 3. After some changes by hand. A plain text diff: {plain_diff('drifted.json')} lines")
print("The detector:")
drift.main([str(HERE / "desired"), str(HERE / "live" / "drifted.json")])
