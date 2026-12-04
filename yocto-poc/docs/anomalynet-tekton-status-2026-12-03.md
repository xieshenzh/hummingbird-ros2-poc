# AnomalyNet Tekton execution status — 2026-12-03

This is the handoff for continuing the checklist in fresh, empty OpenShift
clusters. The copied source checklist is
[`anomalynet-tekton-execution-checklist.md`](anomalynet-tekton-execution-checklist.md).
This document records the 2026-12-03 build and rollback evidence and what
still blocks R1–R5 sign-off.

## Current disposition

**Combined-image PoC passed; formal R1–R5 sign-off remains pending.** The
negative gate blocked deployment, and the corrected v4 build's exact validated
OCI digest booted and rolled back on one QCOW2. The v4 manifest-file hash came
from the archive and still needs independent approval for a release. The
[split-image PoC](anomalynet-runtime-model-split.md#parallel-tekton-smoke) passed
separately. Recreate dedicated, labeled resources for any fresh-cluster run.

## Earlier 2026-12-03 baseline: cloud smoke retry02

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
An SSH disconnect interrupted local log streaming; the EC2 build continued
and exited 0. All 3,566 BitBake tasks succeeded, including Buildah OCI assembly,
and `phase4-build.sh` exported and validated the hybrid OCI layout.
The settings, overlay, validated hybrid OCI, and validation report are retained
in `artifacts/anomalynet-r1-standalone-20261203150302-e4ddbg/`. The standalone
build's v4 OCI manifest is
`sha256:17f59f05355ba51e94c8fc1eb7aeb60b02b68cf4772bbab005630de63e945a07`.

The successful Tekton smoke (`r1-archive-smoke-ooxacq-03`) used source commit
`fc4ed0865906a8fc747c7fb372390e6938922a0e`, Poky commit
`0096c7084e2bcfb9f136e827a7fe94920744ac6a`, and the full builder mirrored to
the namespace-local OpenShift registry at
`sha256:ac1f3df7bf7ffbae9e3ee6dce3835d28fd294d763680d839a0db615d65ce06ef`.
The model inputs came from the retained v4 archive. The first run
was rejected because Tekton resolves the optional QEMU Task at startup even
when the smoke host is unset. After installing that Task, `-02` was blocked
before checkout: the clone pod required an affinity assistant labeled for a
different workspace than the one Tekton created. It was cancelled. `-03`
used a namespace-local copy of the Pipeline with one PVC-backed workspace
and task-level subpaths for source, model, output, and cache. No cluster-wide
setting was changed.

The retry completed at `2026-12-03T17:13:40Z`. Checkout, model staging,
resolved BitBake assertions, all 3,566 BitBake tasks (including Buildah OCI
assembly), and the final artifact gate passed. The gate verified both payload
hashes for `anomalynet-v4` on `linux/amd64` and recorded:

- OCI manifest: `sha256:e5c4b1ba38866605a5d659744ba1df83fc9b801cb214afbf3c15ec4d8ec6550b`
- OCI index SHA-256: `5f761152d769ae255b648e845fb88a8bda5cbc1a740e29d4fa0a6f21bbb0c3b7`
- Local evidence: `artifacts/anomalynet-r1-tekton-ooxacq-03/` (PipelineRun,
  TaskRuns, logs, KAS overlay, resolved settings, and validation reports).

The smoke left the OCI layout on its output PVC. Optional publication and
QEMU were skipped. For R1 sign-off, run with independently approved release
inputs and a checked-in workspace configuration that matches the target
cluster's scheduling requirements; retain the approved hybrid OCI layout.

### R2 — Exported-artifact gate: partial, sign-off pending

The earlier baseline preserved the v4 digest through its internal push. The
new R1 smoke also passed the final v4 artifact gate. Still provide independent
approval provenance for both expected payload hashes. Run the checklist's
negative case (v4 sidecars with v3 OCI payload) through the full Tekton
pipeline, retain evidence that the final gate rejects it, and show that its
deployment task is skipped. Retain the approved layout and pass its exact
manifest digest to R3.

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

The user authorized trusting the replacement OpenShift API CA. Login used a
separate kubeconfig pinned to that CA. Tekton v1 admission accepted the Phase 4
and Phase 5 definitions, and the run uses the dedicated namespace
`anomalynet-tekton-20261203-ooxacq` and source commit
`fc4ed0865906a8fc747c7fb372390e6938922a0e`.

The first Tekton smoke (`r3-archive-smoke-ooxacq`) was rejected by TaskRun
validation because this cluster's Tekton configuration allows only one PVC
per TaskRun. The retry (`r3-archive-smoke-ooxacq-02`) binds the source, artifacts,
and evidence workspaces to distinct subdirectories of one owned PVC. It used
retained v3 `sha256:47d5de07e3bf9d6ee0a6a9a1f4360d6e9845b9ce2692cc17fca763566e178637`
and retained v4 `sha256:50b54c877c94bd791f05836600f159c0da77b63b6589d2dd8407ffa428e5a6c4`.
The retry succeeded at 16:14:20 UTC. Tekton confirmed three boots on the same
QCOW2, the exact v4 digest after the switch, and the original v3 deployment
after rollback. The switch exited 1 with the known pruning error; rollback
exited 0. The full evidence is in `artifacts/anomalynet-r3-tekton-ooxacq-02/`;
its `results.json` SHA-256 is
`8bf51f782b8eaef3f5f5350e355cc078476d5934980100c587aa47c21f88972a`.
The EC2 run directory, registry, and QEMU processes were cleaned up. The
staging and evidence-reader pods and the SSH Secret were deleted; the PVCs
and Tekton records were retained. For R3 sign-off, repeat the lifecycle against
the exact v4 digest from the approved R1 build after the R2 artifact gate.

### R4 — Training handoff: not started

Implement and exercise the Tekton training entry point (OpenShift AI
`PyTorchJob` when available, otherwise a pinned CPU task), plus the
build-from-approved-release path that skips training. Pin and record training
inputs/settings, evaluation, output hashes, and explicit approval before
feeding a candidate through the same build, artifact, and deployment gates.

### R5 — Resource scope, credentials, commits, and journal: partial

The smoke runs used dedicated resources and run-scoped cleanup as recorded
above. The builder was mirrored only to the internal registry. The R1/R3
implementation commit `fc4ed0865906a8fc747c7fb372390e6938922a0e` was pushed
to `origin/yocto-bootc-chunked-inference` and fetched by the build. The
[journal](journal.md#2026-12-03--anomalynet-r1-build-and-r3-rollback-smokes)
records the run IDs and artifact identities. R5 closeout remains pending for
the approved execution.

## Combined-image PoC closeout: `combined-poc-bc2c81`

- `combined-poc-bc2c81-negative` reached the real final gate with v4 sidecars and
  a v3 OCI payload. The gate rejected the embedded model SHA-256 and Tekton
  skipped `qemu-smoke` even though its condition was enabled.
- `combined-poc-bc2c81-positive` validated `sha256:e5c4b1ba38866605a5d659744ba1df83fc9b801cb214afbf3c15ec4d8ec6550b`.
  The first lifecycle staged that exact digest, but its deployment had no
  initramfs. The global basename override had renamed the separate initramfs
  recipe's output, so rootfs assembly did not find it. The failure and boot-asset
  inspection are archived under `artifacts/combined-poc-bc2c81/lifecycle/`.
- `combined-poc-bc2c81-bootfix-positive` built from `fc4ed0865906a8fc747c7fb372390e6938922a0e`
  plus local patch SHA-256 `06a05b7187046a16e08f549e2b1aba68347cd5c09f6f20488dbc2ae0482e5dc8`.
  It passed all 3,566 BitBake tasks and final validation. The v4 OCI manifest
  was `sha256:b8de54de79db0e53460ae948eaf35f239a723c23b6d6fb37b0941ecde626f406`
  and the index SHA-256 was `f134e9e0a0f5498a94b1049d2208adb49908a3b790e7a15b6f5300daffd6f2cf`.
  Both the PREEMPT_RT kernel and initramfs were confirmed in the retained layout.
- `combined-poc-bc2c81-bootfix-lifecycle` booted v3, booted that exact v4
  digest, then booted the original v3 deployment on the same QCOW2. Its
  checksum and serial were `02d0831724db634f2484d985141f1d67f65b64660a0bdd998281a966a52feecb.0`
  before and after rollback. Every boot verified PREEMPT_RT, health, release,
  both on-disk hashes, and both classification paths. v4 changed both sets of
  logits; rollback restored the exact v3 outputs. The switch returned 1 after
  staging v4 (`Pruning: Listing images: No such file or directory`); rollback
  returned 0. The full trace and cleanup log are in
  `artifacts/combined-poc-bc2c81-bootfix/lifecycle/`; PVCs and Tekton records
  were retained. R4 was deferred for the fixture-based PoC.

## Next approved execution

1. Verify the new cluster context and required capabilities; use a dedicated
   namespace, fresh owned PVCs, and unique ownership labels. Do not reuse names
   or assume resources from the 2026-12-03 cluster persisted.
2. After review and server-side dry-run, apply the Phase 4/Phase 5 Tasks and Pipelines. Recreate the
   helper ConfigMap if running the direct v4 smoke and create the SSH Secret
   from local credential files.
3. Obtain the independent approved v4 manifest-file SHA-256. Run the pinned
   Phase 4 build and artifact validation with that input, then retain the
   layout, settings, hashes, index checksum, and manifest digest.
4. Run the negative artifact-gate test, then the same-disk v3 → v4 → v3
   deployment and rollback using the exact approved v4 layout from step 3.
5. Complete the training/approval handoff, update this status and the journal,
   and set each R1–R5 result to Pass, Fail, or explicitly approved Deferred only
   after its checklist evidence is retained.
