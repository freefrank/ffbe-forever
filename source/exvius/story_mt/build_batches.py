"""Step 6a. Translation batches: unique (English, Japanese) lines in scene order, ~80 per batch, each with the glossary
entries that occur in it. Writes batches/NNNN.txt and batches/index.json ({batch: [unique ids]})."""
import json, re, sys, collections
from common import L, WORK, GLOSSARY

SIZE = int(sys.argv[1]) if len(sys.argv) > 1 else 80
rows = json.load(open(WORK / 'rows.json', encoding='utf-8'))['mt']
gloss = json.load(open(GLOSSARY, encoding='utf-8'))   # merged: official + term pass
terms = sorted(gloss, key=len, reverse=True)
first = collections.defaultdict(list)
for t in terms:
    first[t.split()[0]].append(t)
WORD = re.compile(r"[A-Za-z][A-Za-z'’\-]*")

unique, order = {}, []
for r in rows:
    if r['teller']:
        continue   # speaker names come from the glossary
    k = (r['en'], r['ja'])
    if k not in unique:
        unique[k] = len(order)
        order.append(k)
print('unique lines', len(order))
out = WORK / 'batches'
out.mkdir(exist_ok=True)
index = {}
for b in range(0, len(order), SIZE):
    chunk = order[b:b + SIZE]
    lines, used = [], {}
    for n, (en, ja) in enumerate(chunk):
        lines.append(f'### {n}\nEN: {en}' + (f'\nJA: {ja}' if ja else ''))
        plain = L._plain(en)
        for w in set(WORD.findall(plain)):
            for t in first.get(w, ()):
                if t not in used and re.search(r'(?<![A-Za-z])' + re.escape(t) + r'(?![a-z])', plain):
                    used[t] = gloss[t]
    name = f'{b // SIZE:04d}'
    head = ['GLOSSARY (use these renderings exactly):'] + [f'{t} => {z}' for t, z in sorted(used.items())] + ['']
    (out / f'{name}.txt').write_text('\n'.join(head + lines) + '\n', encoding='utf-8')
    index[name] = list(range(b, b + len(chunk)))
json.dump({'order': order, 'batches': index}, open(out / 'index.json', 'w', encoding='utf-8'), ensure_ascii=False)
print('batches', len(index))
