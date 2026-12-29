"""가진 아이템 하나를 더 올리는 길. 그 아이템에서 닿는 것만 펼치고, 끝의 값은 value.guess로 매긴다.

남는 돈 = 배수 × (결과의 어림 − 지금의 어림) − 재료비. 배수는 지금 값 ÷ 지금의 어림이라 아무것도 안 하면 0이다.
"""
import functools, re
from collections import Counter
from dataclasses import dataclass, replace

import numpy as np

from app.contracts import CraftPath, CraftStep, Item, ItemLine, ModWeight

from . import numbers
from .numbers import codes
from .table import MARKS, NO_WEIGHTS, Book, named

STATES, CELLS = 800, 40000      # 펼칠 상태와 값을 매길 상태의 수. 닿을 가망이 큰 것부터이고, 못 펼친 것은 판다고 본다. 2만이면 쓸 수 있는 제작이 많은 투구에서 남는 길을 놓친다
JUNK, TIER = 1.15, 1.5          # 가장 덜 보태는 줄의 이 배수까지는 꽝, 같은 묶음의 등급은 이 배수까지 하나로 본다
FORGE = 2                       # 징표로 한꺼번에 바꾸는 줄. 셋부터는 결과가 수만 가지라 보지 않는다
THIN = 0.5                      # 근거가 모자란 결과가 지금보다 비싸면 이득을 로그로 이만큼만 인정한다
WORST = 0.01                    # '가장 망했을 때'는 가장 나쁜 이만큼을 뺀 자리
TRUST = 2.0                     # 어림이 지금 값과 이 배수 안이어야 남는 돈을 셈한다. 결과를 거래소에서 확인할 것(plan.prove)은 가리지 않는다
LEAST = 1.0                     # 이보다 적게 남는 길은 뺀다(ex)
MOST = 8                        # 보일 길
HOPES = 4                       # 거래소에서 확인해 볼 만한 결과
LIKELY = 0.03                   # 이보다 드문 대박은 확인할 결과로 고르지 않고, 평균에서도 고른 결과의 값까지만 친다
TRIED, WORN = 8, 3              # 내가 낄 때: 끼워 재 볼 제작, 보일 제작
HEAVIER = (1.0, 1.5, 2.5, 5.0, 10.0)     # 재료비가 예산을 넘으면 재료비를 이만큼 무겁게 보고 다시 정한다
JUNK_KO, KIND_KO = '쓸모 적은 옵션', {numbers.LOCK: '분열', numbers.OFFER: '훼손', numbers.MADE: '제작'}
GEAR = ('armour.', 'weapon.', 'accessory.')


def why_not(item: Item, options=None) -> str | None:
    """옵션을 바꾸는 제작을 할 수 없는 까닭"""
    own = [x for x in item.lines if x.side]
    n = Counter(x.side for x in own)
    if not (item.category or '').startswith(GEAR):
        return '장비가 아님'
    if item.rarity == 'Unique':
        return '고유 아이템이라 옵션을 붙이는 제작이 없음'
    if item.corrupted or item.sanctified:
        return ('성화' if item.sanctified else '타락') + '한 아이템이라 옵션을 바꾸는 제작이 없음'
    if item.rarity != 'Rare':
        return '레어만 셈한다(마법과 일반은 값을 어림할 수 없다)'
    if not item.identified or not own:
        return '옵션이 없는 글(미확인이거나 옵션 줄이 빠짐)'
    if any(x.hidden for x in own):
        return '훼손 옵션을 먼저 드러내야 셈할 수 있다'
    if options is not None and any(o.weight is None for o in options):
        return NO_WEIGHTS
    lost = [x for x in own if x.kind in MARKS and options is not None and x.mod_id not in {o.mod_id for o in options}]
    if lost:
        return f"붙는 비중을 모르는 옵션이 있어 셈하지 않는다: {', '.join(x.text for x in lost)}"
    if any(x.kind not in MARKS for x in own):
        return '분열, 훼손, 제작 가운데 무엇인지 모르는 줄이 있다'
    if any(re.search('심연 군주의 표식|Mark of the Abyss', x.text) for x in own):
        return '심연 군주의 표식이 있는 아이템은 셈하지 않는다'
    if max(n.values()) > 3:
        return f"접두 {n['P']}줄, 접미 {n['S']}줄로 읽혀 셈하지 않는다"
    if not item.base or not item.ilvl:
        return '베이스나 아이템 레벨을 모름'


