import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('edge_model', ROOT / 'scripts/edge-model.py')
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)
oci = manager.oci


class SplitModelTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.source = self.work / 'release'
        shutil.copytree(ROOT / 'models/anomalynet-v3', self.source)
        self.release = 'anomalynet-v3'
        self.model_sha, self.manifest_sha = [oci.digest((self.source / name).read_bytes())[7:] for name in oci.FILES]

    def pack(self, name):
        return oci.pack(self.source, self.work / name, self.release, self.model_sha, self.manifest_sha)

    def test_deterministic_model_artifact_preserves_both_files(self):
        digest = self.pack('one.oci')
        self.assertEqual(digest, self.pack('two.oci'))
        _, files = oci.inspect(self.work / 'one.oci', self.release, self.model_sha,
                               self.manifest_sha, expected_digest=digest)
        self.assertEqual(files, {name: (self.source / name).read_bytes() for name in oci.FILES})

    def test_wrong_hash_and_corrupt_blob_are_rejected(self):
        identity = self.pack('model.oci')
        layout = self.work / 'model.oci'
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            oci.inspect(layout, self.release, '1' * 64, self.manifest_sha, expected_digest=identity)
        blob = layout / 'blobs/sha256' / identity[7:]
        with blob.open('ab') as stream:
            stream.write(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'blob digest mismatch'):
            oci.inspect(layout, self.release, self.model_sha, self.manifest_sha, expected_digest=identity)

    def test_valid_hashes_do_not_allow_incompatible_shape(self):
        files = {name: (self.source / name).read_bytes() for name in oci.FILES}
        payload = json.loads(files['model.json'])
        payload['fc1_weight'][0].pop()
        files['model.json'] = oci.encode(payload)
        metadata = json.loads(files['model-manifest.json'])
        metadata['sha256'] = oci.digest(files['model.json'])[7:]
        files['model-manifest.json'] = oci.encode(metadata)
        with self.assertRaisesRegex(ValueError, 'fc1 shape'):
            oci.validate_payload(files, self.release, metadata['sha256'], oci.digest(files['model-manifest.json'])[7:])

    def test_mismatched_release_metadata_and_oci_digest_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'model manifest does not match release'):
            oci.pack(self.source, self.work / 'wrong-release.oci', 'anomalynet-v4',
                     self.model_sha, self.manifest_sha)
        output = self.work / 'wrong-digest.oci'
        with self.assertRaisesRegex(ValueError, 'OCI manifest digest mismatch'):
            oci.pack(self.source, output, self.release, self.model_sha, self.manifest_sha,
                     expected_digest='sha256:' + '1' * 64)
        self.assertFalse(output.exists())

    def test_failure_restores_previous_selection(self):
        old = 'sha256:' + '1' * 64
        new = 'sha256:' + '2' * 64
        state = {'active': old, 'previous': None, 'pending': None}
        with (patch.object(manager, 'ROOT', self.work),
              patch.object(manager, 'installed', return_value=(self.work, {})),
              patch.object(manager, 'systemctl') as service,
              patch.object(manager, 'probe', side_effect=[ValueError('wrong prediction'), {}])):
            with self.assertRaisesRegex(ValueError, 'wrong prediction'):
                manager.activate(state, new, 'runtime')
            self.assertEqual(manager.load_state(), state)
            self.assertEqual([call.args for call in service.call_args_list], [('restart',), ('restart',)])

    def test_recovery_discards_uncommitted_candidate(self):
        old = 'sha256:' + '1' * 64
        new = 'sha256:' + '2' * 64
        state = {'active': old, 'previous': None, 'pending': new}
        with (patch.object(manager, 'ROOT', self.work),
              patch.object(manager, 'installed', return_value=(self.work, {})) as installed):
            manager.save_state(state)
            manager.recover(state, 'runtime')
            self.assertEqual(manager.load_state(), dict(state, pending=None))
            installed.assert_called_once_with(old, 'runtime')
