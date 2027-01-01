"""살 것 고르기와 살 것의 검색. 거래소에 묻지 않는다.

모양(Shape) = 그 줄이 있으면 반드시 채우는 조건들(tags), 분열 수, 빈 접두, 빈 접미. 검색 하나는 빈칸의 수가 같은 모양만 담는다.
푼 표마다 모양의 상한(그 모양인 상태 가운데 가장 큰 값)을 요약해 두고(digest), 매물은 그것으로 먼저 거른 뒤 남은 것만 표에서 찾는다.
"""
import heapq, math, os
from collections import Counter, defaultdict, namedtuple
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import chain, combinations

import numpy as np

from app import gamedata, market
from app.contracts import CraftPath, FindQuery, Listing, ReadySearch, StatNeed

from .goals import Goal, fields, meets, pseudo
from .numbers import LOCK, codes

KEEP, LOOSE = 0.2, 0.15     # 살 만한 것은 평균 남는 돈이 완성품 값의 이만큼은 된다(사용자 12-29). 거를 때는 시세가 바뀐 것을 생각해 조금 넉넉히
WALKED = 30                 # 지금 시세로 다시 셀 매물 수. 표를 푼 시세로 많이 남는 것부터
SEARCHES = 5                # 보일 검색 수
PAGE = 50                   # 검색 하나로 받는 매물 수
FILTERS = 32                # 검색 하나에 넣는 조건의 수
SEEN = 10                   # 어떤 줄 묶음의 최저가를 믿는 데 있어야 할 매물 수
DAYS = 14                   # 창고에서 볼 기간
NEVER = float('-inf')
Shape = namedtuple('Shape', 'tags locks prefix suffix')


@dataclass
class Sample:
    """매물 하나"""
    listing: Listing
    fields: dict
    ex: float
    tags: tuple | None = None
    key: int | None = None
    where: tuple | None = None                                      # (표의 자리, 책)
    likely: bool = False                                            # 요약표로 거른 뒤에도 남았나
    gain: list = field(default_factory=lambda: [NEVER, NEVER])      # 열마다 남는 돈(ex). 재료비는 표를 푼 시세의 것이다
    why: str | None = None


@dataclass
class Task:
    query: FindQuery
    known: bool             # 출처 있는 확률만으로 남는 모양이 들었나
    gain: float = 0.0
    expect: int = 0
    found: list = field(default_factory=list)


def term(stat, low, high=None, word=''):
    label = word + ('' if low is None else f'{low:g}') + ('' if high is None else f'~{high:g}') if word else stat
    return StatNeed(stat, low, high, label)


def holds(q: FindQuery, values):
    """옵션 조건을 모두 채우나"""
    return (all(meets(n, values) for n in q.need) and not any(meets(n, values) for n in q.without)
            and all(sum(meets(x, values) for x in xs) >= n for n, xs in q.some))


def matches(q: FindQuery, x: Sample):
    i, (lo, hi), (a, b) = x.listing.item, q.price_ex, q.ilvl
    return ((q.base in (None, i.base)) and (q.category in (None, i.category)) and i.rarity == 'Rare' and not i.corrupted and (a or 0) <= (i.ilvl or 0) <= (b or 100)
            and (lo is None or x.ex >= lo) and (hi is None or x.ex <= hi) and holds(q, x.fields))


# ---- 모양 ----

def line_tags(b, words):
    """줄 -> 그 줄이 반드시 채우는 조건 ((옵션, 하한), …). 한 줄이 여러 등급을 뭉친 것이면 가장 낮은 것이다"""
    ways, origins, skip = defaultdict(dict), defaultdict(set), set()
    for mid, by in b.lookup.items():
        o = b.options[mid]
        side = 'PS'.index(o.side)
        for hit, code in by.items():
            got = []
            for stat, span, _ in o.ranges:
                for bit, level, low, word in b.sort.ways(side, stat):
                    if hit & bit and o.level >= level:
                        got.append((stat, bit, max(span if level else 0, low or 0)))
                        words[stat] = word
            if len({s for s, *_ in got}) != 1:
                skip.add(code)
                continue
            stat = got[0][0]
            low = max(min(v for _, slot, v in got if slot == bit) for _, bit, _ in got)
            origins[stat].add(o.ladder)
            ways[code][stat] = min(ways[code].get(stat, low), low)
    return {c: tuple(sorted(d.items())) for c, d in ways.items() if c not in skip and all(len(origins[s]) == 1 for s in d)}


