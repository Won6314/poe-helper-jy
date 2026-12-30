"""제작: 베이스에 붙는 옵션과 비중, 제작 규칙과 징조.

붙을 수 있는지는 PoB, 얼마나 붙는지는 Craft of Exile이다. 규칙은 craft_rules.json을 읽어, 이름으로 적힌 통("essences" "kurgal_mod" …)을 {mod_id: 비중}으로 푼다.
"""
import functools, re

from app.base import ToolError
from app.contracts import CraftOption, CraftRule

from . import items, naming, option, pool, store

RES = {'fire': 'stat_3372524247', 'cold': 'stat_4220027924', 'lightning': 'stat_1671376347', 'chaos': 'stat_2923486259'}
DUAL = {'fire': 'stat_378817135', 'cold': 'stat_3393628375', 'lightning': 'stat_3465022881'}       # 그 원소와 카오스 이중 저항
ALL_LORDS = 'all'
NAMELESS = {'stat_264262054': '마법사의 유산'}      # 거래소에는 무엇이 나왔는지까지 정해진 이름만 있다(수은의 유산). 바르기 전에는 14가지 가운데 무엇이 나올지 모른다
# PoB는 스킬 레벨 옵션마다 묶음을 따로 두지만 함께 붙지 않는다: 모든 스킬 레벨 목걸이 매물 2,078개에 근접·투사체·소환수·주문과 함께 붙은 것이 없고(거래소 12-29), Craft of Exile의 modgroups도 하나다.
# 에센스의 공격·주문 스킬 레벨은 Craft of Exile만 보고 넣었다
GEM_LEVEL = re.compile(r'GlobalSkillGemLevel|GlobalIncrease\w*SkillGemLevel(Weapon)?|Essence(Attack|Spell)SkillLevel')


def _weights(base_en):
    """{mod_id: 비중 | None} | None(비중을 모르는 베이스)"""
    w = store.load('craft_weights.json')
    n = w['items'].get(base_en) or w['items'].get(re.sub(r'^(Runeforged|Runemastered) ', '', base_en))
    if not n or n not in w['w']:
        return None
    return {x[3]: x[1] for k, rows in w['w'][n].items() if w['mods'][k][3] == 'base' for x in rows if x[3]}


def _option(mid, weight):
    r = pool.row(mid)
    name = ' / '.join(option.ko('explicit.' + s) or NAMELESS.get(s, s) for s in r[4]) or r[1]
    return CraftOption(mid, name.replace('(특정)', '').strip(), r[0], 'IncreaseSocketedGemLevel' if GEM_LEVEL.fullmatch(r[1]) else r[1], r[1], r[2], weight, tuple((s, *pool.span(mid, s)) for s in r[4]))


def _base(base):
    b = naming.base(base)
    if not b or naming.flat(base) not in (naming.flat(b['ko']), naming.flat(b['en'])):
        raise ToolError('not_found', f'모르는 베이스: {base}' + (f". 비슷한 것: {', '.join(near)}" if (near := naming.near(base, [x['ko'] for x in store.load('bases.json')])) else ''))
    return b


def craft_options(base: str) -> list[CraftOption]:
    """그 베이스에 붙을 수 있는 옵션 전부. 저절로 붙는 것은 비중을, 재료나 훼손으로만 붙는 것은 0을 갖는다"""
    b = _base(base)
    return list(_options(b['en'], b['category']))


def corrupted_options(base: str) -> list[CraftOption]:
    """바알 오브가 그 베이스에 붙일 수 있는 타락 인챈트. 쪽은 None, 확률은 공개되지 않아 비중도 None이다"""
    b, p, out = _base(base), pool.pools(), []
    sets = pool.tag_sets(b['en'], b['category'])
    for mid, (_, group, level, w, stats, span, _) in p['corrupted'].items():
        if any(pool.spawn(p['w'][w], t) for t in sets):
            name = ' / '.join(option.ko('enchant.' + s) or option.ko('explicit.' + s) or s for s in stats) or group
            spans = p['spans'].get(mid) or [span] * len(stats)
            out.append(CraftOption(mid, name.replace('(특정)', '').strip(), None, group, group, level, None, tuple((s, *sorted(map(abs, x))) for s, x in zip(stats, spans))))
    return out


