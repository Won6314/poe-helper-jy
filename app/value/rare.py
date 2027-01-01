"""레어의 값을 볼 때 무엇으로 찾나. 옛 판정(helper/sell.py score-v5.1)의 규칙을 그대로 옮긴 것이다. 거래소에 묻지 않는다.

점수표(sell_score.json)가 있는 부위: 줄마다 기여 = 중요도 × (0.25 + 0.75 × 굴림). 중요도 0.3과 기여 0.30 이상인 줄을 모두 조건에 넣는다.
  방어 옵션은 화면의 총 방어 수치 하나로, 원소 저항은 룬과 고정 옵션을 뺀 합 하나로 찾는다(사용자 12-19).
점수표가 없는 부위: 굴림이 70% 이상인 줄 넷까지.
어느 쪽이든 값 모델이 '빼면 절반 아래로 떨어진다'고 본 줄은 중요도나 굴림이 낮아도 넣고, 넓힐 때도 빼지 않는다(사용자 12-25).
"""
import dataclasses, functools, json, math, os, re

from app import gamedata
from app.base import ToolError
from app.contracts import StatNeed
from app.value import fit
from app.value.fit import query

RES = {'stat_3372524247': 1, 'stat_4220027924': 1, 'stat_1671376347': 1, 'stat_2901986750': 3}
RES_SUM = {**RES, 'stat_378817135': 1, 'stat_3393628375': 1, 'stat_3465022881': 1}      # 합을 찾을 때는 카오스와 한 줄인 원소 저항도 센다
ELE = 'ele'                             # 조건 '원소 저항 합'의 이름
DEFENCES = ('방어도', '회피', '에너지 보호막')
LOCAL_DEF = frozenset(('stat_3484657501', 'stat_53045048', 'stat_4052037485', 'stat_1062208444', 'stat_124859000', 'stat_4015621042',
                       'stat_3321629045', 'stat_2451402625', 'stat_1999113824', 'stat_3523867985'))
KINDS = ('explicit', 'fractured', 'desecrated', 'crafted')
SPECIAL_KINDS, SPECIAL_WEIGHT = ('fractured', 'desecrated', 'crafted'), 0.6     # 저절로는 안 붙는 옵션의 가장 낮은 중요도
IMPLICIT = 0.7                          # 고정 옵션은 점수에만 이만큼 넣고 조건에는 안 넣는다
MIN_WEIGHT, MIN_CONTRIB, MIN_DEFENCE = 0.3, 0.30, 0.40
GOOD_ROLL, MOST = 0.7, 4
FIRST, NEXT, LOW = 0.85, 0.80, 0.60     # 굴림을 이만큼까지 낮춰 찾는다
DROP_MAX = 2
JUNK_STATS = ('stat_803737631', 'stat_691932474', 'stat_1263695895')
WITHIN = '1week'                        # 거래소에는 이틀이 없다. 넓게 찾고 올린 때로 직접 거른다. 묵은 매물도 보여야 '오래 묵은 것뿐'을 안다


@dataclasses.dataclass(frozen=True)
class Want:                             # 검색 조건 하나
    id: str                             # 스탯, ELE, 방어 수치의 이름 가운데 하나
    value: float | None
    label: str
    contrib: float | None = None        # 점수표가 없는 부위는 None
    roll: float = 0
    lines: int = 1                      # 원소 저항 줄의 수와 가장 작은 값
    least: float | None = None

    @property
    def stats(self):
        return frozenset(RES) if self.id == ELE else LOCAL_DEF if self.id in DEFENCES else frozenset([self.id])

    @property
    def grouped(self):
        return self.id == ELE or self.id in DEFENCES


@dataclasses.dataclass(frozen=True)
class Step:
    keep: list                          # 꼭 있어야 하는 것
    some: list                          # 하나까지 빠져도 되는 것
    drop: list                          # 뺀 것
    mult: float

    @property
    def left_out(self):
        return tuple(w.label for w in self.drop) or (('·'.join(w.label for w in self.some) + ' 가운데 하나',) if self.some else ())


def short(text):
    return ' '.join(text.split())[:40]


def least(v, mult, text):
    """굴림을 mult만큼 낮춘 하한. 개수로 세는 옵션은 올린 정수: 2회의 85%는 1.7회가 아니라 2회"""
    x = v if mult == 1 else round(v * mult, 1)
    return float(math.ceil(x)) if x > 0 and re.search(rf'(?<![\d.]){v:g}(개|회|번|마리|명)', text) else x


