#!/usr/bin/env bash
# Directly install an OCI bootc image in a disposable QEMU edge disk.
# Boot the Fedora Cloud installer first, then optionally boot the installed disk.
# No host-side raw image is created and no EC2 NVMe device is touched.
set -euo pipefail

work=${1:?usage: $0 <work-dir> <oci-layout-dir> <release> <model-sha256> <manifest-sha256> [verify|install-only|runtime-install-only] [registry-image-ref]}
oci=${2:?usage: $0 <work-dir> <oci-layout-dir> <release> <model-sha256> <manifest-sha256>}
release=${3:?usage: $0 <work-dir> <oci-layout-dir> <release> <model-sha256> <manifest-sha256>}
model_sha=${4-}
manifest_sha=${5-}
mode=${6:-verify}
source_ref=${7:-}
[[ "$mode" == verify || "$mode" == install-only || "$mode" == runtime-install-only ]] || { echo "invalid mode: $mode" >&2; exit 2; }
[[ -z "$source_ref" || ( "$mode" != verify && "$source_ref" =~ ^10\.0\.2\.2:[0-9]+/[a-z0-9/._-]+@sha256:[0-9a-f]{64}$ ) ]] || {
  echo "invalid digest-pinned source registry reference" >&2; exit 2;
}
[[ "$release" =~ ^anomalynet-[A-Za-z0-9._-]+$ ]] || { echo "invalid release: $release" >&2; exit 2; }
[[ "$mode" == runtime-install-only || ( "$model_sha" =~ ^[0-9a-f]{64}$ && "$manifest_sha" =~ ^[0-9a-f]{64}$ ) ]] || {
  echo "expected model and manifest SHA-256 values must be 64 lowercase hex characters" >&2
  exit 2
}
case "$work" in
  /var/tmp/anomalynet-qemu-*/work) ;;
  *) echo "work directory must be a unique /var/tmp/anomalynet-qemu-*/work path" >&2; exit 2 ;;
