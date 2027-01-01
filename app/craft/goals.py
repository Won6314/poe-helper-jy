"""목표에서 거꾸로. 완성품 하나의 값에서 재료비를 빼며 거슬러, 어떤 모양을 얼마까지 주고 사도 되는지를 모두 푼다.

표의 값은 div다. 열이 둘이다: 0은 출처 있는 확률만 쓴 풀이, 1은 추정까지 쓴 풀이.
"""
import bisect, copy, hashlib, json, math, os, re, subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import permutations, product

import numpy as np

from app import base, gamedata
from app.base import ToolError
from app.contracts import FITS, CraftBranch, CraftChance, CraftPath, CraftStep, CraftWay, GearGoal, Item

from . import numbers
from .held import JUNK_KO, KIND_KO
from .numbers import LOCK, MADE, OFFER, PLAIN, PLAIN_MARKS, RARITIES, codes, pack
from .table import MARKS, Book, fits, named

ROW = np.dtype([('lo', '<u8'), ('hi', '<u8'), ('goal', '<i4'), ('action', '<i4'), ('value', '<f8'), ('p', '<f8'), ('cost', '<f8'), ('example', '<u8', 2), ('cut', '<u8', 2)])
SIDE_KO = ('접두', '접미')
FLOOR = 5e-4                # 완성품 값의 이만큼도 안 되는 상태는 버린다. 풀이가 반으로 준다
TURNS, SELDOM, FAINT = 8, 0.15, 0.005      # 갈래 그림에 남길 고비의 수, 이보다 드물게 지나는 곳은 접고, 이보다 드문 갈래는 안 그린다
QUALITY, CANDIDATES = 20, 8  # 기폭제로 올리는 품질, 보일 후보의 수
RARELY = 1e-3               # 가진 아이템에서 한 번 만들 때 이만큼도 안 지나는 곳은 줄의 실제 요구 레벨을 따지지 않는다
MAX_QUALITY, TOP_LINE = 'stat_2039822488', 20      # 최대 퀄리티 #% 줄. 균열의 에센스로 붙고 늘 20이다


@dataclass(frozen=True, eq=False)
class Boost:
    """기폭제로 바르는 품질 하나"""
    quality: int            # 여기까지 바를 수 있다고 보고 칸을 센다
    use: int                # 그 칸들을 모두 채우는 데 드는 만큼. 근접 +3을 +4로는 34%면 된다
    stats: dict             # {키우는 옵션: 그 기폭제의 규칙}
    alone: bool             # 여러 기폭제를 묶은 것이라, 품질로 채우는 줄은 하나까지다
    shift: int              # 이 품질을 발라야 채우는 칸을 적는 자리
    cost: float             # 기폭제 값(ex). 묶은 것은 가장 비싼 것


def raised(v, quality):
    """품질을 바른 뒤의 수치. 게임처럼 버린다(PoB Modules/ItemTools.lua applyRange). 근접 +3은 40%에서 4.2라 +4다"""
    size = 1 if v == int(v) else 100
    return math.floor(v * (100 + quality) / 100 * size + 1e-3) / size


def plain(v, quality):
    """바른 뒤에 v 이상이 되는, 바르기 전의 가장 낮은 수치"""
    size = 1 if v == int(v) else 100
    return math.ceil(v * 100 / (100 + quality) * size - 1e-3) / size


def least(v, want):
    """v를 want 이상으로 만드는 가장 낮은 품질"""
    return next(q for q in range(1, 1000) if raised(v, q) >= want)


# ---- 가진 아이템의 값 ----

@lru_cache(None)
def pseudo():
    return tuple(gamedata.needs(w)[0].stat for w in ('분열수1', '빈접두1', '빈접미1'))


def fields(item):
    """아이템의 값들 {거래소 번호: 값}. 같은 옵션이 두 줄이면 더한다"""
    out, own = defaultdict(float), [x for x in item.lines if x.side]
    for x in item.lines:
        for stat, v in x.stats:
            if v is not None and (x.side or x.kind == 'implicit'):
                out[('implicit.' if x.kind == 'implicit' else 'explicit.') + stat] += v
    locks, prefix, suffix = pseudo()
    out[locks] = sum(x.kind == 'fractured' for x in own)
    out[prefix], out[suffix] = (3 - sum(x.side == s for x in own) for s in 'PS')
    return dict(out)


def meets(n, values):
    v = values.get(n.stat)
    return v is not None and (n.min is None or v >= n.min) and (n.max is None or v <= n.max)


