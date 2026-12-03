#!/usr/bin/env python3
"""Pack and validate the two-file AnomalyNet OCI image without BitBake."""

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import re
import tarfile
import tempfile


spec = importlib.util.spec_from_file_location(
    'combined_oci', Path(__file__).with_name('validate-oci-model.py'))
combined = importlib.util.module_from_spec(spec)
spec.loader.exec_module(combined)

FILES = ('model.json', 'model-manifest.json')
PLATFORM = 'linux/amd64'
FORMAT = 'json-anomalynet'
MEDIA = 'application/vnd.oci.image.'
LAYER_MEDIA = MEDIA + 'layer.v1.tar+gzip'
MANIFEST_MEDIA = MEDIA + 'manifest.v1+json'
CONFIG_MEDIA = MEDIA + 'config.v1+json'
LIMIT = 1024 * 1024
DIGEST = re.compile(r'sha256:[0-9a-f]{64}')
CLASSES = ['normal', 'anomaly']


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def digest(data):
    return 'sha256:' + hashlib.sha256(data).hexdigest()


def load_pairing(path):
    """Read a trusted, externally supplied release pairing (schema version 1)."""
    record = json.loads(path.read_bytes())
    if type(record['schema_version']) is not int or record['schema_version'] != 1 or record['format'] != FORMAT:
        raise ValueError('unsupported pairing schema or model format')
    for field in ('runtime_digest', 'model_digest'):
        if not DIGEST.fullmatch(record[field]):
            raise ValueError(f'invalid {field}')
    for field in ('model_sha256', 'model_manifest_sha256'):
        if not combined.SHA256_RE.fullmatch(record[field]):
            raise ValueError(f'invalid {field}')
    if not re.fullmatch(r'anomalynet-[A-Za-z0-9._-]+', record['release']):
        raise ValueError('invalid AnomalyNet release')
    return record


def vector(value, count):
    return isinstance(value, list) and len(value) == count and all(
        type(item) in (int, float) and math.isfinite(item) for item in value)


def validate_payload(files, release, model_sha, manifest_sha):
    if set(files) != set(FILES) or any(len(value) > LIMIT for value in files.values()):
        raise ValueError('expected two bounded AnomalyNet payload files')
    for name, expected in zip(FILES, (model_sha, manifest_sha)):
        if not combined.SHA256_RE.fullmatch(expected) or digest(files[name])[7:] != expected:
            raise ValueError(f'{name} SHA-256 mismatch')
    model, metadata = (json.loads(files[name]) for name in FILES)
    if (metadata['version'], metadata['format'], metadata['sha256']) != (release, FORMAT, model_sha):
        raise ValueError('model manifest does not match release, format, or model hash')
    if (metadata['window'], metadata['classes'], model['format'],
        model['window'], model['classes']) != (32, CLASSES, 'anomalynet-mlp', 32, CLASSES):
        raise ValueError('unsupported model shape or class ordering')
    if not vector([model['mean'], model['scale']], 2) or model['scale'] <= 0:
        raise ValueError('invalid model normalization')
    for layer, rows, columns in (('fc1', 24, 32), ('fc2', 2, 24)):
        weights = model[layer + '_weight']
        if (not isinstance(weights, list) or len(weights) != rows
            or not all(vector(row, columns) for row in weights)
            or not vector(model[layer + '_bias'], rows)):
            raise ValueError(f'invalid {layer} shape or parameter')


def inspect(layout, release, model_sha, manifest_sha, expected_digest=None):
    if json.loads((layout / 'oci-layout').read_bytes()) != {'imageLayoutVersion': '1.0.0'}:
        raise ValueError('unsupported OCI layout version')
    index = json.loads((layout / 'index.json').read_bytes())
    if index['schemaVersion'] != 2 or len(index['manifests']) != 1:
        raise ValueError('expected one OCI image manifest')
    descriptor = index['manifests'][0]
    if descriptor['mediaType'] != MANIFEST_MEDIA:
        raise ValueError('expected an OCI image manifest')
    if expected_digest is not None and expected_digest != descriptor['digest']:
        raise ValueError('model OCI manifest digest mismatch')
    _, manifest, _ = combined.select_manifest(layout, index, PLATFORM)
    config = json.loads(combined.read_blob(layout, manifest['config']))
    if (manifest['schemaVersion'] != 2 or manifest['mediaType'] != MANIFEST_MEDIA
        or manifest['config']['mediaType'] != CONFIG_MEDIA or config.get('config')
        or len(manifest['layers']) != 1):
        raise ValueError('expected a data-only model image with one layer')
    layer = manifest['layers'][0]
    if layer['mediaType'] != LAYER_MEDIA or not 0 < layer['size'] <= 2 * LIMIT:
        raise ValueError('unexpected model layer type or size')
    path = combined.verify_blob(layout, layer)
    with gzip.open(path, 'rb') as stream:
        raw = stream.read(3 * LIMIT + 1)
    if len(raw) > 3 * LIMIT or config['rootfs'] != {'type': 'layers', 'diff_ids': [digest(raw)]}:
        raise ValueError('invalid model layer size or diff ID')
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        for member in archive:
            if (member.name not in FILES or member.name in files or member.type != tarfile.REGTYPE
                or member.mode & 0o7111 or member.size > LIMIT):
                raise ValueError(f'unexpected model layer entry: {member.name!r}')
            files[member.name] = archive.extractfile(member).read()
    validate_payload(files, release, model_sha, manifest_sha)
    return descriptor['digest'], files


