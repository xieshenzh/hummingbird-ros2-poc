#!/usr/bin/env python3
"""Render the combined positive and negative smoke runs from the Phase 4 Pipeline JSON."""

import argparse
import copy
import json
import re
import sys
from pathlib import Path


INJECT_FIXTURE = """#!/usr/bin/env bash
set -euo pipefail
output="$(workspaces.output.path)"
run_dir="$output/$1/$(context.pipelineRun.name)"
source_dir="$(workspaces.source.path)/runs/$(context.pipelineRun.name)"
mkdir -p "$run_dir"
cp "$source_dir/approved-manifest.sha256" "$run_dir/model-manifest.sha256"
printf '%s\\n' "$3" > "$run_dir/model-release"
printf '%s  model.json\\n' "$4" > "$run_dir/model.sha256"
test -f "$output/negative-fixture/index.json"
mv "$output/negative-fixture" "$run_dir/$2-hybrid.oci"
echo 'Staged retained v3 OCI contents under v4 release sidecars'
"""


def render(base, args):
    labels = {
        "app.kubernetes.io/part-of": "anomalynet-tekton",
        "hummingbird.io/owner": args.run,
    }
    resources = []

    def resource(api, kind, name, spec):
        resources.append({
            "apiVersion": api, "kind": kind,
            "metadata": {"name": name, "namespace": args.namespace, "labels": labels},
            "spec": spec,
        })

    for variant, size in (("positive", "100Gi"), ("negative", "5Gi")):
        negative = variant == "negative"
        name = f"{args.run}-{variant}"
        spec = copy.deepcopy(base["spec"])
        spec["workspaces"] = [{"name": "storage"}]
        spec["tasks"] = [task for task in spec["tasks"] if task["name"] != "publish-oci"]
        for task in spec["tasks"]:
            for binding in task["workspaces"]:
                binding["subPath"] = binding["workspace"]
                binding["workspace"] = "storage"
        if negative:
            build = next(task for task in spec["tasks"] if task["name"] == "yocto-build")
            build["workspaces"] = [binding for binding in build["workspaces"]
                                   if binding["name"] != "cache"]
            build["taskSpec"]["workspaces"] = [{"name": "source"}, {"name": "output"}]
            build["taskSpec"]["steps"] = [{
                "name": "inject-fixture", "image": "$(params.builder-image)",
                "args": ["$(params.output-subdir)", "$(params.image-basename)",
                         "$(params.release)", "$(params.model-sha256)"],
                "script": INJECT_FIXTURE,
            }]

        params = {
            "git-revision": args.revision, "poky-commit": args.poky_commit,
            "yocto-builder-image": args.builder, "model-release": "anomalynet-v4",
            "model-sha256": args.model_sha, "model-manifest-sha256": args.manifest_sha,
            "model-path": ".", "kas-config": "kas/bootc-chunked-inference-qemux86-64-anomalynet-v3.yaml",
            "machine": "qemux86-64", "image-basename": "anomalynet-edge",
            # Enable the deployment branch for the negative case without a real target.
            "qemu-smoke-host": "negative-fixture.invalid" if negative else "",
        }
        resource("v1", "PersistentVolumeClaim", name, {
            "accessModes": ["ReadWriteOnce"], "storageClassName": "gp3-csi",
            "resources": {"requests": {"storage": size}},
        })
        resource("v1", "Pod", f"{name}-stage", {
            "automountServiceAccountToken": False, "restartPolicy": "Never",
            "containers": [{
                "name": "stage", "image": args.runner, "command": ["sleep", "14400"],
                "volumeMounts": [{"name": "storage", "mountPath": "/storage"}],
                "securityContext": {"allowPrivilegeEscalation": False,
                                    "capabilities": {"drop": ["ALL"]},
                                    "seccompProfile": {"type": "RuntimeDefault"}},
            }],
            "volumes": [{"name": "storage", "persistentVolumeClaim": {"claimName": name}}],
        })
        resource("tekton.dev/v1", "PipelineRun", name, {
            "pipelineSpec": spec,
            "params": [{"name": key, "value": value} for key, value in params.items()],
            "timeouts": {"pipeline": "30m" if negative else "8h"},
            "taskRunTemplate": {"serviceAccountName": "pipeline"},
            "workspaces": [{"name": "storage", "persistentVolumeClaim": {"claimName": name}}],
        })
    return {"apiVersion": "v1", "kind": "List", "items": resources}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pipeline", type=Path, help="Canonical Phase 4 Pipeline as JSON")
    for name in ("namespace", "run", "revision", "poky-commit", "builder", "runner", "model-sha", "manifest-sha"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    for value in (args.revision, args.poky_commit):
        if not re.fullmatch(r"[0-9a-f]{40}", value):
            parser.error("Git revisions must be full commit SHAs")
    for value in (args.model_sha, args.manifest_sha):
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            parser.error("payload SHA-256 values must be 64 lowercase hex characters")
    for image in (args.builder, args.runner):
        if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", image):
            parser.error("container images must be pinned by digest")
    json.dump(render(json.loads(args.pipeline.read_text()), args), sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