def families(goal: Goal):
    """칸마다, 쪽마다, 목표 전체로 묶은 조건들 {옵션: 하한}"""
    slots, sides, whole = defaultdict(dict), defaultdict(dict), {}
    for b in chain.from_iterable(goal.groups):
        for mid in b.lookup:
            o = b.options[mid]
            side = 'PS'.index(o.side)
            for stat, span, _ in o.ranges:
                for bit, level, low, _ in b.sort.ways(side, stat):
                    if level <= o.level:
                        v = max(low or 0, span if level else 0)
                        for pool in (slots[bit], sides[side], whole):
                            pool[stat] = min(pool.get(stat, v), v)
    return sorted({tuple(sorted(d.items())) for d in (*slots.values(), *sides.values(), whole) if d})


def _shape_of(b, tags):
    prefix = {8 * i for i, x in enumerate(b.lines, 1) if x.side == 0}

    def of(key):
        lines, locks, p, s = [], 0, 0, 0
        for c in codes(key):
            locks += c & LOCK
            row = c & ~7
            p, s = (p + 1, s) if row in prefix else (p, s + 1)
            if row in tags:
                lines.append(tags[row])
        return Shape(tuple(sorted(lines)), locks, 3 - p, 3 - s)
    return of


def _subsets(tags):
    return {s for n in range(1, len(tags) + 1) for s in combinations(tags, n)}


# ---- 푼 표의 요약 ----

def _catalysts(goal: Goal) -> float:
    """이미 품질이 발린 매물이 덜 쓰는 기폭제 값의 상한(ex). 푼 표는 늘 새로 바른다고 센다"""
    return max((b.cost for b in goal.targets.boosts), default=0.0)


def _caps(column, min_chance) -> dict[Shape, float]:
    """모양마다의 상한. 그 모양으로는 완성 확률이 아무리 높아도 min_chance가 안 되는 것은 뺀다"""
    tags = [tuple((s, v) for s, v in tag) for tag in column['tags']]
    return {Shape(tuple(tags[n] for n in at), *rest): cap for at, *rest, cap, p in column['shapes'] if p >= min_chance}


def digest(goal: Goal, i: int) -> dict:
    """푼 표 하나의 요약. 열마다(출처 있는 확률만, 추정까지) 없이 시작하면 안 되는 칸(must), 둘 다 없으면 안 되는 칸(pairs), 모양마다의 상한(shapes = [조건들의 자리(tags), 분열 수, 빈 접두, 빈 접미, div, 가장 높은 완성 확률])"""
    group, columns, words = goal.groups[i], [], {}
    for c in (0, 1):
        rows = goal.solved(i).column(c)
        raw = np.stack([rows['lo'], rows['hi']], 1).copy().view('<u2').reshape(len(rows), 8)
        rare = ~np.isin(raw, list(group[0].markers.values())).any(1)        # 창고와 새로 찾는 검색은 레어만이다
        rows, raw = rows[rare], raw[rare]
        must, pairs = _required(goal, group[0], rows, raw)
        high = rows['value'] >= LOOSE * goal.goal.worth_div - _catalysts(goal) / goal.per_div
        shapes = _highest(group, rows[high], raw[high], words)
        tags = {t: n for n, t in enumerate(sorted({t for s in shapes for t in s.tags}))}         # 같은 조건이 되풀이되므로 자리로 적는다
        columns.append({'must': must, 'pairs': pairs, 'tags': list(tags), 'shapes': [[[tags[t] for t in s.tags], *s[1:], *most] for s, most in shapes.items()]})
    return {'books': [[b.base, b.level] for b in group], 'file': os.path.basename(goal.paths[i]), 'columns': columns}


