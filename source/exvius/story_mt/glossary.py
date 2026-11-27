"""Step 4. Official glossary (name tables + retail speaker names) and the proper-noun candidates it lacks, with contexts:
official retail EN/ZH pairs that use the term, and MT rows that use it."""
import json, re, collections
from common import L, WORK

ZH = WORK / 'zhcache'
HAN = re.compile('[\u3400-\u9fff]')
INDEX = json.loads(L.INDEX_FILE.read_text(encoding='utf-8'))

gloss = {}
for table in ('sZE3Lhgj', '4qiOcmtJ', 'VhkhtvDn'):   # units, areas, items: the archive's zh copies
    name, size = INDEX['text']['zh'][table]
    if not (ZH / name).is_file():
        L.archive_fetch(INDEX, 'localized_texts/zh/' + name, ZH / name, size)
    for en, zh in L.table_translations((ZH / name).read_bytes(), L.NAME_TABLES[table]).values():
        if not isinstance(en, str) or not isinstance(zh, str):
            continue
        en, zh = L._norm(en), zh.strip()
        if en and zh and len(en) <= 40 and '<' not in en and re.match(r'[A-Z]', en) and HAN.search(zh) \
                and en not in gloss:
            gloss[en] = zh
for en, zh in json.load(open(WORK / 'teller_names.json', encoding='utf-8')).items():
    if re.match(r'[A-Z]', en) and len(en) <= 40:
        gloss.setdefault(en, zh)
for en in list(gloss):
    if '(' not in en and '（' not in en:   # 里德（戰鬥NPC） for Lid: the note is not part of the name
        gloss[en] = re.sub(r'\s*[（(][^）)]*[）)]\s*$', '', gloss[en]) or gloss[en]
gloss.update(L.ZH_NAMES)
ui = L.ui_text('zh-Hant')
for en in ('Lapis', 'Gil', 'Vortex', 'Farplane'):
    if en in ui:
        gloss.setdefault(en, ui[en])
print('glossary', len(gloss))

rows = json.load(open(WORK / 'rows.json', encoding='utf-8'))['mt']
plain = {}
for r in rows:
    plain.setdefault(L._plain(r['en']), r)
text = list(plain)

lower_words = collections.Counter(w for t in text for w in re.findall(r"\b[a-z][a-z'’\-]+\b", t))
WORD = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
counts = collections.Counter()
for t in text:
    for sentence in re.split(r"[.!?…\"“”:;()\[\]~]+|``|''", t):
        words = WORD.findall(sentence)
        run = []
        for i, w in enumerate(words + ['x']):
            w = re.sub(r"['’]s$", '', w)
            if w[:1].isupper() and not re.match(r"^I(['’].*)?$", w):
                run.append((i, w))
                continue
            if w in ('of', 'the') and run and i + 1 < len(words) and words[i + 1][:1].isupper():
                run.append((i, w))
                continue
            while run and run[-1][1] in ('of', 'the'):
                run.pop()
            if run and run[0][0] == 0 and lower_words[run[0][1].lower()] >= 3:
                run = run[1:]   # a sentence's first word, also an ordinary word
            if run:
                counts[' '.join(x for _, x in run)] += 1
            run = []
cands = []
for term, n in counts.most_common():
    if n < 2:
        break
    if term in gloss:
        continue
    if ' ' not in term and lower_words[term.lower()] >= 3:
        continue   # also used as an ordinary word (Light, Hope...)
    if term.isupper() and len(term) <= 3:
        continue   # HP, MP, OK
    cands.append((term, n))
print('candidates', len(cands))
print(cands[:80])
json.dump(gloss, open(WORK / 'gloss_official.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
json.dump(cands, open(WORK / 'term_candidates.json', 'w', encoding='utf-8'), ensure_ascii=False)
