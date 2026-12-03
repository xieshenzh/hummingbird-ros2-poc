#!/usr/bin/env bash
# Reproducible per-run KAS/BitBake build used by the Phase 4 Tekton Pipeline.
set -euo pipefail

source_run=${1:?source run directory required}
output_root=${2:?output workspace path required}
cache_root=${3:?cache workspace path required}
run_id=${4:?PipelineRun name required}
builder_image=${5:?builder image required}
release=${6:?model release required}
model_sha=${7:?model SHA-256 required}
manifest_sha=${8:?manifest SHA-256 required}
platform=${9:?OCI platform required}
model_format=${10:?model format required}
kas_config=${11:?KAS config path required}
machine=${12:?machine required}
image_target=${13:?image target required}
image_basename=${14:?image basename required}
output_subdir=${15:?output subdirectory required}
poky_commit=${16:?pinned Poky commit required}

repo_dir="$source_run/repo/yocto-poc/bootc-chunked-inference"
test -d "$repo_dir"
cd "$repo_dir"
for tool in git python3 kas buildah chunkah ostree ostree-encap skopeo; do
  command -v "$tool" >/dev/null || { echo "missing build tool: $tool" >&2; exit 20; }
done
[[ "$builder_image" =~ @sha256:([0-9a-f]{64})$ ]] || {
  echo "yocto-builder-image must be pinned by sha256 digest" >&2; exit 21;
}
build_tools_id="sha256:${BASH_REMATCH[1]}"
test -x /usr/local/libexec/chunked-bootc-skopeo-static
[[ "$kas_config" =~ ^kas/[A-Za-z0-9._/-]+\.yaml$ && "$kas_config" != *..* ]] || {
  echo "kas-config must be a safe repository-relative KAS yaml path" >&2; exit 22;
}
[[ "$machine" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "invalid machine" >&2; exit 23; }
[[ "$image_target" =~ ^[A-Za-z0-9_-]+$ && "$image_basename" =~ ^[A-Za-z0-9._-]+$ ]] || {
  echo "invalid image target or basename" >&2; exit 24;
}
[[ "$output_subdir" =~ ^[A-Za-z0-9._/-]+$ && "$output_subdir" != /* && "$output_subdir" != *..* ]] || {
  echo "output subdirectory must be a safe relative path" >&2; exit 25;
}
[[ "$release" =~ ^anomalynet-[A-Za-z0-9._-]+$ ]] || { echo "invalid release" >&2; exit 26; }
[[ "$model_sha" =~ ^[0-9a-f]{64}$ && "$manifest_sha" =~ ^[0-9a-f]{64}$ ]] || {
  echo "invalid model/manifest SHA-256" >&2; exit 27;
}
case "$platform" in
  linux/amd64) expected_arch=x86_64 ;;
  linux/arm64) expected_arch=aarch64 ;;
  *) echo "unsupported OCI platform: $platform" >&2; exit 28 ;;
esac

run_dir="$output_root/$output_subdir/$run_id"
mkdir -p "$output_root/$output_subdir" "$cache_root/downloads" "$cache_root/sstate-cache"
mkdir "$run_dir"
export KAS_WORK_DIR="$run_dir/kas-work"
export KAS_BUILD_DIR="$KAS_WORK_DIR/build"
mkdir -p "$KAS_WORK_DIR"
kas_file="$repo_dir/$kas_config"
test -f "$kas_file"
overlay_rel=".tekton/phase4-$run_id.yaml"
overlay="$repo_dir/$overlay_rel"
python3 "$repo_dir/scripts/render-phase4-kas-config.py" \
  --machine "$machine" --image-target "$image_target" \
  --image-basename "$image_basename" --model-release "$release" \
  --model-format "$model_format" --build-tools-id "$build_tools_id" --poky-commit "$poky_commit" \
  --cache-dir "$cache_root" --deploy-dir "$run_dir/deploy" --output "$overlay"
cp "$overlay" "$run_dir/kas-overlay.yaml"
kas_config_set="$kas_config:$overlay_rel"
cp -a "$repo_dir/meta-chunked-bootc" "$KAS_WORK_DIR/meta-chunked-bootc"
kas checkout "$kas_config_set"
actual_poky_commit=$(git -C "$KAS_WORK_DIR/poky" rev-parse HEAD)
test "$actual_poky_commit" = "$poky_commit"
printf '%s\n' "$actual_poky_commit" > "$run_dir/poky-commit"

deploy_image="$run_dir/deploy/images/$machine"
expected_settings="$run_dir/expected-bitbake-settings.json"
python3 - "$expected_settings" <<PY
import json, pathlib, sys
expected = {
    "MACHINE": "$machine",
    "TARGET_ARCH": "$expected_arch",
    "IMAGE_BASENAME": "$image_basename",
    "BOOTC_MODEL_RELEASE": "$release",
    "BOOTC_MODEL_FORMAT": "$model_format",
    "CHUNKED_BOOTC_VERSION": "$release",
    "TMPDIR": "$KAS_BUILD_DIR/tmp",
    "DL_DIR": "$cache_root/downloads",
    "SSTATE_DIR": "$cache_root/sstate-cache",
    "DEPLOY_DIR": "$run_dir/deploy",
    "DEPLOY_DIR_IMAGE": "$deploy_image",
    "CHUNKED_BOOTC_BUILD_TOOLS_ID": "$build_tools_id",
}
pathlib.Path(sys.argv[1]).write_text(json.dumps(expected, sort_keys=True, indent=2) + "\n")
PY
kas shell "$kas_config_set" -c "bitbake -e $image_target" \
  > "$run_dir/bitbake-environment.txt" 2> "$run_dir/kas-shell.log"
python3 "$repo_dir/scripts/capture-bitbake-settings.py" \
  "$run_dir/bitbake-environment.txt" "$expected_settings" \
  "$run_dir/resolved-bitbake-settings.json"

# Normal task signatures now include the helper-image digest, the assembler
# source checksum, and the static skopeo checksum. Reuse valid sstate; do not
# force the OCI assembly tasks or erase prior deploy outputs.
kas build "$kas_config_set"
hybrid="$deploy_image/$image_basename-hybrid.oci"
test -d "$hybrid"
python3 "$repo_dir/scripts/validate-oci-model.py" \
  "$hybrid" "$release" "$model_sha" "$manifest_sha" \
  --platform "$platform" --format "$model_format" > "$run_dir/build-validation.json"
cp -a "$deploy_image/$image_basename"*.oci "$run_dir/"
cp "$source_run/source-commit" "$run_dir/source-commit"
sha256sum "$repo_dir/models/$release/model.json" > "$run_dir/model.sha256"
sha256sum "$repo_dir/models/$release/model-manifest.json" > "$run_dir/model-manifest.sha256"
printf '%s\n' "$release" > "$run_dir/model-release"
printf '%s\n' "$builder_image" > "$run_dir/builder-image"
printf '%s\n' "$kas_config" > "$run_dir/kas-config"
printf 'build=passed\n' > "$run_dir/build-result.txt"
