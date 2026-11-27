"""The in-game language option: text-table merge, story-pack patch, and reversible apply/revert.

Everything here is synthetic (no game data, no network): tables are encrypted with a test key, CPK
packs are built by a minimal writer, and the archive is a dict.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
import unittest.mock

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / 'source/server'))
import exvius_language as language
from exvius_language import aes_ecb_encrypt   # ffbe_crypto's, or the module's fallback on older bundles
from ffbe_crypto import cbc_encrypt, key16

KEY = 'TestKey1'
TOKEN = 'AbCdEf12'


def table(rows, mode='ecb', per_line=2, layers=1):
    """A localized-text `.dat`: base64 lines, each an encrypted block of `\n`-joined rows."""
    lines = []
    for start in range(0, len(rows), per_line):
        body = ''.join(row + '\n' for row in rows[start:start + per_line]).encode('utf-8')
        for _ in range(layers):
            pad = 16 - len(body) % 16
            body += bytes([pad]) * pad
        if mode == 'cbc':
            lines.append(cbc_encrypt(key16(KEY), body))
        else:
            lines.append(base64.b64encode(aes_ecb_encrypt(key16(KEY), body)).decode())
    return ('\n'.join(lines) + '\n').encode('ascii')


def texts(raw):
    _, records = language.decode_table(raw, KEY)
    return [row for _, _, text in records for row in text.splitlines()]


# ---- a minimal CRI CPK writer, enough for the reader under test --------------------------------------------

def utf_table(name, columns, rows, encrypt):
    """columns: [(name, kind)] with kind 'str' | 'u32' | 'u64'; every column is per-row."""
    strings = bytearray(b'<NULL>\0')
    offsets = {}

    def string(value):
        if value not in offsets:
            offsets[value] = len(strings)
            strings.extend(value.encode() + b'\0')
        return offsets[value]

    name_off = string(name)
    kinds = {'str': (0x5A, '>I'), 'u32': (0x54, '>I'), 'u64': (0x56, '>Q')}
    schema = b''.join(bytes([kinds[k][0]]) + struct.pack('>I', string(c)) for c, k in columns)
    body = bytearray()
    for row in rows:
        for column, kind in columns:
            value = row[column]
            body += struct.pack(kinds[kind][1], string(value) if kind == 'str' else value)
    row_length = sum(4 if k in ('str', 'u32') else 8 for _, k in columns)
    rows_off = 24 + len(schema)
    strings_off = rows_off + len(body)
    data_off = strings_off + len(strings)
    head = struct.pack('>IIII', rows_off, strings_off, data_off, name_off)
    head += struct.pack('>HHI', len(columns), row_length, len(rows))
    content = head + schema + bytes(body) + bytes(strings)
    raw = b'@UTF' + struct.pack('>I', len(content)) + content
    return language._xor_utf(raw) if encrypt else raw


def cpk(members, encrypt=True):
    """members: [(name, bytes)] -> CPK bytes with a header chunk, a TOC chunk and 16-aligned content."""
    toc_offset = 0x800
    rows, blob, content = [], bytearray(), None
    toc_probe = utf_table('CpkTocInfo', [('FileName', 'str'), ('FileSize', 'u32'),
                                         ('ExtractSize', 'u32'), ('FileOffset', 'u64')],
                          [{'FileName': n, 'FileSize': 0, 'ExtractSize': 0, 'FileOffset': 0} for n, _ in members],
                          encrypt)
    content = toc_offset + 16 + len(toc_probe)
    content += (-content) % 16
    for name, data in members:
        rows.append({'FileName': name, 'FileSize': len(data), 'ExtractSize': len(data),
                     'FileOffset': content + len(blob) - toc_offset})
        blob += data + b'\0' * ((-len(data)) % 16)
    toc = utf_table('CpkTocInfo', [('FileName', 'str'), ('FileSize', 'u32'),
                                   ('ExtractSize', 'u32'), ('FileOffset', 'u64')], rows, encrypt)
    header = utf_table('CpkHeader', [('ContentOffset', 'u64'), ('TocOffset', 'u64'), ('Align', 'u32')],
                       [{'ContentOffset': content, 'TocOffset': toc_offset, 'Align': 8}], encrypt)
    out = bytearray(b'CPK ' + b'\xff\0\0\0' + struct.pack('<Q', len(header)) + header)
    out += b'\0' * (toc_offset - len(out))
    out += b'TOC ' + b'\xff\0\0\0' + struct.pack('<Q', len(toc)) + toc
    out += b'\0' * (content - len(out))
    return bytes(out + blob)


def members_of(path):
    with open(path, 'rb') as stream:
        info = language.read_cpk(stream)
        found = {}
        for row in info['table'].rows:
            stream.seek(info['base'] + info['table'].get(row, 'FileOffset'))
            found[info['table'].get(row, 'FileName')] = stream.read(info['table'].get(row, 'FileSize'))
        return found


SG = '100000^Rain^雷因^레인^Rain^Rain^Rain^Rain^Rain\n100001^Narration^^^^^^^\n'.encode('utf-8')


class TextTableTests(unittest.TestCase):
    def test_reencode_is_byte_identical(self):
        for mode in ('ecb', 'cbc'):
            for layers in (1, 2):
                raw = table(['A_1^One^One', 'A_2^Two^Two', 'A_3^Three^Three'], mode, layers=layers)
                found, records = language.decode_table(raw, KEY)
                self.assertEqual(found, mode)
                again = [language.encode_line(found, KEY, text, n) for _, n, text in records]
                self.assertEqual(('\n'.join(again) + '\n').encode(), raw)

    def test_merge_translates_only_matching_english(self):
        base = table(['A_1^One^One', 'A_2^Two (offline wording)^Two (offline wording)', 'A_3^Added^Added',
                      '{"ID":"7","P_LOCAL":"Hi^Hi","N":"x"}'])
        archive = table(['A_1^One^壹', 'A_2^Two^貳', 'A_4^Four^肆', '{"ID":"7","P_LOCAL":"Hi^嗨","N":"x"}'])
        merged, stats = language.merge_table(base, language.table_translations(archive, KEY), KEY)
        rows = texts(merged)
        self.assertEqual(rows[0], 'A_1^壹^壹')
        self.assertEqual(rows[1], 'A_2^Two (offline wording)^Two (offline wording)')
        self.assertEqual(rows[2], 'A_3^Added^Added')
        self.assertEqual(json.loads(rows[3]), {'ID': '7', 'P_LOCAL': '嗨^嗨', 'N': 'x'})
        self.assertEqual(stats, {'rows': 4, 'translated': 2, 'missing': 1, 'reworded': 1})
        self.assertEqual([r.split('^')[0] for r in rows[:3]], ['A_1', 'A_2', 'A_3'])

    def test_json_rows_with_repeated_ids(self):
        base = table(['{"ID":"1","L":"A^A"}', '{"ID":"1","L":"B^B"}', '{"ID":"1","L":"C^C"}'])
        archive = table(['{"ID":"1","L":"A^甲"}', '{"ID":"1","L":"C^丙"}', '{"ID":"1","L":"B^乙"}'])
        merged, stats = language.merge_table(base, language.table_translations(archive, KEY), KEY)
        self.assertEqual([json.loads(r)['L'] for r in texts(merged)], ['甲^甲', '乙^乙', '丙^丙'])
        self.assertEqual(stats['translated'], 3)

    def test_untouched_table_stays_identical(self):
        base = table(['A_1^One^One'])
        merged, stats = language.merge_table(base, {}, KEY)
        self.assertEqual(merged, base)
        self.assertEqual(stats['translated'], 0)


class StoryPackTests(unittest.TestCase):
    def test_patch_and_restore(self):
        for encrypt in (True, False):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'Ver1_100.cpk'
                original = cpk([('a.png', b'PNG' * 7), ('100_event_text_sg.txt', SG), ('100_event_text.txt', b'x')],
                               encrypt)
                path.write_bytes(original)
                journal = Path(folder) / 'j.json'
                self.assertTrue(language.patch_cpk(path, 1, journal, 'zh-Hant'))
                found = members_of(path)
                self.assertEqual(list(found), ['a.png', '100_event_text_sg.txt', '100_event_text.txt'])
                self.assertEqual(found['a.png'], b'PNG' * 7)
                lines = found['100_event_text_sg.txt'].decode('utf-8').splitlines()
                self.assertEqual(lines[0], '100000^雷因^雷因^레인^Rain^Rain^Rain^Rain^Rain')
                self.assertEqual(lines[1], '100001^Narration^^^^^^^')
                self.assertTrue(language.restore_cpk(path, json.loads(journal.read_text())))
                self.assertEqual(path.read_bytes(), original)

    def test_nothing_to_translate_leaves_pack_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'p.cpk'
            original = cpk([('x_sg.txt', b'1^Hello^Hello^Hello^Hello^Hello^Hello^Hello^Hello\n')])
            path.write_bytes(original)
            self.assertFalse(language.patch_cpk(path, 1, Path(folder) / 'j.json', 'zh-Hant'))
            self.assertEqual(path.read_bytes(), original)

    def test_japanese_source_is_not_used(self):
        self.assertIsNone(language.localize_sg('1^Hello^こんにちは^^^^^^\n'.encode(), 1))

    def test_crilayla_passthrough(self):
        self.assertEqual(language.crilayla_decompress(b'plain'), b'plain')


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.native, self.work = root / 'files', root / 'files' / 'exvius'
        self.write('localized_texts/en/Ver3_' + TOKEN + '.dat', table(['K_1^Fire^Fire', 'K_2^Mine^Mine']))
        self.write('en/sd/area/Ver2_area1.cpk', b'english area art')
        self.write('en/sd/area/Banner-Local.png', b'project art')
        self.write('common_lang/sd/event/Ver1_100.cpk', cpk([('100_event_text_sg.txt', SG)]))
        self.write('common_lang/sd/event/Ver1_200.cpk', cpk([('200.png', b'png')]))
        self.archive = {
            'localized_texts/zh/Ver9_' + TOKEN + '.dat': table(['K_1^Fire^火焰', 'K_2^Mine^地雷']),
            'zh/sd/area/Ver5_area1.cpk': b'chinese area art',
        }
        self.index = {'source': {'url': 'x', 'prefix': ''},
                      'text': {'zh': {TOKEN: ['Ver9_' + TOKEN + '.dat', len(self.archive['localized_texts/zh/Ver9_' + TOKEN + '.dat'])]}},
                      'sd': {'zh': {'area/area1.cpk': ['area/Ver5_area1.cpk', len(self.archive['zh/sd/area/Ver5_area1.cpk'])]}},
                      'en_sd': {'area/Ver2_area1.cpk': len(b'english area art')}}
        self.snapshot = self.tree()

    def tearDown(self):
        self.folder.cleanup()

    def write(self, rel, data):
        path = self.native / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def tree(self):
        return {p.relative_to(self.native).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.native.rglob('*') if p.is_file() and 'exvius' not in p.relative_to(self.native).parts}

    def manager(self):
        def fetch(index, relative, target, size=None):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.archive[relative])
        return language.LanguageManager(self.native, self.work, keys={TOKEN: KEY}, fetch=fetch, index=self.index)

    def test_apply_and_revert_round_trip(self):
        manager = self.manager()
        manager.run('zh-Hant')
        self.assertEqual(manager.state['active'], 'zh-Hant')
        self.assertEqual(texts((self.native / ('localized_texts/en/Ver3_' + TOKEN + '.dat')).read_bytes()),
                         ['K_1^火焰^火焰', 'K_2^地雷^地雷'])
        self.assertEqual((self.native / 'en/sd/area/Ver2_area1.cpk').read_bytes(), b'chinese area art')
        self.assertEqual((self.native / 'en/sd/area/Banner-Local.png').read_bytes(), b'project art')
        story = members_of(self.native / 'common_lang/sd/event/Ver1_100.cpk')['100_event_text_sg.txt']
        self.assertTrue(story.decode('utf-8').startswith('100000^雷因^'))
        self.assertEqual(manager.state['story_packs'], 1)
        # A second run (the boot refresh) changes nothing.
        before = self.tree()
        self.manager().run('zh-Hant')
        self.assertEqual(self.tree(), before)
        reopened = self.manager()
        reopened.run('en')
        self.assertEqual(self.tree(), self.snapshot)
        self.assertFalse(any((self.work / 'lang' / 'backup').rglob('*.*')))

    def test_english_only_story_takes_the_retail_translation(self):
        # The device's pack (restored from Memorial) holds English only; the retail pack in the archive has all
        # eight languages. Line breaks differ, one line was reworded, and a map pack is never fetched.
        device = ('500^<name=1>I was<br>chosen!<wait=40>^^^^^^^^\n'
                  '501^Reworded line^^^^^^^^\n'
                  '502^1-2-3^^^^^^^^\n').encode('utf-8')
        retail = ('500^<name=1>I was chosen!<wait=40><br>^<name=1>我是<br>被選中的！^x^x^x^x^x^x\n'
                  '501^Original line^原本的台詞^x^x^x^x^x^x\n').encode('utf-8')
        self.write('common_lang/sd/event/77/Ver1_777.cpk', cpk([('777_event_text_sg.txt', device)]))
        self.write('common_lang/sd/map/77/Ver1_778.cpk', cpk([('map_text_sg.txt', device)]))
        self.archive['common_lang/sd/event/77/Ver9_777.cpk'] = cpk([('777_event_text_sg.txt', retail)])
        self.index['story'] = {'event/77/777.cpk': ['event/77/Ver9_777.cpk', len(self.archive['common_lang/sd/event/77/Ver9_777.cpk'])],
                               'map/77/778.cpk': ['map/77/Ver9_778.cpk', 1]}
        manager = self.manager()
        fetched = []
        original = manager._fetch
        manager._fetch = lambda index, rel, target, size=None: (fetched.append(rel), original(index, rel, target, size))
        manager.run('zh-Hant')
        rows = members_of(self.native / 'common_lang/sd/event/77/Ver1_777.cpk')['777_event_text_sg.txt'].decode('utf-8')
        self.assertIn('500^<name=1>我是<br>被選中的！^', rows)
        self.assertIn('501^Reworded line^', rows)          # different English: kept
        self.assertNotIn('common_lang/sd/map/77/Ver9_778.cpk', fetched)
        self.assertFalse(list((self.work / 'lang' / 'cache' / 'story').rglob('*.cpk')))   # only the rows are kept
        manager.run('zh-Hans')                             # cached rows, converted, nothing downloaded again
        rows = members_of(self.native / 'common_lang/sd/event/77/Ver1_777.cpk')['777_event_text_sg.txt'].decode('utf-8')
        self.assertIn('500^<name=1>我是<br>被选中的！^', rows)
        self.assertEqual(fetched.count('common_lang/sd/event/77/Ver9_777.cpk'), 1)
        self.manager().run('en')
        self.assertEqual(members_of(self.native / 'common_lang/sd/event/77/Ver1_777.cpk')['777_event_text_sg.txt'], device)

    def test_story_table_fills_rows_no_retail_pack_has(self):
        # build-9 phones: event packs patched without the table, map packs recorded as unchanged (old scan file).
        event = ('600^<name=1>Hello<br>there.<wait=40>^^^^^^^^\n'
                 '601^Changed line^^^^^^^^\n').encode('utf-8')
        town = '700^Nice weather.^^^^^^^^\n'.encode('utf-8')
        retail = '600^<name=1>Hello there.<wait=40>^^^^^^^^\n'.encode('utf-8')   # Global never translated it
        self.write('common_lang/sd/event/78/Ver1_780.cpk', cpk([('780_event_text_sg.txt', event)]))
        self.write('common_lang/sd/map/78/Ver1_781.cpk', cpk([('781_map_text_sg.txt', town)]))
        self.archive['common_lang/sd/event/78/Ver9_780.cpk'] = cpk([('780_event_text_sg.txt', retail)])
        self.index['story'] = {'event/78/780.cpk': ['event/78/Ver9_780.cpk',
                                                    len(self.archive['common_lang/sd/event/78/Ver9_780.cpk'])]}
        table = {'event/78/780.cpk': {'780_event_text_sg.txt': {
                     '600': [language.plain_crc('<name=1>Hello there.<br>'), '<name=1>你好。<wait=40>'],
                     '601': [language.plain_crc('Original line'), '原本的台詞']}},
                 'map/78/781.cpk': {'781_map_text_sg.txt': {'700': [language.plain_crc('Nice weather.'), '天氣真好。']}}}
        path = Path(self.folder.name) / 'story_zh.json.gz'
        with unittest.mock.patch.object(language, 'STORY_TABLE_FILE', path):
            self.manager().run('zh-Hant')            # no table yet: nothing to translate
            journal_file = self.work / 'lang' / 'cpk' / 'common_lang/sd/event/78/Ver1_780.cpk.json'
            self.assertFalse(journal_file.exists())
            import gzip
            with gzip.open(path, 'wt', encoding='utf-8') as stream:
                json.dump(table, stream)
            manager = self.manager()
            manager.run('zh-Hant')
            rows = members_of(self.native / 'common_lang/sd/event/78/Ver1_780.cpk')['780_event_text_sg.txt'].decode('utf-8')
            self.assertIn('600^<name=1>你好。<wait=40>^', rows)
            self.assertIn('601^Changed line^', rows)        # the English it was translated from differs: kept
            town_rows = members_of(self.native / 'common_lang/sd/map/78/Ver1_781.cpk')['781_map_text_sg.txt']
            self.assertIn('700^天氣真好。^', town_rows.decode('utf-8'))
            # a pack patched by an older build (journal without the table version) is patched again
            journal = json.loads(journal_file.read_text(encoding='utf-8'))
            journal.pop('table')
            journal_file.write_text(json.dumps(journal), encoding='utf-8')
            self.manager().run('zh-Hans')
            rows = members_of(self.native / 'common_lang/sd/event/78/Ver1_780.cpk')['780_event_text_sg.txt'].decode('utf-8')
            self.assertIn('600^<name=1>你好。<wait=40>^', rows)
            self.assertIn('天气真好', members_of(self.native / 'common_lang/sd/map/78/Ver1_781.cpk')
                          ['781_map_text_sg.txt'].decode('utf-8'))
            self.manager().run('en')
            self.assertEqual(members_of(self.native / 'common_lang/sd/event/78/Ver1_780.cpk')['780_event_text_sg.txt'], event)
            self.assertEqual(members_of(self.native / 'common_lang/sd/map/78/Ver1_781.cpk')['781_map_text_sg.txt'], town)

    def test_downloads_run_together_and_failures_are_counted(self):
        manager = self.manager()
        calls = []

        def fetch(index, relative, target, size=None):
            calls.append(relative)
            if relative.startswith('zh/sd/'):
                raise OSError('offline')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.archive[relative])
        manager._fetch = fetch
        stats = manager.prepare('zh-Hant')
        self.assertEqual(stats['download_errors'], 1)
        self.assertEqual(stats['text_tables'], 1)
        self.assertEqual(len(calls), 2)
        manager.cancel = True
        with self.assertRaises(language.Cancelled):
            manager._fetch_many([('x', 'zh/sd/x', self.work / 'x', 1)], 'images')

    def test_simplified_chinese_converts_the_traditional_archive(self):
        rel = 'localized_texts/zh/Ver9_' + TOKEN + '.dat'
        self.archive[rel] = table(['K_1^Fire^雷電魔法', 'K_2^Mine^記憶體'])
        self.index['text']['zh'][TOKEN][1] = len(self.archive[rel])
        self.write('common_lang/sd/event/Ver1_300.cpk', cpk([('300_event_text_sg.txt',
                                                              '300^Thunder^雷電^x^x^x^x^x^x\n'.encode('utf-8'))]))
        manager = self.manager()
        manager.run('zh-Hant')
        manager.run('zh-Hans')   # same archive download, converted
        self.assertEqual(manager.state['active'], 'zh-Hans')
        self.assertEqual(texts((self.native / ('localized_texts/en/Ver3_' + TOKEN + '.dat')).read_bytes()),
                         ['K_1^雷电魔法^雷电魔法', 'K_2^内存^内存'])
        story = members_of(self.native / 'common_lang/sd/event/Ver1_300.cpk')['300_event_text_sg.txt']
        self.assertTrue(story.decode('utf-8').startswith('300^雷电^'))
        self.manager().run('en')
        self.assertEqual({k: v for k, v in self.tree().items() if 'Ver1_300' not in k},
                         {k: v for k, v in self.snapshot.items()})

    def test_text_overrides_replace_the_retail_row_and_reach_older_installs(self):
        rel = 'localized_texts/en/Ver3_' + TOKEN + '.dat'
        manager = self.manager()
        manager.run('zh-Hant')   # an install from before the override: the retail row
        self.assertEqual(texts((self.native / rel).read_bytes()), ['K_1^火焰^火焰', 'K_2^地雷^地雷'])
        overrides = {TOKEN: {'K_2': {'zh-Hant': '請到系統設定切換', 'fr': 'Voir System Settings'}}}
        with unittest.mock.patch.dict(language.TEXT_OVERRIDES, overrides, clear=True):
            self.assertEqual(language.text_overrides('zh-Hans', TOKEN), {'K_2': '请到系统设置切换'})
            self.assertEqual(language.text_overrides('ko', TOKEN), {})
            self.manager().run('zh-Hant')   # the boot refresh after the update merges the table again
            self.assertEqual(texts((self.native / rel).read_bytes()), ['K_1^火焰^火焰', 'K_2^請到系統設定切換^請到系統設定切換'])
            before = self.tree()
            self.manager().run('zh-Hant')   # and only once
            self.assertEqual(self.tree(), before)
            self.manager().run('zh-Hans')
            self.assertEqual(texts((self.native / rel).read_bytes())[1], 'K_2^请到系统设置切换^请到系统设置切换')
            self.manager().run('en')
        self.assertEqual(self.tree(), self.snapshot)
        self.assertFalse(any((self.work / 'lang' / 'backup').rglob('*.*')))

    def test_data_update_over_an_applied_file(self):
        manager = self.manager()
        manager.run('zh-Hant')
        # The updater writes a new English table over ours (same name, new content).
        updated = table(['K_1^Fire!^Fire!', 'K_2^Mine^Mine'])
        target = self.native / ('localized_texts/en/Ver3_' + TOKEN + '.dat')
        temp = target.with_name('x.installing')
        temp.write_bytes(updated)
        os.replace(temp, target)
        manager = self.manager()
        self.assertTrue(manager.recover())
        manager.run('zh-Hant')
        self.assertEqual(texts(target.read_bytes()), ['K_1^Fire!^Fire!', 'K_2^地雷^地雷'])
        manager.run('en')
        self.assertEqual(target.read_bytes(), updated)

    def test_interrupted_apply_is_recovered(self):
        manager = self.manager()
        manager.prepare('zh-Hant')
        # Crash right after moving the original aside, before linking the prepared file.
        rel = 'en/sd/area/Ver2_area1.cpk'
        backup = self.work / 'lang' / 'backup' / rel
        backup.parent.mkdir(parents=True, exist_ok=True)
        os.replace(self.native / rel, backup)
        self.manager().recover()
        self.assertEqual(self.tree(), self.snapshot)

    def test_missing_target_gets_its_original_back(self):
        manager = self.manager()
        manager.run('zh-Hant')
        (self.native / 'en/sd/area/Ver2_area1.cpk').unlink()
        self.manager().recover()
        self.assertEqual((self.native / 'en/sd/area/Ver2_area1.cpk').read_bytes(), b'english area art')

    def test_unidentified_backup_is_kept_aside(self):
        rel = 'en/sd/area/Ver2_area1.cpk'
        backup = self.work / 'lang' / 'backup' / rel
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(b'older english')
        self.manager().recover()
        self.assertEqual((self.native / rel).read_bytes(), b'english area art')
        self.assertEqual((self.work / 'lang' / 'orphans' / rel).read_bytes(), b'older english')

    def test_story_pack_replaced_by_update_is_left_alone(self):
        manager = self.manager()
        manager.run('zh-Hant')
        pack = self.native / 'common_lang/sd/event/Ver1_100.cpk'
        fresh = cpk([('100_event_text_sg.txt', SG), ('extra.png', b'new')])
        temp = pack.with_name('x.installing')
        temp.write_bytes(fresh)
        os.replace(temp, pack)
        self.manager().run('en')
        self.assertEqual(pack.read_bytes(), fresh)

    def test_unknown_language_is_rejected(self):
        with self.assertRaises(ValueError):
            self.manager().start('xx')


class FakeHandler:
    def __init__(self, command, body=b'', address='127.0.0.1', path='/api/language'):
        import io
        self.command, self.client_address, self.path = command, (address, 1), path
        self.headers = {'Content-Length': str(len(body))}
        self.rfile, self.wfile = io.BytesIO(body), io.BytesIO()
        self.code = None

    def send_response(self, code):
        self.code = code

    def send_header(self, *_):
        pass

    def end_headers(self):
        pass

    def reply(self):
        return json.loads(self.wfile.getvalue())


class HttpTests(unittest.TestCase):
    def tearDown(self):
        language.MANAGER = None

    def test_page(self):
        handler = FakeHandler('GET', path='/language')
        language.handle_http(handler)
        self.assertEqual(handler.code, 200)
        self.assertIn(b'/api/language', handler.wfile.getvalue())

    def test_status_and_errors(self):
        language.MANAGER = None
        handler = FakeHandler('GET')
        language.handle_http(handler)
        self.assertEqual((handler.code, handler.reply()['available']), (200, False))
        with tempfile.TemporaryDirectory() as folder:
            language.MANAGER = language.LanguageManager(folder, folder, keys={}, index={})
            handler = FakeHandler('GET')
            language.handle_http(handler)
            reply = handler.reply()
            self.assertEqual((reply['active'], reply['busy']), ('en', False))
            self.assertIn('zh-Hant', [row['code'] for row in reply['languages']])
            handler = FakeHandler('POST', json.dumps({'action': 'set', 'language': 'xx'}).encode())
            language.handle_http(handler)
            self.assertEqual(handler.code, 400)
            handler = FakeHandler('GET', address='10.0.0.2')
            language.handle_http(handler)
            self.assertEqual(handler.code, 400)


class DeviceLibraryTests(unittest.TestCase):
    """libgame.so is found from the process memory map, extracted or still inside the APK."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(setattr, language, 'PROC_MAPS', language.PROC_MAPS)
        os.environ.pop('FFBE_LIBGAME', None)
        self.app = self.folder / 'data' / 'app' / 'pkg-1'
        self.app.mkdir(parents=True)
        self.apk = self.app / 'base.apk'
        import zipfile
        with zipfile.ZipFile(self.apk, 'w') as archive:
            archive.writestr('lib/arm64-v8a/libgame.so', b'from-apk')
        language.PROC_MAPS = str(self.folder / 'maps')

    def maps(self, *paths):
        Path(language.PROC_MAPS).write_text(''.join(
            f'7000000000-7000001000 r--p 00000000 fd:01 {n} {p}\n' for n, p in enumerate(paths)), encoding='utf-8')

    def test_library_inside_the_apk(self):
        with unittest.mock.patch.object(language, '_app_paths', return_value=([], [self.apk])):
            self.assertEqual(language._device_libgame(), b'from-apk')

    def test_extracted_library_wins(self):
        (self.app / 'lib' / 'arm64').mkdir(parents=True)
        (self.app / 'lib' / 'arm64' / 'libgame.so').write_bytes(b'extracted')
        libraries = [self.app / 'lib' / 'arm64' / 'libgame.so']
        with unittest.mock.patch.object(language, '_app_paths', return_value=(libraries, [self.apk])):
            self.assertEqual(language._device_libgame(), b'extracted')

    def test_maps_parsing(self):
        self.maps('/data/app/pkg-1/base.apk', '/data/app/pkg-1/lib/arm64/libgame.so', '/system/framework/x.apk')
        libraries, apks = language._app_paths()
        self.assertEqual(apks, [Path('/data/app/pkg-1/base.apk')])
        self.assertEqual(libraries[0], Path('/data/app/pkg-1/lib/arm64/libgame.so'))
        self.assertIn(Path('/data/app/pkg-1/lib/arm/libgame.so'), libraries)

    def test_nothing_found(self):
        self.maps()
        with self.assertRaises(FileNotFoundError):
            language._device_libgame()


class SettingsPageTests(unittest.TestCase):
    V2 = ('<html><body><div class="container"><div class="view on" id="v-root"></div></div>'
          '<script>function go(n) {}</script></body></html>')

    def test_category_is_added_to_the_app_settings_page(self):
        page = language.inject_settings(self.V2)
        self.assertIn("view.id = 'v-language'", page)
        self.assertLess(page.index('v-language'), page.index('</body>'))
        self.assertEqual(language.inject_settings(page), page)   # only once

    def test_other_pages_are_unchanged(self):
        old = '<html><body><header></header></body></html>'
        self.assertEqual(language.inject_settings(old), old)
        self.assertIsNone(language.inject_settings(None))   # never raises

    def test_build_hook_matches_both_settings_servers(self):
        import importlib.util
        script = Path(__file__).resolve().parents[2] / 'scripts/build_language_apk.py'
        spec = importlib.util.spec_from_file_location('build_language_apk', script)
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        for name in ('get_page_html', 'get_settings_html'):
            line = f"            content = {name}().encode('utf-8')\n"
            patched = build.SETTINGS_LINE.sub(lambda m: build.SETTINGS_HOOK.format(**m.groupdict()), line)
            self.assertEqual(patched.split('#')[0].rstrip(),
                             f"            content = __import__('exvius_language').inject_settings({name}())"
                             ".encode('utf-8')")


