"""Show what a plan summary hides, then what the gate says about the same plan."""

import datetime
import json
from collections import Counter
from pathlib import Path

import gate

HERE = Path(__file__).parent
TODAY = datetime.date(2026, 12, 23)  # fixed so that the exception stays valid in this demo


def summary(path: Path) -> str:
    changes = json.loads(path.read_text("utf-8"))["resource_changes"]
    counts = Counter(action for item in changes for action in item["change"]["actions"])
    return (
        f"Plan: {counts['create']} to add, {counts['update']} to change, "
        f"{counts['delete']} to destroy."
    )


def show(title: str, *args: str) -> None:
    print(f"\n=== {title}")
    print(f"exit code {gate.main(list(args), today=TODAY)}")


risky, safe = HERE / "plans" / "risky.json", HERE / "plans" / "safe.json"
print("=== 1. The summary line at the end of the risky plan")
print(summary(risky))
show("2. The same plan through the gate", str(risky))
exceptions = ["--exceptions", str(HERE / "exceptions.toml")]
show("3. With one reviewed exception, for port 443 only", str(risky), *exceptions)
show("4. A safe plan: a rename, a tag, and a deleted function", str(safe))
