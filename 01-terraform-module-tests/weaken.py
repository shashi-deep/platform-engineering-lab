"""Weaken the module in one place at a time and check that `terraform test` notices.

    terraform init && python weaken.py

A green test suite proves little if it stays green when the module is broken. This needs Terraform.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
WEAKENINGS = [
    ("main.tf", "block_public_acls       = true", "block_public_acls       = false"),
    ("main.tf", "block_public_policy     = true", "block_public_policy     = false"),
    ("main.tf", "ignore_public_acls      = true", "ignore_public_acls      = false"),
    ("main.tf", "restrict_public_buckets = true", "restrict_public_buckets = false"),
    ("main.tf", '"BucketOwnerEnforced"', '"ObjectWriter"'),
    ("main.tf", '"aws:SecureTransport" = "false"', '"aws:SecureTransport" = "true"'),
    ("main.tf", "[aws_s3_bucket.this.arn, local.objects]", "[aws_s3_bucket.this.arn]"),
    ("main.tf", '"AES256" : "aws:kms"', '"AES256" : "AES256"'),
    ("main.tf", "kms_master_key_id = var.kms_key_arn", "kms_master_key_id = null"),
    ("main.tf", '    status = "Enabled"\n  }\n}', '    status = "Suspended"\n  }\n}'),
    ("main.tf", '"s3:GetObject"', '"s3:*"'),
    ("variables.tf", "role/[^*?]+$", "role/.+$"),
    ("variables.tf", ":iam::[0-9]{12}:role/", ":iam::[0-9]{12}:"),
    ("variables.tf", "[0-9]{12}:key/", "[0-9]{12}:"),
    ("variables.tf", "old_version_days >= 7", "old_version_days >= 0"),
    ("variables.tf", "!(var.force_destroy && var.protected)", "var.force_destroy != null"),
    ("variables.tf", "[a-z0-9-]{1,61}", "[a-z0-9.-]{1,61}"),
]


def failing_runs(module: Path) -> list[str]:
    command = ["terraform", "test", "-no-color"]
    result = subprocess.run(command, cwd=module, capture_output=True, text=True, check=False)
    failed = re.findall(r'^\s*run "(.+)"\.\.\. fail$', result.stdout, re.MULTILINE)
    if result.returncode and not failed:
        raise SystemExit(f"terraform test did not run:\n{result.stdout}{result.stderr}")
    return failed


def main() -> int:
    if failing_runs(HERE):
        raise SystemExit("the unchanged module does not pass its tests")
    print("unchanged module: all tests pass")
    missed = 0
    with tempfile.TemporaryDirectory() as folder:
        module = Path(folder) / "module"
        shutil.copytree(HERE, module, symlinks=True)
        for name, good, bad in WEAKENINGS:
            source = (HERE / name).read_text("utf-8")
            if source.count(good) != 1:
                raise SystemExit(f"{good!r} must appear exactly once in {name}")
            (module / name).write_text(source.replace(good, bad), "utf-8")
            failed = failing_runs(module)
            (module / name).write_text(source, "utf-8")
            missed += not failed
            print(f"{'caught' if failed else 'MISSED'}  {bad.split(chr(10))[0].strip()}")
            print(f"        {', '.join(failed) or 'every test still passed'}")
    print(f"{len(WEAKENINGS) - missed} of {len(WEAKENINGS)} weakenings caught")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
