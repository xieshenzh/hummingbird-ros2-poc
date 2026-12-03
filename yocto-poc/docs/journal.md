# Yocto PoC journal

## 2026-10-30 — Phase 0 kickoff

### Environment
- Lima VM `fedora`: Fedora 43 (Cloud), aarch64, 10 vCPU, 24 GB RAM, 62 GB free
  on `/` (78G volume). Project dir is mounted **read-only** in the VM
  (virtiofs, nfs_t) → build in VM-native `$HOME` (same pattern as the
  hummingbird-rpms workflow).
- Decision: **poky `scarthgap` (4.0 LTS)** — support into 2028, well-tested
  `linux-yocto-rt` (6.6-rt, full PREEMPT_RT), natural pairing with meta-ros
  Jazzy for Phase 1.5. (Newest branch is walnascar 5.1, but scarthgap is the
  LTS; green/purple on the branch list are ancient 3.x, not releases.)

### Choices
- MACHINE=qemuarm64 — everything native arm64 (no emulation anywhere; the
  qemux86-64 alternative would force an emulated podman stage later).
- RT kernel = `linux-yocto-rt` (PREEMPT_RT patched series). Verification
  target: `uname -v` contains `PREEMPT_RT` (TCG proves RT-live; cyclictest
  numbers need real hardware/KVM, as with the Fedora RT images).
- kas for manifest-driven builds so the same tree builds in the Lima VM and
  later on EC2 (sstate shared via rsync).

### Steps
1. Host-deps in VM (dnf): gawk make git python3 python3-pip patch wget socat
   tar file xz gzip bzip2 zstd lz4 findutils hostname perl-FindBin
   perl-File-Compare perl-File-Copy perl-lib perl-IPC-Cmd ...
2. kas via venv (Fedora 43 is PEP 668): `python3 -m venv ~/venvs/kas`
   `pip install kas`
3. `kas build kas/phase0.yaml` (KAS_WORK_DIR=~/yocto/kas-work, native fs)
4. Verify: runqemu nographic, login root, `uname -v` → PREEMPT_RT

(Results appended below as they land.)

## 2026-10-30 — Phase 0 COMPLETE ✅

Build: `kas build kas/phase0.yaml` — cold build ~2.5 h (10 vCPU, all cores
saturated, task 4199/4199 clean). Artifacts: 75 MB ext4 rootfs +
`Image--6.6.151+git...` (linux-yocto-rt, the ONLY kernel recipe built).

Startup failures fixed (in order):
1. kas: missing parent for KAS_WORK_DIR/build → mkdir -p in vm-kas.sh
2. manifest listed `meta-yocto` — doesn't exist in scarthgap (qemuarm64
   lives in oe-core `meta`); dropped
3. host tools missing: `chrpath diffstat which` (dnf)
4. bitbake sanity: perl `Thread::Queue` missing → `perl(Thread::Queue)`
5. bitbake sanity: perl `open` pragma missing — hummingbird-built perl 5.42
   (fc43 rawhide-ish userspace) doesn't package `open.pm`; `dnf install
   perl-open` (Fedora repo) fixes it. **VM quirk to remember.**
6. runqemu nographic quoting via `kas shell -c` mangled → drive qemu directly
7. `-nographic` muxes serial+monitor on stdio → use
   `-display none -serial stdio -monitor none` (input previously went to
   monitor, not guest)
8. root login rejected: `core-image-minimal` without `debug-tweaks` locks
   root (empty password refused) → add `debug-tweaks` to
   EXTRA_IMAGE_FEATURES; rebuild is minutes (everything else cached)

Verification (scripts/rtcheck.py, pexpect-driven qemu in VM):
```
Linux qemuarm64 6.6.151-rt31-yocto-preempt-rt #1 SMP PREEMPT_RT ... aarch64
```
Full boot → serial login → uname → poweroff, all scripted. RT-live proven
under TCG (same standard as the Fedora bootc-os-rt images; latency numbers
need real hardware).

## 2026-10-30 — Phase 1 kickoff (scaffolding, not yet building)

Recipe-availability findings (blocker #1/#2 confirmed by search):
- **ostree: NO recipe anywhere indexed** (layer index: zero hits; poky: none).
  Only prior art = `advancedtelematic/meta-updater` — last pushed 2023-06,
  stale vs scarthgap. Decision: write our own recipe in meta-hb-bootc.
- **bootc: zero recipes** (as before). Repo MOVED: containers/bootc →
  **bootc-dev/bootc** (active daily). Latest release v1.17.3.

Scaffolded in meta-hb-bootc:
- `recipes-extended/ostree/ostree_git.bb` — pinned v2026.6
  (b8e8afe), meson, gpg/ro-fuse/selinux off. EXPECTS ITERATION: meson
  option names, prepare-root static build + initramfs placement.
- `recipes-containers/bootc/bootc_git.bb` — pinned v1.17.3 (ffde873e),
  cargo + cargo-update-recipe-crates (bootc-crates.inc generated on first
  build, then committed), systemd units/preset.
- `recipes-core/images/hb-bootc-image.bb` — core-image-minimal + ostree +
  bootc + rt-tests; ROOTFS_POSTPROCESS_COMMAND lays out the bootc contract
  (kernel Image → /usr/lib/modules/$kver/vmlinuz, initramfs alongside, BLS
  entry, prepare-root.conf).
- `kas/phase1.yaml` — poky scarthgap + meta-hb-bootc, target hb-bootc-image.

Next session: `kas build kas/phase1.yaml` and iterate (expect ostree meson
option fixes first, then bootc crate fetch, then image layout, then
`bootc container lint` on the podman-wrapped tarball, then TCG boot with
`bootc status`. The initramfs must run ostree-prepare-root — real graft).

## 2026-10-30/31 — Phase 1 iteration log (in progress)

Fixed in sequence (each verified by a rebuild):
1. kas local-layer path resolves against KAS_WORK_DIR → vm-sync now also
   rsyncs meta-hb-bootc into ~/yocto/kas-work/
2. LICENSE fields missing (parse halt) → added to both recipes
3. `MIT OR Apache-2.0` invalid in OE → `MIT | Apache-2.0`
4. libsoup-3 not in poky → ostree curl fetch backend (`--with-curl`)
5. ostree is AUTOTOOLS, not meson (upstream v2026.6 has no meson.build!)
   → rewrote recipe as autotools-brokensep
6. submodules (libglnx, bsdiff) not fetched → `gitsm://` fetcher
7. autogen.sh's own autoreconf fights OE cross env (macro paths) →
   replicate only its sed/gtk-doc.make bits in do_configure:prepend, let
   the class autoreconf
8. bison needed at build time → bison-native
9. gpgme auto-required → flags verified against configure.ac AC_ARG_*
   (--without-gpgme --without-soup --without-soup3 --without-composefs
   --without-dracut --without-mkinitcpio --without-avahi --disable-
   rofiles-fuse --with-libsystemd)
10. `Nothing PROVIDES systemd` → poky defaults to sysvinit; bootc needs
    systemd pid1 → INIT_MANAGER = "systemd" (sstate hit, expected)
11. glib-mkenums missing at build → glib-2.0-native
12. unshipped files (systemd units, tmpfiles, generator, completions) →
    FILES: mappings. NOTE: ostree-prepare-root.service + system generator
    now packaged — exactly the boot-path pieces we need.

STATUS: ostree 2026.6 BUILDS + PACKAGES on qemuarm64/scarthgap. ✅

### Strategic findings (2026-10-31)
- **poky master is an empty umbrella repo** (README + .gitignore only) —
  the Yocto project restructured poky into components in 2026. Release
  branches (scarthgap/walnascar) still work as before. There is no
  post-walnascar release branch on the poky repo.
- **Rust skew:** scarthgap cargo = 1.75; walnascar cargo = 1.84. bootc
  v1.1.7+ workspace uses edition2024 (needs cargo >= 1.85) → **bootc
  pinned to v1.1.6** (2025-03-03; edition2021, Cargo.lock v3, no
  edition2024 deps — verified by inspection). bootc repo moved
  containers/bootc → bootc-dev/bootc.
