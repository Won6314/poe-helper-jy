"""한 베이스, 한 아이템 레벨에서 할 수 있는 제작과 붙는 옵션을 수의 표로. 자료는 gamedata의 옵션과 규칙, 닌자의 시세다.

옵션을 어떻게 뭉치나(sort)는 부르는 쪽이 준다: sort.classes(옵션) -> {무리: 그 무리에 드는 몫}, 0은 꽝. 목표를 풀 때는 채우는 칸마다,
아이템을 올릴 때는 값이 비슷한 것끼리다(goals.Targets, held.Values).
"""
import functools
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import combinations

from app import gamedata
from app.base import ToolError

from .numbers import ADD, CHANGE, ERASE, LOCK, MADE, MARK, OFFER, PLAIN, PLAIN_MARKS, RARITIES, RARITY, Action, Line, Step, Table

MARKS = {'explicit': PLAIN, 'fractured': LOCK, 'desecrated': OFFER, 'crafted': MADE}
SIDES = {'P': 0, 'S': 1, 'any': -1, None: -1}
NO_WEIGHTS = '이 베이스는 붙을 확률 자료가 없음'
MOST = 6                # 줄 수
NEAR = 1.25             # 비중이 이만큼까지 다르면 비슷하다고 본다
OFF, UNKNOWN, PRICELESS, UNFIT = '꺼 둠', '확률을 모름', '재료 값을 모름', ''


class Skip(Exception):
    """이 제작은 표에 못 넣는다. 까닭이 빈 글이면 이 아이템과 상관없는 것이다"""


def _flags(names):
    out = 0
    for n in names:
        if n not in MARKS:
            raise Skip('이 상태는 셈하지 않음')
        out |= MARKS[n]
    return out


def _in(cats, category):
    return any(category == c or category.startswith(c + '.') for c in cats)


def rolls(options, least, ilvl):
    """최소 옵션 레벨이 least인 화폐로 저절로 붙을 수 있는 등급들(mod_id). 넘는 등급이 하나도 없는 묶음은 빠지지 않고,
    그 아이템에 붙을 수 있는 가장 높은 등급이 남는다(게임 용어 설명 Minimum Modifier Level. 어느 등급이 남는지는 이용자 글)"""
    top, able = {}, [o for o in options if o.weight and o.level <= ilvl]
    for o in able:
        top[o.side, o.ladder] = max(top.get((o.side, o.ladder), 0), o.level)
    return {o.mod_id for o in able if o.level >= min(least, top[o.side, o.ladder])}


def named(rule, omens, materials):
    """재료를 (닌자 이름, 한국어, 개수)로. 같은 재료는 더한다"""
    ko, count = {m: o.ko for o in omens for m, _ in o.materials} | {m: rule.ko if len(rule.materials) == 1 or not (n := gamedata.name(m)) else n.ko for m, _ in rule.materials}, Counter()
    for m, n in materials:
        count[m] += n
    return tuple((m, ko[m], n) for m, n in count.items())


def _together(omens):
    """함께 켤 수 있는 징조의 묶음들. 같은 단계의 같은 칸을 바꾸는 둘은 함께 쓰지 않는다"""
    parts = [{(s['do'], s.get('index', 0), k) for s in o.steps for k in s if k not in ('do', 'index', 'p')} for o in omens]
    for n in range(len(omens) + 1):
        for pick in combinations(range(len(omens)), n):
            if n < 2 or all(parts[i] and parts[j] and not parts[i] & parts[j] for i, j in combinations(pick, 2)):
                yield tuple(omens[i] for i in pick)


def fits(when, category, level, rarities=('Rare',)):
    """이 등급들 가운데 하나인 이 부위, 이 레벨에 쓸 수 있나"""
    return (bool({*when.get('rarity', rarities)} & {*rarities}) and ('cats' not in when or _in(when['cats'], category)) and not _in(when.get('not_cats', ()), category)
            and when.get('ilvl_min', 0) <= level <= when.get('ilvl_max', 100))


