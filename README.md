# platform-engineering-lab

Automated checks for infrastructure code, CI workflows, container images, build artifacts, GitOps deployments
and database migrations. Each project takes a mistake that is easy to miss in review, reproduces it, and tests a control
that catches it.

| Project | Problem | Approach and result |
| --- | --- | --- |
| [01-terraform-module-tests](01-terraform-module-tests) | A module can lose a protection without anyone noticing | An S3 module tested with a mocked provider. The tests caught 17 of 17 deliberately weakened copies |
| [02-terraform-plan-gate](02-terraform-plan-gate) | The plan summary looks the same for a harmless change and a deleted database | A gate over plan JSON, with exceptions that expire. It found the 5 risky resources in a real plan of 10 |
| [03-actions-security-linter](03-actions-security-linter) | One line in a workflow can let an outsider run code | A linter compared with zizmor and actionlint. It agrees with zizmor on pins and permissions, and misses its 16 injection findings |
| [04-container-image-diet](04-container-image-diet) | Images ship a compiler, a shell and root | The same service in three images, run locked down. From 1122.7 MB to 60.2 MB, mostly because of the base image |
| [05-supply-chain-evidence](05-supply-chain-evidence) | A build artifact can change before it is deployed | A signed SBOM that a second job verifies. 6 of 6 tampered cases were rejected |
| [06-gitops-drift-detector](06-gitops-drift-detector) | Manual changes hide among fields that the server adds | A diff that knows the server's fields. It reports a hand-added variable that `kubectl diff` does not show |
| [07-schema-migration-locks](07-schema-migration-locks) | A one-line `ALTER TABLE` can stop every query on the table | A runner with a lock timeout and retries, and a tracer that shows what a migration locks. The longest read fell from 5,003 ms to 201 ms |

## Run it

You need [uv](https://docs.astral.sh/uv/). These work on any system, with no key and no cluster:

```
uv run pytest
uv run python 02-terraform-plan-gate/demo.py
uv run python 03-actions-security-linter/demo.py      # needs bash
uv run python 06-gitops-drift-detector/demo.py
```

The others need Terraform, Docker, PostgreSQL, or cosign and syft. Each README has the commands.

## Layout and CI

Each folder has its own README, code and tests. [ci.yml](.github/workflows/ci.yml) has one job per project,
and further jobs in project 05 that verify and attest what the first one built.

- Tools are downloaded by [ci/install.sh](ci/install.sh), with versions and SHA-256 sums in
  [ci/tools.txt](ci/tools.txt). A wrong sum stops the job.
- Actions are pinned by commit. The workflow token can only read the repository, except in the attestation
  job.
- The linter from project 03, zizmor and actionlint all check this workflow.
- To run one project, start the workflow by hand and give its number.

## Scope and limits

- The services, keys and manifests are synthetic, and no cloud account is used. Terraform runs with a mocked
  provider or stops at the plan.
- The numbers come from CI runs of this repository on linux/amd64.
- The tools cover a narrow set of cases. Each README lists what is missing and names maintained alternatives.
