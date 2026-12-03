# AnomalyNet combined bootc release — execution and sign-off checklist

**Status (2026-12-03):** R1 and R3 passed separate Tekton smoke runs. The
approved-release build and rollback of its exact output remain pending. See
the [dated status](anomalynet-tekton-status-2026-12-03.md) for the full record.

**Scope:** Make the existing combined, chunked AnomalyNet bootc image reproducible from training or an approved release through Tekton verification and deployment. Deployment here means the dedicated disposable EC2/QEMU verification guest. The runtime/weights image split and rollout to other targets are deferred.

**Baseline:** `anomalynet-v4-yocto-bootc-repro-02` built the corrected x86_64 hybrid OCI image. The same-disk EC2/QEMU switch booted v4 and retained v3. The recorded test did not boot the rollback or independently hash both on-disk files at every boot. The subsequent Buildah change (`56d0370`) was not exercised by that run.

**Approved v4 model SHA-256:** `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb`. Obtain the independent manifest file SHA-256 from the approved release input before the build; do not derive the expected value from the built artifact.

## Execution progress (not sign-off)

On 2026-12-03, `r1-archive-smoke-ooxacq-03` built and validated v4 OCI
`sha256:e5c4b1ba38866605a5d659744ba1df83fc9b801cb214afbf3c15ec4d8ec6550b`.
It used retained v4 inputs and a namespace-local workspace adaptation.
`r3-archive-smoke-ooxacq-02` passed the same-QCOW2 v3 → v4 → original v3
sequence with retained v4 OCI
`sha256:50b54c877c94bd791f05836600f159c0da77b63b6589d2dd8407ffa428e5a6c4`.
For release sign-off, obtain the independently approved manifest-file hash,
build with a checked-in workspace configuration, and pass the exact approved
OCI layout from the final gate into the three-boot run.

As of 2026-12-02, local work has hardened `scripts/validate-oci-model.py`,
added six regression tests, and updated the Tekton promotion definition to
require pinned source/builder inputs, independently supplied model and
manifest hashes, per-run work directories, a final exported-layout gate,
structured artifact identity, and mounted registry auth with TLS verification.
The README and `yocto-poc/docs/journal.md` record the changes and test evidence.

The 2026-12-02 local regression checks passed, including validation of the archived v3 OCI
against hashes from its checked-in release. The archived v4 OCI also passed
using its model SHA and a manifest SHA extracted from that same artifact; that
is only a smoke test, not independent v4 manifest approval. The updated
Pipeline passed an OpenShift server-side dry-run; no cluster object was
persisted. The current project is shared `default`; the existing prior-run
namespace/PVCs were not reused. SSH to the supplied Fedora 44 x86_64 EC2 host
works, and a read-only preflight confirmed QEMU and supporting tools. No guest
was run and no disks were touched; the unmounted 80 GiB NVMe device's ownership
is unverified. AWS STS identity validation fails, but SSH is available. The
local changes remain unpushed; because Tekton clones remote Git, the user must
push a reviewed commit before a real run. The independent v4 manifest SHA,
KAS branch/release rewrite, deployment task, fine-tuning entry point, and
end-to-end execution remain open. **All R1–R5 sign-off rows stay Pending.**

## Requests to fulfill

| ID | Request | Completion evidence |
| --- | --- | --- |
| R1 | Build the corrected combined v4 image with Yocto/KAS under Tekton. Parameterize release, KAS configuration, model source/path, format, machine/architecture, and image/output settings. Use fresh build state and pinned inputs. | Approved-release PipelineRun, resolved BitBake settings, source commit, builder digest, and archived hybrid OCI layout. |
| R2 | Verify the release and actual manifest and model file hashes inside the final OCI artifact. Archive it and deploy that exact artifact. | Final artifact-gate result, layout index checksum, selected OCI manifest digest, independent SHA-256 values for both payload files, and wrong-payload rejection result. |
| R3 | Use Tekton to carry out a real same-disk v3 → v4 switch. Compare deployment identity, `/version`, embedded metadata, `/healthz`, and normal/anomaly inference. Verify rollback as an additional confidence check. | Positive PipelineRun and structured before/switch/after/rollback results, including a successful v3 boot after rollback. |
| R4 | Let Tekton invoke and monitor fine-tuning outside BitBake, with an approved-release path that can skip training. | Training PipelineRun, pinned inputs, evaluation and output hashes, approval record, and the approved candidate release PipelineRun. |
| R5 | Preserve unrelated work, protect credentials, use only owned cluster resources and disposable guest disks, and document the outcome. Include the actual assisting model name in new commits. | Ownership and cleanup record, reviewed commit messages, and journal links to retained run evidence. |

## Execution checklist

### 1. Reproducible Yocto build — R1, R5

