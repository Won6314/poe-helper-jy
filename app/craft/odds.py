"""옵션이 붙을 확률. 비중은 Craft of Exile의 추정값이다."""
from collections import defaultdict

from app import gamedata
from app.base import ToolError
from app.contracts import OptionOdds, Side

from .table import rolls


def _seen(weights, hit, total, draws):
    """서로 다른 묶음을 draws번 뽑을 때 hit가 보일 확률. hit = (묶음, 그 묶음 안에서 바라는 비중)"""
    group, want = hit
    if not draws or total <= 0:
        return 0.0
    p = want / total
    if draws > 1:
        p += sum(w / total * _seen({g: x for g, x in weights.items() if g != other}, hit, total - w, draws - 1) for other, w in weights.items() if other != group)
    return p


def odds(base: str, ilvl: int, have: list[str], min_level: int, side: Side | None, draws: int) -> OptionOdds:
    if not 1 <= draws <= 3:
        raise ToolError('bad_input', f'한 번에 보는 수는 1~3이다: {draws}')
    options = gamedata.craft_options(base)
    if any(o.weight is None for o in options):
        return OptionOdds(base, ilvl, side, (), None)
    group = {(o.side, o.ladder): (o.side, o.group) for o in options}
    taken, count = set(), defaultdict(int)
    for text in have:
        stats = {n.stat.split('.', 1)[1] for n in gamedata.needs(text, (base,))}
        found = {(o.side, o.ladder) for o in options if o.weight and stats & {s for s, *_ in o.ranges} and len(o.ranges) == 1} or {(o.side, o.ladder) for o in options if stats & {s for s, *_ in o.ranges}}
        if len(found) != 1:
            raise ToolError('bad_input', f'{text}: ' + ('이 베이스에 붙는 옵션이 아니다' if not found else '여러 옵션에 맞는다'))
        (one,) = found
        if group[one] in taken:
            raise ToolError('bad_input', f'{text}: 앞에 적은 옵션과 한 아이템에 함께 붙지 않는다')
        taken.add(group[one])
        count[one[0]] += 1
    tiers = defaultdict(list)
    for o in sorted(options, key=lambda o: -o.level):
        if o.weight:
            tiers[o.side, o.ladder].append(o)
    open_ = [s for s in 'PS' if side in (None, s) and count[s] < 3]
    able = rolls(options, min_level, ilvl)
    live = {k: [o for o in v if o.mod_id in able] for k, v in tiers.items() if k[0] in open_ and group[k] not in taken}
    weights = defaultdict(float)
    for k, v in live.items():
        if v:
            weights[group[k]] += sum(o.weight for o in v)
    total = sum(weights.values())
    rows = [(o.ko, tiers[k].index(o) + 1, _seen(weights, (group[k], o.weight), total, draws)) for k, v in live.items() for o in v]
    return OptionOdds(base, ilvl, side, tuple(sorted(rows, key=lambda r: (-sum(x[2] for x in rows if x[0] == r[0]), r[0], r[1]))), total)
