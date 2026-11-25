"""Decode the original client's versioned master and localized-text files.

The filename/key triplets come from the pinned original client, following the
archived BraveHaxvius data extractor. CBC and ECB are accepted only when every
decoded record is valid JSON. No content, fields or rewards are fabricated.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import client_manifest as _client_manifest
from ffbe_crypto import aes_ecb_decrypt, cbc_decrypt, key16

APK_HASH = '955deacfbe4b3d0cd04e2947eb005e310915ba98132d71216626bfb3554ad246'
TRIPLET = _client_manifest.TRIPLET
getter_manifest = _client_manifest.getter_manifest


def client_manifest(apk):
    raw = Path(apk).read_bytes()
    if hashlib.sha256(raw).hexdigest() != APK_HASH:
        raise ValueError('Decoder requires the verified original Global v9.0.0 client.')
    with zipfile.ZipFile(apk) as z:
        native = z.read('lib/arm64-v8a/libgame.so')
    return _client_manifest.native_manifest(native)

def json_record(raw):
    # The wire and the master files can each carry two PKCS7 layers. Validate
    # their exact lengths rather than stripping arbitrary trailing control bytes.
    for _ in range(3):
        try:
            value = json.loads(raw.decode('utf-8'))
            if not isinstance(value, dict):
                raise ValueError('Expected an original JSON object record.')
            return value
        except (UnicodeDecodeError, json.JSONDecodeError):
            pad = raw[-1] if raw else 0
            if not 1 <= pad <= 16 or raw[-pad:] != bytes([pad]) * pad:
                raise ValueError('Record is neither JSON nor exactly PKCS7 padded.')
            raw = raw[:-pad]
    raise ValueError('Too many padding layers.')


def localized_records(raw):
    for _ in range(2):
        pad = raw[-1] if raw else 0
        if not 1 <= pad <= 16 or raw[-pad:] != bytes([pad]) * pad:
            break
        raw = raw[:-pad]
    records = []
    for line in raw.decode('utf-8').splitlines():
        if not line:
            continue
        parts = line.split('^')
        if len(parts) < 2 or not parts[0] or '\x00' in line:
            raise ValueError('Invalid original localized-text row.')
        records.append({'key': parts[0], 'v': parts[1:]})
    if not records:
        raise ValueError('Empty localized-text table.')
    return records


def decode(raw, key, localized=False):
    lines = [line for line in raw.decode('ascii').splitlines() if line.strip()]
    if not lines:
        raise ValueError('Empty source file.')
    valid = []
    for mode in ('cbc', 'ecb'):
        try:
            records = []
            for line in lines:
                plain = (cbc_decrypt(key16(key), line) if mode == 'cbc' else
                         aes_ecb_decrypt(key16(key), base64.b64decode(line, validate=True)))
                if localized:
                    records.extend(localized_records(plain))
                else:
                    records.append(json_record(plain))
            valid.append((mode, records))
        except (ValueError, UnicodeError):
            continue
    if len(valid) != 1:
        raise ValueError('Expected exactly one fully validated decoding mode.')
    return valid[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apk', required=True)
    ap.add_argument('--data', required=True)
    args = ap.parse_args()
    data = Path(args.data)
    manifest = client_manifest(args.apk)
    results = []
    for folder, output in [('client/files/mst', 'mst_decoded'),
                           ('client/files/localized_texts/en', 'text_decoded')]:
        for source in sorted((data / folder).glob('Ver*_*.dat')):
            token = source.stem.split('_', 1)[1]
            entry = manifest.get(token)
            if entry is None:
                raise ValueError('No verified client manifest entry for ' + source.name)
            raw = source.read_bytes()
            try:
                mode, records = decode(raw, entry['key'], localized=entry['table'].startswith('F_TEXT'))
            except ValueError as exc:
                raise ValueError(source.name + ': ' + str(exc)) from exc
            target = data / output / (entry['table'] + '.ndjson')
            target.parent.mkdir(exist_ok=True)
            encoded = ''.join(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n'
                              for row in records).encode('utf-8')
            if target.exists() and target.read_bytes() != encoded:
                raise FileExistsError('Decoded output differs from existing file: ' + str(target))
            target.write_bytes(encoded)
            results.append({'table': entry['table'], 'source': source.name,
                            'source_sha256': hashlib.sha256(raw).hexdigest(),
                            'mode': mode, 'records': len(records),
                            'output_sha256': hashlib.sha256(encoded).hexdigest()})
    if not results:
        raise ValueError('No versioned client files found. No data was decoded.')
    print(json.dumps({'client_manifest_entries': len(manifest), 'decoded': results}, indent=2))


if __name__ == '__main__':
    main()