def _required(goal: Goal, b, rows, raw) -> tuple[list[int], list[list[int]]]:
    """처음부터 없으면, 거저 얻은 아이템이라도 완성품 값의 20%가 안 남는 칸들. 그런 칸은 아니지만 둘 다 없으면 안 되는 짝들.
    분열이 한 줄까지인 시작만 본다. 분열이 더 많은 매물은 이것으로 버리지 않는다"""
    fills = np.zeros(8 * (len(b.lines) + 1), np.int64)
    for n, mask in enumerate(b.masks, 1):
        fills[8 * n:8 * n + 8] = goal.targets.filled(mask)
    start = (raw & LOCK).sum(1) <= 1
    have, value = np.bitwise_or.reduce(fills[raw[start]], 1), rows['value'][start]
    fails = lambda *slots: value[have & sum(1 << i for i in slots) == 0].max(initial=0.0) < KEEP * goal.goal.worth_div
    slots = [i for i in range(len(goal.targets.slots)) if not goal.targets.free >> i & 1]
    must = [i for i in slots if fails(i)]
    return must, [[i, j] for i, j in combinations([i for i in slots if i not in must], 2) if fails(i, j)]


def _highest(group, rows, raw, words) -> dict[Shape, tuple[float, float]]:
    """상태를 모양으로 모아 모양마다 (가장 큰 값, 가장 높은 완성 확률). 둘은 서로 다른 상태의 것일 수 있다"""
    out, seen = {}, {}
    for b in group if len(rows) else ():
        tags = line_tags(b, words)
        seen.setdefault(tuple(sorted(tags.items())), (b, tags))
    for b, tags in seen.values():
        # 모양을 정하는 것만 남겨 같은 것끼리 묶는다: 줄은 조건이 같으면 같은 수, 분열과 쪽은 따로 센다
        kinds = {t: n for n, t in enumerate(sorted(set(tags.values())), 1)}
        size = 8 * (len(b.lines) + 1)
        kind, side = np.zeros(size, np.int64), np.zeros(size, np.int64)
        for n, x in enumerate(b.lines, 1):
            kind[8 * n:8 * n + 8] = kinds.get(tags.get(8 * n), 0)
            side[8 * n:8 * n + 8] = 1 if x.side == 0 else 16
        table = np.concatenate([np.sort(kind[raw], 1), ((raw & LOCK).sum(1) * 256 + side[raw].sum(1))[:, None]], 1)
        _, back = np.unique(table, axis=0, return_inverse=True)
        back = back.ravel()
        chance = np.zeros(back.max() + 1)
        np.maximum.at(chance, back, rows['p'])
        order, of = np.lexsort((-rows['value'], back)), _shape_of(b, tags)
        for j in order[np.flatnonzero(np.append(True, back[order][1:] != back[order][:-1]))]:
            shape = of(int(rows['lo'][j]) | int(rows['hi'][j]) << 64)
            value, p = out.get(shape, (0.0, 0.0))
            out[shape] = max(float(rows['value'][j]), value), max(float(chance[back[j]]), p)
    return out


def required(goal_words: list[str], tables: list[dict]) -> tuple[list[str], list[tuple[str, str]]]:
    """목표의 모든 표에서 필수인 칸과, 둘 다 없으면 안 되는 짝을 낱말로. 추정까지 쓴 열로 본다"""
    marks = [t['columns'][1] for t in tables]
    must = [i for i in range(len(goal_words)) if all(i in m['must'] for m in marks)]
    pairs = [(i, j) for i, j in combinations([i for i in range(len(goal_words)) if i not in must], 2)
             if all([i, j] in m['pairs'] or i in m['must'] or j in m['must'] for m in marks)]
    return [goal_words[i] for i in must], [(goal_words[i], goal_words[j]) for i, j in pairs]


