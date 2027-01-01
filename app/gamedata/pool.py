"""붙을 수 있는 옵션의 줄(craft_pools.json, 원천 PoB)과, 읽은 옵션이 그 가운데 어느 줄인지.

행 = [접두 P|접미 S, 묶음, 옵션 레벨, 비중 묶음의 번호, [stat…], [최소, 최대], …]. 원천은 셋이다: mods(저절로, 에센스, 합금), veiled(훼손), bloodmarks(피의 징표).
어느 베이스에 붙나는 게임 규칙 그대로다: 비중 묶음의 태그를 차례로 보고 베이스가 가진 첫 태그의 비중을 쓴다. 0이거나 없으면 안 붙는다.
"""
import functools, re

from . import naming, option, store

SECTIONS = ('mods', 'veiled', 'bloodmarks')


def pools():
    return store.load('craft_pools.json')


def row(mod_id):
    p = pools()
    return next((p[s][mod_id] for s in SECTIONS if mod_id in p.get(s, ())), None)


@functools.lru_cache(None)
def _by_stats():
    out = {}
    for sec in SECTIONS:
        for mid, r in pools().get(sec, {}).items():
            out.setdefault(frozenset(r[4]), []).append((sec, mid, r))
    return out


def tag_sets(base_en, category):
    """베이스의 태그. 모르는 베이스면 그 부위의 베이스마다 하나씩"""
    tags = store.load('base_tags.json')
    t = tags.get(base_en or '') or tags.get(re.sub(r'^(Runeforged|Runemastered) ', '', base_en or ''))
    return (frozenset(t),) if t else _category_tags(category)


@functools.lru_cache(None)
def _category_tags(category):
    tags = store.load('base_tags.json')
    return tuple({frozenset(tags[b['en']]) for b in store.load('bases.json') if b['category'] == category and b['en'] in tags})


def spawn(weights, tags):
    return next((w for k, w in weights if k in tags), 0)


@functools.lru_cache(None)
def on_base(sets):
    """{원천: {mod_id: 1}} 그 베이스에 저절로(훼손 포함) 붙는 것과, {(묶음, 쪽): [레벨 높은 것부터]}"""
    p, out, levels = pools(), {'mods': {}, 'veiled': {}}, {}
    for sec in out:
        for mid, r in p[sec].items():
            if any(spawn(p['w'][r[3]], t) for t in sets):
                out[sec][mid] = 1
                if sec == 'mods':
                    levels.setdefault((r[1], r[0]), []).append(r[2])
    return out, {k: sorted(v, reverse=True) for k, v in levels.items()}


def tier(mod_id, sets):
    """게임이 보이는 등급(1이 최고). 저절로 안 붙는 행은 None"""
    r = row(mod_id)
    lv = on_base(sets)[1].get((r[1], r[0])) if mod_id in on_base(sets)[0]['mods'] else None
    return sum(x >= r[2] for x in lv) if lv else None


def span(mod_id, stat):
    """그 행에서 그 스탯의 (최소, 최대). 절댓값, 줄 안의 수의 평균"""
    r, sp = row(mod_id), pools().get('spans', {}).get(mod_id)
    return bounds(stat, sp[r[4].index(stat)] if sp and stat in r[4] else r[5])


def bounds(stat, x):
    """표에 적힌 범위 -> (최소, 최대)의 절댓값. 세는 옵션의 하나짜리 등급은 PoB의 글("an additional")에 수가 없어 표에 0으로 적혀 있다"""
    lo, hi = sorted(map(abs, x))
    return (1.0, 1.0) if not hi and any(option.counted(f'{k}.{stat}') for k in option.KINDS) else (lo, hi)


def _off(mod_id, stat, v):
    lo, hi = span(mod_id, stat)
    return v is not None and not lo - 0.6 <= abs(v) <= hi + 0.6


def makes(material, cls, tags):
    """에센스나 합금 하나가 그 부위의 그 베이스에 붙이는 행 [(mod_id, 비중)]"""
    p = pools()
    if cls in (material.get('alts') or {}):
        wl = lambda m: p['w'][p['mods'][m][3]]
        return [(m, w) for m, w in material['alts'][cls] if spawn(wl(m), tags) or not any(v for _, v in wl(m))]
    return [(m, w) for m, w in zip((material['m'].get(cls), (material.get('m2') or {}).get(cls)), material.get('odds') or (1, 1)) if m]


@functools.lru_cache(None)
def made_for(sets):
    """에센스와 합금이 이 베이스에 붙이는 행들"""
    tags, p, out = store.load('base_tags.json'), pools(), set()
    classes = {(naming.base_en(n)['cls'], t) for n in tags for t in [frozenset(tags[n])] if t in sets and naming.base_en(n)}
    for sec in ('essences', 'alloys'):
        for m in p.get(sec, {}).values():
            out.update(x for c, t in classes for x, _ in makes(m, c.replace(' ', ''), t))
    return out


@functools.lru_cache(None)
def _made_any():
    p = pools()
    return {x for s in ('essences', 'alloys') for m in p.get(s, {}).values()
            for x in (*m['m'].values(), *(m.get('m2') or {}).values(), *(y for a in (m.get('alts') or {}).values() for y, _ in a))}


def rank(sec, mod_id, sets):
    """0 저절로 붙음(훼손 포함), 1 재료가 붙임, 2 출처를 모르는 비중 0, 3 이 베이스에 못 붙음"""
    r, on = row(mod_id), on_base(sets)[0]
    if mod_id in on.get(sec, ()):
        return 0
    wl = pools()['w'][r[3]]
    if sec == 'bloodmarks':
        return 1 if any(spawn(wl, t) for t in sets) else 3
    if sec == 'mods' and mod_id in made_for(sets):
        return 1
    if sec != 'mods' or any(w for _, w in wl):
        return 3
    return 1 if mod_id in _made_any() else 2


def find(values, side, kind, sets, tier_=None, level=None, ilvl=None):
    """읽은 [(stat, 값)]과 쪽, 등급 -> mod_id | None. 이 베이스에 붙는 행이 먼저고, 값이 범위에 드는 것이 다음이다"""
    cands = [c for c in _by_stats().get(frozenset(s for s, _ in values), ()) if side is None or c[2][0] == side]
    if not cands or not values:
        return None
    on = on_base(sets)[0]

    def cost(c):
        sec, mid, r = c
        off = any(_off(mid, s, v) for s, v in values)
        return (kind == 'crafted' and (off or mid not in made_for(sets)), rank(sec, mid, sets), kind == 'desecrated' and sec != 'veiled' and tier_ is None, level is not None and r[2] != level,
                tier_ is not None and mid in on['mods'] and tier(mid, sets) != tier_, off, sec == 'veiled' and kind in ('explicit', 'crafted'), ilvl is not None and r[2] > ilvl,
                sum(abs(abs(v or 0) - sum(span(mid, s)) / 2) for s, v in values))
    return min(cands, key=cost)[1]


def split(total, ranges):
    """한 줄에 더해져 보인 값을 옵션마다의 범위로 나눈다"""
    mids, wid = [(a + b) / 2 for a, b in ranges], [b - a for a, b in ranges]
    left, w = total - sum(mids), sum(wid) or 1
    return [m + left * x / w for m, x in zip(mids, wid)]


def text(mod_id):
    """옵션 행의 한국어 이름: '생명력 최대치 +#'"""
    return ' / '.join(option.ko(p + s) or s for s in row(mod_id)[4] for p in [next((k + '.' for k in option.KINDS if option.ko(k + '.' + s)), 'explicit.')])
