#!/usr/bin/env python3
"""Validate the model payload in a specific OCI image layout."""

import argparse
import hashlib
import json
import pathlib
import re
import tarfile


MODEL_DIR = "usr/opt/edge-inference/model"
MODEL_PATH = MODEL_DIR + "/model.json"
MANIFEST_PATH = MODEL_DIR + "/model-manifest.json"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def blob_path(layout, descriptor):
    digest = descriptor["digest"]
    algorithm, separator, value = digest.partition(":")
    if not separator or algorithm != "sha256" or not SHA256_RE.fullmatch(value):
        raise ValueError("unsupported or malformed OCI digest: %s" % digest)
    return layout / "blobs" / algorithm / value


def verify_blob(layout, descriptor):
    path = blob_path(layout, descriptor)
    expected = descriptor["digest"].split(":", 1)[1]
    actual_hash = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            actual_hash.update(chunk)
    actual = actual_hash.hexdigest()
    if actual != expected:
        raise ValueError("OCI blob digest mismatch for %s: got %s" %
                         (descriptor["digest"], actual))
    if descriptor.get("size") != size:
        raise ValueError("OCI blob size mismatch for %s" % descriptor["digest"])
    return path


def read_blob(layout, descriptor):
    return blob_path(layout, descriptor).read_bytes()


def normalized_path(name):
    # OCI layers use POSIX paths, regardless of the host running validation.
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if name.startswith("/") or ".." in parts:
        raise ValueError("unsafe path in OCI layer: %r" % name)
    return "/".join(parts)


def remove_path(files, path):
    for candidate in list(files):
        if candidate == path or candidate.startswith(path + "/"):
            del files[candidate]


def apply_layer(files, layer_path):
    with tarfile.open(layer_path, mode="r:*") as archive:
        members = archive.getmembers()
        for member in members:
            name = normalized_path(member.name)
            if not name:
                continue
            parent, _, basename = name.rpartition("/")
            if basename == ".wh..wh..opq":
                prefix = parent + "/" if parent else ""
                for candidate in list(files):
                    if candidate.startswith(prefix):
                        del files[candidate]
                continue
            if basename.startswith(".wh."):
                victim = (parent + "/" if parent else "") + basename[4:]
                remove_path(files, victim)
        for member in members:
            name = normalized_path(member.name)
            if name not in (MODEL_PATH, MANIFEST_PATH):
                continue
            if not (member.isfile() or member.type in (tarfile.REGTYPE, tarfile.AREGTYPE)):
                raise ValueError("model payload path is not a regular file: %s" % name)
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError("unable to read model payload: %s" % name)
            files[name] = stream.read()


def select_manifest(layout, index, expected_platform):
    candidates = []
    for descriptor in index.get("manifests", []):
        verify_blob(layout, descriptor)
        manifest_data = read_blob(layout, descriptor)
        manifest = json.loads(manifest_data)
        verify_blob(layout, manifest["config"])
        config = json.loads(read_blob(layout, manifest["config"]))
        platform = "%s/%s" % (config.get("os", ""), config.get("architecture", ""))
        if platform == expected_platform:
            candidates.append((descriptor, manifest, platform))
    if len(candidates) != 1:
        raise ValueError("expected exactly one %s image manifest, found %d" %
                         (expected_platform, len(candidates)))
    return candidates[0]


def validate(layout, release, expected_model_sha, expected_manifest_sha,
             expected_platform="linux/amd64", expected_format="json-anomalynet"):
    if not SHA256_RE.fullmatch(expected_model_sha):
        raise ValueError("expected model SHA-256 must be 64 lowercase hex characters")
    if not SHA256_RE.fullmatch(expected_manifest_sha):
        raise ValueError("expected manifest SHA-256 must be 64 lowercase hex characters")

    index_path = layout / "index.json"
    index_data = index_path.read_bytes()
    index = json.loads(index_data)
    descriptor, manifest, platform = select_manifest(layout, index, expected_platform)

    files = {}
    for layer in manifest.get("layers", []):
        # Verify each layer descriptor before interpreting its tar contents.
        layer_path = verify_blob(layout, layer)
        apply_layer(files, layer_path)

    missing = [path for path in (MANIFEST_PATH, MODEL_PATH) if path not in files]
    if missing:
        raise ValueError("effective OCI filesystem is missing: %s" % ", ".join(missing))

    model_data = files[MODEL_PATH]
    manifest_data = files[MANIFEST_PATH]
    model_sha = hashlib.sha256(model_data).hexdigest()
    manifest_sha = hashlib.sha256(manifest_data).hexdigest()
    if model_sha != expected_model_sha:
        raise ValueError("embedded model SHA %s != expected %s" %
                         (model_sha, expected_model_sha))
    if manifest_sha != expected_manifest_sha:
        raise ValueError("embedded manifest file SHA %s != expected %s" %
                         (manifest_sha, expected_manifest_sha))

    model_manifest = json.loads(manifest_data)
    if model_manifest.get("sha256") != expected_model_sha:
        raise ValueError("model manifest's declared model SHA does not match expected SHA")
    if model_manifest.get("version") != release:
        raise ValueError("embedded model release %r != expected %r" %
                         (model_manifest.get("version"), release))
    if model_manifest.get("format") != expected_format:
        raise ValueError("embedded model format %r != expected %r" %
                         (model_manifest.get("format"), expected_format))

    return {
        "release": release,
        "format": expected_format,
        "platform": platform,
        "oci_manifest_digest": descriptor["digest"],
        "oci_index_sha256": hashlib.sha256(index_data).hexdigest(),
        "model_sha256": model_sha,
        "model_manifest_sha256": manifest_sha,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("layout", type=pathlib.Path)
    parser.add_argument("release")
    parser.add_argument("model_sha256")
    parser.add_argument("manifest_sha256")
    parser.add_argument("--platform", default="linux/amd64")
    parser.add_argument("--format", default="json-anomalynet")
    args = parser.parse_args()
    try:
        result = validate(args.layout, args.release, args.model_sha256,
                          args.manifest_sha256, args.platform, args.format)
    except (KeyError, OSError, tarfile.TarError, json.JSONDecodeError,
            ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