esac
base_url=${FEDORA_CLOUD_URL:-https://download.fedoraproject.org/pub/fedora/linux/releases/44/Cloud/x86_64/images/Fedora-Cloud-Base-Generic-44-1.7.x86_64.qcow2}
base="$work/installer-base.qcow2"
installer="$work/installer.qcow2"
edge="$work/edge-device.qcow2"
seed="$work/seed.iso"
key="$work/ssh_key"
mkdir -p "$work"
chmod 700 "$work"
test -f "$oci/index.json"
for c in curl cloud-localds qemu-img qemu-system-x86_64 ssh scp ssh-keygen python3; do
  command -v "$c" >/dev/null || { echo "missing required command: $c" >&2; exit 2; }
done

port_locks=()
installer_pid=
edge_pid=
cleanup_qemu() {
  for pid in "$installer_pid" "$edge_pid"; do
    [[ -n "$pid" ]] || continue
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
  for lock in "${port_locks[@]}"; do
    rmdir "$lock" 2>/dev/null || true
  done
}
trap cleanup_qemu EXIT
trap 'exit 143' TERM

reserve_host_port() {
  for _ in $(seq 1 30); do
    candidate=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')
    lock="/var/tmp/anomalynet-qemu-port-$candidate.lock"
    if ! mkdir "$lock" 2>/dev/null; then
      continue
    fi
    if python3 - "$candidate" <<'CHECK_PORT'
import socket, sys
sock = socket.socket()
try:
    sock.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
finally:
    sock.close()
CHECK_PORT
    then
      port_locks+=("$lock")
      RESERVED_PORT=$candidate
      return 0
    fi
    rmdir "$lock" 2>/dev/null || true
  done
  echo "unable to reserve a free localhost port for QEMU forwarding" >&2
  return 1
}

[[ -s "$base" ]] || curl -fL --retry 3 -o "$base" "$base_url"
if [[ "$mode" == runtime-install-only ]]; then
  # Fedora-Cloud-44-1.7-x86_64-CHECKSUM (Cloud Base Generic, non-UKI).
  printf '%s  %s\n' 28680fe5b371a5a82ebf43a31926e086a168e59949d03969c5093e7071f90b7f "$base" | sha256sum -c -
fi
qemu-img info "$base" | grep -q 'file format: qcow2'
[[ -s "$installer" ]] || qemu-img create -f qcow2 -F qcow2 -b "$base" "$installer" >/dev/null
edge_size=4G
if [[ "$mode" != verify ]]; then edge_size=8G; fi
[[ -s "$edge" ]] || qemu-img create -f qcow2 "$edge" "$edge_size" >/dev/null
[[ -s "$key" ]] || ssh-keygen -q -t ed25519 -N '' -f "$key"
pub=$(cat "$key.pub")
cat > "$work/user-data" <<EOF
#cloud-config
users:
  - name: direct
    groups: [wheel]
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys:
      - $pub
package_update: true
packages: [podman, skopeo, bootc, util-linux, dosfstools, e2fsprogs, gdisk, parted]
runcmd:
  - systemctl enable --now sshd
  - touch /var/tmp/direct-installer-ready
EOF
cat > "$work/meta-data" <<EOF
instance-id: anomalynet-direct-qemu-installer
local-hostname: anomalynet-direct-installer
EOF
cloud-localds "$seed" "$work/user-data" "$work/meta-data"

rm -f "$work/installer.log"
reserve_host_port
installer_port=$RESERVED_PORT
reserve_host_port
edge_port=$RESERVED_PORT
qemu-system-x86_64 -name anomalynet-direct-installer -cpu max -M q35 -m 2048 -smp 2 \
  -drive "file=$installer,if=virtio,format=qcow2" \
  -drive "file=$edge,if=virtio,format=qcow2" \
  -drive "file=$seed,if=virtio,format=raw,readonly=on" \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:"$installer_port"-:22 \
  -device virtio-net-pci,netdev=n0 -display none \
  -monitor none -serial "file:$work/installer.log" </dev/null &
installer_pid=$!

gssh() { ssh -p "$installer_port" -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -i "$key" direct@127.0.0.1 "$@"; }
gscp() { scp -P "$installer_port" -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -i "$key" "$@"; }
ready=false
for _ in $(seq 1 120); do gssh true 2>/dev/null && ready=true && break || sleep 5; done
if [[ "$ready" != true ]]; then tail -100 "$work/installer.log" >&2; exit 1; fi
# SSH can become available before cloud-init has finished installing the
# bootc toolchain and filesystem utilities. Do not race package provisioning.
for _ in $(seq 1 120); do
  gssh 'test -f /var/tmp/direct-installer-ready' 2>/dev/null && break
  sleep 5
done
gssh 'test -f /var/tmp/direct-installer-ready'

if [[ -z "$source_ref" ]]; then
  tar -C "$oci" -cf "$work/direct-oci.tar" .
  gscp "$work/direct-oci.tar" direct@127.0.0.1:/var/tmp/direct-oci.tar
fi
cat > "$work/install-guest.sh" <<'GUEST'
#!/usr/bin/env bash
set -euo pipefail
release=${1:?missing release}
source_ref=${2:-}
[[ "$release" =~ ^anomalynet-[A-Za-z0-9._-]+$ ]]
oci=/var/tmp/oci; mnt=/target; wrap=/var/tmp/skopeo-wrap; cfg=/var/tmp/containers-cfg; assets=/var/tmp/direct-assets
mkdir -p "$oci" "$assets" "$wrap" "$cfg"
source_options=()
if [[ -n "$source_ref" ]]; then
  image="$source_ref"
  target_transport=registry
  source_options=(--source-imgref "docker://$source_ref")
  sudo podman pull --tls-verify=false "$image" >/dev/null
else
  target_transport=containers-storage
  tar -C "$oci" -xf /var/tmp/direct-oci.tar
  sudo podman pull "oci:$oci" >/dev/null
  id=$(sudo podman images --format '{{.ID}}' | head -1); test -n "$id"
  image="localhost/${release}:smoke"
  sudo podman tag "$id" "$image"
fi
wrap_tool() { printf '#!/bin/sh\nexec /host-lib64/ld-linux-x86-64.so.2 --library-path /host-lib:/host-lib64 /usr/bin/%s.real "$@"\n' "$1" > "$wrap/$1"; chmod +x "$wrap/$1"; }
for t in skopeo findmnt lsblk blkid fstrim fsfreeze sfdisk podman conmon crun; do wrap_tool "$t"; done
printf '#!/bin/sh\nexec /host-lib64/ld-linux-x86-64.so.2 --library-path /host-lib:/host-lib64 /usr/libexec/podman/netavark.real "$@"\n' > "$wrap/netavark"
printf '#!/bin/sh\nexit 0\n' > "$wrap/bootupctl"; chmod +x "$wrap/netavark" "$wrap/bootupctl"
printf '%s\n' '{"default":[{"type":"insecureAcceptAnything"}]}' > "$cfg/policy.json"
registry=${source_ref%%/*}
printf '%s\n' '[[registry]]' "location = \"${registry:-localhost:5000}\"" 'insecure = true' > "$cfg/registries.conf"
sudo umount -R -l "$mnt" 2>/dev/null || true
sudo sfdisk /dev/vdb <<'EOF'
label: gpt
start=2048,size=2048,type=21686148-6449-6E6F-744E-656564454649,name=bios
size=524288,type=uefi,name=esp
type=linux,name=root
EOF
sudo partprobe /dev/vdb; sudo mkfs.vfat -n ESP /dev/vdb2 >/dev/null; sudo mkfs.ext4 -q -L root /dev/vdb3
sudo mkdir -p "$mnt"; sudo mount /dev/vdb3 "$mnt"; sudo mkdir -p "$mnt/boot/efi"; sudo mount /dev/vdb2 "$mnt/boot/efi"
tools=''; for t in lsblk blkid findmnt fstrim fsfreeze sfdisk podman conmon crun; do tools="$tools -v /usr/bin/$t:/usr/bin/$t.real:ro"; done
sudo podman run --pull=never --rm --privileged --pid=host --network=host --security-opt label=disable \
  -v /var/lib/containers:/var/lib/containers -v "$wrap":/usr/local/bin/skopeo-dir:ro \
  -v /usr/bin/skopeo:/usr/bin/skopeo.real:ro -v /usr/libexec/podman:/usr/libexec/podman:ro \
  $tools -v /lib:/host-lib:ro -v /lib64:/host-lib64:ro -v "$cfg":/etc/containers:ro \
  -v /dev:/dev -v "$mnt":/target -e PATH=/usr/local/bin/skopeo-dir:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
   "$image" bootc install to-filesystem /target "${source_options[@]}" \
   --target-transport "$target_transport" --target-imgref "$image" --disable-selinux
sudo mount -o remount,rw "$mnt"
for d in "$mnt"/ostree/deploy/default/deploy/*.0; do sudo chattr -i "$d" 2>/dev/null || true; sudo rm -f "$d/sysroot"; sudo mkdir -p "$d/sysroot" "$d/dev" "$d/proc" "$d/sys" "$d/boot"; done
sudo mkdir -p "$mnt/root/.ssh"; sudo cp /home/direct/.ssh/authorized_keys "$mnt/root/.ssh/authorized_keys"; sudo chmod 700 "$mnt/root/.ssh"; sudo chmod 600 "$mnt/root/.ssh/authorized_keys"
boot=$(sudo find "$mnt/boot/ostree" -mindepth 1 -maxdepth 1 -type d -print -quit); bls=$(sudo find "$mnt/boot" -type f -name 'ostree-*.conf' -print -quit)
sudo cp "$boot"/vmlinuz-* "$assets/vmlinuz"; sudo cp "$boot"/initramfs-* "$assets/initramfs.img"; sudo awk '/^options /{sub(/^options /,"");print}' "$bls" | sudo tee "$assets/kargs" >/dev/null
sudo umount "$mnt/boot/efi"; sudo umount "$mnt"; echo direct_install=passed
GUEST
chmod 755 "$work/install-guest.sh"
gscp "$work/install-guest.sh" direct@127.0.0.1:/var/tmp/install-guest.sh
gssh "sudo /var/tmp/install-guest.sh '$release' '$source_ref'"
gscp direct@127.0.0.1:/var/tmp/direct-assets/vmlinuz "$work/vmlinuz"
gscp direct@127.0.0.1:/var/tmp/direct-assets/initramfs.img "$work/initramfs.img"
gscp direct@127.0.0.1:/var/tmp/direct-assets/kargs "$work/kargs"
gssh 'sudo systemctl poweroff --no-block' || true
for _ in $(seq 1 60); do
  kill -0 "$installer_pid" 2>/dev/null || break
  sleep 1
done
if kill -0 "$installer_pid" 2>/dev/null; then
  echo "installer VM did not shut down cleanly" >&2
  exit 1
fi
wait "$installer_pid"
installer_pid=

if [[ "$mode" != verify ]]; then
  printf 'release=%s\nmodel_sha256=%s\nmanifest_sha256=%s\ninstall=passed\n' \
    "$release" "$model_sha" "$manifest_sha" > "$work/install-result.txt"
  echo "disposable source disk installed; runtime boot deferred to the same-disk lifecycle harness"
  exit 0
fi

qemu-system-x86_64 -name anomalynet-edge-direct -cpu max -M q35 -m 2048 -smp 2 \
  -kernel "$work/vmlinuz" -initrd "$work/initramfs.img" -append "$(cat "$work/kargs") console=ttyS0,115200n8" \
  -drive "file=$edge,if=virtio,format=qcow2" -netdev user,id=n0,hostfwd=tcp:127.0.0.1:"$edge_port"-:22 \
  -device virtio-net-pci,netdev=n0 -display none -monitor none -serial "file:$work/edge.log" </dev/null &
edge_pid=$!
edge_ssh() { ssh -p "$edge_port" -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -i "$key" root@127.0.0.1 "$@"; }
edge_ready=false
for _ in $(seq 1 60); do
  if edge_ssh 'wget -qO- http://127.0.0.1:8080/healthz' >/dev/null 2>&1; then
    edge_ready=true
    break
  fi
  sleep 5
done
if [[ "$edge_ready" != true ]]; then
  tail -100 "$work/edge.log" >&2
  exit 1
fi
edge_ssh sh -s -- "$release" "$model_sha" <<'GUEST_CHECK'
set -eu
expected_release=$1
expected_sha=$2
health=$(wget -qO- http://127.0.0.1:8080/healthz)
printf 'health=%s\n' "$health"
printf '%s' "$health" | python3 -c 'import json,sys; assert json.load(sys.stdin).get("ok") is True'
version=$(wget -qO- http://127.0.0.1:8080/version)
printf 'version=%s\n' "$version"
printf '%s' "$version" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("version")==sys.argv[1], d; assert d.get("sha256")==sys.argv[2], d; assert d.get("format")=="json-anomalynet", d' "$expected_release" "$expected_sha"
test "$(cat /etc/chunked-bootc-version)" = "$expected_release"
bootc status --json
uname -a
normal=$(wget -qO- --header='Content-Type: application/json' --post-data='{"samples":[50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50]}' http://127.0.0.1:8080/infer)
anomaly=$(wget -qO- --header='Content-Type: application/json' --post-data='{"samples":[50,50,50,50,50,50,50,50,50,50,50,50,110,110,110,110,110,110,110,110,110,110,110,110,110,110,110,110,110,110,110,110]}' http://127.0.0.1:8080/infer)
printf 'normal=%s\nanomaly=%s\n' "$normal" "$anomaly"
printf '%s' "$normal" | python3 -c 'import json,sys; assert json.load(sys.stdin).get("classification")=="normal"'
printf '%s' "$anomaly" | python3 -c 'import json,sys; assert json.load(sys.stdin).get("classification")=="anomaly"'
GUEST_CHECK
echo model_inference=passed
echo direct_edge_boot=passed
printf 'release=%s\nmodel_sha256=%s\nmanifest_sha256=%s\nboot=passed\nhealth=passed\ninference_normal=passed\ninference_anomaly=passed\n' \
  "$release" "$model_sha" "$manifest_sha" > "$work/result.txt"