- [ ] Pin the Git commit and builder digest. Preflight builder tools, target architecture, workspace access, scheduling, and storage before the cold build.
- [ ] Use explicit KAS/BitBake configuration for run-varying inputs. Assert resolved settings before compilation; remove the release-value text rewrite and implicit fallback.
- [ ] Isolate checkout, build state, and output per run. Reuse verified downloads and sstate only. Account for OCI assembly inputs in BitBake task signatures so routine correctness does not depend on forcing tasks.
- [ ] Exercise the Buildah change in a fresh, owned workspace. Capture the checked-in PipelineRun and build evidence without ad hoc source edits, stale-state recovery, or manual relabeling during the run.

### 2. Exported-artifact gate — R2, R5

- [ ] Validate the exact exported hybrid OCI layout in Tekton’s final artifact task. Verify the expected platform, selected OCI manifest and referenced blobs, and effective files after applying the layers.
- [ ] Check the embedded release and format, independently hash both payload files, and compare them with the approved inputs. Record the model SHA, manifest file SHA, OCI manifest digest, and layout index checksum separately.
- [ ] Run the regression with v4 sidecars and v3 OCI contents. Confirm that the final gate rejects it and that the deployment task does not run.
- [ ] Retain the approved layout and pass its immutable identity to deployment. If transfer uses a test registry, verify the deployment digest there. Keep external publication opt-in; use mounted credentials and TLS verification for authenticated registries.

### 3. Tekton-driven deployment and rollback — R3, R5

- [ ] Parameterize the checked-in EC2/QEMU harness with separate source and target digests, releases, and expected hashes. Use run-specific ports and directories, select images by digest, and resolve boot entries through their OSTree deployments.
- [ ] Scope cleanup to tracked resources created by the run. Remove broad cleanup such as `losetup -D`. Preflight ownership and host capabilities before provisioning or deployment.
- [ ] Run the approved v3 → exact validated v4 → v3 sequence on one disposable disk, with Tekton invoking the harness without manual SSH, transfers, or guest recovery.
- [ ] At every boot, capture `bootc status`, `/version`, `/healthz`, both on-disk file hashes, PREEMPT_RT status, and normal/anomaly inference using the same generated 32-sample inputs. Record classifications, probabilities, and logits.
- [ ] Record the switch command’s exit code and output separately from the staged and booted digests. Preserve evidence of the known pruning error if it recurs; verify that the expected deployment actually staged and booted.
- [ ] Retain logs and structured results. Confirm deployment verification can be rerun against the retained artifact without a Yocto rebuild.

### 4. Optional training entry point — R4, R5

- [ ] Keep a build-from-approved-release entry point that verifies supplied model and manifest hashes without training.
- [ ] Add a Tekton training entry point that submits and monitors the existing OpenShift AI `PyTorchJob` where available, or runs the same script in a pinned CPU Tekton task. Pin the training image, source model, dataset, and training settings; use a dedicated output location.
- [ ] Record evaluation results and both output file hashes. Require explicit approval before promotion. A new candidate receives a new release identity; a run claiming to reproduce v4 must match the approved v4 hash.
- [ ] Feed the approved candidate into the same Yocto build, artifact gates, and deployment workflow. Retain the training output so a build or deployment retry does not retrain.

### 5. Evidence and closeout — R1–R5

- [ ] Update `yocto-poc/docs/journal.md` with PipelineRun IDs, immutable artifact identities, and evidence locations. Keep baseline results distinct from this execution.
- [ ] Confirm the verification guest and temporary resources were cleaned up or deliberately retained by exact identity; confirm unrelated local and shared resources were preserved.
- [ ] Verify new commit messages include `Purpose:`, `Approach:`, and `Assisted-by:` with the actual model name. Check that commits and retained evidence contain no credentials.

## Sign-off record

Fill in the evidence links and sign only after execution. For each request, record **Pass**, **Fail**, or **Deferred with explicit approval**. Any failed or unverified item stays open. The combined-image improvement work is ready to close when the approved-release run, negative artifact test, real rollback boot, and approved training handoff are verified.

| Request | Result | Evidence (run ID, digest, log or report) | Reviewer initials / date |
| --- | --- | --- | --- |
| R1 — Reproducible build | Pending | [`r1-archive-smoke-ooxacq-03`](anomalynet-tekton-status-2026-12-03.md#r1--reproducible-yocto-build-partial-sign-off-pending) passed; approved-release run pending. | |
| R2 — Exported artifact and negative test | Pending | | |
| R3 — Deployment and rollback | Pending | [`r3-archive-smoke-ooxacq-02`](anomalynet-tekton-status-2026-12-03.md#r3--tekton-deployment-and-rollback-partial-sign-off-pending) passed with retained v4; approved artifact run pending. | |
| R4 — Training handoff | Pending | | |
| R5 — Resource scope, credentials, commits, and journal | Pending | | |

- Executed by / date:
- Reviewed and signed off by / date:
- Approved exceptions and rationale:
- Final disposition:
