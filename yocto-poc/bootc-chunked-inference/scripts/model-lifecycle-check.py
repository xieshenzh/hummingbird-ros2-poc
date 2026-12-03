#!/usr/bin/env python3
"""Verify v3 -> v4 -> v3 on one running split AnomalyNet bootc guest."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess


SCRIPTS = Path(__file__).resolve().parent


def verify(args):
    harness = load_script('same-disk-rollback-check.py')
    model = load_script('model-oci.py')
    runtime = load_script('validate-runtime-oci.py')
    work = args.work_dir.resolve()
    if (work.parent.parent != Path('/var/tmp').resolve() or work.name != 'work'
        or not re.fullmatch(r'anomalynet-qemu-[a-z0-9.-]+', work.parent.name)):
        raise ValueError('work-dir must be a run-specific /var/tmp/anomalynet-qemu-*/work directory')
    runtime_report = runtime.validate(args.runtime_layout)
    runtime_digest = runtime_report['oci_manifest_digest']
    alternate = None
    if args.alternate_runtime_layout:
        alternate = runtime.validate(args.alternate_runtime_layout)
        if alternate['oci_manifest_digest'] == runtime_digest:
            raise ValueError('OS compatibility test requires a distinct runtime digest')
    pairings = {}
    for version in ('v3', 'v4'):
        pairing = model.load_pairing(getattr(args, f'{version}_pairing'))
        if pairing['runtime_digest'] != runtime_digest or pairing['release'] != f'anomalynet-{version}':
            raise ValueError(f'{version} pairing does not name this runtime and expected release')
        model.inspect(getattr(args, f'{version}_layout'), pairing['release'], pairing['model_sha256'],
                      pairing['model_manifest_sha256'], expected_digest=pairing['model_digest'])
        pairings[version] = pairing

    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    evidence = work / 'evidence'
    evidence.mkdir(mode=0o700)
    disk = work / 'edge-device.qcow2'
    key = work / 'ssh_key'
    summary = {'runtime': runtime_report, 'pairings': pairings, 'observations': [], 'disk': str(disk)}
    registry = None
    vm = None
    try:
        name = 'anomalynet-split-' + hashlib.sha256(work.parent.name.encode()).hexdigest()[:16]
        registry_port, registry = harness.start_registry(name, args.registry_image)
        source = harness.push_layout(args.runtime_layout, 'runtime', runtime_digest, registry_port,
                                     work / 'runtime.digest')
        repository = source.split('@', 1)[0]
        for version, pairing in pairings.items():
            harness.push_layout(getattr(args, f'{version}_layout'), version, pairing['model_digest'],
                                registry_port, work / (version + '.digest'))
        with (evidence / 'install.log').open('wb') as log:
            subprocess.run(['timeout', '--kill-after=30s', '2400s', 'bash',
                            str(SCRIPTS / 'fedora-direct-qemu-install-verify.sh'), str(work),
                            str(args.runtime_layout), 'anomalynet-runtime', '', '', 'runtime-install-only',
                            source], stdout=log, stderr=subprocess.STDOUT, check=True)
        disk_stat = disk.stat()
        identity = (disk_stat.st_dev, disk_stat.st_ino)
        assets = (work / 'vmlinuz', work / 'initramfs.img', (work / 'kargs').read_text().strip())
        def boot(name):
            nonlocal vm, port
            process, port, _ = harness.boot_vm(evidence, disk, *assets, name)
            vm = (process, port)
            harness.wait_for_ssh(key, process, port)

        def shutdown():
            nonlocal vm
            clean = harness.stop_vm(key, *vm)
            vm = None
            if not clean:
                raise RuntimeError('guest did not shut down cleanly')

        port = None
        boot('model-lifecycle')

        def guest(command, *, check=True):
            return harness.guest_script(key, port, command + '\n', check=check, timeout=300)

        def guest_value(command):
            # The shared SSH helper merges diagnostic stderr into stdout.
            return guest(command).stdout.strip().splitlines()[-1]

        guest('set -eu\nsystemctl start edge-model-recover.service\n'
              '! systemctl is-active --quiet edge-inference.service')
        summary['unprovisioned'] = True
        boot_id = guest_value('cat /proc/sys/kernel/random/boot_id')

        def activate(pairing, *, check=True):
            data = shlex.quote(json.dumps(pairing))
            return guest(f'set -eu\nprintf %s {data} > /run/model-pairing.json\n'
                         f'edge-model activate /run/model-pairing.json {repository} --test-registry',
                         check=check)

        def capture(phase, version, *, recovery=False):
            row = json.loads(guest_value('edge-model status'))
            if row['pairing'] != pairings[version] or row['booted']['image']['imageDigest'] != runtime_digest:
                raise RuntimeError('unexpected runtime or model pairing')
            if (row['boot_id'] != boot_id) != recovery:
                raise RuntimeError(f"{phase}: unexpected boot ID {row['boot_id']!r}, baseline {boot_id!r}")
            if 'PREEMPT_RT' not in row['kernel']:
                raise RuntimeError(f"{phase}: kernel is not PREEMPT_RT: {row['kernel']}")
            current = disk.stat()
            if (current.st_dev, current.st_ino) != identity:
                raise RuntimeError('the guest disk was replaced')
            if summary['observations'] and row['booted']['ostree'] != summary['observations'][0]['booted']['ostree']:
                raise RuntimeError('OSTree deployment changed during model update')
            summary.setdefault('recovery' if recovery else 'observations', []).append(dict(row, phase=phase))
            return row['boot_id']

        activate(pairings['v3'])
        capture('initial', 'v3')
        service_pid = 'systemctl show -p MainPID --value edge-inference.service'
        initial_pid = int(guest_value(service_pid))
        activate(pairings['v3'])
        if int(guest_value(service_pid)) != initial_pid:
            raise RuntimeError('reapplying the active model restarted inference')
        invalid = {'bad-hash': (dict(pairings['v4'], model_sha256=pairings['v3']['model_sha256']),
                                'SHA-256 mismatch'),
                   'wrong-runtime': (dict(pairings['v4'], runtime_digest='sha256:' + '0' * 64),
                                     'not approved for this runtime OCI digest')}
        for scenario, (pairing, expected_error) in invalid.items():
            rejected = activate(pairing, check=False)
            (evidence / (scenario + '.log')).write_text(rejected.stdout)
            if not rejected.returncode or expected_error not in rejected.stdout:
                raise RuntimeError(f'{scenario} did not fail at the expected gate')
        if int(guest_value(service_pid)) != initial_pid:
            raise RuntimeError('rejecting a candidate restarted inference')
        capture('after-rejection', 'v3')
        activate(pairings['v4'])
        capture('updated', 'v4')
        subprocess.run(['podman', 'rm', '--force', '--volumes', registry], check=True)
        registry = None
        summary['registry_removed_before_rollback'] = True
        guest('edge-model rollback')
        capture('offline-rollback', 'v3')
        if args.verify_recovery:
            # v4 is already staged. Interrupt the normal activation path at
            # its selection writes without adding a fault hook to the guest CLI.
            for phase in ('before-selection', 'after-selection'):
                data = shlex.quote(json.dumps(pairings['v4']))
                interrupted = guest(f'''set -eu
printf %s {data} > /run/model-pairing.json
python3 - {phase} {repository} <<'PY'
import importlib.util
import json
import os
import signal
import sys

spec = importlib.util.spec_from_file_location('manager', '/usr/libexec/edge-model/edge-model.py')
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)
phase, repository = sys.argv[1:]
save_state = manager.save_state
v3, v4 = {pairings['v3']['model_digest']!r}, {pairings['v4']['model_digest']!r}

def stop_at_selection(next_state):
    first_write = next_state['active'] == v3 and next_state['pending'] == v4
    commit = next_state['active'] == v4 and next_state['pending'] is None
    if (phase == 'before-selection' and first_write) or (phase == 'after-selection' and commit):
        state = manager.load_state()
        expected_pending = None if first_write else v4
        if state['active'] != v3 or state['pending'] != expected_pending:
            raise RuntimeError('unexpected persisted selection at interruption')
        _, pairing = manager.installed(expected_pending or v3, manager.runtime_status()['image']['imageDigest'])
        print(json.dumps(dict(phase=phase, selection=state, inference=manager.probe(pairing))), flush=True)
        os.kill(os.getpid(), signal.SIGKILL)
    save_state(next_state)

manager.save_state = stop_at_selection
sys.argv = ['edge-model', 'activate', '/run/model-pairing.json', repository, '--test-registry']
manager.main()
PY
''', check=False)
                (evidence / f'interrupt-{phase}.log').write_text(interrupted.stdout)
                if interrupted.returncode != 137 or f'"phase": "{phase}"' not in interrupted.stdout:
                    raise RuntimeError(f'activation was not interrupted at {phase}')
                shutdown()
                boot(f'recovery-{phase}')
                boot_id = capture(phase, 'v3', recovery=True)
                state = json.loads(guest_value('cat /var/lib/edge-inference/selection.json'))
                if state['pending'] is not None:
                    raise RuntimeError(f'{phase}: recovery did not clear the pending selection')
        if alternate:
            # This is an OS lifecycle test, separate from the continuously
            # running, registry-offline model rollback above.
            registry_port, registry = harness.start_registry(name + '-os', args.registry_image)
            alternate_digest = alternate['oci_manifest_digest']
            target = harness.push_layout(args.alternate_runtime_layout, 'alternate-runtime',
                                         alternate_digest, registry_port, work / 'alternate-runtime.digest')
            initial = summary['observations'][0]['booted']['ostree']
            boot_id = guest_value('cat /proc/sys/kernel/random/boot_id')
            guest(f'''set -eu
mkdir -p /etc/containers /var/tmp /var/lib/containers/storage /var/lib/containers/cache /run/containers
printf '%s\\n' '[[registry]]' 'location = "10.0.2.2:{registry_port}"' 'insecure = true' > /etc/containers/registries.conf
''')
            switch = harness.lifecycle_command(key, port, 'bootc switch ' + shlex.quote(target),
                                               evidence / 'runtime-switch.log')
            pending = harness.next_deployment(switch, runtime_digest, alternate_digest)
            shutdown()

            def deployment_assets(deployment, phase):
                exported = harness.export_boot_assets(work, disk, deployment, phase)
                return exported['kernel'], exported['initrd'], exported['kargs']

            assets = deployment_assets(pending, 'runtime-switched')
            boot('runtime-switched')
            guest('set -eu\nsystemctl start edge-model-recover.service\n'
                  '! systemctl is-active --quiet edge-inference.service')
            state = json.loads(guest_value('cat /var/lib/edge-inference/selection.json'))
            if state['active'] != pairings['v3']['model_digest'] or state['pending'] is not None:
                raise RuntimeError('incompatible runtime did not preserve the previously verified selection')
            rollback = harness.lifecycle_command(key, port, 'bootc rollback', evidence / 'runtime-rollback.log')
            restored = harness.next_deployment(rollback, alternate_digest, runtime_digest, rollback=True)
            if restored != initial or rollback['status']['status']['booted']['ostree'] != pending:
                raise RuntimeError('unexpected source or target OSTree deployment for the OS rollback')
            summary['os_compatibility'] = {'runtime': alternate, 'inference_ready': False,
                                           'switch': switch, 'rollback': rollback}
            shutdown()
            assets = deployment_assets(restored, 'runtime-restored')
            boot('runtime-restored')
            capture('runtime-restored', 'v3', recovery=True)
        shutdown()
        summary['result'] = 'passed'
    except Exception as error:
        summary.update(result='failed', error=str(error))
        raise
    finally:
        try:
            if vm:
                harness.stop_vm(key, *vm)
        finally:
            if registry:
                subprocess.run(['podman', 'rm', '--force', '--volumes', registry], check=False)
            if (work / 'installer.log').is_file():
                shutil.copyfile(work / 'installer.log', evidence / 'installer.serial.log')
            (evidence / 'results.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n')
    print(json.dumps(summary, sort_keys=True))


def load_script(name):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name.removesuffix('.py'), SCRIPTS / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('work-dir', 'runtime-layout', 'v3-layout', 'v4-layout', 'v3-pairing', 'v4-pairing'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--registry-image', required=True)
    parser.add_argument('--verify-recovery', action='store_true',
                        help='also interrupt activation and reboot the same disk at both selection checkpoints')
    parser.add_argument('--alternate-runtime-layout', type=Path,
                        help='also check an unpaired OS deployment and roll back to the original')
    verify(parser.parse_args())
