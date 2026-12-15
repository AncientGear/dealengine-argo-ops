#!/usr/bin/env bash
# Create per-environment database and backend Secrets with random values.
# Existing Secrets are kept: rotating POSTGRES_PASSWORD after the database
# was initialised would lock the backend out. Values never touch Git.
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-docker-desktop}"
ENVS=(${*:-dev staging prod})

kc() { kubectl --context "$CONTEXT" "$@"; }
random() { openssl rand -hex "$1"; }

for env in "${ENVS[@]}"; do
  case "$env" in dev|staging|prod) ;; *) echo "unknown env $env" >&2; exit 1 ;; esac
  ns="backend-$env"
  kc get namespace "$ns" >/dev/null

  if kc -n "$ns" get secret postgres-auth >/dev/null 2>&1; then
    echo "$ns/postgres-auth exists, kept"
    password="$(kc -n "$ns" get secret postgres-auth -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d)"
  else
    password="$(random 24)"
    kc -n "$ns" create secret generic postgres-auth \
      --from-literal=POSTGRES_USER=app \
      --from-literal=POSTGRES_PASSWORD="$password" \
      --from-literal=POSTGRES_DB=tickets
    echo "$ns/postgres-auth created"
  fi

  if kc -n "$ns" get secret backend-runtime >/dev/null 2>&1; then
    echo "$ns/backend-runtime exists, kept"
  else
    kc -n "$ns" create secret generic backend-runtime \
      --from-literal=DATABASE_URL="postgres://app:$password@postgres.$ns.svc.cluster.local:5432/tickets?sslmode=disable" \
      --from-literal=TOKEN_SECRET="$(random 32)"
    echo "$ns/backend-runtime created"
  fi
done
