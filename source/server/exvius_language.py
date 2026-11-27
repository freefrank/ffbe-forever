"""exvius_language.py — FFBE-Forever in-game language option.

The Global client always reads the English paths (`localized_texts/en`, `en/sd`) and shows the
first text column. A language is therefore applied by putting that language into those English
files on the device, reversibly:

* **Text tables** (`localized_texts/en/Ver<N>_<token>.dat`): the matching retail table of the chosen
  language is downloaded from the public end-of-service CDN archive on archive.org, and merged into
  the table the device actually has, key by key. A row is translated only when the archive's own
  English for that key equals the device's English, so rows this project added or reworded stay
  English. Rows are written as `key^<text>^<text>` (every cell), the shape proven on devices by the
  ffbe-offline-localization guide (S0524, GPL-3.0), whose approach this follows.
* **Images with text** (`en/sd/...cpk`): an untouched retail English pack (same name and size as the
  archive's English copy) is replaced by the archive's pack for the language. Repaired or added
  packs are kept.
* **Story scripts** (`common_lang/sd/...cpk`): every `*_sg.txt` member already carries all eight
  Global languages (`id^EN^ZH^KO^FR^DE^ES^TH^ID`). The chosen column is copied into the first one, and
  the rewritten member is appended to the pack with its TOC entry repointed, again as in S0524. The
  original TOC bytes and length are journaled, so English is restored exactly.

Nothing is fetched from or uploaded to anywhere but archive.org. English originals are moved aside
(not copied) and moved back; prepared files are hard-linked into place where the filesystem allows.
The server's own text tables (`text_decoded`) are not changed: server logic matches English names.
The client loads text when it starts, so a change shows after the game is restarted.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import zlib

from ffbe_crypto import aes_ecb_decrypt, cbc_decrypt, cbc_encrypt, key16

try:
    from ffbe_crypto import aes_ecb_encrypt
except ImportError:   # an older ffbe_crypto (e.g. from an OTA patch set) has no ECB encrypt yet
    def aes_ecb_encrypt(key: bytes, data: bytes) -> bytes:
        try:
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            op = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
            return op.update(data) + op.finalize()
        except ImportError:
            from java import jclass
            cipher = jclass('javax.crypto.Cipher').getInstance('AES/ECB/NoPadding')
            cipher.init(1, jclass('javax.crypto.spec.SecretKeySpec')(key, 'AES'))
            return bytes(cipher.doFinal(data))

HERE = Path(__file__).resolve().parent
INDEX_FILE = HERE / 'content' / 'language_archive_index.json'

# `column` is the cell of a story `_sg.txt` row after its id (EN, ZH, KO, FR, DE, ES, TH, ID).
LANGUAGES = {
    'en': {'label': 'English'},
    'zh-Hant': {'label': '繁體中文', 'archive': 'zh', 'column': 1},
    'zh-Hans': {'label': '简体中文', 'archive': 'zh', 'column': 1, 'simplified': True},
    'ko': {'label': '한국어', 'archive': 'ko', 'column': 2},
    'fr': {'label': 'Français', 'archive': 'fr', 'column': 3},
    'de': {'label': 'Deutsch', 'archive': 'de', 'column': 4},
    'es': {'label': 'Español', 'archive': 'es', 'column': 5},
    'th': {'label': 'ภาษาไทย', 'archive': 'th', 'column': 6},
    'id': {'label': 'Bahasa Indonesia', 'archive': 'id', 'column': 7},
}
# `simplified`: the Traditional Chinese text, converted (OpenCC's Taiwan -> mainland chain, then mainland game terms).
OPENCC_DIR = HERE / 'content' / 'opencc'
# Story rows no retail pack translates for this language (scenes Global never ran, town talk in map packs):
# {story key: {member: {row id: [crc32 of the plain English, Traditional Chinese]}}}. Map rows the retail packs do
# translate are in it too, so the phone need not download the map art for them.
STORY_TABLE_FILE = HERE / 'content' / 'story_zh.json.gz'
STORY_TABLE_ARCHIVE = 'zh'   # the archive language the table is written in
STORY_TABLE_VERSION = 1      # with the table's size, kept in each pack's journal: an older table means patch again
# Rows of the game's text tables that get this project's text instead of the retail translation: {table token:
# {row key: {language: text}}}. The game's own Options can only list English (P_GS_ACTIVE_LANGUAGES, see
# docs/LANGUAGES.md), so the caption beside its language button ("Current Language") points to the app's setting.
# Simplified Chinese converts the Traditional text.
TEXT_OVERRIDES = {'0ThfQQWd': {'MENUSETTING_LANG_EXPL': {
    'zh-Hant': '請到系統設定切換', 'ko': 'System Settings에서 변경', 'fr': 'Changer dans System Settings',
    'de': 'In System Settings ändern', 'es': 'Cambiar en System Settings', 'th': 'เปลี่ยนใน System Settings',
    'id': 'Ubah di System Settings'}}}
TEXT_OVERRIDES_VERSION = 1   # kept in each prepared table that has overrides: a change merges the table again
TEXT_FILE = re.compile(r'^Ver(\d+)_([A-Za-z0-9]{8})\.dat$')
VERSIONED = re.compile(r'^Ver(\d+)_(.+)$')
KANA = re.compile('[ぁ-ゖァ-ヺ]')
USER_AGENT = 'FFBE-Forever-language/1'
DOWNLOAD_THREADS = 6   # archive.org serves each RAR member slowly; several at once fill the line


# ---------------------------------------------------------------- text tables ----------------------------------

def _strip_pads(raw: bytes) -> tuple[bytes, int]:
    layers = 0
    while layers < 2 and raw:
        pad = raw[-1]
        if not 1 <= pad <= 16 or raw[-pad:] != bytes([pad]) * pad:
            break
        raw = raw[:-pad]
        layers += 1
    return raw, layers


def _add_pads(body: bytes, layers: int) -> bytes:
    for _ in range(layers):
        pad = 16 - len(body) % 16
        body += bytes([pad]) * pad
    return body


def _valid_rows(text: str) -> bool:
    for line in text.splitlines():
        if line and not line.lstrip().startswith('{'):
            parts = line.split('^')
            if len(parts) < 2 or not parts[0] or '\x00' in line:
                return False
    return True


def decode_table(raw: bytes, key: str) -> tuple[str, list]:
    """(mode, [(line, layers, text)]) for a localized-text `.dat`; exactly one mode must validate."""
    k = key16(key)
    lines = [line for line in raw.decode('ascii').splitlines() if line.strip()]
    if not lines:
        raise ValueError('Empty localized-text table.')
    found = []
    for mode in ('cbc', 'ecb'):
        try:
            records = []
            for line in lines:
                plain = (cbc_decrypt(k, line) if mode == 'cbc'
                         else aes_ecb_decrypt(k, base64.b64decode(line, validate=True)))
                body, layers = _strip_pads(plain)
                text = body.decode('utf-8')
                if not _valid_rows(text):
                    raise ValueError('not a localized-text record')
                records.append((line, layers, text))
            found.append((mode, records))
        except (ValueError, UnicodeError, RuntimeError):
            continue
    if len(found) != 1:
        raise ValueError('Expected exactly one fully validated decoding mode.')
    return found[0]


def encode_line(mode: str, key: str, text: str, layers: int) -> str:
    k = key16(key)
    body = _add_pads(text.encode('utf-8'), layers)
    if mode == 'cbc':
        return cbc_encrypt(k, body)
    if len(body) % 16:
        body = _add_pads(body, 1)
    return base64.b64encode(aes_ecb_encrypt(k, body)).decode('ascii')


def _norm(text: str) -> str:
    return ' '.join(text.split())


def _json_row(line: str, seen: dict):
    """(row id, object) for a JSON-object row such as F_TEXT_BATTLE_SCRIPT, else None.

    The first field is not unique (one battle script id has several rows), so the id also counts
    its occurrence: `P_BATTLE_SCRIPT_INFO=1001#2` is the second row of script 1001.
    """
    if not line.lstrip().startswith('{'):
        return None
    try:
        value = json.loads(line)
    except ValueError:
        return None
    if not isinstance(value, dict) or not value:
        return None
    first = next(iter(value))
    base = f'{first}={value[first]}'
    seen[base] = seen.get(base, 0) + 1
    return base, f'{base}#{seen[base]}', value


def table_translations(raw: bytes, key: str) -> dict:
    """{text key: (archive English, translated text)} from a retail table of another language.

    JSON-object rows are keyed `('json', '<first field>=<value>#<n>', field)` for each `EN^LANG`
    field, and also `('json-en', '<first field>=<value>', field, English)` for rows whose position moved.
    """
    _, records = decode_table(raw, key)
    out = {}
    seen = {}
    for _, _, text in records:
        for line in text.splitlines():
            row = _json_row(line, seen)
            if row is not None:
                for field, value in row[2].items():
                    cells = value.split('^') if isinstance(value, str) else []
                    if len(cells) >= 2 and cells[1].strip():
                        out[('json', row[1], field)] = (cells[0], cells[1])
                        out.setdefault(('json-en', row[0], field, _norm(cells[0])), (cells[0], cells[1]))
                continue
            parts = line.split('^')
            if len(parts) >= 3 and parts[2].strip():
                out[parts[0]] = (parts[1], parts[2])
    return out


def _merge_json(body: str, translations: dict, stats: dict, seen: dict) -> str:
    row = _json_row(body, seen)
    if row is None:
        return body
    base_id, row_id, value = row
    changed = False
    for field, current in value.items():
        cells = current.split('^') if isinstance(current, str) else []
        if len(cells) < 2:
            continue
        stats['rows'] += 1
        found = translations.get(('json', row_id, field))
        if found is None or _norm(found[0]) != _norm(cells[0]):
            found = translations.get(('json-en', base_id, field, _norm(cells[0])), found)
        if found is None:
            stats['missing'] += 1
        elif _norm(found[0]) != _norm(cells[0]):
            stats['reworded'] += 1
        else:
            stats['translated'] += 1
            new = '^'.join([found[1]] * len(cells))
            if new != current:
                value[field], changed = new, True
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')) if changed else body


def merge_table(base: bytes, translations: dict, key: str) -> tuple[bytes, dict]:
    """Translate the device's table where the archive row has the same English; keep everything else."""
    mode, records = decode_table(base, key)
    stats = {'rows': 0, 'translated': 0, 'missing': 0, 'reworded': 0}
    lines_out = []
    seen = {}
    for line, layers, text in records:
        rows = []
        changed = False
        for row in text.splitlines(keepends=True):
            body = row.rstrip('\r\n')
            ending = row[len(body):]
            parts = body.split('^')
            if body.lstrip().startswith('{'):
                new = _merge_json(body, translations, stats, seen)
                if new != body:
                    body, changed = new, True
            elif len(parts) >= 2 and parts[0]:
                stats['rows'] += 1
                found = translations.get(parts[0])
                if found is None:
                    stats['missing'] += 1
                elif _norm(found[0]) != _norm(parts[1]):
                    stats['reworded'] += 1
                else:
                    stats['translated'] += 1
                    new = '^'.join([parts[0]] + [found[1]] * (len(parts) - 1))
                    if new != body:
                        body, changed = new, True
            rows.append(body + ending)
        lines_out.append(encode_line(mode, key, ''.join(rows), layers) if changed else line)
    newline = '\r\n' if b'\r\n' in base else '\n'
    out = newline.join(lines_out) + (newline if base.endswith((b'\n', b'\r')) else '')
    return out.encode('ascii'), stats


# ---------------------------------------------------------------- CPK story packs ------------------------------

_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 8, 7: 8, 8: 4, 9: 8, 10: 4, 11: 8}
_INTS = {0: '>B', 1: '>b', 2: '>H', 3: '>h', 4: '>I', 5: '>i', 6: '>Q', 7: '>q'}


def _xor_utf(data: bytes) -> bytes:
    mask, out = 0x655F, bytearray(len(data))
    for i, value in enumerate(data):
        out[i] = value ^ (mask & 0xFF)
        mask = (mask * 0x4115) & 0xFFFF
    return bytes(out)