def pack(source, output, release, model_sha, manifest_sha, *, expected_digest=None):
    files = {}
    for name in FILES:
        path = source / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
            raise ValueError(f'expected a bounded regular file: {path}')
        files[name] = path.read_bytes()
    validate_payload(files, release, model_sha, manifest_sha)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    layer = io.BytesIO()
    with tarfile.open(fileobj=layer, mode='w', format=tarfile.USTAR_FORMAT) as archive:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = 0o644
            archive.addfile(entry, io.BytesIO(data))
    raw = layer.getvalue()
    with tempfile.TemporaryDirectory(prefix='.model-', dir=output.parent) as temporary:
        layout = Path(temporary)
        blobs = layout / 'blobs' / 'sha256'
        blobs.mkdir(parents=True)

        def put(data, media_type):
            identity = digest(data)
            (blobs / identity[7:]).write_bytes(data)
            return {'digest': identity, 'size': len(data), 'mediaType': media_type}

        config = put(encode({'architecture': 'amd64', 'os': 'linux',
                             'rootfs': {'type': 'layers', 'diff_ids': [digest(raw)]}}),
                     CONFIG_MEDIA)
        # GzipFile fixes the OS byte as well as the timestamp across hosts.
        compressed = io.BytesIO()
        with gzip.GzipFile(fileobj=compressed, mode='wb', mtime=0) as stream:
            stream.write(raw)
        blob = put(compressed.getvalue(), LAYER_MEDIA)
        manifest = put(encode({'schemaVersion': 2, 'mediaType': MANIFEST_MEDIA,
                               'config': config, 'layers': [blob]}), MANIFEST_MEDIA)
        manifest['annotations'] = {'org.opencontainers.image.ref.name': release}
        (layout / 'index.json').write_bytes(encode({'schemaVersion': 2, 'manifests': [manifest]}))
        (layout / 'oci-layout').write_bytes(encode({'imageLayoutVersion': '1.0.0'}))
        identity, _ = inspect(layout, release, model_sha, manifest_sha, expected_digest=expected_digest)
        layout.rename(output)
    return identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command in ('pack', 'verify', 'extract-combined'):
        sub = commands.add_parser(command)
        sub.add_argument('input', type=Path)
        if command != 'verify':
            sub.add_argument('output', type=Path)
        else:
            sub.add_argument('--digest', required=True)
        sub.add_argument('release')
        sub.add_argument('model_sha256')
        sub.add_argument('manifest_sha256')
    args = parser.parse_args()
    expected = (args.release, args.model_sha256, args.manifest_sha256)
    try:
        if args.command == 'pack':
            identity = pack(args.input, args.output, *expected)
        elif args.command == 'verify':
            identity, _ = inspect(args.input, *expected, expected_digest=args.digest)
        else:
            index = json.loads((args.input / 'index.json').read_bytes())
            descriptor, manifest, _ = combined.select_manifest(args.input, index, PLATFORM)
            files = {}
            for layer in manifest['layers']:
                combined.apply_layer(files, combined.verify_blob(args.input, layer))
            payload = {name: files[combined.MODEL_DIR + '/' + name] for name in FILES}
            validate_payload(payload, *expected)
            args.output.mkdir()
            for name, data in payload.items():
                (args.output / name).write_bytes(data)
            identity = descriptor['digest']
    except (KeyError, OSError, ValueError, TypeError, OverflowError, EOFError, tarfile.TarError) as error:
        parser.error(str(error))
    print(json.dumps({'oci_manifest_digest': identity, 'release': args.release,
                      'format': FORMAT, 'model_sha256': args.model_sha256,
                      'model_manifest_sha256': args.manifest_sha256}, sort_keys=True))


if __name__ == '__main__':
    main()
