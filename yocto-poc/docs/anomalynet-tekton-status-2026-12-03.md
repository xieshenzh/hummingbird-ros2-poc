# AnomalyNet Tekton execution status — 2026-12-03

This is the handoff for continuing the checklist in fresh, empty OpenShift
clusters. The copied source checklist is
[`anomalynet-tekton-execution-checklist.md`](anomalynet-tekton-execution-checklist.md).
This document records evidence from the 2026-12-03 v4 retry and identifies what
still blocks R1–R5 sign-off. A successful smoke test is not checklist sign-off.

## Current disposition

**Overall: partially complete; R1–R5 sign-off remains pending.** Do not assume
that any namespace, PVC, ImageStream, Task, Pipeline, Secret, ConfigMap, or
runner image from the previous cluster exists in tomorrow's fresh clusters.
Recreate only dedicated, uniquely named and labeled resources there. No
credentials belong in this repository.

## Evidence completed on 2026-12-03

- Phase 4 PipelineRun `anomalynet-v4-cloud-smoke-20261202-retry02` succeeded in
  namespace `anomalynet-phase4-retry-20261202-02`, using the fresh
  `anomalynet-phase4-retry-source-20261202-02` PVC. Source commit:
  `b4fd0c73d169d483aff0c5301fa7ddc415792d87`; the builder was digest-pinned.
  Clone, approved-model staging, Yocto build, and final artifact validation
  succeeded. The final validator ran six tests successfully.
- Artifact identity: release `anomalynet-v4`, platform `linux/amd64`; model
  SHA-256
  `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb`;
  model-manifest file SHA-256
  `f5deb804a85f3a11eeb43cbb7b95ecdffbb44263ea837815cb04c0073826e7cb`;
  OCI index SHA-256
  `a340b51b54162624c29caf40c474b95f4fcb674531be33866c9be5f63ad0792d`;
  OCI image manifest digest
  `sha256:b748f6e3d3af45d96d6f94ed637cddd0c36f657ed2470d2484eaaeedb5832180`.
- The already-built OCI was pushed internally by TaskRun
  `anomalynet-v4-publish-retry02-20261203` to
  `image-registry.openshift-image-registry.svc:5000/anomalynet-phase4-retry-20261202-02/anomalynet-v4-smoke:retry02-20261203`.
  The ImageStream digest matched the artifact manifest digest above. There was
  no external publication.
- Standalone QEMU smoke PipelineRun
  `anomalynet-v4-qemu-smoke-retry02-20261203` and TaskRun
  `anomalynet-v4-qemu-smoke-retry02-20261203-qemu-smoke` succeeded against
  `ec2-3-15-2-37.us-east-2.compute.amazonaws.com`. The exact v4 OCI was
  installed to a disposable QEMU disk and booted. `bootc status` reported the
  expected image digest; `/version` reported the expected release and model
  SHA; `/healthz` passed; normal and anomaly samples received their expected
  classifications. The booted kernel reported
  `6.6.160-rt31-yocto-preempt-rt`.
- The TaskRun removed its own per-run EC2 temporary directory. The host NVMe
  device was not touched. SSH material was mounted from the namespace-local
  Secret and was not added to the repository.

## Remaining checklist work

### R1 — Reproducible Yocto build: partial, sign-off pending

The revised Phase 4 Pipeline generates and archives a KAS overlay using the
requested machine, target, basename, model release and format, and pinned Poky
commit. It asserts the resolved architecture, model settings, and build,
deploy, and cache paths before compiling. Its source and output directories
are unique to the PipelineRun; only downloads and sstate are reused. The
updated `phase4-tekton-pipelinerun.yaml` is a template with required inputs
and separate workspace bindings, not an approved release record.

Local unit tests, Tekton YAML and Bash checks, and KAS overlay resolution
passed. On Fedora x86_64, KAS 5.2 checked out the requested Poky commit, but
the stock KAS container was missing the image assembly `HOSTTOOLS` and could
not finish `bitbake -e`. The full project builder was built on EC2, and its
standalone run started with the retained v4 model inputs. The smoke uses a
local snapshot of the working tree and resolved Poky to
`0096c7084e2bcfb9f136e827a7fe94920744ac6a`; it is not a release PipelineRun.
Its EC2 workspace is `/var/tmp/anomalynet-r1-settings-20261203150302-e4ddbg`.
`resolved-bitbake-settings.json` matched all expected values before compilation,
including `qemux86-64`, `x86_64`, `anomalynet-v4`, `anomalynet-edge`, the
run-scoped `TMPDIR` and deploy directories, and the shared download and sstate
directories. The builder manifest digest was
`sha256:77ee43590fb48aa75cbcd32be2e00724fda42f5ae52d950d2be1f7d6e19bb37a`.
An SSH disconnect interrupted local log streaming; the EC2 build continued.
The settings and overlay are retained locally in
`artifacts/anomalynet-r1-standalone-20261203150302-e4ddbg/`.

The successful retry provides fresh-PVC build evidence with a pinned source
revision, a digest-pinned builder, and final validation. In a fresh cluster,
retain the PipelineRun evidence for all R1 acceptance details: run-varying
KAS/BitBake inputs and resolved settings, per-run checkout/build/output
isolation, and a fresh exercise of the Buildah change. Do not infer these from
the older baseline run.

### R2 — Exported-artifact gate: partial, sign-off pending

The final v4 artifact gate and six-test validator passed; the image digest was
preserved and checked after the internal push. Still provide independent
approval provenance for both expected payload hashes. Run the checklist's
negative case (v4 sidecars with v3 OCI payload) through the full Tekton
pipeline, retain evidence that the final gate rejects it, and show that its
deployment task is skipped. Repeat and retain the final artifact identities in
the fresh cluster.