class UtfTable:
    """A CRI `@UTF` table, enough to read rows and rewrite fixed-width integer fields in place."""

    def __init__(self, stored: bytes):
        self.encrypted = stored[:4] != b'@UTF'
        self.data = bytearray(_xor_utf(stored) if self.encrypted else stored)
        if self.data[:4] != b'@UTF':
            raise ValueError('Not a CRI @UTF table.')
        rows_off, self.strings, _, _ = struct.unpack('>IIII', self.data[8:24])
        columns, self.row_length, count = struct.unpack('>HHI', self.data[24:32])
        self.strings += 8
        self.columns, pos = [], 32
        for _ in range(columns):
            flag = self.data[pos]
            name = self._string(struct.unpack('>I', self.data[pos + 1:pos + 5])[0])
            pos += 5
            storage, kind = flag & 0xF0, flag & 0x0F
            constant = None
            if storage == 0x30:
                constant = pos
                pos += _SIZES[kind]
            self.columns.append((name, storage, kind, constant))
        self.rows = []
        for index in range(count):
            pos = 8 + rows_off + index * self.row_length
            row = {}
            for name, storage, kind, constant in self.columns:
                if storage == 0x50:
                    row[name] = (pos, kind)
                    pos += _SIZES[kind]
                elif storage == 0x30:
                    row[name] = (constant, kind)
            self.rows.append(row)

    def _string(self, offset: int) -> str:
        start = self.strings + offset
        return self.data[start:self.data.index(0, start)].decode('utf-8', 'replace')

    def get(self, row: dict, name: str):
        if name not in row:
            return None
        pos, kind = row[name]
        if kind == 10:
            return self._string(struct.unpack('>I', self.data[pos:pos + 4])[0])
        if kind in _INTS:
            return struct.unpack(_INTS[kind], self.data[pos:pos + _SIZES[kind]])[0]
        return None

    def set(self, row: dict, name: str, value: int):
        pos, kind = row[name]
        if kind not in _INTS:
            raise ValueError('Not an integer column: ' + name)
        self.data[pos:pos + _SIZES[kind]] = struct.pack(_INTS[kind], value)

    def stored(self) -> bytes:
        return _xor_utf(bytes(self.data)) if self.encrypted else bytes(self.data)


def crilayla_decompress(data: bytes) -> bytes:
    """Decompress a CRILAYLA block (plain data is returned unchanged)."""
    if data[:8] != b'CRILAYLA':
        return data
    size, compressed = struct.unpack('<II', data[8:16])
    out = bytearray(0x100 + size)
    out[:0x100] = data[16 + compressed:16 + compressed + 0x100]
    pos_in, pos_out = 16 + compressed - 1, 0x100 + size - 1
    pool = left = 0

    def bits(count):
        nonlocal pos_in, pool, left
        value = 0
        while count:
            if not left:
                pool, left = data[pos_in], 8
                pos_in -= 1
            take = min(count, left)
            value = (value << take) | ((pool >> (left - take)) & ((1 << take) - 1))
            left -= take
            count -= take
        return value

    while pos_out >= 0x100:
        if not bits(1):
            out[pos_out] = bits(8)
            pos_out -= 1
            continue
        back = bits(13) + 3
        length = 3
        for width in (2, 3, 5, 8):
            step = bits(width)
            length += step
            if step != (1 << width) - 1:
                break
        else:
            while True:
                step = bits(8)
                length += step
                if step != 255:
                    break
        for _ in range(length):
            out[pos_out] = out[pos_out + back]
            pos_out -= 1
    return bytes(out)


def _chunk(stream, offset: int, magic: bytes) -> tuple[int, bytes]:
    stream.seek(offset)
    head = stream.read(16)
    if head[:4] != magic:
        raise ValueError('Missing CPK chunk ' + magic.decode())
    size = struct.unpack('<Q', head[8:16])[0]
    return offset + 16, stream.read(size)


def read_cpk(stream):
    """(header row values, toc table, toc data offset, stored toc bytes, content base offset)."""
    _, stored = _chunk(stream, 0, b'CPK ')
    header = UtfTable(stored)
    row = header.rows[0]
    toc = header.get(row, 'TocOffset')
    if not toc:
        return None
    content = header.get(row, 'ContentOffset') or toc
    align = header.get(row, 'Align') or 1
    toc_pos, toc_stored = _chunk(stream, toc, b'TOC ')
    return {'align': align, 'table': UtfTable(toc_stored), 'toc_pos': toc_pos,
            'toc_stored': toc_stored, 'base': min(toc, content)}


def sg_members(info) -> list:
    table = info['table']
    return [row for row in table.rows if str(table.get(row, 'FileName') or '').endswith('_sg.txt')]


class Simplifier:
    """Traditional Chinese (Taiwan) -> Simplified Chinese with mainland phrases: OpenCC's tw2sp chain (phrases first,
    then single characters, each step once), then `terms`, the names and game words the mainland writes differently."""

    def __init__(self, folder=OPENCC_DIR, terms=None):
        self.steps = [self._step([folder / n for n in ('TWPhrasesRev.txt', 'TWVariantsRevPhrases.txt', 'TWVariantsRev.txt')]),
                      self._step([folder / n for n in ('TSPhrases.txt', 'TSCharacters.txt')])]
        if terms:
            self.steps.append(self._compile(dict(terms)))

    @staticmethod
    def _read(path):
        table = {}
        for line in path.read_text(encoding='utf-8').splitlines():
            key, _, value = line.partition('\t')
            if key and value and key not in table:
                table[key] = value.split(' ')[0]
        return table

    def _step(self, paths):
        table = {}
        for path in paths:
            for key, value in self._read(path).items():
                table.setdefault(key, value)
        return self._compile(table)

    @staticmethod
    def _compile(table):
        phrases = sorted((k for k in table if len(k) > 1), key=len, reverse=True)
        pattern = re.compile('(' + '|'.join(re.escape(k) for k in phrases) + ')') if phrases else None
        return pattern, table, str.maketrans({k: v for k, v in table.items() if len(k) == 1})

    def __call__(self, text):
        if not isinstance(text, str) or not text:
            return text
        for pattern, table, chars in self.steps:
            if pattern is None:
                text = text.translate(chars)
                continue
            parts = pattern.split(text)   # phrases at odd positions, converted whole; the rest char by char
            text = ''.join(table[part] if number % 2 else part.translate(chars) for number, part in enumerate(parts))
        return text


_CONVERTERS = {}


def converter(code: str):
    """The text conversion a language needs on top of its archive language, or None."""
    if not LANGUAGES.get(code, {}).get('simplified'):
        return None
    if code not in _CONVERTERS:
        _CONVERTERS[code] = Simplifier(terms=ui_text(code + '-terms'))
    return _CONVERTERS[code]


def text_overrides(code: str, token: str) -> dict:
    """{row key: text} from TEXT_OVERRIDES for `code` in the table `token`."""
    convert = converter(code)
    out = {}
    for key, texts in TEXT_OVERRIDES.get(token, {}).items():
        text = texts.get(code) or (texts.get('zh-Hant') if convert else None)   # zh-Hans: the converted zh-Hant
        if text:
            out[key] = convert(text) if convert else text
    return out


TAG = re.compile(r'<[^>]*>')


def _plain(text: str) -> str:
    """Dialogue without its game commands and line breaks: what two copies of a line must share."""
    return _norm(TAG.sub(' ', text))


def _usable(value: str, english: str) -> bool:
    return bool(value.strip()) and value != english and not KANA.search(value)


def sg_rows(data: bytes) -> dict:
    """{row id: [cells after the id]} of a `_sg.txt` member."""
    rows = {}
    for line in data.decode('utf-8', 'replace').splitlines():
        parts = line.split('^')
        if len(parts) >= 2 and parts[0]:
            rows[parts[0]] = parts[1:]
    return rows


def missing_rows(data: bytes, column: int) -> int:
    """How many dialogue rows (English with words in it) have no usable cell for `column`."""
    count = 0
    for cells in sg_rows(data).values():
        english = cells[0]
        value = cells[column] if len(cells) > column else ''
        if re.search('[A-Za-z]{2}', TAG.sub('', english)) and not _usable(value, english):
            count += 1
    return count


def plain_crc(text: str) -> str:
    return format(zlib.crc32(_plain(text).encode('utf-8')), '08x')


def localize_sg(data: bytes, column: int, convert=None, fallback=None, extra=None) -> bytes | None:
    """Copy the chosen language cell into the first (English) cell of every row that has one.

    `fallback` is {row id: cells} from the retail copy of the same member (the archive's pack): a row the device
    has only in English takes the retail translation when both copies have the same English, commands and line
    breaks aside. `extra` is {row id: [crc of the plain English, translation]} from the story table, used last."""
    text = data.decode('utf-8')
    out, changed = [], False
    for row in text.splitlines(keepends=True):
        body = row.rstrip('\r\n')
        parts = body.split('^')
        if len(parts) >= 2:
            value = parts[column + 1] if len(parts) > column + 1 else ''
            if not _usable(value, parts[1]) and fallback:
                retail = fallback.get(parts[0])
                if retail and len(retail) > column and _plain(retail[0]) == _plain(parts[1]) \
                        and _usable(retail[column], retail[0]):
                    value = retail[column]
            if not _usable(value, parts[1]) and extra:
                entry = extra.get(parts[0])
                if entry and entry[0] == plain_crc(parts[1]):
                    value = entry[1]
            if _usable(value, parts[1]):
                parts[1] = convert(value) if convert else value
                body, changed = '^'.join(parts), True
        out.append(body + row[len(row.rstrip('\r\n')):])
    return ''.join(out).encode('utf-8') if changed else None


def read_sg_members(stream, info=None) -> dict:
    """{member name: decompressed bytes} of a CPK's `_sg.txt` members."""
    info = info or read_cpk(stream)
    out = {}
    if info is None:
        return out
    for row in sg_members(info):
        stream.seek(info['base'] + info['table'].get(row, 'FileOffset'))
        out[str(info['table'].get(row, 'FileName'))] = crilayla_decompress(
            stream.read(info['table'].get(row, 'FileSize')))
    return out


def patch_cpk(path: Path, column: int, journal_path: Path, code: str, convert=None, fallback=None,
              extra=None, tag=None) -> bool:
    """Append localized `_sg.txt` members and repoint the TOC. Journals before touching the file."""
    with open(path, 'r+b') as stream:
        info = read_cpk(stream)
        if info is None:
            return False
        members = sg_members(info)
        if not members:
            return False
        table = info['table']
        size = os.fstat(stream.fileno()).st_size
        blob = bytearray()
        align = max(16, int(info['align']))
        for row in members:
            offset, length = table.get(row, 'FileOffset'), table.get(row, 'FileSize')
            stream.seek(info['base'] + offset)
            data = crilayla_decompress(stream.read(length))
            name = str(table.get(row, 'FileName'))
            new = localize_sg(data, column, convert, (fallback or {}).get(name), (extra or {}).get(name))
            if new is None:
                continue
            start = size + len(blob)
            pad = (-start) % align
            blob += b'\0' * pad
            table.set(row, 'FileOffset', size + len(blob) - info['base'])
            table.set(row, 'FileSize', len(new))
            table.set(row, 'ExtractSize', len(new))
            blob += new
        if not blob:
            return False
        new_toc = table.stored()
        if len(new_toc) != len(info['toc_stored']):
            raise ValueError('TOC size changed.')
        _write_json(journal_path, {
            'code': code, 'table': tag, 'size': size, 'toc_pos': info['toc_pos'],
            'toc': base64.b64encode(info['toc_stored']).decode('ascii'),
            'new_toc': hashlib.sha256(new_toc).hexdigest(), 'done': False})
        stream.seek(size)
        stream.write(blob)
        stream.flush()
        os.fsync(stream.fileno())
        stream.seek(info['toc_pos'])
        stream.write(new_toc)
        stream.flush()
        os.fsync(stream.fileno())
    st = path.stat()
    journal = _read_json(journal_path)
    journal.update(done=True, stat=[st.st_size, st.st_mtime_ns])
    _write_json(journal_path, journal)
    return True


