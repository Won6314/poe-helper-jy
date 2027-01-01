"""룬형태 조합의 보상마다 시세를 붙인다. 태그·배율 데이터는 app/content/config.json에 있다."""
import json, os
from app import gamedata, ninja
from app.contracts import RunePrices, RuneReward

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    _R = json.load(_f)['runes']

SAME = _R['same_ratio']
TAGS = dict(_R['tags'])
GEMS = dict(_R['gem_prefixes'])


def _num(x):
    return f'{x:.0f}' if x >= 10 else f'{x:.2g}'


def _worth(text, ids, ex, gems):
    """(1개의 ex, 꼬리말). 값이 하나로 정해지지 않으면 None"""
    known = sorted(ex[i] for i in ids if i in ex)
    levels = [ex[r.id] for r in gems if r.ko.startswith(text + ' (') and r.id in ex]
    if not known and levels:
        return None, f'{_num(min(levels))}~{_num(max(levels))} ex · 레벨 모름'
    if not known:
        return None, TAGS.get(text) or next((t for head, t in GEMS.items() if text.startswith(head)), None)
    low, high = known[0], known[-1]
    if len(known) < len(ids):
        return None, f"{'~'.join(dict.fromkeys((_num(low), _num(high))))} ex, 일부는 값 모름(동명{len(ids)}종)"
    return (high, None) if high <= low * SAME else (None, f'{_num(low)}~{_num(high)} ex(동명{len(ids)}종)')


def priced(table) -> RunePrices:
    rewards, gems = {}, gamedata.names('UncutGems')
    for row in gamedata.names('Runeshape'):
        ids, qty = rewards.setdefault(row.ko, (set(), set()))
        ids.add(row.id)
        if row.count is not None:
            qty.add(row.count)
    rows = []
    for text, (ids, qty) in rewards.items():
        each, tag = _worth(text, ids, table.ex, gems)
        rows.append(RuneReward(text=text, qty=tuple(sorted(qty)), each_ex=each, tag=tag))
    return RunePrices(at=table.at, chaos_ex=table.ex.get('chaos'), divine_ex=table.ex_per_div, rows=tuple(rows))


def rune_prices() -> RunePrices:
    return priced(ninja.prices())