class Targets:
    """목표의 칸들. 칸 하나는 낱말들 가운데 하나다. 옵션은 채우는 칸의 비트로 뭉친다"""

    def __init__(self, goal: GearGoal, rules=(), prices={}, options=()):
        """rules, prices, options = 기폭제를 고를 규칙과 시세, 목표의 베이스에 붙는 옵션. 안 주면 품질을 안 본다"""
        self.slots, self.tests, self.free = [], defaultdict(list), 0     # free = '*' 칸. 옵션이 채우는 비트에는 넣지 않고, 완성품을 볼 때 남는 줄로 채운다(GoalBook._puts)
        self.masks, self.boosts, self.more = [], [], 0
        for s, texts in enumerate((goal.prefix, goal.suffix)):
            if len(texts) != 3:
                raise ToolError('bad_input', f'{goal.name}: {SIDE_KO[s]}는 세 칸을 적는다(아무 줄이나 되면 "*"): {len(texts)}칸')
            self.masks.append([self._slot(s, t, goal.bases) for t in texts])
        self._known, self.base = {}, (1 << len(self.slots)) - 1
        self.kinds = [r for r in rules if r.id.startswith('catalyst:') and prices.get(r.materials[0][0]) is not None and fits(r.when, category(goal), 100)]
        self._boosts(list({o.mod_id: o for o in options}.values()), prices)

    def _boosts(self, options, prices):
        """목표의 칸을 더 쉽게 채워 주는 품질들. 한 아이템에 기폭제는 한 종류이고, 20%를 넘기는 것은 최대 퀄리티 줄이 있을 때다.
        한 칸에만 듣는 기폭제들은 하나로 묶는다(alone): 화염이냐 냉기냐는 붙은 줄을 보고 고르면 되고, 대신 품질로 채우는 줄은 하나까지다"""
        top = QUALITY + int(max((hi for o in options for s, _, hi in o.ranges if s == MAX_QUALITY), default=0))
        kinds = defaultdict(dict)
        for r in self.kinds:
            helps = {bit for o in options for stat, lo, hi in o.ranges if stat in r.when.get('stats', ()) for bit, low, want, most, *_ in self.tests.get(('PS'.index(o.side), stat), ())
                     if want is not None and o.level >= low and lo < want <= raised(hi, top) and (most is None or lo <= most)}
            name = next(iter(helps)) if len(helps) == 1 else r.id
            for stat in r.when.get('stats', ()) if helps else ():
                old = kinds[name].get(stat)
                if not old or prices[r.materials[0][0]] < prices[old.materials[0][0]]:
                    kinds[name][stat] = r
        for name, stats in kinds.items():
            for quality in sorted({QUALITY, top}):
                use = max((least(v, want) for o in options for stat, lo, hi in o.ranges if stat in stats for bit, low, want, *_ in self.tests.get(('PS'.index(o.side), stat), ()) if want is not None and o.level >= low
                           for v in range(math.ceil(lo), math.floor(hi) + 1) if v < want <= raised(v, quality)), default=0)
                if use:
                    self.boosts.append(Boost(quality, use, stats, isinstance(name, int), len(self.slots) * (len(self.boosts) + 1), max(prices[r.materials[0][0]] for r in stats.values()) * use))
        if top > QUALITY and self.boosts:
            self.more = 1 << len(self.slots) * (len(self.boosts) + 1)

    def filled(self, hit, boost=None):
        """이 품질을 발랐을 때 채우는 칸들. 품질을 안 주면 무엇이든 바르면 채우는 칸까지"""
        out = hit & self.base
        for b in self.boosts:
            if boost is None or b.stats is boost.stats and b.quality <= boost.quality:
                out |= hit >> b.shift & self.base
        return out

    def _slot(self, side, text, bases):
        if (side, text) in self.slots:
            return 1 << self.slots.index((side, text))
        bit = 1 << len(self.slots)
        self.slots.append((side, text))
        if text == '*':
            self.free |= bit
            return bit
        for n in gamedata.needs(text, bases):
            kind, stat = n.stat.split('.', 1)
            if kind != 'explicit':
                raise ToolError('bad_input', f'목표의 칸에는 붙는 옵션만 적는다: {n.label}')
            word, _, level = n.label.partition('@')
            self.tests[side, stat].append((bit, int(level or 0), None if level else n.min, None if level else n.max, re.sub(r'[\d.~]+$', '', word), n.label))
        return bit

    def hits(self, side, stat, level, value):
        """채우는 칸들. 품질을 발라야 채우는 것은 그 품질의 자리(Boost.shift)에 적는다"""
        out = self.more if stat == MAX_QUALITY else 0
        for bit, low, lo, hi, _, _ in self.tests.get((side, stat), ()):
            if (lo is not None or hi is not None) and value is None:
                raise ValueError('수치를 모르는 줄이 있다')
            if level < low or hi is not None and value > hi:
                continue
            if lo is None or value >= lo:
                out |= bit
                continue
            done = []
            for b in self.boosts:           # 같은 기폭제는 낮은 품질부터. 낮은 것으로 되면 높은 것으로도 된다
                if stat in b.stats and b.stats not in done and raised(value, b.quality) >= lo:
                    out |= bit << b.shift
                    done.append(b.stats)
        return out

    def ways(self, side, stat):
        """이 옵션이 칸을 채우는 길 (비트, 요구 레벨, 바르기 전의 하한, 낱말)"""
        for bit, level, low, _, word, _ in self.tests.get((side, stat), ()):
            yield bit, level, low, word
            for b in self.boosts if low is not None else ():
                if stat in b.stats:
                    yield bit << b.shift, level, plain(low, b.quality), word

    def classes(self, o):
        """{채우는 칸의 비트: 그 등급에서 그만큼 나올 몫}. 굴림은 범위 안에서 고르다고 본다"""
        if o.mod_id not in self._known:
            side = 'PS'.index(o.side)
            dist = {0: 1.0}
            for stat, lo, hi in o.ranges:
                tests = self.tests.get((side, stat))
                if not tests and not (self.more and stat == MAX_QUALITY):
                    continue
                values = [None]
                if any(t[2] is not None or t[3] is not None for t in tests or ()):
                    step = 1 if lo == int(lo) and hi == int(hi) else 0.5
                    values = [lo + step * i for i in range(int(round((hi - lo) / step)) + 1)]
                split, both = Counter(self.hits(side, stat, o.level, v) for v in values), Counter()
                for a, w in dist.items():
                    for b, n in split.items():
                        both[a | b] += w * n / len(values)
                dist = dict(both)
            self._known[o.mod_id] = dist
        return self._known[o.mod_id]

    def high(self, options):
        """칸을 채우는 가장 낮은 등급의 요구 레벨 가운데 가장 높은 것. 이보다 높은 꽝은 그 줄보다 먼저 지워지지 않는다"""
        low = {}
        for o in options:
            for hit in self.classes(o) if o.weight else ():
                for i in range(len(self.slots)):
                    if self.filled(hit) >> i & 1:
                        low[i] = min(low.get(i, o.level), o.level)
        return max(low.values(), default=None)

    def names(self, o, hit):
        """이 옵션이 채운 칸의 낱말"""
        side, out = 'PS'.index(o.side), []
        for stat, *_ in o.ranges:
            for bit, level, *_, label in self.tests.get((side, stat), ()):
                need = [0] if hit == ~0 or hit & bit else [b.use for b in self.boosts if stat in b.stats and hit & bit << b.shift]
                out += [self._word(stat, label, o) + (f'(품질 {need[0]}%로)' if need[0] else '')] if need and o.level >= level else []
        return out or ([o.ko.replace('#', str(TOP_LINE))] if hit != ~0 and hit & self.more else [])

    def _word(self, stat, label, o=None):
        """낱말이 없어 거래소 번호로 적은 조건은 옵션의 이름으로"""
        if not label.startswith('explicit.'):
            return label
        ko = o.ko if o else next((r.ko for r in gamedata.stats('explicit.' + stat)), label)
        return re.sub(r' *#(?:%|개|회|마리)?', '', ko) + ' ' + label.partition(':')[2]

    def word(self, slot):
        """칸 하나를 부르는 말"""
        rows = [(stat, label) for (_, stat), tests in self.tests.items() for bit, *_, label in tests if bit == 1 << slot]
        return '/'.join(dict.fromkeys(self._word(*x) for x in rows)) or '아무 줄'


def category(goal: GearGoal) -> str:
    found = next((c for c, slots in FITS.items() if goal.slot in slots), None)
    if not found:
        raise ToolError('bad_input', f'{goal.name}: 만들 수 있는 칸이 아니다: {goal.slot}')
    return found