def cpk_state(path: Path, journal: dict) -> str:
    """'patched', 'original' (TOC untouched) or 'foreign' (the pack was replaced since)."""
    original = base64.b64decode(journal['toc'])
    try:
        with open(path, 'rb') as stream:
            stream.seek(journal['toc_pos'])
            current = stream.read(len(original))
    except OSError:
        return 'foreign'
    if current == original:
        return 'original'
    return 'patched' if hashlib.sha256(current).hexdigest() == journal['new_toc'] else 'foreign'


def restore_cpk(path: Path, journal: dict) -> bool:
    """Put the original TOC back and cut the appended members. False if the file is not ours."""
    if not path.exists():
        return False
    original = base64.b64decode(journal['toc'])
    with open(path, 'r+b') as stream:
        stream.seek(journal['toc_pos'])
        current = stream.read(len(original))
        if current != original:
            if hashlib.sha256(current).hexdigest() != journal['new_toc']:
                return False
            stream.seek(journal['toc_pos'])
            stream.write(original)
        stream.truncate(journal['size'])
        stream.flush()
        os.fsync(stream.fileno())
    return True


# ---------------------------------------------------------------- helpers --------------------------------------

def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {} if default is None else default


def _write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    with open(temp, 'w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, separators=(',', ':'))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _stat(path: Path):
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


PROC_MAPS = '/proc/self/maps'


def _app_paths() -> tuple[list, list]:
    """(libgame.so candidates, APK files) of this app. Python runs inside the game's process, so its memory
    map names the installed APK and, once the game has loaded it, libgame.so. Java is only a fallback: the
    bridge's `context` field is not there in every release."""
    libraries, apks = [], []
    try:
        maps = Path(PROC_MAPS).read_text(encoding='utf-8', errors='replace')
    except OSError:
        maps = ''
    for line in maps.splitlines():
        parts = line.split(None, 5)
        path = parts[5].strip() if len(parts) == 6 else ''
        if path.endswith('/libgame.so'):
            libraries.append(Path(path))
        elif path.endswith('.apk') and path.startswith('/data/'):
            apks.append(Path(path))
    try:
        from java import jclass  # Chaquopy, on the device only
        app = jclass('android.app.ActivityThread').currentApplication()
        info = app.getApplicationInfo()
        libraries.append(Path(str(info.nativeLibraryDir)) / 'libgame.so')
        apks.append(Path(str(info.sourceDir)))
    except Exception:   # noqa: BLE001 - not on a device, or the API is hidden
        pass
    apks = list(dict.fromkeys(apks))
    for apk in apks:
        libraries += [apk.parent / 'lib' / 'arm64' / 'libgame.so', apk.parent / 'lib' / 'arm' / 'libgame.so']
    return list(dict.fromkeys(libraries)), apks


def _device_libgame() -> bytes:
    override = os.environ.get('FFBE_LIBGAME')
    if override:
        return Path(override).read_bytes()
    libraries, apks = _app_paths()
    for library in libraries:
        if library.is_file():
            return library.read_bytes()
    import zipfile
    for apk in apks:
        try:
            with zipfile.ZipFile(str(apk)) as archive:
                return archive.read('lib/arm64-v8a/libgame.so')
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
    raise FileNotFoundError('libgame.so was not found (looked in ' +
                            ', '.join(str(p) for p in libraries + apks) + ')')


def device_text_keys() -> dict[str, str]:
    from client_manifest import native_manifest
    return {token: row['key'] for token, row in native_manifest(_device_libgame()).items()
            if row['table'].startswith('F_TEXT')}


def _opener():
    """urllib with Android's system CA store on the device (Python there has no CA bundle of its own)."""
    try:
        from android_game import _android_ssl_context
        return urllib.request.build_opener(urllib.request.HTTPSHandler(context=_android_ssl_context()))
    except Exception:
        return urllib.request.build_opener()


def archive_fetch(index: dict, relative: str, target: Path, size: int | None = None):
    """Download one archive member to `target` (atomic), checking its listed size."""
    source = index['source']
    url = source['url'] + urllib.parse.quote(source['prefix'] + relative, safe='')
    temp = target.with_name(target.name + '.part')
    target.parent.mkdir(parents=True, exist_ok=True)
    error = None
    opener = _opener()
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
            with opener.open(request, timeout=120) as response, open(temp, 'wb') as stream:
                shutil.copyfileobj(response, stream, 1 << 20)
            if size is not None and temp.stat().st_size != size:
                raise OSError(f'size {temp.stat().st_size} != {size}')
            os.replace(temp, target)
            return
        except OSError as exc:
            error = exc
            time.sleep(2 * (attempt + 1))
    temp.unlink(missing_ok=True)
    raise OSError(f'download failed for {relative}: {error}')


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- the manager ----------------------------------

class LanguageManager:
    """Prepares, applies and reverts one language over the device's English files."""

    def __init__(self, native_root, work_root, keys=None, fetch=archive_fetch, index=None):
        self.native = Path(native_root)
        self.work = Path(work_root) / 'lang'
        self.state_file = self.work / 'state.json'
        self.backup = self.work / 'backup'
        self.cpk_journal = self.work / 'cpk'
        self._keys = keys
        self._fetch = fetch
        self._index = index
        self.lock = threading.RLock()
        self.thread = None
        self.cancel = False
        self.progress = {'phase': 'idle'}
        self.state = _read_json(self.state_file) or {}
        self.state.setdefault('active', None)
        self.state.setdefault('prepared', {})
        self.state.setdefault('applied', {})
        self.state.setdefault('stale', [])

    # -- data --------------------------------------------------------------
    def index(self) -> dict:
        if self._index is None:
            self._index = json.loads(INDEX_FILE.read_text(encoding='utf-8'))
        return self._index

    def keys(self) -> dict[str, str]:
        if self._keys is None:
            cached = self.work / 'text_keys.json'
            keys = _read_json(cached)
            if not keys:
                keys = device_text_keys()
                _write_json(cached, keys)
            self._keys = keys
        return self._keys

    def save(self):
        with self.lock:
            _write_json(self.state_file, self.state)

    def prepared_dir(self, code: str) -> Path:
        return self.work / code / 'files'

    def base_path(self, rel: str) -> Path:
        """The English original: aside in the backup while a language is applied."""
        return self.backup / rel if rel in self.state['applied'] else self.native / rel

    def _step(self, **values):
        if self.cancel:
            raise Cancelled()
        self.progress.update(values)

    def _fetch_many(self, jobs, phase, done_one=None, fetcher=None) -> set:
        """Download [(key, archive path, target, size)] DOWNLOAD_THREADS at a time; returns the keys that failed.
        `done_one(key)` runs here (not in a worker) after each success. Cancelling stops the remaining downloads."""
        failed = set()
        if not jobs:
            return failed
        from concurrent.futures import ThreadPoolExecutor, as_completed

        def fetch(job):
            if self.cancel:
                raise Cancelled()
            (fetcher or self._fetch)(self.index(), job[1], job[2], job[3])
            return job

        pool = ThreadPoolExecutor(DOWNLOAD_THREADS, thread_name_prefix='FFBE-Language-dl')
        try:
            futures = {pool.submit(fetch, job): job for job in jobs}
            for number, future in enumerate(as_completed(futures), 1):
                job = futures[future]
                self._step(phase=phase, done=number, total=len(jobs), item=job[1].rpartition('/')[2])
                try:
                    future.result()
                except Cancelled:
                    raise
                except OSError as exc:
                    print(f'language: {exc}', flush=True)
                    failed.add(job[0])
                    continue
                if done_one:
                    done_one(job[0])
        except Cancelled:
            pool.shutdown(wait=True, cancel_futures=True)
            raise
        pool.shutdown(wait=True)
        return failed

    # -- prepare -----------------------------------------------------------
    def prepare(self, code: str):
        spec = LANGUAGES[code]
        archive = spec['archive']
        index = self.index()
        prepared = self.state['prepared'].setdefault(code, {'files': {}, 'stats': {}})
        files = prepared['files']
        out = self.prepared_dir(code)
        stats = {'text_tables': 0, 'rows_translated': 0, 'rows_kept_missing': 0, 'rows_kept_reworded': 0,
                 'text_no_key': 0, 'text_errors': 0, 'images': 0, 'images_kept': 0, 'download_errors': 0}
        seen = set()

        text_dir = self.native / 'localized_texts' / 'en'
        tables = sorted(p.name for p in text_dir.glob('Ver*_*.dat') if TEXT_FILE.match(p.name)) \
            if text_dir.is_dir() else []
        backup_text = self.backup / 'localized_texts' / 'en'
        if backup_text.is_dir():
            tables = sorted(set(tables) | {p.name for p in backup_text.glob('Ver*_*.dat') if TEXT_FILE.match(p.name)})
        keys = self.keys() if tables else {}
        for name in tables:
            rel = 'localized_texts/en/' + name
            entry = files.get(rel)
            if TEXT_FILE.match(name)[2] in TEXT_OVERRIDES and entry \
                    and entry.get('overrides') != TEXT_OVERRIDES_VERSION:
                if rel in self.state['applied'] and self.state['applied'][rel]['code'] == code:
                    self._release(rel)   # merged with older overrides: back to English, merged again below
                files.pop(rel)
                (out / rel).unlink(missing_ok=True)
        downloads = {}
        for name in tables:
            rel = 'localized_texts/en/' + name
            token = TEXT_FILE.match(name)[2]
            source = index['text'][archive].get(token)
            if source is None or token not in keys or not self.base_path(rel).is_file():
                continue
            entry = files.get(rel)
            if rel in self.state['applied'] or (entry and entry['base'][:2] == _stat(self.base_path(rel))
                                                and (out / rel).is_file()):
                continue
            cache = self.work / 'cache' / archive / source[0]
            if not cache.is_file() or cache.stat().st_size != source[1]:
                downloads[token] = (token, f'localized_texts/{archive}/{source[0]}', cache, source[1])
        failed = self._fetch_many(list(downloads.values()), 'download')
        translations = {}
        for number, name in enumerate(tables, 1):
            self._step(phase='text', done=number, total=len(tables), item=name)
            rel = 'localized_texts/en/' + name
            token = TEXT_FILE.match(name)[2]
            source = index['text'][archive].get(token)
            base = self.base_path(rel)
            if source is None or not base.is_file():
                continue
            if token not in keys:
                stats['text_no_key'] += 1
                continue
            seen.add(rel)
            current = _stat(base)
            entry = files.get(rel)
            if rel in self.state['applied'] or (entry and entry['base'][:2] == current and (out / rel).is_file()):
                stats['text_tables'] += 1
                continue
            cache = self.work / 'cache' / archive / source[0]
            if token in failed:
                stats['download_errors'] += 1
                continue
            if not cache.is_file() or cache.stat().st_size != source[1]:
                try:
                    self._fetch(index, f'localized_texts/{archive}/{source[0]}', cache, source[1])
                except OSError as exc:
                    print(f'language: {exc}', flush=True)
                    stats['download_errors'] += 1
                    continue
            try:
                if token not in translations:
                    translations = {token: table_translations(cache.read_bytes(), keys[token])}
                    convert = converter(code)
                    if convert:
                        translations[token] = {k: (v[0], convert(v[1])) for k, v in translations[token].items()}
                    for key, text in text_overrides(code, token).items():
                        if key in translations[token]:
                            translations[token][key] = (translations[token][key][0], text)
                merged, table_stats = merge_table(base.read_bytes(), translations[token], keys[token])
            except (ValueError, UnicodeError, RuntimeError, OSError) as exc:
                print(f'language: text table {name} kept English ({exc})', flush=True)
                stats['text_errors'] += 1
                continue
            stats['rows_translated'] += table_stats['translated']
            stats['rows_kept_missing'] += table_stats['missing']
            stats['rows_kept_reworded'] += table_stats['reworded']
            if not table_stats['translated']:
                files.pop(rel, None)
                continue
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.with_name(target.name + '.tmp').write_bytes(merged)
            os.replace(target.with_name(target.name + '.tmp'), target)
            files[rel] = {'kind': 'text', 'base': current + [_sha256(base)], 'out': _sha256(target)}
            if token in TEXT_OVERRIDES:
                files[rel]['overrides'] = TEXT_OVERRIDES_VERSION
            stats['text_tables'] += 1

        images = []
        for root in (self.native / 'en' / 'sd', self.backup / 'en' / 'sd'):
            if root.is_dir():
                images += [p.relative_to(root).as_posix() for p in root.rglob('*')
                           if p.is_file() and not p.name.endswith(('.installing', '.tmp', '.part'))]
        images = sorted(set(images))
        image_jobs, image_base = [], {}
        for number, inner in enumerate(images, 1):
            self._step(phase='images', done=number, total=len(images), item=inner)
            rel = 'en/sd/' + inner
            base = self.base_path(rel)
            if not base.is_file():
                continue
            current = _stat(base)
            if index['en_sd'].get(inner) != current[0]:
                stats['images_kept'] += 1
                continue
            directory, _, name = inner.rpartition('/')
            match = VERSIONED.match(name)
            source = index['sd'][archive].get(directory + '/' + (match[2] if match else name))
            if source is None:
                continue
            newer = VERSIONED.match(source[0].rpartition('/')[2])
            if match and newer and int(newer[1]) < int(match[1]):
                stats['images_kept'] += 1   # the language's pack predates this English art
                continue
            seen.add(rel)
            entry = files.get(rel)
            target = out / rel
            if rel in self.state['applied'] or (entry and entry['base'][:2] == current and target.is_file()):
                stats['images'] += 1
                continue
            image_jobs.append((rel, f'{archive}/sd/{source[0]}', target, source[1]))
            image_base[rel] = (base, current)

        def image_done(rel):
            base, current = image_base[rel]
            files[rel] = {'kind': 'image', 'base': current + [_sha256(base)], 'out': _sha256(out / rel)}
            stats['images'] += 1
            if stats['images'] % 50 == 0:
                self.save()

        stats['download_errors'] += len(self._fetch_many(image_jobs, 'images', image_done))

        for rel in [r for r in files if r not in seen]:
            if rel not in self.state['applied']:
                (out / rel).unlink(missing_ok=True)
                del files[rel]
        prepared['stats'] = stats
        prepared['when'] = int(time.time())
        self.save()
        return stats

    # -- apply / revert files ---------------------------------------------
    def _ours(self, rel: str, record: dict) -> bool:
        target = self.native / rel
        if not target.exists():
            return False
        if record.get('mode') == 'link':
            prepared = self.prepared_dir(record['code']) / rel
            return prepared.exists() and os.path.samefile(target, prepared)
        return _stat(target) == record.get('stat')

    def _translation_of(self, rel: str, target: Path):
        """The language whose prepared file `target` is, or None (e.g. English from a data update)."""
        digest = None
        for code, prepared in self.state['prepared'].items():
            entry = prepared.get('files', {}).get(rel)
            candidate = self.prepared_dir(code) / rel
            if candidate.exists() and os.path.samefile(target, candidate):
                return code
            if entry:
                digest = digest or _sha256(target)
                if digest == entry.get('out'):
                    return code
        return None

    def _apply_file(self, code: str, rel: str, entry: dict) -> str:
        applied = self.state['applied']
        target = self.native / rel
        prepared = self.prepared_dir(code) / rel
        if rel in applied:
            if applied[rel]['code'] == code and self._ours(rel, applied[rel]):
                return 'applied'
            self._release(rel)
        if not target.is_file() or not prepared.is_file():
            return 'missing'
        if _stat(target)[:2] != entry['base'][:2] and _sha256(target) != entry['base'][2]:
            return 'stale'
        backup = self.backup / rel
        backup.parent.mkdir(parents=True, exist_ok=True)
        os.replace(target, backup)
        try:
            os.link(prepared, target)
            mode = 'link'
        except OSError:
            temp = target.with_name(target.name + '.tmp')
            shutil.copyfile(prepared, temp)
            os.replace(temp, target)
            mode = 'copy'
        applied[rel] = {'code': code, 'mode': mode, 'stat': _stat(target)}
        return 'applied'

    def _release(self, rel: str):
        """Give a file back to English: restore the original unless an update already replaced ours."""
        record = self.state['applied'].pop(rel, None)
        backup = self.backup / rel
        if not backup.exists():
            return
        target = self.native / rel
        if record is None or not target.exists() or self._ours(rel, record):
            os.replace(backup, target)
        else:
            backup.unlink()

    def apply(self, code: str):
        spec = LANGUAGES[code]
        self.state['active'] = code
        self.save()
        files = self.state['prepared'].get(code, {}).get('files', {})
        stale = []
        for number, (rel, entry) in enumerate(sorted(files.items()), 1):
            self._step(phase='apply', done=number, total=len(files), item=rel)
            if self._apply_file(code, rel, entry) == 'stale':
                stale.append(rel)
            if number % 100 == 0:
                self.save()
        self.state['stale'] = stale
        self.save()
        self.patch_story(code, spec['column'])

    # Story packs the device only has in English (restored from the Memorial download) exist in the archive as
    # retail packs whose `_sg.txt` rows carry every language. Only event scenes are fetched: a map pack also holds
    # the whole map art (several MB for a few lines of town talk).
    STORY_DIRS = re.compile(r'^event\d?/')

    @staticmethod
    def story_key(rel: str) -> str:
        """`event/11/111010101.cpk` for `common_lang/sd/event/11/Ver53_111010101.cpk`."""
        directory, _, name = rel.split('/', 2)[2].rpartition('/')
        match = VERSIONED.match(name)
        return directory + '/' + (match[2] if match else name)

    def story_source(self, key: str) -> Path:
        return self.work / 'cache' / 'story' / (key + '.json')

    def _fetch_story(self, index, relative, target, size):
        """Download a retail story pack, keep only its `_sg.txt` rows (as JSON) and drop the pack."""
        pack = target.with_suffix('.cpk')
        self._fetch(index, relative, pack, size)
        try:
            with open(pack, 'rb') as stream:
                rows = {name: sg_rows(data) for name, data in read_sg_members(stream).items()}
            _write_json(target, rows)
        except (ValueError, struct.error, IndexError, UnicodeError) as exc:
            _write_json(target, {})
            print(f'language: retail story {relative} unreadable ({exc})', flush=True)
        finally:
            pack.unlink(missing_ok=True)

    def story_table(self, code: str) -> dict:
        if LANGUAGES[code]['archive'] != STORY_TABLE_ARCHIVE or not STORY_TABLE_FILE.is_file():
            return {}
        try:
            with gzip.open(STORY_TABLE_FILE, 'rt', encoding='utf-8') as stream:
                return json.load(stream)
        except (OSError, ValueError) as exc:
            print(f'language: story table unreadable ({exc})', flush=True)
            return {}

    def patch_story(self, code: str, column: int):
        root = self.native / 'common_lang' / 'sd'
        if not root.is_dir():
            return
        convert = converter(code)
        stories = self.index().get('story', {})
        table = self.story_table(code)
        scan_file = self.work / f'cpk_unchanged_v3_{code}.json'   # packs with nothing to translate
        signature = f'{STORY_TABLE_VERSION}:{STORY_TABLE_FILE.stat().st_size}' if table else 'none'
        scan = _read_json(scan_file) or {}
        if scan.get('_table') != signature:   # a new table may translate what the old one left
            scan = {'_table': signature}
        packs = sorted(p for p in root.rglob('*.cpk') if p.is_file())
        todo, downloads = [], {}
        for number, path in enumerate(packs, 1):
            self._step(phase='story', done=number, total=len(packs), item=path.name)
            rel = path.relative_to(self.native).as_posix()
            journal_path = self.cpk_journal / (rel + '.json')
            journal = _read_json(journal_path) if journal_path.exists() else None
            if journal and journal.get('code') == code and journal.get('table') == signature \
                    and cpk_state(path, journal) == 'patched':
                todo.append((rel, path, journal_path, None, True))
                continue
            if not journal and scan.get(rel) == _stat(path):
                continue
            key = self.story_key(rel)
            if self.STORY_DIRS.match(rel.split('/', 2)[2]) and key in stories \
                    and not self.story_source(key).is_file():
                try:
                    with open(path, 'rb') as stream:
                        missing = sum(missing_rows(data, column) for data in read_sg_members(stream).values())
                except (OSError, ValueError, struct.error, IndexError, UnicodeError):
                    missing = 0
                if missing:
                    downloads[key] = (key, 'common_lang/sd/' + stories[key][0], self.story_source(key),
                                      stories[key][1])
            todo.append((rel, path, journal_path, key, False))
        failed = self._fetch_many(list(downloads.values()), 'story-download', fetcher=self._fetch_story)
        patched = 0
        for number, (rel, path, journal_path, key, done) in enumerate(todo, 1):
            self._step(phase='story', done=number, total=len(todo), item=path.name)
            if done:
                patched += 1
                continue
            journal = _read_json(journal_path) if journal_path.exists() else None
            if journal:
                if cpk_state(path, journal) == 'patched':
                    restore_cpk(path, journal)
                journal_path.unlink(missing_ok=True)
            current = _stat(path)
            source = self.story_source(key)
            fallback = _read_json(source) if source.is_file() else None
            try:
                done = patch_cpk(path, column, journal_path, code, convert, fallback, table.get(key), signature)
            except (OSError, ValueError, struct.error, IndexError, UnicodeError) as exc:
                print(f'language: story pack {rel} skipped ({exc})', flush=True)
                journal_path.unlink(missing_ok=True)
                done = False
            if done:
                patched += 1
            elif key not in failed:   # a pack whose retail copy failed to download is tried again next time
                scan[rel] = current
            if number % 500 == 0:
                _write_json(scan_file, scan)
        _write_json(scan_file, scan)
        self.state['story_packs'] = patched
        self.save()

    def revert(self):
        applied = sorted(self.state['applied'])
        for number, rel in enumerate(applied, 1):
            self.progress.update(phase='revert', done=number, total=len(applied), item=rel)
            self._release(rel)
            if number % 100 == 0:
                self.save()
        journals = sorted(self.cpk_journal.rglob('*.json')) if self.cpk_journal.is_dir() else []
        for number, journal_path in enumerate(journals, 1):
            self.progress.update(phase='revert-story', done=number, total=len(journals))
            rel = journal_path.relative_to(self.cpk_journal).as_posix()[:-len('.json')]
            journal = _read_json(journal_path)
            path = self.native / rel
            if journal and path.exists():
                restore_cpk(path, journal)   # checks the TOC bytes; leaves a replaced pack alone
            journal_path.unlink(missing_ok=True)
        self.state['active'] = None
        self.state['stale'] = []
        self.state['story_packs'] = 0
        self.save()

    # -- boot --------------------------------------------------------------
    def recover(self) -> bool:
        """Repair what an interrupted apply/revert or a data update left. True if a refresh is needed."""
        changed = False
        applied = self.state['applied']
        active = self.state.get('active')
        if self.backup.is_dir():
            for backup in [p for p in self.backup.rglob('*') if p.is_file()]:
                rel = backup.relative_to(self.backup).as_posix()
                if rel in applied:
                    continue
                target = self.native / rel
                code = self._translation_of(rel, target) if target.exists() else None
                if not target.exists():
                    os.replace(backup, target)                 # interrupted before the link
                elif code is not None and code == active:
                    prepared = self.prepared_dir(code) / rel
                    linked = prepared.exists() and os.path.samefile(target, prepared)
                    applied[rel] = {'code': code, 'stat': _stat(target), 'mode': 'link' if linked else 'copy'}
                elif code is not None:
                    os.replace(backup, target)                 # a translation that is no longer wanted
                elif _sha256(target) == _sha256(backup):
                    backup.unlink()
                else:
                    # Cannot tell which file is newer: keep both, the original out of the way.
                    orphan = self.work / 'orphans' / rel
                    orphan.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(backup, orphan)
                changed = True
        for rel in list(applied):
            record = applied[rel]
            target = self.native / rel
            if not target.exists():
                applied.pop(rel)
                if (self.backup / rel).exists():
                    os.replace(self.backup / rel, target)
                changed = True
            elif not self._ours(rel, record):
                # A data update replaced our file with (new) English: the old original is obsolete.
                applied.pop(rel)
                (self.backup / rel).unlink(missing_ok=True)
                changed = True
        if self.cpk_journal.is_dir():
            for journal_path in self.cpk_journal.rglob('*.json'):
                rel = journal_path.relative_to(self.cpk_journal).as_posix()[:-len('.json')]
                journal = _read_json(journal_path)
                path = self.native / rel
                state = cpk_state(path, journal) if journal and path.exists() else 'foreign'
                if state == 'patched' and journal.get('done') and journal['code'] == active:
                    if journal.get('stat') != _stat(path):
                        journal['stat'] = _stat(path)
                        _write_json(journal_path, journal)
                    continue
                if state != 'foreign':
                    restore_cpk(path, journal)                 # unfinished, or no longer wanted
                journal_path.unlink(missing_ok=True)
                changed = True
        if changed:
            self.save()
        return changed

    # -- jobs --------------------------------------------------------------
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, code: str) -> bool:
        if code not in LANGUAGES:
            raise ValueError('Unknown language: ' + code)
        with self.lock:
            if self.busy():
                return False
            self.cancel = False
            self.progress = {'phase': 'starting', 'target': code}
            self.thread = threading.Thread(target=self._run, args=(code,), daemon=True,
                                           name='FFBE-Language')
            self.thread.start()
            return True

    def run(self, code: str):
        """Switch to `code` in the calling thread."""
        active = self.state.get('active')
        if code == 'en':
            self.revert()
            return
        if active and active != code:
            self.revert()
        self.prepare(code)
        self.apply(code)

    def _run(self, code: str):
        try:
            self.run(code)
            errors = self.state['prepared'].get(code, {}).get('stats', {}).get('download_errors', 0)
            self.progress = {'phase': 'done', 'target': code, 'finished': int(time.time()),
                             'download_errors': errors}
        except Cancelled:
            self.progress = {'phase': 'cancelled', 'target': code}
            self.save()
        except Exception as exc:
            traceback.print_exc()
            self.progress = {'phase': 'error', 'target': code, 'error': f'{type(exc).__name__}: {exc}'}
            self.save()

    def remove(self, code: str):
        """Delete a language's downloaded and prepared data (it must not be active)."""
        if self.busy() or self.state.get('active') == code or code == 'en':
            raise ValueError('Switch to another language first.')
        shutil.rmtree(self.work / code, ignore_errors=True)
        archive = LANGUAGES[code]['archive']
        shutil.rmtree(self.work / 'cache' / archive, ignore_errors=True)
        self.state['prepared'].pop(code, None)
        self.save()

    def status(self) -> dict:
        for _ in range(5):   # the job thread may be adding entries meanwhile
            try:
                prepared = {code: {'stats': dict(value.get('stats', {})), 'files': len(value.get('files', {})),
                                   'when': value.get('when')}
                            for code, value in list(self.state['prepared'].items())}
                break
            except RuntimeError:
                time.sleep(0.05)
        else:
            prepared = {}
        return {'available': True, 'active': self.state.get('active') or 'en', 'busy': self.busy(),
                'progress': dict(self.progress), 'prepared': prepared,
                'applied_files': len(self.state['applied']), 'story_packs': self.state.get('story_packs', 0),
                'stale': len(self.state.get('stale', [])),
                'languages': [{'code': code, 'label': spec['label']} for code, spec in LANGUAGES.items()]}


