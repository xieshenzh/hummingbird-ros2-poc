#!/usr/bin/env bash
# Transfer one validated split pairing test to the dedicated x86_64 QEMU host.
set -euo pipefail

repo=${1:?source checkout required}
runtime=${2:?runtime layout required}
models=${3:?model output directory required}
pairings=${4:?pairing directory required}
evidence=${5:?new evidence directory required}
run=${6:?TaskRun name required}
host=${7:?verification host required}
user=${8:?verification user required}
registry=${9:?pinned registry image required}
secret=${10:?SSH secret directory required}

[[ "$run" =~ ^[a-z0-9][a-z0-9.-]*$ && "$host" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ && "$user" =~ ^[a-z_][a-z0-9_-]*$ ]]
[[ "$registry" =~ ^[a-zA-Z0-9._:/-]+@sha256:[0-9a-f]{64}$ ]]
mkdir "$evidence"
python3 "$repo/scripts/validate-runtime-oci.py" "$runtime" > "$evidence/runtime-validation.json"
python3 - "$repo" "$models" "$pairings" "$evidence" <<'PY'
import importlib.util
import json
from pathlib import Path
import sys

repo, models, pairings, evidence = map(Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location('oci', repo / 'scripts/model-oci.py')
oci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oci)
runtime = json.loads((evidence / 'runtime-validation.json').read_text())
for version in ('v3', 'v4'):
    pairing = oci.load_pairing(pairings / (version + '.json'))
    if pairing['runtime_digest'] != runtime['oci_manifest_digest'] or pairing['release'] != 'anomalynet-' + version:
        raise ValueError('supplied pairing does not match the requested runtime and model release')
    digest, _ = oci.inspect(models / (version + '.oci'), pairing['release'], pairing['model_sha256'],
                            pairing['model_manifest_sha256'], expected_digest=pairing['model_digest'])
    (evidence / (version + '-pairing.json')).write_bytes(oci.encode(pairing))
PY

ssh_dir=$(mktemp -d)
key="$ssh_dir/key"
known="$ssh_dir/known_hosts"
trap 'rm -f -- "$key" "$known"; rmdir -- "$ssh_dir"' EXIT
install -m 600 "$secret/privateKey" "$key"
install -m 600 "$secret/knownHosts" "$known"
options=(-i "$key" -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=20 \
         -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$known")
target="$user@$host"
remote="/var/tmp/anomalynet-qemu-$run"
ssh "${options[@]}" "$target" "umask 077; mkdir '$remote' && mkdir '$remote/runtime' '$remote/v3.oci' '$remote/v4.oci' '$remote/scripts'"
tar -C "$runtime" -cf - . | ssh "${options[@]}" "$target" "tar -C '$remote/runtime' -xf -"
for version in v3 v4; do
  tar -C "$models/$version.oci" -cf - . | ssh "${options[@]}" "$target" "tar -C '$remote/$version.oci' -xf -"
done
scp "${options[@]}" "$pairings/"{v3,v4}.json "$target:$remote/"
scp "${options[@]}" "$repo/scripts/"{model-lifecycle-check.py,same-disk-rollback-check.py,fedora-direct-qemu-install-verify.sh,model-oci.py,validate-oci-model.py,validate-runtime-oci.py} "$target:$remote/scripts/"

rc=0
ssh "${options[@]}" "$target" "python3 '$remote/scripts/model-lifecycle-check.py' --work-dir '$remote/work' --runtime-layout '$remote/runtime' --v3-layout '$remote/v3.oci' --v4-layout '$remote/v4.oci' --v3-pairing '$remote/v3.json' --v4-pairing '$remote/v4.json' --registry-image '$registry'" > "$evidence/remote-run.log" 2>&1 || rc=$?
archive_rc=0
ssh "${options[@]}" "$target" "tar -C '$remote/work/evidence' -cf - ." | tar -C "$evidence" -xf - || archive_rc=$?
cat "$evidence/remote-run.log"
if (( rc || archive_rc )); then
  echo "Split lifecycle failed; retained the exact remote run at $remote" >&2
  exit 1
fi
python3 - "$evidence/results.json" <<'PY'
import json
from pathlib import Path
import sys

data = json.loads(Path(sys.argv[1]).read_text())
assert data['result'] == 'passed' and data['registry_removed_before_rollback']
assert [entry['phase'] for entry in data['observations']] == [
    'initial', 'after-rejection', 'updated', 'offline-rollback']
PY
ssh "${options[@]}" "$target" "rm -rf -- '$remote'"
