# AnomalyNet v3 AMD64 EC2 verification

## Artifact

The owned Tekton rebuild completed with `yocto-bootc-builder-2` and the
target-aware static Skopeo helper. The reassembled hybrid OCI was validated as
AMD64 and contains a runnable `skopeo 1.24.1` plus the bootc labels:

```text
containers.bootc=1
ostree.bootable=1
ostree.final-diffid=sha256:aee1e8dcf1f585c71055e798154b0db602bf5fa2fc837c1385a2aa1a3f21536b
```

The original OCI layouts remain preserved. The rebuilt layout is archived
locally under `artifacts/anomalynet-v3-amd64/rebuilt/` (the artifacts directory
is intentionally not committed).

## EC2 result

Host: `ec2-3-137-215-16.us-east-2.compute.amazonaws.com`.

Safety checks confirmed `/dev/nvme0n1p1` is the mounted root filesystem and
`/dev/nvme1n1` is the dedicated 80 GiB target. All failed bootc attempts left
the root disk untouched. The target disk was prepared with a GPT ESP and ext4
root partition for the install attempt.

The image itself passes `bootc --version` and the embedded AMD64 Skopeo helper
executes successfully. Installation is currently blocked because bootc 1.1.0
re-execs into the EC2 host PID 1 mount namespace, where this non-bootc host does
not expose the container-mounted `/dev/nvme1n1` or the temporary target mount.
The host has no native bootc installation. Explicit local-storage references
also require the host bootc/container-store integration and do not bypass this
mount-namespace boundary. No further disk write should be attempted until the
host provides a supported bootc installer environment (or a dedicated bootc
image-builder/VM path).

## Reproduction boundary

The safe command shape used for all attempts was rootful Podman with
`--privileged --pid=host`, and every command asserted that `/dev/nvme1n1` was
unmounted and `/dev/nvme0n1p1` was `/` before invoking bootc. The blocker is
therefore recorded as an EC2 host capability limitation, not an OCI build or
architecture failure.

## OpenShift raw-image attempt

The validated OCI layout was published from the Phase 4 workspace to the owned
namespace registry successfully. A direct `bootc-image-builder` TaskRun was
then submitted, intentionally avoiding the earlier nested-Podman and manual
loop-device approach. It did not start: OpenShift rejected the pod because
the `pipeline` service account is not permitted to use a privileged SCC, and
the requested supplemental group was also outside the namespace's allowed
range. No SCC or cluster-scoped security configuration was changed.

This means Tekton can still orchestrate the workflow, but the current cluster
cannot execute the conversion. Use a pre-provisioned dedicated installer VM
or an approved privileged build worker, then copy the resulting raw/QCOW2
artifact back to the owned workspace. KubeVirt/CDI would be another option,
but its APIs are not installed on this cluster.

## 2026-11-27 replacement-cluster rebuild

The corrected AMD64 rebuild at commit `4f62798` completed on the replacement
OpenShift cluster. The hybrid OCI was transferred to the dedicated Fedora 44
x86_64 installer host and passed architecture inspection, bootc labels, and
`bootc container lint`.

Native installation completed into a temporary 4 GiB raw file under
`/var/tmp/anomalynet/native-output-4f62798/`; `/dev/nvme0n1` and
`/dev/nvme1n1` were not written. `qemu-img`, `sgdisk --verify`, read-only
ext4 checking, and read-only FAT checking all passed.

Direct-kernel QEMU with `-cpu max` reaches the kernel and mounts the root
filesystem. The first userspace handoff exposed a bootc 1.1.x deployment
quirk: the deployment-local `sysroot` entry is absent, so
`ostree-prepare-root` cannot bind the physical root. A diagnostic copy with
the standard deployment-local directory added reaches systemd, confirming
that the kernel, initramfs, filesystem, and OSTree deployment are otherwise
bootable. The host-side repair is now checked in as
`scripts/repair-ostree-deployments.sh`; it must run before exporting boot
assets or starting QEMU. No physical target-disk write is authorized until
the repaired image completes the serial boot test.

