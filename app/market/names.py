"""거래소가 주는 이름 목록과 상인 이력."""
import collections, json, re, time
from app import base, gamedata
from app.base import ToolError
from app.contracts import Sale, TradeNames
from . import limit, site, store

LEARN = 100                 # 레어 이름을 배우려고 한 번에 다시 받는 매물 수


def _clean(t):
    return re.sub(r'\[(?:[^|\]]+\|)?([^\]]+)\]', r'\1', t)


def trade_names(rare: bool = False) -> TradeNames:
    """bases의 종류는 거래소의 큰 갈래("armour")까지만 안다. "armour.gloves"까지는 거래소가 주지 않는다"""
    stats = {e['id']: _clean(e['text']) for g in site.data('stats') for e in g['entries']}
    bases = {e['type']: g['id'] for g in site.data('items') for e in g['entries'] if 'name' not in e}
    items = {e['id']: (e['text'], g['id']) for g in site.data('static') for e in g['entries'] if e['id'] != 'sep'}
    if len(stats) < 5000 or len(items) < 300:
        raise ToolError('outside', f'거래소의 이름 목록이 너무 짧다(옵션 {len(stats)}, 재료 {len(items)})')
    return TradeNames(at=base.now(), stats=stats, bases=bases, items=items, rare=_rare() if rare else {})


def _rare():
    """레어의 영어 이름과 한국어 이름의 짝을 모아 낱말로 가른다. 같은 매물을 다른 말의 거래소에서 다시 받으면 짝이 된다"""
    path = base.var('rare_name_pairs.json')
    try:
        with open(path, encoding='utf-8') as f:
            pairs = json.load(f)
    except FileNotFoundError:
        pairs = {}
    names = lambda raws: {i: r['item']['name'] for i, r in raws.items() if r and (r.get('item') or {}).get('name')}
    rows = {r['id']: r['name'] for r in store.rows_named(LEARN * 40)}
    english = {i: n for i, n in rows.items() if n.isascii() and n not in pairs}      # 표에 없어 영어로 쌓인 것부터
    pairs.update({english[i]: ko for i, ko in names(site.fetch(list(english)[:LEARN], True, kakao=True)).items() if not ko.isascii()})
    base.write(path, json.dumps(pairs, ensure_ascii=False, indent=1))      # 아래에서 한도에 걸려도 여기까지는 남는다
    first, last = collections.Counter(ko.split(' ')[0] for ko in pairs.values()), collections.Counter(ko.split(' ')[-1] for ko in pairs.values())
    want, known = {}, set(pairs.values())
    for i, ko in rows.items():                      # 낱말마다 짝이 서너 개는 있어야 자를 자리가 정해진다
        a, b = ko.split(' ')[0], ko.split(' ')[-1]
        if len(want) < LEARN and not ko.isascii() and ko not in known and (first[a] < 4 or last[b] < 3):
            want[i] = ko
            first[a] += 1
            last[b] += 1
    pairs.update({en: want[i] for i, en in names(site.fetch(list(want), True)).items() if en.isascii()})
    base.write(path, json.dumps(pairs, ensure_ascii=False, indent=1))
    return split(pairs)


def split(pairs: dict[str, str]) -> dict[str, str]:
    """{'Corpse Finger': '시신의 손가락'} -> {'Corpse': '시신의', ' Finger': ' 손가락'}. 한국어는 붙는 이름(해골불꽃)도 있어, 자르는 자리를 다른 이름들과 가장 많이 맞는 곳으로 고쳐 간다"""
    rows = [(a, b, ko) for en, ko in pairs.items() for a, _, b in [en.partition(' ')] if b]
    cuts = lambda ko: [(ko[:i].rstrip(), ko[i:]) for i in range(1, len(ko)) if ko[i - 1] != ' ']
    pick = {r: (r[2][:i], r[2][i:]) if r[2].count(' ') == 1 and (i := r[2].find(' ')) else None for r in rows}
    F, L = {}, {}
    for _ in range(6):
        F, L = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
        for (a, b, _ko), c in pick.items():
            if c:
                F[a][c[0]] += 1
                L[b][c[1]] += 1
        new = {(a, b, ko): max(cuts(ko), key=lambda c: (F[a][c[0]] + L[b][c[1]], min(F[a][c[0]], L[b][c[1]]), c[1][:1] == ' ')) for a, b, ko in pick}
        if new == pick:
            break
        pick = new
    return {**{a: c.most_common(1)[0][0] for a, c in sorted(F.items()) if c}, **{' ' + b: c.most_common(1)[0][0] for b, c in sorted(L.items()) if c}}


def sale(s: dict) -> Sale:
    """상인 이력의 원문 하나"""
    p = s['price']
    return Sale(key=s['item_id'], at=store.korean(s['time']), item=gamedata.read_listing({'id': s['item_id'], 'item': s['item'], 'listing': {}}), price=store.money(p['amount'], p['currency']))


def sales(gap_h: float = 6) -> list[Sale]:
    """거래소가 주는 최근 판매 전부. 마지막으로 물은 지 gap_h시간이 안 지났으면 묻지 않고 빈 목록이다(6시간까지만 안다)"""
    if gap_h and time.time() - limit.last('history') < gap_h * 3600:
        return []
    out = []
    for s in site.history():
        try:
            out.append(sale(s))
        except ToolError as e:
            base.log('market', 'sale_read_fail', id=s.get('item_id'), error=e.say[:200])
    return out
