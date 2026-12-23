import datetime
import json
from pathlib import Path

import gate
import pytest

HERE = Path(__file__).parents[1]
TODAY = datetime.date(2026, 12, 23)


def change(kind, actions, before=None, after=None, unknown=None, **extra):
    body = {"actions": actions, "before": before, "after": after, "after_unknown": unknown or {}}
    return {"address": f"{kind}.x", "type": kind, "change": body | extra}


def risks(*changes):
    return [f.change for f in gate.find_risks({"resource_changes": list(changes)})]


def run(tmp_path, plan, exceptions=None, today=TODAY):
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan), "utf-8")
    args = [str(plan_file)]
    if exceptions is not None:
        (tmp_path / "exceptions.toml").write_text(exceptions, "utf-8")
        args += ["--exceptions", str(tmp_path / "exceptions.toml")]
    return gate.main(args, today=today)


def sg(*cidrs, port=22):
    rule = {"protocol": "tcp", "from_port": port, "to_port": port, "cidr_blocks": list(cidrs)}
    return {"ingress": [rule]}


@pytest.mark.parametrize("actions", [["delete"], ["delete", "create"], ["create", "delete"]])
def test_deleting_or_replacing_stateful_resources_is_blocked(actions):
    after = {"bucket": "b"} if "create" in actions else None
    assert len(risks(change("aws_s3_bucket", actions, {"bucket": "a"}, after))) == 1


def test_stateless_deletes_and_forgotten_resources_pass():
    assert risks(change("aws_lambda_function", ["delete"], {})) == []
    assert risks(change("aws_s3_bucket", ["forget"], {})) == []


@pytest.mark.parametrize("cidr", ["0.0.0.0/0", "::/0", "0.0.0.0/1", "2000::/3"])
def test_every_security_group_shape_is_read(cidr):
    v6 = ":" in cidr
    inline = {"protocol": "-1", "from_port": 0, "to_port": 0}
    inline["ipv6_cidr_blocks" if v6 else "cidr_blocks"] = [cidr]
    separate = {"ip_protocol": "-1", "cidr_ipv6" if v6 else "cidr_ipv4": cidr}
    expected = [f"opens all traffic to {cidr}"]
    assert risks(change("aws_security_group", ["create"], None, {"ingress": [inline]})) == expected
    rule = {"type": "ingress", **inline}
    assert risks(change("aws_security_group_rule", ["create"], None, rule)) == expected
    assert risks(change("aws_vpc_security_group_ingress_rule", ["create"], None, separate)) == (
        expected
    )


def test_only_newly_opened_ranges_count():
    before, after = sg("0.0.0.0/0", port=443), sg("0.0.0.0/0", port=443)
    assert risks(change("aws_security_group", ["update"], before, after)) == []
    assert risks(change("aws_security_group", ["update"], after, sg("0.0.0.0/0", port=22))) == [
        "opens tcp/22 to 0.0.0.0/0"
    ]
    assert risks(change("aws_security_group", ["create"], None, sg("10.0.0.0/8"))) == []


def test_private_ranges_are_not_the_world():
    for cidr in ("10.0.0.0/8", "fc00::/7"):
        assert not gate.is_world(cidr)


def test_egress_is_not_ingress():
    rule = {"type": "egress", "protocol": "-1", "cidr_blocks": ["0.0.0.0/0"]}
    assert risks(change("aws_security_group_rule", ["create"], None, rule)) == []


def test_ranges_unknown_until_apply_are_not_waved_through():
    unknown = {"ingress": [{"cidr_blocks": True}]}
    found = risks(change("aws_security_group", ["create"], None, sg(), unknown))
    assert found == ["opens tcp/22 to a range not known until apply"]


def test_lost_encryption():
    on, off = {"storage_encrypted": True}, {"storage_encrypted": False}
    kind = "aws_rds_cluster"
    assert risks(change(kind, ["update"], on, off)) == ["turns off storage_encrypted"]
    assert risks(change(kind, ["create"], None, off)) == ["creates it without storage_encrypted"]
    assert risks(change(kind, ["update"], off, off)) == []
    assert risks(change(kind, ["update"], off, on)) == []


def test_encryption_flags_stored_as_text():
    def flags(at_rest):
        return {"at_rest_encryption_enabled": at_rest, "transit_encryption_enabled": True}

    kind = "aws_elasticache_replication_group"
    assert risks(change(kind, ["create"], None, flags("true"))) == []
    lost = risks(change(kind, ["delete", "create"], flags("true"), flags("false")))
    assert "turns off at_rest_encryption_enabled" in lost


