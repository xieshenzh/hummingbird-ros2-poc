# Split the AnomalyNet bootc runtime and model images

**Next implementation goal · 2026-12-03 · proposed, not implemented**

Build the x86_64 PREEMPT_RT runtime once with Yocto. Package v3 and v4 model releases separately as data-only OCI images outside BitBake. Install the runtime on one QCOW2 and serve v3 → v4 → v3 without changing the OS deployment, rebooting the guest, or contacting a registry for rollback. Keep the existing combined image and its release checklist as a separate supported path.

## Starting point

- Repository: `hummingbird-ros2-poc`, branch `yocto-bootc-chunked-inference`. Paths below are relative to `yocto-poc/bootc-chunked-inference/` unless stated otherwise. The combined-image implementation is at `fc4ed0865906a8fc747c7fb372390e6938922a0e`; the December 3 results are recorded in `yocto-poc/docs/anomalynet-tekton-status-2026-12-03.md`.
- `r1-archive-smoke-ooxacq-03` demonstrated a cold Tekton build and final OCI validation. `r3-archive-smoke-ooxacq-02` demonstrated a same-QCOW2 OS switch and rollback using a different retained v4 digest. Neither tested independent model activation. Their release sign-off stays open and need not block split development.
- The OpenShift amd64 node and Fedora x86_64 EC2 host were reachable on December 3. The host had QEMU, `qemu-img`, `guestmount`, Skopeo, Podman, and 54 GiB free under `/var/tmp`. Software emulation is adequate for functional checks, not RT latency claims. Recheck access, storage, tool availability, and builder pullability before a new run. The old cluster SSH Secret was deleted.
- Development inputs exist under repository-root `artifacts/anomalynet-v3-repro-03/` and `artifacts/anomalynet-v4-repro-02/`. The expected v4 manifest-file hash used for smoke came from the archive itself. Label those results as smoke; promotion requires the hash from an independent approved release record.

## Deliverables and implementation order

### 1. Specify the artifact contract and package two model fixtures

- Define a versioned release record outside both images: runtime OCI manifest digest, model OCI manifest digest, model release and format, and expected SHA-256 for `model.json` and `model-manifest.json`. Distinguish the OCI manifest digest from the hash of the model metadata file. Bind approvals to immutable inputs rather than registry tags.
- Add a packager under `scripts/` that accepts a release directory (including output from the existing training script). Preserve the two file contents byte-for-byte in a data-only OCI layout with no executable or entrypoint. Use stable paths and archive metadata; packaging the same inputs twice should produce the same model digest.
- Reuse the OCI descriptor and hash checks in `scripts/validate-oci-model.py` where applicable. Enforce a narrow model layout: only the agreed regular files, no links or path traversal; verify format, release, both hashes, and the supported AnomalyNet tensor dimensions and class order. Do not require the combined image's OS layout or labels.
- **Gate:** produce and revalidate v3 and v4 locally without KAS or BitBake. Reject a wrong expected hash, v3 payload with v4 metadata, a corrupt blob, and an incompatible model before activation.

### 2. Build and provision a runtime that contains no model

- Add a sibling to `meta-chunked-bootc/recipes-core/images/generic-inference-bootc-image.bb` with a split-specific KAS entry. Keep bootc, the RT kernel, and `edge-inference-service`; omit `edge-inference-model`. Separate model-specific dependencies, validation, and release stamps from runtime inputs. Changing the selected weights must not change the runtime build configuration or require another runtime build.
- Implement the guest-side fetch and validation path early. The existing registry and Skopeo on the EC2 **host** do not supply a client inside the guest. Select and package the client needed to fetch by digest; verify its dependencies, registry reachability, and offline use of already validated bytes. Install into root-owned, digest-named directories under `/var/lib/edge-inference/`, with read-only access for the service account.
- Use the service's existing `EDGE_MODEL_PATH` through a split-only systemd override. Keep the combined path `/opt/edge-inference/model/model.json` unchanged. Without a model, the guest must boot normally and inference must not advertise readiness or enter a restart loop. Define this as an explicit unprovisioned state.
- **Gate:** build and inspect the final runtime OCI, including its layers, for absence of weights and model metadata. Boot it on a disposable QCOW2, verify PREEMPT_RT and bootc identity, provision v3 from the run registry, and check `/version`, readiness, and known inference outputs.

