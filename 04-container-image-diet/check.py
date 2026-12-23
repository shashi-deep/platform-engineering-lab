"""Build the images, measure them, and run each one normally and locked down. Needs Docker and syft.

python check.py            prints two tables and writes results.json
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
SLIM = "python:3.13-slim-trixie@sha256:" + (
    "608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534"
)
IMAGES = {
    "naive": ["--file", "Dockerfile.naive"],
    "naive-on-slim": ["--file", "Dockerfile.naive", "--build-arg", f"BASE={SLIM}"],
    "lean": ["--file", "Dockerfile"],
}
LOCKED = ["--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]


def run(*command: str) -> str:
    result = subprocess.run(command, cwd=HERE, capture_output=True, text=True, check=False)
    if result.returncode:
        raise SystemExit(f"{' '.join(command)}\n{result.stdout}{result.stderr}")
    return result.stdout.strip()


def measure(image: str) -> dict:
    report = json.loads(run("syft", "scan", f"docker:{image}", "--output", "json", "--quiet"))
    types = Counter(package["type"] for package in report["artifacts"])
    return {
        "megabytes": round(report["source"]["metadata"]["imageSize"] / 1e6, 1),
        "packages": sum(types.values()),
        "package_types": dict(types.most_common()),
    }


def call(port: str, path: str, body: bytes | None = None) -> dict:
    url = f"http://127.0.0.1:{port}{path}"
    with urllib.request.urlopen(url, data=body, timeout=5) as response:
        return json.load(response)


def try_out(image: str, options: list[str]) -> dict:
    """Start a container, use the service, and ask it what it could do if it were taken over."""
    name = run("docker", "run", "--detach", "--publish", "127.0.0.1::8080", *options, image)
    try:
        for _ in range(50):
            state = run("docker", "inspect", "--format", "{{.State.Running}}", name)
            if state == "false":
                logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
                return {"works": False, "error": logs.stderr.strip().splitlines()[-1]}
            try:
                port = run("docker", "port", name, "8080").rpartition(":")[2]
                call(port, "/healthz")
                break
            except (OSError, urllib.error.URLError):
                time.sleep(0.2)
        words = call(port, "/words", b"one two three")
        return {"works": words == {"words": 3}, **call(port, "/runtime")}
    finally:
        run("docker", "rm", "--force", name)


def main() -> int:
    results = {}
    for name, options in IMAGES.items():
        run("docker", "build", "--quiet", "--tag", f"diet:{name}", *options, ".")
        results[name] = {
            **measure(f"diet:{name}"),
            "default": try_out(f"diet:{name}", []),
            "locked": try_out(f"diet:{name}", LOCKED),
        }
    (HERE / "results.json").write_text(json.dumps(results, indent=2) + "\n", "utf-8")

    print(f"{'image':<15}{'size':>10}{'packages':>10}  package types")
    for name, row in results.items():
        types = ", ".join(f"{count} {kind}" for kind, count in row["package_types"].items())
        print(f"{name:<15}{row['megabytes']:>7} MB{row['packages']:>10}  {types}")
    print(f"\n{'image':<15}{'mode':<9}result")
    for name, row in results.items():
        for mode in ("default", "locked"):
            facts = [f"{key}={value}" for key, value in row[mode].items()]
            print(f"{name:<15}{mode:<9}{', '.join(facts)}")

    lean, naive = results["lean"], results["naive"]
    expected = {"works": True, "uid": 65532, "capabilities": 0, "shell": False}
    problems = []
    for mode, folders in (("default", ["/tmp"]), ("locked", [])):
        if lean[mode] != expected | {"writable": folders}:
            problems.append(f"the lean image did not behave as expected in {mode} mode")
    if lean["megabytes"] * 5 > naive["megabytes"]:
        problems.append("the lean image should be less than a fifth of the naive size")
    print("\n" + ("\n".join(problems) or "all checks passed"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