@functools.lru_cache(64)
def _options(base_en, category):
    sets, p, out = pool.tag_sets(base_en, category), pool.pools(), {}
    weights, on = _weights(base_en), pool.on_base(sets)[0]
    for mid in on['mods']:                          # PoB에는 있는데 Craft of Exile에 없는 등급의 비중은 모른다
        out[mid] = None if weights is None else weights.get(mid)
    if weights is not None and any(out.values()):   # 비중을 아는 베이스에서 그 자리만 빈 것은 창세의 나무로만 붙는 옵션이다(poe2db의 기본 옵션과 견줌). 저절로 안 붙으니 뺀다
        out = {m: w for m, w in out.items() if w is not None}
    others = list(on['veiled']) + [m for m, r in p['bloodmarks'].items() if any(pool.spawn(p['w'][r[3]], t) for t in sets)] + sorted(pool.made_for(sets))
    for mid in others:
        if mid not in out and pool.row(mid)[0] in ('P', 'S'):
            out[mid] = 0.0
    return tuple(_option(m, w) for m, w in out.items())


def site_name(base):
    """베이스 -> Craft of Exile의 베이스 묶음 이름("Gloves (STR)")"""
    b, w = naming.base(base), store.load('craft_weights.json')
    n = b and (w['items'].get(b['en']) or w['items'].get(re.sub(r'^(Runeforged|Runemastered) ', '', b['en'])))
    if not n:
        raise ToolError('not_found', f'비중을 모르는 베이스: {base}')
    return w['bases'][n]


# ---------- 규칙

def _lords(who):
    """훼손으로 붙는 행. 주얼의 것은 군주가 없고, 비중이 모두 0인 행(창세의 나무, 고유 전용)은 뼈로 안 붙는다"""
    p = pool.pools()
    return {m: 1 for m, r in p['veiled'].items() if (r[6] == who if who != ALL_LORDS else r[6] or any(w for _, w in p['w'][r[3]]))}


@functools.lru_cache(None)
def _categories():
    """아이템 종류(OneHandMace) -> 거래소의 종류"""
    out = {}
    for b in store.load('bases.json'):
        if b['category']:
            out[b['cls'].replace(' ', '')] = b['category']
    return out


def _parts(entry):
    """에센스나 합금 하나 -> {종류의 묶음: {mod_id: 비중}}. 같은 것을 붙이는 부위끼리 모은다"""
    by = {}
    for cls in dict.fromkeys([*entry['m'], *(entry.get('alts') or {})]):
        alts = (entry.get('alts') or {}).get(cls)
        pairs = alts or [[m, w] for m, w in zip((entry['m'].get(cls), (entry.get('m2') or {}).get(cls)), entry.get('odds') or (1, 1)) if m]
        by.setdefault(tuple(sorted((m, float(w)) for m, w in pairs)), []).append(cls)
    return {tuple(v): dict(k) for k, v in by.items()}


def _flux(step, args):
    """저항을 바꾸는 짝 [[앞, 뒤]]. 값의 범위로 적힌 변환표를 옵션 행으로 푼다"""
    by, pairs = {}, []
    for m, r in [*pool.pools()['mods'].items(), *pool.pools()['veiled'].items()]:      # 이중 저항은 훼손으로 붙는다
        if len(r[4]) == 1:
            by.setdefault((r[4][0], pool.span(m, r[4][0])), []).append(m)
    for src in step['from']:
        for stats, table in ((RES, 'table'), (DUAL, 'hybrid')):
            to = stats.get(step['to'], RES[step['to']])
            for lo, hi, x, y in args[step[table]]:
                pairs += [[a, b] for a in by.get((stats[src], (lo, hi)), ()) for b in by.get((to, (x, y)), ())]
    return pairs


