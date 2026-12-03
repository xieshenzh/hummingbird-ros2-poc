#!/usr/bin/env bash
set -euo pipefail

namespace=${1:?usage: $0 <dedicated-namespace>}
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
helper="$script_dir/fedora-direct-qemu-install-verify.sh"
name=anomalynet-v4-qemu-helper
owner=opencode-anomalynet-v4-smoke

command -v oc >/dev/null || { echo "missing required command: oc" >&2; exit 2; }
test -f "$helper"

existing_name=$(oc -n "$namespace" get configmap "$name" --ignore-not-found \
  -o jsonpath='{.metadata.name}')
if [[ -n "$existing_name" ]]; then
  existing_owner=$(oc -n "$namespace" get configmap "$name" \
    -o jsonpath='{.metadata.labels.hummingbird\.io/owner}')
  if [[ "$existing_owner" != "$owner" ]]; then
    echo "refusing to modify existing ConfigMap with owner '$existing_owner'" >&2
    exit 2
  fi
fi

manifest=$(mktemp "${TMPDIR:-/tmp}/anomalynet-qemu-helper.XXXXXX.json")
trap 'rm -f "$manifest"' EXIT
oc -n "$namespace" create configmap "$name" \
  --from-file=fedora-direct-qemu-install-verify.sh="$helper" \
  --dry-run=client -o json \
| python3 -c 'import json,sys; d=json.load(sys.stdin); d["metadata"]["labels"]={"app.kubernetes.io/part-of":"anomalynet-v4-cloud-smoke","hummingbird.io/owner":"opencode-anomalynet-v4-smoke"}; json.dump(d,sys.stdout)' \
> "$manifest"
oc -n "$namespace" apply --dry-run=server -f "$manifest"
oc -n "$namespace" apply -f "$manifest"
