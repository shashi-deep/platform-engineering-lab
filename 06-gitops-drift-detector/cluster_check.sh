#!/usr/bin/env bash
# Check the detector against a real API server: ./cluster_check.sh OUTPUT_FOLDER
# Needs a throwaway cluster. Refuses to run unless the current context is a kind cluster.
set -euo pipefail
mkdir -p "$1"
out="$(cd "$1" && pwd)"
cd "$(dirname "$0")"

[[ "$(kubectl config current-context)" == kind-* ]] || { echo "not a kind cluster"; exit 2; }

record() { # record NAME [LABEL]
  kubectl get namespaces,configmaps,services,deployments,cronjobs --all-namespaces \
    --selector "gitops=${2:-shop}" --output json > "$out/$1.json"
}
expect() { # expect CODE COMMAND...
  local wanted="$1" code=0
  shift
  "$@" || code=$?
  echo "exit code $code: $*"
  [[ "$code" == "$wanted" ]]
}

kubectl apply --filename desired
kubectl rollout status --namespace shop deployment/web --timeout 90s

echo "=== nothing has been touched"
record clean
expect 0 python drift.py desired "$out/clean.json"

echo "=== fields that the server fills in or drops"
kubectl apply --filename tests/defaults
record defaults defaults
expect 0 python drift.py tests/defaults "$out/defaults.json"

echo "=== a false and an empty text that the server keeps are removed by hand"
kubectl patch deployment defaults --namespace shop --type json --patch \
  '[{"op": "remove", "path": "/spec/template/spec/automountServiceAccountToken"}]'
kubectl patch configmap defaults --namespace shop --patch '{"data": {"EMPTY": null}}'
record removed defaults
expect 1 python drift.py tests/defaults "$out/removed.json"

echo "=== a variable is added by hand"
kubectl set env --namespace shop deployment/web DEBUG=1
expect 0 kubectl diff --filename desired
expect 0 kubectl apply --filename desired
record extra-env
expect 1 python drift.py desired "$out/extra-env.json"

echo "=== more changes by hand"
kubectl scale --namespace shop deployment/web --replicas 5
kubectl patch configmap web-config --namespace shop --patch '{"data": {"LOG_LEVEL": "debug"}}'
kubectl delete cronjob report --namespace shop
kubectl create configmap leftover --namespace shop --from-literal a=b
kubectl label configmap leftover --namespace shop gitops=shop
record drifted
expect 1 python drift.py desired "$out/drifted.json"