def _steps(rows, args, fixed):
    out = []
    for s in rows:
        s = dict(s)
        for k in ('pool', 'extra', 'side_pool'):
            v = s.get(k)
            if v in ('essences', 'alloys'):
                s[k] = fixed
            elif v == 'bloodmarks':
                s[k] = {m: 1 for ids in (args.get('ids') or {}).values() for m in ids}
            elif isinstance(v, str) and v != 'normal':
                s[k] = _lords(v)
        if s['do'] == 'change' and 'pairs' not in s:
            s['pairs'] = _flux(s, args)
            for k in ('from', 'to', 'table', 'hybrid'):
                s.pop(k, None)
        out.append(s)
    return tuple(out)


def _title(ko):
    return ko.split('(')[0].strip()


def _when(r, **more):
    out = {**(r.get('when') or {}), **more}
    if r.get('on') is False:
        out['off'] = True
    if not r.get('steps') and r.get('reason'):
        out['reason'] = r['reason']
    return out


def _mats(rows):
    return tuple((n.lstrip('?'), q) for n, q in rows)


@functools.lru_cache(None)
def _rules():
    p, d, out = pool.pools(), store.hand('craft_rules.json'), []
    for r in d['rules']:
        args = r.get('args') or {}
        for m in args.get('mats_any') or [None]:
            m = m and m.lstrip('?')
            mats = _mats(r['mats']) + (((m, 1),) if m else ())
            entry = p['essences'].get(m or mats[0][0] if mats else '') or p['alloys'].get(m or mats[0][0] if mats else '')
            named = naming.name(m) if m else None
            ko, rid = named.ko if named else _title(r['ko']), r['id'] + (f':{m}' if m else '')
            uses = any(s.get('pool') in ('essences', 'alloys') for s in r['steps'])
            if uses and not entry:
                out.append(CraftRule(rid, ko, mats, {**_when(r), 'reason': '붙는 옵션의 자료가 없음'}, (), r['p'], r['src']))
                continue
            groups = _parts(entry) if uses else {(): None}
            for classes, fixed in groups.items():               # 부위마다 붙는 것이 다르면 부위로 가른다. 한 줄로 합치면 남의 부위의 등급까지 뽑힌다
                cats = sorted({_categories()[c] for c in classes if c in _categories()})
                if uses and not cats:
                    continue
                more = {'cats': cats} if uses else {}
                if m in p.get('catalysts', {}):
                    more.update(stats=p['catalysts'][m], raises=items.catalyst_tag(m))
                if 'socket_room' in (r['when'].get('needs') or ()):
                    more['sockets'] = {c: n for c, n in p['sockets'].items() if not any(c == x or c.startswith(x + '.') for x in r['when'].get('not_cats', ()))}
                out.append(CraftRule(rid + (':' + '+'.join(cats) if len(groups) > 1 else ''), ko, mats, _when(r, **more), _steps(r['steps'], args, fixed), r['p'], r['src']))
    for o in d['omens']:
        out.append(CraftRule(o['id'], (n.ko if (n := naming.name(o['id'])) else o['ko']), _mats(o['mats']), _when(o, **{'for': o['for']}), _steps(o['steps'], {}, None), o['p'], o['src']))
    return tuple(out)


def craft_rules() -> list[CraftRule]:
    return list(_rules())


def left_out():
    """-> ({묶음: [창세의 나무로만 붙어 craft_options에서 뺀 옵션]}, {묶음: [붙지만 비중을 모르는 옵션. craft_options에는 weight=None으로 있다]})"""
    w = store.load('craft_weights.json')
    known = {w['bases'][b] for b, t in w['w'].items() if any(x[1] for k, rows in t.items() if w['mods'][k][3] == 'base' for x in rows)}
    lost = w.get('lost', {})
    return {k: v for k, v in lost.items() if k in known}, {k: v for k, v in lost.items() if k not in known}


def without_address():
    """출처에 주소가 없는 규칙과 징조의 이름"""
    d = store.hand('craft_rules.json')
    return [r['id'] for r in d['rules'] + d['omens'] if 'http' not in r['src']]
