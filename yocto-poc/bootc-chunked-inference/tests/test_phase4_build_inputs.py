import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Phase4BuildInputTests(unittest.TestCase):
    def test_kas_overlay_carries_run_inputs_and_distinct_cache_output_paths(self):
        renderer = load_script("render-phase4-kas-config")
        args = type("Args", (), {
            "machine": "qemux86-64",
            "image_target": "generic-inference-bootc-image",
            "image_basename": "anomalynet-edge",
            "model_release": "anomalynet-v4",
            "model_format": "json-anomalynet",
            "build_tools_id": "sha256:" + "a" * 64,
            "poky_commit": "b" * 40,
            "cache_dir": Path("/workspace/cache"),
            "deploy_dir": Path("/workspace/output/runs/run-1/deploy"),
        })()
        overlay = renderer.render(args)
        self.assertIn('machine: "qemux86-64"', overlay)
        self.assertIn('target: "generic-inference-bootc-image"', overlay)
        self.assertIn('BOOTC_MODEL_RELEASE = "anomalynet-v4"', overlay)
        self.assertIn('    IMAGE_BASENAME:pn-generic-inference-bootc-image = "anomalynet-edge"', overlay)
        self.assertNotIn('    IMAGE_BASENAME =', overlay)
        self.assertIn('    commit: "' + 'b' * 40 + '"', overlay)
        self.assertIn('DL_DIR = "/workspace/cache/downloads"', overlay)
        self.assertIn('SSTATE_DIR = "/workspace/cache/sstate-cache"', overlay)
        self.assertIn('DEPLOY_DIR = "/workspace/output/runs/run-1/deploy"', overlay)

    def test_kas_overlay_rejects_unsafe_runtime_values(self):
        renderer = load_script("render-phase4-kas-config")
        args = type("Args", (), {
            "machine": "../../bad",
            "image_target": "generic-inference-bootc-image",
            "image_basename": "generic-inference-bootc-image",
            "model_release": "anomalynet-v4",
            "model_format": "json-anomalynet",
            "build_tools_id": "sha256:" + "a" * 64,
            "poky_commit": "b" * 40,
            "cache_dir": Path("/workspace/cache"),
            "deploy_dir": Path("/workspace/output/deploy"),
        })()
        with self.assertRaises(ValueError):
            renderer.render(args)

    def test_bitbake_settings_are_asserted_and_captured(self):
        capture = load_script("capture-bitbake-settings")
        values = {
            "MACHINE": "qemux86-64", "TARGET_ARCH": "x86_64",
            "IMAGE_BASENAME": "generic-inference-bootc-image",
            "BOOTC_MODEL_RELEASE": "anomalynet-v4",
            "BOOTC_MODEL_FORMAT": "json-anomalynet",
            "CHUNKED_BOOTC_VERSION": "anomalynet-v4",
            "TMPDIR": "/workspace/output/kas-work/build/tmp",
            "DL_DIR": "/workspace/cache/downloads",
            "SSTATE_DIR": "/workspace/cache/sstate-cache",
            "DEPLOY_DIR": "/workspace/output/deploy",
            "DEPLOY_DIR_IMAGE": "/workspace/output/deploy/images/qemux86-64",
            "CHUNKED_BOOTC_BUILD_TOOLS_ID": "sha256:" + "a" * 64,
        }
        text = "\n".join('export %s=%r' % item for item in values.items())
        resolved = capture.parse_bitbake_environment(text)
        self.assertEqual(values, resolved)
        capture.validate(resolved, {"MACHINE": "qemux86-64", "BOOTC_MODEL_RELEASE": "anomalynet-v4"})
        with self.assertRaises(ValueError):
            capture.validate(resolved, {"BOOTC_MODEL_RELEASE": "anomalynet-v3"})


if __name__ == "__main__":
    unittest.main()