def _middle(o):
    return tuple((s, round((lo + hi) / 2, 2)) for s, lo, hi in o.ranges)


def line_of(o, kind='explicit'):
    """아직 없는 줄. 값은 그 등급의 가운데다"""
    return ItemLine(text=o.ko, en=None, stats=_middle(o), kind=kind, side=o.side, tier=None, mod_id=o.mod_id, hidden=False)


class Values:
    """옵션의 등급을 값이 비슷한 것끼리 묶는다. 값 = 그 줄을 더하면 이 아이템이 몇 배가 되나"""

    def __init__(self, item, options, guess, alone=()):
        """alone = 재료가 그 등급을 딱 집어 붙이는 옵션. 다른 등급과 묶으면 값이 어긋난다"""
        self.level = item.ilvl
        own = [x for x in item.lines if x.side]
        rest = tuple(x for x in item.lines if not x.side)
        group = {o.mod_id: (o.side, o.group) for o in options}
        items, at, ask = [], {}, []

        def add(lines):
            key = tuple(sorted((x.side, x.stats) for x in lines))
            if key not in at:
                at[key] = len(items)
                items.append(replace(item, lines=rest + tuple(lines)))
            return at[key]
        for o in options:
            other = [x for x in own if x.side != o.side]
            same = [x for x in own if x.side == o.side and group.get(x.mod_id) != (o.side, o.group)][:2]
            ask.append((add(other + same), add(other + same + [line_of(o)])))
        got = guess(items) if items else []
        self.known = bool(got) and all(p.ex for p in got)
        self.ratio = {o.mod_id: got[b].ex / got[a].ex if self.known else 1.0 for o, (a, b) in zip(options, ask)}
        self.of = {}
        by = {}
        for o, (_, b) in zip(options, ask):
            by.setdefault((o.side, o.ladder), []).append((self.ratio[o.mod_id], o, bool(got) and got[b].enough))
        n = 0
        for side in 'PS':
            low = min((r for (s, _), rows in by.items() if s == side for r, *_ in rows), default=1.0) * JUNK
            for (s, _), rows in by.items():
                if s != side:
                    continue
                top = None
                for r, o, sure in sorted(rows, key=lambda x: (-x[2], -x[0], x[1].mod_id)):
                    if o.mod_id in alone:
                        n += 1
                        self.of[o.mod_id] = n
                        continue
                    if r <= low and self.known:
                        self.of[o.mod_id] = 0
                        continue
                    if not top or top[1] != sure or top[0] > r * TIER:
                        n += 1
                        top = r, sure
                    self.of[o.mod_id] = n

    def classes(self, o):
        return {self.of.get(o.mod_id, 0): 1.0}

    def high(self, options):
        """꽝을 요구 레벨로 나누지 않는다"""

    def _mean(self, tiers):
        w = [o.weight if o.weight and o.level <= self.level else 1e-9 for o in tiers]
        return sum(self.ratio[o.mod_id] * x for o, x in zip(tiers, w)) / sum(w)

    def typical(self, tiers):
        """무리를 대신할 등급: 값이 비중으로 센 평균에 가장 가까운 것"""
        mean = self._mean(tiers)
        return min(tiers, key=lambda o: (abs(self.ratio[o.mod_id] - mean), o.mod_id))

    def off(self, tiers, o):
        """무리의 평균이 대신한 등급의 몇 배인가"""
        return self._mean(tiers) / self.ratio[o.mod_id]


@dataclass
class Found:
    paths: list             # [(CraftPath, 추정한 확률을 썼나)]
    hits: list              # [(CraftPath, 상태, 확률, 예상 값, 비싸지는 것들의 평균)] 결과가 서로 다른 것만, 많이 남을 것부터
    wear: list
    scale: float | None
    why: str | None
    unknown: tuple


