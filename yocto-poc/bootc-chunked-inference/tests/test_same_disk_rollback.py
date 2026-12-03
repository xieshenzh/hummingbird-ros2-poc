import tempfile
import unittest
from pathlib import Path

from test_phase4_build_inputs import load_script


CHECK = load_script("same-disk-rollback-check")
V3 = "sha256:" + "a" * 64
V4 = "sha256:" + "b" * 64


def boot_entry(digest):
    return {"image": {"imageDigest": digest},
            "ostree": {"checksum": digest.removeprefix("sha256:"), "deploySerial": 0}}


class SameDiskRollbackTests(unittest.TestCase):
    def test_switch_tolerates_only_documented_error_after_exact_stage(self):
        result = {"exit_code": 1, "output": "Listing images: No such file or directory",
                  "status": {"status": {"booted": boot_entry(V3), "staged": boot_entry(V4),
                                        "rollbackQueued": False}}}
        self.assertEqual(boot_entry(V4)["ostree"], CHECK.next_deployment(result, V3, V4))
        with self.assertRaises(RuntimeError):
            CHECK.next_deployment({**result, "output": "failed to store deployment"}, V3, V4)
        result["status"]["status"]["staged"] = {"cachedUpdate": {"imageDigest": V4}}
        with self.assertRaises(RuntimeError):
            CHECK.next_deployment(result, V3, V4)

    def test_rollback_uses_queue_and_original_entry_not_staged(self):
        status = {"booted": boot_entry(V4), "staged": None,
                  "rollback": boot_entry(V3), "rollbackQueued": True}
        result = {"exit_code": 0, "output": "", "status": {"status": status}}
        self.assertEqual(boot_entry(V3)["ostree"], CHECK.next_deployment(result, V4, V3, rollback=True))
        status["rollbackQueued"] = False
        with self.assertRaises(RuntimeError):
            CHECK.next_deployment(result, V4, V3, rollback=True)

    def test_boot_assets_use_active_bls_and_exact_ostree_link(self):
        with tempfile.TemporaryDirectory() as directory:
            mount = Path(directory).resolve()
            boot = mount / "boot"
            active = boot / "loader.1/entries"
            active.mkdir(parents=True)
            (boot / "loader").symlink_to("loader.1")
            deployment = mount / "ostree/deploy/default/deploy" / ("a" * 64 + ".0")
            deployment.mkdir(parents=True)
            deployment.with_suffix(".0.origin").write_text("origin\n")
            links = mount / "ostree/boot.1/default/kernel-checksum"
            links.mkdir(parents=True)
            (links / "0").symlink_to(deployment)
            (boot / "vmlinuz").touch()
            (boot / "initrd").touch()
            entry = active / "ostree-1.conf"
            entry.write_text("options root=/dev/vda3 ostree=/ostree/boot.1/default/kernel-checksum/0\n"
                             "linux /vmlinuz\ninitrd /boot/initrd\n")
            selected = CHECK.select_boot_assets(mount, boot_entry(V3)["ostree"])
            self.assertEqual(entry.name, selected[0].name)
            self.assertEqual((boot / "vmlinuz", boot / "initrd"), selected[-2:])
            with self.assertRaises(RuntimeError):
                CHECK.select_boot_assets(mount, boot_entry(V4)["ostree"])
            # A stale entry can still point to the right deployment after a
            # switch. Only entries in the active loader may be used.
            inactive = boot / "loader.0/entries"
            inactive.mkdir(parents=True)
            entry.rename(inactive / entry.name)
            with self.assertRaises(RuntimeError):
                CHECK.select_boot_assets(mount, boot_entry(V3)["ostree"])