def need(stat, v, mult, label, kind='explicit'):
    """값이 음수인 옵션은 위 끝을 건다. 값이 없는 옵션은 있기만 하면 된다."""
    x = None if v is None else least(v, mult, label)
    return StatNeed(stat=f'{kind}.{stat}', min=x if x is not None and x >= 0 else None, max=x if x is not None and x < 0 else None, label=label)


# ---- 최고 굴림 ----

def options(name):
    try:
        return gamedata.craft_options(name) if name else []
    except ToolError:
        return []


def _tops(names):
    top = {}
    for n in names:
        for o in options(n):
            if o.weight != 0:           # 저절로 붙는 것만
                for s, lo, hi in o.ranges:
                    top[s] = max(top.get(s, 0), abs(lo), abs(hi))
    return top


@functools.lru_cache(256)
def _base_tops(name):
    return _tops([name])


@functools.lru_cache(None)
def _category_tops(category):
    try:
        return _tops(gamedata.bases(category))
    except ToolError:
        return {}


# ---- 점수 ----

@functools.lru_cache(None)
def table():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sell_score.json'), encoding='utf-8') as f:
        return json.load(f)


def _type(item):
    """방어 타입 "AR/ES" | None. 화면에 어느 방어 수치가 있나로 안다"""
    got = [k for k, name in zip(('AR', 'EV', 'ES'), DEFENCES) if item.props.get(name)]
    return 'ALL' if len(got) == 3 else '/'.join(got) or None


def _parts(item):
    """[(스탯, 값, 중요도, 기여, 글, 저절로는 안 붙는 옵션인가, 고정 옵션인가)]"""
    W, cat, out, kind = table(), item.category, [], _type(item)
    layers = [W.get(x) or {} for x in ([f'{cat}:{kind}'] if kind else []) + [cat, cat.split('.')[0], 'common']]
    for l in item.lines:
        fixed, k = l.kind == 'implicit', l.kind or 'explicit'
        if k not in KINDS and not fixed:
            continue
        for s, v in l.stats:
            top = _base_tops(item.base).get(s) or _category_tops(cat).get(s)
            special = not fixed and not top and s not in JUNK_STATS and (v is not None or k in SPECIAL_KINDS)
            if v is None and not special:
                continue
            roll = min(1, abs(v) / top) if top and v is not None else 0.5
            w = next((x[s] for x in layers if s in x), W['_default'])
            w = max(w, SPECIAL_WEIGHT) if special else w
            out.append((s, v, w, round(w * (W['_floor'] + (1 - W['_floor']) * roll) * (IMPLICIT if fixed else 1), 3), short(l.text), special, fixed))
    return out


def band(item):
    """점수의 구간 'low' | 'mid' | 'high'. 점수표가 없는 부위는 None"""
    W = table()
    if item.category not in W['_bands']:
        return None
    low, high = W['_bands'][item.category]
    s = sum(p[3] for p in _parts(item)) * W['_deftype_mult'].get(item.category, {}).get(_type(item) or '', 1)
    return 'low' if round(s, 3) < low else 'mid' if round(s, 3) < high else 'high'


# ---- 조건 고르기 ----

def _loss(item, m):
    """-> 함수(조건들) = 그 줄들이 없을 때 모델의 값이 몇 분의 일이 되나(1 이상). 모델이 없으면 None"""
    if not m:
        return None

    def raw(gone):
        return fit.predict(m, [dataclasses.replace(item, lines=tuple(l if l.kind in ('implicit', 'rune', 'enchant') else dataclasses.replace(l, stats=tuple(x for x in l.stats if x[0] not in gone)) for l in item.lines))])[0]['raw']
    whole = raw(())
    return lambda ws: max(1.0, whole / raw(frozenset().union(*(w.stats for w in ws))))


def _scored(item, loss):
    """점수표가 있는 부위의 조건. 기여가 큰 것부터"""
    big = lambda i: bool(loss) and loss([Want(i, None, '')]) > DROP_MAX
    total = {k: item.props[k] for k in DEFENCES if item.props.get(k)} if item.category.startswith('armour.') else {}
    by, res, defence = {}, [], 0.0
    for s, v, w, c, text, special, fixed in _parts(item):
        if fixed:
            continue
        if s in RES:
            if v is not None:
                res.append((v, v * RES[s], c))
        elif total and s in LOCAL_DEF:
            defence += c if w >= MIN_WEIGHT else 0
        elif w >= MIN_WEIGHT or big(s):
            old = by.get(s)
            by[s] = (Want(s, v if old is None or old[0].value is None else old[0].value + (v or 0), old[0].label if old else text, c + (old[0].contrib if old else 0)), special or bool(old and old[1]))
    out = [w for w, special in by.values() if special or w.contrib >= MIN_CONTRIB or big(w.id)]
    if total and (defence >= MIN_DEFENCE or defence and big(DEFENCES[0])):
        k = max(total, key=total.get)
        out.append(Want(k, float(total[k]), f'{k} {total[k]:g}', defence))
    if res and sum(x[1] for x in res) and (sum(x[2] for x in res) >= MIN_CONTRIB or big(ELE)):
        out.append(Want(ELE, sum(x[1] for x in res), f'원소 저항 합 {sum(x[1] for x in res):g}', sum(x[2] for x in res), lines=len(res), least=min(x[0] for x in res)))
    return sorted(out, key=lambda w: -round(w.contrib, 3))