The follow-up test used a copy of the original raw file, ran the checked-in
helper, and validated the resulting real `sysroot` directory. With QEMU
`-cpu max`, the repaired copy completed the OSTree handoff, started systemd,
and reached the serial `qemux86-64 login:` prompt. The original raw file was
not modified by this test; the remaining firmware-mode bootloader limitation
and the physical-disk write gate are unchanged.

## 2026-12-01 direct-install and switch findings

The direct OCI-to-QEMU workflow was validated on the replacement Fedora EC2
host (`ec2-3-148-196-156.us-east-2.compute.amazonaws.com`) without touching
either EC2 NVMe device. The validated image digests observed on the host were:

```text
original validated image: sha256:ca97fb734b...
earlier rebuilt image:    sha256:c27ae624...
r7 rebuilt image:         sha256:672bb47a...
```

The original and rebuilt images both passed direct installation, edge boot,
health/version checks, and normal/anomaly inference. A real two-image switch
from `c27ae624` to `672bb47a` successfully pulled and staged a different
deployment, but reboot still failed in `ostree-prepare-root` because the
embedded initramfs did not contain the new boot-slot alias repair. The r7 OCI
index checksum was:

```text
c79e70a68531ad6d78dbf5bb9d18ca0a20ecd154e34c7856edc4bcdca51728d1
```

The r8 rebuild explicitly forced `initramfs-generic-bootc`, but its OCI index
was unchanged, showing that the main image rootfs still reused the prior
initramfs payload. A subsequent r9 TaskRun was prepared with an explicit
forced `generic-inference-bootc-image -c rootfs -f`, then stopped before the
cluster shutdown. No r9 artifact should be treated as available.

### Next session: model upgrade test

Do not use a same-content retag as the upgrade test. Fine-tune or promote a
new AnomalyNet model, record its new model SHA/version, build that model into
a fresh bootc OCI image, and use the original validated image (or the last
known-good image) as the baseline. Then:

1. Install the baseline OCI image into a fresh disposable QEMU edge disk.
2. Publish the new model image under a distinct temporary registry tag.
3. Run `bootc switch` inside the baseline guest.
4. Reboot and verify the booted image digest, model version/SHA, health, and
   both normal/anomaly inference results.

The active rebuild and helper pods created for this work were stopped or
removed before pausing. The EC2 host and its disposable QEMU resources remain
outside the repository and must be cleaned up or recreated when work resumes.

## 2026-12-02 v4 switch postmortem

The clean-room v4 PipelineRun completed successfully in namespace
`xieshen-anomalynet-v4-repro`, but the direct switch test showed that the
assembled image still contained the v3 model. The v4 OSTree deployment booted
and retained v3 as rollback, while the guest `/version`, embedded model
manifest, model SHA, and inference outputs remained v3. The switch therefore
passed as an OS transaction but failed as a model upgrade.

The cause was an incomplete parameterization of the build flow. The
PipelineRun supplied `anomalynet-v4` and the v4 SHA, but the build task still
selected `bootc-chunked-inference-qemux86-64-anomalynet-v3.yaml`; that KAS file
hard-codes `BOOTC_MODEL_RELEASE = "anomalynet-v3"`. The sidecar
`model-release` and `model.sha256` checks validated the staged input rather
than the model embedded in the OCI image.

Future runs must derive every release-varying setting from one validated
parameter, including the KAS file, `BOOTC_MODEL_RELEASE`, recipe input path,
image version, and model manifest. No downstream KAS file, recipe, task, or
filename may silently hard-code a release that is expected to vary between
runs. Validation must extract or inspect the assembled image's embedded
manifest and model SHA, then compare those values with `/version` and both
inference paths after boot. A passing sidecar metadata check is insufficient.
