"""Step 5c. glossary.json = official names + the term pass (terms_out/NNN.txt: `index<TAB>rendering`, `-` = not a name)."""
import json, re
from common import WORK, GLOSSARY

gloss = json.load(open(WORK / 'gloss_official.json', encoding='utf-8'))
HAN = re.compile('[㐀-鿿]')
added = skipped = missing = 0
for f in sorted((WORK / 'terms').glob('*.txt')):
    terms = {}
    for line in f.read_text(encoding='utf-8').splitlines():
        m = re.match(r'### (\d+)\t(.*)$', line)
        if m:
            terms[int(m[1])] = m[2]
    out = WORK / 'terms_out' / f.name
    got = {}
    if out.is_file():
        for line in out.read_text(encoding='utf-8').splitlines():
            m = re.match(r'^\s*(\d+)\s*\t\s*(.*?)\s*$', line)
            if m:
                got[int(m[1])] = m[2]
    for n, term in terms.items():
        zh = got.get(n)
        if zh is None:
            missing += 1
        elif zh == '-' or not HAN.search(zh) or re.search('[A-Za-z]{2}', zh):
            skipped += 1
        elif term.endswith(("'", '’')) or term.startswith('the '):
            skipped += 1
        elif term not in gloss:
            gloss[term] = zh
            added += 1
PLACE = {'Isle': '島', 'Island': '島', 'Islands': '群島', 'Isles': '群島', 'Tower': '塔', 'Castle': '城',
         'Village': '村', 'Town': '鎮', 'Kingdom': '王國', 'Empire': '帝國', 'Ruins': '遺跡', 'Forest': '森林',
         'Cave': '洞窟', 'Temple': '神殿', 'Shrine': '神殿', 'Port': '港', 'Desert': '沙漠', 'Mountains': '山脈',
         'Plains': '平原', 'Volcano': '火山', 'Lake': '湖', 'Fortress': '要塞', 'Mines': '礦山', 'Woods': '森林'}
derived = {}
for term, zh in list(gloss.items()):
    words = term.split()
    if len(words) == 2 and words[1] in PLACE and zh.endswith(PLACE[words[1]]) and len(zh) > len(PLACE[words[1]]) + 1:
        derived.setdefault(words[0], set()).add(zh[:-len(PLACE[words[1]])])
added_places = 0
for name, options in derived.items():
    if name not in gloss and len(options) == 1:   # e.g. Kolobos from Kolobos Isle
        gloss[name] = options.pop()
        added_places += 1
print('place names derived', added_places)
SUFFIX = {'-chan': '醬', '-kun': '君', '-sama': '大人', '-san': ''}
for term in list(gloss):
    for suffix, zh in SUFFIX.items():
        base = term[:-len(suffix)]
        if term.endswith(suffix) and base in gloss:
            gloss[term] = gloss[base] + zh   # honorifics follow the name's own rendering
print('glossary', len(gloss), 'added', added, 'not names', skipped, 'missing', missing)
json.dump(gloss, open(GLOSSARY, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
