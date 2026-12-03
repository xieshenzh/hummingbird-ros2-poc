#!/usr/bin/env python3
"""Stage, activate and roll back immutable AnomalyNet model releases."""

import argparse
from contextlib import contextmanager
import fcntl
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import time
import urllib.request


spec = importlib.util.spec_from_file_location('model_oci', Path(__file__).resolve().with_name('model-oci.py'))
oci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oci)
ROOT = Path('/var/lib/edge-inference')
UNIT = 'edge-inference.service'
RECOVERY_UNIT = 'edge-model-recover.service'
BOOT_RUNTIME = Path('/run/edge-inference-runtime')


def load_state():
    try:
        state = json.loads((ROOT / 'selection.json').read_bytes())
    except FileNotFoundError:
        return {'active': None, 'previous': None, 'pending': None}
    for field in ('active', 'previous', 'pending'):
        if state[field] is not None and not oci.DIGEST.fullmatch(state[field]):
            raise ValueError('invalid stored model digest')
    return state


def sync_directory(path):
    fd = os.open(path, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_file(path, data):
    with path.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o644)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def replace_file(destination, data):
    with tempfile.TemporaryDirectory(prefix='.write-', dir=destination.parent) as temporary:
        path = Path(temporary) / destination.name
        write_file(path, data)
        path.replace(destination)
        sync_directory(destination.parent)


def save_state(state):
    replace_file(ROOT / 'selection.json', oci.encode(state))


