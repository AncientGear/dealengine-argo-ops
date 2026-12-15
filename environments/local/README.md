# Local GitOps environments

These values are the local counterpart to the AWS `dev`, `staging`, and `prod`
environments. They use Floci ECR and a local Gateway API controller; they do
not use the AWS Load Balancer Controller, ACM, RDS CA bundles,
or TargetGroupConfiguration.

The committed `image.digest` fields are intentionally empty until the local
publication workflow has pushed a tested image. A promotion must replace the
empty digest with the exact Floci manifest digest before Argo CD syncs an
Application. Never replace it with a mutable tag.

The three hostnames are exposed by separate Cloudflare Tunnels:

- `dev.dealengine.saul-tzakum.tech`
- `staging.dealengine.saul-tzakum.tech`
- `prod.dealengine.saul-tzakum.tech`

Create `backend-runtime` in each application namespace out of band. Do not
commit its database URL or token secret.
