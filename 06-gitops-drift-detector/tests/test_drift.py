import copy
import json
from pathlib import Path

import drift
import pytest

HERE = Path(__file__).parents[1]
DEPLOYMENT = "Deployment/shop/web"


@pytest.fixture
def desired():
    return drift.load_desired(HERE / "desired")


@pytest.fixture
def live():
    """Recorded from Kubernetes 1.37 by cluster_check.sh, before anything was changed."""
    return drift.load_live(HERE / "live" / "clean.json")


def paths(desired, live, name=DEPLOYMENT):
    return [c.path for c in drift.compare(desired[name]["kind"], desired[name], live[name])]


def container(objects):
    return objects[DEPLOYMENT]["spec"]["template"]["spec"]["containers"][0]


def test_an_untouched_cluster_is_in_sync(desired, live):
    assert list(drift.report(desired, live, set())) == []


def test_recorded_drift(desired):
    live = drift.load_live(HERE / "live" / "drifted.json")
    blocks = list(drift.report(desired, live, set()))
    assert [block.split("\n")[0].split() for block in blocks] == [
        ["EXTRA", "ConfigMap/shop/leftover"],
        ["DRIFT", "ConfigMap/shop/web-config"],
        ["MISSING", "CronJob/shop/report"],
        ["DRIFT", DEPLOYMENT],
    ]
    assert paths(desired, live) == [
        "spec.replicas",
        "spec.template.spec.containers[web].env[DEBUG]",
    ]


def test_a_default_counts_only_with_its_default_value(desired, live):
    container(live)["imagePullPolicy"] = "Never"
    live[DEPLOYMENT]["spec"]["strategy"] = {"type": "Recreate"}
    assert set(paths(desired, live)) == {
        "spec.strategy",
        "spec.template.spec.containers[web].imagePullPolicy",
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("securityContext", {"privileged": True}),
        ("command", ["sh", "-c", "sleep 1000"]),
        ("somethingNew", "x"),
    ],
)
def test_a_field_git_does_not_mention_is_drift(desired, live, field, value):
    container(live)[field] = value
    assert paths(desired, live) == [f"spec.template.spec.containers[web].{field}"]


def test_an_added_container_is_one_change_without_its_defaults(desired, live):
    containers = live[DEPLOYMENT]["spec"]["template"]["spec"]["containers"]
    extra = copy.deepcopy(containers[0]) | {"name": "extra"}
    for field in ("env", "envFrom", "ports", "resources"):
        del extra[field]
    containers.insert(0, extra)
    changes = drift.compare("Deployment", desired[DEPLOYMENT], live[DEPLOYMENT])
    assert [(c.path, c.live) for c in changes] == [
        ("spec.template.spec.containers[extra]", {"name": "extra", "image": extra["image"]})
    ]


def test_order_does_not_matter_for_named_items_but_does_for_arguments(desired, live):
    for objects, names in ((desired, "ab"), (live, "ba")):
        container(objects)["env"] = [{"name": name, "value": "1"} for name in names]
    assert paths(desired, live) == []
    container(desired)["args"], container(live)["args"] = ["a", "b"], ["b", "a"]
    assert len(paths(desired, live)) == 2


def test_two_ports_with_one_number_are_told_apart(desired, live):
    udp, tcp = {"containerPort": 53, "protocol": "UDP"}, {"containerPort": 53}
    container(desired)["ports"] = [udp, tcp]
    container(live)["ports"] = [tcp | {"protocol": "TCP"}, udp]
    assert paths(desired, live) == []


@pytest.mark.parametrize(
    ("git", "live", "same"),
    [
        (0.5, "500m", True),
        ("0.5Gi", "512Mi", True),
        ("1000M", "1G", True),
        ("1Gi", "1G", False),
        ("512Mi", "513Mi", False),
    ],
)
def test_amounts(git, live, same):
    path = "spec.template.spec.containers[web].resources.limits.memory"
    assert (drift.compare("Deployment", git, live, path) == []) is same


