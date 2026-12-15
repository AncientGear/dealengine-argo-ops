# Local Kubernetes edge

This bootstrap replaces the AWS Load Balancer Controller and ALB only for the
local laboratory. It keeps the Gateway API and HTTPRoute contract used by the
application charts.

## Prerequisites

- A local Kubernetes cluster such as kind or k3d.
- Gateway API CRDs.
- Traefik installed with its Kubernetes Gateway provider enabled and a Service
  named `traefik` in `gateway-system`.
- Floci ECR reachable by the cluster container runtime. A `localhost` registry
  URI from the host is not automatically reachable from a Kubernetes node.
- Three Cloudflare-managed tunnels with public hostnames routed to:
  `http://traefik.gateway-system.svc.cluster.local:80`.

Install the Gateway API CRDs with the existing script, selecting the explicit
local Kubernetes context. Install Traefik separately; its chart and version
are intentionally not owned by the AWS Terraform modules.

## Bootstrap order

Everything runs on the existing Docker Desktop kind cluster
(`--context docker-desktop`). The scripts default to it and refuse any context
that is not local, so a stale `KUBE_CONTEXT` cannot reach AWS.

Run from the `argo-ops` directory, in this order:

```bash
scripts/local-lab/bootstrap-nodes.sh     # label + taint one worker per environment
scripts/local-lab/bootstrap-platform.sh  # Gateway API CRDs, Traefik, Gateways, Argo CD
scripts/local-lab/seed-secrets.sh        # postgres-auth and backend-runtime per env
```

1. `bootstrap-nodes.sh` is first because every later workload is scheduled by
   `nodeSelector`/`taint`; it maps the three workers to `dev`, `staging` and
   `prod`. It is idempotent and fails if the worker count is not three.
2. `bootstrap-platform.sh` creates the namespaces in `namespaces.yaml` plus
   `argocd` and `observability`, applies the pinned Gateway API standard CRDs
   (`GATEWAY_API_VERSION`, currently v1.7.0, the version the pinned Traefik
   implements), installs the pinned Traefik chart with the Kubernetes Gateway
   provider, applies `gateway.yaml`, waits for the `traefik` GatewayClass to be
   `Accepted` and the three Gateways to be `Programmed`, then installs the
   pinned Argo CD chart. It is idempotent: re-running upgrades the pinned chart
   versions in place.
3. `seed-secrets.sh` creates the per-environment `postgres-auth` and
   `backend-runtime` Secrets with random values. It never prints them and never
   rotates an existing password.
4. Create the three `cloudflared-*` Secrets out of band, replacing the
   placeholders; never commit real tunnel tokens.
5. Apply `cloudflared.yaml`.
6. Apply the local Argo Applications only after their image tags have been
   published by a successful local delivery promotion.

## Platform placement

All platform pods (Traefik and every Argo CD component) run on the control
plane, as decided in L9. The control plane carries the
`node-role.kubernetes.io/control-plane:NoSchedule` taint, so both
`bootstrap/local/traefik-values.yaml` and `bootstrap/local/argocd-values.yaml`
set `nodeSelector: {node-role.kubernetes.io/control-plane: ""}` and the matching
`Exists` toleration. The three workers keep only application pods, which keeps
the per-environment node pressure predictable and leaves the control plane
small: the Docker Desktop VM has about 4.6 GiB of RAM, so the values files pin
minimal CPU/memory requests and disable the components the lab does not use
(Dex, notifications; the ApplicationSet controller stays at zero replicas).

`scripts/tests/local-platform.py` renders both pinned charts offline and fails
if any platform workload loses the control-plane selector or toleration, if a
container loses its resource requests, or if `gateway.yaml` stops matching the
Traefik entrypoint port.

Argo CD is installed with a ClusterIP Service. Reach the UI and the API through
a port-forward:

```bash
kubectl --context docker-desktop -n argocd port-forward svc/argocd-server 8080:443
# The initial password is stored in Secret argocd-initial-admin-secret:
#   print it, or copy it without echoing it:
kubectl --context docker-desktop -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath='{.data.password}' | base64 -d | pbcopy
```

The Gateway listener port is `8000`, not `80`. Traefik derives one entrypoint
per Gateway listener port and binds it inside its own container, which runs as
the non-root user 65532; the Traefik Service keeps port `80` and targets that
entrypoint, so `port-forward svc/traefik 8080:80` still reaches the Gateways.

Cloudflare terminates public TLS at the edge. The tunnel origin is HTTP inside
the local cluster; this is a laboratory edge path and is not equivalent to
ACM plus an AWS ALB listener.

## Local image delivery

Register one trusted GitHub Actions self-hosted runner with labels
`self-hosted`, `linux`, and `local-delivery`. Keep it on the same Docker
network as Floci and the local Kubernetes runtime. Configure the backend
repository variables as follows:

```text
FLOCI_ENDPOINT_URL=http://localhost:4566
FLOCI_REGISTRY=000000000000.dkr.ecr.us-east-2.localhost:4566
FLOCI_REPOSITORY=deal-engine/backend
FLOCI_REGION=us-east-2
```

The backend workflow also needs the laboratory `FLOCI_ACCESS_KEY_ID` and
`FLOCI_SECRET_ACCESS_KEY` secrets. The frontend workflow accepts the equivalent
endpoint, registry, repository, platform, and region as manual inputs. These
are emulator credentials, not AWS OIDC credentials. Create immutable Floci
repositories for `deal-engine/backend` and `deal-engine/frontend` before
publishing.

After publication, run the matching `Propose local GitOps promotion` workflow
with the returned manifest digest. Promote the same digest to `dev`, then
`staging`, then `prod`; do not rebuild or promote a mutable tag.
