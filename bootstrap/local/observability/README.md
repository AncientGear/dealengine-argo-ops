# Local metrics and logs

Laboratory only: install before syncing local backend Applications:

```sh
kubectl apply -f bootstrap/local/observability/stack.yaml
kubectl apply -f bootstrap/local/observability/logs.yaml
kubectl -n observability rollout status deployment/prometheus
kubectl -n observability rollout status deployment/loki
kubectl -n observability rollout status daemonset/fluent-bit
kubectl -n observability port-forward service/prometheus 9090:9090
# In another terminal:
kubectl -n observability port-forward service/loki 3100:3100
```

No Helm dependency or Prometheus Operator CRDs required. The equivalent of
ServiceMonitors is Prometheus Kubernetes endpoint discovery restricted to
backend-dev, backend-staging and backend-prod, keeping only annotated Services
and their named HTTP endpoints. Local backend values opt in; shared defaults
are off. `/metrics` uses the existing backend HTTP container/Service port,
not a second listener. Endpoint discovery uses the resolved target port, so
Service port 80 correctly scrapes container port 8080. Prometheus attaches
namespace, environment and pod labels. Inspect `/targets` and query
`up{job="local-backends"}`; after traffic, inspect application metric names.
No frontend metrics endpoint is assumed.

Fluent Bit runs on every node, reads CRI/Docker stdout/stderr logs under
`/var/log/containers` (following links into `/var/log/pods`), and forwards only
backend/frontend dev, staging and prod namespaces to Loki. It does not collect
arbitrary in-container files. The filename label identifies namespace, pod and
container without Kubernetes API privileges. Query logs, for example:

```sh
curl -G http://localhost:3100/loki/api/v1/query_range \
  --data-urlencode 'query={job="local-containers",filename=~".*_backend-dev_.*"}'
```

## Boundaries and limitations

- S1: no AWS values changed; annotation emission is opt-in.
- S2: metrics and centralized container logs cover all three local environments.
- S6: metrics retain environment labels; logs retain namespace in filename.
  Monitoring is shared infrastructure, not a tenant isolation boundary.
- S7: this is not production observability equivalence. No HA, TLS, auth,
  alerting, dashboard provisioning, durable storage or delivery guarantee.
- Prometheus and Loki use emptyDir. Pod replacement or cluster removal loses
  data; 24h retention is configured but is not a disk quota. Fluent Bit buffers
  are capped at 100M and ephemeral; restarts may replay logs or lose backlog.
- Host log mounts assume standard kind/k3d Linux node layouts and require
  root read access. Restricted Pod Security policies may reject the collector.
  Validate on the actual runtime; desktop host logs are not mounted.
- Services are ClusterIP only. Do not publish them through Gateway or tunnel.
  Loki has authentication disabled solely for this private laboratory.
- No credentials are committed. Prometheus uses a projected Kubernetes service
  account token at runtime for read-only discovery; Fluent Bit needs no token.
  Application logs must not contain credentials or personal data; there is no
  content redaction here. Filename labels trade cardinality for simple queries.
- Pinned image tags need initial registry access and runtime architecture
  verification (including ARM64); these offline checks do not pull images.

Run `python3 scripts/tests/local-observability.py` for offline rendering checks
(requires Helm and PyYAML). Live scrape, ingestion, image availability and
runtime configuration validation remain cluster checks.
