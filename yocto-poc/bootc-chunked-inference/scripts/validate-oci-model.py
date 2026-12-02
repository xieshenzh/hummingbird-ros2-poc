#!/usr/bin/env python3
"""Validate the model payload embedded in an OCI image layout."""

import hashlib
import json
import pathlib
import sys
import tarfile


def blob(layout, digest):
    algorithm, value = digest.split(":", 1)
    if algorithm != "sha256":
        raise ValueError("unsupported OCI digest: %s" % digest)
    return layout / "blobs" / algorithm / value


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: validate-oci-model.py <layout> <release> <sha256>")
    layout = pathlib.Path(sys.argv[1])
    release, expected_sha = sys.argv[2:]
    index = json.loads((layout / "index.json").read_text())
    manifest_desc = index["manifests"][0]
    manifest = json.loads(blob(layout, manifest_desc["digest"]).read_text())

    wanted = {
        "usr/opt/edge-inference/model/model-manifest.json": None,
        "usr/opt/edge-inference/model/model.json": None,
    }
    for layer_desc in manifest["layers"]:
        layer_path = blob(layout, layer_desc["digest"])
        with tarfile.open(layer_path, mode="r:*") as archive:
            for member in archive:
                name = member.name.lstrip("./")
                if name in wanted:
                    wanted[name] = archive.extractfile(member).read()

    if any(value is None for value in wanted.values()):
        missing = [name for name, value in wanted.items() if value is None]
        raise SystemExit("embedded model files missing: %s" % ", ".join(missing))

    model_sha = hashlib.sha256(wanted["usr/opt/edge-inference/model/model.json"]).hexdigest()
    manifest_data = json.loads(wanted["usr/opt/edge-inference/model/model-manifest.json"])
    if model_sha != expected_sha:
        raise SystemExit("embedded model SHA %s != expected %s" % (model_sha, expected_sha))
    if manifest_data.get("sha256") != expected_sha:
        raise SystemExit("embedded manifest SHA does not match expected %s" % expected_sha)
    if manifest_data.get("version") != release:
        raise SystemExit("embedded model release %r != expected %r" %
                         (manifest_data.get("version"), release))
    print("embedded OCI model verified: %s %s" % (release, expected_sha))


if __name__ == "__main__":
    main()