def _patch(steps, changes):
    steps = [dict(s) for s in steps]
    for c in changes:
        same = [s for s in steps if s['do'] == c['do']]
        if len(same) <= c.get('index', 0):
            raise Skip(UNFIT)
        same[c.get('index', 0)].update(c)
    return steps


class Recipes:
    """규칙과 징조를 재료와 단계로 풀어 놓은 것. rows = [(Action, 이름, 규칙, 징조들, 재료 [(이름, 개수)])]"""

    def __init__(self, category, level, options, rules, prices, unit, allow, ban, many, own, rarities, useful, moot):
        self.options, self.prices, self.unit, self.level, self.rarities = options, prices, unit, level, rarities
        self.many = many            # 한꺼번에 여러 줄을 바꾸는 제작(징표)을 몇 줄까지 보나
        self.moot = moot            # (옵션, 바뀐 옵션) -> 바꿔도 달라지는 것이 없나
        self.columns, self.special, self.split, self.changes, self.rows = [], set(), set(), [], []
        self.skipped, self.distinguish, self.marked, self.turned = defaultdict(list), False, defaultdict(int), defaultdict(int)
        for _, _, mark, mod in own:
            self.marked[mod] |= 1 << mark
        makes = [r for r in rules if 'for' not in r.when]
        for r in makes:
            self._note_marks(r)
        for r in self._cheapest([r for r in makes if fits(r.when, category, level, rarities)], useful):
            omens, usable = [o for o in rules if {r.id, r.id.split(':')[0]} & set(o.when.get('for', ())) and fits(o.when, category, level, rarities)], []
            try:
                self._able(r, allow, ban, any(o.when.get('opens') and self._on(o, allow, ban) for o in omens))
            except Skip as e:           # 제작이 안 되면 징조를 얹어도 안 된다
                self._skip(e, r)
                continue
            for o in omens:
                try:
                    self._able(o, allow, ban)
                    usable.append(o)
                except Skip as e:
                    self._skip(e, o)
            for pick in _together(usable):
                try:
                    if self._on(r, allow, ban) or any(o.when.get('opens') for o in pick):
                        self._read(r, pick)
                except Skip as e:
                    self._skip(e, pick[-1] if pick else r)

    def _cheapest(self, rules, useful):
        """정해진 옵션을 붙이는데 그것이 아무 쓸모도 없는 재료(하위 에센스 …)는, 나머지가 같은 것끼리 가장 싼 것만"""
        out, best = [], {}
        wanted = {(o.side, o.group) for o in self.options.values() if useful(o)}
        # 목표의 옵션과 같은 묶음의 것은 그 묶음을 막으므로 뒤로 미룬다
        rank = lambda r: (any((self.options[m].side, self.options[m].group) in wanted for s in r.steps if s.get('fixed') for m in s['pool'] if m in self.options), self._cost(r.materials))
        for r in rules:
            pools = [{m for m in s['pool'] if m in self.options} for s in r.steps if s.get('fixed')]
            if not any(pools) or any(useful(self.options[m]) for p in pools for m in p) or any(self.prices.get(m) is None for m, _ in r.materials):
                out.append(r)
                continue
            rest = [{k: v for k, v in s.items() if k != 'pool'} for s in r.steps]
            key = str((rest, sorted((k, str(v)) for k, v in r.when.items() if k not in ('cats', 'extra')), sorted({self.options[m].side for p in pools for m in p})))
            if key not in best or rank(r) < rank(best[key]):
                best[key] = r
        return out + list(best.values())

    def _skip(self, e, rule):
        if str(e) and rule.ko not in self.skipped[str(e)]:
            self.skipped[str(e)].append(rule.ko)

    def _note_marks(self, rule):
        """비중 없이 재료로만 붙는 옵션이 어떤 표시로 붙나. 꺼 둔 제작의 것도 본다: 이미 붙어 있는 아이템이 있다"""
        last = None
        for s in rule.steps:
            if s['do'] == 'add':
                last = [p for p in (s.get('pool'), s.get('extra')) if isinstance(p, dict)]
            elif s['do'] == 'mark' and s['target'] == 'added' and last:
                bits = sum(MARKS.get(f, 0) for f in s['flags'])
                for pool in last:
                    for m in pool:
                        self.marked[m] |= 1 << bits

    def _on(self, rule, allow, ban):
        names = {rule.id, *rule.id.split(':'), *(m for m, _ in rule.materials)}
        return not names & set(ban) and (allow is None or not rule.when.get('off') or bool(names & set(allow)))

    def _cost(self, mats):
        if any(self.prices.get(m) is None for m, _ in mats):
            raise Skip(PRICELESS)
        return sum(max(self.prices[m], 0.01) * n for m, n in mats) / self.unit

    def _able(self, x, allow, ban, opened=False):
        """규칙이나 징조 하나를 셈할 수 있나. 못 하면 Skip(까닭)"""
        if not (self._on(x, allow, ban) or opened and self._on(x, None, ban)):
            raise Skip(OFF)
        if x.when.get('gone'):
            raise Skip(UNFIT)
        if x.chance == 'unknown' or any(s.get('p') == 'unknown' for s in x.steps):
            raise Skip(UNKNOWN)
        if not x.steps and x.chance == 'certain' and 'for' not in x.when:
            raise Skip(UNFIT)                      # 품질, 홈, 룬, 바르기: 옵션을 바꾸지 않는다(카드의 확정 강화)
        if not x.steps:
            raise Skip(x.when.get('reason') or '셈하지 않는 제작')

    def _read(self, r, omens):
        steps, mats, whens = r.steps, [*r.materials], [r.when, *(o.when for o in omens)]
        for o in omens:
            steps = _patch(steps, o.steps)
            mats += o.materials
        cost = self._cost(mats)
        ban = _flags(n for w in whens for n in w.get('no', ()) if n in MARKS)
        needs = _flags(n for w in whens for n in w.get('needs', ()))
        able = [i for i, x in enumerate(RARITIES) if x in self.rarities and all(x in w.get('rarity', RARITIES) for w in whens)]
        # 징조 둘을 함께 켰을 때 저마다 제 일을 하는지는 원문이 말하지 않는다
        guess = len(omens) > 1 or any(x.chance == 'assumed' for x in (r, *omens)) or any(s['do'] == 'add' and s.get('p') == 'assumed' for s in steps)
        if any(s.get('n') == 'all' for s in steps):         # 마법에 분열된 줄이 있을 때 그것이 남는지는 원문에 없다
            ban |= LOCK
        many = any(s.get('n') == 'k' for s in steps)
        for k in range(1, self.many + 1 if many else 2):
            numeric, blocked = self._fuse(steps, k, sum(1 << i for i in able))
            self.distinguish |= bool((ban | needs) & MADE or any((s.flag | s.exclude | s.only) & MADE for s in numeric))
            # 분열된 줄이 있으면 그것을 건너뛰고 그다음으로 낮은 줄을 지우는지는 추정이다
            for ban_, needs_, guess_ in ((ban | LOCK, needs, False), (ban, needs | LOCK, True)) if any(s.lowest for s in numeric) and not guess else ((ban, needs, guess),):
                self.rows.append((Action(cost * k, numeric, max(w.get('min_affixes', 0) for w in whens), ban_, blocked, needs_, int(any(w.get('open') == 'any' for w in whens)), int(guess_), sum(1 << i for i in able)),
                                  ' + '.join([*(o.ko for o in omens), r.ko]) + (f' ×{k}' if many else ''), r, omens, tuple((m, n * k) for m, n in mats)))

    def _pool(self, pool):
        """뽑는 통의 자리. ('normal', 최소 레벨)이거나 {옵션: 비중}"""
        if isinstance(pool, dict):
            here = {m: w for m, w in pool.items() if m in self.options and w}
            if not here:
                raise Skip(UNFIT)
            self.special.update(here)
            pool = tuple(sorted(here.items()))
        if pool not in self.columns:
            self.columns.append(pool)
        return self.columns.index(pool)

    def _fuse(self, raw, k, rarities):
        """규칙표의 단계를 엔진의 단계로. rarities = 이 제작을 쓸 수 있는 등급의 비트"""
        out, blocked = [], []
        for i, s in enumerate(raw):
            kind, side, n = s['do'], SIDES[s.get('side')], {'k': k, 'all': -1}.get(s.get('n'), s.get('n', 1))
            exclude = _flags(s.get('exclude', ()))
            if s.get('fixed'):
                here = {m: w for m, w in s['pool'].items() if m in self.options}
                if not here:
                    raise Skip(UNFIT)
                if any(self.options[m].level > self.level for m in here):
                    raise Skip('옵션 레벨 미달')
                sides = {self.options[m].side for m in here}
                if len(sides) != 1:
                    raise Skip('어느 쪽에 붙는지 모름')
                side = SIDES[sides.pop()]
                if s.get('require_free'):
                    blocked += here
            if kind == 'erase':
                to = -1
                if s.get('full_side'):
                    add = next(t for t in raw[i + 1:] if t['do'] == 'add')
                    here = [m for m in add['pool'] if m in self.options] if isinstance(add['pool'], dict) else []
                    if not here:
                        raise Skip(UNFIT)
                    to = SIDES[self.options[here[0]].side]
                out.append(Step(ERASE, side, n, exclude=exclude, only=MARKS[s.get('only', 'explicit')], choose=int(s.get('mode') == 'choose'), full=int(s.get('when') == 'full'), destination=to, lowest=int(s.get('mode') == 'lowest')))
            elif kind == 'rarity':
                out.append(Step(RARITY, n=RARITIES.index(s['to']), minimum=rarities))
            elif kind == 'mark' and s['target'] == 'added' and out and out[-1].kind == ADD:
                out[-1] = replace(out[-1], flag=out[-1].flag | _flags(s['flags']))
            elif kind == 'mark' and s['target'] == 'random':
                out.append(Step(MARK, side, n, _flags(s['flags']), exclude, minimum=s.get('minimum', 1)))
            elif kind == 'add':
                pick = lambda p: self._pool(('normal', s.get('min_lv', 0)) if p == 'normal' else p)
                out.append(Step(ADD, side, n, pool=pick(s['pool']), count=s.get('choices', 1), extra=pick(s['extra']) if s.get('more') else -1, more=s.get('more', 0),
                                direction_pool=pick(s['side_pool']) if s.get('side_pool') else -1, rerolls=s.get('rerolls', 0)))
            elif kind == 'change':
                pairs = [(a, b) for a, b in s['pairs'] if a in self.options and b in self.options and self.options[a].level <= self.level]      # 바뀐 뒤의 등급은 변환표대로다. 아이템 레벨을 본다는 말은 없다
                pairs = [(a, b) for a, b in pairs if not self.moot(self.options[a], self.options[b])]
                if not pairs:
                    raise Skip(UNFIT)
                self.special.update(m for p in pairs for m in p)
                self.split.update(a for a, _ in pairs)
                for a, b in pairs:              # 바뀐 줄은 앞의 표시를 그대로 갖는다
                    self.turned[b] |= self.marked.get(a, 0)
                blocked += [b for _, b in pairs if len(self.options[b].ranges) == 1]       # 바꿀 저항이 이미 있으면 못 쓴다
                self.changes.append(pairs)
                out.append(Step(CHANGE, side, n, changes=(len(self.changes) - 1,)))
            else:
                raise Skip('셈하지 않는 제작')
        return tuple(out), tuple(blocked)

    def marks(self, start, side, weights):
        """이 줄이 제작을 거치며 가질 수 있는 표시"""
        out = start
        steps = [s for a, *_ in self.rows for s in a.steps if s.side in (-1, side)]
        for s in steps:
            if s.kind == ADD and (weights[s.pool] or s.more and weights[s.extra]):
                out |= 1 << s.flag
        for s in steps:
            if s.kind == MARK:
                for m in range(8):
                    if out >> m & 1 and not m & (LOCK | s.exclude | s.flag):
                        out |= 1 << (m | s.flag)
        return out


