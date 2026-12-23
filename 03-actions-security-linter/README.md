# 03: GitHub Actions security linter

A linter for workflow mistakes that give an outsider access to a repository: actions that are not pinned,
permissions that are too broad, untrusted text pasted into a script, and pull request code run with secrets
in reach. One line in a workflow file is enough for each of them.

It implements the four rules in one file to show how they work.
[zizmor](https://github.com/zizmorcore/zizmor) covers far more and is the tool to use in practice. The
comparison below shows the difference.

## Run it

```
uv run python demo.py
uv run python lint.py path/to/.github/workflows
uv run pytest -q .
```

## Output

The demo runs one workflow step the way GitHub does, with a hostile pull request title, then lints
the unsafe and the fixed version:

```
A pull request from outside the project has this title:
  fix typo"; echo "INJECTED: this ran as a command

=== unsafe workflow
  step    echo "Title is ${{ github.event.pull_request.title }}"
  output  Title is fix typo
  output  INJECTED: this ran as a command
  lint    line 7: script-injection: github.event.pull_request.title is pasted into code before it runs

=== fixed workflow
  step    echo "Title is $TITLE"
  output  Title is fix typo"; echo "INJECTED: this ran as a command
  lint    no findings
```

## How it compares

CI runs this linter, zizmor 1.33.1 and [actionlint](https://github.com/rhysd/actionlint) 1.7.12 on
181 workflows from [actions/starter-workflows](https://github.com/actions/starter-workflows) at one
fixed commit. The table counts files with at least one finding. zizmor runs with default settings.

| Rule | This | zizmor | actionlint | This and zizmor |
| --- | --- | --- | --- | --- |
| unpinned-action | 172 | 171 | no such rule | 171 |
| broad-permissions | 60 | 60 | no such rule | 60 |
| script-injection | 0 | 16 | 0 | 0 |
| pull-request-target | 0 | 3 | no such rule | 0 |

- This linter misses all 16 files with a script injection finding from zizmor. None of them pastes in one of
  the values from GitHub's list of untrusted input, which is all that this linter and actionlint look for.
  zizmor also follows step outputs, workflow inputs and variables. An output can carry text from an
  outsider, so those are real gaps here.
- zizmor reports any workflow that uses `pull_request_target`, `workflow_run` or `issue_comment`. This linter
  only reports a step that visibly fetches pull request code.
- The extra unpinned file is a template that zizmor rejects as invalid, because of its placeholders.
- The permission rule was adjusted after a first comparison. It had reported 6 more files than zizmor, all
  with a single job, where a permission cannot be shared between jobs.

This is a comparison of four rules. zizmor 1.33.1 documents more than 40 audits.

## How it works

- YAML is read as plain text with line numbers. The usual loader turns the key `on` into `true`.
- `github['head_ref']`, `GitHub.Head_Ref` and `github.head_ref` are the same value. So is a whole
  object, as in `toJSON(github.event)`.
- `env.TITLE` is unsafe inside `${{ }}` if it was set from untrusted text. `"$TITLE"` in the shell is
  safe, because the shell gets it as data.
- Comparisons and `contains()` only give true or false, so they are not reported.
- Every line in `fixtures/` that should be reported is marked, and the tests check for exactly those.

## Limits

- Workflow files only. It does not read composite actions, or follow outputs from step to step.
- In a folded block (`run: >`), the reported line can be an earlier line of the same block.
- GitHub now also offers a
  [lockfile for actions](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles),
  which covers what SHA pins miss. This linter does not know about it.
- Since June 2026 `actions/checkout`
  [refuses pull request code from forks](https://github.blog/changelog/2026-06-18-safer-pull_request_target-defaults-for-github-actions-checkout/)
  under `pull_request_target` unless told otherwise. This linter still reports the pattern.

Sources: GitHub on [script injection](https://docs.github.com/en/actions/concepts/security/script-injections)
and on [pull_request_target](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target).