def _rolled(item, loss):
    """점수표가 없는 부위의 조건. 값을 크게 좌우하는 것부터, 그다음은 굴림이 좋은 것부터"""
    if item.category == 'jewel':        # 주얼은 줄을 고르지 않고 붙은 옵션 모두로 찾는다(sale.queries). 옛 판정이 그랬다
        return []
    lines = [(s, v, l.text) for l in item.lines if (l.kind or 'explicit') in ('explicit', 'fractured', 'desecrated') for s, v in l.stats if v is not None]
    res, out = [(v, RES[s]) for s, v, _ in lines if s in RES], []
    if len(res) >= 2:
        total = sum(v * n for v, n in res)
        out.append(Want(ELE, total, f'원소 저항 합 {total:g}', roll=round(total / (sum(n for _, n in res) * 45), 2), lines=len(res), least=min(v for v, _ in res)))
        lines = [x for x in lines if x[0] not in RES]
    top = _base_tops(item.base) if item.base_en else _category_tops(item.category)
    out += [Want(s, v, short(t), roll=round(v / top[s], 2)) for s, v, t in lines if s not in JUNK_STATS and top.get(s)]
    big = {w.id for w in out if loss and loss([w]) > DROP_MAX}
    return sorted((w for w in out if w.roll >= GOOD_ROLL or w.id in big), key=lambda w: (w.id not in big, -w.roll))[:max(MOST, len(big))]


def _widen(wants, loss):
    """세 단까지: 모두 → 하나까지 빠져도 됨 → 덜 중요한 것을 빼고 굴림도 낮춤"""
    if not wants:
        return []
    steps = [Step(wants, [], [], FIRST)]
    if not loss and wants[0].contrib is None:       # 무엇이 값을 정하는지 모른다: 줄은 빼지 않고 더 낮은 굴림까지 본다
        return [*steps, Step(wants, [], [], LOW)]
    if loss:
        cost = {w.id: loss([w]) for w in wants}
        top = max(wants, key=lambda w: cost[w.id])
        free = sorted((w for w in wants if w is not top and cost[w.id] <= DROP_MAX), key=lambda w: cost[w.id])
    else:
        free = wants[:1:-1]
    some = [w for w in free if not w.grouped]
    if len(some) > 1:
        steps.append(Step([w for w in wants if w not in some], some, [], FIRST))
    drop = []
    for w in free:
        if loss([*drop, w]) <= DROP_MAX if loss else not drop:
            drop.append(w)
    if drop:
        steps.append(Step([w for w in wants if w not in drop], [], drop, NEXT))
    return steps


def steps(item, m) -> list[Step]:
    """이 아이템을 어떤 차례로 찾나. m은 값 모델 | None"""
    loss = _loss(item, m)
    return _widen(_scored(item, loss) if item.category in table()['_bands'] else _rolled(item, loss), loss)


def ask(item, step, summed=True):
    """단 하나의 FindQuery. summed가 거짓이면 저항 합 대신 '원소 저항 줄이 몇 개 이상'으로 어림한다(거래소가 합을 거절할 때)."""
    needs, some, sums, props = [], [], [], {}
    for w in step.keep:
        if w.id in DEFENCES:
            props[w.id] = round(w.value * step.mult)
        elif w.id != ELE:
            needs.append(need(w.id, w.value, step.mult, w.label))
        elif summed:
            sums.append((round(w.value * step.mult), tuple((f'explicit.{s}', n) for s, n in RES_SUM.items())))
        else:
            some.append((min(w.lines, 4), tuple(need(s, w.least, step.mult, w.label) for s in RES)))
    if step.some:
        some.append((len(step.some) - 1, tuple(need(w.id, w.value, step.mult, w.label) for w in step.some)))
    return query(category=item.category, corrupted=item.corrupted, need=tuple(needs), some=tuple(some), sums=tuple(sums), props_min=props, listed_within=WITHIN)