class Book:
    """표 하나와, 표의 번호를 사람의 말로 되돌리는 것"""
    fine = 1                # 쓸모없는 옵션의 묶음을 몇 무리로 뭉칠까
    blend = False           # 채우는 칸이 똑같은 묶음끼리는 비중이 조금 달라도 뭉칠까

    def __init__(self, base, category, level, options, rules, prices, sort, unit=1.0, allow=(), ban=(), apart=(), own=(), many=MOST, rarities=('Rare',)):
        """allow = 꺼 둔 채로 시작하는 제작 가운데 켤 것(None이면 모두 켬), apart = 다른 묶음과 합치지 않을 묶음 {(쪽, 묶음)},
        own = 아이템이 이미 가진 줄 [(쪽, 묶음, 표시, mod_id)]: 옵션의 무리와 따로 저마다 한 줄이 된다(self.own에 번호)"""
        self.base, self.category, self.level, self.sort = base, category, level, sort
        self.options = {o.mod_id: o for o in options}
        if any(o.weight is None for o in options):
            raise ToolError('not_found', f'{base}: {NO_WEIGHTS}')
        self.recipes = Recipes(category, level, self.options, rules, prices, unit, allow, ban, many, own, rarities, lambda o: any(sort.classes(o)),
                               lambda a, b: self.blend and sort.classes(a) == sort.classes(b))
        self.lines, self.masks, self.tiers, self.lookup = [], [], [], {}
        live = [o for o in options if o.level <= level or o.mod_id in self.recipes.turned]
        self.levels = sorted({o.level for o in options}) if any(s.lowest for a, *_ in self.recipes.rows for s in a.steps) else []
        self.high = sort.high(live) if self.levels else None        # 이 레벨부터의 꽝은 따로 센다: 가장 낮은 줄로 지워지지 않게 남겨 두는 꽝이다
        self._lines(live, set(apart))
        self.own = [self._own(*x) for x in own]
        self.own_of = {x[3]: c & ~7 for x, c in zip(own, self.own)}
        self.markers = {x: self._line(Line(2, RARITIES.index(x), 1, PLAIN_MARKS, [0.0] * len(self.recipes.columns))) for x in rarities if x != 'Rare'}
        self.actions = self._finish()
        self.table = Table((3, 3), (MOST, MOST, 1, 1), self.lines, [a[0] for a in self.actions], {}, (1, 0), lower=((0, 0), (1, 1)))      # 앞은 출처 있는 확률만, 뒤는 추정까지

    # ---- 줄 ----

    def _start(self, o):
        """이 옵션이 처음부터 가질 수 있는 표시. 마법에 바른 에센스처럼 규칙표에 옵션이 안 적힌 제작도 있어, 저절로 붙는 옵션은 모두 제작 표시를 가질 수 있다고 본다"""
        made = self.recipes.marked.get(o.mod_id, 0) | self.recipes.turned.get(o.mod_id, 0)
        return (PLAIN_MARKS | (made | 1 << MADE if self.recipes.distinguish else 0)) if o.weight and o.level <= self.level else made or 1 << LOCK

    @functools.cached_property
    def _pools(self):
        """뽑는 통마다 {옵션: 비중}"""
        able = lambda least: rolls(self.options.values(), least, self.level)
        return [{m: self.options[m].weight for m in able(c[1])} if c[0] == 'normal' else dict(c) for c in self.recipes.columns]

    def _weights(self, o, share):
        return [pool.get(o.mod_id, 0) * share for pool in self._pools]

    def _spread(self, parts):
        """[(옵션, 몫)] -> 요구 레벨마다의 몫"""
        if not self.levels:
            return []
        weigh = [(o.weight if o.level <= self.level else 0) * share for o, share in parts]
        if not any(weigh):              # 재료로만 붙는 것끼리는 비중을 모른다
            weigh = [share for _, share in parts]
        out = [0.0] * len(self.levels)
        for (o, _), w in zip(parts, weigh):
            out[self.levels.index(o.level)] += w / sum(weigh)
        return out

    def _line(self, line, mask=0, tiers=()):
        self.lines.append(line)
        self.masks.append(mask)
        self.tiers.append(list(tiers))
        return 8 * len(self.lines)

    def _lines(self, options, apart):
        R, groups = self.recipes, defaultdict(list)
        for o in options:
            groups[o.side, o.group].append(o)
        same = defaultdict(list)
        for (side, name), rows in groups.items():
            W, T = defaultdict(lambda: [0.0] * len(R.columns)), defaultdict(list)
            special = tuple(sorted(o.mod_id for o in rows if o.mod_id in R.special))
            # 저절로도 붙는 꽝은 재료로 붙이는 길이 있어도 뭉친다. 그 재료가 같은 묶음 때문에 막히는 것은 안 본다
            plain = not any(hit for o in rows for hit in self.sort.classes(o)) and (side, name) not in apart and all(o.weight and o.level <= self.level or o.mod_id not in R.special for o in rows) \
                and not any(o.mod_id in R.split or o.mod_id in R.turned for o in rows)
            for o in rows:
                for hit, share in self.sort.classes(o).items():
                    mask = hit, o.mod_id if o.mod_id in R.split else '높음' if plain and self.high and o.level >= self.high else '', self._start(o)
                    W[mask] = [a + b for a, b in zip(W[mask], self._weights(o, share))]
                    T[mask].append((o, share))
                    self.lookup.setdefault(o.mod_id, {})[hit] = mask
            shape = tuple((m, tuple(round(x, 10) for x in w)) for m, w in sorted(W.items()))
            # 한 아이템에 하나까지인 표시로만 붙고 아무 칸도 안 채우는 것은, 붙은 뒤에는 무엇이든 같다
            marks = {m[2] for m in W}
            lone = not any(hit or split for hit, split, _ in W) and (side, name) not in apart and marks in ({1 << OFFER}, {1 << MADE}, {1 << (MADE | LOCK)}) and not any(o.mod_id in R.turned for o in rows)
            alike = self.blend and (side, name) not in apart and any(hit for hit, *_ in W) and not any(split for _, split, _ in W)        # 채우는 칸이 같은 것끼리(원소만 다른 저항). 비중은 저마다의 것을 들고 있는다
            key = (side, tuple(W), 'lone') if lone else (side, 'plain') if plain else (side, tuple(sorted(W)), 'alike') if alike else (side, shape, special, name if (side, name) in apart else '')
            same[key].append((name, dict(shape), T))
        for key, rows in list(same.items()):        # 비중이 가까운 것끼리 fine무리로 나눠 뭉친다
            if len(key) == 2 and self.fine > 1:
                rows = sorted(same.pop(key), key=lambda x: (-sum(map(sum, x[1].values())), x[0]))
                for i, x in enumerate(rows):
                    same[(*key, i * self.fine // max(self.fine, len(rows)))].append(x)
        for key in [k for k in same if k[-1] == 'alike']:       # 채우는 칸은 같아도 비중이 다르면(NEAR배 넘게) 따로 둔다
            near = []
            for x in sorted(same.pop(key), key=lambda x: (-sum(map(sum, x[1].values())), x[0])):
                close = lambda y: all(max(sum(x[1][m]), sum(y[1][m])) <= NEAR * min(sum(x[1][m]), sum(y[1][m])) for m in x[1])
                home = next((rows for rows in near if close(rows[0])), None)
                home.append(x) if home else near.append([x])
            same.update({(*key, i): rows for i, rows in enumerate(near)})
        self.group, place = {}, {}
        for g, (key, items) in enumerate(same.items()):
            s = SIDES[key[0]]
            for mask in dict.fromkeys(m for x in items for m in x[1]):
                members = [list(x[1].get(mask, [0.0] * len(R.columns))) for x in items]
                mean = [sum(ws) / len(items) for ws in zip(*members)]
                alike = all(m == members[0] for m in members)
                parts = [p for x in items for p in x[2].get(mask, ())]
                code = self._line(Line(s, g, len(items), R.marks(mask[2], s, mean), mean, [] if alike else members, self._spread(parts)), mask[0], [o for o, _ in parts])
                for name, _, _ in items:
                    self.group[key[0], name] = g
                    place[key[0], name, mask] = code
        self.lookup = {m: {hit: place[self.options[m].side, self.options[m].group, mask] for hit, mask in by.items()} for m, by in self.lookup.items()}

    def _own(self, side, group, mark, mod_id):
        g, none = self.group.setdefault((side, group), 1 + max(self.group.values(), default=-1)), [0.0] * len(self.recipes.columns)
        return self._line(Line(SIDES[side], g, 1, self.recipes.marks(1 << mark, SIDES[side], none), none, levels=self._spread([(self.options[mod_id], 1.0)]))) + mark

    # ---- 제작 ----

    def _finish(self):
        """번호가 정해진 뒤에 옵션을 번호로 바꾸고, 같은 일을 하는 것은 싼 것만 남긴다"""
        R, out = self.recipes, {}
        first, same = {}, []                    # 붙는 것이 같은 통은 하나로
        for i in range(len(R.columns)):
            column = [w for x in self.lines for w in (x.weights[i], *(m[i] for m in x.members))]
            total = sum(x.weights[i] * x.copies for x in self.lines)
            alone = [j for j, x in enumerate(self.lines) if x.weights[i]]
            same.append(first.setdefault(alone[0] if len(alone) == 1 else tuple(round(w / total, 12) for w in column) if total else (), i))
        pool = lambda i: i if i < 0 else same[i]
        for a, title, r, o, mats in R.rows:
            steps = []
            for s in a.steps:
                if s.count == 1 and not s.more and not s.rerolls:         # 여럿을 보고 고를 때는 묶인 것이 몇인지도 본다
                    s = replace(s, pool=pool(s.pool))
                if s.kind == CHANGE:
                    to = [(low, self.lookup[b][hit], share) for a_, b in R.changes[s.changes[0]] for low in {*self.lookup[a_].values(), *([self.own_of[a_]] if a_ in self.own_of else [])} for hit, share in self.sort.classes(self.options[b]).items()]
                    s = replace(s, changes=tuple(to))
                steps += [s] if s.kind in (ERASE, RARITY) else [replace(s, n=1)] * s.n
            if any(s.kind == ADD and not any(x.weights[s.pool] for x in self.lines) for s in steps):
                continue
            many = {x.group for x in self.lines if x.side < 2 and x.copies > 1}
            blocked = tuple(sorted({self.group[self.options[m].side, self.options[m].group] for m in a.blocked} - many))
            key = replace(a, cost=0, steps=tuple(steps), blocked=blocked)
            if key not in out or a.cost < out[key][0].cost:
                out[key] = replace(key, cost=a.cost), title, r, o, mats
        return list(out.values())

    def unknown(self):
        """이 아이템에 쓸 수 있지만 셈하지 못한 제작 [이름: 까닭]"""
        return tuple(dict.fromkeys(f'{n}: {why}' for why, names in self.recipes.skipped.items() if why != OFF for n in names))

    def side(self, code):
        return 'PS'[self.lines[code // 8 - 1].side]