- Consequence to remember: on newer OE releases with rust >= 1.85,
  re-pin bootc to current.

NEXT: bootc cargo build (crate fetch + cross-compile), then image
assembly, podman wrap, bootc lint, TCG boot.

## 2026-10-31 — Phase 1 deployment: Yocto rootfs → ostree-native bootc container → installed + booted

Build side was done (hb-bootc-image: RT kernel + ostree + bootc v1.1.0 +
bootc layout). This section is the deployment half — every hard-won fact.

### bootc-image-builder: ABANDONED
`bwrap: execvp /run/osbuild/runner/org.osbuild.linux: No such file or
directory` — BIB's osbuild pipeline uses a distro-specific runner; unknown
distros (poky) get the generic `org.osbuild.linux` runner which fails in the
image pipeline. Spoofing os-release to centos would risk Fedora-specific
bootloader stages. Pivoted to bootc v1.1.0's own installer + an
**ostree-native container** (what upstream bootc CI does).

### ostree-native container from a Yocto rootfs
No packaged tool exists anymore: `ostree container commit` CLI is gone,
`ostree-ext-cli` is not packaged and its repo moved/disappeared in the 2026
restructure (github.com/ostreedev/ostree-ext → 404/auth prompt). Wrote
**~/ostree-encap** (VM): ~30-line Rust bin calling
`ostree_ext::container::encapsulate` (ostree-ext 0.15.2 from crates.io,
built with poky's native cargo via ~/cargo-bin symlinks — do NOT put poky's
native bin dir on PATH wholesale, its `rpm` breaks Fedora's multilib
pkg-config wrapper, exit 127).

Tree fixes required before `ostree commit` + encapsulate succeed
(all scripted in scripts/wrap-bootc-container.sh):
1. symlinks with target >100 chars (ca-certificates) → replace with copies;
   the tar exporter's link-name field overflows. MUST run before the /etc
   move — the symlinks are relative and dangle under /usr/etc.
2. `/etc` → `/usr/etc` (ostree convention; exporter maps it back, so
   keeping both duplicates every path).
3. no `/var/tmp` in the commit — ostree-ext synthesizes one and its
   "already present" check compares unprefixed paths, so a Yocto-style
   populated /var/tmp duplicates.
4. `/ostree -> sysroot/ostree` symlink (bootc install reads /ostree/repo).
5. labels `ostree.bootable=true` + `containers.bootc=1` (encapsulate Config).

Result: `podman pull oci:...` works, `bootc container lint` → "Checks
passed: 3". Pushed to a local registry:2 (localhost:5000) — needed for
Phase 2 anyway.

