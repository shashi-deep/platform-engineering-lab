# 01: Terraform module tests

A Terraform module can look secure in review and still accept an insecure setting, or lose a
protection in a later edit. This is a small private S3 bucket module with tests that need no AWS
account, and a script that breaks the module on purpose to see whether the tests notice.

## Run it

Needs Terraform 1.9 or newer and Python 3. There is no local AWS call: the provider is mocked.

```
terraform init
terraform test
python weaken.py     # breaks one thing at a time, takes about 45 seconds in CI
```

CI does the same with Terraform 1.17.3 and version 6.75.0 of the AWS provider, both checked against
published checksums.

## What it shows

`terraform test` passes 14 runs. Six check the result, for example that the bucket policy denies
plain HTTP for the bucket and for its objects. Seven pass an insecure value and succeed only if
the module refuses it. One checks that the escape hatch for throwaway buckets works.

| Insecure input | Refused by |
| --- | --- |
| `*`, a whole account, or `role/*` as a reader | `reader_arns` |
| A KMS alias in place of a key | `kms_key_arn` |
| Old versions deleted after 1 day | `old_version_days` |
| `force_destroy` on a protected bucket | `force_destroy` |
| A bucket name with dots | `name` |

A passing test says little if it would also pass on a broken module. `weaken.py` makes 17 copies,
each with one protection removed, and runs the tests on every copy:

```
unchanged module: all tests pass
caught  block_public_acls       = false
        nothing_is_public
...
caught  role/.+$
        refuses_a_role_wildcard
...
17 of 17 weakenings caught
```

The second line of each pair is the test that failed. I wrote both the tests and the weakenings, so
17 of 17 means that every listed protection has a test, not that the module has no other weakness.

## How it works

- `mock_provider "aws"` gives Terraform the real provider schema and made-up computed values. The
  bucket ARN is set in the test file, because the policy test needs to know it.
- `expect_failures = [var.reader_arns]` turns a refusal into a pass, and a missing refusal into a
  failure.
- `force_destroy` is refused by a rule that also reads `protected`. Rules that read another variable
  need Terraform 1.9.
- The policy depends on the public access block, and the lifecycle rule depends on versioning, so
  they are created in a safe order.

## Limits

- Mocks prove what the module asks for, not what AWS does with it. A bad ARN or a policy that AWS
  rejects would pass here. Run one real apply in a sandbox account before trusting a module.
- S3 has blocked public access and disabled ACLs on new buckets
  [since April 2023](https://aws.amazon.com/about-aws/whats-new/2023/04/amazon-s3-security-best-practices-buckets-default/).
  The module still sets both, so that a later change shows up in a plan.
- No access logging, replication or CORS. For a full module see
  [terraform-aws-modules/terraform-aws-s3-bucket](https://github.com/terraform-aws-modules/terraform-aws-s3-bucket).

## Sources

- [Terraform test mocking](https://developer.hashicorp.com/terraform/language/tests/mocking)
- [Terraform 1.9 change log](https://github.com/hashicorp/terraform/blob/v1.9.0/CHANGELOG.md), for
  validation rules that read other variables
