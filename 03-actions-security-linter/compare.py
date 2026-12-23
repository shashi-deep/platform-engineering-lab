"""Run this linter, zizmor and actionlint over the same workflows and count agreement.

    python compare.py FOLDER

zizmor comes from the `compare` dependency group. actionlint must be on the PATH.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import lint

ZIZMOR_AUDITS = {
    "unpinned-uses": "unpinned-action",
    "excessive-permissions": "broad-permissions",
    "template-injection": "script-injection",
    "dangerous-triggers": "pull-request-target",
    "unsafe-checkout": "pull-request-target",
}
RULES = list(dict.fromkeys(ZIZMOR_AUDITS.values()))
Hits = set[tuple[str, str]]  # (rule, file)


def tool(name: str, *args: str) -> str:
    path = shutil.which(name) or sys.exit(f"{name} is not installed")
    return subprocess.run([path, *args], capture_output=True, text=True, encoding="utf-8").stdout


def ours(files: list[str]) -> dict[str, set[str]]:
    """Rules found per file. Leaves out YAML files that are not workflows."""
    found = {}
    for file in files:
        try:
            findings = lint.check_workflow(Path(file).read_text("utf-8"), file)
        except ValueError:
            continue
        found[file] = {item.rule for item in findings}
    return found


def zizmor(files: list[str]) -> Hits:
    hits = set()
    for item in json.loads(tool("zizmor", "--offline", "--format", "json", *files)):
        if item["ident"] in ZIZMOR_AUDITS:
            path = item["locations"][0]["symbolic"]["key"]["Local"]["verbatim_path"]
            hits.add((ZIZMOR_AUDITS[item["ident"]], path))
    return hits


def actionlint(files: list[str]) -> Hits:
    """actionlint covers one of the four rules: untrusted text in scripts."""
    report = json.loads(tool("actionlint", "-format", "{{json .}}", *files) or "[]")
    hits = [item for item in report if re.search("potentially untrusted", item["message"])]
    return {("script-injection", Path(item["filepath"]).as_posix()) for item in hits}


def main(folder: str) -> None:
    yaml_files = [path.as_posix() for path in lint.workflow_files([folder])]
    per_file = ours(yaml_files)
    files = list(per_file)
    found = {
        "this": {(rule, file) for file, rules in per_file.items() for rule in rules},
        "zizmor": zizmor(files),
        "actionlint": actionlint(files),
    }
    print(f"{len(files)} workflows, {len(yaml_files) - len(files)} other YAML files left out")
    print("files with at least one finding:\n")
    print(f"{'rule':<22}{'this':>6}{'zizmor':>8}{'actionlint':>12}{'this and zizmor':>17}")
    for rule in RULES:
        counts = {name: {f for r, f in hits if r == rule} for name, hits in found.items()}
        shared = len(counts["this"] & counts["zizmor"])
        print(
            f"{rule:<22}{len(counts['this']):>6}{len(counts['zizmor']):>8}"
            f"{len(counts['actionlint']) if rule == 'script-injection' else '-':>12}{shared:>17}"
        )
    print()
    for rule, file in sorted(found["this"] ^ found["zizmor"]):
        side = "this only" if (rule, file) in found["this"] else "zizmor only"
        print(f"{side:<12}{rule:<21}{file}")
    missed = {hit for hit in found["zizmor"] if hit[0] == "script-injection"} - found["actionlint"]
    for _, file in sorted(missed):
        print(f"{'zizmor, not actionlint':<33}{file}")


if __name__ == "__main__":
    main(sys.argv[1])
