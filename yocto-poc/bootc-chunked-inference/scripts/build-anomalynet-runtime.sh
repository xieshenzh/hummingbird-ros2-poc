#!/usr/bin/env bash
# Build the model-free runtime with the pinned project Yocto builder.
set -euo pipefail

output=${1:?absolute path for new run output required}
cache=${2:?absolute cache workspace path required}
builder=${3:?digest-pinned builder identity required}
version=${4:-anomalynet-runtime-v1}
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
target=anomalynet-runtime-image
poky_commit=0096c7084e2bcfb9f136e827a7fe94920744ac6a
[[ "$output" =~ ^/[a-zA-Z0-9_./-]+$ && "$cache" =~ ^/[a-zA-Z0-9_./-]+$ ]]
[[ "$builder" =~ @?(sha256:[0-9a-f]{64})$ ]]
tools_id=${BASH_REMATCH[1]}
[[ "$version" =~ ^anomalynet-runtime-[a-zA-Z0-9._-]+$ ]]
for tool in kas buildah chunkah ostree ostree-encap skopeo; do command -v "$tool" >/dev/null; done
test -x /usr/local/libexec/chunked-bootc-skopeo-static
mkdir -p "$cache/downloads" "$cache/sstate-cache"
mkdir "$output"
export KAS_WORK_DIR="$output/kas-work"
export KAS_BUILD_DIR="$KAS_WORK_DIR/build"
mkdir -p "$KAS_WORK_DIR/kas"
cp "$repo/kas/bootc-anomalynet-runtime-qemux86-64.yaml" "$KAS_WORK_DIR/kas/"
cp -a "$repo/meta-chunked-bootc" "$KAS_WORK_DIR/"
manager_files="$KAS_WORK_DIR/meta-chunked-bootc/recipes-inference/edge-model-manager/files"
cp "$repo/scripts/"{edge-model.py,model-oci.py,validate-oci-model.py} "$manager_files/"

cd "$KAS_WORK_DIR"
cat > runtime-overlay.yaml <<EOF
header:
  version: 16
local_conf_header:
  runtime-build: |
    CHUNKED_BOOTC_VERSION = "$version"
    CHUNKED_BOOTC_BUILD_TOOLS_ID = "$tools_id"
    DL_DIR = "$cache/downloads"
    SSTATE_DIR = "$cache/sstate-cache"
    DEPLOY_DIR = "$output/deploy"
EOF
cp runtime-overlay.yaml "$output/"
config=kas/bootc-anomalynet-runtime-qemux86-64.yaml:runtime-overlay.yaml
kas checkout "$config"
test "$(git -C poky rev-parse HEAD)" = "$poky_commit"
printf '%s\n' "$poky_commit" > "$output/poky-commit"
kas shell "$config" -c "bitbake -e $target" > "$output/bitbake-environment.txt" 2> "$output/kas-shell.log"
python3 - "$repo" "$output" "$cache" "$tools_id" "$version" <<'PY'
import importlib.util
import json
from pathlib import Path
import sys

repo, output, cache = map(Path, sys.argv[1:4])
tools, version = sys.argv[4:]
spec = importlib.util.spec_from_file_location('settings', repo / 'scripts/capture-bitbake-settings.py')
settings = importlib.util.module_from_spec(spec)
spec.loader.exec_module(settings)
expected = {
    'MACHINE': 'qemux86-64', 'TARGET_ARCH': 'x86_64', 'IMAGE_BASENAME': 'anomalynet-runtime-image',
    'CHUNKED_BOOTC_VERSION': version, 'CHUNKED_BOOTC_BUILD_TOOLS_ID': tools,
    'DL_DIR': str(cache / 'downloads'), 'SSTATE_DIR': str(cache / 'sstate-cache'),
    'DEPLOY_DIR': str(output / 'deploy'), 'DEPLOY_DIR_IMAGE': str(output / 'deploy/images/qemux86-64'),
    'TMPDIR': str(output / 'kas-work/build/tmp'),
}
settings.KEYS = tuple(expected) + ('IMAGE_INSTALL',)
resolved = settings.parse_bitbake_environment((output / 'bitbake-environment.txt').read_text())
assert {'edge-model-manager', 'edge-inference-service'} <= set(resolved['IMAGE_INSTALL'].split())
assert 'edge-inference-model' not in resolved['IMAGE_INSTALL'].split()
settings.validate(resolved, expected)
(output / 'resolved-bitbake-settings.json').write_text(json.dumps(resolved, sort_keys=True, indent=2) + '\n')
PY
printf '%s\n' "$builder" > "$output/builder-image"
kas build "$config"
layout="$output/deploy/images/qemux86-64/$target-hybrid.oci"
python3 "$repo/scripts/validate-runtime-oci.py" "$layout" > "$output/runtime-validation.json"
cp -a "$layout" "$output/"
