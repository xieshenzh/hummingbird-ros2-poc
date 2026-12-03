#!/usr/bin/env python3
"""Assert and record resolved BitBake values from a ``bitbake -e`` dump."""

import argparse
import ast
import json
from pathlib import Path


KEYS = (
    "MACHINE", "TARGET_ARCH", "IMAGE_BASENAME", "BOOTC_MODEL_RELEASE",
    "BOOTC_MODEL_FORMAT", "CHUNKED_BOOTC_VERSION", "TMPDIR", "DL_DIR", "SSTATE_DIR", "DEPLOY_DIR",
    "DEPLOY_DIR_IMAGE", "CHUNKED_BOOTC_BUILD_TOOLS_ID",
)


def parse_bitbake_environment(text):
    resolved = {}
    for line in text.splitlines():
        name, separator, raw = line.partition("=")
        name = name.removeprefix("export ")
        if not separator or name not in KEYS:
            continue
        try:
            resolved[name] = ast.literal_eval(raw)
        except (SyntaxError, ValueError):
            resolved[name] = raw.strip().strip('"\'')
    missing = [name for name in KEYS if name not in resolved]
    if missing:
        raise ValueError("bitbake -e did not report: " + ", ".join(missing))
    return resolved


def validate(resolved, expected):
    for name, value in expected.items():
        actual = resolved.get(name)
        if actual != value:
            raise ValueError("resolved %s=%r, expected %r" % (name, actual, value))
    return resolved


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("environment", type=Path)
    parser.add_argument("expected", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    resolved = parse_bitbake_environment(args.environment.read_text(encoding="utf-8"))
    expected = json.loads(args.expected.read_text(encoding="utf-8"))
    validate(resolved, expected)
    args.output.write_text(json.dumps(resolved, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(resolved, sort_keys=True))


if __name__ == "__main__":
    main()
