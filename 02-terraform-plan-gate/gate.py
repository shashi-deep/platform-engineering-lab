"""Block risky Terraform changes by reading the plan as JSON.

    terraform plan -out tfplan && terraform show -json tfplan > plan.json
    python gate.py plan.json --exceptions exceptions.toml

Exit codes: 0 nothing risky, 1 blocked, 2 the plan or the exceptions file cannot be trusted.
"""

from __future__ import annotations

import argparse
import datetime
import ipaddress
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

# Deleting one of these loses data. Extend the list for other resource types.
STATEFUL = {
    "aws_db_instance", "aws_docdb_cluster", "aws_dynamodb_table", "aws_ebs_volume",
    "aws_efs_file_system", "aws_elasticache_replication_group", "aws_kms_key",
    "aws_neptune_cluster", "aws_opensearch_domain", "aws_rds_cluster", "aws_redshift_cluster",
    "aws_s3_bucket", "aws_secretsmanager_secret",
}  # fmt: skip
ENCRYPTION_FLAGS = {
    "aws_db_instance": ("storage_encrypted",),
    "aws_docdb_cluster": ("storage_encrypted",),
    "aws_ebs_volume": ("encrypted",),
    "aws_elasticache_replication_group": (
        "at_rest_encryption_enabled",
        "transit_encryption_enabled",
    ),
    "aws_neptune_cluster": ("storage_encrypted",),
    "aws_rds_cluster": ("storage_encrypted",),
}
S3_ENCRYPTION = "aws_s3_bucket_server_side_encryption_configuration"
MAX_EXCEPTION_DAYS = 180
UNKNOWN = "a range not known until apply"
PRIVATE_IPV6 = ipaddress.ip_network("fc00::/7")


class Untrusted(Exception):
    """The input cannot be judged, so the gate must not say yes."""


@dataclass(frozen=True)
class Finding:
    rule: str
    address: str
    change: str


def load_plan(path: Path) -> dict:
    try:
        plan = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError) as error:
        raise Untrusted(f"cannot read {path.name}: {error}") from error
    version = str(plan.get("format_version", "")) if isinstance(plan, dict) else ""
    if version.split(".")[0] != "1" or "planned_values" not in plan:
        raise Untrusted(f"{path.name} is not a plan in format version 1.x")
    if plan.get("errored"):
        raise Untrusted(f"{path.name} comes from a plan that failed part way")
    return plan


def has_unknown(value) -> bool:
    """after_unknown marks every value that is only known at apply time with `true`."""
    if isinstance(value, dict):
        return any(map(has_unknown, value.values()))
    if isinstance(value, list):
        return any(map(has_unknown, value))
    return value is True


def is_set_in_config(plan: dict, address: str, argument: str) -> bool:
    """False only if the configuration is in the plan and leaves this argument out."""
    parts = re.sub(r"\[[^\]]*\]", "", address).split(".")
    try:
        module = plan["configuration"]["root_module"]
        while parts[0] == "module":
            module, parts = module["module_calls"][parts[1]]["module"], parts[2:]
        names = {item["address"]: item["expressions"] for item in module["resources"]}
        return argument in names[".".join(parts)]
    except (KeyError, IndexError):
        return True


def is_world(cidr: str) -> bool:
    """True for 0.0.0.0/0 and ::/0, and for halves such as 0.0.0.0/1 that add up to them."""
    network = ipaddress.ip_network(cidr, strict=False)
    return network.prefixlen < 8 and network != PRIVATE_IPV6


def ports(rule: dict) -> str:
    protocol = str(rule.get("protocol") or rule.get("ip_protocol") or "?")
    low, high = rule.get("from_port"), rule.get("to_port")
    if protocol in ("-1", "all"):
        return "all traffic"
    return f"{protocol}/{low}" if low == high else f"{protocol}/{low}-{high}"


def openings(kind: str, values: dict | None, unknown: dict) -> set[str]:
    """Every (port, world-sized range) pair that a security group resource allows in."""
    if not values:
        return set()
    if kind in ("aws_security_group", "aws_default_security_group"):
        rules = values.get("ingress") or []
        marks = unknown.get("ingress") or []
        if marks is True:
            return {f"opens unknown ports to {UNKNOWN}"}
    elif kind == "aws_security_group_rule" and values.get("type") == "ingress":
        rules, marks = [values], [unknown]
    elif kind == "aws_vpc_security_group_ingress_rule":
        rules, marks = [values], [unknown]
    else:
        return set()
    found = set()
    for index, rule in enumerate(rules):
        mark = marks[index] if index < len(marks) and isinstance(marks[index], dict) else {}
        ranges = [*(rule.get("cidr_blocks") or []), *(rule.get("ipv6_cidr_blocks") or [])]
        ranges += [rule.get("cidr_ipv4"), rule.get("cidr_ipv6")]
        found |= {f"opens {ports(rule)} to {r}" for r in ranges if r and is_world(r)}
        keys = ("cidr_blocks", "ipv6_cidr_blocks", "cidr_ipv4", "cidr_ipv6")
        if any(has_unknown(mark.get(key)) for key in keys):
            found.add(f"opens {ports(rule)} to {UNKNOWN}")
    return found