class Shopping:
    """목표 하나에서 무엇을 사면 되나"""

    def __init__(self, goal: Goal, tables: list[dict], min_chance: float, listings: list[Listing], loose=LOOSE):
        """tables = 푼 표마다의 요약(digest). loose = 상한이 완성품 값의 이만큼도 안 남기는 매물은 표에서 찾지 않는다"""
        self.goal, self.min_chance, self.words = goal, min_chance, {}
        self.shapes = {id(b): _shape_of(b, line_tags(b, self.words)) for g in goal.groups for b in g}
        self.caps = [[_caps(c, min_chance) for c in t['columns']] for t in tables]
        self.samples = self._sift(listings, loose)
        self._weigh()

    # ---- 매물 ----

    def _sift(self, listings, loose) -> list[Sample]:
        """목표의 베이스와 레벨인 매물. 모양의 상한으로 거른 것에는 likely를 안 붙인다"""
        out, least = [], loose * self.goal.worth_ex
        for x in listings:
            if not x.price or x.price.ex is None or (x.item.base, x.item.ilvl) not in self.goal.of:
                continue
            s = Sample(x, fields(x.item), x.price.ex)
            out.append(s)
            try:
                i, b, s.key = self.goal.place(x.item)
            except ValueError as e:
                s.why = str(e)
                continue
            shape = self.shapes[id(b)](s.key)
            s.where, s.tags = (i, b), shape.tags
            most = max(caps.get(shape, 0.0) for caps in self.caps[i]) * self.goal.now_div + (_catalysts(self.goal) if x.item.quality else 0.0)
            s.likely = most - s.ex >= least or x.item.rarity != 'Rare'          # 모양의 상한은 레어의 것만 있다
        return out

    def _weigh(self):
        """거르고 남은 매물을 푼 표에서 찾아 남는 돈을 센다. 남은 것이 없는 표는 읽지 않는다"""
        self.goal.look([s.listing.item for s in self.samples if s.likely])
        for s in self.samples:
            if s.likely:
                for c in (0, 1):
                    key, b, i, row = self.goal.worth(s.listing.item, c)
                    if row is not None and row['p'] >= self.min_chance:
                        s.gain[c] = self.goal.rough(b, i, c, key, row, s.listing.item, s.ex)

    def offers(self, used=()) -> tuple[list[tuple[Listing, CraftPath]], list[tuple[Listing, CraftPath]]]:
        """살 만한 매물과 길, 남는 돈이 큰 것부터: (출처 있는 확률로 남는 것, 추정을 써야 남거나 더 남는 것). 재료비와 값은 지금 시세로 다시 센 것이다"""
        def paths(c, rows):
            rows = sorted((s for s in rows if s.gain[c] >= LOOSE * self.goal.worth_ex), key=lambda s: (-s.gain[c], s.listing.id))[:WALKED]
            found = [(s.listing, self.goal.path(s.listing.item, c, s.listing.item.name or s.listing.item.base, s.ex)) for s in rows]
            return sorted(((x, p) for x, p in found if p and p.net_ex >= KEEP * self.goal.worth_ex), key=lambda y: (-y[1].net_ex, y[0].id))
        live = [s for s in self.samples if s.listing.alive is not False and s.listing.id not in used]
        known = paths(0, live)
        best = {x.id: p.net_ex for x, p in known}
        guessed = [(x, p) for x, p in paths(1, [s for s in live if s.gain[1] > s.gain[0] + 0.01]) if p.net_ex > best.get(x.id, NEVER) + 0.01 and any(s.assumed for s in p.steps)]
        return known, guessed

    def _floor(self):
        """이 줄 묶음이 있는 매물의 최저가 가운데 가장 높은 것. 열 개 넘게 본 묶음만 믿는다"""
        count, low = Counter(), {}
        for x in self.samples:
            for k in _subsets(x.tags or ()):
                count[k] += 1
                low[k] = min(low.get(k, x.ex), x.ex)

        @lru_cache(None)
        def floor(tags):
            return max((low[k] for k in _subsets(tags) if count[k] >= SEEN), default=None)
        return floor

    # ---- 검색 묶기 ----

    def _base(self) -> dict:
        goal = self.goal.goal
        one = len(goal.bases) == 1
        return dict(base=goal.bases[0] if one else None, category=None if one else self.goal.category, ilvl=(min(goal.ilvls), max(goal.ilvls)),
                    need=self.goal.implicit)

    def _query(self, **kw) -> FindQuery:
        return FindQuery(**{**dict(base=None, category=None, unique=None, name=None, seller=None, rarity='rare', need=(), some=(), without=(), ilvl=(None, None), corrupted=False, desecrated=None, fractured=None,
                                   crafted=None, sockets_min=None, quality_min=None, armour_only=False, listed_within=None, price_ex=(None, None), price_div=None, count=PAGE, patient=False,
                                   note=f'제작 재료 {self.goal.goal.name}', props_min={}, sums=()), **self._base(), **kw})

    def _filters(self, shapes):
        """검색에 쓸 수 있는 조건과, 그것을 반드시 채우는 모양들(비트). 음수는 '있으면 뺀다'"""
        mask = lambda which: sum(1 << i for i, s in enumerate(shapes) if which(s))
        locks, *empty = pseudo()
        for n in range(1, 1 + max(s.locks for s in shapes)):
            yield 1, (term(locks, n, None, '분열수'),), mask(lambda s: s.locks >= n)
        yield -1, (term(locks, 1, None, '분열수'),), mask(lambda s: not s.locks)
        for at, stat, word in ((2, empty[0], '빈접두'), (3, empty[1], '빈접미')):
            for n in sorted({s[at] for s in shapes}):
                yield (1, (term(stat, n, n, word),), mask(lambda s: s[at] == n)) if n else (-1, (term(stat, 1, None, word),), mask(lambda s: s[at] == 0))
        for terms in families(self.goal):
            low = dict(terms)

            @lru_cache(None)
            def sure(tags):
                return sum(all(s in low and v >= low[s] for s, v in tag) for tag in tags)
            counts = [sure(s.tags) for s in shapes]
            ways = tuple(term('explicit.' + s, v or None, None, self.words[s]) for s, v in terms)
            for n in range(1, max(counts) + 1):
                yield n, ways, sum(1 << i for i, c in enumerate(counts) if c >= n)

    @staticmethod
    def _compact(tests):
        """겹치거나 더 센 조건이 이미 말하는 것을 뺀다"""
        best = {}
        for n, terms in tests:
            best[terms] = max(n, best.get(terms, n))
        out, need, groups = [w[0] for w, n in best.items() if n < 0], set(), []
        for terms, n in sorted(best.items(), key=lambda x: (len(x[0]), [t.label for t in x[0]])):
            if n < 0:
                continue
            rest = set(terms) - need
            n -= len(terms) - len(rest)
            if n <= 0:
                continue
            if n == len(rest):
                need |= rest
                continue
            used, implied = set(), 0
            for k, part in groups:
                if part <= rest and not used & part:
                    implied += k
                    used |= part
            if implied < n:
                groups.append((n, rest))
        one = {}
        for t in sorted(need, key=lambda t: (t.label, t.min or 0)):
            if t.stat not in one or (t.min or 0) >= (one[t.stat].min or 0):
                one[t.stat] = t
        order = lambda ts: tuple(sorted(ts, key=lambda t: t.label))
        return order(one.values()), tuple((n, order(ts)) for n, ts in groups), order(out)

    def _pays(self) -> tuple[dict[Shape, float], set[Shape]]:
        """({모양: 완성품 값의 20%를 남기고 얼마까지 주고 사도 되나(ex)}, 출처 있는 확률만으로 그만큼 남는 모양들).
        표를 푼 시세의 환율로 센다. 시세가 바뀔 때마다 검색문의 값이 달라지면 3시간 안에 한 검색인지 못 알아본다(market.fill)"""
        caps, known, floor = {}, set(), self._floor()
        for table in self.caps:
            for shape, cap in chain.from_iterable(c.items() for c in table):        # 추정까지 쓰면 값은 커도 확률은 낮을 수 있어 두 열을 다 본다
                caps[shape] = max(cap, caps.get(shape, 0.0))
            known |= {s for s, cap in table[0].items() if cap > KEEP * self.goal.goal.worth_div}
        pays = {s: x for s, cap in caps.items() if (x := (cap - KEEP * self.goal.goal.worth_div) * self.goal.per_div) > 0}
        cheap = {s: x for s, x in pays.items() if (low := floor(s.tags)) is None or x >= low}
        return cheap or pays, known             # 창고의 최저가로는 하나도 살 수 없어도, 새로 찾을 것은 낸다

    def plan(self) -> list[Task]:
        pays, sure = self._pays()
        if not pays:
            return []
        shapes = sorted(pays, key=lambda s: (pays[s], s))
        live = [x for x in self.samples if x.listing.alive is not False]
        plain = self._query()
        seen = [x for x in live if matches(plain, x)]
        tests = []
        for n, terms, valid in self._filters(shapes):
            if valid:
                hit = sum(1 << i for i, x in enumerate(seen) if (sum(meets(t, x.fields) for t in terms) >= abs(n)) == (n > 0))
                tests.append((n, terms, valid, hit))
        prices = [x.ex for x in seen]
        cap_of = [pays[s] for s in shapes]

        @lru_cache(None)
        def cheap(cap):
            return sum(1 << i for i, x in enumerate(prices) if x <= cap)

        def around(bits):
            """이 모양들을 모두 담는 가장 좁은 검색"""
            cap = cap_of[bits.bit_length() - 1]
            hits, rules = cheap(cap), []
            for n, terms, valid, hit in tests:
                if bits & valid == bits:
                    rules.append((n, terms))
                    hits &= hit
            return cap, hits.bit_count(), rules
        slot = lambda bits: shapes[bits.bit_length() - 1][2:]
        kind = lambda bits: (slot(bits), shapes[bits.bit_length() - 1].locks > 1)       # 분열이 둘 이상이면 필수 줄이 없어도 되는 것이 있어, 섞으면 필수 줄을 조건으로 못 건다

        @lru_cache(None)
        def cost(bits):
            """검색 한 번, 한 쪽을 넘는 매물, 값의 폭이 넓어 헛되이 받는 것을 한 저울에"""
            cap, size, rules = around(bits)
            low = cap_of[(bits & -bits).bit_length() - 1]
            wide = math.log2(max(1, cap / max(low, 1)))
            strong = max((n for n, t in rules if len(t) > 1), default=0)
            rare = any(n > 0 and t[0].stat == pseudo()[0] and t[0].min == 2 for n, t in rules)
            risk = max(0, 4 - strong - sum(slot(bits))) ** 2 * math.log2(1 + cap / 10) * 0.26
            return 1 + size / (PAGE / 2) + (0 if rare else risk + max(0, wide - 3) ** 2 * 0.17)

        def split(bits, depth=0):
            best, least = None, cost(bits)
            if least <= 2 or depth >= 8:
                return [bits]
            for _, _, valid, _ in tests:
                a, b = bits & valid, bits & ~valid
                if a and b and cost(a) + cost(b) < least:
                    best, least = (a, b), cost(a) + cost(b)
            return split(best[0], depth + 1) + split(best[1], depth + 1) if best else [bits]
        cells = defaultdict(int)
        for i, s in enumerate(shapes):
            cells[s.prefix, s.suffix, min(s.locks, 2), len(s.tags), math.floor(math.log(max(1, cap_of[i]), 4))] |= 1 << i
        heap, pool = [], {}

        def insert(bits):
            v = cost(bits)
            for other, w in pool.items():
                if kind(other) == kind(bits) and (delta := cost(other | bits) - v - w) <= 0:
                    heapq.heappush(heap, (delta, other, bits))
            pool[bits] = v
        for bits in cells.values():
            for part in split(bits):
                insert(part)
        while heap:
            _, a, b = heapq.heappop(heap)
            if a in pool and b in pool:
                del pool[a], pool[b]
                insert(a | b)
        tasks = {}
        for bits in chain.from_iterable(split(x) for x in list(pool)):
            cap, _, rules = around(bits)
            need, some, without = self._compact(rules)
            base = self._base()
            price = (None, math.ceil(cap * 10) / 10)
            make = lambda some: self._query(need=(*base['need'], *need), some=some, without=without, price_ex=price)
            while len(need) + len(base['need']) + len(without) + sum(len(xs) for _, xs in some) > FILTERS and some:
                some = min((some[:i] + some[i + 1:] for i in range(len(some))), key=lambda x: sum(matches(make(x), y) for y in seen))
            q, same = make(some), (need, some, without)
            known = any(bits >> i & 1 and s in sure for i, s in enumerate(shapes))
            old = tasks.get(same)                   # 조건이 같고 상한만 다르면 높은 쪽 하나로
            tasks[same] = Task(q if not old or q.price_ex[1] > old.query.price_ex[1] else old.query, known or bool(old and old.known))
        return self._order(list(tasks.values()))[:SEARCHES]

    def _order(self, tasks) -> list[Task]:
        """살 만한 것이 자주 나온 검색부터: 창고의 14일 매물(사라진 것도) 가운데 앞의 검색에 안 걸린 살 만한 것의 남는 돈을 더해 견준다.
        그런 것이 없으면 걸리는 매물이 있는 것, 그다음 비싸게 사도 되는 것"""
        good = KEEP * self.goal.worth_ex
        for t in tasks:
            t.found = [x for x in self.samples if matches(t.query, x)]
            t.expect = sum(x.listing.alive is not False for x in t.found)
        out, seen = [], set()
        while tasks:
            for t in tasks:
                t.gain = sum(max(x.gain) for x in t.found if max(x.gain) >= good and x.listing.id not in seen)
            best = max(tasks, key=lambda t: (t.gain, bool(t.found), t.query.price_ex[1]))
            tasks.remove(best)
            out.append(best)
            seen |= {x.listing.id for x in best.found}
        return out

    def ready(self, t: Task) -> ReadySearch:
        return market.ready(t.query, ('' if t.known else '추정: ') + self.say_query(t.query), t.expect or None)

    @staticmethod
    def say_query(q: FindQuery) -> str:
        """검색을 사람의 말로: '생명120, 분열수1, 냉기18·번개21 중 1개, 빈접미1 제외'"""
        words = [' '.join(n.label for n in q.need)]
        words += [f"{'·'.join(x.label for x in xs) if len(xs) <= 5 else f'선택 {len(xs)}종'} 중 {n}개" for n, xs in q.some]
        words += [' '.join(n.label for n in q.without) + ' 제외'] if q.without else []
        return ', '.join(filter(None, words)) or '대상 전체'

    def finished(self) -> ReadySearch:
        """완성품을 바로 사는 검색. 같은 글이 두 칸이면 둘을 채워야 한다"""
        goal, groups = self.goal.goal, Counter()
        for text in (*goal.prefix, *goal.suffix):
            if text != '*':
                groups[text] += 1
        need, some = list(self._base()['need']), []
        for text, n in groups.items():
            terms = gamedata.needs(text, goal.bases)
            if len(terms) == n == 1:
                need += terms
            else:
                some.append((n, terms))
        q = self._query(need=tuple(need), some=tuple(some), price_ex=(None, round(self.goal.worth_ex, 1)))
        live = [x for x in self.samples if x.listing.alive is not False]
        return market.ready(q, f'완성품 {goal.name}', sum(matches(q, x) for x in live) or None)
