"""Check 2. Patch real phone packs with the shipped table + retail fill, read them back, restore, compare bytes."""
import hashlib, re, shutil, tempfile
from pathlib import Path
from common import L, WORK

SRC = WORK / 'e2e' / 'native'
HAN = re.compile('[\u3400-\u9fff]')
with tempfile.TemporaryDirectory() as tmp:
    native = Path(tmp) / 'files'
    shutil.copytree(SRC, native)
    packs = sorted(native.rglob('*.cpk'))
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in packs}
    m = L.LanguageManager(native, Path(tmp) / 'work')
    for code in ('zh-Hant', 'zh-Hans'):
        m.patch_story(code, L.LANGUAGES[code]['column'])
        print(code, 'story packs', m.state['story_packs'])
        for p in packs:
            with open(p, 'rb') as s:
                members = L.read_sg_members(s)
            zh = en = 0
            sample = None
            for name, data in members.items():
                for rid, cells in L.sg_rows(data).items():
                    if not re.search('[A-Za-z]{2}', L.TAG.sub('', cells[0])) and not HAN.search(cells[0]):
                        continue
                    if HAN.search(cells[0]):
                        zh += 1
                        sample = sample or cells[0][:60]
                    else:
                        en += 1
            print(' ', p.relative_to(native).as_posix(), 'zh', zh, 'en', en, sample)
    m.state['active'] = 'zh-Hans'
    m.revert() if hasattr(m, 'revert') else None
    for p in packs:
        print('restored' if hashlib.sha256(p.read_bytes()).hexdigest() == before[p] else 'CHANGED', p.name)