def test_bucket_falling_back_from_kms():
    def rules(name):
        return {"rule": [{"apply_server_side_encryption_by_default": [{"sse_algorithm": name}]}]}

    kind = gate.S3_ENCRYPTION
    assert len(risks(change(kind, ["delete"], rules("aws:kms")))) == 1
    assert len(risks(change(kind, ["update"], rules("aws:kms"), rules("AES256")))) == 1
    assert risks(change(kind, ["update"], rules("aws:kms"), rules("aws:kms:dsse"))) == []


def test_a_group_without_inline_rules_is_not_an_unknown_opening():
    """The provider marks an omitted `ingress` as unknown, the same as a computed one."""
    item = change("aws_security_group", ["create"], None, {"name": "x"}, {"ingress": True})
    item["address"] = 'module.web["a.b"].aws_security_group.x[0]'

    def plan(expressions):
        module = {"resources": [{"address": "aws_security_group.x", "expressions": expressions}]}
        config = {"root_module": {"module_calls": {"web": {"module": module}}}}
        return {"resource_changes": [item], "configuration": config}

    assert gate.find_risks(plan({"name": {}})) == []
    assert len(gate.find_risks(plan({"ingress": {}}))) == 1
    assert len(gate.find_risks({"resource_changes": [item]})) == 1


def test_an_unknown_range_in_a_dynamic_block_is_blocked():
    """Terraform leaves dynamic blocks out of the configuration part of the plan."""
    unknown = {"ingress": [{"cidr_blocks": [True]}]}
    item = change("aws_security_group", ["create"], None, sg(None), unknown)
    resource = {"address": "aws_security_group.x", "expressions": {"name": {}}}
    config = {"root_module": {"resources": [resource]}}
    found = gate.find_risks({"resource_changes": [item], "configuration": config})
    assert [f.change for f in found] == ["opens tcp/22 to a range not known until apply"]


PLAN = {
    "format_version": "1.2",
    "planned_values": {},
    "resource_changes": [change("aws_security_group", ["create"], None, sg("0.0.0.0/0", port=443))],
}
EXCEPTION = """
[[exception]]
rule = "open-ingress"
address = "aws_security_group.x"
change = "opens tcp/443 to 0.0.0.0/0"
reason = "public site"
reviewed_by = "network-team"
expires = 2027-01-31
"""


def test_an_exception_covers_one_exact_change_until_it_expires(tmp_path):
    assert run(tmp_path, PLAN) == 1
    assert run(tmp_path, PLAN, EXCEPTION) == 0
    assert run(tmp_path, PLAN, EXCEPTION, today=datetime.date(2027, 2, 1)) == 1
    assert run(tmp_path, PLAN, EXCEPTION.replace("443", "22")) == 1


@pytest.mark.parametrize(
    "bad",
    [
        EXCEPTION.replace('"network-team"', '" "'),
        EXCEPTION.replace("2027-01-31", "2099-01-31"),
        EXCEPTION.replace("2027-01-31", '"2027-01-31"'),
        "[[exception]\n",
    ],
)
def test_a_bad_exceptions_file_stops_the_gate(tmp_path, bad):
    assert run(tmp_path, PLAN, bad) == 2


@pytest.mark.parametrize(
    "plan",
    [
        {},
        [],
        PLAN | {"format_version": "2.0"},
        PLAN | {"errored": True},
        {"format_version": "1.0", "values": {}},  # `terraform show -json` on a state file
    ],
)
def test_input_that_is_not_a_good_plan_stops_the_gate(tmp_path, plan):
    assert run(tmp_path, plan) == 2


def test_a_real_plan():
    """Recorded from Terraform 1.17.3 and the AWS provider 6.75.0, see real/main.tf."""
    findings = gate.find_risks(gate.load_plan(HERE / "plans" / "real.json"))
    assert {(f.rule, f.address) for f in findings} == {
        ("encryption-lost", "aws_db_instance.plain"),
        ("encryption-lost", "aws_ebs_volume.unset"),
        ("open-ingress", "aws_security_group.dynamic_unknown"),
        ("open-ingress", "aws_security_group.inline_world"),
        ("open-ingress", "aws_vpc_security_group_ingress_rule.world"),
    }


def test_example_plans():
    assert gate.main([str(HERE / "plans" / "safe.json")], today=TODAY) == 0
    assert gate.main([str(HERE / "plans" / "risky.json")], today=TODAY) == 1
