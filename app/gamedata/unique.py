"""고유 아이템. 원천은 PoB의 Data/Uniques이고 판이 여럿이면 마지막 판, 굴림은 범위의 가운데다."""
import functools, re
from dataclasses import replace

from app.base import ToolError
from app.contracts import Item, NameRow

from . import items, naming, option, store

_META = re.compile(r'^(Variant|Version|League|Source|Upgrade|Unreleased|Base Variant|Base Type Id|Has [\w ]+|Selected [\w ]+|Allow Duplicate Variants|Requires Level|LevelReq|Sockets|Implicits|Limited to|Radius|Requires Class|Item Level|Quality)\b:? ?(.*)$')


@functools.lru_cache(None)
def _all():
    return {n: _pick(t) for n, t in store.load('uniques.json').items()}


def _pick(text):
    """판을 고른 뒤의 (베이스, 고정 줄들, 나머지 줄들)"""
    rows = [x.strip() for x in text.split('\n') if x.strip()]
    meta = [(m[1], m[2]) for x in rows for m in [_META.match(x)] if m]
    one, count = dict(meta), lambda k: sum(a == k for a, _ in meta)
    last = {'version': int(one.get('Selected Version') or count('Version')), 'variant': int(one.get('Selected Variant') or count('Variant')), 'base': int(one.get('Selected Base Variant') or count('Base Variant'))}
    groups = {a: b for k, v in meta if k == 'Selected Variant Group' for a, _, b in [v.partition('=')]}
    also = {int(v) for k, v in meta if k.startswith('Selected Alt Variant')}

    def live(x):
        for k, v in re.findall(r'\{(version|variant|base|group):([\d,]+)\}', x):
            on = {int(i) for i in v.split(',')}
            if k == 'group':
                if groups and not on & {int(g) for g in groups}:
                    return False
            elif last[k] and last[k] not in on and not (k == 'variant' and (on & also or on & {int(b) for b in groups.values()})):
                return False
        return True
    body, base, n = [], None, int(one.get('Implicits') or 0)
    start = next((i for i, x in enumerate(rows) if x.startswith('Implicits: ')), None)
    implicit = {id(x) for x in rows[start + 1:start + 1 + n]} if start is not None else set()
    for x in rows[1:]:
        if _META.match(x) or not live(x):
            continue
        plain = re.sub(r'^(\{[^}]*\})+', '', x)
        if naming.base_en(plain) and not body:
            base = plain
            continue
        body.append((id(x) in implicit, x))
    return base or rows[1], [x for i, x in body if i], [x for i, x in body if not i]


def _find(name):
    if name in store.load('uniques.json'):
        return name
    r = naming.name(name)
    en = r.en if r and r.group == 'Unique' else next((n for n in store.load('uniques.json') if naming.flat(n) == naming.flat(name)), None)
    if en not in store.load('uniques.json'):
        near = naming.near(name, [*store.load('unique_names.json'), *store.load('uniques.json')])
        raise ToolError('not_found', f'모르는 고유 아이템: {name}' + (f". 비슷한 것: {', '.join(near)}" if near else ''))
    return en


def unique(name: str) -> Item:
    en = _find(name)
    base, top, rest = _all()[en]
    clean = lambda x: re.sub(r'\{(version|variant|base|group):[^}]*\}', '', x)
    raw = '\n'.join(['Rarity: UNIQUE', en, base, f'Implicits: {len(top)}', *map(clean, top + rest)])
    return replace(items.read_pob(raw), ilvl=None, quality=None, sockets=None)


def unique_rolls(name: str) -> dict[str, tuple[float, float]]:
    """굴림이 있는 줄의 {거래소 번호: (최소, 최대)}. 고정 옵션은 뺀다"""
    _, _, rest = _all()[_find(name)]
    base = naming.base_en(_all()[_find(name)][0])
    out = {}
    for x in rest:
        line = re.sub(r'^(\{[^}]*\})+', '', x)
        ends = [option.match(items._rolled(line, '{range:%d}' % r), base and base['category']) for r in (0, 1)]
        if all(ends) and ends[0].value is not None and ends[0].value != ends[1].value and ends[0].stat == ends[1].stat:
            out.setdefault(ends[0].stat, tuple(sorted((ends[0].value, ends[1].value))))
    return out


def uniques(base: str) -> list[NameRow]:
    """그 베이스에서 나올 수 있는 고유"""
    b = naming.base(base)
    if not b:
        raise ToolError('not_found', f'모르는 베이스: {base}')
    ko = {e: k for k, e in store.load('unique_names.json').items()}
    return [NameRow(en, ko.get(en, en), en, 'Unique', None) for en, (at, _, _) in _all().items() if (naming.base_en(at) or {}).get('en') == b['en']]
