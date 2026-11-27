"""Step 6c. Check out/NNNN.txt against the batches (tags in order, no kana, no English left) and re-wrap long
lines. Writes translations.json ({unique id: text}) and failed.json (rows still missing or invalid)."""
import json, re, collections
from common import L, WORK, ACCEPTED

idx = json.load(open(WORK / 'batches' / 'index.json', encoding='utf-8'))
order = idx['order']
HAN = re.compile('[\u3400-\u9fff]')
KEEP = re.compile(r'<(?!br>|wait=)[^>]*>')     # tags that must survive in order
LINE = 20
PUNCT = '，。！？、…」）』；：'


def wrap(segment):
    """Split a too-long line after punctuation near its middle (tags count as zero width)."""
    plain = L.TAG.sub('', segment)
    if len(plain) <= LINE:
        return [segment]
    # positions in segment after a punctuation mark, measured in visible chars
    best, visible, i = None, 0, 0
    target = len(plain) / 2
    while i < len(segment):
        if segment[i] == '<':
            i = segment.index('>', i) + 1
            continue
        visible += 1
        i += 1
        if segment[i - 1] in PUNCT and 4 <= visible <= len(plain) - 2:
            while i < len(segment) and segment[i] in PUNCT:
                i += 1
            if best is None or abs(visible - target) < abs(best[1] - target):
                best = (i, visible)
    if best is None:   # no punctuation: hard split in the middle
        cut, visible, i = int(target), 0, 0
        while i < len(segment) and visible < cut:
            if segment[i] == '<':
                i = segment.index('>', i) + 1
                continue
            visible += 1
            i += 1
        best = (i, cut)
    head, tail = segment[:best[0]], segment[best[0]:]
    if not L.TAG.sub('', head) or not L.TAG.sub('', tail):
        return [segment]
    return wrap(head) + wrap(tail)


def fix_lines(text):
    pages = []
    for page in text.split('<page>'):
        segs = page.split('<br>')
        new = []
        for s in segs:
            new.extend(wrap(s))
        pages.append('<br>'.join(new))
    return '<page>'.join(pages)


def check(en, zh):
    if KEEP.findall(en) != KEEP.findall(zh):
        return 'tags'
    plain = L.TAG.sub('', zh)
    if L.KANA.search(plain):
        return 'kana'
    if not HAN.search(plain) and HAN.search(L.TAG.sub('', en)) is None and re.search('[A-Za-z]{3}', plain):
        return 'english'
    latin = [w for w in re.findall(r'[A-Za-z]{3,}', plain) if w.lower() not in ('lv', 'lvl', 'hp', 'mp', 'atk', 'def', 'mag', 'spr', 'ffbe', 'ex')]
    if latin:
        return 'latin'
    if '\t' in zh or '\n' in zh:
        return 'control'
    return None


done, why_not = {}, {}
LINE_RE = re.compile(r'^\s*(\d+)\s*\t\s?(.*)$')
for name, ids in idx['batches'].items():   # retry batches come later and fill what earlier ones missed
    f = WORK / 'out' / f'{name}.txt'
    got = {}
    if f.is_file():
        for line in f.read_text(encoding='utf-8').splitlines():
            m = LINE_RE.match(line)
            if m:
                got[int(m[1])] = m[2].strip()
    for n, uid in enumerate(ids):
        if uid in done:
            continue
        zh = got.get(n)
        why = 'missing' if zh is None else check(order[uid][0], zh)
        if why:
            why_not[uid] = (why, zh)
        else:
            done[uid] = fix_lines(zh)
accepted = json.load(open(ACCEPTED, encoding='utf-8')) if ACCEPTED.is_file() else {}
for uid, (en, ja) in enumerate(order):   # reviewed: titles, labels and puzzle answers that stay in Latin letters
    if uid not in done and en in accepted:
        done[uid] = accepted[en]
failed = {uid: reason for uid, reason in why_not.items() if uid not in done}
print('ok', len(done), 'of', len(order), dict(collections.Counter(why for why, _ in failed.values())))
json.dump({str(k): v for k, v in done.items()}, open(WORK / 'translations.json', 'w', encoding='utf-8'),
          ensure_ascii=False)
# for retry.py, and for review: a reasonable Latin-letter line goes into accepted.json as {English: translation}
json.dump({str(k): [order[k][0], why, zh] for k, (why, zh) in failed.items()},
          open(WORK / 'failed.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
