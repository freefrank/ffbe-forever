"""Supply the original native exchange screens with recovered shop stock."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import time

from data_paths import TEXT_DIR
from exvius_actions_shops import (_action, _feature, _grant, _int, _node, _pay,
                                  _reply, _require, _rewards, _rows, _store)
from exvius_rewards import parse
from ffbe_state import State

START = '2020-01-01 00:00:00'
END = '2099-12-31 23:59:59'


@lru_cache(maxsize=1)
def catalogue():
    # Fragment exchanges retain their original currency, quantity and limits.
    names = {}
    path = Path(TEXT_DIR) / 'F_TEXT_ITEM_NAME.ndjson'
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            row = json.loads(line)
            names[row['key'].rsplit('_', 1)[-1]] = row['v'][0]
    currencies = defaultdict(list)
    for row in _rows('F_MEDAL_EXCHANGE_MST'):
        if not str(row.get('7iJpH5zZ', '')).startswith('20:250'):
            continue
        rewards = parse(row.get('7iJpH5zZ'))
        if len(rewards) == 1 and rewards[0]['kind'] == 20 and str(rewards[0]['id']).startswith('250'):
            currencies[str(row['ak2dhKm3'])].append((row, rewards[0]))
    details, products, offers = [], [], {}

    def detail(did, title, kind, currency, category, banner=0):
        details.append({'3X1gLufw': str(did), 'X1IuZnj2': '0', 'JV8AIH3n': str(category),
                        'Z0EN6jSh': str(len(details) + 1), 'fSxqkF10': str(banner), 'uYcL8IQ1': '-1',
                        '6uvHX2JG': title, 'VjJQ51uG': START, 'm8ivD4NX': END,
                        '0GgK6ytT': str(kind) + ':' + str(currency)})

    def product(pid, did, reward, price, limit, currency, monthly=False):
        row = {'jPV7Xc4N': str(pid), '3X1gLufw': str(did), 'P4puB2ch': reward,
               'e4mG8jTc': str(price), 'uYcL8IQ1': str(-1 if int(limit) == 2147483647 else limit),
               'Z0EN6jSh': str(len(products) + 1),
               '6uvHX2JG': '', 'VjJQ51uG': START, 'm8ivD4NX': END, 'fbcj5Aq9': '', 'JasF1S3u': ''}
        products.append(row)
        offers[str(pid)] = {'detail': str(did), 'rewards': parse(reward), 'cost': currency,
                            'price': int(price), 'limit': int(limit), 'monthly': monthly}

    for index, (currency, stock) in enumerate(sorted(currencies.items(), key=lambda pair: int(pair[0]))):
        did = 850000000 + index
        detail(did, names.get(currency, 'Fragment Exchange'), 20, currency, 5)
        for row, _reward in stock:
            limit = int(row['x0NDnEC9']) if row['kR4n5DxP'] == '1' else 2147483647
            product(900000000 + int(row['S21FT3L8']), did, row['7iJpH5zZ'], row['Qy5EvcK1'],
                    limit, (20, currency))

    # Original monthly VIP stock and prices, recorded on the preservation wiki.
    # https://exvius.fandom.com/wiki/VIP_Coin#Exchange_Shop
    did = 850001000
    detail(did, 'VIP Shop', 50, 1, 6, 10)
    vip = [
        ('23:110260:10', 10000, 1), ('23:110260:1', 1000, 1),
        ('23:80:1', 1750, 1), ('23:50:2', 200, 2),
        ('23:110180:1', 1400, 2), ('23:110160:3', 200, 5),
        ('20:900000001:1', 2500, 1),
        ('10:904000105:1:100:1:500:0:0:100000050', 200, 8),
        ('20:293000200:1', 200, 3), ('20:293000100:1', 1000, 2),
        ('10:900010501:10', 60, 20), ('10:900020401:10:100:60', 70, 20),
        ('27:900020101:1', 700, 10), ('20:1209001274:30', 200, 10),
    ]
    for index, (reward, price, limit) in enumerate(vip):
        product(940000000 + index, did, reward, price, limit, (50, '1'), True)

    # Stat Pot & Door Exchange Shop (Gil Currency: 30:0)
    did = 850002000
    detail(did, 'Stat Pot & Door Exchange', 30, '0', 6, 0)
    pot_stock = [
        # 6-Star Awakening Materials & Crystals (Gil)
        ('20:290060000:10', 25000, 2147483647),   # Fairies' Writ x10 (25,000 Gil)
        ('20:290060100:10', 25000, 2147483647),   # Rainbow Bloom x10 (25,000 Gil)
        ('20:290060200:10', 25000, 2147483647),   # Calamity Gem x10 (25,000 Gil)
        ('20:290060300:10', 25000, 2147483647),   # Prismatic Horn x10 (25,000 Gil)
        ('20:290060400:10', 25000, 2147483647),   # Calamity Writ x10 (25,000 Gil)
        ('20:290050500:10', 25000, 2147483647),   # Divine Crystal x10 (25,000 Gil)
        ('20:290050300:10', 10000, 2147483647),   # Sacred Crystal x10 (10,000 Gil)
        ('20:290050400:10', 10000, 2147483647),   # Holy Crystal x10 (10,000 Gil)

        # 5-Star Awakening Materials (Gil)
        ('20:290040000:10', 10000, 2147483647),   # Spiritsand x10 (10,000 Gil)
        ('20:290040100:10', 10000, 2147483647),   # God's Reliquary x10 (10,000 Gil)
        ('20:290040200:10', 10000, 2147483647),   # Dragon Heart x10 (10,000 Gil)
        ('20:290040300:10', 10000, 2147483647),   # Esper's Tear x10 (10,000 Gil)
        ('20:290040400:10', 10000, 2147483647),   # Talmonite of Life x10 (10,000 Gil)
        ('20:290050100:10', 10000, 2147483647),   # Esper Shard x10 (10,000 Gil)
        ('20:290050200:10', 10000, 2147483647),   # Esper Cryst x10 (10,000 Gil)

        # 4-Star Awakening Materials (Gil)
        ('20:290030000:10', 5000, 2147483647),    # Earth's Core x10 (5,000 Gil)
        ('20:290030100:10', 5000, 2147483647),    # Heaven's Ash x10 (5,000 Gil)
        ('20:290030200:10', 5000, 2147483647),    # Deepsea Bloom x10 (5,000 Gil)
        ('20:290030300:10', 5000, 2147483647),    # Scripture of Time x10 (5,000 Gil)
        ('20:290030400:10', 5000, 2147483647),    # Farplane Dew x10 (5,000 Gil)
        ('20:290030500:10', 5000, 2147483647),    # Hard Rock x10 (5,000 Gil)
        ('20:290030600:10', 5000, 2147483647),    # Fury Seed x10 (5,000 Gil)
        ('20:290030700:10', 5000, 2147483647),    # Wicked Drop x10 (5,000 Gil)
        ('20:290030800:10', 5000, 2147483647),    # Brilliant Ray x10 (5,000 Gil)
        ('20:290030900:10', 5000, 2147483647),    # Lucky Seedling x10 (5,000 Gil)
        ('20:290031000:10', 5000, 2147483647),    # Bizarre Box x10 (5,000 Gil)

        # 3-Star Awakening Materials (Gil)
        ('20:290020000:10', 2500, 2147483647),    # Litrock x10 (2,500 Gil)
        ('20:290020100:10', 2500, 2147483647),    # Seed of Life x10 (2,500 Gil)
        ('20:290020200:10', 2500, 2147483647),    # Crimson Tear x10 (2,500 Gil)
        ('20:290020300:10', 2500, 2147483647),    # Mystic Ore x10 (2,500 Gil)
        ('20:290020400:10', 2500, 2147483647),    # Aqua Pearl x10 (2,500 Gil)
        ('20:290020500:10', 2500, 2147483647),    # Luminous Horn x10 (2,500 Gil)
        ('20:290020600:10', 2500, 2147483647),    # Quality Parts x10 (2,500 Gil)
        ('20:290020700:10', 2500, 2147483647),    # Rainbow Needle x10 (2,500 Gil)
        ('20:290020800:10', 2500, 2147483647),    # Golden Egg x10 (2,500 Gil)
        ('20:290020900:10', 2500, 2147483647),    # Book of Ruin x10 (2,500 Gil)

        # 2-Star Awakening Materials (Gil)
        ('20:290010000:10', 1000, 2147483647),    # Beast Meat x10 (1,000 Gil)
        ('20:290010100:10', 1000, 2147483647),    # Pearl of Wisdom x10 (1,000 Gil)
        ('20:290010200:10', 1000, 2147483647),    # Allure Powder x10 (1,000 Gil)

        # NV Awakening Materials
        ('20:1209002041:1', 10000, 2147483647),   # Azure Pearl (10,000 Gil)
        ('20:1209002041:10', 100000, 2147483647), # Azure Pearl x10 (100,000 Gil)
        ('20:1209001274:1', 50000, 2147483647),   # Transcension Pearl (50,000 Gil)

        # King Stat Pots (10,000 Gil)
        ('10:900000301:1', 10000, 2147483647),  # King Tough Pot (HP)
        ('10:900001301:1', 10000, 2147483647),  # King Magi Pot (MP)
        ('10:900002301:1', 10000, 2147483647),  # King Power Pot (ATK)
        ('10:900003301:1', 10000, 2147483647),  # King Shield Pot (DEF)
        ('10:900004301:1', 10000, 2147483647),  # King Smart Pot (MAG)
        ('10:900005301:1', 10000, 2147483647),  # King Soul Pot (SPR)

        # LB Pots
        ('10:905000104:1', 25000, 2147483647),  # King Burst Pot (+10,000 LB EXP)
        ('10:905000103:1', 10000, 2147483647),  # Burst Pot (+3,000 LB EXP)

        # Stat Doors (50,000 Gil)
        ('10:903001102:1', 50000, 2147483647),  # Tough Door (HP)
        ('10:903001202:1', 50000, 2147483647),  # Magi Door (MP)
        ('10:903001302:1', 50000, 2147483647),  # Power Door (ATK)
        ('10:903001402:1', 50000, 2147483647),  # Shield Door (DEF)
        ('10:903001502:1', 50000, 2147483647),  # Smart Door (MAG)
        ('10:903001602:1', 50000, 2147483647),  # Soul Door (SPR)

        # Magicite (Esper EXP; priced at ~10 Gil per EXP, Supercite discounted)
        ('20:107000100:1', 1000, 2147483647),  # Magicite Shard
        ('20:107000200:1', 3000, 2147483647),  # Magicite
        ('20:107001100:1', 6000, 2147483647),  # Red Magicite
        ('20:107001200:1', 6000, 2147483647),  # Blue Magicite
        ('20:107001300:1', 6000, 2147483647),  # Green Magicite
        ('20:107001400:1', 6000, 2147483647),  # White Magicite
        ('20:107001500:1', 6000, 2147483647),  # Black Magicite
        ('20:107002100:1', 6000, 2147483647),  # Yellow Magicite
        ('20:107002200:1', 6000, 2147483647),  # Orange Magicite
        ('20:107002300:1', 6000, 2147483647),  # Violet Magicite
        ('20:107001600:1', 12000, 2147483647),  # Red Megacite
        ('20:107001700:1', 12000, 2147483647),  # Blue Megacite
        ('20:107001800:1', 12000, 2147483647),  # Green Megacite
        ('20:107001900:1', 12000, 2147483647),  # White Megacite
        ('20:107002000:1', 12000, 2147483647),  # Black Megacite
        ('20:107002400:1', 12000, 2147483647),  # Yellow Megacite
        ('20:107002500:1', 12000, 2147483647),  # Orange Megacite
        ('20:107002600:1', 12000, 2147483647),  # Violet Megacite
        ('20:107002700:1', 150000, 2147483647),  # Red Supercite
        ('20:107002800:1', 150000, 2147483647),  # Blue Supercite
        ('20:107002900:1', 150000, 2147483647),  # Green Supercite
        ('20:107003000:1', 150000, 2147483647),  # White Supercite
        ('20:107003100:1', 150000, 2147483647),  # Black Supercite
        ('20:107003200:1', 150000, 2147483647),  # Yellow Supercite
        ('20:107003300:1', 150000, 2147483647),  # Orange Supercite
        ('20:107003400:1', 150000, 2147483647),  # Violet Supercite

        # Utility Enhancers
        ('10:902000405:1', 25000, 2147483647),  # Emperor Gigantuar (Unit EXP)
        ('10:900020401:1', 5000, 2147483647),   # King Metal Minituar (Unit EXP)
        ('10:902000505:1', 100000, 2147483647), # Eraser Gigantuar (Reset Pots)
        ('10:904000105:1:100:1:500:0:0:100000050', 50000, 2147483647),  # Trust Moogle (ALL 10%)
        ('10:906000105:1', 500000, 2147483647), # Super Trust Moogle (ALL 100%)
    ]
    for position, (reward, price, limit) in enumerate(pot_stock):
        product(940090000 + position, did, reward, price, limit, (30, '0'), False)

    recovered_path = Path(__file__).with_name('content').joinpath('permanent_shops.json')
    if not recovered_path.is_file():
        try:
            from data_paths import HERE
            recovered_path = Path(HERE).joinpath('content', 'permanent_shops.json')
        except Exception:
            pass
    recovered = {'shops': []}
    if recovered_path.is_file():
        try:
            recovered = json.loads(recovered_path.read_text(encoding='utf-8'))
        except Exception:
            recovered = {'shops': []}
    for index, shop in enumerate(recovered.get('shops', [])):
        if shop.get('name') == 'Stat Pot & Door Exchange':
            continue
        did = 850001001 + index
        kind, currency = shop['currency']
        category = shop.get('category', 6)
        if category == 6 and shop.get('name') == 'VIP Shop':
            kind, currency = 50, '1'
        banner = 60 if shop['name'] == 'EX Coin Shop' else 0
        detail(did, shop['name'], kind, currency, category, banner)
        for position, row in enumerate(shop['products']):
            product(940001000 + index * 1000 + position, did, row['reward'], row['price'],
                    row['limit'], (kind, currency), shop.get('reset_months', 0))
    return details, products, offers


def receipt_key(pid, offer):
    if not offer['monthly']:
        return pid
    months = int(offer['monthly'])
    now = time.localtime()
    period = (now.tm_year * 12 + now.tm_mon - 1) // months
    return pid + '/' + str(period)


@lru_cache(maxsize=1)
def labels():
    names = {}
    for kind, table in [(20, 'ITEM'), (23, 'IMPORTANT_ITEM'), (10, 'UNITS'), (27, 'VISION_CARD'),
                        (21, 'ITEM_EQUIP'), (22, 'MATERIA'), (60, 'RECIPE_BOOK')]:
        path = Path(TEXT_DIR) / ('F_TEXT_' + table + '_NAME.ndjson')
        if path.is_file():
            for line in path.read_text(encoding='utf-8').splitlines():
                row = json.loads(line)
                names[kind, row['key'].rsplit('_', 1)[-1]] = row['v'][0].strip()
    result = {}
    for pid, offer in catalogue()[2].items():
        texts = []
        for row in offer['rewards']:
            name = names.get((row['kind'], str(row['id'])), str(row['id']))
            if row.get('affinity_points', [''])[0]:
                name += ' (ALL ' + str(int(row['affinity_points'][0]) // 10) + '%)'
            if row['count'] > 1:
                name += ' x' + str(row['count'])
            texts.append(name)
        title = ', '.join(texts)
        result[pid] = {'name': title, 'description': 'Exchange for ' + title + '.'}
    return result


def entry(spec, req):
    details, products, offers = catalogue()
    out = _reply(spec)
    out['F2rNo6qf'] = [dict(row) for row in details]
    out['TPrh6Ay3'] = [dict(row) for row in products]
    counts = _feature('shop_catalogue').get('counts', {})
    out['qS62ewjH'] = [{'jPV7Xc4N': pid, '3X1gLufw': offer['detail'],
                        'Q8GLK1pz': str(counts.get(receipt_key(pid, offer), 0))}
                       for pid, offer in offers.items()]
    return out


@_action
def purchase(spec, req):
    node = _node(req, '4mrD6JuA') or {}
    pid = str(node.get('jPV7Xc4N', ''))
    offer = catalogue()[2].get(pid)
    _require(offer is not None, 'unknown exchange product')
    quantity = _int(node.get('Qy5EvcK1'), 1)
    counts = dict(_feature('shop_catalogue').get('counts', {}))
    key = receipt_key(pid, offer)
    bought = int(counts.get(key, 0))
    _require(bought + quantity <= offer['limit'], 'exchange stock exhausted')
    rewards = [dict(row, count=row['count'] * quantity) for row in offer['rewards']]
    _rewards(rewards)
    kind, currency = offer['cost']
    amount = offer['price'] * quantity
    if kind == 50:
        _require(State.player.spend_lapis(amount), 'not enough Lapis')
    elif kind == 30:
        _require(State.player.spend_currency("gil", amount), 'not enough Gil')
    elif kind == 51:
        _require(State.player.spend_currency("friend_point", amount), 'not enough Friend Points')
    else:
        _pay([{'kind': kind, 'id': currency, 'count': amount}])
    _grant(rewards)
    counts[key] = bought + quantity
    _store('shop_catalogue', {'counts': counts})
    out = _reply(spec)
    out['4owH1uT2'] = [{'jPV7Xc4N': pid, '3X1gLufw': offer['detail'], 'Q8GLK1pz': str(counts[key])}]
    return out
