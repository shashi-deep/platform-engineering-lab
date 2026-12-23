"""Run a workflow step the way GitHub does, with a hostile title, then lint both versions.

The shell only echoes text here. Needs bash, which GitHub runners use for `run` steps.
"""

import os
import shutil
import subprocess
from pathlib import Path

import lint

TITLE = 'fix typo"; echo "INJECTED: this ran as a command'
HEADER = (
    "on: pull_request\npermissions: {}\njobs:\n  title:\n    runs-on: ubuntu-24.04\n    steps:\n"
)
UNSAFE = HEADER + '      - run: echo "Title is ${{ github.event.pull_request.title }}"\n'
SAFE = (
    HEADER + '      - run: echo "Title is $TITLE"\n'
    "        env:\n          TITLE: ${{ github.event.pull_request.title }}\n"
)


def run_step(workflow: str) -> None:
    step = lint.to_python(lint.yaml.compose(workflow))["jobs"]["title"]["steps"][0]
    fill = "${{ github.event.pull_request.title }}"
    env = {name: value.replace(fill, TITLE) for name, value in step.get("env", {}).items()}
    script = step["run"].replace(fill, TITLE)  # GitHub fills in expressions before bash starts
    bash = shutil.which("bash") or "bash"
    result = subprocess.run([bash, "-c", script], env=os.environ | env, capture_output=True)
    print(f"  step    {step['run']}")
    for line in result.stdout.decode().splitlines():
        print(f"  output  {line}")


print(f"A pull request from outside the project has this title:\n  {TITLE}")
for name, workflow in (("unsafe", UNSAFE), ("fixed", SAFE)):
    print(f"\n=== {name} workflow")
    run_step(workflow)
    findings = lint.check_workflow(workflow)
    for item in findings:
        print(f"  lint    line {item.line}: {item.rule}: {item.message}")
    if not findings:
        print("  lint    no findings")

print("\n=== all fixtures")
lint.main([Path(os.path.relpath(Path(__file__).parent / "fixtures")).as_posix()])
