"""Step 6d. One more batch (batches/retryN.txt) with the rows failed.json lists, for another translation run.
Prints the batch name to pass to wf_translate.js; run validate.py again afterwards."""
import json, re
from common import L, WORK, GLOSSARY

idx_path = WORK / 'batches' / 'index.json'
idx = json.load(open(idx_path, encoding='utf-8'))
order = idx['order']
failed = [int(k) for k in json.load(open(WORK / 'failed.json', encoding='utf-8'))]
if not failed:
    raise SystemExit('nothing to retry')
gloss = json.load(open(GLOSSARY, encoding='utf-8'))
used = {}
for uid in failed:
    plain = L._plain(order[uid][0])
    for term, zh in gloss.items():
        if len(term) > 3 and re.search(r'(?<![A-Za-z])' + re.escape(term) + r'(?![a-z])', plain):
            used[term] = zh
lines = ['GLOSSARY (use these renderings exactly):'] + [f'{t} => {z}' for t, z in sorted(used.items())] + ['']
for n, uid in enumerate(failed):
    en, ja = order[uid]
    lines.append(f'### {n}\nEN: {en}' + (f'\nJA: {ja}' if ja else ''))
n = 1
while f'retry{n}' in idx['batches'] or (WORK / 'out' / f'retry{n}.txt').exists() \
        or (WORK / 'batches' / f'retry{n}.txt').exists():   # never pair a batch with an older run's output
    n += 1
name = f'retry{n}'
(WORK / 'batches' / f'{name}.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
idx['batches'][name] = failed
json.dump(idx, open(idx_path, 'w', encoding='utf-8'), ensure_ascii=False)
print(name, len(failed), 'rows')