### 3. Activate and roll back models safely

- Serialize updates. Download to a temporary directory on the same filesystem and validate all bytes before exposing a candidate. Keep the previous working directory. Have each service process load both files from one resolved, immutable directory; `edge-inference.py` reads them at startup, so changing a symlink alone is insufficient.
- Persist the previous and candidate identities before atomically selecting the candidate and restarting only the service. Verify `/ready`, `/healthz`, `/version`, and both reference classifications before recording success. On failure, restore the previous selection and restart. Reapplying an already active, healthy digest must be a no-op.
- At boot, resolve incomplete activation before declaring readiness. Because `/var` persists across bootc deployments, never assume an OS rollback restores the model: check compatibility against the booted runtime, restore a retained approved pairing if available, otherwise stay unready. Keep at least the active and last known-good model; do not discard rollback data during staging.
- **Gate:** perform v3 → v4 → v3 on the same running guest. Disconnect the registry before rollback. Capture identical boot ID, OSTree checksum and deploy serial, and runtime OCI digest at each stage; capture the changing model digest, both file hashes, health, version, classifications, probabilities, and logits using the existing 32-sample inputs.

### 4. Automate the proven path in Tekton

- Provide separately invocable runtime-build, model-package, and pairing-verification operations. A weights-only run accepts an existing runtime digest and has no dependency on the Yocto build task. Preserve the existing combined-image pipeline and harness behavior.
- Use a checked-in Pipeline and PipelineRun template with the scheduling pattern that worked on this cluster: one dedicated PVC-backed Pipeline workspace and separate task-level subpaths. Pin source, builder, runner, registry, and input digests. Archive resolved BitBake settings, both final gate reports, the pairing record, and the run IDs. Publication remains opt-in.
- Reuse the Fedora installer, per-run loopback registry, guest access, and capture helpers from `scripts/same-disk-rollback-check.py`. Implement a separate model lifecycle scenario: no `bootc switch`, OS rollback, or reboot for a weights-only transition. Use the original QCOW2 throughout; no raw conversion or host disk writes.
- Before submission, review and push the implementation commit, confirm remote SHA and image pullability, check ownership, create a fresh labeled namespace/PVC and namespace-local SSH Secret, and validate manifests with server-side dry-run. Collect evidence before deleting only the resources created for the run. Do not depend on earlier Secrets, PVCs, or cluster-wide changes.

## Acceptance and handoff

| Scenario | Evidence required |
|---|---|
| Independent update and offline rollback | A passing Tekton run with one runtime digest and deployment, one QCOW2, unchanged boot ID, two model OCI digests, and v3 → v4 → original v3 inference. No runtime build in the weights-only run. |
| Invalid or incompatible candidate | Artifact or compatibility gate rejects it; the prior model remains ready and its on-disk hashes and predictions do not change. |
| Interrupted activation | Interrupt before selection and again after selection but before success is recorded. Reboot the same disk for these recovery tests; verify a complete valid pairing or an explicit unready state, never mixed files. |
| OS/model compatibility | Separately exercise an OS rollback on the same disk with persistent model storage. Record the pairing served by the restored runtime, or the explicit unready result for an unsupported pairing. |
| Combined-image regression | Existing combined build and inference path still pass; combined-image rollout and rollback retain their original semantics. |
| Release closeout | Record Git SHA, provenance of independently approved hashes, exact runtime and model digests, PipelineRun IDs, per-stage results, recovery tests, and cleanup in the project journal. Keep archive-derived smoke evidence distinct from release approval. |

**First milestone:** a single Tekton-built, model-free runtime serves v3 then v4 on one continuously running QCOW2. Finish offline rollback, interruption recovery, and the independent release evidence before marking the split complete.
