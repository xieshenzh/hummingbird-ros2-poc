# Split the AnomalyNet bootc runtime and model images

**2026-12-03 · standalone and Tekton smoke passed; release sign-off pending**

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

## Implementation and evidence

The standalone model packager (`scripts/model-oci.py pack`) takes a release directory, a new OCI output directory, the release name, and the two independently supplied SHA-256 values. `verify` takes the layout, release, both hashes, and `--digest`. The approved pairing is a separate JSON document with `schema_version: 1`, `release`, `format: "json-anomalynet"`, `runtime_digest`, `model_digest`, `model_sha256`, and `model_manifest_sha256`. The first two digests use `sha256:<hex>`; the two file hashes are bare lowercase hex. Pass the pairing through the trusted release channel separately from the registry.

The guest accepts `edge-model activate <pairing.json> <registry/repository>` as root. Registry copies preserve the approved digest; `--authfile` can supply registry credentials. The unauthenticated `--test-registry` mode is limited to QEMU's `10.0.2.2:<port>`. `edge-model status` records deployment and model evidence; `edge-model rollback` requires only the previously validated bytes under `/var/lib/edge-inference/`. The recovery service clears any pending selection before inference starts and checks the pairing against the actual booted runtime digest.

### Standalone smoke

The two retained fixtures were packaged on macOS and reproduced by the Debian builder. Skopeo copied each through a run-scoped EC2 registry and back to an OCI layout without changing its manifest digest. The layouts, reports, and transport log are retained under `artifacts/anomalynet-split-model-smoke-20261203/`:

| Release | Model-only OCI manifest digest |
|---|---|
| `anomalynet-v3` | `sha256:02ab61803ec449af4a58d1a5f1e68ec2b96df91e151446b55e149e1396eb525f` |
| `anomalynet-v4` | `sha256:6648244862ce9560dcbb7dcae013d4eeea2d20c76c74d3081897ab6abc121a07` |

`scripts/build-anomalynet-runtime.sh <new-output-dir> <cache-dir> <builder-digest>` runs inside the pinned Yocto builder. It records resolved BitBake settings and gates the hybrid OCI image for model absence and required runtime files. `scripts/model-lifecycle-check.py` accepts that layout, both model layouts, and both pairing records. `--verify-recovery` interrupts the actual guest activation process before writing the pending selection and again after the candidate serves inference but before commit. The harness reboots the same disk after each interruption and checks that v3 is ready and the pending selection is cleared. `--alternate-runtime-layout` switches to a distinct runtime without a matching pairing, checks that inference is inactive, and rolls back to the original runtime on the same disk.

The existing inference service reported ready and healthy with both reference classifications for v3, v4, and v3 again in three host processes (`host-inference.jsonl`). All 18 local regression tests passed; OpenShift admitted the Task and Pipeline on server-side dry-run.

The first standalone build exposed a task-ordering race: split `do_rootfs` looked for `bzImage` while the kernel's deployment task was still running. With explicit dependencies on both boot assets, the `review04` rebuild passed all 3,563 BitBake tasks and the model-free `linux/amd64` OCI gate. Its manifest digest is `sha256:1ae643cbcb7f54fece65ce37033f73e7e0f81d331d14784e117c6857925157d5`; the source archive is `sha256:56322e4f744cc3af72c52d6f3be094f7440934db7119fbe1970675cb7937155b`. Build logs, resolved settings, and OCI validation are under `artifacts/anomalynet-split-model-smoke-20261203/runtime-review04/`.

The first QCOW2 boot reported `6.6.162-rt31-yocto-preempt-rt` and `PREEMPT_RT` on the serial console. The lifecycle harness stopped at its initial boot-ID assertion because it compared SSH output containing a diagnostic line with the guest UUID; evidence is under `artifacts/anomalynet-split-model-smoke-20261203/qemu-04/`. Run `06` uses the corrected harness against the same runtime digest for the live swap and simulated persisted-checkpoint reboots. Run `08` is queued separately for explicit activation-process interruption and reboot. The separately versioned `anomalynet-runtime-os-compat` build passed the model-free OCI gate with digest `sha256:66a60cb8f77d7148903a6a6b7bed51da166f8d4041f38540ec6d5e96818d5b12`; build evidence is under `artifacts/anomalynet-split-model-smoke-20261203/runtime-alternate01/`. Its unpaired-OS scenario (run `07`) and the other follow-up guest results are pending.

Run `06` was stopped after the Fedora installer VM reported a Cloud-init dependency failure, produced no new serial output for over ten minutes, and never accepted SSH. The target QCOW2 had not yet been installed. Logs are under `artifacts/anomalynet-split-model-smoke-20261203/qemu-06/`. The retry runs the live swap and explicit activation-process interruptions in run `08`, followed by the separate OS compatibility scenario in run `07`.