### bootc install to-filesystem: the toolchain gap
bootc v1.1.0's installer shells out to tools the minimal Yocto image
doesn't ship. Solved by bind-mounting the VM host's binaries through
loader-shim wrappers (/tmp/skopeo-wrap, scripts/bootc-install-target.sh):
skopeo, findmnt, lsblk, blkid, fstrim, fsfreeze, sfdisk, podman, conmon,
crun, netavark (host /lib+/lib64 mounted read-only; wrapper execs the host
ld-linux directly). Also required:
- GPT target with an ESP (plain filesystem image → sfdisk "no partition
  table" failure) — script creates 4G disk, 512M ESP + root, loop-mounts
- `--disable-selinux` (Yocto files picked up Fedora SELinux xattrs during
  extraction on the VM, which flips bootc's target-SELinux detection)
- permissive policy.json + insecure localhost:5000 registries.conf
  (baked into usr/etc/containers in the image: bootc overlays
  /etc/containers from the image's own copy)
- bootupctl stubbed out (no bootupd/grub in the image — qemu
  direct-kernel verification doesn't need a bootloader; productization
  would ship grub-efi + bootupd)
- `--pid=host --network=host --privileged`, /var/lib/containers + /dev
  bind mounts

"Installation complete!" — real ostree deployment on target: BLS entry
ostree-1.conf, kernel+initramfs under /boot/ostree/<stateroot-hash>/,
kargs `root=UUID=... ostree=/ostree/boot.1/default/<hash>/0`.

### Booting the deployment (qemu TCG, direct kernel)
- ostree v2026.6 renamed the binary: `ostree-prepare-root`, not
  `prepare-root` (initramfs module now tries both).
- initramfs-framework quirks vs dracut's ostree module:
  - initramfs must have /sysroot dir (prepare-root bind-mounts the
    physical root onto <deploy>/sysroot → symlink → /sysroot)
  - the deployment must carry a `sysroot -> /sysroot` symlink; libostree's
    admin-deploy path creates it, the container-deploy path does NOT.
    Added post-install (remount rw + chattr -i first — bootc finalized
    the target read-only/immutable)
- Bitbake gotcha (again): editing the initramfs module alone does NOT
  re-run hb-bootc-image do_rootfs (sstate) — the rootfs tarball kept the
  old initramfs.img; needs `bitbake -c rootfs -f hb-bootc-image`.

Scripts (all run in the Lima VM, synced from the repo):
- scripts/wrap-bootc-container.sh — tarball → fixed tree → ostree commit →
  encapsulate → podman + localhost:5000 (ends with `bootc container lint`)
- scripts/bootc-install-target.sh — fresh GPT disk → bootc install
  to-filesystem (all host-binary shims) → post-fixes → export
  kernel/initrd/kargs → release disk
- scripts/bootccheck-deployed.py — pexpect TCG boot of the installed disk
  with the BLS kargs; asserts PREEMPT_RT + `bootc status` deployment

## 2026-10-31 — Phase 1 COMPLETE: bootc recognizes the deployment

After the disk booted but `bootc status` said "System is not deployed via
bootc", the fix chain (each step exposed the next gap):

1. **`/run/ostree-booted` lost at switch_root.** bootc/libostree recognize
   an ostree boot via that marker, stamped by prepare-root into the
   initramfs /run tmpfs. initramfs-framework's finish.sh moves /dev,
   /proc, /sys onto the new root but NOT /run — busybox switch_root
   discards it. Fix: the ostree initramfs module now ends with
   `mount --move /run $ROOTFS_DIR/run`.

2. **That exposed the missing `/sysroot` mount (var.mount ELOOP →
   emergency mode).** With /run surviving, ostree's systemd generator
   output (var.mount) also survived — and failed: the deployment's
   `sysroot -> /sysroot` symlink made prepare-root bind the physical root
   at the *initramfs* /sysroot, which busybox switch_root drops (systemd's
   switch-root keeps it — that's the flow prepare-root is designed for).
   Result: /sysroot in the real root is a self-referential symlink.
   Fix: at install time, replace the deployment's sysroot symlink with a
   real directory — then prepare-root binds the physical root *inside*
   the deployment at <deploy>/sysroot, where it travels through
   switch_root. (First attempted in the initramfs module with
   rm-symlink + `mount --move`; that persisted on the rw deployment and
   broke the *second* boot — install-time is the right, idempotent place.)

3. **`bootc status` → "Reexec self: No such file or directory".** bootc
   re-execs itself through `unshare -m` to get a private mount namespace;
   the minimal image didn't ship unshare. Fix: `util-linux-unshare`
   added to hb-bootc-image.

Final state: `bootc status --json` reports
`"type":"bootcHost"`, booted image `localhost:5000/hb-bootc:v2`
(transport registry, imageDigest sha256:4b1ea969…, store ostreeContainer),
PREEMPT_RT live, clean multi-user boot — verified on TWO consecutive
boots of the same disk (idempotent).

Bitbake gotcha #2 (ordering): `bitbake -c rootfs -f initramfs-hb-bootc`
does NOT run do_image, so a following `rootfs -f hb-bootc-image` bakes the
OLD deploy cpio.gz into the rootfs; the final `bitbake hb-bootc-image`
regenerates the cpio.gz but only re-tars the stale rootfs. Correct order:
`bitbake -c rootfs -f initramfs-hb-bootc && bitbake initramfs-hb-bootc &&
bitbake -c rootfs -f hb-bootc-image && bitbake hb-bootc-image`. Always
verify the tarball's initramfs.img content before wrapping.

bootccheck-deployed.py: serial-console pexpect is echo-heavy — the echoed
command line contains the prompt pattern and literal `$?` markers. Output
is captured via `cmd > /tmp/hbout` + `cat` with a `HB$?DONE` sentinel that
only the executed line (HB<rc>DONE) can match.

## Phase 2: bootc upgrade + interrupted-upgrade (2026-11-02, DONE)

v2 → v3 via `bootc switch` on the booted disk, verified end to end
(`scripts/phase2-upgrade-test.py`), plus a SIGKILL-mid-upgrade test
(`scripts/phase2-interrupt-test.py`). Both PASS.

### What was built

- **v3 image**: one-recipe bump only — `HB_VERSION` in hb-bootc-image.bb
  stamps `/etc/hb-version`. Wrap+push to the local registry as before.
  Caught mid-test: the first "v2" rebuild already carried the v3 stamp
  (both commits said v3, `ostree diff` empty) — the version assertion was
  vacuous. Rebuilt a true v2 (stamp `v2`) and re-ran everything clean.
- **static skopeo baked into the image**: bootc's pull path
  (ostree-ext ImageProxy → containers-image-proxy) shells out to a
  `skopeo` binary the minimal image doesn't have — `bootc switch` died
  with "Creating importer: i/o error: No such file or directory".
  Built skopeo v1.16.1 static (CGO_ENABLED=0, build tag
  `containers_image_openpgp` to drop gpgme) and the wrap script bakes it
  at /usr/bin/skopeo. Productization gap: use a proper OE recipe
  (meta-virtualization has skopeo) instead of /tmp/skopeo-static.
- Registry reachability: guest reaches the VM registry via the qemu
  user-net gateway 10.0.2.2:5000 (guest's own localhost:5000 is
  unreachable). The image's registries.conf ships both.

### Hard-won facts

1. **bootc switch rewrites the boot layout** (loader.1 → loader.0, and a
   mirror at boot/loader). Any previously exported kargs are stale —
   "ostree-prepare-root: Couldn't find specified OSTree root .../boot.1/...".
   The test exports boot assets from the disk before every boot,
   selecting the deployment by its `.origin`
   (container-image-reference=...:vN) — NOT by dir name, BLS mtime, or
   deploy-dir mtime (booting a deployment touches its dir).
2. **bootc-switch-created deployments have NO `sysroot` entry** (the
   Phase 1 install-time fix replaced a symlink; switch deployments have
   nothing at all) → prepare-root's physical-root bind
   (mount(root, /sysroot.tmp/sysroot), ostree-prepare-root.c:427) fails
   ENOENT. Fix: repair from the HOST on the rw loop mount (chattr -i, rm
   -f, mkdir) — /sysroot is read-only in the running guest, so a
   guest-side fix silently fails. Deployments are created at serial
   subindices (.0, .1, .2...), so glob `deploy/*/`.
3. **A backgrounded `bootc switch` fails on its own** with "invalid
   reference format" from the image proxy (foreground to the same
   reference works). To kill mid-transaction, run the switch in the
   foreground and arm a background watcher:
   `(sleep 5; kill -9 $(pgrep -f 'bootc switch')) & bootc switch ...`.
4. **Guest-side TOML writes are a quoting minefield**: writing
   registries.conf via `echo "registries = [\"10.0.2.2:5000\"]"` loses
   the inner quotes at some layer → unquoted `10.0.2.2:5000` → TOML
   "Invalid float value" (or a confusing "invalid reference format" from
   the pull path). Use `printf '%s\n' '...' '...'` with single-quoted
   args and cat the file back to verify.
5. **Non-fatal bootc error**: switch/upgrade prints `ERROR Switching:
   Staging: Pruning: Listing images: No such file or directory` (prune
   stage, after successful staging) — judge success by the staged
   deployment in `bootc status --json`, not by absence of stderr.
6. BusyBox `head` doesn't take `-40` (use `head -n 40`).

### Measured delta (one-recipe bump v2 → v3)

- `ostree diff` rollback→booted: exactly one modified file,
  `/usr/etc/hb-version` (v2\n → v3\n).
- Registry images: 197 MB each (v1 without skopeo: 160 MB; the static
  skopeo costs ~19 MB uncompressed). Layer delta between v2 and v3 is
  just the stamp file.

### Interrupted upgrade (kill -9 mid-pull)

Switch to v1 (never pulled by this disk → real 61 MB fetch over qemu
user-net), SIGKILL 5 s in — bootc dies mid-"Fetched layers". After: the
booted deployment is untouched (`bootc status` unchanged), and a reboot
comes up cleanly on the same deployment with PREEMPT_RT. Transactional
safety holds: the staged/partial state never affects the running system.

Also observed: an interrupted switch can leave a partial deployment as
the boot default — the interrupt test re-runs the host-side sysroot
repair + asset export before every boot, which is also what a real
bootloader rollback path (booting the previous BLS entry) exercises.

## Phase 1.5a: meta-ros Jazzy ros_core closure (2026-11-02, IN PROGRESS)

Goal: build `ros-image-core` (meta-ros, scarthgap + Jazzy) for qemuarm64,
standalone first, then fold into hb-bootc-image (1.5b).

### Build host: EC2 c8i? — actually `ubuntu@ec2-3-128-87-0.us-east-2.compute.amazonaws.com`

- x86_64, 16 vCPU, 30 GB RAM, 145 GB gp3 root, **Ubuntu 24.04.5** (picked
  over AL2023 for first-class Yocto build-host docs; deps via the standard
  apt list).
- Sync: `rsync -az yocto-poc/ …:yocto-poc/` (commit e1c33b6 is not pushed —
  never push without being asked).
- kas venv: `apt install python3.12-venv` first (Ubuntu 24.04 images lack
  it), then `python3 -m venv ~/venvs/kas && pip install kas` (kas 5.5).
- `KAS_WORK_DIR=$HOME/yocto/kas-work` — **mkdir -p it first**: kas's
  `os.mkdir(ctx.build_dir)` does not create parents (first run died with
  FileNotFoundError).

### Ubuntu 24.04 AppArmor vs BitBake user namespaces

BitBake sanity check fails: "User namespaces are not usable by BitBake,
possibly due to AppArmor" (Ubuntu 24.04 restricts unprivileged userns).
The documented per-binary AppArmor profile (`profile bitbake
/home/ubuntu/venvs/kas/bin/python3.12 flags=(unconfined) { userns, }`
+ `apparmor_parser -r`) did NOT fix it (kas re-execs via bin/bitbake
shebang; the exec path never matched). Working fix — global sysctl:

```
echo kernel.apparmor_restrict_unprivileged_userns=0 | \
  sudo tee /etc/sysctl.d/99-bitbake.conf && sudo sysctl -p ...
```

(Instance-scoped PoC build; acceptable. On a hardened host, revisit the
profile matching the actual exec path.)

### kas/phase1-5.yaml

Replicates meta-ros's reference `kas/oeros-scarthgap-jazzy` combo with the
exact pins from their `build` branch: OE-core `70dc1594`, bitbake `cff3be6f`
(2.8), meta-openembedded `b5874ea0`, meta-ros `c93b6b4` (scarthgap); layers
meta-ros-common + meta-ros2 + meta-ros2-jazzy, distro `ros2`. Deviations:
- `machine: qemuarm64` (our pipeline target)
- optional clang / clang-revival / lts-mixins / qt fragments DROPPED — add
  back only if the closure build demands them
- `INIT_MANAGER = "systemd"` from the start (hb-bootc needs pid1 systemd;
  avoids rebuilding the closure in 1.5b)
- `INHERIT += "rm_work"` (disk headroom), `WARN_QA:remove = "license-exists"`

Build: `nohup kas build kas/phase1-5.yaml > ~/logs/phase1-5-build.log 2>&1`
— ~7726 tasks; running as of 17:38 UTC 2026-11-02 (task 2046 at the 5-min
mark).

### Phase 1.5b: hb-bootc-image + ros_core (2026-11-03, BUILT)

- `kas/phase1-5b.yaml` = the 1.5 layer stack + `meta-hb-bootc`, target
  `hb-bootc-image`, RT kernel + initramfs + systemd as in phase1.yaml.
- `hb-bootc-image.bb`: `IMAGE_INSTALL:append:ros2 = " ros-core"` — the
  distro-name override fires only under meta-ros's ros2 distro; the poky
  phase1 build is untouched. (Checked meta-ros's ros-image-core.bb: the
  `ros_distro_*` / `*_image` class inherits only affect package recipes
  and the image basename — an image that just installs the built closure
  doesn't need them.)
- **kas path-repo gotcha (EC2):** kas resolved `path: meta-hb-bootc`
  against `KAS_WORK_DIR` (`${TOPDIR}/../meta-hb-bootc` in bblayers.conf),
  not the manifest's own tree. Fix: `ln -s ~/yocto-poc/meta-hb-bootc
  ~/yocto/kas-work/meta-hb-bootc`. Also git-init the rsynced tree so kas
  can compute the manifest repo root.
- Result (7 min, 7654/7904 from sstate, 0 errors):
  `hb-bootc-image-qemuarm64.rootfs.tar.bz2` **100 MB** (491 MB ext4;
  pre-ROS image was 71 MB tar / 160 MB container). Verified inside the
  tarball: `opt/ros/jazzy/bin/ros2`, `usr/bin/bootc`,
  `usr/lib/modules/6.6.147-rt31-yocto-preempt-rt/vmlinuz`,
  `etc/hb-version`. Kernel = linux-yocto-rt 6.6.147-rt31.
- Next: pull tarball + kernel + initramfs to the Lima VM, re-run the
  wrap → bootc install → TCG boot pipeline unchanged.

### Phase 1.5b verification + v4→v5 upgrade (2026-11-03, DONE)

- **Deployed-boot check** (`bootccheck-deployed.py`, extended): the
  installed v4 disk boots under TCG with PREEMPT_RT, `bootc status
  --json` reports `type: bootcHost` / booted `localhost:5000/hb-bootc:v4`
  (digest be12382e…), and — new assertion — `. /opt/ros/jazzy/setup.sh
  && ros2 --help` works, `ros2 pkg list` = **124 packages**. The ROS
  check self-skips on images without /opt/ros.
- **Image-size quirk:** changing `HB_VERSION ?=` in the recipe did NOT
  invalidate `do_rootfs` (sstate kept serving the old stamp; `bitbake -e`
  showed the new value but the dry-run said up-to-date). Fix for PoC
  iteration: `kas shell … -c "bitbake -C rootfs hb-bootc-image"`.
- `phase2-upgrade-test.py` parameterized: `argv [from_tag] [to_tag]`
  (defaults v2 v3 — the original run is unchanged).
- **v4 → v5 `bootc switch`** on the ROS-bearing disk (100 MB tarball /
  491 MB ext4 per version): PASS — new deployment booted, v4 retained as
  rollback, `/etc/hb-version` = v5, PREEMPT_RT live. Transactional
  upgrade semantics hold with the full ROS closure in the image; the
  one-file delta model still applies (only the stamp changed).

Phase 1.5 status: **DONE** — Yocto source-built ros_core + RT kernel +
ostree/bootc in one image, booted, ROS-verified, and transactionally
upgradable.

### Phase 3: chunkah rechunking + chunked upgrade test (2026-11-03, DONE)

Goal: rechunk the Yocto bootc images with chunkah (content-based layers,
like the Fedora stack) and prove install + boot + transactional upgrade
on the chunked images under bootc 1.1.0.

**The format problem.** bootc 1.1.0 (newest buildable on scarthgap's
rust 1.75) uses ostree-ext's *encapsulated* image contract
(`container/store.rs parse_manifest_layout`): layer 0 must be an
ostree-repo tar ("ostree layer"), the `ostree.final-diffid` label names
the target layer, layers before/after map to object-store chunks /
derived plain-tar layers. Three dead ends, each mapped to that code:

1. chunkah-rechunked ostree-encap image: the chunked layer 0 is no
   longer a valid repo tar → "Missing xattrs reference".
2. plain single-layer image (podman import) with the label patched to
   the last layer: a plain tar cannot be unencapsulated → "Commit
   object not found".
3. hybrid with a *populated* base commit: chunk layers re-delivered the
   rootfs's embedded `/sysroot/ostree/repo` objects → `ostree
   rev-parse --single` (bootc install's source-info probe) saw >1
   commit → "Multiple commit objects found".

**The working hybrid format** (`assemble-chunked-bootc.py`):
- layer 0 = ostree-encap'd *near-empty* base commit, built from a tree
  of just symlinks + placeholder files:
  - usrmerge/ostree compat symlinks: `bin lib sbin -> usr/…`,
    `opt -> usr/opt`, `root home srv -> var/…`, `ostree ->
    sysroot/ostree` (bootc's runtime sysroot probe needs the last one)
  - `dev proc sys boot run tmp/.hb-keep` — ostree cannot store empty
    dirs, but the initramfs switch_root and systemd need these
    mountpoints; `.hb-keep` files are shadowed by the runtime mounts
- layers 1..N = chunkah chunks (max-layers 32), imported through
  ostree-ext's **derived-layer** path
- config: one history entry per layer (`layers_with_history()` demands
  it — "Truncated history"), `ostree.final-diffid` → the base layer's
  uncompressed diffID

**Rootfs prep that makes chunks importable** (wrap-plain-container.sh,
steps 4b-4d): strip `sysroot/ostree` (the repo comes from layer 0);
move `opt → usr/opt` — ostree-ext's tar filter keeps only
`usr`/`etc`/`var` content, everything else at top level (including
compat symlinks) is silently dropped; `tar --hard-dereference`
round-trip to break hardlink groups (1067 in the ROS rootfs — the
identical ament `.dsv` env files) that chunkah splits across layers
("Failed to find object").

`bootc-install-target.sh` still creates `sysroot` as a real dir in each
deployment (unchanged); it also mkdirs `dev/proc/sys/boot` for installs
where the base layer predates the placeholder fix.

**Results (v4k/v5k, 33 layers each, 132 MB):**
- install: PASS — `bootc install to-filesystem` unencapsulates the
  empty base + imports 32 chunks as derived layers
- boot: PASS — PREEMPT_RT, `bootc status` type bootcHost, ROS 2 works
  (`ros2 pkg list` = 124) via `/usr/opt`
- `bootc switch` v4k→v5k: PASS — **"layers already present: 32; layers
  needed: 1 (54.0 MB)"**; booted v5k, v4k rollback, `/etc/hb-version`
  v5. ostree content diff between the two commits: exactly one file,
  `M /usr/etc/hb-version`.
- Known wart: `bootc switch` exits 1 at `Pruning: Listing images` —
  bootc's prune shells out to `podman` (imgstorage.rs `new_image_cmd`),
  which the minimal Yocto image doesn't carry. Harmless: the new
  deployment is fully staged. A productized image would add podman or a
  later bootc would use the image-proxy API.
- The 54 MB "one layer" is chunkah's bigfile split (kernel/initramfs
  land in one chunk); the *shared* 32 layers are the compressed content
  — this is the same shape as the Fedora stack's rechunked images.

Phase 3 status: **DONE** — chunkah-rechunked Yocto bootc images are
installable, bootable, and transactionally upgradable under bootc
1.1.0, with 32/33 layers shared across image versions.

### Phase 3 refactor: rootfs fixes moved into the build (2026-11-03)

Follow-up to the chunking work: two of the end-of-pipeline patches were
really rootfs *shape* problems, so they now run at image build time and
apply to every artifact (tarball, plain image, chunked image):

- `hb_bootc_usr_layout` (hb-bootc-image.bb): /opt → /usr/opt + compat
  symlink. Was a manual step in wrap-plain-container.sh.
- `hb_deref_hardlinks`: breaks bitbake/sstate hardlink groups (cp -p
  round-trip per file). Was a `tar --hard-dereference` round-trip.

Validated standalone against the pristine v4 rootfs: 1067 hardlinks →
0, opt symlink resolves, `/opt/ros/jazzy/bin/ros2` intact. The recipe
wiring itself gets proven at the next bitbake image build.

What deliberately stays at the assembly stage (they are properties of
the *ostree image format*, not of the rootfs):
- the encapsulated base commit (now codified in
  `scripts/build-encap-base.sh` instead of ad-hoc commands; reproduces
  the exact working base payload — verified entry-for-entry)
- history entries / `ostree.final-diffid` (assemble-chunked-bootc.py)
- `bootc-install-target.sh`'s deployment fixups (sysroot dir, runtime
  mountpoint mkdirs — the latter redundant since the base commit gained
  `.hb-keep` placeholders, kept for pre-placeholder installs)

### Phase 3 refactor 2: bbclasses for bootc / buildah-OCI / chunkah (2026-11-03)

Three classes in meta-hb-bootc/classes/, modeled on meta-virtualization's
docker image class:

1. `hb-bootc.bbclass` — pure refactor: the rootfs-time bootc layout,
   usr-merge, hardlink-deref and version-stamp functions moved out of
   hb-bootc-image.bb (which now just `inherit hb-bootc`), so any image
   recipe can adopt the bootc shape.
2. `hb-oci.bbclass` — image type `oci`: wraps the finished rootfs into a
   single-layer OCI layout with **buildah** (`from scratch` + mount +
   cp + `push oci:`), daemonless, with the bootc labels. Requires
   buildah on the build host. NOT yet exercised by a bake — the
   equivalent flow (rootfs tar → podman import) produced the tested
   images; watch the fakeroot/pseudo interaction on first use.
3. `hb-chunkah.bbclass` — `do_image_chunk` (after do_rootfs): chunkah
   re-split into content-based layers, plus `HB_CHUNKED_HYBRID = "1"`
   to build the encapsulated base commit (needs ostree + ostree-encap
   on the host) and assemble the bootc-installable hybrid via
   meta-hb-bootc/scripts/assemble-chunked-bootc.py (copy of the
   yocto-poc/scripts version). Also NOT yet exercised by a bake.

Both new classes implement command sequences already proven by the
scripts; only the bitbake wiring (fakeroot env, task ordering, deploy
paths) awaits validation at the next image bake on a real build host.

### Phase 3 refactor 3: de-hardcode the bbclasses (2026-11-03)

The three classes were reworked to be recipe-agnostic rather than
PoC-shaped: hb-bootc now discovers the kernel via the machine's
KERNEL_IMAGETYPE and the initramfs via INITRAMFS_IMAGE (no qemuarm64
names), takes BLS title/kargs from HB_BOOTC_TITLE/HB_BOOTC_KARGS, and
the lsinitrd shim is opt-in (HB_BOOTC_LSINITRD_SHIM). hb-chunkah's
hybrid base tree is data-driven: HB_HYBRID_BASE_SYMLINKS (now includes
lib64, so x86_64 usrmerge works) and HB_HYBRID_BASE_MOUNTPOINTS.
hb-oci gained HB_OCI_OUTPUT_TYPE (oci dir vs oci-archive). Any layered
bootc image build can now inherit the classes and tune via variables.

### Phase 3 end-to-end: Yocto builds the layered image (2026-11-03)

`kas/phase3.yaml` (extends phase1-5b) turns the classes on for the
real image: `IMAGE_CLASSES += "hb-oci hb-chunkah"`, `IMAGE_FSTYPES +=
"oci"`, `HB_CHUNKED_HYBRID = "1"`. One `kas build` now produces, in
`tmp-glibc/deploy/images/qemuarm64/`:

- `hb-bootc-image.oci` — single-layer OCI (buildah)
- `hb-bootc-image-chunked.oci` — 32 chunkah content layers
- `hb-bootc-image-base.oci` — encapsulated base layer
- `hb-bootc-image-hybrid.oci` — the 33-layer bootc-installable image

Validated end to end on the Lima VM build host (ROS closure compiled
from source, ~2.5 h with shared sstate): skopeo-copy the hybrid to the
registry, `bootc install to-filesystem`, qemu boot (PREEMPT_RT, ROS 2
Jazzy 124 pkgs, `bootc status` reports the deployment), then `bootc
switch` v6→v7 with a version-stamp-only bump: staged transactionally,
v6 retained as rollback. PASS.

Hard-won facts from wiring the classes into bitbake (each cost a failed
bake):

- **bitbake task PATH ≠ host PATH.** Tasks see only `tmp/hosttools`;
  chunkah/buildah/ostree/skopeo must be added via
  `HOSTTOOLS += "chunkah buildah ostree skopeo"` in local.conf.
- **`$HOME` is a throwaway dir in tasks** (and `kas shell` regenerates
  local.conf, so hand-appended settings there vanish) — host tool paths
  like `HB_OSTREE_ENCAP` must be absolute, in the kas yaml.
- **`${FILE}` in a class resolves to the inheriting recipe**, and
  `${LAYERDIR}` is only defined while layer.conf parses — the layer
  captures `HB_LAYERDIR = "${LAYERDIR}"` in layer.conf for classes to
  use (assembler script path).
- **Timestamped `${IMAGE_NAME}` breaks cross-task artifact references**
  (the stamp timestamp changes per build) — the chunk/base/hybrid
  outputs use stable `${IMAGE_BASENAME}`-based names.
- **ostree aborts under pseudo** (`pseudo client abort`) — the hybrid
  assembly is a separate non-fakeroot `do_image_hybrid` task;
  `do_image_chunk` stays fakeroot so chunkah records root:root.
- **Fedora's ostree has no `commit --quiet`.**
- **bitbake's default network isolation** drops every task without a
  `network` flag into a single-mapping user namespace
  (`bb.utils.disable_network`) — rootless buildah cannot create its own
  userns from inside that, dying with
  `write /proc/<pid>/setgroups: operation not permitted`. Fix:
  `do_image_oci[network] = "1"` (the flag only avoids the unshare; the
  task uses no network).
- **buildah under fakeroot**: pseudo's `LD_PRELOAD` breaks buildah's
  reexec, its fake passwd (PSEUDO_PASSWD) breaks user lookup, and
  recipe-sysroot-native's non-setuid newuidmap breaks uid mapping —
  buildah runs via
  `env -u LD_PRELOAD PATH=/usr/bin:/bin PSEUDO_DISABLED=1`. Rootless
  `buildah mount` doesn't work outside `buildah unshare`, so the flow
  is `from scratch` → `add <rootfs-dir>` (copies CONTENTS to /,
  rootless uid mapping makes files 0:0) → `config` → `commit` (scratch
  containers can't be pushed directly) → `push oci:`.
- **registries.conf must be v2 format** (`[[registry]] location=...
  insecure = true`); the v1 `[registries.insecure]` form is rejected
  when bootc reads the image's own config at install time.
- **bootc 1.1.0's pull path execs a `skopeo` binary** — the minimal
  image needs one baked (`HB_BOOTC_SKOPEO_STATIC`, static build
  CGO_ENABLED=0), or `bootc switch` dies with "Creating importer: i/o
  error: No such file or directory".
- **`rm_work` deletes the per-recipe IMGDEPLOYDIR**; the artifacts
  survive in the global deploy dir (written before cleanup).

## Layout reorganization: end-to-end/ folder (2026-11-05)

The Phase 3/4 layered-image work moved out of the base PoC tree into
`end-to-end/` (commit 396c1ea):

- `hb-oci` / `hb-chunkah` bbclasses + the hybrid assembler moved from
  `meta-hb-bootc` into a **new classes-only layer, `meta-hb-e2e`** (own
  `conf/layer.conf`, added to BBLAYERS by the manifest; assembler path
  resolves via `HB_E2E_LAYERDIR` captured there — the old `HB_LAYERDIR`
  capture in meta-hb-bootc was removed as unused).
- `kas/phase3.yaml` → `end-to-end/kas/phase3.yaml`; its include is now
  `../../kas/phase1-5b.yaml` (kas resolves includes relative to the
  manifest's own dir).
- `build-encap-base.sh` + `patch-oci-final-diffid.py` →
  `end-to-end/scripts/` (format-development helpers; the classes do this
  in-tree now). The duplicate top-level `assemble-chunked-bootc.py` was
  dropped — the layer copy is the one `hb-chunkah` invokes.
- `vm-sync.sh` rsyncs **both** layers into kas-work
  (`meta-hb-bootc` from the parent tree, `meta-hb-e2e` from end-to-end/).
- Run: `scripts/vm-sync.sh && scripts/vm-kas.sh build
  end-to-end/kas/phase3.yaml`. Validation scripts + this journal stay
  shared in the parent tree (referenced as `../scripts/`, `../docs/`).

A first attempt also duplicated the FULL dependency chain (all kas
manifests, the whole meta-hb-bootc layer, every script, the journal)
into the folder to make it standalone — reverted by request
(7f293c9 → reset): only the end-to-end-PoC-specific files live there;
the base layer, shared manifests and validation tooling remain single
copies in the parent tree.

NOTE: not yet re-baked from the new layout — the layer wiring is the
same mechanism phase1-5b.yaml uses for meta-hb-bootc, but the first
`vm-sync.sh` + build from `end-to-end/kas/phase3.yaml` should be watched
as the confirmation.

## 2026-11-17 — Phase 4 OpenShift handoff

### Completed before cluster shutdown

- Approved immutable release: `anomalynet-v3`.
- Approved model SHA-256:
  `4451989831e5551be121a687cfdb6baafc5b456703c47d64eac74b4ed7554edb`.
- Builder image validated in OpenShift with KAS/BitBake, Buildah, Chunkah,
  OSTree, `ostree-encap`, and Skopeo:
  `image-registry.openshift-image-registry.svc:5000/my-first-model/yocto-bootc-builder@sha256:6dcdfdc806e73d5c4dad039634ef6adcfc2f1ef15a7264ad78477f91386e34f0`.
- The Phase 4 workspace PVC was expanded from 30 GiB to 60 GiB after the
  initial cold build exhausted the volume. The resize completed successfully.
- Failed stale PipelineRuns `-2`, `-3`, and `-4` were removed. The model
  release PVC was retained because it is still required by the inference and
  promotion workloads.
- Source fixes were pushed to `origin/add-ros2-base-images` through commit
  `3e40657`. The branch now contains the Skopeo staging fix and POSIX shell
  compatibility fix.

### Last run and failure

`PipelineRun/anomalynet-v3-yocto-bootc-promotion-8` reached:

- `clone-source`: Succeeded
- `stage-approved-model`: Succeeded
- `yocto-build`: Failed after 3,498 of 3,509 tasks

The final failure was in `do_chunked_bootc_chunk`, while Chunkah walked the
generated rootfs:

```text
failed to walk rootfs
getting metadata for /boot/Image-6.6.160-rt31-yocto-preempt-rt
Bad address (os error 14)
```

This is distinct from the earlier resolved failures involving workspace size,
missing staged Skopeo, and `/bin/sh` rejecting `pipefail`. The rootfs itself
completed successfully; the failure is specific to Chunkah processing the
kernel image during OCI layer chunking.

### Resume checklist

1. Recreate/login to the OpenShift cluster and verify namespace/PVCs.
2. Preserve the 60 GiB `phase4-yocto-workspace` PVC, or recreate it at 60 GiB
   if the cluster teardown deleted it.
3. Inspect the full `do_chunked_bootc_chunk` log and Chunkah command/output.
4. Investigate the Chunkah `Bad address` failure on the kernel file before
   retrying. Check Chunkah version/resource limits, rootfs file metadata, and
   whether the kernel file needs special handling or exclusion from content
   chunking.
5. Do not publish an OCI image until `validate-artifact` succeeds.
6. After a successful artifact build, run boot/inference, publication only
   with runtime-provided credentials, upgrade, rollback, and interrupted-
   upgrade checks.

## 2026-11-17 — Phase 4 promotion-30 ARM64 validation COMPLETE ✅

### Promotion and artifact identity

- Promotion-30 completed the source checkout, approved-model staging, cached
  Yocto/BitBake build, hybrid OCI assembly, and artifact validation in
  OpenShift.
- The approved immutable model remains `anomalynet-v3`, SHA-256
  `4451989831e5551be121a687cfdb6baafc5b456703c47d64eac74b4ed7554edb`.
- The generated OCI config is `linux/arm64`.
- The runtime image contains `/usr/bin/skopeo` as a statically linked ARM64
  executable. This fixes the earlier ARM64 bootc importer failure caused by
  embedding the amd64 builder helper (`Exec format error`).
- Local deployment artifact: `/Users/xiezhang/phase4-hybrid-native.oci`;
  OCI index SHA-256:
  `fd3ccbc9a849cddd6740155d04ce8ae230c8713c953b7091ca67dd60af208c47`.
- Deployment-only local registry reference:
  `localhost:5000/generic-inference-bootc:v3-native`.
- Local registry digest:
  `sha256:0b2b425a3e4397a81a893f54d9b9f5e8aa385f48dd0709db5cee42b22afe284e`.
- No Quay.io or other external publication was performed.

### Install, boot, and inference

- `bootc install` completed successfully onto
  `/tmp/phase4-v3-disk.img` using the local Lima Fedora aarch64 VM.
- The installed disk booted in ARM64 QEMU with kernel
  `6.6.160-rt31-yocto-preempt-rt`; `uname -v` confirmed `PREEMPT_RT`.
- `/version` returned model `AnomalyNet`, version `anomalynet-v3`, and the
  approved model SHA-256 above.
- Normal inference passed with 32 samples of `50`:
  classification `normal`, probability `0.9982409198829229`.
- Anomaly inference passed with 16 samples of `50` followed by 16 samples of
  `110`: classification `anomaly`, probability `1.0`.

### Lifecycle safety checks

- Same-release transaction check **PASSED** using
  `bootc switch ...:v3-native` → `...:v3-native` with the native ARM64
  Skopeo helper. The switch staged successfully, rebooted into the requested
  deployment, retained the prior deployment as rollback, and repeated both
  inference classifications successfully. The OSTree diff was produced.
- Interrupted transaction check **PASSED**: SIGKILL during the same-release
  `bootc switch` left the booted deployment unchanged; after poweroff and
  reboot the system still booted cleanly with `PREEMPT_RT` and a consistent
  bootc status.
- The lifecycle harness now accepts `CHUNKED_BOOTC_MODEL_VERSION` because a
  deployment tag (`v3-native`) is not the same identifier as the immutable
  service version (`anomalynet-v3`).
- A semantic version-changing upgrade/rollback is **NOT CLAIMED**: only one
  approved release/image is available, so `v3-native` → `v3-native` validates
  transaction and interruption safety but cannot demonstrate a model-version
  change. A second approved image is required for that test.

### Phase 4 disposition

The approved `anomalynet-v3` image is validated for local ARM64 QEMU
deployment, boot, inference, and bootc transaction safety. It remains a
deployment-only artifact; external publication is intentionally out of scope.

### Builder separation correction

The Phase 4 promotion boundary was tightened after validation. The builder is
now a separately built prerequisite, not something completed or modified by a
promotion `PipelineRun`:

- `yocto-builder.Containerfile` uses intermediate build-only stages for Go and
  Rust compilation. The final builder stage copies only the completed Chunkah,
  `ostree-ext` CLI, and static ARM64 Skopeo binaries; Go/Rust toolchains and
  source trees are not present in the final image.
- The builder was rebuilt and smoke-tested before promotion with digest
  `sha256:63615f278a980c10932ad0442f7dba837035b955c187ad3b28ad78daafcc81b6`.
  The static helper was verified as an AArch64, statically linked ELF.
- The digest-pinned `yocto-builder-image` pipeline parameter now references
  that image. The Tekton build task only checks for the preinstalled tools and
  helper; it no longer clones Skopeo, installs Go, or compiles anything.
- Updating the builder is a separate OpenShift BuildConfig operation. A new
  builder digest must be smoke-tested and explicitly pinned before submitting
  a later promotion run.

### Phase 5 kickoff

Phase 5 starts with a single OpenShift Virtualization edge-device VM rather
than a Kubernetes Deployment or a fleet. The checked-in contract is
`bootc-chunked-inference/openshift/phase5/edge-device-vm.yaml`:

- the VM uses a CDI-imported raw/qcow2 disk containing the approved ARM64
  hybrid bootc artifact;
- the guest image now includes `edge-device-agent`, which reports device
  identity and simulated temperature on port 8090 and writes local state under
  `/run/edge-device`;
- VM identity and sensor values are supplied through the VM's NoCloud config;
- the manifest has not been applied because the connected cluster does not
  currently expose OpenShift Virtualization/KubeVirt resources.

## 2026-12-02 — AnomalyNet v4 clean-room build and switch postmortem

The fine-tuned model was built in a fresh namespace and PVC after the earlier
reuse attempt encountered workspace and execution-environment problems:

- namespace: `xieshen-anomalynet-v4-repro`;
- workspace: fresh 120 GiB PVC `anomalynet-v4-tekton-workspace`;
- PipelineRun: `anomalynet-v4-yocto-bootc-repro-01`;
- model SHA: `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb`;
- replacement builder digest:
  `sha256:a221bffc94a1c0e29da74eeb9a81408426e4f248d1cac30845a9f6ad1f93610d`.

The PipelineRun completed all four executable tasks successfully and reported
`Phase 4 artifact validation: PASS`. The OCI index checksum was
`d961eeffec565d2a9b3a49e81b448c9c2f9bbf2e4f2047cf443291bd32021ab0`.

The subsequent direct `bootc switch` on the disposable EC2/QEMU guest exposed
a packaging defect. The v4 OSTree deployment staged and booted, with the v3
deployment retained as rollback, but the running service still reported
`anomalynet-v3` and model SHA
`4451989831e5551be121a687cfdb6baafc5b456703c47d64eac74b4ed7554edb`. Normal
and anomaly inference responses were byte-for-byte equivalent to the v3
baseline. Inspection of the booted deployment confirmed that its embedded
`model-manifest.json`, `model.json`, and `/etc/chunked-bootc-version` were all
v3. Therefore the switch test passed at the OS deployment level but failed as
a fine-tuned model upgrade.

### Postmortem findings and corrective rules

1. **Do not reuse stateful workspaces after an environment-level failure.**
   The earlier workspace mixed prior source, generated output, ownership, and
   cache state. A new namespace and empty PVC removed that ambiguity and made
   the v4 build reproducible.
2. **Do not fix only the PipelineRun boundary.** The v4 run changed the
   release assertion and parameters, but the build task still selected the
   v3 KAS file. That KAS file hard-coded
   `BOOTC_MODEL_RELEASE = "anomalynet-v3"`, so BitBake correctly packaged v3.
3. **Important run-varying settings must not be hard-coded.** Model release,
   KAS configuration, machine/architecture, image version, and model source
   must be derived from one validated parameter or generated configuration.
   A release parameter is not genuinely variable if a downstream KAS file,
   recipe, task, or filename silently pins a different release.
4. **Validate the payload inside the OCI image, not only sidecar metadata.**
   Artifact validation must inspect the embedded model manifest and model SHA
   from the assembled image before any deployment or switch test is started.
   The v4 run's sidecar checks passed while the image still contained v3.
5. **Use an end-to-end identity check before claiming an upgrade.** After
   boot, `bootc status`, `/version`, the embedded manifest, and both inference
   paths must agree on the target release and SHA.

The periodic status automation was deleted after the PipelineRun completed.
The EC2 test used only the disposable QEMU disk; the host root disk and
`/dev/nvme1n1` remained untouched.

The first acceptance gate is VM boot, bootc status, inference health, device
identity, and sensor state. Fleet waves and rollback orchestration follow only
after that single-device gate passes.

### Corrected v4 acceptance result (PipelineRun `-02`)

The corrected clean-room run used PipelineRun
`anomalynet-v4-yocto-bootc-repro-02` and fresh workspace PVC
`anomalynet-v4-tekton-workspace-02`. Yocto, OCI assembly, and embedded payload
validation all passed. The hybrid OCI layout was independently revalidated
locally before deployment:

- release: `anomalynet-v4`;
- embedded model SHA:
  `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb`;
- local OCI `index.json` SHA-256:
  `d4b5b2b9ae9a626cdadf5c4e312e7f68bb483be1ef6dfacd630c4d2855617a94`.

On the disposable x86_64 EC2/QEMU guest, the known-good v3 image was booted
first and measured before the switch. `bootc switch` then staged v4 from the
guest-reachable disposable registry, rebooted the same edge disk, and retained
v3 as the bootc rollback deployment. The switch emitted the known non-fatal
pruning message `Listing images: No such file or directory`; `bootc status`
still reported the v4 deployment staged and, after reboot, booted.

| Check | v3 before switch | v4 after switch |
|---|---|---|
| `/version` release | `anomalynet-v3` | `anomalynet-v4` |
| `/version` SHA | `4451989831e5551be121a687cfdb6baafc5b456703c47d64eac74b4ed7554edb` | `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb` |
| `/healthz` | `{"ok": true}` | `{"ok": true}` |
| normal probability | `0.9982409198829229` | `0.9982758822339828` |
| anomaly probability | `1.0` | `1.0` |
| kernel | PREEMPT_RT | PREEMPT_RT |

The embedded v4 `model-manifest.json` matched the release and SHA above, and
`/etc/chunked-bootc-version` reported `anomalynet-v4`. `bootc status --json`
after reboot reported the v4 registry image digest
`sha256:cfb19da5cfa698106190810be7092b4dc0bf235a8348e0be312400e2124ca62c`
as booted and the v3 `localhost/anomalynet-v3:direct` deployment as rollback.
Both normal and anomaly classifications remained correct; the normal score
changed slightly as expected from the fine-tuned payload, while the anomaly
score remained saturated at `1.0`. This completes the real v3 → v4 bootc
switch acceptance test.

## 2026-12-02 — AnomalyNet promotion hardening (local work; execution incomplete)

The existing combined-image workflow is the baseline; no runtime/weights split
was started. The local final-artifact gate and pipeline definition were
improved, but no new Tekton PipelineRun or guest deployment was launched.

### Implemented locally

- Replaced the OCI payload validator with a final-layout validator that checks
  OCI descriptor digests and sizes, selects the requested platform, applies
  layer whiteouts when resolving the effective filesystem, and independently
  verifies model and model-manifest file hashes, release, and format. Its JSON
  result records the OCI manifest digest and index checksum.
- Added six local regression tests, including the original false-pass scenario
  (v4 approved inputs paired with v3 OCI contents), corrupt blob rejection,
  wrong-platform rejection, manifest-file hash rejection, and whiteout
  handling.
- Updated the Tekton promotion definition to require a full source commit SHA,
  digest-pinned builder, model and manifest hashes, platform, and format. It
  uses a unique per-PipelineRun checkout/build/output directory, revalidates
  the copied OCI layout in the final validation task, exposes the validated
  artifact identity as a Tekton result, and removes username/password
  parameters and TLS-verification bypass from optional publication.
- Updated the README to distinguish this local hardening from the remaining
  end-to-end work and to warn against submitting the legacy PipelineRun.

### Local test evidence

- `python3 -m unittest discover -s yocto-poc/bootc-chunked-inference/tests -p
  'test_*.py' -v` — 6 tests passed.
- `ruby` YAML parse plus parameter/workspace-reference check — passed; five
  tasks parsed.
- Extracted Tekton scripts passed `bash -n`; Python files passed compilation.
- Existing v3 layout `artifacts/anomalynet-v3-repro-03/...-hybrid.oci` passed
  with expected model and manifest hashes sourced independently from the
  checked-in v3 release.
- Existing v4 layout `artifacts/anomalynet-v4-repro-02/...-hybrid.oci` passed
  for release `anomalynet-v4`, model SHA
  `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb`, and
  platform `linux/amd64`. The measured manifest file SHA was
  `f5deb804a85f3a11eeb43cbb7b95ecdffbb44263ea837815cb04c0073826e7cb`, but it
  was extracted from that same OCI artifact because the independent approved
  v4 manifest input is not present locally; it is a validator smoke test, not
  independent release approval. The archived index SHA remains
  `d4b5b2b9ae9a626cdadf5c4e312e7f68bb483be1ef6dfacd630c4d2855617a94` and the
  image manifest digest is
  `sha256:50b54c877c94bd791f05836600f159c0da77b63b6589d2dd8407ffa428e5a6c4`.

### Remaining blockers / not signed off

- KAS still tracks the mutable `scarthgap` branch and the build task still
  edits a private KAS copy to materialize release settings. The updated build
  path has not been exercised in a fresh PipelineRun, including the later
  Buildah change.
- A server-side dry-run of the updated Tekton Pipeline succeeded in the
  connected cluster (`anomalynet-tekton-schema-check-20261202b`); no cluster
  object was persisted. The current project remains shared `default`. The
  legacy PipelineRun lacks the now-required inputs, so a fresh dedicated
  namespace/PVC is required before running it. The existing
  `xieshen-anomalynet-v4-repro` namespace and its PVCs are prior-run resources
  and were not reused.
- The supplied SSH access reached the Fedora 44 x86_64 EC2 host. Read-only
  preflight confirmed QEMU, qemu-img, cloud-localds, loop/mount tools, and
  74 GiB free on the root filesystem. An unmounted 80 GiB NVMe device was
  visible, but its ownership/use was not established and it was not touched;
  `/dev/nvme1n1` remains explicitly untouched.
  The host lacks Python `pexpect`. AWS STS identity validation still fails, but
  SSH access works. The EC2/QEMU v3 → v4 → v3 guest test was not run because
  the checked-in harness and Tekton deployment task are not ready, and the
  independent v4 manifest SHA is unavailable.
- The updated source is only in the local worktree. The pipeline clones remote
  Git, so a reviewed commit must be pushed manually by the user before a real
  PipelineRun can consume these changes. The Tekton fine-tuning entry point
  also remains unimplemented.
- R1–R5 remain pending in the execution/sign-off checklist. Local unit tests
  and archived-artifact smoke checks are not a substitute for the missing
  pinned PipelineRun, negative pipeline run, deployment/rollback run, and
  training handoff.

## 2026-12-03 — AnomalyNet v4 fresh-PVC cloud smoke retry02

The single authorized fresh-resource retry completed the Phase 4 build and
artifact validation. The validated OCI was subsequently pushed to the owned
internal ImageStream and passed a standalone direct-install QEMU smoke test on
the corrected EC2 host. This is supporting boot/runtime evidence, not the
checklist's same-disk v3 → v4 → v3 deployment/rollback or full release sign-off.

- Namespace: `anomalynet-phase4-retry-20261202-02`.
- Fresh shared workspace/cache PVC: `anomalynet-phase4-retry-source-20261202-02`
  (120 GiB).
- PipelineRun: `anomalynet-v4-cloud-smoke-20261202-retry02`.
- Source commit: `b4fd0c73d169d483aff0c5301fa7ddc415792d87`.
- Build target: `qemux86-64`, `linux/amd64`; builder pinned by digest. The
  approved-model staging task verified model SHA
  `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb` and
  manifest-file SHA
  `f5deb804a85f3a11eeb43cbb7b95ecdffbb44263ea837815cb04c0073826e7cb`.
- PipelineRun completed `True/Completed` at `2026-12-03T06:42:05Z`, after
  starting at `2026-12-03T04:29:32Z` (2 h 12 min 33 s). Clone, model staging,
  Yocto build, and final artifact validation all succeeded. The final validator
  ran six tests; all passed. BitBake attempted 3,130 tasks; 3,126 were
  up-to-date and all succeeded. Four warnings were reported.
- Final OCI artifact validation: PASS for `anomalynet-v4`, `linux/amd64`; model
  SHA `72976726b9205f66f0e2c006b71c8b8312907faeda1962d714b0d7c02a0c2fbb`,
  manifest-file SHA
  `f5deb804a85f3a11eeb43cbb7b95ecdffbb44263ea837815cb04c0073826e7cb`, OCI
  index SHA-256
  `a340b51b54162624c29caf40c474b95f4fcb674531be33866c9be5f63ad0792d`, and
  image manifest digest
  `sha256:b748f6e3d3af45d96d6f94ed637cddd0c36f657ed2470d2484eaaeedb5832180`.
- Internal publication TaskRun: `anomalynet-v4-publish-retry02-20261203`.
  ImageStream tag:
  `anomalynet-v4-smoke:retry02-20261203` in the same dedicated namespace;
  published digest matched
  `sha256:b748f6e3d3af45d96d6f94ed637cddd0c36f657ed2470d2484eaaeedb5832180`.
  No external registry was used.
- Standalone smoke PipelineRun: `anomalynet-v4-qemu-smoke-retry02-20261203`;
  TaskRun: `anomalynet-v4-qemu-smoke-retry02-20261203-qemu-smoke`. Direct
  install, QEMU boot, `bootc status`, expected `/version` identity, `/healthz`,
  normal inference, and anomaly inference all passed. The booted kernel was
  `6.6.160-rt31-yocto-preempt-rt`. The helper removed its run-specific remote
  directory; no host NVMe device was touched.
- This does not complete R3: the required same-disk v3 → v4 → v3 sequence,
  rollback boot, and per-boot evidence were not run. The staged manifest hash
  still needs independent approval provenance. R1–R5 sign-off therefore
  remains pending; see
  `yocto-poc/docs/anomalynet-tekton-status-2026-12-03.md` for the detailed
  remaining work and fresh-cluster handoff.
- The long pole was the cold `linux-yocto` mirror fetch on the fresh cache PVC;
  the pack grew to about 2.9 GiB before the kernel fetch and image tasks
  completed. No additional retry was started.

## 2026-12-03 — AnomalyNet R1 build and R3 rollback smokes

The R1/R3 implementation was committed as
`fc4ed0865906a8fc747c7fb372390e6938922a0e` and pushed to
`origin/yocto-bootc-chunked-inference`. Twelve local regression tests passed.
The full standalone EC2 build also passed all 3,566 BitBake tasks and exported
a validated v4 hybrid OCI layout. The replacement OpenShift runs used the
dedicated `anomalynet-tekton-20261203-ooxacq` namespace.

- **R1:** `r1-archive-smoke-ooxacq-03` passed checkout, model staging, resolved
  BitBake checks, all 3,566 BitBake tasks, and the final artifact gate. One
  PVC-backed Pipeline workspace with task-level subpaths resolved the affinity
  scheduling failure. The validated v4 OCI manifest was
  `sha256:e5c4b1ba38866605a5d659744ba1df83fc9b801cb214afbf3c15ec4d8ec6550b`.
  Publication and direct QEMU smoke were skipped. Local evidence is in
  `artifacts/anomalynet-r1-tekton-ooxacq-03/`.
- **R3:** `r3-archive-smoke-ooxacq-02` passed v3 → retained v4 → original v3 on
  one QCOW2. Its v4 OCI manifest was
  `sha256:50b54c877c94bd791f05836600f159c0da77b63b6589d2dd8407ffa428e5a6c4`.
  All three boots passed deployment identity, both on-disk hashes, PREEMPT_RT,
  health, version, and normal/anomaly inference. The switch returned `1` after
  staging v4; rollback returned `0`. The EC2 resources and cluster SSH Secret
  were cleaned up. Local evidence is in `artifacts/anomalynet-r3-tekton-ooxacq-02/`.

The smoke runs used an archive-derived v4 manifest-file hash and different v4
OCI digests. R1 and R3 sign-off requires an independently approved v4 manifest
hash and a three-boot run against the exact output of the approved build.
The image remains combined; the runtime/weights split is deferred. See the
[detailed status](anomalynet-tekton-status-2026-12-03.md) for the remaining work.