class ServerTextTests(unittest.TestCase):
    """Announcements and mail written by the server, translated on the way out while 繁體中文 is active."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        index = {'text': {'zh': {'sZE3Lhgj': ['Ver1_sZE3Lhgj.dat', 0]}}, 'sd': {}, 'en_sd': {}}
        self.manager = language.LanguageManager(self.tmp / 'files', self.tmp / 'work', keys={}, index=index)
        cache = self.manager.work / 'cache' / 'zh'
        cache.mkdir(parents=True)
        rows = ['MST_UNIT_NAME_1^Kefka^凱夫卡', 'MST_UNIT_NAME_2^Golbez^高貝扎', 'MST_UNIT_NAME_3^Chizuru^千鶴']
        with unittest.mock.patch.object(sys.modules[__name__], 'KEY', language.NAME_TABLES['sZE3Lhgj']):
            (cache / 'Ver1_sZE3Lhgj.dat').write_bytes(table(rows))
        self.manager.state['active'] = 'zh-Hant'
        patcher = unittest.mock.patch.object(language, 'MANAGER', self.manager)
        patcher.start()
        self.addCleanup(patcher.stop)
        language._SERVER_TEXT.clear()
        self.addCleanup(language._SERVER_TEXT.clear)

    def test_banner_lines_use_the_game_names(self):
        text = language.server_text()
        self.assertEqual(text.line('Kefka, Golbez, Chizuru Featured Summon'), '凱夫卡、高貝扎、千鶴 精選召喚')
        self.assertEqual(text.line('Kefka: 5★ 0.135% / 4★ 2.565%.'), '凱夫卡：5★ 0.135% / 4★ 2.565%。')
        self.assertEqual(text.line('Cost: 500 Lapis for 1 summon, or 5,000 Lapis for 11 summons.'),
                         '消耗：單次召喚 500 寶石，11連召喚 5,000 寶石。')
        self.assertEqual(text.line('Live from July 8, 2016 until the next featured summon.'),
                         '開放期間：2016年7月8日起，至下一個精選召喚開始為止。')
        self.assertEqual(text.line('Daily Login Lapis'), '每日登入寶石')
        self.assertEqual(text.line('Nobody, Kefka Featured Summon'), 'Nobody, Kefka Featured Summon')   # all or nothing

    def test_reply_is_translated_without_touching_the_original(self):
        caption = json.dumps({'en': 'Kefka, Golbez, Chizuru Featured Summon'})
        spec = {'tN8f0PSB': [{'td06MKEX': '930000001', '15Y3fBmF': caption}],
                'qja26wHb': [{'fbcj5Aq9': 'Daily Login Lapis', 'Wk1v6upb': 'Event Gift'},
                             {'fbcj5Aq9': 'SG_DAILY_LOGIN_TITLE', 'Wk1v6upb': '3'},
                             {'fbcj5Aq9': 'Adventurer Rewards', 'Wk1v6upb': '12'}]}
        before = json.dumps(spec, sort_keys=True)
        out = language.reply_hook(spec, 'CQ4jTm2F')
        self.assertEqual(json.dumps(spec, sort_keys=True), before)   # authored replies are shared objects
        title = json.loads(out['tN8f0PSB'][0]['15Y3fBmF'])
        self.assertEqual(title, {'en': '凱夫卡、高貝扎、千鶴 精選召喚', 'zh': '凱夫卡、高貝扎、千鶴 精選召喚'})
        self.assertEqual(out['qja26wHb'][0], {'fbcj5Aq9': '每日登入寶石', 'Wk1v6upb': '活動禮物'})
        self.assertEqual(out['qja26wHb'][1], spec['qja26wHb'][1])   # the client's own key and day number
        self.assertEqual(out['qja26wHb'][2], {'fbcj5Aq9': '冒險者獎勵', 'Wk1v6upb': '12'})

    def test_other_languages_and_bad_replies_are_left_alone(self):
        spec = {'qja26wHb': [{'fbcj5Aq9': 'Daily Login Lapis'}]}
        self.manager.state['active'] = 'ko'
        self.assertIs(language.reply_hook(spec, 'KQHpi0D7'), spec)
        self.manager.state['active'] = 'zh-Hant'
        self.assertEqual(language.reply_hook('raw', 'x'), 'raw')
        broken = {'tN8f0PSB': [{'15Y3fBmF': 'not json'}, 'odd']}
        self.assertEqual(language.reply_hook(broken, 'x'), broken)

    def test_notice_page_text_is_translated(self):
        module = type(sys)('forever_notices')
        module._page = lambda entry: '|'.join(entry.get('text') or [])
        with unittest.mock.patch.dict(sys.modules, {'forever_notices': module}):
            language.reply_hook({'R17unt2e': [{'15Y3fBmF': json.dumps({'en': 'Event Gift'})}]}, 'CQ4jTm2F')
            self.assertEqual(module._page({'text': ['Featured units: Kefka, Golbez.', 'Hello']}),
                             '精選角色：凱夫卡、高貝扎。|Hello')
            patched = module._page
            language.reply_hook({'R17unt2e': [{'15Y3fBmF': '{}'}]}, 'CQ4jTm2F')
            self.assertIs(module._page, patched)   # wrapped once

    def test_banner_names_translate_piece_by_piece(self):
        text = language.server_text()
        self.assertEqual(text.line('Summer 2018 — Kefka & Golbez', True), '2018 夏日 — 凱夫卡＆高貝扎')
        self.assertEqual(text.line('Kefka (Unknown) Step-Up', True), '凱夫卡（Unknown）階段召喚')
        self.assertEqual(text.line('Kefka (Unknown) Step-Up'), 'Kefka (Unknown) Step-Up')   # whole or nothing
        self.assertEqual(text.line('Rename'), '重新命名')
        self.assertEqual(text.line('Banner 3 of 120'), '第 3 個卡池（共 120 個）')
        self.assertEqual(text.line('2016-07-08 · Kefka, Golbez Featured Summon'), '2016-07-08 · 凱夫卡、高貝扎 精選召喚')
        self.assertEqual(text.line('11 draws. Cost: 5000 lapis.'), '11 抽。消耗：5000 寶石。')
        self.assertEqual(text.line('Apr 2018 — Final Fantasy Brave Exvius, Dragon Quest, Final Fantasy X'),
                         '2018年4月 — FFBE、勇者鬥惡龍、FF X')
        self.assertEqual(text.line('7★ Release Special Part 12'), '★7 解放特別篇 第 12 彈')
        self.assertEqual(text.line("International Women's Day (Batch 2)"), '國際婦女節（第 2 批）')
        self.assertEqual(text.line('Kefka Arrives!'), '凱夫卡登場！')
        self.assertEqual(text.line('5★ TYPE SUMMON (Magic/Tank Type)'), '★5 類型召喚（魔法／坦克型）')

    def test_app_pages_are_translated_and_get_the_script(self):
        page = ('<html><head><title>Summon Rates</title><style>p{color:red}</style></head><body>'
                '<h1>Settings &amp; more</h1><button title="Remove unit">Rename</button>'
                '<input placeholder="Access key"><script>var s = "Rename";</script><p>Kefka</p>'
                '<p>Players own this text</p></body></html>')
        out = language.localize_page(page)
        self.assertIn('<title>召喚機率</title>', out)
        self.assertIn('title="移除兵員">重新命名</button>', out)
        self.assertIn('placeholder="存取金鑰"', out)
        self.assertIn('var s = "Rename";', out)            # scripts are left alone
        self.assertIn('<p>凱夫卡</p>', out)
        self.assertIn('<p>Players own this text</p>', out)
        self.assertIn('<h1>Settings &amp; more</h1>', out)
        self.assertEqual(out.count('id="lg-i18n"'), 1)
        self.assertEqual(language.localize_page(out), out)
        self.manager.state['active'] = 'en'
        self.assertEqual(language.localize_page(page), page)

    def test_page_script_lookups(self):
        import urllib.parse
        query = urllib.parse.quote(json.dumps(['Rename', 'Nothing here', '重新命名']))
        handler = FakeHandler('GET', path='/api/language?t=' + query)
        language.handle_http(handler)
        self.assertEqual(handler.reply()['translations'], {'Rename': '重新命名'})

    def test_archive_menus_are_translated(self):
        module = type(sys)('android_game')
        module.summon_archive = lambda game, selection='': json.dumps(
            {'groups': [{'id': 'season1', 'label': 'Season 1'}], 'names': {'1': 'Kefka Featured Summon'},
             'explanations': {'1': 'Summon 11 reward(s). The button shows the cost. See Drop Rates for the reward list.'},
             'custom_target_name': 'Select in Drop Rates (Locked)'})
        with unittest.mock.patch.dict(sys.modules, {'android_game': module}):
            language._patch_menus()
            language._patch_menus()   # wrapped once
            result = json.loads(module.summon_archive(None))
        self.assertEqual(result['groups'][0], {'id': 'season1', 'label': '第 1 季'})
        self.assertEqual(result['names'], {'1': '凱夫卡 精選召喚'})
        self.assertTrue(result['explanations']['1'].startswith('召喚 11 個報酬'))
        self.assertEqual(result['custom_target_name'], '在「出現機率」中選擇（未設定）')

    def test_simplifier_phrases_characters_and_terms(self):
        convert = language.Simplifier(terms={'赛菲罗斯': '萨菲罗斯'})
        self.assertEqual(convert('這個軟體的記憶體不夠'), '这个软件的内存不够')
        self.assertEqual(convert('賽菲羅斯登場！'), '萨菲罗斯登场！')
        self.assertEqual(convert('ABC 123'), 'ABC 123')

    def test_simplified_server_text(self):
        self.manager.state['active'] = 'zh-Hans'
        text = language.server_text()
        self.assertEqual(text.line('Kefka, Golbez, Chizuru Featured Summon'), '凯夫卡、高贝扎、千鹤 精选召唤')
        self.assertEqual(text.line('Live from July 8, 2016 until the next featured summon.'),
                         '开放期间：2016年7月8日起，至下一个精选召唤开始为止。')
        self.assertEqual(text.line('Rename'), '重命名')   # mainland wording (Taiwan: 重新命名)
        terms = language.ui_text('zh-Hans-terms')
        self.assertNotIn('_note', terms)
        self.assertEqual(language.converter('zh-Hans')('賽菲羅斯與塞西爾'), '萨菲罗斯与赛西尔')

    def test_build_hook_follows_the_reply_chain(self):
        import importlib.util
        script = Path(__file__).resolve().parents[2] / 'scripts/build_language_apk.py'
        spec = importlib.util.spec_from_file_location('build_language_apk', script)
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        source = ("        if missing_battle is None:\n"
                  "            spec = reply_pipeline(spec, reply_id=reply_id, plaintext=plaintext,\n"
                  "                                  mid=None if menu_resource else mid, spec_key=spec_key)\n"
                  "        body = spec\n")
        self.assertEqual(len(build.REPLY_LINE.findall(source)), 1)
        patched = build.REPLY_LINE.sub(lambda m: m.group(0) + build.REPLY_HOOK.format(i=m['i']), source)
        self.assertIn("spec_key)\n            spec = __import__('exvius_language').reply_hook(spec, reply_id)", patched)
        import textwrap
        compile(textwrap.dedent(patched), 'x', 'exec')


if __name__ == '__main__':
    unittest.main()
