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

1. Create namespaces from `namespaces.yaml`.
2. Install Traefik and verify its Service name and GatewayClass controller.
3. Apply `gateway.yaml`.
4. Create the three `cloudflared-*` Secrets out of band, replacing the
   placeholders; never commit real tunnel tokens.
5. Apply `cloudflared.yaml`.
6. Apply the local Argo Applications only after their image digests have been
   populated by a successful local delivery promotion.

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