### R3 — Tekton deployment and rollback: partial, sign-off pending

The standalone `openshift/phase5/tekton-same-disk-upgrade.yaml` Pipeline consumes
the exact archived hybrid layouts and the corresponding
`artifact-validation.json` files. Bind `source` to the retained v4 checkout,
`artifacts` to the output workspace with both run directories, and `evidence`
to a dedicated writable workspace. Supply the two run IDs and both releases'
approved hashes and OCI digests, digest-pinned runner and registry images, and
the dedicated Fedora host. Allow enough PipelineRun time for the installer,
artifact transfer, and three boots. The namespace-local `anomalynet-vm-ssh`
Secret must contain `privateKey` and a trusted `knownHosts` entry for the host.

In the Fedora installer VM, `bootc install to-filesystem` writes to a guest
block device backed by a blank QCOW2 file. The same QCOW2 backs all three
direct QEMU boots. After each lifecycle command, the harness checks bootc's
queued OSTree deployment and shuts down cleanly so OSTree can finalize the
boot entry. It then reads the active BLS entry, kernel, and initramfs from a
read-only `guestmount` of the original QCOW2. It does not convert the OCI or QCOW2 to a raw
disk image. The evidence workspace keeps `results.json`, command and serial
logs, and repeated OCI validation under the TaskRun name. PREEMPT_RT, health,
version, both payload hashes, and normal/anomaly inference are checked at
every boot. The corrected standalone EC2 run passed the three-boot sequence.
The standalone test uses the
local retained v4 manifest `sha256:50b54c877c94bd791f05836600f159c0da77b63b6589d2dd8407ffa428e5a6c4`,
which differs from the v4 manifest in the historical OpenShift retry above.
Its manifest-file SHA was recovered from the retained layout for the test;
it does not establish independent release approval.

The first EC2 run (`anomalynet-qemu-smoke-20261203150210-t5wn3o`) verified
the initial v3 boot and staged the exact retained v4 digest. `bootc switch`
exited 1, and the pre-shutdown boot-asset export failed before a v4 boot.
The run's QEMU processes and registry were gone after cleanup. The subsequent
run below uses the post-shutdown inspection path.

The replacement EC2 host is reachable over verified SSH and has the required
QEMU, cloud-init seed, Skopeo, rootless Podman, `guestmount`, and `guestunmount`.
On that host, the harness selected the BLS assets from a synthetic QCOW2;
the QCOW2's SHA-256 was identical before and after inspection. The full
standalone lifecycle run uses the two retained OCI layouts, with evidence under
`/var/tmp/anomalynet-qemu-fixed-20261203150744-i1u421/work/evidence` on EC2.
All three boots used `work/edge-device.qcow2`. The first and third boots had
the same OSTree checksum and deploy serial, and all three had distinct boot IDs.
Each passed both on-disk SHA-256 checks, PREEMPT_RT, health, version, and
normal/anomaly inference. The switch returned 1 with the known pruning error
after staging v4; the next boot verified that exact v4 digest. Rollback
returned 0 and booted the original v3 deployment. The run-scoped registry and
QEMU processes were cleaned up, and the evidence and disk were retained.
The local evidence copy is `artifacts/anomalynet-r3-standalone-20261203150744-i1u421/`;
its `results.json` SHA-256 is
`265199a06248b91bfe24ec9bbb43e921d0233b29e68502aa52b1ac2f96de3974`.

The replacement OpenShift API presents a certificate issued by `kube-apiserver-lb-signer`;
the local client needs that cluster's trusted CA or a trusted kubeconfig
before capability discovery and server-side dry-run can proceed. No resources
were submitted to the replacement cluster.

### R4 — Training handoff: not started

Implement and exercise the Tekton training entry point (OpenShift AI
`PyTorchJob` when available, otherwise a pinned CPU task), plus the
build-from-approved-release path that skips training. Pin and record training
inputs/settings, evaluation, output hashes, and explicit approval before
feeding a candidate through the same build, artifact, and deployment gates.

### R5 — Resource scope, credentials, commits, and journal: partial

The previous retry used dedicated labeled resources, a namespace-local SSH
Secret, internal-only image publication, and exact run-scoped cleanup. The
smoke-task/harness implementation and handoff documentation are now committed
locally; they have not been pushed. For the fresh-cluster execution, repeat
ownership/capability preflight, preserve the local-only publication boundary,
and document exact resource cleanup. Keep secrets out of Git. Update the
journal with fresh-cluster run IDs and immutable evidence, then complete the
sign-off table only when each request is fully verified. R5 remains partial
until that fresh-cluster closeout is complete.

## First steps in tomorrow's fresh clusters

1. Verify the new cluster context and required capabilities; use a dedicated
   namespace, fresh owned PVCs, and unique ownership labels. Do not reuse names
   or assume resources from the 2026-12-03 cluster persisted.
2. After review and server-side dry-run, apply the Phase 4/Phase 5 Tasks and Pipelines. Recreate the
   helper ConfigMap from the checked-in helper and create the SSH Secret from
   local credential files; never copy credentials into Git.
3. Run the pinned Phase 4 build and artifact validation, then retain its
   settings, hashes, index checksum, and manifest digest.
4. Run the negative artifact-gate test, then the same-disk v3 → v4 → v3
   deployment and rollback. Keep the simpler direct v4 boot smoke as supporting
   evidence, not a substitute for R3.
5. Complete the training/approval handoff, update this status and the journal,
   and set each R1–R5 result to Pass, Fail, or explicitly approved Deferred only
   after its checklist evidence is retained.
