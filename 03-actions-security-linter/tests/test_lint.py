import re
from pathlib import Path

import lint
import pytest

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.mark.parametrize("path", sorted(FIXTURES.rglob("*.yml")), ids=lambda path: path.stem)
def test_each_fixture_gives_exactly_the_findings_marked_in_it(path):
    source = path.read_text("utf-8")
    marked = [
        (number, rule)
        for number, line in enumerate(source.splitlines(), 1)
        for rule in re.findall(r"finding: ([\w-]+)", line)
    ]
    assert [(item.line, item.rule) for item in lint.check_workflow(source)] == marked
    assert bool(marked) == (path.parent.name == "bad")


@pytest.mark.parametrize(
    "expression",
    [
        "github.event.pull_request.title",
        "GitHub.Event.Pull_Request.Title",
        "github['event']['pull_request']['title']",
        "github.event.commits[0].message",
        "github.event.commits.*.message",
        "format('{0}', github.head_ref)",
        "github.event.issue.body || 'none'",
        "toJSON(github.event)",
        "toJSON(github)",
    ],
)
def test_untrusted_text_is_found_however_it_is_written(expression):
    assert any(lint.is_untrusted(name, set()) for name in lint.references(expression))


@pytest.mark.parametrize(
    "expression",
    [
        "github.event.pull_request.number",
        "github.event.pull_request.head.sha",
        "github.sha",
        "github.event_name",
        "github.event.issue.title == 'x'",
        "'x' != github.head_ref",
        "contains(github.event.issue.title, 'github.head_ref')",
        "steps.meta.outputs.github",
        "'github.head_ref'",
    ],
)
def test_text_an_outsider_cannot_choose_is_left_alone(expression):
    assert not any(lint.is_untrusted(name, set()) for name in lint.references(expression))


def test_a_step_can_replace_a_tainted_variable():
    source = """
on: issues
permissions: {}
env: {TITLE: "${{ github.event.issue.title }}"}
jobs:
  a:
    runs-on: ubuntu-24.04
    steps:
      - {run: "echo ${{ env.TITLE }}", env: {TITLE: fixed}}
      - {run: "echo ${{ env.TITLE }}"}
"""
    assert [item.line for item in lint.check_workflow(source)] == [10]


def test_a_list_where_text_belongs_is_an_error_and_not_a_finding(tmp_path):
    (tmp_path / "a.yml").write_text("on: push\njobs: {a: {steps: [{run: [a]}]}}", "utf-8")
    assert lint.main([str(tmp_path)]) == 2


def test_a_copy_of_a_tainted_variable_is_tainted():
    source = """
on: issues
permissions: {}
env: {TITLE: "${{ github.event.issue.title }}"}
jobs:
  a:
    runs-on: ubuntu-24.04
    steps:
      - {run: "echo ${{ env.COPY }}", env: {COPY: "${{ env.TITLE }}"}}
"""
    assert [item.message.split()[0] for item in lint.check_workflow(source)] == ["env.copy"]


def test_a_write_permission_shared_by_one_job_is_not_shared():
    source = (FIXTURES / "bad" / "permissions-shared-write.yml").read_text("utf-8")
    one_job = source[: source.index("  publish:")]
    assert len(lint.check_workflow(source)) == 1
    assert lint.check_workflow(one_job) == []


def test_exit_codes(tmp_path, capsys):
    assert lint.main([str(FIXTURES / "good")]) == 0
    assert lint.main([str(FIXTURES / "bad")]) == 1
    assert lint.main([str(tmp_path)]) == 2
    for broken in ("jobs: [", "name: x", "jobs: {a: {{ x }}}"):
        (tmp_path / "broken.yml").write_text(broken, "utf-8")
        assert lint.main([str(tmp_path)]) == 2
