# platform-engineering-lab

Six small DevOps projects. Each one takes a problem that people hit, shows it, and shows a fix that
you can run. They cover infrastructure code, CI, container images and GitOps.

Everything here is synthetic: invented services, fake keys, and no cloud account. The numbers below
come from CI runs of this repository.

| Project | Problem | What it shows | Result |
| --- | --- | --- | --- |
| [01-terraform-module-tests](01-terraform-module-tests) | A module can lose a protection without anybody noticing | An S3 module tested with a mocked provider, then broken on purpose | Tests caught 17 of 17 weakened copies |
| [02-terraform-plan-gate](02-terraform-plan-gate) | The plan summary looks the same for a harmless change and a deleted database | A gate over plan JSON, with exceptions that expire | Found the 4 risky resources in a real plan of 7 |
| [03-actions-security-linter](03-actions-security-linter) | One line in a workflow can let a stranger run code | A small linter, compared with zizmor and actionlint | Agrees with zizmor on pins and permissions, misses its 16 injection findings |
| [04-container-image-diet](04-container-image-diet) | Images ship a compiler, a shell and root | The same service in three images, run locked down | From 1122.7 MB and 483 packages to 60.2 MB and 39, mostly thanks to the base image |
| [05-supply-chain-evidence](05-supply-chain-evidence) | A build artifact can change before it is deployed | A signed SBOM, checked in a second job, and six ways to tamper | All 6 rejected, one of them only by a check that cosign does not do |
| [06-gitops-drift-detector](06-gitops-drift-detector) | Manual changes hide among fields that the server adds | A diff that knows the server's fields, tested on a real cluster | Reports a hand-added variable that `kubectl diff` does not show |

## Run it

You need [uv](https://docs.astral.sh/uv/). These work on any system, with no key and no cluster:

```
uv run pytest
uv run python 02-terraform-plan-gate/demo.py
uv run python 03-actions-security-linter/demo.py      # needs bash
uv run python 06-gitops-drift-detector/demo.py
```

The other three need Terraform, Docker, or cosign and syft. Each README has the commands.

## How CI is set up

[ci.yml](.github/workflows/ci.yml) has one job per project, and a second job in project 05 that
verifies what the first one built.

- Tools are downloaded by [ci/install.sh](ci/install.sh), with versions and SHA-256 sums in
  [ci/tools.txt](ci/tools.txt). A wrong sum stops the job.
- Actions are pinned by commit, and the workflow token can only read the repository.
- The linter from project 03, zizmor and actionlint all check this workflow.
- To run one project, start the workflow by hand and give its number.
