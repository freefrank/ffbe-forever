"""Check 1. Copy a few of the phone's story packs (data packs) into work/e2e/native for an end-to-end patch test."""
import zipfile, shutil
import scan as S
from common import WORK

WANT = {'native/common_lang/sd/map/11/Ver25_111030100.cpk', 'native/common_lang/sd/event/41/Ver21_141010201.cpk',
        'native/common_lang/sd/event4/SPR59'}
OUT = WORK / 'e2e'
for pack in ('data-002', 'data-003', 'data-004', 'data-005', 'data-006'):
    z = zipfile.ZipFile(S.Remote(S.URLS[pack]))
    for info in z.infolist():
        name = info.filename
        hit = name in WANT or (name.startswith('native/common_lang/sd/event4/SPR59/') and name.endswith('.cpk')
                               and not any(p.parent.name == 'SPR59' for p in OUT.rglob('*.cpk')))
        if hit:
            target = OUT / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, 'wb') as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            print(pack, name, info.file_size, flush=True)