class Held:
    def __init__(self, item: Item, options, rules, prices, guess, budget, states=STATES, cells=CELLS, many=FORGE):
        self.item, self.guess, self.budget = item, guess, budget
        turned = {b for r in rules for s in r.steps if s['do'] == 'change' for _, b in s['pairs']}
        fixed = {m for r in rules for s in r.steps if s.get('fixed') for m in s['pool']}
        live = [o for o in options if o.level <= item.ilvl or o.mod_id in turned]
        by = {o.mod_id: o for o in options}
        self.sort = Values(item, live, guess, turned | fixed)
        self.own = [x for x in item.lines if x.side]
        spot = [(by[x.mod_id].side, by[x.mod_id].group) if x.mod_id in by else (x.side, f'그 줄 {i}') for i, x in enumerate(self.own)]
        spot = [(x.side, g if s == x.side else f'그 줄 {i}') for i, (x, (s, g)) in enumerate(zip(self.own, spot))]
        self.book = Book(item.base, item.category, item.ilvl, options, rules, prices, self.sort, allow=None, many=many, apart=set(spot), own=[(*g, MARKS[x.kind], x.mod_id) for g, x in zip(spot, self.own)])
        self.at = {c // 8: x for c, x in zip(self.book.own, self.own)}
        self.rest = tuple(x for x in item.lines if not x.side)
        self.run = numbers.Raiser(self.book.table, numbers.pack(self.book.own), budget, states, cells)
        self._price()

    # ---- 번호를 줄로 ----

    @functools.cached_property
    def _models(self):
        """줄 번호 -> 값을 매길 때 대신할 줄들 [(줄, 그 값에 곱할 배수)]. 꽝은 여럿이 함께 붙으므로 서로 다른 묶음의 것을 셋까지"""
        out = {}
        for i, tiers in enumerate(self.book.tiers, 1):
            if i in self.at:
                out[i] = [(self.at[i], 1.0)]
                continue
            groups = {}
            mean = self.sort.typical(tiers)
            for o in [mean, *sorted(tiers, key=lambda o: (abs(self.sort.ratio[o.mod_id] - self.sort.ratio[mean.mod_id]), o.mod_id))]:
                groups.setdefault(o.group, o)
            out[i] = [(line_of(o), self.sort.off(tiers, o)) for o in list(groups.values())[:3]]
        return out

    def _price(self):
        keys, at, items, off = [], {}, [], []
        for k in self.run.keys:
            rows = tuple(sorted(c >> 3 for c in codes(k)))
            if rows not in at:
                at[rows] = len(items)
                seen, lines, times = Counter(), [], 1.0
                for r in rows:
                    m = self._models[r]
                    line, x = m[min(seen[r], len(m) - 1)]
                    lines.append(line)
                    times *= x
                    seen[r] += 1
                items.append(replace(self.item, lines=self.rest + tuple(lines)))
                off.append(times)
            keys.append(at[rows])
        got = self.guess(items)
        self.now = got[keys[0]]
        self.known = self.now.ex is not None and self.now.ex > 0
        keys = np.array(keys)
        ex, sure = np.array([(p.ex or 0.0) * x for p, x in zip(got, off)])[keys], np.array([p.enough for p in got])[keys]
        if self.known:
            root = self.now.ex
            ex = np.where(~sure & (ex > root), root * (ex / root) ** THIN, ex)
        self.ex, self.sure = ex, sure

    def _name(self, code):
        row = code >> 3
        if row in self.at:
            return self.at[row].text.replace('\n', ' / ')
        tiers = self.book.tiers[row - 1]
        if not self.book.masks[row - 1] and len({o.ladder for o in tiers}) > 1:
            return JUNK_KO
        o = tiers[0]
        lo, hi = ([f(x.ranges[i][j] for x in tiers) for i in range(len(o.ranges))] for f, j in ((min, 1), (max, 2)))
        parts = iter([f'{a:g}~{b:g}' if a != b else f'{a:g}' for a, b in zip(lo, hi)])
        ko = o.ko.replace('#~#', '평균 #') if o.ko.count('#') > len(o.ranges) else o.ko       # 최소와 최대가 한 수치(평균)로 묶인 옵션
        return re.sub('#', lambda m: next(parts, '#'), ko)

    def _change(self, a, b):
        """(잃는 줄, 얻는 줄). 표시만 바뀐 줄은 얻는 쪽에 그 표시를 적는다"""
        gone, new = Counter(codes(a)) - Counter(codes(b)), Counter(codes(b)) - Counter(codes(a))
        lose, gain = [], []
        for c in list(new.elements()):
            was = next((g for g in gone.elements() if g >> 3 == c >> 3), None)
            mark = ', '.join(v for k, v in KIND_KO.items() if c & k and not (was or 0) & k)
            gain.append(self._name(c) + (f' ({mark})' if mark else ''))
            if was is not None:
                gone[was] -= 1
        lose = [self._name(c) for c in gone.elements()]
        return tuple(lose), tuple(gain)

    def _step(self, a, frm, to, chance):
        act, _, r, omens, mats = self.book.actions[a]
        lose, gain = self._change(self.run.keys[frm], self.run.keys[to])
        return CraftStep(materials=named(r, omens, mats), cost_ex=act.cost, lose=lose, gain=gain, chance=min(1.0, float(chance)), assumed=bool(act.guess))

    # ---- 길 ----

    def _route(self, goal, first):
        """잘 풀렸을 때의 차례: 그때마다 지금보다 나아지는 결과 가운데 가장 흔한 것"""
        v, act = self.run.values(goal)
        steps, at, a, seen = [], 0, first, set()
        while a >= 0 and at not in seen and len(steps) < 12:
            seen.add(at)
            to, p = self.run.outcomes(goal, at, a)
            up = v[to] >= (p * v[to]).sum() - 1e-9
            i = np.lexsort((-v[to], -np.where(up, p, -1)))[0]
            steps.append(self._step(a, at, to[i], p[i]))
            at = int(to[i])
            a = int(act[at])
        return tuple(steps), at

    def _path(self, goal, a, sells, start, buy):
        i, p, spent, guessed = self.run.flow(goal, a)
        cost = float((p * spent).sum())
        net = sells[i] - sells[0] - spent
        order = np.argsort(net, kind='stable')
        worst = float(net[order[min(int(np.searchsorted(p[order].cumsum(), WORST + 1e-12, 'right')), len(order) - 1)]])
        lose = float(p[net < -1e-6 * max(1.0, sells[0])].sum())
        money = p * sells[i]
        enough = self.now.enough and not money[~self.sure[i]].sum() > 0.5 * money.sum()
        steps, end = self._route(goal, a)
        return CraftPath(start=start, listing=None, buy_ex=buy, done=max(0.0, 1.0 - lose), cost_ex=cost, cost_high_ex=None, branches=(), net_ex=float((p * net).sum()), lose=min(1.0, lose), worst_ex=worst,
                         wear_pct=None, enough=bool(enough), steps=steps), guessed, end

    def _guess_worn(self, end, weights):
        """점수의 합으로 어림한 것. 끼워 재 볼 후보를 고르는 데만 쓰고 보이지 않는다"""
        gone, new = Counter(codes(self.run.keys[0])), Counter(codes(self.run.keys[end]))
        same = gone & new
        score = lambda c: sum(weights.get(s, 0.0) * (v or 0.0) for s, v in self._models[c >> 3][0][0].stats)
        return sum(map(score, (new - same).elements())) - sum(map(score, (gone - same).elements()))

    def _hope(self, a, sells, start, buy, least):
        """이 제작이 가장 크게 기대는, 그래도 붙을 만한 결과. 평균에서 그보다 비싼 대박의 웃돈은 뺀다"""
        path, guessed, _ = self._path(0, a, sells, start, buy)
        i, p, _, _ = self.run.flow(0, a)
        up = np.maximum(sells[i] - sells[0], 0.0)
        part = np.where(p >= LIKELY, p * up, 0.0)
        j = int(part.argmax())
        sure = float((p * np.minimum(up, up[j])).sum())
        net = path.net_ex - float((p * up).sum()) + sure
        if part[j] > 0 and not guessed and net >= least:
            return replace(path, net_ex=net), int(i[j]), float(p[j]), float(sells[i[j]]), sure

    def _hits(self):
        """결과가 같은 제작은 가장 많이 남는 것 하나만"""
        seen, out = set(), []
        for x in sorted(self.hopes, key=lambda x: (-x[0].net_ex, x[1])):
            rows = tuple(sorted(c >> 3 for c in codes(self.run.keys[x[1]])))
            if rows not in seen:
                seen.add(rows)
                out.append(x)
        return out[:HOPES]

    def _result(self, end):
        """(남는 줄, 새로 붙는 옵션)"""
        rows = [c >> 3 for c in codes(self.run.keys[end])]
        return [self.at[r] for r in rows if r in self.at], [self.sort.typical(self.book.tiers[r - 1]) for r in rows if r not in self.at]

    def find(self, worth: float | None, weights: list[ModWeight], start='지금 이 아이템', buy=0.0, least=LEAST, measure=None, trust=TRUST) -> Found:
        """worth = 지금 값(ex). weights = 옵션 하나가 나에게 얼마나 좋은가(없으면 []).
        measure = [(남는 줄, 새 옵션)]을 지금 캐릭터에 끼워 잰 [(판정, 오른 %) | None]을 주는 함수. 없으면 내가 낄 때는 안 본다"""
        score = {w.stat.split('.', 1)[-1]: w.gain_pct / w.tried for w in weights if w.kind == 'mod' and w.tried} or None
        scale, why, self.hopes = None, None, []
        if not self.known:
            why = self.now.why or '지금 값을 어림할 수 없음'
        elif not worth:
            why = '견줄 값이 없어 계산하지 않음'
        elif not 1 / trust <= worth / self.now.ex <= trust:
            why = '값을 믿을 수 없어 계산하지 않음'
        else:
            scale = worth / self.now.ex
        paths = self._sell(scale, start, buy, least) if scale else []
        if scale and not paths:
            why = '남는 제작 없음'
        wear = self._best_worn(scale, score, start, buy) if score and measure else []
        if score and measure:
            ends = sorted({x[2] for x in (*paths, *wear)})
            got = dict(zip(ends, measure([self._result(e) for e in ends]))) if ends else {}
            pct = lambda end: got[end][1] if got[end] and got[end][0] != 'broken_res' else None
            paths = [(replace(p, wear_pct=pct(end)), guessed, end) for p, guessed, end in paths]
            wear = sorted((replace(p, wear_pct=pct(end)) for p, _, end in wear if got[end] and got[end][0] == 'wear'), key=lambda p: (-p.wear_pct, p.cost_ex, p.steps[0].materials))[:WORN]
        return Found([x[:2] for x in paths], self._hits(), wear, scale, why, self.book.unknown())

    def _sell(self, scale, start, buy, least):
        """출처 있는 확률만 쓴 길과 추정까지 쓴 길을 저마다 MOST개까지. 재료비의 평균이 예산을 넘는 길은 재료비를 더 무겁게 보고 다시 정한다"""
        sells, out, left = self.ex * scale, {}, None
        self.hopes = []
        for heavier in HEAVIER:
            self.run.solve(sells, heavier)
            first = [self.run.first(g) for g in (0, 1)]
            if left is None:
                left = {(0, a) for a in first[0]} | {(1, a) for a, (v, _) in first[1].items() if a not in first[0] or v > first[0][a][0] + 1e-3 * sells[0]}
            left = {(g, a) for g, a in left if first[g][a][0] - sells[0] >= least}
            for g in (0, 1):
                fit = sorted((a for h, a in left if h == g and first[g][a][1] <= self.budget), key=lambda a: -first[g][a][0])
                left -= {(g, a) for a in fit}
                self.hopes += [x for a in fit if not g for x in [self._hope(a, sells, start, buy, least)] if x]
                for a in fit[:MOST]:
                    path, guessed, end = self._path(g, a, sells, start, buy)
                    if path.net_ex >= least and guessed == bool(g):
                        out[g, a] = path, guessed, end
            if not left:
                break
        order = lambda x: (not x[0].enough, -x[0].net_ex, [m for s in x[0].steps for m in s.materials])
        paths = sorted(out.values(), key=order)
        return [x for g in (False, True) for x in [p for p in paths if p[1] == g][:MOST]]

    def _best_worn(self, scale, score, start, buy):
        """한 번만 하고 멈출 때 내가 낄 것으로 나아 보이는 제작들. 정말 나은지는 끼워 재서 가린다"""
        gain = np.array([self._guess_worn(i, score) for i in range(self.run.n)])
        top = max(1.0, float(np.abs(gain).max()))
        self.run.solve(1 + (gain + top) / top, 1e9)
        out = []
        for a in self.run.first(1):
            act = self.book.actions[a][0]
            to, p = self.run.outcomes(1, 0, a)
            good = gain[to] > 0
            if not good.any() or act.cost > self.budget:
                continue
            i = np.lexsort((-gain[to], -np.where(good, p * gain[to], -1)))[0]
            net = scale * (self.ex[to] - self.ex[0]) - act.cost if scale else None
            path = CraftPath(start=start, listing=None, buy_ex=buy, done=min(1.0, float(p[i])), cost_ex=act.cost, cost_high_ex=None, branches=(), net_ex=None if net is None else float((p * net).sum()),
                             lose=None if net is None else min(1.0, float(p[net < 0].sum())), worst_ex=None if net is None else float(net.min()), wear_pct=None,
                             enough=bool(self.now.enough and self.sure[to[i]]), steps=(self._step(a, 0, int(to[i]), p[i]),))
            out.append((float(gain[to[i]]), path, bool(act.guess), int(to[i])))
        out.sort(key=lambda x: (-x[0], x[1].cost_ex, x[1].steps[0].materials))
        return [x[1:] for x in out[:TRIED]]
