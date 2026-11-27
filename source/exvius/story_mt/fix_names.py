"""Step 7. Reviewed name fixes in translations.json: in a row whose English uses the name, the variant becomes the chosen
form (official rendering when there is one, otherwise the one most rows already use)."""
import json, re
from common import L, WORK

FIXES = [   # (English names, variant, chosen)
    (('Luciano',), '盧奇亞諾', '路奇亞諾'),
    (('Timorus',), '提摩魯斯', '提莫魯斯'),
    (('Mysidia',), '米西迪亞', '密西迪亞'),
    (('Maloso',), '瑪洛索', '馬洛索'),
    (('Fran',), '弗蘭', '法蘭'),
    (('Cid',), '西德', '希德'),
    (('Manieri',), '馬涅利', '馬涅里'),
    (('Cleome',), '克蕾歐梅', '可蕾歐梅'),
    (('Zoldaad', 'Zoldad'), '佐爾達多', '佐爾達德'),
    (('Grandshelt',), '格蘭謝爾帝國', '格蘭謝爾特帝國'),
    (('Grandshelt',), '格蘭夏特', '格蘭謝爾特'),
    (('Lasswell',), '拉斯威爾', '拉斯韋爾'),
    (('Rain',), '雷恩', '雷因'),
    (('Swan',), '斯萬', '絲婉'),
    (('Evan',), '伊萬', '埃文'),
    (('Lid',), '里德（戰鬥NPC）', '里德'),
]
idx = json.load(open(WORK / 'batches' / 'index.json', encoding='utf-8'))
order = idx['order']
tr = {int(k): v for k, v in json.load(open(WORK / 'translations.json', encoding='utf-8')).items()}
counts = {}
for uid, zh in tr.items():
    plain = L._plain(order[uid][0])
    for names, variant, chosen in FIXES:
        if variant in zh and chosen not in variant and any(
                re.search(r'(?<![A-Za-z])' + n + r'(?![a-z])', plain) for n in names):
            zh = zh.replace(variant, chosen)
            counts[variant] = counts.get(variant, 0) + 1
    tr[uid] = zh
print(counts, 'rows', sum(counts.values()))
json.dump({str(k): v for k, v in tr.items()}, open(WORK / 'translations.json', 'w', encoding='utf-8'), ensure_ascii=False)
