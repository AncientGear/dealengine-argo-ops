#!/usr/bin/env bash
# Install the platform tier of the local lab on the Docker Desktop kind cluster:
# Gateway API CRDs, Traefik (Kubernetes Gateway provider) and Argo CD.
#
# Every platform pod is pinned to the control plane, because the three workers
# are reserved for the dev/staging/prod applications (decision L9). The script
# is idempotent: re-running it upgrades the pinned chart versions in place.
#
# Usage: bootstrap-platform.sh
#   KUBE_CONTEXT  target context (default: docker-desktop)
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-docker-desktop}"
TRAEFIK_CHART_VERSION="43.2.0"
ARGOCD_CHART_VERSION="10.9.6"
# Gateway API Standard channel; Traefik v3.8 (chart 43.2.0) implements v1.7.0.
GATEWAY_API_VERSION="v1.7.0"
GATEWAY_API_URL="https://github.com/kubernetes-sigs/gateway-api/releases/download/${GATEWAY_API_VERSION}/standard-install.yaml"

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
LOCAL="$REPO_ROOT/bootstrap/local"

kc() { kubectl --context "$CONTEXT" "$@"; }

# --- context guard -----------------------------------------------------------
# This lab lives on a local kind cluster. Refuse anything that looks like a real
# cloud cluster, so a stale KUBE_CONTEXT cannot install charts into AWS.
case "$CONTEXT" in
  docker-desktop|kind-*|k3d-*) ;;
  *) echo "refusing context '$CONTEXT': expected a local kind/k3d context" >&2; exit 1 ;;
esac
if ! kubectl config get-contexts "$CONTEXT" >/dev/null 2>&1; then
  echo "context '$CONTEXT' is not in kubeconfig" >&2
  exit 1
fi
kc get nodes >/dev/null

ensure_namespace() {
  if kc get namespace "$1" >/dev/null 2>&1; then
    echo "namespace $1 exists"
  else
    kc create namespace "$1"
    echo "namespace $1 created"
  fi
}

# --- namespaces --------------------------------------------------------------
kc apply -f "$LOCAL/namespaces.yaml"
ensure_namespace argocd
ensure_namespace observability

# --- Gateway API CRDs --------------------------------------------------------
# Server-side apply: the standard bundle is larger than the kubectl
# last-applied-configuration annotation limit.
kc apply --server-side -f "$GATEWAY_API_URL"
for crd in gatewayclasses.gateway.networking.k8s.io gateways.gateway.networking.k8s.io \
           httproutes.gateway.networking.k8s.io; do
  kc wait --for=condition=Established --timeout=60s "crd/$crd"
done

# --- helm repositories -------------------------------------------------------
repo() {
  local name="$1" url="$2"
  if helm repo list -o json 2>/dev/null | grep -q "\"name\":\"$name\""; then
    helm repo update "$name" >/dev/null
  else
    helm repo add "$name" "$url" >/dev/null
  fi
}
repo traefik https://traefik.github.io/charts
repo argo https://argoproj.github.io/argo-helm

# --- Traefik ----------------------------------------------------------------
helm upgrade --install traefik traefik/traefik \
  --kube-context "$CONTEXT" \
  --version "$TRAEFIK_CHART_VERSION" \
  --namespace gateway-system --create-namespace \
  -f "$LOCAL/traefik-values.yaml" \
  --wait --timeout 5m
kc -n gateway-system rollout status deployment/traefik --timeout=180s

# --- Gateways ---------------------------------------------------------------
# Applied after Traefik so the GatewayClass already has a controller.
kc apply -f "$LOCAL/gateway.yaml"

wait_gatewayclass() {
  local name="$1" i
  for i in $(seq 1 60); do
    if [[ "$(kc get gatewayclass "$name" -o jsonpath='{.status.conditions[?(@.type=="Accepted")].status}')" == "True" ]]; then
      echo "gatewayclass $name Accepted"
      return 0
    fi
    sleep 3
  done
  echo "gatewayclass $name was not Accepted; events:" >&2
  kc describe gatewayclass "$name" >&2 || true
  return 1
}

wait_gateway() {
  local name="$1" i
  for i in $(seq 1 60); do
    if [[ "$(kc -n gateway-system get gateway "$name" -o jsonpath='{.status.conditions[?(@.type=="Programmed")].status}')" == "True" ]]; then
      echo "gateway $name Programmed"
      return 0
    fi
    sleep 3
  done
  echo "gateway $name was not Programmed; events:" >&2
  kc -n gateway-system describe gateway "$name" >&2 || true
  return 1
}

wait_gatewayclass traefik
for gateway in gateway-dev gateway-staging gateway-prod; do
  wait_gateway "$gateway"
done

# --- Argo CD ----------------------------------------------------------------
helm upgrade --install argocd argo/argo-cd \
  --kube-context "$CONTEXT" \
  --version "$ARGOCD_CHART_VERSION" \
  --namespace argocd --create-namespace \
  -f "$LOCAL/argocd-values.yaml" \
  --wait --timeout 10m

kc -n argocd rollout status statefulset/argocd-application-controller --timeout=300s
kc -n argocd rollout status deployment/argocd-server --timeout=300s
kc -n argocd rollout status deployment/argocd-repo-server --timeout=300s

# --- status -----------------------------------------------------------------
echo
echo "platform pods:"
kc get pods -n gateway-system -o wide
kc get pods -n argocd -o wide
echo
echo "next steps:"
echo "  scripts/local-lab/seed-secrets.sh"
echo "  kubectl --context $CONTEXT -n argocd port-forward svc/argocd-server 8080:443"
