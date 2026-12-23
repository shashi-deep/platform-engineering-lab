"""Compare Kubernetes manifests in git with the live objects and print only real drift.

    kubectl get ns,cm,svc,deploy,cronjob -A -l gitops=shop -o json > live.json
    python drift.py desired/ live.json

Exit codes: 0 in sync, 1 drift, 2 bad input. It only reads files and never talks to a cluster.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

MISSING = object()
POD = r"(Deployment|CronJob):.*template\.spec\."
CONTAINER = POD + r"(initC|c)ontainers\[[^]]*\]\."
PROBE = CONTAINER + r"(liveness|readiness|startup)Probe\."

# Set by the API server or a controller. Skipped unless git sets the field too.
SERVER_SET = re.compile(
    r"\w+:status(\..*)?"
    r"|\w+:metadata\.(uid|resourceVersion|generation|creationTimestamp|managedFields)"
    r"|\w+:metadata\.annotations\[kubectl\.kubernetes\.io/last-applied-configuration\]"
    r"|\w+:metadata\.labels\[kubernetes\.io/metadata\.name\]"
    r"|Deployment:metadata\.annotations\[deployment\.kubernetes\.io/revision\]"
    r"|Namespace:spec\.finalizers"
    r"|Service:spec\.(clusterIPs?|ipFamilies|ipFamilyPolicy|ports\[[^]]*\]\.nodePort)"
    rf"|{POD}serviceAccount"  # an old copy of serviceAccountName
)
# Filled in when git leaves the field out. Any other value was put there by someone.
DEFAULTS = [
    (re.compile(pattern), value)
    for pattern, value in [
        (r"Deployment:spec\.progressDeadlineSeconds", 600),
        (r"Deployment:spec\.replicas", 1),
        (r"Deployment:spec\.revisionHistoryLimit", 10),
        (r"Deployment:spec\.strategy\.type", "RollingUpdate"),
        (r"Deployment:spec\.strategy\.rollingUpdate\.max(Surge|Unavailable)", "25%"),
        (r"Service:spec\.allocateLoadBalancerNodePorts", True),
        (r"Service:spec\.(ex|in)ternalTrafficPolicy", "Cluster"),
        (r"Service:spec\.sessionAffinity", "None"),
        (r"Service:spec\.type", "ClusterIP"),
        (r"CronJob:spec\.concurrencyPolicy", "Allow"),
        (r"CronJob:spec\.failedJobsHistoryLimit", 1),
        (r"CronJob:spec\.successfulJobsHistoryLimit", 3),
        (r"CronJob:spec\.suspend", False),
        (POD + r"dnsPolicy", "ClusterFirst"),
        (POD + r"restartPolicy", "Always"),
        (POD + r"schedulerName", "default-scheduler"),
        (POD + r"terminationGracePeriodSeconds", 30),
        (POD + r"volumes\[[^]]*\]\.(configMap|secret|projected|downwardAPI)\.defaultMode", 0o644),
        (CONTAINER + r"env\[[^]]*\]\.valueFrom\.fieldRef\.apiVersion", "v1"),
        (CONTAINER + r"imagePullPolicy", "IfNotPresent"),
        (CONTAINER + r"terminationMessagePath", "/dev/termination-log"),
        (CONTAINER + r"terminationMessagePolicy", "File"),
        (PROBE + r"httpGet\.scheme", "HTTP"),
        (PROBE + r"(timeoutSeconds|successThreshold)", 1),
        (PROBE + r"periodSeconds", 10),
        (PROBE + r"failureThreshold", 3),
        (r"\w+:.*\bports\[[^]]*\]\.protocol", "TCP"),
    ]
]
# The API server does not store false or 0 for these. For any other field, a missing false is drift.
DROPPED_WHEN_ZERO = {
    "hostIPC", "hostNetwork", "hostPID", "hostPort", "initialDelaySeconds", "minReadySeconds",
    "paused", "publishNotReadyAddresses", "readOnly", "stdin", "stdinOnce", "tty",
}  # fmt: skip
# Empty text is stored in these maps. In other fields the API server drops it.
MAP_ENTRY = re.compile(
    r".*\b(data|labels|annotations|selector|matchLabels|nodeSelector)(\.[^.[]+|\[[^]]+\])"
)
# Lists whose items have a name, so that a new order is not a change.
LIST_KEYS = {
    "containers": "name",
    "env": "name",
    "initContainers": "name",
    "ports": "containerPort",
    "volumeMounts": "mountPath",
    "volumes": "name",
}
UNITS = {"": 1, "m": Decimal("0.001"), "k": 10**3, "M": 10**6, "G": 10**9, "T": 10**12}
UNITS |= {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40}


@dataclass(frozen=True)
class Change:
    path: str
    git: object
    live: object


def amount(value) -> object:
    """0.5Gi and 512Mi are the same amount of memory."""
    match = re.fullmatch(r"([0-9.]+)([a-zA-Z]*)", str(value))
    return Decimal(match[1]) * UNITS[match[2]] if match and match[2] in UNITS else value


def item_names(field: str, items: list) -> list[str]:
    names = []
    for item in items:
        if not isinstance(item, dict):
            break
        name = item.get(LIST_KEYS.get(field, ""), item.get("port") if field == "ports" else None)
        protocol = item.get("protocol", "TCP")
        names.append(f"{name}" if protocol == "TCP" else f"{name}/{protocol}")
    unique = len(set(names)) == len(items) and "None" not in names
    return names if unique else [str(index) for index in range(len(items))]


def children(value: dict | list, path: str) -> dict[str, object]:
    """Full path of every direct child, mapped to the child."""
    if isinstance(value, dict):
        return {
            f"{path}[{key}]" if re.search(r"[./]", key) else f"{path}.{key}".lstrip("."): child
            for key, child in value.items()
        }
    names = item_names(path.rpartition(".")[2], value)
    return {f"{path}[{name}]": item for name, item in zip(names, value, strict=True)}


def without_server_fields(kind: str, live, path: str) -> object:
    """What is left of a live value that git does not mention. MISSING means nothing is."""
    if live in ({}, [], None) or SERVER_SET.fullmatch(f"{kind}:{path}"):
        return MISSING
    if any(live == value and rule.fullmatch(f"{kind}:{path}") for rule, value in DEFAULTS):
        return MISSING
    if not isinstance(live, dict | list):
        return live
    kept = [without_server_fields(kind, item, name) for name, item in children(live, path).items()]
    if all(item is MISSING for item in kept):
        return MISSING
    if isinstance(live, list):
        return [item for item in kept if item is not MISSING]
    return {key: item for key, item in zip(live, kept, strict=True) if item is not MISSING}


def is_dropped(git, path: str) -> bool:
    """True if the API server leaves this value out of the live object."""
    if git in (False, 0):
        return path.rpartition(".")[2] in DROPPED_WHEN_ZERO
    if git == "":
        return not MAP_ENTRY.fullmatch(path)
    return not git


def compare(kind: str, git, live, path: str = "") -> list[Change]:
    if git is MISSING or git is None:
        extra = without_server_fields(kind, live, path)
        return [] if extra is MISSING else [Change(path, MISSING, extra)]
    if live is MISSING:
        return [] if is_dropped(git, path) else [Change(path, git, MISSING)]
    if isinstance(git, dict | list) and type(git) is type(live):
        ours, theirs = children(git, path), children(live, path)
        return [
            change
            for name in dict.fromkeys([*ours, *theirs])
            for change in compare(kind, ours.get(name, MISSING), theirs.get(name, MISSING), name)
        ]
    if re.search(r"\.resources\.(requests|limits)\b", path) and amount(git) == amount(live):
        return []
    return [] if git == live else [Change(path, git, live)]


def object_name(item: dict) -> str:
    metadata = item["metadata"]
    return "/".join(filter(None, [item["kind"], metadata.get("namespace"), metadata["name"]]))


def load_desired(folder: Path) -> dict[str, dict]:
    objects = {}
    for file in sorted([*folder.rglob("*.yaml"), *folder.rglob("*.yml")]):
        for item in filter(None, yaml.safe_load_all(file.read_text("utf-8"))):
            for key, text in (item.pop("stringData", None) or {}).items():
                item.setdefault("data", {})[key] = base64.b64encode(text.encode()).decode()
            if item.get("kind") == "Service":
                for port in item.get("spec", {}).get("ports") or []:
                    port.setdefault("targetPort", port["port"])  # as the server does
            name = object_name(item)
            if name in objects:
                raise ValueError(f"{name} is in git twice")
            objects[name] = item
    if not objects:
        raise ValueError(f"no manifests in {folder}")
    return objects


def load_live(file: Path) -> dict[str, dict]:
    return {object_name(item): item for item in json.loads(file.read_text("utf-8-sig"))["items"]}


def show(value, secret: bool) -> str:
    if value is MISSING:
        return "(not set)"
    return "(hidden)" if secret else json.dumps(value)


def report(desired: dict, live: dict, ignore: set[str]) -> Iterator[str]:
    """One block of text per object that has drifted."""
    for name in sorted(desired.keys() | live.keys()):
        if name not in live:
            yield f"MISSING  {name}\n  in git, but not in the cluster"
        elif name not in desired:
            yield f"EXTRA    {name}\n  in the cluster, but not in git"
        else:
            kind = desired[name]["kind"]
            lines = []
            for change in compare(kind, desired[name], live[name]):
                if f"{name}:{change.path}" not in ignore:
                    secret = kind == "Secret" and change.path.startswith("data")
                    lines += [
                        f"  {change.path}",
                        f"    git   {show(change.git, secret)}",
                        f"    live  {show(change.live, secret)}",
                    ]
            if lines:
                yield "\n".join([f"DRIFT    {name}", *lines])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print real drift between git and a cluster")
    parser.add_argument("desired", type=Path)
    parser.add_argument("live", type=Path)
    parser.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="OBJECT:PATH",
        help="a field owned by something else, such as Deployment/shop/web:spec.replicas",
    )
    args = parser.parse_args(argv)
    try:
        desired, live = load_desired(args.desired), load_live(args.live)
        blocks = list(report(desired, live, set(args.ignore)))
    except (AttributeError, KeyError, OSError, TypeError, ValueError, yaml.YAMLError) as error:
        print(f"ERROR    {type(error).__name__}: {error}")
        return 2
    print("\n".join([*blocks, f"{len(blocks)} of {len(desired.keys() | live.keys())} drifted"]))
    return 1 if blocks else 0


if __name__ == "__main__":
    sys.exit(main())
