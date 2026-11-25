"""Resolve the original client's table file tokens and AES keys from its `libgame.so`.

Moved here from `source/exvius/decode_client_data.py` so the on-device server can read the same
manifest from the installed client (the distributed `libgame.so` is byte-identical to the original,
`finalize_distribution.py` asserts it). The decoder imports these names back, unchanged.

The filename/key triplets come from the pinned original client, following the archived
BraveHaxvius data extractor.
"""
from __future__ import annotations

import re
import struct

TRIPLET = re.compile(rb'(F_[A-Z0-9_]+)\x00([A-Za-z0-9]{8})\x00([A-Za-z0-9]{8})\x00')

# These two generic text lists have no individual literal-returning getter. Their archived
# BraveHaxvius mapping is corroborated by the exact table name and adjacent filename/key bytes.
GENERIC_TEXT_TABLES = (
    ('F_TEXT_ANALYTICS_ITEMS', '8e6PGb3p', '7nyO4pC9'),
    ('F_TEXT_TEXT_EN', '0ThfQQWd', 's9E34w78'),
)


def getter_manifest(native):
    """Resolve the client's literal-returning ARM64 getters, without executing them.

    This is the archived GetDataKeys method adapted to the pinned ARM64 client.
    Only the observed ADRP x0 / ADD x0 / RET form is accepted.
    """
    section_offset = struct.unpack_from('<Q', native, 40)[0]
    section_size, section_count = struct.unpack_from('<HH', native, 58)
    sections = [struct.unpack_from('<IIQQQQIIQQ', native, section_offset + i * section_size)
                for i in range(section_count)]

    def file_offset(address):
        for section in sections:
            if section[3] <= address < section[3] + section[5] and section[1] != 8:
                return section[4] + address - section[3]
        raise ValueError('Unmapped client address.')

    def string_getter(address):
        pos = file_offset(address)
        adrp, add, ret = struct.unpack_from('<III', native, pos)
        if adrp & 0x9f00001f != 0x90000000 or add & 0xffc003ff != 0x91000000 or ret != 0xd65f03c0:
            raise ValueError('Not a literal-returning ARM64 getter.')
        immediate = ((adrp >> 5) & 0x7ffff) << 2 | (adrp >> 29) & 3
        if immediate & (1 << 20):
            immediate -= 1 << 21
        target = (address & ~0xfff) + (immediate << 12) + ((add >> 10) & 0xfff)
        pos = file_offset(target)
        end = native.index(0, pos, pos + 200)
        return native[pos:end].decode('ascii')

    groups = {}
    for section in sections:
        if section[1] != 11:
            continue
        strings = sections[section[6]]
        pool = native[strings[4]:strings[4] + strings[5]]
        for pos in range(section[4], section[4] + section[5], section[9]):
            name_offset, info, other, index, address, size = struct.unpack_from('<IBBHQQ', native, pos)
            name = pool[name_offset:pool.index(0, name_offset)].decode('ascii')
            match = re.fullmatch(r'(_ZN.+)(10getMstName|14getMstFileName|13getMstFileKey)Ev', name)
            if not match or not index:
                continue
            try:
                value = string_getter(address)
            except (ValueError, UnicodeError):
                continue
            groups.setdefault(match[1], {})[match[2]] = value
    result = {}
    for group in groups.values():
        if len(group) != 3:
            continue
        name, token, key = (group[n] for n in ('10getMstName', '14getMstFileName', '13getMstFileKey'))
        if re.fullmatch(r'F_[A-Z0-9_]+', name) and all(re.fullmatch(r'[A-Za-z0-9]{8}', v) for v in (token, key)):
            result[token] = {'table': name, 'token': token, 'key': key}
    return result


def native_manifest(native):
    """{token: {table, token, key}} from a `libgame.so` image, literal triplets plus getters."""
    by_token = {}
    for match in TRIPLET.finditer(native):
        name, token, key = (v.decode('ascii') for v in match.groups())
        value = {'table': name, 'token': token, 'key': key}
        if token in by_token and by_token[token] != value:
            raise ValueError('Conflicting client manifest token: ' + token)
        by_token[token] = value
    for token, value in getter_manifest(native).items():
        if token in by_token and by_token[token] != value:
            raise ValueError('Getter and literal triplet disagree for ' + token)
        by_token[token] = value
    for name, token, key in GENERIC_TEXT_TABLES:
        if name.encode() + b'\0' not in native or (token + '\0' + key + '\0').encode() not in native:
            raise ValueError('Generic text mapping is not corroborated by this client.')
        by_token[token] = {'table': name, 'token': token, 'key': key}
    return by_token
