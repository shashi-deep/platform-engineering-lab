# 02: Terraform plan gate

A gate that reads a Terraform plan as JSON and blocks changes that lose data, open a port to the world, or
drop encryption. The summary line at the end of `terraform plan` does not show these: "3 to add, 1 to
change, 1 to destroy" looks the same for a test function and for the orders database.

## Run it

```
uv run python demo.py          # needs no Terraform and no AWS account
uv run pytest -q .
```

With another plan:

```
terraform plan -out tfplan && terraform show -json tfplan > plan.json
python gate.py plan.json --exceptions exceptions.toml
```

It exits 0 if nothing is risky, 1 if something is blocked, and 2 if it cannot judge the input.

## Output

```
=== 1. The summary line at the end of the risky plan
Plan: 3 to add, 1 to change, 1 to destroy.

=== 2. The same plan through the gate
BLOCKED  stateful-delete  aws_db_instance.orders
         deletes and recreates it, forced by identifier
BLOCKED  open-ingress  aws_vpc_security_group_ingress_rule.web
         opens tcp/443 to 0.0.0.0/0
BLOCKED  open-ingress  aws_security_group.admin
         opens tcp/22 to 0.0.0.0/1
BLOCKED  open-ingress  aws_security_group.admin
         opens tcp/22 to 128.0.0.0/1
BLOCKED  encryption-lost  aws_ebs_volume.scratch
         encrypted is unset or unknown, so the plan cannot show it is on
exit code 1
```

`0.0.0.0/1` and `128.0.0.0/1` together are the whole internet, so a check for `0.0.0.0/0` alone
misses them. The rest of the demo adds a reviewed exception for port 443 and shows a safe plan.

The demo plans are synthetic. CI also makes a real plan with the AWS provider 6.75.0 from
[real/main.tf](real/main.tf), which has 5 risky resources and 5 safe ones. The gate finds those 5.
A copy is saved in [plans/real.json](plans/real.json) and used in the tests.

## How it works

- Only new risk counts. A security group that was already open does not block an unrelated tag.
- If a range is only known at apply time, the gate blocks it and says so. The provider also marks the
  rules of a security group with no inline rules as unknown. The gate lets that case through, after a look at
  the configuration part of the plan.
- An exception approves one exact change. It holds the rule, the address and the text of the change, a
  reason, a reviewer and an end date at most 180 days away. Approving port 443 does not approve port 22. A
  malformed exceptions file stops the gate.
- `terraform show -json` on a state file has a version number as well, but no plan. The gate refuses it and
  exits 2.

## Limits

- A `dynamic "ingress"` block with a `for_each` that is not known until apply is let through. Terraform leaves
  dynamic blocks out of the configuration part, so it looks the same as a group with no inline rules.
- The gate cannot know that an exception was really reviewed. Protect the file with
  [CODEOWNERS](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)
  and required review, and run the gate from the main branch.
- It knows 13 stateful AWS types and 6 with an encryption flag. Everything else passes. Extend the
  tables at the top of `gate.py`.
- A range of size /8 or smaller is not called "the world", so a long list of them gets by. Prefix
  lists and references to other security groups are not followed.
- It does not look at IAM, at removed deletion protection, or at drift.

## Other tools

[Conftest](https://github.com/open-policy-agent/conftest) runs Rego policies over plan JSON.
[Checkov](https://github.com/bridgecrewio/checkov) and [Trivy](https://github.com/aquasecurity/trivy)
have large rule sets for Terraform and are the better starting point for a team.

Source: [Terraform JSON plan format](https://developer.hashicorp.com/terraform/internals/json-format).
