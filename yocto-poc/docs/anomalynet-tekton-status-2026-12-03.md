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

The 2026-12-03 test proves one direct v4 install/boot and runtime smoke check;
it is not the required same-disk v3 → exact validated v4 → v3 sequence. Still
parameterize and run the checked-in harness through Tekton without manual SSH,
transfers, or guest recovery. Capture the switch result, boot/deployment
identity, both on-disk file hashes, health, version, PREEMPT_RT, and both
inference results at every boot, including a successful v3 rollback boot.
Retain structured evidence and confirm the run can be repeated from the
retained artifact without a Yocto rebuild.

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
2. Apply the checked-in Phase 4/Phase 5 Tasks and Pipelines. Recreate the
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
