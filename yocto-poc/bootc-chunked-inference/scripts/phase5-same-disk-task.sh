#!/usr/bin/env bash
# Tekton-side artifact gate, transfer, and exact run-scoped EC2 invocation.
set -euo pipefail

repo=${1:?repository checkout required}
source_run_id=${2:?source artifact run id required}
target_run_id=${3:?target artifact run id required}
artifacts_root=${4:?artifacts workspace required}
evidence_root=${5:?evidence workspace required}
output_subdir=${6:?output subdirectory required}
image_basename=${7:?image basename required}
task_run_id=${8:?TaskRun name required}
host=${9:?deployment host required}
user=${10:?deployment user required}
source_release=${11:?source release required}
target_release=${12:?target release required}
source_model_sha=${13:?source model SHA required}
target_model_sha=${14:?target model SHA required}
source_manifest_sha=${15:?source manifest SHA required}
target_manifest_sha=${16:?target manifest SHA required}
source_digest=${17:?source OCI manifest digest required}
target_digest=${18:?target OCI manifest digest required}
platform=${19:?expected platform required}
format=${20:?model format required}
registry_image=${21:?pinned registry image required}
result_path=${22:?Tekton result path required}

for id in "$source_run_id" "$target_run_id" "$task_run_id"; do
  [[ "$id" =~ ^[a-z0-9][a-z0-9.-]*$ ]] || { echo "unsafe run id: $id" >&2; exit 2; }
