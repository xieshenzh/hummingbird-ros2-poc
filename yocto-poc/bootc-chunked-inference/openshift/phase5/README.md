# Phase 5 — OpenShift-managed edge-device simulation

Phase 5 validates a bootable bootc device as an OpenShift Virtualization VM.
The first milestone is one VM (`edge-device-001`) before introducing fleet
waves or rollback automation.

## Repository is the source of truth

All build inputs and execution contracts must remain in this repository. The
OpenShift cluster is disposable execution infrastructure, not the canonical
location for source code or pipeline logic. In particular, keep the KAS
configurations, Yocto layer, model manifests/checksums, Tekton Pipeline and
PipelineRun parameters, and validation scripts checked in here. A cluster may
contain only a checked-out workspace and generated artifacts.

The Phase 4 pipeline clones this repository at a pinned revision. It must not
silently patch the cloned layer to correct architecture or shell behavior;
those fixes belong in the tracked layer and KAS files.

## Current boundary

The Phase 4 artifact is an OCI layout, not a KubeVirt disk image. It cannot be
placed directly in `containerDisk`. The active EC2 validation path installs
that OCI layout directly inside a temporary Fedora installer guest. The
installer writes a disposable QEMU edge-device disk; that disk is test
infrastructure, not a promoted CI artifact.

The first direct Tekton conversion attempt is recorded in
`tekton-direct-image-builder.yaml`. The OCI publication step succeeded, but
the raw-image TaskRun was rejected at pod admission because the `pipeline`
service account is not allowed to use a privileged SCC (and its requested
`fsGroup: 1001` is not allowed). Do not modify a shared SCC to bypass this
boundary. The checked-in conversion contract therefore requires either an
approved, dedicated privileged worker or an external installer VM.

Tekton invokes the pre-provisioned Fedora host over SSH. The host launches one
QEMU process with two virtual disks, boots Fedora Cloud as the installer, runs
`bootc install to-filesystem` against the second disk, and then boots the same
QEMU target using the installed kernel/initramfs. The implementation is
`scripts/fedora-direct-qemu-install-verify.sh`.

## External-VM Tekton orchestration

`tekton-external-vm-pipelines.yaml` defines the direct-install handoff without
using KubeVirt:

1. `anomalynet-v3-direct-install-qemu-vm` transfers only the OCI layout to the
   Fedora host and runs the direct-install helper.
2. The helper creates sparse disposable QEMU disks, performs installation in
   the Fedora guest, and boots the installed disk as the edge guest.

The deployment VM is the Fedora host that launches QEMU. It must provide
QEMU, `qemu-img`, `cloud-localds`, and SSH utilities; it does not need the
project-specific `serial-console-exec` driver or access to `/dev/kvm`. The
PipelineRun uses the namespace-local `anomalynet-vm-ssh` Secret with
`privateKey` and `knownHosts`; no credential is checked into the repository.
Replace the example hostname before creating the PipelineRun.

The Phase 4 Pipeline now has an optional `qemu-smoke` task after
`validate-artifact`. Set `qemu-smoke-host` to enable it; leave it empty for a
build-and-validation-only run. The task checks the validator's release, model
hash, manifest hash, and `linux/amd64` identity before transferring the OCI
layout. On the dedicated Fedora host it runs the direct installer against a
unique `/var/tmp/anomalynet-qemu-<PipelineRun>` directory, creates only
disposable QEMU qcow2 disks, boots the installed image, and checks the runtime
model version/hash, health endpoint, and both inference classes. It never
formats or writes an EC2 host NVMe device. The ordinary Phase 4 pipeline still
leaves `publish-image` empty; the retry02 smoke run separately pushed the
already-built OCI into its owned OpenShift ImageStream, not to an external
registry.
On success it copies serial logs and a result summary into the PipelineRun
output workspace and removes only that run's temporary directory; a failed run
retains its exact temporary directory for diagnosis.

The runtime step requires the namespace-local `anomalynet-vm-ssh` Secret, a
digest-pinned runner image with `ssh`, `scp`, `tar`, and Python 3, and the
namespace-local `anomalynet-v4-qemu-helper` ConfigMap. The Phase 4
`yocto-bootc-builder` image already has the required client tools and can be
reused as the runner; pass its immutable digest as `runner-image` to the
standalone Pipeline. The integrated Phase 4 Pipeline uses its existing
`yocto-builder-image` digest directly.
The ConfigMap carries the current helper so an older artifact workspace does
not need a newer source checkout. Create or refresh that owned ConfigMap with
`bash scripts/apply-qemu-helper-configmap.sh <dedicated-namespace>` after
reviewing its server-side dry-run. This remains a PoC smoke check, not a
production promotion or a semantic upgrade/rollback test.

For an already completed Phase 4 artifact, apply the labeled Task and standalone
Pipeline from `phase5/tekton-qemu-smoke-task.yaml` in the dedicated artifact
namespace, then create a PipelineRun with the source PVC workspace, the
artifact's PipelineRun name as `artifact-run-id`, the expected release and
hashes, the reachable deployment host, and the digest-pinned runner image.
The standalone path avoids rebuilding the artifact. The
`phase4-tekton-pipeline.yaml` integration uses the same Task for future builds;
install the Task resource before running that Pipeline with `qemu-smoke-host`
set.

The old raw-conversion repair procedure below is retained as historical
documentation only; it is not used by the direct-install PipelineRun.

```bash
sudo yocto-poc/bootc-chunked-inference/scripts/repair-ostree-deployments.sh \
  /var/tmp/anomalynet/native-output-4f62798/mnt
```

The helper addresses a bootc 1.1.x installation quirk: a fresh deployment may
have no deployment-local `sysroot` entry, or an absolute `sysroot -> /sysroot`
symlink. The Yocto initramfs needs a real deployment-local directory so
`ostree-prepare-root` survives `switch_root`. This is a host-side repair of
the generated disk, not a change to the OCI image and not a substitute for
the raw-image and QEMU checks below.

OpenShift Virtualization is being activated in the connected cluster, so this
manifest is a checked-in contract. The operator and
`phase5/hyperconverged.yaml` have now been applied; the KubeVirt/CDI operands
must report ready before the VM manifest can be applied.

## Guest contract

The image now includes `edge-device-agent`, alongside the AnomalyNet service.
It exposes:

- `http://<guest>:8080`: inference service;
- `http://<guest>:8090/healthz` and `/status`: device identity and simulated
  temperature;
- `/run/edge-device/status.json`: local health-check state.

The agent accepts `edge.device-id=` and `edge.temperature=` kernel parameters,
with deterministic defaults. It also reads the JSON identity and sensor files
provided by the VM's NoCloud config disk. The VM manifest therefore keeps
identity and sensor values in the VM definition rather than in the immutable
OS image.

## First-device validation sequence

1. Install the OpenShift Virtualization operator and apply
   `hyperconverged.yaml`; verify KubeVirt/CDI are available.
2. Submit `anomalynet-v3-direct-install-qemu-32830c0` with the Fedora host
   hostname. It consumes the original OCI layout and does not create `disk.img`.
3. Verify the installer reports `direct_install=passed` and the edge log
   reports both guest services started.
4. For a runtime upgrade, boot the installed edge disk and run `bootc switch`
   inside that guest against a registry reachable through QEMU networking.
5. Verify the VM reaches `Running`, then verify bootc status and the two guest
   services through the VM network.
6. Record the booted release, device identity, temperature, and inference
   result before attempting a staged `bootc switch` plus explicit VM reboot.

Do not create a fleet until this single-device boot, health, identity, and
rollback contract passes.
