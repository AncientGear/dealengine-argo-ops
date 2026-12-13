#!/usr/bin/env bash
# Pin one worker node per environment: label for nodeSelector, taint so that
# nothing else lands there unless it tolerates the taint. Idempotent.
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-docker-desktop}"
ENVS=(dev staging prod)
KEY=deal-engine.io/env

kc() { kubectl --context "$CONTEXT" "$@"; }

mapfile -t workers < <(kc get nodes -l '!node-role.kubernetes.io/control-plane' \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}' | sort)

if [[ ${#workers[@]} -ne ${#ENVS[@]} ]]; then
  echo "expected ${#ENVS[@]} worker nodes in $CONTEXT, found ${#workers[@]}" >&2
  exit 1
fi

for i in "${!ENVS[@]}"; do
  env="${ENVS[$i]}" node="${workers[$i]}"
  kc label node "$node" "$KEY=$env" --overwrite
  kc taint node "$node" "$KEY=$env:NoSchedule" --overwrite
  echo "$node -> $env"
done
