# 06: GitOps drift detector

A tool that compares Kubernetes manifests in git with the live objects and prints what a person or another
tool changed. A plain diff cannot show that, because the API server adds many fields that git never had. This
tool knows those fields and leaves them out.

## Run it

```
uv run python demo.py          # uses recorded objects, needs no cluster
uv run pytest -q .
```

With a cluster:

```
kubectl get ns,cm,svc,deploy,cronjob -A -l gitops=shop -o json > live.json
python drift.py desired/ live.json
```

It exits 0 in sync, 1 on drift, 2 on bad input. It reads two files and never writes to a cluster.

## Output

The live objects were recorded from Kubernetes 1.37 in [kind](https://kind.sigs.k8s.io/) by
`cluster_check.sh`. The manifests are invented and run only the pause image.

```
=== 1. Nobody has touched the cluster. A plain text diff:
114 changed lines

=== 2. The same objects through the detector:
0 of 5 drifted

=== 3. After some changes by hand. A plain text diff: 128 lines
The detector:
EXTRA    ConfigMap/shop/leftover
  in the cluster, but not in git
DRIFT    ConfigMap/shop/web-config
  data.LOG_LEVEL
    git   "info"
    live  "debug"
MISSING  CronJob/shop/report
  in git, but not in the cluster
DRIFT    Deployment/shop/web
  spec.replicas
    git   2
    live  5
  spec.template.spec.containers[web].env[DEBUG]
    git   (not set)
    live  {"name": "DEBUG", "value": "1"}
4 of 6 drifted
```

## What kubectl diff does not show

CI repeats this on a new cluster. After `kubectl set env deployment/web DEBUG=1`, the default
`kubectl diff -f desired` exits 0 and prints nothing. `kubectl apply` exits 0 too, and the variable
stays. The detector reports it.

Apply works this way by design. It
[keeps fields that the manifest never set](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/declarative-config/#merge-patch-calculation),
so that an autoscaler can own `replicas`, for example. `kubectl diff` shows what apply would change. This
tool also shows what is running and is not in git.

## How it works

- Every live field is either in git, set by the server, a known default, or drift. A field that the
  tool does not know counts as drift, so a default missing from its tables gives a false report.
- A default counts only with its default value. `imagePullPolicy: IfNotPresent` is ignored, `Never`
  is reported.
- Containers, variables, ports and volumes are matched by name, so a new order is not a change. The
  order of `args` still matters.
- `0.5Gi` and `512Mi` are the same amount.
- The server does not store `false` or `0` for fields such as `hostNetwork`. For other fields, such as
  `allowPrivilegeEscalation: false`, a missing value is reported.
- Secret values are never printed, only the name of the key that differs.
- `--ignore Deployment/shop/web:spec.replicas` accepts a field that something else owns.

## Limits

- The table of defaults covers the common fields of Deployment, Service, ConfigMap, Secret, CronJob and
  Namespace. Defaults of other kinds and fields are reported as drift until they are added.
- The manifests must set `metadata.namespace`. Without it, an object is reported as missing in the cluster and
  as extra in git.
- With a `latest` tag the server picks `imagePullPolicy: Always`, which is reported unless git sets it.
- An extra object is found only if it has the label that the `kubectl get` command selects.
- Objects are matched by kind, namespace and name, not by API group.
- It does not say who made a change. `metadata.managedFields` could, and is not read here.

[Argo CD](https://argo-cd.readthedocs.io/en/stable/user-guide/diffing/) and
[Flux](https://fluxcd.io/flux/components/kustomize/kustomizations/) watch a cluster all the time and can also
revert the changes.