def test_probe_defaults_are_ignored_and_other_values_are_not(desired, live):
    container(desired)["readinessProbe"] = {"httpGet": {"path": "/", "port": 8080}}
    container(live)["readinessProbe"] = {
        "httpGet": {"path": "/", "port": 8080, "scheme": "HTTP"},
        "timeoutSeconds": 1,
        "periodSeconds": 10,
        "successThreshold": 1,
        "failureThreshold": 3,
    }
    assert paths(desired, live) == []
    container(live)["readinessProbe"]["failureThreshold"] = 300
    assert paths(desired, live) == [
        "spec.template.spec.containers[web].readinessProbe.failureThreshold"
    ]


def test_a_service_without_a_target_port(tmp_path):
    (tmp_path / "service.yaml").write_text(
        "{kind: Service, metadata: {name: web}, spec: {ports: [{port: 80}]}}", "utf-8"
    )
    desired = drift.load_desired(tmp_path)
    for target, expected in ((80, []), (81, ["spec.ports[80].targetPort"])):
        port = {"port": 80, "protocol": "TCP", "targetPort": target}
        live = {"Service/web": {"kind": "Service", "metadata": {"name": "web"}}}
        live["Service/web"]["spec"] = {"ports": [port]}
        assert paths(desired, live, "Service/web") == expected


def test_a_removed_false_is_drift_unless_the_server_drops_it(desired, live):
    container(desired)["securityContext"] = {"allowPrivilegeEscalation": False}
    container(desired)["tty"] = False
    assert paths(desired, live) == ["spec.template.spec.containers[web].securityContext"]
    container(live)["securityContext"] = {"readOnlyRootFilesystem": True}
    assert set(paths(desired, live)) == {
        "spec.template.spec.containers[web].securityContext.allowPrivilegeEscalation",
        "spec.template.spec.containers[web].securityContext.readOnlyRootFilesystem",
    }


def test_an_empty_value_in_a_config_map_counts():
    def objects(**data):
        return {"ConfigMap/a": {"kind": "ConfigMap", "metadata": {"name": "a"}, "data": data}}

    assert paths(objects(X="1"), objects(X="1", Y=""), "ConfigMap/a") == ["data.Y"]
    assert paths(objects(X="1", Y=""), objects(X="1"), "ConfigMap/a") == ["data.Y"]


def test_an_empty_variable_is_stored_without_its_value(desired, live):
    container(desired)["env"] = [{"name": "EMPTY", "value": ""}]
    container(live)["env"] = [{"name": "EMPTY"}]
    assert paths(desired, live) == []


@pytest.mark.parametrize("text", ["just text", "{kind: Service, metadata: {name: a}, spec: }"])
def test_a_file_that_is_not_a_manifest_is_an_error_and_not_drift(tmp_path, text):
    (tmp_path / "a.yaml").write_text(text, "utf-8")
    assert drift.main([str(tmp_path), str(HERE / "live" / "clean.json")]) == 2


def test_ignored_field(desired, live):
    live[DEPLOYMENT]["spec"]["replicas"] = 7
    assert len(list(drift.report(desired, live, set()))) == 1
    assert list(drift.report(desired, live, {f"{DEPLOYMENT}:spec.replicas"})) == []


def test_secret_values_are_never_printed(tmp_path):
    (tmp_path / "secret.yaml").write_text(
        "{kind: Secret, metadata: {name: db}, stringData: {password: FAKE-KEY-0000}}", "utf-8"
    )
    desired = drift.load_desired(tmp_path)
    live = copy.deepcopy(desired)
    assert list(drift.report(desired, live, set())) == []
    live["Secret/db"]["data"]["password"] = "RkFLRS1LRVktMTExMQ=="
    block = "\n".join(drift.report(desired, live, set()))
    assert "data.password" in block and "(hidden)" in block
    assert "FAKE" not in block and "RkFLR" not in block


def test_exit_codes(tmp_path, capsys):
    manifests = str(HERE / "desired")
    assert drift.main([manifests, str(HERE / "live" / "clean.json")]) == 0
    assert drift.main([manifests, str(HERE / "live" / "drifted.json")]) == 1
    (tmp_path / "live.json").write_text(json.dumps({"kind": "Status"}), "utf-8")
    assert drift.main([manifests, str(tmp_path / "live.json")]) == 2
    assert drift.main([str(tmp_path), str(HERE / "live" / "clean.json")]) == 2
