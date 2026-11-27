"""Step 8. content/story_zh.json.gz: official map/reworded rows, speaker names from the glossary, machine translations."""
import gzip, json, collections
from common import L, WORK, GLOSSARY, TABLE

data = json.load(open(WORK / 'rows.json', encoding='utf-8'))
gloss = json.load(open(GLOSSARY, encoding='utf-8'))
idx = json.load(open(WORK / 'batches' / 'index.json', encoding='utf-8'))
uid = {(en, ja): n for n, (en, ja) in enumerate(idx['order'])}
mt = {int(k): v for k, v in json.load(open(WORK / 'translations.json', encoding='utf-8')).items()}

table, stats = {}, collections.Counter()


def put(key, member, rid, en, zh):
    table.setdefault(key, {}).setdefault(member, {})[rid] = [L.plain_crc(en), zh]


for key, members in data['official'].items():
    for member, rows in members.items():
        for rid, (en, zh) in rows.items():
            put(key, member, rid, en, zh)
            stats['official'] += 1
for r in data['mt']:
    if r['teller']:
        zh = gloss.get(L._plain(r['en']))
        if zh:
            # keep the row's own tags around the name
            put(r['key'], r['member'], r['id'], r['en'], r['en'].replace(L._plain(r['en']), zh))
            stats['teller'] += 1
        else:
            stats['teller_missing'] += 1
        continue
    n = uid.get((r['en'], r['ja']))
    if n is not None and n in mt:
        put(r['key'], r['member'], r['id'], r['en'], mt[n])
        stats['mt'] += 1
    else:
        stats['mt_missing'] += 1
print(dict(stats))
target = TABLE
raw = json.dumps(table, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
with gzip.GzipFile(target, 'wb', compresslevel=9, mtime=0) as stream:
    stream.write(raw)
print('raw', len(raw) // 1024, 'KB  gz', target.stat().st_size // 1024, 'KB')
