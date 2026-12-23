"""Check GitHub Actions workflows for four common security mistakes.

    python lint.py .github/workflows            exits 1 if anything is found, 2 if a file is broken

Rules: unpinned-action, broad-permissions, script-injection, pull-request-target.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

# Text that an outsider can choose, from GitHub's script injection guide.
# https://docs.github.com/en/actions/concepts/security/script-injections
UNTRUSTED = [
    path.split(".")
    for path in """
        github.head_ref
        github.event.issue.title
        github.event.issue.body
        github.event.pull_request.title
        github.event.pull_request.body
        github.event.pull_request.head.ref
        github.event.pull_request.head.label
        github.event.pull_request.head.repo.default_branch
        github.event.discussion.title
        github.event.discussion.body
        github.event.comment.body
        github.event.review.body
        github.event.pages.*.page_name
        github.event.commits.*.message
        github.event.commits.*.author.email
        github.event.commits.*.author.name
        github.event.head_commit.message
        github.event.head_commit.author.email
        github.event.head_commit.author.name
        github.event.workflow_run.head_branch
        github.event.workflow_run.display_title
        github.event.workflow_run.head_commit.message
    """.split()
]
PRIVILEGED = {"pull_request_target", "workflow_run", "issue_comment"}
FORK_CODE = re.compile(
    r"github\.event\.pull_request\.(head|merge_commit_sha)|github\.head_ref|refs/pull/"
    r"|github\.event\.workflow_run\.(head_|pull_requests)"
)
FORK_FETCH = re.compile(r"gh pr checkout|git (fetch|pull)\b.*(\bpull/|github\.head_ref)")
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
REFERENCE = re.compile(r"(?<![\w.-])(?:github|env)\b(?:\.[\w*-]+)*", re.IGNORECASE)
YES_OR_NO = re.compile(r"\b(contains|startsWith|endsWith)\s*\([^()]*\)", re.IGNORECASE)


class Text(str):
    """A YAML scalar that remembers where it was written."""

    line: int
    is_block: bool


@dataclass(frozen=True, order=True)
class Finding:
    file: str
    line: int
    rule: str
    message: str


def to_python(node: yaml.Node):
    """Like yaml.load, but every scalar stays text (so `on` is not True) and has a line."""
    if isinstance(node, yaml.MappingNode):
        if any(not isinstance(key, yaml.ScalarNode) for key, _ in node.value):
            raise ValueError(f"line {node.start_mark.line + 1}: a key that is not text")
        return {to_python(key): to_python(value) for key, value in node.value}
    if isinstance(node, yaml.SequenceNode):
        return [to_python(item) for item in node.value]
    text = Text(node.value)
    text.line, text.is_block = node.start_mark.line + 1, node.style in ("|", ">")
    return text


def mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def references(expression: str) -> list[str]:
    """Context paths whose text can reach the output: github['Head_Ref'] gives github.head_ref."""
    text = re.sub(r"\[\s*'([^']*)'\s*\]", r".\1", expression)
    text = re.sub(r"\[[^\]]*\]", ".*", text)
    text = re.sub(r"'[^']*'", "''", text)
    text = YES_OR_NO.sub("", text)
    found = []
    for match in REFERENCE.finditer(text):
        compared = re.match(r"\s*[=!<>]=?", text[match.end() :]) or re.search(
            r"[=!<>]=?\s*$", text[: match.start()]
        )
        if not compared:
            found.append(match.group().lower())
    return found


def is_untrusted(reference: str, tainted_env: set[str]) -> bool:
    if reference.startswith("env."):
        return reference.removeprefix("env.") in tainted_env
    parts = reference.split(".")
    # A shorter path is an object that contains the text, as in toJSON(github.event).
    return parts[0] == "github" and any(
        len(parts) <= len(path)
        and all("*" in (a, b) or a == b for a, b in zip(parts, path, strict=False))
        for path in UNTRUSTED
    )


def injections(text: Text, tainted_env: set[str]) -> Iterator[tuple[int, str]]:
    for match in EXPRESSION.finditer(text):
        for reference in references(match.group(1)):
            if is_untrusted(reference, tainted_env):
                offset = text.count("\n", 0, match.start()) + 1 if text.is_block else 0
                yield text.line + offset, reference
                break


def tainted_names(env: dict, outer: set[str]) -> dict[str, bool]:
    """Which variables hold untrusted text, directly or copied from a tainted outer variable."""
    return {name.lower(): any(True for _ in injections(text, outer)) for name, text in env.items()}


def check_uses(uses: Text) -> str | None:
    if uses.startswith(("./", "$/")):  # this repository, at the commit that is running
        return None
    name, _, ref = uses.partition("@")
    if uses.startswith("docker://"):
        return None if ref.startswith("sha256:") else f"{uses} is not pinned by digest"
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        return None
    return f"{name} is pinned to {ref or 'nothing'}, which its owner can move"


def check_permissions(workflow: dict) -> Iterator[tuple[int, str]]:
    top, jobs = workflow.get("permissions"), mapping(workflow.get("jobs"))
    if top == "write-all":
        yield top.line, "write-all gives every job every permission"
    for scope, level in mapping(top).items():
        if level == "write" and len(jobs) > 1:
            yield scope.line, f"{scope}: write is given to every job, move it to the job"
    for name, job in jobs.items():
        own = mapping(job).get("permissions")
        if own == "write-all":
            yield own.line, f"write-all gives job {name} every permission"
        if own is None and top is None:
            yield name.line, f"job {name} gets the repository default, which may be write"


def check_step(step: dict, env: dict[str, bool], triggers: set) -> Iterator[tuple[int, str, str]]:
    uses, run, inputs = step.get("uses"), step.get("run"), mapping(step.get("with"))
    outer = {name for name, bad in env.items() if bad}
    names = env | tainted_names(mapping(step.get("env")), outer)
    tainted = {name for name, bad in names.items() if bad}
    script = inputs.get("script") if (uses or "").startswith("actions/github-script@") else None
    for code in (run, script):
        for line, reference in injections(code, tainted) if code else ():
            yield line, "script-injection", f"{reference} is pasted into code before it runs"
    if uses and (problem := check_uses(uses)):
        yield uses.line, "unpinned-action", problem
    privileged = ", ".join(sorted(triggers & PRIVILEGED))
    if not privileged:
        return
    if uses and uses.startswith("actions/checkout@"):
        for key in ("ref", "repository"):
            if FORK_CODE.search(inputs.get(key, "")):
                yield (
                    inputs[key].line,
                    "pull-request-target",
                    f"checks out code from a pull request under {privileged}, secrets in reach",
                )
                break
    for number, line in enumerate((run or "").splitlines()):
        if FORK_FETCH.search(line):
            yield (
                run.line + number + run.is_block,
                "pull-request-target",
                f"fetches code from a pull request under {privileged}, secrets in reach",
            )


def check_workflow(source: str, file: str = "workflow.yml") -> list[Finding]:
    root = yaml.compose(source, Loader=yaml.SafeLoader)
    workflow = to_python(root) if root else None
    if not isinstance(workflow, dict) or not isinstance(workflow.get("jobs"), dict):
        raise ValueError(f"{file} is not a workflow: it has no jobs")
    on = workflow.get("on")
    triggers = {on} if isinstance(on, Text) else set(on or ())
    found = [(line, "broad-permissions", text) for line, text in check_permissions(workflow)]
    for job in map(mapping, workflow["jobs"].values()):
        env = tainted_names(mapping(workflow.get("env")) | mapping(job.get("env")), set())
        if job.get("uses") and (problem := check_uses(job["uses"])):
            found.append((job["uses"].line, "unpinned-action", problem))
        for step in map(mapping, job.get("steps") or []):
            found += check_step(step, env, triggers)
    return sorted(Finding(file, *item) for item in found)


def workflow_files(paths: list[str]) -> Iterator[Path]:
    for path in map(Path, paths):
        yield from (
            sorted([*path.rglob("*.yml"), *path.rglob("*.yaml")]) if path.is_dir() else [path]
        )


def main(paths: list[str]) -> int:
    files, findings, broken = list(workflow_files(paths)), [], 0
    for path in files:
        try:
            findings += check_workflow(path.read_text("utf-8"), path.as_posix())
        except (OSError, TypeError, ValueError, yaml.YAMLError) as error:
            print(f"{path.as_posix()}: cannot check: {error}")
            broken += 1
    for item in findings:
        print(f"{item.file}:{item.line}: {item.rule}: {item.message}")
    print(f"{len(findings)} findings in {len(files)} files")
    return 2 if broken or not files else int(bool(findings))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or [".github/workflows"]))
