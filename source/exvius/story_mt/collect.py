"""Step 3. Rows that stay English after the device's retail fill, split into: official (map rows the retail copy translates,
shipped as is) and mt (no official translation anywhere). Also the speaker-name glossary from retail teller rows."""
import json, re, collections
from common import L, WORK

scan = json.load(open(WORK / 'scan.json', encoding='utf-8'))
COL = 1   # zh in cells-after-id
HAN = re.compile('[\u3400-\u9fff]')

retail_cache = {}
STORIES = json.loads(L.INDEX_FILE.read_text(encoding='utf-8'))['story']
NAMETAGS = re.compile(r'<(name(?:_npc)?=[^>]*)>')
COMMAND = re.compile(r'^[a-z_]+$')


def retail(key):
    if key not in retail_cache:
        f = WORK / 'retail' / (key + '.json')
        if key in STORIES and not f.is_file():
            raise SystemExit(f'retail copy of {key} missing: rerun fetch_retail.py')
        retail_cache[key] = L._read_json(f) if f.is_file() else None
    return retail_cache[key]


official, mt = {}, []
stats = collections.Counter()
tellers = collections.defaultdict(collections.Counter)
for path, members in scan.items():
    if not isinstance(members, dict) or 'error' in members:
        stats['pack_error'] += 1
        continue
    rel = path.split('native/', 1)[1]
    sub = rel.split('/', 2)[2]
    key = L.LanguageManager.story_key(rel)
    is_event = bool(L.LanguageManager.STORY_DIRS.match(sub))
    copy = retail(key) or {}
    for member, rows in members.items():
        rrows = copy.get(member, {})
        if 'teller' in member:
            for rid, cells in rrows.items():
                if len(cells) > COL and L._usable(cells[COL], cells[0]) and HAN.search(cells[COL]):
                    tellers[L._norm(cells[0])][cells[COL].strip()] += 1
        for rid, kind, en, zh in rows:
            if kind == 'zh' or not re.search('[A-Za-z]{2}', L.TAG.sub('', en)):
                continue
            if COMMAND.match(L._plain(en)):
                stats['command'] += 1
                continue
            r = rrows.get(rid)
            if r and len(r) > COL and L._usable(r[COL], r[0]) and L._plain(r[0]) != L._plain(en)                     and NAMETAGS.findall(r[0]) == NAMETAGS.findall(en):
                # the same line reworded (the Memorial English was translated from the Japanese again)
                official.setdefault(key, {}).setdefault(member, {})[rid] = [en, r[COL]]
                stats['reworded_official'] += 1
                continue
            if r and len(r) > COL and L._plain(r[0]) == L._plain(en) and L._usable(r[COL], r[0]):
                if is_event:
                    stats['event_filled'] += 1
                else:
                    official.setdefault(key, {}).setdefault(member, {})[rid] = [en, r[COL]]
                    stats['map_official'] += 1
                continue
            src = zh if L.KANA.search(zh) else ''
            mt.append({'key': key, 'member': member, 'id': rid, 'en': en, 'ja': src,
                       'kind': 'event' if is_event else 'map', 'teller': 'teller' in member,
                       'retail': bool(copy)})
            stats[('event' if is_event else 'map') + ('_mt_retail' if copy else '_mt_noretail')] += 1

uniq = {}
for row in mt:
    uniq.setdefault((row['en'], row['ja']), []).append(row)
print(dict(stats))
print('mt rows', len(mt), 'unique', len(uniq), 'chars', sum(len(L.TAG.sub('', e)) for e, j in uniq))
tags = collections.Counter(t for (e, j) in uniq for t in re.findall(r'<([a-z_]+)', e))
print('tags', tags.most_common(30))
teller_names = {en: c.most_common(1)[0][0] for en, c in tellers.items()}
print('teller names', len(teller_names))
json.dump({'official': official, 'mt': mt}, open(WORK / 'rows.json', 'w', encoding='utf-8'), ensure_ascii=False)
json.dump(teller_names, open(WORK / 'teller_names.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