def s3_algorithms(values: dict | None) -> set[str]:
    return {
        default.get("sse_algorithm")
        for rule in (values or {}).get("rule") or []
        for default in rule.get("apply_server_side_encryption_by_default") or []
    }


def is_on(value) -> bool:
    """The AWS provider stores some optional booleans as the text "true"."""
    return value is True or value == "true"


def encryption_losses(kind: str, change: dict) -> list[str]:
    before, after = change.get("before"), change.get("after")
    if kind == S3_ENCRYPTION:
        was_kms = any(str(name).startswith("aws:kms") for name in s3_algorithms(before))
        still_kms = any(str(name).startswith("aws:kms") for name in s3_algorithms(after))
        if was_kms and not still_kms:
            return ["replaces the KMS key with the S3 default encryption"]
        return []
    if after is None:
        return []
    lost = []
    for flag in ENCRYPTION_FLAGS.get(kind, ()):
        if is_on(after.get(flag)) or (before and not is_on(before.get(flag))):
            continue
        if has_unknown((change.get("after_unknown") or {}).get(flag)):
            lost.append(f"{flag} is unset or unknown, so the plan cannot show it is on")
        else:
            lost.append(f"turns off {flag}" if before else f"creates it without {flag}")
    return lost


def find_risks(plan: dict) -> list[Finding]:
    findings = []
    for item in plan.get("resource_changes", []):
        kind, address, change = item["type"], item["address"], item["change"]
        actions = change["actions"]
        if "delete" in actions and kind in STATEFUL:
            text = "deletes it"
            if "create" in actions:
                paths = [".".join(map(str, path)) for path in change.get("replace_paths") or []]
                text = f"deletes and recreates it, forced by {', '.join(paths) or 'a request'}"
            findings.append(Finding("stateful-delete", address, text))
        if actions in (["no-op"], ["read"], ["forget"]):
            continue
        unknown = change.get("after_unknown") or {}
        if unknown.get("ingress") is True and not is_set_in_config(plan, address, "ingress"):
            unknown = unknown | {"ingress": None}  # no inline rules, and AWS adds none
        opened = openings(kind, change.get("after"), unknown)
        for text in sorted(opened - openings(kind, change.get("before"), {})):
            findings.append(Finding("open-ingress", address, text))
        for text in encryption_losses(kind, change):
            findings.append(Finding("encryption-lost", address, text))
    return findings


def load_exceptions(path: Path | None, today: datetime.date) -> dict[Finding, dict]:
    if path is None:
        return {}
    try:
        entries = tomllib.loads(path.read_text("utf-8")).get("exception", [])
    except (OSError, ValueError) as error:
        raise Untrusted(f"cannot read {path.name}: {error}") from error
    exceptions = {}
    for number, entry in enumerate(entries, 1):
        for field in ("rule", "address", "change", "reason", "reviewed_by"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise Untrusted(f"exception {number} has no {field}")
        expires = entry.get("expires")
        if type(expires) is not datetime.date:
            raise Untrusted(f"exception {number} needs an expires date such as 2027-01-31")
        if (expires - today).days > MAX_EXCEPTION_DAYS:
            raise Untrusted(f"exception {number} lasts more than {MAX_EXCEPTION_DAYS} days")
        exceptions[Finding(entry["rule"], entry["address"], entry["change"])] = entry
    return exceptions


def review(findings: list[Finding], exceptions: dict, today: datetime.date) -> bool:
    """Print the verdict on every finding. Returns True when nothing is blocked."""
    blocked = False
    for finding in findings:
        entry = exceptions.get(finding)
        status, note = "BLOCKED", ""
        if entry and entry["expires"] >= today:
            status = "ALLOWED"
            note = f" (reviewed by {entry['reviewed_by']}, until {entry['expires']})"
        elif entry:
            note = f" (exception expired on {entry['expires']})"
        blocked |= status == "BLOCKED"
        print(f"{status}  {finding.rule}  {finding.address}\n         {finding.change}{note}")
    for finding in exceptions.keys() - set(findings):
        print(f"UNUSED   exception for {finding.address} matches nothing in this plan")
    if not findings:
        print("OK       no risky change found")
    return not blocked


def main(argv: list[str] | None = None, today: datetime.date | None = None) -> int:
    parser = argparse.ArgumentParser(description="Block risky Terraform changes")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--exceptions", type=Path)
    args = parser.parse_args(argv)
    today = today or datetime.date.today()
    try:
        findings = find_risks(load_plan(args.plan))
        return 0 if review(findings, load_exceptions(args.exceptions, today), today) else 1
    except (Untrusted, KeyError, TypeError, ValueError) as error:
        print(f"ERROR    {error!r}" if not isinstance(error, Untrusted) else f"ERROR    {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
