#!/usr/bin/env python3
"""Regression tests for the final exported-OCI model gate."""

import hashlib
import io
import json
import pathlib
import subprocess
import tarfile
import tempfile
import unittest


SCRIPT = pathlib.Path(__file__).parents[1] / "scripts" / "validate-oci-model.py"
MODEL_PATH = "usr/opt/edge-inference/model/model.json"
MANIFEST_PATH = "usr/opt/edge-inference/model/model-manifest.json"


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def descriptor(data, media_type):
    return {"digest": digest(data), "size": len(data), "mediaType": media_type}


def make_layer(entries):
    result = io.BytesIO()
    with tarfile.open(fileobj=result, mode="w") as archive:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
    return result.getvalue()


def write_blob(layout, data):
    path = layout / "blobs" / "sha256" / hashlib.sha256(data).hexdigest()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def make_layout(layout, model, model_release, extra_layers=(), architecture="amd64"):
    model_sha = hashlib.sha256(model).hexdigest()
    model_manifest = json.dumps({
        "version": model_release,
        "format": "json-anomalynet",
        "sha256": model_sha,
    }, sort_keys=True).encode()
    layers = [make_layer([(MANIFEST_PATH, model_manifest), (MODEL_PATH, model)])]
    layers.extend(extra_layers)

    layer_descriptors = []
    for layer in layers:
        write_blob(layout, layer)
        layer_descriptors.append(descriptor(layer, "application/vnd.oci.image.layer.v1.tar"))

    config = json.dumps({"os": "linux", "architecture": architecture,
                         "rootfs": {"type": "layers", "diff_ids": []}}).encode()
    write_blob(layout, config)
    config_descriptor = descriptor(config, "application/vnd.oci.image.config.v1+json")
    manifest = json.dumps({"schemaVersion": 2,
                           "mediaType": "application/vnd.oci.image.manifest.v1+json",
                           "config": config_descriptor,
                           "layers": layer_descriptors}).encode()
    write_blob(layout, manifest)
    manifest_descriptor = descriptor(manifest, "application/vnd.oci.image.manifest.v1+json")
    (layout / "index.json").write_text(json.dumps({
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [manifest_descriptor],
    }))
    (layout / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}\n')
    return hashlib.sha256(model).hexdigest(), hashlib.sha256(model_manifest).hexdigest()


class ValidateOciModelTests(unittest.TestCase):
    def run_validator(self, layout, release, model_sha, manifest_sha, platform="linux/amd64"):
        return subprocess.run(
            ["python3", str(SCRIPT), str(layout), release, model_sha,
             manifest_sha, "--platform", platform],
            text=True, capture_output=True, check=False,
        )

    def test_accepts_expected_payload_and_reports_artifact_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            layout = pathlib.Path(directory) / "image.oci"
            layout.mkdir()
            model_sha, manifest_sha = make_layout(
                layout, b'{"weights":"v4"}', "anomalynet-v4")
            result = self.run_validator(layout, "anomalynet-v4", model_sha, manifest_sha)
            self.assertEqual(result.returncode, 0, result.stderr)
            identity = json.loads(result.stdout)
            self.assertEqual(identity["release"], "anomalynet-v4")
            self.assertEqual(identity["platform"], "linux/amd64")
            self.assertEqual(identity["model_sha256"], model_sha)
            self.assertEqual(identity["model_manifest_sha256"], manifest_sha)
            self.assertRegex(identity["oci_manifest_digest"], r"^sha256:[0-9a-f]{64}$")

    def test_rejects_v3_payload_when_v4_is_approved(self):
        """v4 sidecars/parameters must not make an embedded v3 payload pass."""
        with tempfile.TemporaryDirectory() as directory:
            layout = pathlib.Path(directory) / "image.oci"
            layout.mkdir()
            make_layout(layout, b'{"weights":"v3"}', "anomalynet-v3")
            approved_model = b'{"weights":"v4"}'
            approved_model_sha = hashlib.sha256(approved_model).hexdigest()
            approved_manifest = json.dumps({
                "version": "anomalynet-v4",
                "format": "json-anomalynet",
                "sha256": approved_model_sha,
            }, sort_keys=True).encode()
            result = self.run_validator(
                layout, "anomalynet-v4", approved_model_sha,
                hashlib.sha256(approved_manifest).hexdigest())
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("embedded model SHA", result.stderr)

    def test_rejects_wrong_manifest_file_hash_even_if_declared_model_hash_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            layout = pathlib.Path(directory) / "image.oci"
            layout.mkdir()
            model_sha, _ = make_layout(layout, b'{"weights":"v4"}', "anomalynet-v4")
            result = self.run_validator(layout, "anomalynet-v4", model_sha, "f" * 64)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("embedded manifest file SHA", result.stderr)

    def test_applies_whiteouts_across_layers(self):
        with tempfile.TemporaryDirectory() as directory:
            layout = pathlib.Path(directory) / "image.oci"
            layout.mkdir()
            model_sha, manifest_sha = make_layout(
                layout, b'{"weights":"v4"}', "anomalynet-v4",
                extra_layers=[make_layer([("usr/opt/edge-inference/model/.wh.model.json", b"")])])
            result = self.run_validator(layout, "anomalynet-v4", model_sha, manifest_sha)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("effective OCI filesystem is missing", result.stderr)

    def test_rejects_wrong_platform(self):
        with tempfile.TemporaryDirectory() as directory:
            layout = pathlib.Path(directory) / "image.oci"
            layout.mkdir()
            model_sha, manifest_sha = make_layout(
                layout, b'{"weights":"v4"}', "anomalynet-v4", architecture="arm64")
            result = self.run_validator(layout, "anomalynet-v4", model_sha, manifest_sha)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("expected exactly one linux/amd64", result.stderr)

    def test_rejects_corrupt_layer_blob(self):
        with tempfile.TemporaryDirectory() as directory:
            layout = pathlib.Path(directory) / "image.oci"
            layout.mkdir()
            model_sha, manifest_sha = make_layout(
                layout, b'{"weights":"v4"}', "anomalynet-v4")
            index = json.loads((layout / "index.json").read_text())
            manifest_digest = index["manifests"][0]["digest"].split(":", 1)[1]
            manifest = json.loads((layout / "blobs" / "sha256" / manifest_digest).read_text())
            layer_digest = manifest["layers"][0]["digest"].split(":", 1)[1]
            with (layout / "blobs" / "sha256" / layer_digest).open("ab") as layer:
                layer.write(b"corruption")
            result = self.run_validator(layout, "anomalynet-v4", model_sha, manifest_sha)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("OCI blob digest mismatch", result.stderr)


if __name__ == "__main__":
    unittest.main()
