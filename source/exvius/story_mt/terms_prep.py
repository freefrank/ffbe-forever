"""Step 5a. Term batches for the glossary pass: each candidate with official EN/ZH lines that use it and MT lines (EN + JA)."""
import json, re, collections, glob
from common import L, WORK

HAN = re.compile('[\u3400-\u9fff]')
cands = json.load(open(WORK / 'term_candidates.json', encoding='utf-8'))
rows = json.load(open(WORK / 'rows.json', encoding='utf-8'))['mt']
WORD = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
official = json.load(open(WORK / 'gloss_official.json', encoding='utf-8'))
have = {t for t, _ in cands}
speakers = collections.Counter(L._plain(r['en']) for r in rows if r['teller'])
for name, n in speakers.most_common():   # speaker names the retail tellers do not translate
    if name and name not in official and name not in have:
        cands.append((name, n))
        have.add(name)

# official pairs, indexed by word
pairs, by_word = [], collections.defaultdict(list)
for f in glob.glob(str(WORK / 'retail' / '**' / '*.json'), recursive=True):
    for member, rr in json.load(open(f, encoding='utf-8')).items():
        for rid, cells in rr.items():
            if len(cells) > 1 and L._usable(cells[1], cells[0]) and HAN.search(cells[1]):
                en, zh = L._plain(cells[0]), L._plain(cells[1])
                if 8 <= len(en) <= 220:
                    n = len(pairs)
                    pairs.append((en, zh))
                    for w in set(WORD.findall(en)):
                        by_word[w].append(n)
mt_by_word = collections.defaultdict(list)
seen = set()
for r in rows:
    en = L._plain(r['en'])
    if en in seen:
        continue
    seen.add(en)
    n = len(seen)
    for w in set(WORD.findall(en)):
        mt_by_word[w].append((en, L._plain(r['ja'])))

out = []
for term, count in cands:
    pat = re.compile(r'(?<![A-Za-z])' + re.escape(term) + r'(?![a-z])')
    first = term.split()[0]
    off = [pairs[i] for i in by_word.get(first, [])[:4000] if pat.search(pairs[i][0])][:3]
    mt = [x for x in mt_by_word.get(first, []) if pat.search(x[0])]
    mt = sorted(mt, key=lambda x: (not x[1], len(x[0])))[:2]
    out.append({'term': term, 'count': count, 'official': off, 'context': mt})
print(len(out), 'with official examples', sum(1 for o in out if o['official']))

(WORK / 'terms').mkdir(exist_ok=True)
SIZE = 50
batches = [out[i:i + SIZE] for i in range(0, len(out), SIZE)]
for n, batch in enumerate(batches):
    lines = []
    for k, o in enumerate(batch):
        lines.append(f'### {k}\t{o["term"]}')
        for en, zh in o['official']:
            lines.append(f'OFFICIAL EN: {en}\nOFFICIAL ZH: {zh}')
        for en, ja in o['context']:
            lines.append(f'CONTEXT EN: {en}' + (f'\nCONTEXT JA: {ja}' if ja else ''))
    (WORK / 'terms' / f'{n:03d}.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
print('batches', len(batches))
