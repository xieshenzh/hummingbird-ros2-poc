#!/usr/bin/env python3
"""Run a digest-pinned v3 -> v4 -> v3 lifecycle on one disposable x86_64 disk."""

import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import select
import re
import shlex
import shutil
import socket
import subprocess
import time
import urllib.request


DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
RELEASE_RE = re.compile(r"^anomalynet-[A-Za-z0-9._-]+$")


def run(argv, *, check=True, capture=False, **kwargs):
    return subprocess.run(
        argv, check=check, text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        **kwargs,
    )


def load_validator(path):
    spec = importlib.util.spec_from_file_location("validate_oci_model", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_input(validator, layout, release, model_sha, manifest_sha, digest):
    if not RELEASE_RE.fullmatch(release):
        raise ValueError("invalid model release: " + release)
    if not re.fullmatch(r"[0-9a-f]{64}", model_sha) or not re.fullmatch(r"[0-9a-f]{64}", manifest_sha):
        raise ValueError("model and manifest hashes must be 64 lowercase hex characters")
    if not DIGEST_RE.fullmatch(digest):
        raise ValueError("OCI manifest digest must be sha256:<64 lowercase hex>")
    identity = validator.validate(pathlib.Path(layout), release, model_sha, manifest_sha,
                                 expected_platform="linux/amd64", expected_format="json-anomalynet")
    if identity["oci_manifest_digest"] != digest:
        raise ValueError("OCI manifest digest mismatch: %s != %s" %
                         (identity["oci_manifest_digest"], digest))
    return identity


def reserve_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_registry(name, image):
    if not re.fullmatch(r"[A-Za-z0-9.:/_-]+@sha256:[0-9a-f]{64}", image):
        raise ValueError("registry image must be pinned by digest")
    port = reserve_port()
    container = run([
        "podman", "run", "--detach", "--name", name,
        "--label", "app.kubernetes.io/part-of=hummingbird-phase5",
        "--label", "hummingbird.io/owner=opencode-phase5",
        "--label", "hummingbird.io/run=" + name,
        "--publish", "127.0.0.1:%d:5000" % port,
        image,
    ], capture=True).stdout.strip()
    try:
        for _ in range(60):
            result = run(["curl", "--silent", "--fail", "--max-time", "2",
                          "http://127.0.0.1:%d/v2/" % port],
                         check=False, capture=True)
            if result.returncode == 0:
                return port, container
            time.sleep(1)
        raise RuntimeError("run-scoped OCI registry did not become ready")
    except Exception:
        run(["podman", "rm", "--force", "--volumes", container], check=False)
        raise


def push_layout(layout, tag, expected_digest, port, digest_file):
    index = json.loads((pathlib.Path(layout) / "index.json").read_text(encoding="utf-8"))
    entries = index["manifests"]
    descriptor = next(entry for entry in entries if entry["digest"] == expected_digest)
    ref = descriptor.get("annotations", {}).get("org.opencontainers.image.ref.name")
    if not ref and len(entries) != 1:
        raise ValueError("expected OCI manifest is unnamed in a multi-image layout")
    source = "oci:" + str(layout) + (":" + ref if ref else "")
    destination = "docker://127.0.0.1:%d/anomalynet/edge:%s" % (port, tag)
    run([
        "skopeo", "copy", "--preserve-digests", "--dest-tls-verify=false",
        "--digestfile", str(digest_file), source, destination,
    ])
    copied_digest = digest_file.read_text(encoding="utf-8").strip()
    if copied_digest != expected_digest:
        raise ValueError("registry copy changed manifest digest: %s != %s" %
                         (copied_digest, expected_digest))
    request = urllib.request.Request(
        "http://127.0.0.1:%d/v2/anomalynet/edge/manifests/%s" % (port, expected_digest),
        headers={"Accept": "application/vnd.oci.image.manifest.v1+json"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        observed = "sha256:" + hashlib.sha256(response.read()).hexdigest()
    if observed != expected_digest:
        raise ValueError("registry manifest digest mismatch: %s != %s" %
                         (observed, expected_digest))
    return "10.0.2.2:%d/anomalynet/edge@%s" % (port, expected_digest)


def ssh_args(key, port):
    return ["ssh", "-i", str(key), "-p", str(port), "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null", "root@127.0.0.1"]


def guest_script(key, port, script, *, check=True, timeout=300):
    command = ssh_args(key, port) + ["sh", "-s"]
    result = subprocess.run(command, input=script, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError("guest command failed (%d):\n%s" %
                           (result.returncode, result.stdout))
    return result


def boot_vm(evidence_dir, disk, kernel, initrd, kargs, name):
    port = reserve_port()
    logfile = evidence_dir / (name + ".serial.log")
    with logfile.open("wb") as log:
        process = subprocess.Popen([
        "qemu-system-x86_64", "-name", evidence_dir.parent.parent.name + "-" + name, "-cpu", "max",
        "-M", "q35", "-m", "2048", "-smp", "2", "-kernel", str(kernel),
        "-initrd", str(initrd), "-append", kargs + " console=ttyS0,115200n8",
        "-drive", "file=%s,if=virtio,format=qcow2" % disk,
        "-netdev", "user,id=n0,hostfwd=tcp:127.0.0.1:%d-:22" % port,
        "-device", "virtio-net-pci,netdev=n0", "-display", "none",
        "-serial", "stdio", "-monitor", "none", "-no-reboot",
        ], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    return process, port, logfile.name


def wait_for_ssh(key, process, port):
    deadline = time.monotonic() + 600
    last = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"QEMU exited before SSH was ready: {process.returncode}")
        result = run(ssh_args(key, port) + ["true"], check=False, capture=True)
        if result.returncode == 0:
            return
        last = result.stdout
        time.sleep(3)
    raise RuntimeError("guest SSH did not become ready; last output=%r" % last)


def stop_vm(key, process, port):
    if process.poll() is not None:
        return False
    try:
        guest_script(key, port, "systemctl poweroff\n", check=False, timeout=30)
        return process.wait(timeout=60) == 0
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        return False


def capture_runtime(key, port, expected):
    script = r'''set -eu
python3 - "$1" "$2" "$3" "$4" <<'PY'
import hashlib, json, math, subprocess, sys, time, urllib.request
release, model_sha, manifest_sha, digest = sys.argv[1:]
def get(path):
    with urllib.request.urlopen("http://127.0.0.1:8080" + path, timeout=8) as response:
        return json.load(response)
health = None
for _ in range(60):
    try:
        health = get("/healthz")
        if health.get("ok") is True: break
    except Exception:
        pass
    time.sleep(2)
assert health and health.get("ok") is True, health
version = get("/version")
assert version.get("version") == release, version
assert version.get("sha256") == model_sha, version
assert version.get("format") == "json-anomalynet", version
model_file = "/usr/opt/edge-inference/model/model.json"
manifest_file = "/usr/opt/edge-inference/model/model-manifest.json"
def sha(path):
    with open(path, "rb") as stream: return hashlib.sha256(stream.read()).hexdigest()
model_on_disk = sha(model_file)
manifest_on_disk = sha(manifest_file)
assert model_on_disk == model_sha, model_on_disk
assert manifest_on_disk == manifest_sha, manifest_on_disk
version_file = open("/etc/chunked-bootc-version", encoding="utf-8").read().strip()
assert version_file == release, version_file
kernel = subprocess.check_output(["uname", "-v"], text=True).strip()
assert "PREEMPT_RT" in kernel, kernel
status = json.loads(subprocess.check_output(["bootc", "status", "--json"], text=True))
booted = status["status"]["booted"]
assert booted["image"]["imageDigest"] == digest, booted
def infer(samples):
    payload = json.dumps({"samples": samples}).encode()
    request = urllib.request.Request("http://127.0.0.1:8080/infer", data=payload,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response: result = json.load(response)
    assert 0 <= result["probability"] <= 1, result
    assert result["logits"] and all(math.isfinite(value) for value in result["logits"]), result
    return result
normal = infer([50] * 32)
anomaly = infer([50] * 16 + [110] * 16)
assert normal.get("classification") == "normal", normal
assert anomaly.get("classification") == "anomaly", anomaly
print(json.dumps({"health": health, "version": version,
                  "model_sha256_on_disk": model_on_disk,
                  "model_manifest_sha256_on_disk": manifest_on_disk,
                  "version_file": version_file, "kernel": kernel,
                  "bootc_status": status, "booted_deployment": booted,
                  "boot_id": open("/proc/sys/kernel/random/boot_id").read().strip(),
                  "normal_inference": normal, "anomaly_inference": anomaly}, sort_keys=True))
PY
'''
    script = script.replace('"$1" "$2" "$3" "$4"',
                            shlex.quote(expected["release"]) + " " +
                            shlex.quote(expected["model_sha256"]) + " " +
                            shlex.quote(expected["manifest_sha256"]) + " " +
                            shlex.quote(expected["digest"]))
    result = guest_script(key, port, script, timeout=180)
    return json.loads(result.stdout.strip().splitlines()[-1])


def lifecycle_command(key, port, command, log_path):
    script = """set +e
{command} > /var/tmp/lifecycle-command.log 2>&1
rc=$?
printf 'COMMAND_RC=%s\\n' "$rc"
cat /var/tmp/lifecycle-command.log
printf '\\nSTATUS_JSON_BEGIN\\n'
bootc status --json
""".format(command=command)
    result = guest_script(key, port, script, check=False, timeout=900)
    output = result.stdout
    log_path.write_text(output, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"could not read bootc status (SSH exit {result.returncode}); see {log_path.name}")
    match = re.search(r"COMMAND_RC=(\d+)", output)
    if not match:
        raise RuntimeError("lifecycle command exit code missing from guest output: " + output)
    status_text = output.split("STATUS_JSON_BEGIN", 1)[-1].strip()
    start = status_text.find("{")
    if start < 0:
        raise RuntimeError("bootc status did not return JSON: " + status_text)
    status, _ = json.JSONDecoder().raw_decode(status_text[start:])
    return {"exit_code": int(match.group(1)), "output": output.split("STATUS_JSON_BEGIN", 1)[0],
            "status": status}


def deployment_digest(entry):
    return ((entry or {}).get("image") or {}).get("imageDigest")


def next_deployment(result, current_digest, expected_digest, *, rollback=False):
    status = result["status"]["status"]
    if deployment_digest(status["booted"]) != current_digest:
        raise RuntimeError("lifecycle command ran on an unexpected booted image")
    entry = status["rollback"] if rollback else status["staged"]
    if status["rollbackQueued"] is not rollback or deployment_digest(entry) != expected_digest:
        raise RuntimeError(f"expected next boot of {expected_digest}, got {status!r}")
    if result["exit_code"] and (rollback or "Listing images: No such file or directory" not in result["output"]):
        raise RuntimeError(f"lifecycle command failed: {result['output']}")
    return entry["ostree"]


def select_boot_assets(mount, expected):
    deployment_name = f"{expected['checksum']}.{expected['deploySerial']}"
    for bls in (mount / "boot/loader/entries").glob("ostree-*.conf"):
        fields = dict(line.split(None, 1) for line in bls.read_text().splitlines()
                      if line.startswith(("options ", "linux ", "initrd ")))
        options = fields.get("options", "")
        match = re.search(r"(?:^|\s)ostree=(/ostree/boot\.[01]/[^/\s]+/[^/\s]+/[0-9]+)(?:\s|$)", options)
        if not match:
            continue
        deployment = (mount / match[1].lstrip("/")).resolve()
        if deployment != mount / "ostree/deploy/default/deploy" / deployment_name:
            continue
        origin = deployment.with_suffix(deployment.suffix + ".origin").read_text()
        boot = mount / "boot"
        assets = []
        for field in ("linux", "initrd"):
            path = fields[field].lstrip("/").removeprefix("boot/")
            asset = (boot / path).resolve(strict=True)
            if not asset.is_relative_to(boot):
                raise ValueError(f"BLS {field} asset outside /boot: {path}")
            assets.append(asset)
        return bls, options, origin, *assets
    raise RuntimeError(f"no active BLS entry for OSTree deployment {deployment_name}")


def export_boot_assets(work, disk, expected, prefix):
    # OSTree finalizes a staged deployment's BLS entry during guest shutdown.
    # Read it from the original QCOW2 once the guest has released the disk.
    mount = work / (prefix + "-mount")
    mount.mkdir(mode=0o700)
    read_fd, write_fd = os.pipe()
    try:
        try:
            with (work / "evidence" / (prefix + ".guestmount.log")).open("wb") as log:
                process = subprocess.Popen([
                    "guestmount", "--no-fork", "--fd", str(write_fd), "--ro",
                    "--format=qcow2", "-a", str(disk), "-m", "/dev/sda3", str(mount),
                ], pass_fds=(write_fd,), stdout=log, stderr=subprocess.STDOUT,
                    env={**os.environ, "LIBGUESTFS_BACKEND": "direct"})
        finally:
            os.close(write_fd)
    except OSError:
        os.close(read_fd)
        mount.rmdir()
        raise
    try:
        readable, _, _ = select.select([read_fd], [], [], 300)
        if not readable or not os.read(read_fd, 1):
            raise RuntimeError(f"read-only QCOW2 mount failed; see {prefix}.guestmount.log")
        bls, options, origin, kernel, initrd = select_boot_assets(mount, expected)
        assets = {"bls": bls.name, "kargs": options, "origin": origin}
        for name, source in (("kernel", kernel), ("initrd", initrd)):
            dest = work / (prefix + "-" + name)
            shutil.copyfile(source, dest)
            if dest.stat().st_size == 0:
                raise RuntimeError(f"empty guest boot asset: {name}")
            assets[name] = dest
        return assets
    finally:
        os.close(read_fd)
        try:
            if mount.is_mount():
                run(["guestunmount", str(mount)])
                if process.wait(timeout=60):
                    raise RuntimeError(f"guestmount exited unsuccessfully; see {prefix}.guestmount.log")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        mount.rmdir()


def lifecycle(args):
    work = pathlib.Path(args.work_dir).resolve()
    if (work.parent.parent != pathlib.Path("/var/tmp").resolve() or work.name != "work"
            or not re.fullmatch(r"anomalynet-qemu-[a-z0-9.-]+", work.parent.name)):
        raise ValueError("work-dir must be a run-specific /var/tmp/anomalynet-qemu-* directory")
    if (args.source_release, args.target_release) != ("anomalynet-v3", "anomalynet-v4"):
        raise ValueError("expected anomalynet-v3 as source and anomalynet-v4 as target")
    if os.uname().machine != "x86_64" or os.uname().sysname != "Linux":
        raise RuntimeError("the same-disk lifecycle requires a Linux x86_64 host")
    validator = load_validator(args.validator)
    source_identity = validate_input(validator, args.source_layout, args.source_release,
                                     args.source_model_sha256, args.source_manifest_sha256,
                                     args.source_digest)
    target_identity = validate_input(validator, args.target_layout, args.target_release,
                                     args.target_model_sha256, args.target_manifest_sha256,
                                     args.target_digest)
    required = ("podman", "skopeo", "qemu-system-x86_64", "qemu-img", "curl", "bash",
                "timeout", "cloud-localds", "ssh", "scp", "ssh-keygen", "guestmount", "guestunmount")
    missing = [tool for tool in required if shutil.which(tool) is None]
    if missing:
        raise RuntimeError("missing host tools: " + ", ".join(missing))
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    evidence_dir = work / "evidence"
    evidence_dir.mkdir(mode=0o700)
    disk = work / "edge-device.qcow2"
    registry_name = "anomalynet-r3-" + hashlib.sha256(work.parent.name.encode()).hexdigest()[:16]
    registry = None
    vm = None
    evidence = {
        "schema_version": 1,
        "run_id": work.parent.name,
        "disk": str(disk),
        "source": {"release": args.source_release, "digest": args.source_digest,
                   "identity": source_identity},
        "target": {"release": args.target_release, "digest": args.target_digest,
                   "identity": target_identity},
        "boots": [],
        "commands": {},
    }
    key = work / "ssh_key"
    try:
        registry_port, registry = start_registry(registry_name, args.registry_image)
        source_ref = push_layout(args.source_layout, "source", args.source_digest,
                                 registry_port, work / "source-pushed.digest")
        target_ref = push_layout(args.target_layout, "target", args.target_digest,
                                 registry_port, work / "target-pushed.digest")
        evidence["source"]["registry_ref"] = source_ref
        evidence["target"]["registry_ref"] = target_ref
        install_log = evidence_dir / "install.log"
        with install_log.open("wb") as log:
            install = subprocess.run([
                "timeout", "--kill-after=30s", "2400s",
                "bash", args.installer, str(work), args.source_layout, args.source_release,
                args.source_model_sha256, args.source_manifest_sha256, "install-only", source_ref,
            ], stdout=log, stderr=subprocess.STDOUT)
        evidence["source_install"] = {"exit_code": install.returncode, "log": install_log.name}
        install.check_returncode()
        disk_identity = (disk.stat().st_dev, disk.stat().st_ino)
        initial_assets = {"kernel": work / "vmlinuz", "initrd": work / "initramfs.img",
                          "kargs": (work / "kargs").read_text(encoding="utf-8").strip(),
                          "bls": "install-time deployment", "origin": source_ref}

        def boot_and_capture(name, expected, assets, deployment=None):
            nonlocal vm
            if (disk.stat().st_dev, disk.stat().st_ino) != disk_identity:
                raise RuntimeError("disposable disk was replaced during the lifecycle")
            process, port, serial = boot_vm(evidence_dir, disk, assets["kernel"],
                                            assets["initrd"], assets["kargs"], name)
            vm = (process, port)
            wait_for_ssh(key, process, port)
            runtime = capture_runtime(key, port, expected)
            evidence["boots"].append({
                "phase": name, "expected_release": expected["release"],
                "expected_digest": expected["digest"], "boot_assets": {
                    "bls": assets["bls"], "origin": assets["origin"]},
                "runtime": runtime, "serial_log": serial,
            })
            if deployment is not None and runtime["booted_deployment"]["ostree"] != deployment:
                raise RuntimeError("booted OSTree deployment does not match the queued deployment")
            return port

        def shutdown():
            nonlocal vm
            clean = stop_vm(key, *vm)
            vm = None
            if not clean:
                raise RuntimeError("guest did not shut down cleanly")

        port = boot_and_capture("before-switch", {
            "release": args.source_release, "digest": args.source_digest,
            "model_sha256": args.source_model_sha256,
            "manifest_sha256": args.source_manifest_sha256,
        }, initial_assets)
        registry_config = (
            "set -eu\nmkdir -p /etc/containers /var/tmp /var/lib/containers/storage "
            "/var/lib/containers/cache /run/containers\n"
            "printf '%%s\\n' '[[registry]]' 'location = \"10.0.2.2:%d\"' 'insecure = true' "
            "> /etc/containers/registries.conf\n" % registry_port
        )
        guest_script(key, port, registry_config)
        switch = lifecycle_command(key, port, "bootc switch " + shlex.quote(target_ref),
                                   evidence_dir / "switch.log")
        evidence["commands"]["switch"] = switch
        target_deployment = next_deployment(switch, args.source_digest, args.target_digest)
        source_deployment = evidence["boots"][0]["runtime"]["booted_deployment"]["ostree"]
        shutdown()
        target_assets = export_boot_assets(work, disk, target_deployment, "after-switch")

        port = boot_and_capture("after-switch", {
            "release": args.target_release, "digest": args.target_digest,
            "model_sha256": args.target_model_sha256,
            "manifest_sha256": args.target_manifest_sha256,
        }, target_assets, target_deployment)
        rollback = lifecycle_command(key, port, "bootc rollback", evidence_dir / "rollback.log")
        evidence["commands"]["rollback"] = rollback
        rollback_deployment = next_deployment(rollback, args.target_digest, args.source_digest, rollback=True)
        if rollback_deployment != source_deployment:
            raise RuntimeError("rollback did not queue the original v3 deployment")
        shutdown()
        rollback_assets = export_boot_assets(work, disk, rollback_deployment, "after-rollback")

        boot_and_capture("after-rollback", {
            "release": args.source_release, "digest": args.source_digest,
            "model_sha256": args.source_model_sha256,
            "manifest_sha256": args.source_manifest_sha256,
        }, rollback_assets, rollback_deployment)
        shutdown()
        if len({boot["runtime"]["boot_id"] for boot in evidence["boots"]}) != 3:
            raise RuntimeError("expected three distinct boot IDs")
        run(["podman", "rm", "--force", "--volumes", registry])
        registry = None
        evidence["result"] = "passed"
        (evidence_dir / "results.json").write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n")
        print(json.dumps(evidence, sort_keys=True, indent=2))
    except Exception as error:
        evidence["result"] = "failed"
        evidence["error"] = "%s: %s" % (type(error).__name__, error)
        (evidence_dir / "results.json").write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n")
        raise
    finally:
        try:
            if vm:
                stop_vm(key, *vm)
        finally:
            if registry:
                run(["podman", "rm", "--force", "--volumes", registry], check=False)
            if (work / "installer.log").is_file():
                shutil.copyfile(work / "installer.log", evidence_dir / "installer.serial.log")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--source-layout", required=True)
    parser.add_argument("--target-layout", required=True)
    parser.add_argument("--source-release", required=True)
    parser.add_argument("--target-release", required=True)
    parser.add_argument("--source-model-sha256", required=True)
    parser.add_argument("--target-model-sha256", required=True)
    parser.add_argument("--source-manifest-sha256", required=True)
    parser.add_argument("--target-manifest-sha256", required=True)
    parser.add_argument("--source-digest", required=True)
    parser.add_argument("--target-digest", required=True)
    parser.add_argument("--registry-image", required=True)
    parser.add_argument("--installer", required=True)
    parser.add_argument("--validator", required=True)
    args = parser.parse_args()
    lifecycle(args)


if __name__ == "__main__":
    main()