# ---------------------------------------------------------------- server hooks ---------------------------------

MANAGER: LanguageManager | None = None


def boot(native_root, work_root) -> LanguageManager | None:
    """Called once at app start, before the client reads its files: repair, then refresh in background."""
    global MANAGER
    try:
        MANAGER = LanguageManager(native_root, work_root)
        MANAGER.recover()
        active = MANAGER.state.get('active')
        if active and active in LANGUAGES:
            MANAGER.start(active)   # picks up packs a data update added or replaced
        _patch_menus()
    except Exception as exc:
        print(f'language: boot failed ({exc!r})', flush=True)
    return MANAGER


# ---------------------------------------------------------------- server text ----------------------------------
# The announcements board and the mailbox carry text the server writes (forever_notices.py, the gift mails), so the
# game's tables never translate it. It is translated here, on the way out, while Traditional Chinese is active:
# names through the game's own tables (the archive copies `prepare` keeps in its cache), fixed sentences through
# the templates below. Nothing is stored; the save keeps English. Client text keys (`SG_...`) are never touched.

NOTICE_TAGS = ('tN8f0PSB', 'R17unt2e', '3BI1xSGW', 'VKA5urE1', 'oUk10RXm', 'fzm3je8p')   # NoticeMstResponse kinds 0-5
NOTICE_CAPTION = '15Y3fBmF'          # a JSON object keyed by language code
MAIL_GROUP, MAIL_TITLE, MAIL_MESSAGE = 'qja26wHb', 'fbcj5Aq9', 'Wk1v6upb'   # UserMailInfoResponse
# Retail tables whose English -> translation pairs name things: units, areas, items, the general UI text
NAME_TABLES = {'sZE3Lhgj': '3IfWAnJ3', '4qiOcmtJ': 'FhWJxFlW', 'VhkhtvDn': 'xDkegMbe', '0ThfQQWd': 's9E34w78',
               'ZJz5QwAy': 'Ab2Kb6yJ'}   # ... and F_TEXT_GACHA (banner names)
