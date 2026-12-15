#!/usr/bin/env bash
# Side-load one local image into every node of the Docker Desktop kind
# cluster (what `kind load docker-image` does). Node containers are hidden
# from `docker ps` but reachable by name with `docker exec`.
#
# Usage: load-image.sh <repository>:<tag>
# The tag must be <run_id>-<attempt>; charts use imagePullPolicy Never, so a
# node without the image fails with ErrImageNeverPull instead of pulling.
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-docker-desktop}"
image="${1:?usage: load-image.sh <repository>:<tag>}"

if [[ ! "$image" =~ :[0-9]+-[0-9]+$ ]]; then
  echo "tag must be <run_id>-<attempt>: $image" >&2
  exit 1
fi
docker image inspect "$image" >/dev/null

mapfile -t nodes < <(kubectl --context "$CONTEXT" get nodes \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}')
[[ ${#nodes[@]} -gt 0 ]] || { echo "no nodes in $CONTEXT" >&2; exit 1; }

archive="$(mktemp)"
trap 'rm -f "$archive"' EXIT
docker save "$image" -o "$archive"

for node in "${nodes[@]}"; do
  docker exec -i "$node" ctr --namespace k8s.io images import - < "$archive" >/dev/null
  # Capture first: grep -q under pipefail can turn ctr's SIGPIPE into a failure.
  listing="$(docker exec "$node" ctr --namespace k8s.io images ls -q)"
  grep -qxF -e "docker.io/$image" -e "$image" <<<"$listing" || { echo "$node: $image missing" >&2; exit 1; }
  echo "$node: loaded $image"
done