done
[[ "$source_run_id" != "$target_run_id" && "$source_digest" != "$target_digest" ]] || {
  echo "source and target must identify distinct retained builds" >&2; exit 2;
}
[[ "$host" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "invalid deployment host" >&2; exit 2; }
[[ "$user" =~ ^[A-Za-z_][A-Za-z0-9_-]*$ ]] || { echo "invalid deployment user" >&2; exit 2; }
[[ "$output_subdir" =~ ^[A-Za-z0-9._/-]+$ && "$output_subdir" != /* && "$output_subdir" != *..* ]] || {
  echo "unsafe output subdirectory" >&2; exit 2;
}
[[ "$image_basename" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid image basename" >&2; exit 2; }
[[ "$source_release" =~ ^anomalynet-[A-Za-z0-9._-]+$ && "$target_release" =~ ^anomalynet-[A-Za-z0-9._-]+$ ]] || {
  echo "invalid release" >&2; exit 2;
}
for hash in "$source_model_sha" "$target_model_sha" "$source_manifest_sha" "$target_manifest_sha"; do
  [[ "$hash" =~ ^[0-9a-f]{64}$ ]] || { echo "invalid model or manifest SHA-256" >&2; exit 2; }
done
for digest in "$source_digest" "$target_digest"; do
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "invalid OCI manifest digest" >&2; exit 2; }
done
[[ "$registry_image" =~ ^[A-Za-z0-9.:/_-]+@sha256:[0-9a-f]{64}$ ]] || {
  echo "registry image must be pinned by digest" >&2; exit 2;
}
[[ "$platform" == linux/amd64 && "$format" == json-anomalynet ]] || {
  echo "same-disk lifecycle harness supports only linux/amd64 json-anomalynet" >&2; exit 2;
}

source_dir="$artifacts_root/$output_subdir/$source_run_id"
target_dir="$artifacts_root/$output_subdir/$target_run_id"
source_layout="$source_dir/$image_basename-hybrid.oci"
target_layout="$target_dir/$image_basename-hybrid.oci"
test -f "$source_layout/index.json"
test -f "$target_layout/index.json"
test -f "$source_dir/artifact-validation.json"
test -f "$target_dir/artifact-validation.json"
test -f "$repo/scripts/validate-oci-model.py"
test -f "$repo/scripts/same-disk-rollback-check.py"
test -f "$repo/scripts/fedora-direct-qemu-install-verify.sh"

validate_artifact() {
  local layout=$1 release=$2 model_sha=$3 manifest_sha=$4 digest=$5 validation=$6 archived=$7
  python3 "$repo/scripts/validate-oci-model.py" "$layout" "$release" "$model_sha" "$manifest_sha" \
    --platform "$platform" --format "$format" > "$validation"
  python3 - "$validation" "$archived" "$release" "$model_sha" "$manifest_sha" "$digest" <<'PY'
import json, pathlib, sys
path, archived, release, model_sha, manifest_sha, digest = sys.argv[1:]
data = json.loads(pathlib.Path(path).read_text())
assert data == json.loads(pathlib.Path(archived).read_text()), "archived artifact identity differs"
assert data.get("release") == release, data
assert data.get("platform") == "linux/amd64", data
assert data.get("model_sha256") == model_sha, data
assert data.get("model_manifest_sha256") == manifest_sha, data
assert data.get("oci_manifest_digest") == digest, data
PY
}

evidence="$evidence_root/$task_run_id"
mkdir "$evidence"
validate_artifact "$source_layout" "$source_release" "$source_model_sha" \
  "$source_manifest_sha" "$source_digest" "$evidence/source-validation.json" "$source_dir/artifact-validation.json"
validate_artifact "$target_layout" "$target_release" "$target_model_sha" \
  "$target_manifest_sha" "$target_digest" "$evidence/target-validation.json" "$target_dir/artifact-validation.json"

secret=/var/run/anomalynet-vm-ssh
test -s "$secret/privateKey"
test -s "$secret/knownHosts"
ssh_tmp=$(mktemp -d)
key="$ssh_tmp/key"
known_hosts="$ssh_tmp/known_hosts"
trap 'rm -f -- "$key" "$known_hosts"; rmdir -- "$ssh_tmp"' EXIT
install -m 600 "$secret/privateKey" "$key"
install -m 600 "$secret/knownHosts" "$known_hosts"
ssh_opts=(-i "$key" -o BatchMode=yes -o ConnectTimeout=10 \
  -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$known_hosts")
target="$user@$host"
remote="/var/tmp/anomalynet-qemu-$task_run_id"
ssh "${ssh_opts[@]}" "$target" "umask 077; mkdir '$remote' && mkdir '$remote/source-oci' '$remote/target-oci' '$remote/scripts'"
tar -C "$source_layout" -cf - . | ssh "${ssh_opts[@]}" "$target" "tar -C '$remote/source-oci' -xf -"
tar -C "$target_layout" -cf - . | ssh "${ssh_opts[@]}" "$target" "tar -C '$remote/target-oci' -xf -"
scp "${ssh_opts[@]}" \
  "$repo/scripts/same-disk-rollback-check.py" \
  "$repo/scripts/fedora-direct-qemu-install-verify.sh" \
  "$repo/scripts/validate-oci-model.py" "$target:$remote/scripts/"

command=(python3 "$remote/scripts/same-disk-rollback-check.py"
  --work-dir "$remote/work" --source-layout "$remote/source-oci" --target-layout "$remote/target-oci"
  --source-release "$source_release" --target-release "$target_release"
  --source-model-sha256 "$source_model_sha" --target-model-sha256 "$target_model_sha"
  --source-manifest-sha256 "$source_manifest_sha" --target-manifest-sha256 "$target_manifest_sha"
  --source-digest "$source_digest" --target-digest "$target_digest"
  --registry-image "$registry_image" --installer "$remote/scripts/fedora-direct-qemu-install-verify.sh"
  --validator "$remote/scripts/validate-oci-model.py")
set +e
ssh "${ssh_opts[@]}" "$target" "$(printf '%q ' "${command[@]}")" \
  > "$evidence/remote-run.log" 2>&1
rc=$?
set -e
evidence_rc=0
ssh "${ssh_opts[@]}" "$target" "tar -C '$remote/work/evidence' -cf - ." \
  | tar -C "$evidence" -xf - || evidence_rc=$?
cat "$evidence/remote-run.log"
if [[ "$rc" -ne 0 ]]; then
  echo "same-disk lifecycle failed; exact remote run retained at $remote" >&2
  exit "$rc"
fi
test "$evidence_rc" -eq 0
test -s "$evidence/results.json"
python3 - "$evidence/results.json" "$source_digest" "$target_digest" <<'PY' > "$evidence/lifecycle-summary.json"
import json, pathlib, sys
data = json.loads(pathlib.Path(sys.argv[1]).read_text())
assert data.get("result") == "passed", data
assert [boot.get("expected_digest") for boot in data.get("boots", [])] == [sys.argv[2], sys.argv[3], sys.argv[2]], data
print(json.dumps({"result": data["result"], "run_id": data["run_id"],
                  "source_digest": data["source"]["digest"],
                  "target_digest": data["target"]["digest"],
                  "boot_phases": [boot["phase"] for boot in data["boots"]],
                  "switch_exit_code": data["commands"]["switch"]["exit_code"],
                  "rollback_exit_code": data["commands"]["rollback"]["exit_code"]}, sort_keys=True))
PY
cat "$evidence/lifecycle-summary.json" > "$result_path"
ssh "${ssh_opts[@]}" "$target" "rm -rf -- '$remote'"
echo "same disposable disk v3 -> digest-pinned v4 -> v3 rollback: PASS"