MONTHS = {m: n for n, m in enumerate(('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                                      'September', 'October', 'November', 'December'), 1)}
_MONTHS3 = {m[:3]: n for m, n in MONTHS.items()}

ZH_NAMES = {'Lenna': '蕾娜'}   # names the retail table does not pair with this English
ZH_TEXT = {
    # announcements (event_notices.json)
    'Demons Unleashed!': '惡魔解放！',
    'Rate up (each featured unit):': '機率提升（每位精選角色）：',
    # mail
    'Daily Login Lapis': '每日登入寶石',
    'Farplane Bug Compensation': '異界錯誤補償',
    'Sorry for the Farplane cutscene loop. Here are 100 Lapis.': '異界過場動畫重複播放的問題造成不便，敬請見諒。致贈 100 寶石。',
    'Standard Mogcake Recipe': '莫古月餅普通食譜',
    'The Festival of the Autumn Moon is on! Here is the Standard Mogcake Pack. Gather ingredients in battle, '
    'craft mogcakes and trade them to King Mog.':
        '中秋節慶開跑！致贈莫古月餅普通禮盒。在戰鬥中收集材料、製作莫古月餅，再拿去和莫古利王交換吧。',
    'Pre-register Reward': '事前登錄獎勵',
    'Thank you for pre-registering! Here is Magitek Armor Terra.': '感謝您的事前登錄！致贈魔導兵器蒂娜。',
    'Daily Mogcake': '每日莫古月餅',
    'Festival of the Autumn Moon: a free mogcake for logging in today.': '中秋節慶：今日登入免費贈送莫古月餅。',
    'Daily Mogcake Ingredients': '每日莫古月餅材料',
    "Festival of the Autumn Moon: today's ingredients, enough for one Premium recipe.":
        '中秋節慶：今日的材料，足夠製作一份高級食譜。',
    'Master card returned': '大師卡已退還',
    'The removed master card is attached.': '附上已移除的大師卡。',
    'Adventurer Rewards': '冒險者獎勵',
    'Special Fusion Bonus': '特別合成獎勵',
    '8th Anniversary Ticket': '8週年召喚券',
    'A 10+1 summon ticket for the 8th anniversary. Spend it on the 8th Anniversary 10+1 Ticket Summon.':
        '8週年紀念的10+1連召喚券。請在「8週年 10+1連召喚券召喚」中使用。',
    'Event Gift': '活動禮物',
}


UI_TEXT_FILE = HERE / 'content' / 'language_ui.json'   # {"zh-Hant": {English: translation}}: app pages, menus
_UI_TEXT = {}
# Banner names join names with these; each piece is translated on its own.
_PIECES = re.compile(r'( — | – | - | · |, | & | / |: | \(|\) ?|\[|\] ?)')
_PIECE_JOIN = {', ': '、', ' & ': '＆', ': ': '：', ' (': '（', ')': '）', ') ': '）', '[': '［', ']': '］', '] ': '］'}
_SUFFIXES = (('Featured Summon', '精選召喚'), ('Step-Up Summon', '階段召喚'), ('Ticket Summon', '召喚券召喚'),
             ('Summon', '召喚'), ('Step-Up', '階段召喚'), ('Ticket', '召喚券'), ('Banner', '卡池'))
_SEASONS = {'Spring': '春季', 'Summer': '夏日', 'Autumn': '秋季', 'Fall': '秋季', 'Winter': '冬季',
            'Halloween': '萬聖節', 'Christmas': '聖誕節', 'Holiday': '節日', 'New Year': '新年',
            "Valentine's": '情人節', 'Valentine': '情人節', 'Anniversary': '週年'}


def ui_text(code: str = 'zh-Hant') -> dict:
    if code not in _UI_TEXT:
        try:
            _UI_TEXT[code] = {_norm(k): v for k, v in
                              json.loads(UI_TEXT_FILE.read_text(encoding='utf-8')).get(code, {}).items()
                              if not k.startswith('_')}
        except (OSError, ValueError) as exc:
            print(f'language: no UI text ({exc})', flush=True)
            _UI_TEXT[code] = {}
    return _UI_TEXT[code]


class ServerText:
    """English -> Traditional Chinese for server-written lines; a line it cannot translate is returned as is."""

    def __init__(self, phrases: dict, ui: dict | None = None):
        self.phrases = phrases
        self.ui = ui if ui is not None else ui_text()

    def name(self, english: str):
        english = _norm(english)
        return ZH_NAMES.get(english) or self.phrases.get(english)

    def names(self, listed: str):
        parts = [self.name(part) for part in listed.split(', ')]
        return '、'.join(parts) if all(parts) else None

    def _piece(self, piece: str):
        """One piece of a banner-like name: a name, a season/year, or a name with a summon suffix."""
        if not re.search('[A-Za-z]', piece):
            return piece
        piece = piece.replace('‎', '').replace('‏', '').strip()
        found = self.ui.get(piece) or ZH_TEXT.get(piece)
        if found:
            return found
        match = re.fullmatch(r'(.*?) ?(\d{4})', piece)
        if match and match[1] in _SEASONS:
            return f'{match[2]} {_SEASONS[match[1]]}'
        if match and match[1][:3] in _MONTHS3 and match[1] in (match[1][:3], match[1][:3] + '.') + tuple(MONTHS):
            return f'{match[2]}年{_MONTHS3[match[1][:3]]}月'
        match = re.fullmatch(r'Batch (\d+)', piece)
        if match:
            return f'第 {match[1]} 批'
        match = re.fullmatch(r'(.+?) (?:Part|Batch) (\d+)', piece)
        if match:
            head = self._piece(match[1])
            return head and f'{head} 第 {match[2]} 彈'
        match = re.fullmatch(r'7★ Release Special', piece)
        if match:
            return '★7 解放特別篇'
        match = re.fullmatch(r'(.+?) Arrives(!?)', piece)
        if match:
            head = self._piece(match[1])
            return head and f'{head}登場' + ('！' if match[2] else '')
        for english, chinese in _SUFFIXES:
            if piece == english:
                return chinese
        found = self.name(piece)
        if found:
            return found
        for english, chinese in _SUFFIXES:
            if piece.endswith(' ' + english):
                head = self._piece(piece[:-len(english) - 1])
                return head and f'{head} {chinese}'
        return None

    def pieces(self, text: str, partial: bool = False):
        """Translate a name made of joined pieces. All pieces must translate unless `partial`."""
        parts = _PIECES.split(text)
        out, done, missing = [], False, False
        for number, part in enumerate(parts):
            if number % 2:
                out.append(_PIECE_JOIN.get(part, part))
                continue
            translated = self._piece(part) if part else part
            if translated is None:
                missing = True
                out.append(part)
            else:
                done = done or translated != part
                out.append(translated)
        if not done or (missing and not partial):
            return None
        return ''.join(out)

    def line(self, text: str, partial: bool = False) -> str:
        if not isinstance(text, str) or not text.strip():
            return text
        clean = _norm(text)
        if clean in ZH_TEXT:
            return ZH_TEXT[clean]
        if clean in self.ui:   # "" drops English that a page already shows in Chinese beside it
            return self.ui[clean]
        for pattern, build in _ZH_PATTERNS:
            match = pattern.match(clean)
            if match:
                out = build(self, match)
                if out:
                    return out
        return self.name(clean) or self.pieces(clean, partial) or text


def _live_from(match):
    month = MONTHS.get(match[1])
    return f'開放期間：{match[3]}年{month}月{match[2]}日起，至下一個精選召喚開始為止。' if month else None


_ZH_PATTERNS = [(re.compile(p), f) for p, f in (
    (r'^(.+) Featured Summon$', lambda t, m: (t.names(m[1]) or '') and t.names(m[1]) + ' 精選召喚'),
    (r'^Featured units: (.+)\.$', lambda t, m: (t.names(m[1]) or '') and f'精選角色：{t.names(m[1])}。'),
    (r'^Rate up, for each featured unit: (.+)\.$', lambda t, m: f'機率提升（每位精選角色）：{m[1]}。'),
    (r'^Rate up, all featured units together: (.+)\.$', lambda t, m: f'機率提升（全部精選角色合計）：{m[1]}。'),
    (r'^Summon rates by rarity: (.+)\.$', lambda t, m: f'各稀有度召喚機率：{m[1]}。'),
    (r'^Cost: ([\d,]+) Lapis for 1 summon, or ([\d,]+) Lapis for 11 summons\.$',
     lambda t, m: f'消耗：單次召喚 {m[1]} 寶石，11連召喚 {m[2]} 寶石。'),
    (r'^Cost: ([\d,]+) Lapis for 1 summon\.$', lambda t, m: f'消耗：單次召喚 {m[1]} 寶石。'),
    (r'^Live from ([A-Z][a-z]+) (\d{1,2}), (\d{4}) until the next featured summon\.$', lambda t, m: _live_from(m)),
    (r'^([\d,]+) bonus Lapis for logging in today, on top of the calendar reward\.$',
     lambda t, m: f'今日登入額外贈送 {m[1]} 寶石（另計登入獎勵）。'),
    (r'^([^:]+): (\d★ .+)\.$', lambda t, m: (t.name(m[1]) or '') and f'{t.name(m[1])}：{m[2]}。'),
    # app pages (System settings, the dashboard, the drop-rate page) and the archive menus
    (r'^\(?Banner (\d+) of (\d+)\)?$', lambda t, m: f'第 {m[1]} 個卡池（共 {m[2]} 個）'),
    (r'^Banner (\d+) of (\d+) · (.+)$', lambda t, m: f'第 {m[1]} 個卡池（共 {m[2]} 個） · {m[3]}'),
    (r'^Last played (.+) · (.+)$', lambda t, m: f'上次遊玩：{m[1]} · {m[2]}'),
    (r'^Release Date: (.+) \| Draws: (\d+)$', lambda t, m: f'推出日期：{t.line(m[1])}｜抽數：{m[2]}'),
    (r'^Rank (\d+) · tap to change name$', lambda t, m: f'級別 {m[1]} · 點一下修改名稱'),
    (r'^Following community · banner (\d+)$', lambda t, m: f'正在跟隨社群 · 第 {m[1]} 個卡池'),
    (r'^Following \(banner (\d+)\)$', lambda t, m: f'正在跟隨（第 {m[1]} 個卡池）'),
    (r'^Community is on banner (\d+)$', lambda t, m: f'社群目前在第 {m[1]} 個卡池'),
    (r'^Lapis ×([\d.]+) · (\d+) daily$', lambda t, m: f'寶石 ×{m[1]} · 每日 {m[2]}'),
    (r'^Version (.+)$', lambda t, m: f'版本 {m[1]}'),
    (r'^(\d+) backups?$', lambda t, m: f'{m[1]} 個備份'),
    (r'^Day (\d+) of ([\d.]+)$', lambda t, m: f'第 {m[1]} 天（共 {m[2]} 天）'),
    (r'^Next: (.+) in (.+)$', lambda t, m: f'下一個：{t.line(m[1], True)}，還有 {m[2]}'),
    (r'^• (.+) \((.+)\)$', lambda t, m: f'• {t.line(m[1], True)}（{t.line(m[2])}）'),
    (r'^(\d{4}-\d{2}-\d{2}) · (.+)$', lambda t, m: f'{m[1]} · {t.line(m[2], True)}'),
    (r'^Beta key accepted\. You are on beta banner (\d+)(?: \(next in (.+)\))?\.$',
     lambda t, m: f'測試金鑰已接受。你目前在測試版第 {m[1]} 個卡池' + (f'（下一個還有 {m[2]}）' if m[2] else '') + '。'),
    (r'^Could not reach the schedule: (.+)$', lambda t, m: f'無法取得時程：{m[1]}'),
    (r'^Error saving: (.+)$', lambda t, m: f'儲存失敗：{m[1]}'),
    (r'^Error sending gift: (.+)$', lambda t, m: f'發送禮物失敗：{m[1]}'),
    (r'^Sent (.+) to mailbox!$', lambda t, m: f'已將 {t.line(m[1])} 送到禮物箱！'),
    (r'^Could not send (.+) \(is a save loaded\?\)$', lambda t, m: f'無法發送 {t.line(m[1])}（是否已載入存檔？）'),
    (r'^Not an era code \(should start with (.+)\)$', lambda t, m: f'這不是時代代碼（應以 {m[1]} 開頭）'),
    (r'^(.+) will be removed\. This cannot be undone\.$', lambda t, m: f'將刪除 {m[1]}，無法復原。'),
    (r"^([\d,]+) Lapis held\. Good thing it's free\.$", lambda t, m: f'持有 {m[1]} 寶石。還好是免費的。'),
    (r'^Lifetime earned: (.+) · Lifetime spent: (.+)$', lambda t, m: f'累計獲得：{m[1]} · 累計花費：{m[2]}'),
    (r'^(\d+) draws\. Cost: (.+)\.$', lambda t, m: f'{m[1]} 抽。消耗：{_cost(t, m[2])}。'),
    (r'^(\d+) guaranteed reward\(s\) of rarity (\d+) or higher\.$', lambda t, m: f'確保 {m[1]} 個稀有度 {m[2]} 以上的報酬。'),
    (r'^Guaranteed unit: (.+)\.$', lambda t, m: f'確保兵員：{t.line(m[1], True)}。'),
    (r'^(\d+) guaranteed (.+)$', lambda t, m: f'確保 {m[1]} 個{t.line(m[2], True)}'),
    (r'^Step (\d+)$', lambda t, m: f'STEP {m[1]}'),
    (r'^Summon (\d+) reward\(s\)\. The button shows the cost\. See Drop Rates for the reward list\.$',
     lambda t, m: f'召喚 {m[1]} 個報酬。按鈕上會顯示消耗。報酬一覽請看「出現機率」。'),
    (r"^(\d+)-step summon\. Review each step's contents above\.$", lambda t, m: f'{m[1]} 階段召喚。請查看上方各階段的內容。'),
    (r'^(.+) \(ALL ([\d.]+)%\)$', lambda t, m: (t.name(m[1]) or '') and f'{t.name(m[1])}（全體 {m[2]}%）'),
    (r'^(.+) x(\d+)$', lambda t, m: (t.name(m[1]) or '') and f'{t.name(m[1])} x{m[2]}'),
)]


def _cost(text, cost):
    match = re.fullmatch(r'([\d,]+) (.+)', cost)
    if match:
        return f'{match[1]} {text.line(match[2], True)}'
    match = re.fullmatch(r'1 ticket from (.+)', cost)
    if match:
        return '以下任一召喚券 1 張：' + text.line(match[1], True)
    return text.line(cost, True)

_SERVER_TEXT = {}
_SERVER_TEXT_LOCK = threading.Lock()
_SERVER_TEXT_WARNED = set()


def _phrases(manager: LanguageManager, archive: str) -> dict:
    """{English: translation} from the retail name tables in the download cache (also saved beside it)."""
    index = manager.index()['text'].get(archive, {})
    sources = [(index[token][0], key) for token, key in NAME_TABLES.items() if token in index]
    cache_dir = manager.work / 'cache' / archive
    present = [(name, key) for name, key in sources if (cache_dir / name).is_file()]
    signature = [[name, (cache_dir / name).stat().st_size] for name, _ in present]
    saved_file = manager.work / f'server_text_{archive}.json'
    saved = _read_json(saved_file) or {}
    if saved.get('sources') == signature and isinstance(saved.get('phrases'), dict):
        return saved['phrases']
    phrases = {}
    for name, key in present:
        try:
            pairs = table_translations((cache_dir / name).read_bytes(), key)
        except (ValueError, UnicodeError, RuntimeError, OSError) as exc:
            print(f'language: server text skips {name} ({exc})', flush=True)
            continue
        for english, translated in pairs.values():
            english = _norm(english) if isinstance(english, str) else ''
            if english and len(english) <= 80 and '<' not in english and isinstance(translated, str) \
                    and translated.strip() and english not in phrases:
                phrases[english] = translated.strip()
    if present:
        _write_json(saved_file, {'sources': signature, 'phrases': phrases})
    return phrases


class SimplifiedText(ServerText):
    """ServerText whose finished lines are converted to Simplified Chinese (once, at the outermost call)."""

    def __init__(self, phrases: dict, convert):
        super().__init__(phrases)
        self.convert = convert
        self._depth = threading.local()

    def line(self, text: str, partial: bool = False) -> str:
        depth = getattr(self._depth, 'n', 0)
        self._depth.n = depth + 1
        try:
            out = super().line(text, partial)
        finally:
            self._depth.n = depth
        return self.convert(out) if depth == 0 and out != text and out else out


TRANSLATED_SERVER_TEXT = ('zh-Hant', 'zh-Hans')


def server_text() -> ServerText | None:
    """The translator for the active language, or None when the server's English should stay."""
    manager = MANAGER
    code = manager.state.get('active') if manager is not None else None
    if code not in TRANSLATED_SERVER_TEXT:
        return None
    archive = LANGUAGES[code]['archive']
    with _SERVER_TEXT_LOCK:
        if code not in _SERVER_TEXT:
            try:
                phrases = _phrases(manager, archive)
            except Exception as exc:   # names stay English; the templates still apply
                print(f'language: server text names unavailable ({exc!r})', flush=True)
                phrases = {}
            convert = converter(code)
            text = SimplifiedText(phrases, convert) if convert else ServerText(phrases)
            if not phrases:
                return text   # not kept: the tables may be downloaded later
            _SERVER_TEXT[code] = text
        return _SERVER_TEXT[code]


def _caption(text: ServerText, raw):
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    if not isinstance(value, dict) or not isinstance(value.get('en'), str):
        return raw
    translated = text.line(value['en'])
    if translated == value['en']:
        return raw
    value = dict(value, en=translated, zh=translated)   # the list picks the client language, then "en"
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _mail_row(text: ServerText, row):
    if not isinstance(row, dict):
        return row
    title, message = row.get(MAIL_TITLE), row.get(MAIL_MESSAGE)
    if not isinstance(title, str) or title.startswith('SG_'):   # client keys: the client matches them exactly
        return row
    out = dict(row)
    out[MAIL_TITLE] = text.line(title)
    if isinstance(message, str) and not message.strip().isdigit():
        out[MAIL_MESSAGE] = text.line(message)
    return out


def _patch_notice_pages():
    """Translate the announcement detail page (forever_notices builds it from the notice entry)."""
    module = sys.modules.get('forever_notices')
    page = getattr(module, '_page', None)
    if page is None or getattr(page, '_language', False):
        return

    def _page(entry):
        try:
            text = server_text()
            if text is not None and isinstance(entry, dict) and entry.get('text'):
                entry = dict(entry, text=[text.line(str(line)) for line in entry['text']])
        except Exception as exc:   # the page must still open
            print(f'language: notice page kept English ({exc!r})', flush=True)
        return page(entry)

    _page._language = True
    module._page = _page


def reply_hook(spec, reply_id=None):
    """Translate server-written announcement and mail text in a reply. Never raises; never mutates `spec`."""
    try:
        if not isinstance(spec, dict):
            return spec
        tags = [tag for tag in NOTICE_TAGS if isinstance(spec.get(tag), list) and spec[tag]]
        mail = isinstance(spec.get(MAIL_GROUP), list) and spec[MAIL_GROUP]
        if not tags and not mail:
            return spec
        text = server_text()
        if text is None:
            return spec
        out = dict(spec)
        for tag in tags:
            out[tag] = [dict(row, **{NOTICE_CAPTION: _caption(text, row[NOTICE_CAPTION])})
                        if isinstance(row, dict) and NOTICE_CAPTION in row else row for row in spec[tag]]
        if tags:
            _patch_notice_pages()
        if mail:
            out[MAIL_GROUP] = [_mail_row(text, row) for row in spec[MAIL_GROUP]]
        return out
    except Exception as exc:
        if reply_id not in _SERVER_TEXT_WARNED:
            _SERVER_TEXT_WARNED.add(reply_id)
            print(f'language: reply {reply_id} kept English ({exc!r})', flush=True)
        return spec


# -- app pages (System settings, the dashboard, the summon drop-rate page) and the archive menus --

_TAG = re.compile(r'(<!--.*?-->|<script\b.*?</script\s*>|<style\b.*?</style\s*>|<textarea\b.*?</textarea\s*>|<[^>]*>)',
                  re.S | re.I)
_ATTR = re.compile(r'''(\s(?:placeholder|title|aria-label)=)(["'])(.*?)\2''', re.S | re.I)
WANTED = re.compile('[A-Za-z]{2}')
HAN = re.compile('[㐀-鿿]')


def translate_strings(strings, partial: bool = False) -> dict:
    """{English: translation} for the strings the active language translates (others are left out)."""
    text = server_text()
    out = {}
    if text is None:
        return out
    for value in strings:
        if isinstance(value, str) and WANTED.search(value) and not HAN.search(value) and len(value) <= 600:
            translated = text.line(value, partial)
            if translated != value:
                out[value] = translated
    return out


def translate_html(html: str) -> str:
    """Translate an HTML page's text and its placeholder/title attributes; scripts and styles are left alone."""
    text = server_text()
    if text is None:
        return html
    import html as markup

    def attr(match):
        value = markup.unescape(match[3])
        new = text.line(value) if WANTED.search(value) and not HAN.search(value) else value
        return match[1] + match[2] + markup.escape(new, quote=True) + match[2] if new != value else match[0]

    parts = _TAG.split(html)
    for number, part in enumerate(parts):
        if number % 2:
            if part.startswith('<') and not part.startswith(('<script', '<style', '<!--', '<textarea')) \
                    and ('placeholder' in part or 'title' in part or 'aria-label' in part):
                parts[number] = _ATTR.sub(attr, part)
            continue
        core = part.strip()
        if not core or not WANTED.search(core) or HAN.search(core):
            continue
        value = markup.unescape(core)
        new = text.line(value)
        if new != value:
            parts[number] = part.replace(core, markup.escape(new, quote=False), 1)
    return ''.join(parts)


# Translates text the page's own scripts write later: unknown strings are asked from /api/language?t=[...].
I18N_SNIPPET = r"""
<script id="lg-i18n">
(function () {
  if (window.__lgI18n) return; window.__lgI18n = true;
  var known = {}, asked = {}, queue = [], timer = null, busy = false;
  var ATTRS = ['placeholder', 'title', 'aria-label'];
  function want(s) { return s && s.length <= 600 && /[A-Za-z]{2}/.test(s) && !/[㐀-鿿]/.test(s); }
  function skip(el) { return !el || /^(SCRIPT|STYLE|TEXTAREA|INPUT|CODE)$/.test(el.nodeName) || el.isContentEditable; }
  function look(s, apply) {
    var key = s.trim();
    if (!want(key)) return;
    if (known.hasOwnProperty(key)) { if (known[key] !== key) apply(s.replace(key, known[key])); return; }
    if (!asked[key]) { asked[key] = true; queue.push(key); }
  }
  function visit(root) {
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null), node;
    while ((node = walker.nextNode())) {
      if (skip(node.parentNode)) continue;
      (function (n) { look(n.nodeValue, function (v) { n.nodeValue = v; }); })(node);
    }
    var els = root.querySelectorAll ? root.querySelectorAll('[placeholder],[title],[aria-label],input[type=button],input[type=submit]') : [];
    for (var i = 0; i < els.length; i++) (function (el) {
      ATTRS.concat(el.type === 'button' || el.type === 'submit' ? ['value'] : []).forEach(function (a) {
        var v = el.getAttribute(a); if (v) look(v, function (t) { el.setAttribute(a, t); });
      });
    })(els[i]);
    flush();
  }
  function flush() {
    if (busy || !queue.length) return;
    busy = true;
    var batch = queue.splice(0, 60);
    fetch('/api/language?t=' + encodeURIComponent(JSON.stringify(batch))).then(function (r) { return r.json(); })
      .then(function (j) {
        var got = (j && j.translations) || {};
        batch.forEach(function (k) { known[k] = got.hasOwnProperty(k) ? got[k] : k; });
        busy = false; visit(document.body);
      }).catch(function () { batch.forEach(function (k) { known[k] = k; }); busy = false; });
  }
  function later() { if (timer) return; timer = setTimeout(function () { timer = null; visit(document.body); }, 60); }
  function start() {
    visit(document.body);
    new MutationObserver(later).observe(document.body, {childList: true, subtree: true, characterData: true,
                                                      attributes: true, attributeFilter: ATTRS});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
</script>
"""


def localize_page(html):
    """An app page in the active language: its text now, and a script for the text it writes later."""
    try:
        if not isinstance(html, str) or server_text() is None or 'id="lg-i18n"' in html:
            return html
        html = translate_html(html)
        at = html.rfind('</body>')
        return html[:at] + I18N_SNIPPET + html[at:] if at != -1 else html + I18N_SNIPPET
    except Exception as exc:   # noqa: BLE001 - the page must always render
        print(f'language: page kept English ({exc!r})', flush=True)
        return html


_MENU_KEYS = ('label', 'name', 'custom_target_name')


def _menu_value(text: ServerText, value, key=None):
    if isinstance(value, dict):
        if key in ('names', 'explanations'):
            return {k: text.line(v, True) if isinstance(v, str) else v for k, v in value.items()}
        return {k: _menu_value(text, v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_menu_value(text, v, key) for v in value]
    if isinstance(value, str) and key in _MENU_KEYS:
        return text.line(value, True)
    return value


def _patch_menus():
    """Wrap android_game's summon and event archive menus (the app's native lists) to translate their labels."""
    module = sys.modules.get('android_game')
    for name in ('summon_archive', 'event_archive'):
        original = getattr(module, name, None)
        if original is None or getattr(original, '_language', False):
            continue

        def wrapped(*args, _original=original, **kwargs):
            result = _original(*args, **kwargs)
            try:
                text = server_text()
                if text is not None and isinstance(result, str):
                    return json.dumps(_menu_value(text, json.loads(result)))
            except Exception as exc:   # noqa: BLE001 - the menu must still open
                print(f'language: menu kept English ({exc!r})', flush=True)
            return result

        wrapped._language = True
        setattr(module, name, wrapped)


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Game Language / 遊戲語言</title>
<style>
  body { font-family: -apple-system, Roboto, "Segoe UI", sans-serif; background: #0e1117; color: #f1f5f9;
         padding: 16px; line-height: 1.5; margin: 0; }
  .card { max-width: 600px; margin: 0 auto; background: #181d27; border: 1px solid #2b3548; border-radius: 12px; padding: 16px; }
  h1 { font-size: 18px; color: #60a5fa; margin: 0 0 12px; }
  .muted { font-size: 12px; color: #94a3b8; }
  select, button { width: 100%; font-size: 15px; border-radius: 8px; padding: 10px 12px; margin-top: 10px; }
  select { background: #0f172a; color: #f1f5f9; border: 1px solid #2b3548; }
  button { background: #3b82f6; color: white; border: none; font-weight: 600; }
  button.secondary { background: #334155; }
  button:disabled { opacity: .5; }
  .bar { background: #1e293b; border-radius: 4px; height: 6px; margin-top: 6px; }
  .bar div { background: #3b82f6; height: 6px; border-radius: 4px; width: 0%; }
  a { color: #93c5fd; }
</style></head><body>
<div class="card">
  <h1>Game Language / 遊戲語言 <span id="active" class="muted"></span></h1>
  <select id="lang"></select>
  <p class="muted">Text, names, battle dialogue and story use the Global client's official translations,
    downloaded once from the public FFBE content archive on archive.org (about 0.9 GB for the first language, story included).
    In Chinese, story lines Global never translated are machine translated.
    <b>Restart the game right after a change.</b> Text added by this project stays English.<br>
    遊戲文字、名稱、戰鬥對話與劇情使用國際服官方譯文，首次會從 archive.org 公開存檔下載（第一種語言連同劇情約 0.9 GB）。中文版裡國際服沒有翻譯的劇情使用機器翻譯。
    <b>切換後請立即重新啟動遊戲。</b>本專案自行新增的文字仍為英文。</p>
  <div id="progress" style="display:none"><div id="ptext" class="muted"></div><div class="bar"><div id="pbar"></div></div></div>
  <p id="result" class="muted"></p>
  <button id="apply" onclick="act({action: 'set', language: sel().value})">Apply / 套用</button>
  <button id="cancel" class="secondary" style="display:none" onclick="act({action: 'cancel'})">Cancel / 取消</button>
  <button id="remove" class="secondary" onclick="removeData()">Delete downloaded language data / 刪除語言資料</button>
  <p class="muted"><a href="/">&larr; Dashboard</a></p>
</div>
<script>
const PHASES = {starting: 'Starting', download: 'Downloading text', text: 'Text tables', images: 'Images', apply: 'Applying',
                story: 'Story scenes', 'story-download': 'Downloading story', revert: 'Restoring English', 'revert-story': 'Restoring English story'};
let timer = null;
const $ = id => document.getElementById(id);
const sel = () => $('lang');
function render(s) {
  if (!s.available) {
    $('result').textContent = s.reason || s.error || 'Unavailable.';
    ['apply', 'remove', 'lang'].forEach(id => $(id).disabled = true);
    return;
  }
  if (!sel().options.length) {
    s.languages.forEach(l => { const o = document.createElement('option'); o.value = l.code; o.textContent = l.label; sel().appendChild(o); });
    sel().value = s.active;
  }
  const label = (s.languages.find(l => l.code === s.active) || {}).label || s.active;
  $('active').textContent = '(' + label + ')';
  const p = s.progress || {};
  $('progress').style.display = s.busy ? 'block' : 'none';
  if (s.busy) {
    $('ptext').textContent = (PHASES[p.phase] || p.phase) + (p.total ? ` ${p.done} / ${p.total}` : '') + (p.item ? ' · ' + p.item : '');
    $('pbar').style.width = (p.total ? Math.round(100 * p.done / p.total) : 0) + '%';
  }
  let r = '';
  if (p.phase === 'done') {
    r = 'Done. Restart the game now. / 完成，請重新啟動遊戲。';
    if (p.download_errors) r += ` ${p.download_errors} downloads failed; press Apply again. / 部分下載失敗，請再按一次套用。`;
  } else if (p.phase === 'error') r = 'Failed / 失敗: ' + p.error;
  else if (p.phase === 'cancelled') r = 'Cancelled. / 已取消。';
  if (!s.busy && s.active !== 'en') {
    r += ` ${s.applied_files} files, ${s.story_packs} story packs.`;
    if (s.stale) r += ` ${s.stale} files changed meanwhile; press Apply again.`;
  }
  $('result').textContent = r.trim();
  $('apply').disabled = $('remove').disabled = s.busy;
  $('cancel').style.display = s.busy ? 'block' : 'none';
  clearTimeout(timer);
  if (s.busy) timer = setTimeout(load, 1500);
}
async function load() {
  try { render(await (await fetch('/api/language')).json()); }
  catch (e) { $('result').textContent = 'Status unavailable: ' + e; }
}
async function act(payload) {
  const data = await (await fetch('/api/language', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                     body: JSON.stringify(payload)})).json();
  if (data.error) alert(data.error); else render(data);
}
function removeData() {
  if (sel().value === 'en') return alert('Pick the language whose data you want to delete.');
  if (confirm('Delete the downloaded data for this language? / 刪除此語言的下載資料？')) act({action: 'remove', language: sel().value});
}
load();
</script></body></html>
"""


# The app's own settings screen (settings_v2.py, served at /settings2 inside the app's WebView) gets a
# "Language" category and detail page. It is added to the HTML on its way out, so the page's own file can
# change or be updated over the air without losing it. The page's fetch() reaches /api/language through
# the app's bridge or over HTTP alike; links to other pages do not work in that WebView, so nothing links.
SETTINGS_SNIPPET = r"""
<style>
  .lg-opt { cursor: pointer; }
  .lg-opt .lg-chk { color: var(--accent, #0a84ff); font-size: 17px; font-weight: 600; visibility: hidden; }
  .lg-opt.sel .lg-chk { visibility: visible; }
  .lg-opt .val { font-size: 15px; }
  .lg-bar { background: var(--cell2, #2c2c2e); border-radius: 3px; height: 6px; margin-top: 8px; overflow: hidden; }
  .lg-bar div { background: var(--accent, #0a84ff); height: 6px; width: 0%; transition: width .3s; }
</style>
<script>
(function () {
  const root = document.getElementById('v-root'), box = document.querySelector('.container');
  if (!root || !box || typeof go !== 'function' || document.getElementById('v-language')) return;
  const ICON = '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17"/><path d="M12 3.5c2.4 2.6 3.5 5.4 3.5 8.5s-1.1 5.9-3.5 8.5c-2.4-2.6-3.5-5.4-3.5-8.5s1.1-5.9 3.5-8.5z"/></svg>';
  const sec = document.createElement('div');
  sec.className = 'sec';
  sec.innerHTML = '<div class="group"><div class="cat" id="lg_cat">' + ICON +
    '<div class="txt"><div class="t">Language / 語言</div><div class="s" id="s_language">English</div></div></div></div>';
  const secs = root.querySelectorAll(':scope > .sec');
  root.insertBefore(sec, secs.length > 1 ? secs[secs.length - 1] : null);
  const view = document.createElement('div');
  view.className = 'view';
  view.id = 'v-language';
  view.innerHTML =
    '<div class="nav"><button class="back" onclick="back()">Settings</button></div>' +
    '<h1>Language</h1><div class="sub">遊戲語言</div>' +
    '<div class="sec"><h2>Game text / 遊戲文字</h2><div class="group" id="lg_list"><div class="empty">Loading...</div></div>' +
    '<div class="desc">Names, menus, battle dialogue and story use the Global version\'s official translations. ' +
    'The first switch downloads about 0.9 GB from the public FFBE archive on archive.org. In Chinese, story lines Global never translated are machine translated. Text added by FFBE-Forever stays English.<br>' +
    '名稱、選單、戰鬥對話與劇情使用國際服官方譯文。第一次切換會從 archive.org 公開存檔下載約 0.9 GB。中文版裡國際服沒有翻譯的劇情使用機器翻譯。FFBE-Forever 新增的文字仍為英文。</div></div>' +
    '<div class="sec" id="lg_prog" style="display:none"><h2>Progress / 進度</h2><div class="box">' +
    '<div class="t" id="lg_ptext"></div><div class="m" id="lg_pitem"></div><div class="lg-bar"><div id="lg_pbar"></div></div></div></div>' +
    '<div class="sec"><div class="group">' +
    '<button class="btn-row" id="lg_apply">Apply / 套用</button>' +
    '<button class="btn-row" id="lg_cancel" style="display:none">Cancel / 取消</button>' +
    '<button class="btn-row red" id="lg_remove">Delete downloaded data… / 刪除下載資料…</button>' +
    '</div><div class="desc" id="lg_result"></div>' +
    '<div class="desc">Restart the game after a change: it reads its text when it starts.<br>切換後請重新啟動遊戲，遊戲啟動時才會載入文字。</div></div>';
  box.appendChild(view);

  const PHASES = {starting: 'Starting / 準備中', download: 'Downloading text / 下載文字表', text: 'Text tables / 文字表', images: 'Images / 圖片',
                  apply: 'Applying / 套用中', story: 'Story scenes / 劇情', 'story-download': 'Downloading story / 下載劇情', revert: 'Restoring English / 還原英文',
                  'revert-story': 'Restoring English story / 還原英文劇情'};
  const el = id => document.getElementById(id);
  let state = null, chosen = null, timer = null;
  const toast = msg => { if (typeof showToast === 'function') showToast(msg); };
  const label = code => ((state && state.languages || []).find(l => l.code === code) || {}).label || code;

  async function call(method, payload) {
    const res = await fetch('/api/language', {method, headers: {'Content-Type': 'application/json'},
                                              body: payload === undefined ? undefined : JSON.stringify(payload)});
    let body = {};
    try { body = await res.json(); } catch (e) {}
    if (!res.ok || body.error) throw new Error(body.error || ('HTTP ' + res.status));
    return body;
  }
  function confirmIt(title, text, ok) {
    if (typeof ask === 'function') return ask(title, text, {ok, red: true}).then(Boolean);
    return Promise.resolve(window.confirm(title + '\n' + text));
  }
  function renderList() {
    const list = el('lg_list');
    list.innerHTML = '';
    state.languages.forEach(l => {
      const row = document.createElement('div');
      row.className = 'row lg-opt' + (l.code === chosen ? ' sel' : '');
      row.innerHTML = '<span class="lbl"></span><span><span class="val"></span> <span class="lg-chk">✓</span></span>';
      row.querySelector('.lbl').textContent = l.label;
      row.querySelector('.val').textContent = l.code === state.active ? 'Current / 目前' : '';
      row.onclick = () => { if (!state.busy) { chosen = l.code; renderList(); } };
      list.appendChild(row);
    });
  }
  function render(s) {
    state = s;
    if (!s.available) {
      el('s_language').textContent = 'Unavailable / 無法使用';
      el('lg_list').innerHTML = '<div class="empty"></div>';
      el('lg_list').firstChild.textContent = s.reason || 'Unavailable.';
      ['lg_apply', 'lg_remove'].forEach(id => { el(id).disabled = true; });
      return;
    }
    if (chosen === null) chosen = s.active;
    const p = s.progress || {};
    const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
    el('s_language').textContent = s.busy ? (PHASES[p.phase] || p.phase) + (p.total ? ' ' + pct + '%' : '')
                                          : label(s.active);
    renderList();
    el('lg_prog').style.display = s.busy ? 'block' : 'none';
    if (s.busy) {
      el('lg_ptext').textContent = (PHASES[p.phase] || p.phase) + (p.total ? ' · ' + p.done + ' / ' + p.total : '');
      el('lg_pitem').textContent = p.item || '';
      el('lg_pbar').style.width = pct + '%';
    }
    let r = '';
    if (p.phase === 'done') {
      r = 'Done. Restart the game now. / 完成，請重新啟動遊戲。';
      if (p.download_errors) r += ' ' + p.download_errors + ' downloads failed: press Apply again. / 部分下載失敗，請再按一次套用。';
    } else if (p.phase === 'error') r = 'Failed / 失敗: ' + p.error;
    else if (p.phase === 'cancelled') r = 'Cancelled. / 已取消。';
    if (!s.busy && s.active !== 'en') {
      r += ' ' + s.applied_files + ' files, ' + s.story_packs + ' story packs translated. / 已翻譯 ' +
           s.applied_files + ' 個檔案、' + s.story_packs + ' 個劇情包。';
      if (s.stale) r += ' ' + s.stale + ' files changed since: press Apply again. / 有檔案已更新，請再按一次套用。';
    }
    el('lg_result').textContent = r.trim();
    el('lg_apply').disabled = el('lg_remove').disabled = s.busy;
    el('lg_cancel').style.display = s.busy ? 'flex' : 'none';
    clearTimeout(timer);
    if (s.busy) timer = setTimeout(load, 1500);
  }
  async function load() {
    try { render(await call('GET')); }
    catch (e) { el('s_language').textContent = 'Unavailable / 無法使用'; el('lg_result').textContent = String(e.message || e); }
  }
  async function act(payload) {
    try { render(await call('POST', payload)); }
    catch (e) { el('lg_result').textContent = String(e.message || e); toast(String(e.message || e)); }
  }
  el('lg_cat').onclick = () => { go('language'); load(); };
  el('lg_apply').onclick = async () => {
    if (!state || state.busy) return;
    if (chosen === state.active && !(state.stale || (state.progress || {}).download_errors)) { toast('Already in use / 已在使用中'); return; }
    if (chosen !== 'en' && !(state.prepared || {})[chosen] &&
        !(await confirmIt('Download ' + label(chosen) + '?', 'About 0.9 GB from archive.org. Wi-Fi is best. / 從 archive.org 下載約 0.9 GB，建議使用 Wi-Fi。', 'Download'))) return;
    act({action: 'set', language: chosen});
  };
  el('lg_cancel').onclick = () => act({action: 'cancel'});
  el('lg_remove').onclick = async () => {
    if (!state) return;
    const code = chosen;
    if (code === 'en' || code === state.active) { toast('Pick a language that is not in use. / 請選擇未使用的語言。'); return; }
    if (await confirmIt('Delete ' + label(code) + ' data?', 'Its downloaded files are removed. / 刪除此語言的下載資料。', 'Delete'))
      act({action: 'remove', language: code});
  };
  load();
})();
</script>
"""


def inject_settings(html: str) -> str:
    """The settings page with the Language category added (the app's /settings2 page only), in the active language."""
    try:
        if 'id="v-root"' in html and 'function go(' in html and 'v-language' not in html:
            at = html.rfind('</body>')
            if at != -1:
                html = html[:at] + SETTINGS_SNIPPET + html[at:]
    except Exception:   # noqa: BLE001 - the settings page must always render
        pass
    return localize_page(html)


def handle_http(handler) -> None:
    """GET /language (the page), GET/POST /api/language (status and actions)."""
    if handler.command == 'GET' and handler.path.split('?')[0].rstrip('/') == '/language':
        data = PAGE.encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/html; charset=utf-8')
        handler.send_header('Cache-Control', 'no-store')
        handler.send_header('Content-Length', str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
        return
    code = 200
    try:
        if handler.client_address[0] not in ('127.0.0.1', '::1'):
            raise PermissionError('Local access only.')
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query)
        if handler.command == 'GET' and 't' in query:   # the page translator's lookups
            strings = json.loads(query['t'][0])
            if not isinstance(strings, list) or len(strings) > 100:
                raise ValueError('Bad translation request.')
            result = {'translations': translate_strings(strings)}
        elif MANAGER is None:
            result = {'available': False, 'reason': 'The language option runs inside the Android app.'}
        else:
            if handler.command == 'POST':
                length = int(handler.headers.get('Content-Length', '0'))
                if length > 4096:
                    raise ValueError('Request too large.')
                body = json.loads(handler.rfile.read(length) or b'{}')
                action = body.get('action')
                if action == 'set':
                    if not MANAGER.start(str(body.get('language', ''))):
                        raise ValueError('A language change is already running.')
                elif action == 'cancel':
                    MANAGER.cancel = True
                elif action == 'remove':
                    MANAGER.remove(str(body.get('language', '')))
                else:
                    raise ValueError('Unknown action.')
            result = MANAGER.status()
    except (ValueError, PermissionError, OSError) as exc:
        code, result = 400, {'error': str(exc)}
    data = json.dumps(result, ensure_ascii=False).encode('utf-8')
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Content-Length', str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)
