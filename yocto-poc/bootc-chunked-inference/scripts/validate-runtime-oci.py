#!/usr/bin/env python3
"""Check the split runtime OCI contract, including absence of model payloads."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile


spec = importlib.util.spec_from_file_location(
    'combined_oci', Path(__file__).with_name('validate-oci-model.py'))
oci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oci)


def validate(layout):
    index = (layout / 'index.json').read_bytes()
    descriptor, manifest, platform = oci.select_manifest(layout, json.loads(index), 'linux/amd64')
    config = json.loads(oci.read_blob(layout, manifest['config']))
    if config['config']['Labels'].get('containers.bootc') != '1':
        raise ValueError('expected a bootc runtime image')
    required = {'usr/bin/edge-inference', 'usr/bin/edge-model', 'usr/bin/skopeo',
                'usr/lib/systemd/system/edge-inference.service.d/split-model.conf'}
    seen = set()
    boot_assets = {}
    for layer in manifest['layers']:
        with tarfile.open(oci.verify_blob(layout, layer), mode='r:*') as archive:
            for member in archive:
                path = oci.normalized_path(member.name)
                if path.rsplit('/', 1)[-1] in ('model.json', 'model-manifest.json'):
                    raise ValueError(f'model data found in runtime layer: {path}')
                if path in required:
                    seen.add(path)
                if path.startswith('usr/lib/modules/') and member.isfile() and member.size:
                    directory, _, name = path.rpartition('/')
                    if name in ('vmlinuz', 'initramfs.img'):
                        boot_assets.setdefault(directory, set()).add(name)
    if required - seen:
        raise ValueError(f'missing runtime files: {sorted(required - seen)}')
    if {'vmlinuz', 'initramfs.img'} not in boot_assets.values():
        raise ValueError('missing matched kernel and initramfs in the runtime OCI')
    return {'oci_manifest_digest': descriptor['digest'], 'platform': platform,
            'oci_index_sha256': hashlib.sha256(index).hexdigest(), 'contains_model': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('layout', type=Path)
    try:
        print(json.dumps(validate(parser.parse_args().layout), sort_keys=True))
    except (KeyError, OSError, TypeError, ValueError, tarfile.TarError) as error:
        parser.error(str(error))