Run `08` passed. A single QCOW2 served v3 → v4 → the original v3, with the registry removed before rollback. Both rejected candidates left the original service running. The live observations all have boot ID `06763df2-b7e6-4109-856d-ae43fffc722c`, runtime digest `sha256:1ae643cbcb7f54fece65ce37033f73e7e0f81d331d14784e117c6857925157d5`, and OSTree deployment `bcdda6c6ee8115eb7ef6469d059a7d1c15db7b8e7cb813e46002d03d7873e1d2.0`. Every observation recorded `PREEMPT_RT`, both on-disk hashes, readiness, health, release identity, and both expected inference classifications. Each interrupted activation was followed by a reboot of the same disk; both boots recovered the original v3, with different boot IDs and the same OSTree deployment. Results, exact pairings, serial output, and interruption logs are under `artifacts/anomalynet-split-model-smoke-20261203/qemu-08/`.

Run `07` passed the separate OS compatibility and rollback scenario. On one QCOW2, the alternate runtime booted as OSTree deployment `2ec96d4227e56e7cec50a411c8bcff048b522f825570e6cd24f476ebf5ab5844.0`, left inference inactive without a matching pairing, and preserved the previously verified v3 selection. `bootc switch` staged the exact alternate digest before returning `1` with `Pruning: Listing images: No such file or directory`; `bootc rollback` returned `0`. After reboot, the original deployment `115acf23d1b93a93f50b2ba5a5a580fea6a1ace5d6e13faf663c9b72892796ee.0` restored PREEMPT_RT and healthy v3 inference with both expected payload hashes and classifications. Results and bootc/serial logs are under `artifacts/anomalynet-split-model-smoke-20261203/qemu-07/`.

### Tekton inputs and outputs

Use `openshift/tekton-anomalynet-split.yaml` and `openshift/tekton-anomalynet-split-runs.yaml` after review and push. The runtime `TaskRun` and the model-only `PipelineRun` use one owned PVC each. On the model-test PVC, stage `split/runtime-runs/<runtime-taskrun>/anomalynet-runtime-image-hybrid.oci/` and `split/inputs/<input-id>/` containing `v3.json`, `v4.json`, and separate `v3/` and `v4/` payload directories. The model-only tasks share the PVC's `split` subpath and write model layouts to `model-runs/<pipelinerun>/` and verification evidence to `evidence/<verification-taskrun>/`, relative to that subpath. A standalone `package-model` or `verify-lifecycle` TaskRun may supply `model-run-id` explicitly. The verification task requires the namespace-local `anomalynet-model-vm-ssh` Secret with `privateKey` and `knownHosts` keys.

The archive-derived v4 manifest-file hash remains smoke-only. The split implementation review, Tekton execution, and independently approved release sign-off are separate gates.

### Parallel Tekton smoke

Namespace `anomalynet-split-20261203-h5kkxj` uses commit `19a4841b7a6e0786f1a2e6c6e1686b58a0640aa5`. The `split-runtime-build` TaskRun builds on its own PVC. Independent TaskRuns `split-package-v3-py315` and `split-package-v4-py315` passed while the runtime build was running, reproducing both standalone model OCI digests and both file hashes per model. The OCI layouts, logs, and validation are under `artifacts/anomalynet-split-tekton-h5kkxj/`.

The first packaging attempts exposed an outdated fixture record and then a compression default mismatch: Python 3.11 uses gzip level 9; the smoke artifacts were built with level 6, the Python 3.15 default. The successful packaging runs used the schema-v1 fixture records and a digest-pinned Python 3.15 image. Model packaging kept the expected OCI digests fixed. The model-only lifecycle PipelineRun used smoke pairings that bound those verified model digests to the new runtime digest.

The runtime TaskRun completed all 3,563 BitBake tasks and passed the model-free `linux/amd64` OCI gate. Its manifest digest is `sha256:6e4801666bc9d6917e753d1d9b0eec80a1d86ccffe81baee0be8e71d869c3964`. The runtime gate report, resolved settings, and build log are archived alongside the model evidence.

The model-only PipelineRun `split-model-lifecycle` passed both packaging tasks and `split-model-lifecycle-verify`. One QCOW2 served v3 → v4 → the original v3 with the registry removed before rollback. Boot ID `2ed40300-d51c-4f03-b74e-4f5d56294e65`, the runtime OCI digest above, and OSTree deployment `bf2caeececfe39e7d544a25cf82155e23e21c6f13b7e5a225ab796737a2ceb22.0` stayed fixed. The guest reported PREEMPT_RT at every stage. Both invalid candidates were rejected, and all observations matched the expected on-disk file hashes, release, readiness, health, and normal/anomaly classifications. Exact pairings, pipeline records, task logs, serial output, and observations are archived under `artifacts/anomalynet-split-tekton-h5kkxj/lifecycle/`. The EC2 harness removed its run directory after collecting evidence. Interruption recovery and OS rollback were verified separately in the standalone runs above.

The two reference inputs kept their expected classifications after the v4 upgrade, while both sets of logits changed. Offline rollback restored the exact original v3 outputs for both inputs. After archiving the results, the run-owned SSH Secret and staging pods were removed; the Tekton records and PVCs were retained.