class GoalBook(Book):
    """한 베이스, 한 레벨의 표와 완성품"""
    fine = 1                # 절사의 징조가 있으면 꽝을 레벨로도 나눈다. 비중으로 둘로 더 나누면 목걸이 표가 세 배 느리고 값은 3% 달랐다
    blend = True

    def __init__(self, base_ko, cat, level, options, rules, prices, targets, goal, unit):
        super().__init__(base_ko, cat, level, options, rules, prices, targets, unit=unit, allow=goal.allow, ban=goal.ban, rarities=RARITIES)
        self.table = replace(self.table, ends=self._ends(goal.worth_div), floor=FLOOR * goal.worth_div)
        self.kept, self.exactly = (), {}        # 가진 아이템의 줄들(levels_of)과 {(번호, 레벨): 그 레벨을 아는 줄의 번호}

    def levels_of(self, item: Item) -> tuple:
        """아이템의 줄들과 실제 요구 레벨 ((번호, 레벨, 옵션들), …). 절사의 징조를 안 쓰는 목표면 없다. 분열된 줄은 지워지지 않으니 뺀다"""
        found = defaultdict(set)
        for x in item.lines if self.levels else ():
            if x.side and not MARKS[x.kind] & LOCK:
                code = self.decode(replace(item, lines=(x,), rarity='Rare', quality=0)) & ~7
                found[code, self.options[x.mod_id].level].add(x.mod_id)
        return tuple((*at, tuple(sorted(mods))) for at, mods in sorted(found.items()))

    def keep(self, kept: tuple) -> 'GoalBook':
        """가진 아이템에서 앞으로 갈 때 쓸 책. 그 줄들(levels_of)을 실제 요구 레벨로 따로 두고, 새로 붙는 줄은 그 레벨들을 경계로 나눈다.
        나머지 번호와 제작의 차례는 그대로라, 처음의 줄이 다 없어진 뒤는 푼 표에 이어진다(Exact)"""
        b = copy.copy(self)
        b.kept, b.exactly, b.lines, b.masks, b.tiers = kept, {}, [*self.lines], [*self.masks], [*self.tiers]
        none, bounds, turns = [0.0] * len(self.recipes.columns), sorted({lv for _, lv, _ in kept}), defaultdict(list)
        for code, level, mods in kept:
            x = self.lines[code // 8 - 1]
            own = b._line(replace(x, weights=none, members=[], levels=[float(v == level) for v in self.levels], same=code // 8, held=1), self.masks[code // 8 - 1], [self.options[m] for m in mods])
            b.exactly[code, level] = own
            turns[code].append(own)
        for row, x in enumerate(self.lines, 1):
            parts, hit = defaultdict(list), self.masks[row - 1]
            for o in self.tiers[row - 1]:
                parts[bisect.bisect(bounds, o.level)].append((o, self.sort.classes(o)[hit]))
            if len(parts) < 2:
                continue
            b.lines[row - 1] = replace(x, weights=none, members=[])
            for _, part in sorted(parts.items()):
                each = {o.group: none for o in self.tiers[row - 1]}
                for o, share in part:
                    each[o.group] = [v + w for v, w in zip(each[o.group], self._weights(o, share))]
                members = [*each.values()] + [none] * (x.copies - len(each))          # 그 등급이 없는 묶음도 한 무리에 든다
                sub = b._line(replace(x, weights=[sum(ws) / len(members) for ws in zip(*members)], members=[] if all(m == members[0] for m in members) else members, levels=self._spread(part), same=row), hit, [o for o, _ in part])
                for o, _ in part:
                    b.exactly.setdefault((row * 8, o.level), sub)
        change = lambda s: replace(s, changes=(*s.changes, *((own, to, w) for code, to, w in s.changes for own in turns[code]))) if s.changes else s
        b.actions = [(replace(a, steps=tuple(map(change, a.steps))), *more) for a, *more in self.actions]
        b.table = replace(self.table, lines=b.lines, actions=[a[0] for a in b.actions])
        return b

    def common(self, key, held=True):
        """잘게 나누지 않은, 푼 표의 번호. held가 거짓이면 처음의 줄은 그대로 둔다"""
        return pack(x.same * 8 | c & 7 if (x := self.lines[(c >> 3) - 1]).same and (held or not x.held) else c for c in codes(key))

    def _ends(self, worth):
        """목표를 다 채운 것들과 그 값. 품질을 발라야 채워지는 것은 기폭제 값을 뺀다"""
        def half(side, bits, boost):
            ways = [[i * 8 + m for i, x in enumerate(self.lines, 1) if x.side == side and self._puts(i * 8, bit, boost) for m in range(8) if x.marks >> m & 1] for bit in bits]
            out = {}                # {줄들: 품질로 채운 줄의 가장 적은 수}
            for xs in product(*ways):
                many = Counter(self.lines[x // 8 - 1].group for x in xs)
                if not any(sum(bool(x & m) for x in xs) > 1 for m in (OFFER, MADE)) and all(many[self.lines[x // 8 - 1].group] <= self.lines[x // 8 - 1].copies for x in xs):
                    xs, weak = tuple(sorted(xs)), len(self._weak(xs, bits))
                    out[xs] = min(weak, out.get(xs, weak))
            return dict(sorted(out.items()))
        ends = {}
        for boost in self._boosts():
            left = worth - self._boost_cost(boost)
            for (a, m), (b, n) in product(*(half(s, bits, boost).items() for s, bits in enumerate(self.sort.masks))) if left > 0 else ():
                key = pack(a + b)
                if key not in ends and not any(sum(bool(x & f) for x in a + b) > 1 for f in (OFFER, MADE)) and self._allowed(a + b, boost, m + n):
                    ends[key] = [left, left]
        if not ends:
            raise ToolError('bad_input', f'{self.base} {self.level}: 이 목표를 다 채우는 아이템이 없다. 한 아이템에 함께 못 붙는 옵션(스킬 레벨끼리 …)을 같이 적었는지 본다')
        return ends

    def _boosts(self):
        """안 바르는 것부터, 싼 차례로"""
        return [None, *sorted(self.sort.boosts, key=lambda b: b.cost)]

    def _boost_cost(self, boost):
        return boost.cost / self.recipes.unit if boost else 0.0

    def _fills(self, code, boost):
        """이 줄이 채우는 칸들"""
        hit = self.masks[(code >> 3) - 1]
        return self.sort.filled(hit, boost) if boost else hit & self.sort.base

    def _puts(self, code, bit, boost):
        """이 줄을 그 칸에 놓을 수 있나. "*" 칸에는 아무 줄이나 놓는다"""
        return bool(bit & self.sort.free or self._fills(code, boost) & bit)

    def _weak(self, xs, bits):
        """줄마다 그 칸에 놓았을 때 품질로 채운 줄들. "*" 칸에 놓은 줄은 품질이 없어도 된다"""
        return [x for x, bit in zip(xs, bits) if not bit & self.sort.free and not self._fills(x, None)]

    def _allowed(self, xs, boost, weak):
        """이 줄들에 그 품질을 바를 수 있고, 한 종류의 기폭제로 되나. weak = 품질로 채운 줄의 수"""
        return not boost or (boost.quality <= QUALITY or any(self.masks[(x >> 3) - 1] & self.sort.more for x in xs)) and not (boost.alone and weak > 1)

    def finish(self, key, skip=None):
        """다 채운 아이템이면 (품질 | None, 품질로 채운 줄들). skip 칸은 다른 것으로 채운다고 본다. 아니면 None"""
        have = [c for c in codes(key) if self.lines[(c >> 3) - 1].side < 2]
        for boost in self._boosts():
            weak = []
            for side, bits in enumerate(self.sort.masks):
                bits = list(bits)
                if skip is not None and 1 << skip in bits:
                    bits.remove(1 << skip)
                mine = [c for c in have if self.lines[(c >> 3) - 1].side == side]
                ways = [self._weak(xs, bits) for xs in permutations(mine, len(bits)) if all(self._puts(c, bit, boost) for c, bit in zip(xs, bits))]
                if not ways:
                    break
                weak += min(ways, key=len)
            else:
                if self._allowed(have, boost, len(weak)):
                    return boost, sorted(weak)
        return None

    def raw(self, item: Item) -> Item:
        return self._unraised(item)[0]

    def _unraised(self, item: Item) -> tuple[Item, str | None]:
        """품질을 바른 아이템이면 바르기 전의 수치로. 어느 기폭제인지 글에 없던 아이템(종류를 읽기 전에 저장한 매물)은 등급의 범위에 맞는 것 가운데 목표를 가장 적게 채우는 것으로 본다.
        -> (아이템, 기폭제의 규칙 id. 하나로 가려지지 않으면 None)"""
        if not item.quality or not self.sort.kinds:
            return item, None
        tags = {k.partition(':')[2] for k in item.props if k.startswith('품질:')}
        told = [r for r in self.sort.kinds if r.when.get('raises') in tags]
        found = []
        for r in told or self.sort.kinds:
            score, lines = 0, []
            for x in item.lines:
                o = self.options.get(x.mod_id) if x.side else None
                if o:
                    spans, stats = {s: (lo, hi) for s, lo, hi in o.ranges}, []
                    for s, v in x.stats:
                        lo, hi = spans.get(s, (None, None))
                        if v is not None and lo is not None:
                            if s in r.when.get('stats', ()):
                                v = max(plain(abs(v), item.quality), lo) * (-1 if v < 0 else 1)
                            if not lo <= abs(v) <= hi:
                                break
                            hit = self.sort.hits('PS'.index(o.side), s, o.level, abs(v))
                            score += 2 * (hit & self.sort.base).bit_count() + self.sort.filled(hit).bit_count()
                        stats.append((s, v))
                    else:
                        lines.append(replace(x, stats=tuple(stats)))
                        continue
                    break
                lines.append(x)
            else:
                found.append((score, r.id, replace(item, lines=tuple(lines), quality=0)))
        return (min(found, key=lambda x: x[:2])[2], found[0][1] if len(found) == 1 and (told or not tags) else None) if found else (item, None)

    def owned(self, item: Item | None, rule) -> int:
        """아이템에 이 기폭제로 이미 발린 품질"""
        return item.quality if item and item.quality and self._unraised(item)[1] == rule.id else 0

    def decode(self, item: Item) -> int:
        """아이템 -> 표의 번호. 못 옮기면 ValueError(까닭)"""
        own, xs, seen = [x for x in item.lines if x.side], [], Counter()
        for x in own:
            if x.hidden or x.kind not in MARKS:
                raise ValueError('안 드러난 줄이나 표시를 모르는 줄')
            if x.mod_id not in self.lookup:
                raise ValueError('이 베이스의 옵션표에 없는 줄')
            o = self.options[x.mod_id]
            if o.side != x.side:
                raise ValueError('접두와 접미가 옵션표와 다름')
            hit = 0
            for stat, v in x.stats:
                hit |= self.sort.hits('PS'.index(x.side), stat, o.level, None if v is None else abs(v))
            if hit not in self.lookup[x.mod_id]:
                raise ValueError('수치가 그 등급의 범위 밖')
            code, flag = self.lookup[x.mod_id][hit], MARKS[x.kind]
            code = code if flag & LOCK else self.exactly.get((code, o.level), code)
            line = self.lines[code // 8 - 1]
            if flag == LOCK and not line.marks >> LOCK & 1 and line.marks >> (LOCK | MADE) & 1:
                flag |= MADE
            if not self.recipes.distinguish and flag == MADE and line.marks == PLAIN_MARKS:
                flag = PLAIN
            if not line.marks >> flag & 1:
                raise ValueError('이 옵션이 가질 수 없는 표시')
            seen[line.group] += 1
            if seen[line.group] > line.copies:
                raise ValueError('같은 묶음의 옵션이 둘')
            xs.append(code + flag)
        if item.rarity in self.markers:
            xs.append(self.markers[item.rarity])
        most = {'Rare': 3, 'Magic': 1}.get(item.rarity, 0)
        if any(sum(x.side == s for x in own) > most for s in 'PS') or any(sum(bool(x & f) for x in xs) > 1 for f in (OFFER, MADE)):
            raise ValueError('줄 수가 넘침')
        key = pack(xs)
        return key if not self.kept or any(self.lines[(c >> 3) - 1].held for c in xs) else self.common(key)

    @lru_cache(None)
    def label(self, row):
        """줄 하나를 목표의 낱말로"""
        tiers, hit = self.tiers[row - 1], self.masks[row - 1]
        names = sorted({n for o in tiers for n in self.sort.names(o, hit)}) if hit else []
        if names:
            return '/'.join(names)
        near = sorted({n for o in tiers for n in self.sort.names(o, ~0)}) if len({o.ladder for o in tiers}) == 1 else []
        return '/'.join(near) + ' 미달' if near else JUNK_KO

    def name(self, code):
        mark = ' '.join(v for k, v in KIND_KO.items() if code & k)
        return f'{mark} {self.label(code >> 3)}'.strip()

    def shape(self, key):
        return ' · '.join([self.name(c) for c in codes(key)]) or '빈 레어'


def packed(path, data):
    """zstd로 눌러 적는다(윈도우에는 그 프로그램이 없어 파이썬의 zstandard로). 다 적은 뒤에 이름을 바꾸므로 반만 적힌 것을 읽지 않는다"""
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        if base.host.WINDOWS:
            import zstandard
            with open(tmp, 'wb') as f:
                f.write(zstandard.ZstdCompressor(level=3, threads=4).compress(data))
        else:
            subprocess.run(['zstd', '-q', '-f', '-T4', '-3', '-o', tmp], input=data, check=True)
        base.host.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def unpacked(path):
    if base.host.WINDOWS:
        import zstandard
        with open(path, 'rb') as f:
            return zstandard.ZstdDecompressor().stream_reader(f).read()
    return subprocess.run(['zstd', '-q', '-d', '-c', path], stdout=subprocess.PIPE, check=True).stdout


def ordered(rows):
    """Solved와 만들어 보는 프로그램(numbers.walk)이 읽는 차례"""
    return rows[np.lexsort((rows['lo'], rows['hi'], rows['goal']))]


def make(table, path):
    """표를 풀어 path에 눌러 적는다"""
    raw = f'{path}.{os.getpid()}.raw.tmp'
    try:
        table.solve(raw)
        packed(path, ordered(np.fromfile(raw, ROW)).tobytes())
    finally:
        if os.path.exists(raw):
            os.unlink(raw)


class Solved:
    """푼 표 하나나 그 일부. 값이 있는 상태만 ordered의 차례로 들어 있다"""

    def __init__(self, rows):
        self._rows = rows
        self._at = [np.searchsorted(self._rows['goal'], g) for g in (0, 1, 2)]

    @classmethod
    def read(cls, path):
        return cls(np.frombuffer(unpacked(path), ROW))

    def column(self, goal):
        return self._rows[self._at[goal]:self._at[goal + 1]]

    def get(self, goal, key):
        rows, lo, hi = self.column(goal), np.uint64(key & (2**64 - 1)), np.uint64(key >> 64)
        a, b = np.searchsorted(rows['hi'], hi), np.searchsorted(rows['hi'], hi, 'right')
        i = a + np.searchsorted(rows['lo'][a:b], lo)
        return rows[i] if i < b and rows['lo'][i] == lo else None

    def columns(self, goal):
        """만들어 보는 프로그램(numbers.walk)에 줄 것. 앞의 것부터 찾는다"""
        return [self.column(goal)]

    def at(self, goal, key):
        """그 상태의 줄이 적힌 번호"""
        return key

    def ask(self, keys):
        """답이 모두 들어 있다"""


class Exact:
    """가진 아이템에서 가는 길(GoalBook.keep의 번호)을 푼 표에 이은 것. 표에는 줄의 실제 요구 레벨이 없어, 처음의 줄이 남은 상태는 물은 것(ask)에서 가는 길만 따로 푼다"""

    def __init__(self, book, base):
        self._book, self._base, self._rows, self._asked = book, base, ({}, {}), set()

    def ask(self, keys):
        new = [k for k in dict.fromkeys(keys) if k not in self._asked and self._book.common(k) != k]
        for r in numbers.exact(self._book.table, [self._base.column(g) for g in (0, 1)], new, RARELY) if new else ():
            self._rows[r['goal']].setdefault(whole((r['lo'], r['hi'])), r)       # 먼저 푼 것이 그대로 남아 차례가 이어진다
        self._asked.update(new)

    def at(self, goal, key):
        return key if key in self._rows[goal] else self._book.common(key)

    def get(self, goal, key):
        row = self._rows[goal].get(key)
        return self._base.get(goal, self._book.common(key)) if row is None else row if row['value'] > 0 else None

    def columns(self, goal):
        return [ordered(np.array([*self._rows[goal].values()], ROW)), self._base.column(goal)]


def whole(pair):
    return int(pair[0]) | int(pair[1]) << 64


class Goal:
    """목표 하나의 풀이 전부. 표가 같은 베이스와 레벨은 한 번만 푼다"""

    def __init__(self, goal: GearGoal, prices, per_div, now=None):
        """prices, per_div = 표를 푼 시세. now = 보일 재료비와 값을 셀 시세(PriceTable). 안 주면 같은 것이다"""
        self.goal, self.category, self.per_div = goal, category(goal), per_div
        self.prices, self.now, self.now_div = prices, now.ex if now else prices, now.ex_per_div if now else per_div
        self.worth_ex, self.lost = goal.worth_div * self.now_div, set()         # lost = 지금 값을 몰라 길을 빼게 한 재료들
        rules, groups = gamedata.craft_rules(), {}
        self.targets = Targets(goal, rules, prices, [o for name in goal.bases for o in gamedata.craft_options(name)])
        for level, name in product(goal.ilvls, goal.bases):
            b = GoalBook(name, self.category, level, gamedata.craft_options(name), rules, prices, self.targets, goal, per_div)
            groups.setdefault(b.table.data(), []).append(b)
        self.groups = list(groups.values())
        self.of = {(b.base, b.level): (i, b) for i, g in enumerate(self.groups) for b in g}
        self.paths = [self._file(data) for data in groups]
        self._books, self._solved, self.part, self.implicit = {}, {}, None, gamedata.needs(goal.implicit) if goal.implicit else ()

    @staticmethod
    def _file(data):
        return base.var('craft', hashlib.sha256(data + numbers.code_mark().encode()).hexdigest()[:24] + '.bin.zst')

    def solve(self, item: Item | None = None):
        """아이템을 주면 그 표에서, 그 아이템의 분열 줄이 다 있는 것만 푼다. 못 옮기는 아이템이면 ValueError(까닭)"""
        tables = [(i, group[0].table) for i, group in enumerate(self.groups)]
        if item:
            i, _, key = self.place(item)
            if not os.path.exists(self.paths[i]):               # 표 전체를 이미 풀었으면 그것을 쓴다
                tables[i] = i, replace(tables[i][1], root=pack(c for c in codes(key) if c & LOCK))
                self.paths[i] = self._file(tables[i][1].data())
            tables = [tables[i]]
        for i, table in tables:
            if not os.path.exists(self.paths[i]):
                make(table, self.paths[i])
            os.utime(self.paths[i])

    # ---- 길에서 지나는 상태만 남긴 작은 표 ----

    def way(self, item: Item, at: str) -> bytes | None:
        """이 아이템에서 푼 대로 만들 때 지나는 상태의 줄들과, 그 표를 푼 시세. 남는 길이 없거나 상태가 너무 많으면 None"""
        rows = []
        for column in (0, 1):
            key, b, i, row = self.worth(item, column)
            if row is None:
                continue
            try:
                w = numbers.walk(b.table, key, self.solved(i).columns(column), column)
            except ValueError:
                continue
            rows += [r for r in (self.solved(i).get(column, k) for k in w.keys) if r is not None]
        head = json.dumps({'at': at, 'ex': self.prices, 'ex_per_div': self.per_div, 'base': b.base, 'level': b.level, 'kept': b.kept})
        return head.encode() + b'\n' + ordered(np.array(rows, ROW)).tobytes() if rows else None

    def follow(self, base_ko, level, kept, rows: bytes, item: Item) -> bool:
        """그 작은 표에 이 아이템이 있으면 그것으로 답한다. kept = 그 표에서 실제 요구 레벨로 둔 줄들. 못 옮기는 아이템이면 ValueError(까닭)"""
        i, b, _ = self.place(item)
        raw, part = b.raw(item), Solved(np.frombuffer(rows, ROW))
        if self.of[base_ko, level][0] != i:
            return False
        book = b.keep(tuple((code, lv, tuple(mods)) for code, lv, mods in kept)) if kept else b
        key = book.decode(raw)
        found = [c for c in (0, 1) if part.get(c, key) is not None]
        if not found:
            return False
        known = {(code, lv) for code, lv, _ in book.kept}
        new = {book.exactly.get((code, lv), code) for code, lv, _ in b.levels_of(raw) if (code, lv) not in known}         # 그 뒤에 붙어서, 표를 풀 때는 실제 레벨을 몰랐던 줄
        if new and any(self._lowers(book, part, c, key, new) for c in found):
            return False
        self._solved[i], self.part = part, book
        return True

    @staticmethod
    def _lowers(b, part, column, key, rows) -> bool:
        """이 줄들이 남아 있는 채로 요구 레벨이 가장 낮은 줄을 지우는 길인가"""
        try:
            w = numbers.walk(b.table, key, part.columns(column), column)
        except ValueError:
            return True
        return any(a >= 0 and any(s.lowest for s in b.actions[a][0].steps) and any(c & ~7 in rows and not c & LOCK for c in codes(k)) for k, a in zip(w.keys, w.actions.tolist()))

    def place(self, item):
        """(자리, 책, 표의 번호)"""
        if (item.base, item.ilvl) not in self.of:
            raise ValueError('목표에 없는 베이스나 레벨')
        if item.corrupted or item.sanctified or item.rarity not in RARITIES:
            raise ValueError('타락, 성화했거나 고유 아이템')
        have = fields(item)
        if not all(meets(n, have) for n in self.implicit):
            raise ValueError('기본 옵션이 목표와 다름')
        i, b = self.of[item.base, item.ilvl]
        return i, b, b.decode(b.raw(item))

    def solved(self, i) -> Solved:
        if i not in self._solved:
            self._solved[i] = Solved.read(self.paths[i])
        return self._solved[i]

    def drop(self, i):
        """읽어 둔 표를 메모리에서 내린다"""
        self._solved.pop(i, None)

    def _spot(self, item: Item) -> tuple:
        """(표의 번호, 책, 자리). 절사의 징조를 쓰는 목표면, 아이템의 줄이 저마다의 실제 요구 레벨인 책과 그 아이템만의 자리다"""
        i, b, key = self.place(item)
        if self.part:
            return self.part.decode(b.raw(item)), self.part, i
        if not (kept := b.levels_of(b.raw(item))):
            return key, b, i
        at = b.base, b.level, kept
        if at not in self._books:
            self._books[at] = b.keep(kept)
        b = self._books[at]
        key = b.decode(b.raw(item))
        at = i, kept, key
        if at not in self._solved:
            self._solved[at] = Exact(b, self.solved(i))
        return key, b, at

    def look(self, items) -> None:
        """여러 아이템의 길을 나란히 풀어 둔다. 하나에 0.1~1초 걸린다"""
        spots = {at: key for key, _, at in map(self._spot, items)}
        numbers.library()
        with ThreadPoolExecutor(base.CPUS) as pool:
            list(pool.map(lambda at: self.solved(at).ask([spots[at]]), spots))

    def worth(self, item: Item, column) -> tuple | None:
        """(표의 번호, 책, 자리, 푼 줄 | None). 줄이 None이면 이 아이템으로는 남지 않는다"""
        key, b, i = self._spot(item)
        self.solved(i).ask([key])
        return key, b, i, self.solved(i).get(column, key)

    # ---- 길 ----

    def _chance(self, b, i, column, key, row):
        """이 제작에서 본보기로 든 결과가 나올 확률. 뼈에서 고르는 것은 풀이의 값이 큰 쪽이다"""
        act = b.actions[int(row['action'])][0]
        run = numbers.Raiser(replace(b.table, actions=[act], ends={}, strict=(0,), root=0), key, 1e9, 1, 10**6, whole=True)
        found = [self.solved(i).get(column, k) for k in run.keys]
        run.solve([0.0 if f is None else float(f['value']) for f in found], 1e9)
        at, p = run.outcomes(0, 0, 0)
        same = lambda k: b.common(k, held=False)             # 새로 붙은 줄은 같은 줄이면 레벨이 달라도 같은 결과로 센다
        want = same(whole(row['example']))
        return float(sum(q for j, q in zip(at, p) if same(run.keys[j]) == want)), float(sum(q * float(found[j]['p']) for j, q in zip(at, p) if found[j] is not None))

    def steps(self, b, i, column, key, item: Item | None = None) -> tuple[CraftStep, ...]:
        """잘 풀렸을 때의 차례"""
        names = defaultdict(list)           # 아직 남아 있는 처음의 줄들. 같은 무리의 줄이 여럿이면 지울 때마다 하나씩 뺀다
        for x in b.raw(item).lines if item else ():
            if x.side:
                names[b.decode(replace(item, lines=(x,), rarity='Rare', quality=0)) >> 3].append(x.text.replace('\n', ' / '))

        def say(c):
            left = next((r for r in (c >> 3, b.common(c) >> 3, *(r for r in names if b.lines[r - 1].same == c >> 3)) if names.get(r)), None)
            return names[left].pop(0) if left else b.name(c)
        out = []
        while (row := self.solved(i).get(column, key)) is not None and row['action'] >= 0:
            key = self.solved(i).at(column, key)
            to = whole(row['example'])
            act, _, r, omens, mats = b.actions[int(row['action'])]
            rough = b.common if b.common(to) == to else int         # 처음의 줄이 다 없어지면 남은 줄이 표의 번호로 바뀐다
            a, z = (Counter(c for c in codes(k) if c not in b.markers.values()) for k in (rough(key), to))
            gone, new = a - z, z - a
            cut = whole(row['cut'])
            turned = lambda c, n: n & LOCK and b.common(c) >> 3 == n >> 3          # 분열된 줄도 그렇다
            lose = list(codes(cut)) if cut else [c for c in gone.elements() if not any(c >> 3 == n >> 3 or turned(c, n) for n in new)]
            out.append(CraftStep(materials=named(r, omens, mats), cost_ex=self.bill(mats),lose=tuple(map(say, lose)), gain=tuple(b.name(c) for c in new.elements()),
                                 chance=min(1.0, self._chance(b, i, column, key, row)[0]), assumed=bool(act.guess)))
            after = self.solved(i).get(column, to)
            if after is None or after['value'] <= row['value']:
                raise RuntimeError('본보기의 차례가 이어지지 않는다')
            key = to
        done = b.finish(key)
        last = self._quality(b, *done, item) if done and done[0] else None
        return (*out, last) if last and last.materials else tuple(out)

    @staticmethod
    def _catalyst(b, boost, weak, item):
        """(다 만든 뒤에 바를 기폭제의 규칙, 바를 개수)"""
        rule = next((boost.stats[s] for c in weak for o in b.tiers[(c >> 3) - 1] for s, *_ in o.ranges if s in boost.stats), next(iter(boost.stats.values())))
        return rule, max(0, boost.use - b.owned(item, rule))

    def _quality(self, b, boost, weak, item=None) -> CraftStep:
        """다 만든 뒤에 바르는 기폭제. 아이템에 그 품질이 이미 있으면 모자란 만큼만"""
        rule, more = self._catalyst(b, boost, weak, item)
        mats = ((rule.materials[0][0], more),) if more else ()
        words = [self.targets.word(n) for n in range(len(self.targets.slots)) if any(b._fills(c, boost) >> n & 1 for c in weak)]
        return CraftStep(materials=named(rule, (), mats), cost_ex=self.now.get(rule.materials[0][0], 0.0) * more, lose=(), gain=(f"품질 {boost.use}%로 {' · '.join(words)}",), chance=1.0, assumed=False)

    def _spent(self, row):
        """드는 재료비(div). 다 채운 아이템의 값에서 뺀 기폭제 값까지"""
        return max(float(row['cost']), min(1.0, float(row['p'])) * self.goal.worth_div - float(row['value']))

    def saved(self, b, i, column, key, row, item) -> float:
        """이미 발린 품질 덕에 안 드는 기폭제 값(ex). 푼 표는 늘 새로 바른다고 센다. 제작하는 동안 품질은 그대로 남는다고 본다"""
        if not item or not item.quality:
            return 0.0
        while (now := self.solved(i).get(column, key)) is not None and now['action'] >= 0:
            key = whole(now['example'])
        done = b.finish(key)
        if not done or not done[0]:
            return 0.0
        rule, more = self._catalyst(b, *done, item)
        return min(1.0, float(row['p'])) * (done[0].cost - self.prices[rule.materials[0][0]] * more)

    def rough(self, b, i, column, key, row, item, buy_ex) -> float:
        """지금 환율로 본 남는 돈(ex). 재료비는 표를 푼 시세의 것이다"""
        return min(1.0, float(row['p'])) * self.worth_ex - self._spent(row) * self.per_div + self.saved(b, i, column, key, row, item) - buy_ex

    def bill(self, mats) -> float | None:
        """재료들의 지금 값(ex). 하나라도 값을 모르면 None이고, 그 재료를 lost에 적는다"""
        gone = {m for m, _ in mats if self.now.get(m) is None}
        self.lost |= gone
        return None if gone else sum(max(self.now[m], 0.01) * n for m, n in mats)

    def _moved(self, b, w, item) -> float | None:
        """그 길의 재료비가 표를 푼 시세에서 지금 시세로 오면서 는 만큼(ex). 길에서 쓰는 재료의 지금 값을 모르면 None.
        제작마다 쓴 횟수와 마지막에 바르는 기폭제는 여러 번 만들어 본 것(w)에서 센다"""
        runs, out = len(w.spent), 0.0
        for a, n in enumerate(np.bincount(w.actions[w.edges[:, 0]], w.edges[:, 2])) if len(w.edges) else ():
            if n:
                now = self.bill(b.actions[a][4])
                if now is None:
                    return None
                out += n / runs * (now - b.actions[a][0].cost * self.per_div)
        ends = Counter({0: runs}) if w.actions[0] < 0 else Counter()
        for _, to, n in w.edges.tolist():
            if n and to >= 0 and w.actions[to] < 0:
                ends[to] += n
        for at, n in ends.items() if self.targets.boosts else ():
            boost, weak = b.finish(w.keys[at])
            if boost:
                rule, more = self._catalyst(b, boost, weak, item)
                m = rule.materials[0][0]
                if more and self.bill([(m, more)]) is None:
                    return None
                out += n / runs * more * (self.now.get(m, 0.0) - self.prices[m])
        return out

    def path(self, item: Item, column, start, buy_ex) -> CraftPath | None:
        """이 아이템에서 목표까지의 길. 확률과 순서는 표의 것이고, 재료비와 값은 지금 시세로 다시 센 것이다. 목표에 못 닿은 것은 0으로 친다.
        운이 나쁠 때의 재료비와 갈래 그림도 여러 번 만들어 본 것에서 센다. 길이 없거나 지금 값을 모르는 재료를 쓰는 길이면 None"""
        key, b, i, row = self.worth(item, column)
        if row is None:
            return None
        done, before = min(1.0, float(row['p'])), self._spent(row) * self.per_div - self.saved(b, i, column, key, row, item)
        try:
            w = numbers.walk(b.table, key, self.solved(i).columns(column), column)
            more = self._moved(b, w, item)
        except ValueError:                      # 지나는 상태가 너무 많다. 잘 풀렸을 때의 차례에서 바뀐 비율로 본다
            w, more = None, self._shifted(b, i, column, key, before)
        if more is None:
            return None
        cost = max(0.0, before + more)
        out = CraftPath(start=start, listing=None, buy_ex=buy_ex, done=done, cost_ex=cost, cost_high_ex=None, net_ex=done * self.worth_ex - buy_ex - cost, lose=None, worst_ex=None, wear_pct=None, enough=True,
                        steps=self.steps(b, i, column, key, item), branches=())
        if not w:
            return out
        last = before - float(row['cost']) * self.per_div           # 기폭제 값은 다 만든 뒤에 든다
        return replace(out, cost_high_ex=(float(np.quantile(w.spent, 0.9)) * self.per_div + last) * (cost / before if before > 0 else 1.0), branches=self._branches(b, w))

    def _shifted(self, b, i, column, key, before) -> float | None:
        old = new = 0.0
        while (row := self.solved(i).get(column, key)) is not None and row['action'] >= 0:
            act, now = b.actions[int(row['action'])], self.bill(b.actions[int(row['action'])][4])
            if now is None:
                return None
            old, new, key = old + act[0].cost * self.per_div, new + now, whole(row['example'])
        return before * (new / old - 1) if old else 0.0

    def _filled(self, b, key):
        """채운 칸들 [(칸, 분열됐나, 품질을 발라야 채우나)]"""
        out = set()
        for c in codes(key):
            side = b.lines[(c >> 3) - 1].side
            if side < 2:
                now, hit = b._fills(c, None), self.targets.filled(b.masks[(c >> 3) - 1])
                out |= {(i, bool(c & LOCK), not now >> i & 1) for i in range(len(self.targets.slots)) if hit >> i & 1}
        return tuple(sorted(out))

    def _branches(self, b, w) -> tuple[CraftBranch, ...]:
        """지나간 상태를 채운 칸이 같은 것끼리 한 고비로 묶고, 가장 자주 지나는 고비만 남긴다. 나머지는 접는다:
        고비를 떠나 다음 고비로 가는 확률과 그때까지 쓰는 재료비는, 되풀이한 것과 접은 곳에서 한 일까지 센 것이다"""
        spots = [self._filled(b, k) for k in w.keys]
        if w.actions[0] < 0:
            return ()
        every = list(dict.fromkeys(s for s, a in zip(spots, w.actions) if a >= 0))
        at, n = {s: i for i, s in enumerate(every)}, len(every)
        moves, spent, used = np.zeros((n, n + 2)), np.zeros(n), defaultdict(Counter)
        for frm, to, count in w.edges.tolist():
            i, a = at[spots[frm]], int(w.actions[frm])
            moves[i, n + 1 if to < 0 else n if w.actions[to] < 0 else at[spots[to]]] += count
            spent[i] += count * (self.bill(b.actions[a][4]) or 0.0)       # 값을 모르는 재료는 안 지나간 갈래에만 있다(path)
            used[i][a] += count
        seen = np.flatnonzero(moves.sum(1))
        total = moves[seen].sum(1)
        inner, ends = moves[np.ix_(seen, seen)] / total[:, None], moves[seen][:, n:] / total[:, None]
        often = np.linalg.inv(np.eye(len(seen)) - inner)
        reach = often[0] / np.diag(often)               # 한 번 만드는 동안 이곳을 지날 확률
        keep = sorted({0, *(i for i in np.argsort(-reach, kind='stable')[:TURNS].tolist() if reach[i] >= SELDOM)})
        rest = [i for i in range(len(seen)) if i not in keep]
        full = np.concatenate([inner[:, keep], ends, (spent[seen] / total)[:, None]], 1)
        through = full[keep] + inner[np.ix_(keep, rest)] @ np.linalg.solve(np.eye(len(rest)) - inner[np.ix_(rest, rest)], full[rest])
        stay = np.diag(through).copy()
        np.fill_diagonal(through, 0)
        through /= (1 - stay)[:, None]
        through, cost = through[:, :-1], through[:, -1]
        order = [0]                                     # 시작에서 가까운 것부터
        for i in order:
            order += [j for j in np.argsort(-through[i, :len(keep)], kind='stable').tolist() if through[i, j] >= FAINT and j not in order]
        out, name = [], lambda spots: tuple(('분열 ' if locked else '') + self.targets.word(i) + ("(품질로)" if weak else "") for i, locked, weak in spots)
        for i in order:
            here, acts = every[seen[keep[i]]], used[seen[keep[i]]]
            most = [b.actions[a] for a, c in acts.most_common(3) if c >= acts.total() * 0.15]
            ways = []
            for j in np.argsort(-through[i], kind='stable').tolist():
                end = j - len(keep)
                if through[i, j] < FAINT:
                    continue
                to = every[seen[keep[j]]] if end < 0 else here
                ways.append(CraftWay(chance=float(through[i, j]), gain=name([x for x in to if x not in here]), lose=name([x for x in here if x[0] not in {t for t, *_ in to}]),
                                     next=order.index(j) if end < 0 else None, end=None if end < 0 else ('완성', '버림')[end]))
            whole = sum(x.chance for x in ways)
            out.append(CraftBranch(have=name(here), materials=tuple(dict.fromkeys(m for _, _, r, omens, mats in most for m in named(r, omens, mats))), cost_ex=float(cost[i]),
                                   assumed=any(a.guess for a, *_ in most), ways=tuple(replace(x, chance=x.chance / whole) for x in ways)))
        return tuple(out)

    # ---- 확률을 모르는 제작에 거는 길 ----
    # 규칙표의 when.may(성공하면 무엇이 되나)로 성공한 뒤의 값만 세고, 성공할 확률은 지어내지 않는다. 대신 몇 %를 넘어야 지금 길보다 나은지를 낸다

    def chances(self, item: Item, start, listing, buy_ex) -> tuple[CraftChance, ...]:
        """제작마다 가장 나은 것 하나씩. 지금 아이템과, [추정]까지 넣은 길에서 잘 풀렸을 때 지나는 아이템들에 걸어 본다"""
        key, b, i, _ = self.worth(item, 1)
        spots, out = [key], []
        while (row := self.solved(i).get(1, spots[-1])) is not None and row['action'] >= 0:
            spots.append(whole(row['example']))
        steps = self.steps(b, i, 1, key, item)
        if any(s.cost_ex is None for s in steps):       # 값을 모르게 된 재료가 든 길
            return ()
        for r in gamedata.craft_rules():
            if r.when.get('off') and r.id not in self.goal.allow or r.id in self.goal.ban or not fits(r.when, self.category, b.level) or any(b.recipes.prices.get(m) is None for m, _ in r.materials):
                continue
            for may in r.when.get('may', ()):
                if self.part and may['do'] in ('add', 'replace'):        # 길 밖의 아이템의 값을 알아야 센다
                    continue
                find = {'add': self._may_add, 'replace': self._may_replace, 'enchant': self._may_enchant, 'scale': self._may_scale}[may['do']]
                found = [(*x, n) for n, k in enumerate(spots) for x in find(b, i, k, r, may, item if not n or may['do'] != 'scale' else None)]     # 품질은 뒤의 아이템에도 남지만, 줄의 실제 수치는 지금 아이템만 안다
                if found:
                    _, need, mats, luck, names, p, left, n = max(found, key=lambda x: x[0])
                    out.append((need, CraftChance(start=start, listing=listing, buy_ex=buy_ex, before=steps[:n], materials=mats, cost_ex=self._mats_cost(mats) * self.now_div, done_after=p, left_ex=left * self.per_div,
                                                  luck=f'{luck}. 성공이 {need:.0%}를 넘으면 지금 길보다 낫다(실패한 것은 0으로 침)', candidates=tuple(names[:CANDIDATES]))))
        return tuple(x for _, x in sorted(out, key=lambda x: x[0]))

    def _mats_cost(self, mats):
        """재료들의 지금 값(div). 값을 모르게 된 것이 있으면 무한이라 걸지 않는다"""
        self.lost |= {m for m, *_ in mats if self.now.get(m) is None}
        return sum(self.now.get(m, math.inf) * n for m, _, n in mats) / self.now_div

    def _after(self, i, key):
        """(값, 완성할 확률, 더 드는 재료비)"""
        row = self.solved(i).get(1, key)
        return (0.0, 0.0, 0.0) if row is None else (float(row['value']), min(1.0, float(row['p'])), self._spent(row))

    def _bet(self, b, i, key, mats, after, item, share=1.0):
        """[(잘될 때 느는 돈, 넘어야 하는 확률)]이나 []. after = 성공한 뒤의 값, share = 후보 가운데 바라는 것의 몫. 견주는 지금 길도 이미 발린 품질만큼 덜 든다"""
        row = self.solved(i).get(1, key)
        kept = 0.0 if row is None else self.saved(b, i, 1, key, row, item) / self.per_div
        need = (self._after(i, key)[0] + kept + self._mats_cost(mats)) / after
        return [(after * (share - need), need)] if need < share else []

    def _may_add(self, b, i, key, omen, may, item):
        """엑잘티드에 얹어 기폭제가 정한 종류의 옵션을 노린다. 후보는 빈칸이 있는 쪽의, 아직 없는 묶음의 옵션이다"""
        have = list(codes(key))
        if any(c in b.markers.values() for c in have) or may.get('of') != 'catalyst':
            return
        lines = [b.lines[(c >> 3) - 1] for c in have]
        room, used, copies = [sum(x.side == s for x in lines) < 3 for s in (0, 1)], Counter(x.group for x in lines), {x.group: x.copies for x in b.lines}
        kinds, now = [r for r in gamedata.craft_rules() if r.id.startswith('catalyst:') and b.recipes.prices.get(r.materials[0][0]) is not None], self._after(i, key)[0]
        for act, _, rule, omens, mats in b.actions:
            if rule.id not in omen.when['for'] or len(omens) > 1 or len(act.steps) != 1 or act.steps[0].count != 1:
                continue
            pool = {}
            for m, w in b._pools[act.steps[0].pool].items():
                o = b.options[m]
                side, group = 'PS'.index(o.side), b.group[o.side, o.group]
                if w and room[side] and act.steps[0].side in (-1, side) and used[group] < copies[group]:
                    pool[m] = w
            stats = {s for kind in kinds for s in kind.when.get('stats', ())}
            self.solved(i).ask([pack([*have, code]) for m in pool if any(s in stats for s, *_ in b.options[m].ranges) for code in b.lookup[m].values()])
            for kind in kinds:
                same = {m: w for m, w in pool.items() if any(s in kind.when.get('stats', ()) for s, *_ in b.options[m].ranges)}
                names, good = Counter(), []
                for m, w in same.items():
                    names[b.options[m].ko] += w
                    good += [(w * share, *v) for hit, share in self.targets.classes(b.options[m]).items() if (v := self._after(i, pack([*have, b.lookup[m][hit]])))[0] > now]
                won, total = sum(x[0] for x in good), sum(same.values())
                if not won:
                    continue
                after, p, left = (sum(x[0] * x[k] for x in good) / won for k in (1, 2, 3))
                more = max(0, QUALITY - b.owned(item, kind))        # 징조가 품질을 다 쓰므로 그 뒤의 품질은 새로 바르는 값(after) 그대로다
                use = (*(named(kind, (), ((kind.materials[0][0], more),)) if more else ()), *named(rule, (*omens, omen), (*mats, *omen.materials)))
                for bet in self._bet(b, i, key, use, after, item, won / total):
                    yield (*bet, use, f'이 종류의 옵션이 붙을 확률이 공개되지 않음. 이 종류만 나온다면 바라는 것은 {won / total:.0%}', [ko for ko, _ in names.most_common()], p, left)

    def _may_replace(self, b, i, key, rule, may, item):
        """고른 줄 하나를 전용 옵션으로 바꿔 분열로 굳힌다. 전용 옵션 저마다의 확률을 모르므로 가장 나은 것이 나온 때만 센다"""
        have = list(codes(key))
        if any(c in b.markers.values() or c & LOCK for c in have):
            return
        side, names = 'PS'.index(may['side']), [b.options[m].ko for s in rule.steps if s['do'] == 'add' for m in s['pool'] if m in b.options]
        for lose in {c for c in have if b.lines[(c >> 3) - 1].side == side}:
            rest = list(have)
            rest.remove(lose)
            used, copies, best = Counter(b.lines[(c >> 3) - 1].group for c in rest), {x.group: x.copies for x in b.lines}, {}
            into = [(pack([*rest, b.lookup[m][hit] | LOCK]), b.options[m].ko) for s in rule.steps if s['do'] == 'add' for m in s['pool'] if m in b.options and m in b.lookup
                    if used[group := b.group[b.options[m].side, b.options[m].group]] < copies[group] for hit in self.targets.classes(b.options[m])]
            self.solved(i).ask([k for k, _ in into])
            for k, ko in into:
                best.setdefault(self._after(i, k), []).append(ko)
            if not best:
                continue
            after, p, left = top = max(best)
            use = named(rule, (), rule.materials)
            for bet in self._bet(b, i, key, use, after, item) if after else ():
                yield (*bet, use, f"접미 '{b.label(lose >> 3)}' 자리에 노리는 것: {' 또는 '.join(dict.fromkeys(best[top]))}. 이것이 목표의 수치로 붙을 확률은 공개되지 않음. 분열되어 한 번뿐이다", list(dict.fromkeys(names)), p, left)

    def _may_enchant(self, b, i, key, rule, may, item):
        """남은 한 칸을 타락 인챈트로 채운다"""
        if any(c in b.markers.values() for c in codes(key)) or b.finish(key):
            return
        pool, left, good, done = gamedata.corrupted_options(b.base), [], [], None
        for n, (_, text) in enumerate(self.targets.slots):
            if text != '*' and (way := b.finish(key, n)):
                can = [o for o in pool if any(self.targets.hits(side, stat, 100, hi) >> n & 1 for stat, _, hi in o.ranges for side in (0, 1))]
                left, good, done = (left + [n], good + can, way) if can else (left, good, done)
        if not good:
            return
        use = named(rule, (), rule.materials)
        if done[0]:                                 # 기폭제는 타락시키기 전에 바른다
            use = (*self._quality(b, *done, item).materials, *use)
        for bet in self._bet(b, i, key, use, self.goal.worth_div, item):
            yield (*bet, use, f'타락으로 {self.targets.word(left[0])}이 붙을 확률이 공개되지 않음. 타락하면 더 고칠 수 없다', list(dict.fromkeys(o.ko for o in (*good, *pool))), 1.0, 0.0)

    def _may_scale(self, b, i, key, rule, may, item):
        """모자란 수치를 배로 넘긴다. 실제 수치를 아는 지금 아이템에서만 본다"""
        if item is None or item.rarity != 'Rare':
            return
        hit, near = 0, []
        for x in item.lines:
            for stat, v in x.stats if x.side and x.mod_id in b.options else ():
                now, best = (self.targets.hits('PS'.index(x.side), stat, b.options[x.mod_id].level, None if v is None else abs(v) * by) & self.targets.base for by in (1, may["max"]))
                hit |= now | best
                near += [x.text.replace('\n', ' / ')] if best & ~now else []
        use = named(rule, (), rule.materials)
        if near and all(hit >> n & 1 or text == '*' for n, (_, text) in enumerate(self.targets.slots)):
            for bet in self._bet(b, i, key, use, self.goal.worth_div, item):
                yield (*bet, use, f"줄마다 수치가 {may['min']}~{may['max']}배로 바뀌고 그 안의 확률은 공개되지 않음. 맞던 줄이 모자라질 수도 있다", near, 1.0, 0.0)