@contextmanager
def locked():
    ROOT.mkdir(mode=0o755, exist_ok=True)
    with (ROOT / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def runtime_status():
    status = subprocess.check_output(['bootc', 'status', '--json'], timeout=30)
    return json.loads(status)['status']['booted']


def expected(pairing):
    return (pairing['release'], pairing['model_sha256'], pairing['model_manifest_sha256'])


def installed(identity, runtime):
    if not identity or not oci.DIGEST.fullmatch(identity):
        raise ValueError('no provisioned model')
    path = ROOT / 'releases' / identity[7:]
    if not oci.DIGEST.fullmatch(runtime):
        raise ValueError('invalid booted runtime digest')
    pairing = oci.load_pairing(path / 'pairings' / (runtime[7:] + '.json'))
    if pairing['model_digest'] != identity or pairing['runtime_digest'] != runtime:
        raise ValueError('installed model does not match the requested pairing')
    oci.validate_payload({name: (path / name).read_bytes() for name in oci.FILES}, *expected(pairing))
    return path, pairing


def stage(pairing, repository, authfile, test_registry):
    identity = pairing['model_digest']
    releases = ROOT / 'releases'
    releases.mkdir(exist_ok=True)
    destination = releases / identity[7:]
    pairing_name = pairing['runtime_digest'][7:] + '.json'
    if destination.exists():
        files = {name: (destination / name).read_bytes() for name in oci.FILES}
        oci.validate_payload(files, *expected(pairing))
        record = destination / 'pairings' / pairing_name
        data = oci.encode(pairing)
        if not record.is_file() or record.read_bytes() != data:
            replace_file(record, data)
        return
    if not re.fullmatch(r'[A-Za-z0-9.:-]+/[a-z0-9][a-z0-9._/-]*', repository):
        raise ValueError('expected registry/repository without tag or digest')
    if test_registry and (authfile or not re.fullmatch(r'10\.0\.2\.2:[0-9]+/.+', repository)):
        raise ValueError('insecure transfer is only allowed for the unauthenticated QEMU test registry')
    with tempfile.TemporaryDirectory(prefix='.staging-', dir=releases) as temporary:
        work = Path(temporary)
        layout = work / 'oci'
        command = ['skopeo', 'copy', '--preserve-digests']
        if test_registry:
            command.append('--src-tls-verify=false')
        if authfile:
            command.extend(['--src-authfile', str(authfile)])
        command.extend([f'docker://{repository}@{identity}', f'oci:{layout}:model'])
        subprocess.run(command, check=True, timeout=180, stdout=subprocess.DEVNULL)
        _, files = oci.inspect(layout, *expected(pairing), expected_digest=identity)
        payload = work / 'release'
        payload.mkdir(mode=0o755)
        for name, data in files.items():
            write_file(payload / name, data)
        (payload / 'pairings').mkdir()
        write_file(payload / 'pairings' / pairing_name, oci.encode(pairing))
        sync_directory(payload / 'pairings')
        sync_directory(payload)
        payload.rename(destination)
        sync_directory(releases)
        sync_directory(ROOT)


def request(path, samples=None):
    payload = None if samples is None else oci.encode({'samples': samples})
    req = urllib.request.Request('http://127.0.0.1:8080' + path, data=payload,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=2) as response:
        return json.load(response)


def probe(pairing, timeout=30):
    deadline = time.monotonic() + timeout
    while True:
        try:
            version = request('/version')
            release, model_sha, _ = expected(pairing)
            if (version.get('version'), version.get('sha256'), version.get('format')) != (
                release, model_sha, oci.FORMAT
            ) or request('/ready').get('ready') is not True or request('/healthz').get('ok') is not True:
                raise ValueError('inference service reports an unexpected release or is not ready')
            break
        except (ValueError, OSError) as error:
            if time.monotonic() >= deadline:
                raise RuntimeError('inference service did not load the selected model') from error
            time.sleep(0.5)
    result = {'version': version, 'ready': True, 'healthy': True}
    for classification, samples in (('normal', [50] * 32), ('anomaly', [50] * 16 + [110] * 16)):
        prediction = request('/infer', samples)
        if (prediction['classification'] != classification or not 0 <= prediction['probability'] <= 1
            or len(prediction['logits']) != 2 or not all(map(math.isfinite, prediction['logits']))):
            raise ValueError(f'{classification} inference check failed')
        result[classification] = prediction
    return result


def systemctl(action):
    subprocess.run(['systemctl', action, UNIT], check=True, timeout=60)


def recover(state, runtime):
    # A pending candidate was never committed. Choose only a verified pairing.
    for identity in (state['active'], state['previous']):
        try:
            installed(identity, runtime)
        except (FileNotFoundError, ValueError, TypeError, KeyError):
            continue
        result = {'active': identity, 'previous': next(
            (other for other in (state['active'], state['previous']) if other != identity), None),
            'pending': None}
        break
    else:
        result = dict(state, pending=None)
    # Keep known digests through an incompatible OS boot so a subsequent OS
    # rollback can restore a matching model. ExecCondition rejects them here.
    if result != state:
        save_state(result)
    return result


def activate(state, identity, runtime):
    _, pairing = installed(identity, runtime)
    previous = state['active']
    if previous == identity:
        try:
            return probe(pairing, timeout=0)
        except (KeyError, ValueError, OSError, RuntimeError):
            systemctl('restart')
            return probe(pairing)
    save_state(dict(state, pending=identity))
    try:
        systemctl('restart')
        result = probe(pairing)
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        save_state(state)
        try:
            _, old = installed(previous, runtime)
        except (FileNotFoundError, ValueError, TypeError, KeyError):
            systemctl('stop')
        else:
            systemctl('restart')
            probe(old)
        raise
    save_state({'active': identity, 'previous': previous, 'pending': None})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    update = commands.add_parser('activate')
    update.add_argument('pairing', type=Path)
    update.add_argument('repository')
    update.add_argument('--authfile', type=Path)
    update.add_argument('--test-registry', action='store_true')
    for name in ('rollback', 'recover', 'condition', 'serve', 'status'):
        commands.add_parser(name)
    args = parser.parse_args()
    try:
        if args.command in ('condition', 'serve'):
            state = load_state()
            identity = state['pending'] or state['active']
            path, _ = installed(identity, BOOT_RUNTIME.read_text().strip())
            if args.command == 'serve':
                os.environ['EDGE_MODEL_PATH'] = str(path / 'model.json')
                os.execv('/usr/bin/edge-inference', ['/usr/bin/edge-inference'])
            return
        if args.command != 'recover':
            subprocess.run(['systemctl', 'start', RECOVERY_UNIT], check=True, timeout=60)
        with locked():
            booted = runtime_status()
            runtime = booted['image']['imageDigest']
            state = load_state()
            if args.command == 'recover':
                recover(state, runtime)
                replace_file(BOOT_RUNTIME, runtime.encode())
                return
            if args.command == 'status':
                path, pairing = installed(state['active'], runtime)
                result = probe(pairing)
                result.update(pairing=pairing, booted=booted,
                              boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                              kernel=subprocess.check_output(['uname', '-v'], text=True).strip(),
                              on_disk={name: oci.digest((path / name).read_bytes())[7:] for name in oci.FILES})
            else:
                # Do not disturb the running selection when candidate verification fails.
                if args.command == 'activate':
                    pairing = oci.load_pairing(args.pairing)
                    if pairing['runtime_digest'] != runtime:
                        raise ValueError('pairing is not approved for this runtime OCI digest')
                    stage(pairing, args.repository, args.authfile, args.test_registry)
                if state['pending']:
                    state = recover(state, runtime)
                identity = pairing['model_digest'] if args.command == 'activate' else state['previous']
                result = activate(state, identity, runtime)
            print(json.dumps(result, sort_keys=True))
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, EOFError, OverflowError,
            tarfile.TarError, subprocess.SubprocessError) as error:
        if args.command == 'condition':
            parser.exit(1, f'{error}\n')
        parser.error(str(error))


if __name__ == '__main__':
    main()
