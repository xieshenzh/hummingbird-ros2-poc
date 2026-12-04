#!/usr/bin/env python3
"""Render a run-specific KAS overlay for the Phase 4 promotion build."""

import argparse
import json
import re
from pathlib import Path


IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
ABSOLUTE_WORKSPACE_PATH = re.compile(r"^/[A-Za-z0-9_./-]+$")


def render(args):
    for name in ("machine", "image_target", "image_basename", "model_release", "model_format"):
        value = getattr(args, name)
        if not IDENTIFIER.fullmatch(value):
            raise ValueError("invalid %s: %r" % (name.replace("_", "-"), value))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", args.build_tools_id):
        raise ValueError("build-tools-id must be sha256:<64 lowercase hex>")
    if not re.fullmatch(r"[0-9a-f]{40}", args.poky_commit):
        raise ValueError("poky-commit must be a full Git commit SHA")
    for name in ("cache_dir", "deploy_dir"):
        value = str(getattr(args, name))
        if not ABSOLUTE_WORKSPACE_PATH.fullmatch(value):
            raise ValueError("%s must be a safe absolute workspace path" % name.replace("_", "-"))

    q = json.dumps
    return "\n".join((
        "header:",
        "  version: 16",
        "machine: " + q(args.machine),
        "target: " + q(args.image_target),
        "repos:",
        "  poky:",
        "    commit: " + q(args.poky_commit),
        "local_conf_header:",
        "  phase4-runtime: |",
        "    BOOTC_MODEL_RELEASE = " + q(args.model_release),
        "    BOOTC_MODEL_FORMAT = " + q(args.model_format),
        '    CHUNKED_BOOTC_VERSION = "${BOOTC_MODEL_RELEASE}"',
        "    CHUNKED_BOOTC_BUILD_TOOLS_ID = " + q(args.build_tools_id),
        # Keep the initramfs recipe's deploy basename discoverable by INITRAMFS_IMAGE.
        f"    IMAGE_BASENAME:pn-{args.image_target} = " + q(args.image_basename),
        "    DL_DIR = " + q(str(args.cache_dir / "downloads")),
        "    SSTATE_DIR = " + q(str(args.cache_dir / "sstate-cache")),
        "    DEPLOY_DIR = " + q(str(args.deploy_dir)),
        "",
    ))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--machine", required=True)
    parser.add_argument("--image-target", required=True)
    parser.add_argument("--image-basename", required=True)
    parser.add_argument("--model-release", required=True)
    parser.add_argument("--model-format", required=True)
    parser.add_argument("--build-tools-id", required=True)
    parser.add_argument("--poky-commit", required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--deploy-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        content = render(args)
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
