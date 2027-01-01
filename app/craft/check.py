"""짧은 확인. 거래소에 묻지 않는다.

1. 작은 문제: 손으로 센 답, 앞으로 센 것과 거꾸로 푼 것의 전수 대조(small.py).
2. 남는 돈: 저장된 복사 글마다 첫 제작의 남는 돈이 옛 식(craftcard._scaled)과 같고, 아무것도 안 하면 0이다.
3. 같은 물음이면 기다린 시간과 상관없이, 새로 풀어도 답이 글자까지 같다.
4. 예상을 거래소에서 확인하는 차례: 남으면 멈추고, 안 맞으면 다음 것, 둘까지.
5. 절사의 징조: 아이템의 줄 가운데 실제 요구 레벨이 가장 낮은 것이 지워진다. 첫 단계도, 새 줄이 붙은 뒤도 그렇다.
6. 유동체: 바꿀 단일 저항이 이미 있어도 이중 저항은 바뀌고, 단일 저항이 같은 것 두 줄이 되지는 않는다.
7. 장갑 목표: saved/gloves.json은 만들면 남는 매물 60개에 옛 revcraft가 같은 시세로 낸 답이다. 목표와 상관없는 옵션은 두 쪽 다 뭉쳐서 평균 비중으로 보는데 뭉치는 폭이 달라 값이 조금씩 다르다. 값이 같은 두 길이 있으면 확률은 크게 다를 수 있어 값으로 견준다. 이 매물들을 요약표로 거르고 골라도 살 만한 것이 1등부터 그대로인지도 본다.
처음에는 장갑 표를 푸느라 오래 걸리고, 다음부터는 저장한 표를 쓴다. 표를 보려면 python -m app.craft.check"""
import contextlib, json, math, os, shutil, sys, tempfile, time
from dataclasses import replace
from unittest import mock

import numpy as np

from app import base, gamedata, market, ninja, setting, value
from app.base import ToolError
from app.contracts import GearGoal, Item, ItemLine, Money, PriceEstimate, ToolStatus

from . import ask, goals, held, numbers, plan, shopping, small, store
from .card import won

SIDES = ('접두', '접미', '등급')
HERE = os.path.dirname(os.path.abspath(__file__))
CLIPS = os.path.join(HERE, '..', 'judge', 'clips.jsonl')
MOST_OFF, USUAL_OFF = 0.3, 0.04       # 장갑: 재료 값을 뺀 값이 옛 답과 달라도 되는 폭. 가장 큰 것, 가운데 것. 꽝을 한 무리로 뭉치고(goals.GoalBook.fine) 값이 거의 없는 상태를 버려(goals.FLOOR) 조금 낮게 나온다. 큰 것은 값이 0.1 div쯤인 매물이다


def health() -> ToolStatus:
    if '제작' not in {t.name for t in gamedata.tables()}:
        return ToolStatus('craft', False, '받은 제작 자료가 없다', 'poe data refresh 제작')
    try:
        numbers.library()
        rules, prices = gamedata.craft_rules(), ninja.prices()
    except (ToolError, OSError, RuntimeError) as e:
        return ToolStatus('craft', False, getattr(e, 'say', None) or str(e), getattr(e, 'fix', None))
    return ToolStatus('craft', True, f'제작 규칙 {len(rules)}개, 재료 시세 {prices.at[5:16].replace("T", " ")}, 저장된 풀이 {len(store._plans())}개', None)


def _items():
    """저장된 복사 글 가운데 제작을 셈할 수 있는 것"""
    out = []
    with open(CLIPS, encoding='utf-8') as f:
        for row in map(json.loads, f):
            item = gamedata.read_clip(row['text'])
            if item.base and not held.why_not(item) and not held.why_not(item, options := gamedata.craft_options(item.base)):
                out.append((item, options))
    return out


@contextlib.contextmanager
def frozen():
    """시세와 값 모델을 저장소의 견본(app/samples/e2e)으로 읽는다. 지금 값 모델은 이틀 안 매물이 모자란 부위의 값을 못 매겨, 견줄 수가 날마다 다르다"""
    with tempfile.TemporaryDirectory(prefix="poe-craft-") as var:
        shutil.copytree(os.path.join(base.ROOT, "app", "samples", "e2e", "var"), var, dirs_exist_ok=True)
        with mock.patch.dict(os.environ, POE_VAR=var, POE_MARKET="saved"):
            yield


def profits(items):
    """-> (남는 돈을 견준 수, 다른 것)"""
    n, bad, rules, prices = 0, [], gamedata.craft_rules(), ninja.prices().ex
    for item, options in items:
        h = held.Held(item, options, rules, prices, value.guess, ask.budget_ex())
        if not h.known:
            continue
        for scale in (0.8, 1.3):
            sells = h.ex * scale
            h.run.solve(sells, held.HEAVIER[0])
            first = h.run.first(1)
            if not first:
                continue
            a = max(first, key=lambda a: first[a][0])
            i, p, spent, _ = h.run.flow(1, a)
            cost, mean = float((p * spent).sum()), float((p * (h.ex[i] - h.ex[0] - spent)).sum())
            old = scale * (mean + cost) - cost
            new = h._path(1, a, sells, '', 0.0)[0].net_ex
            n += 1
            if abs(old - new) > 1e-6 * max(1.0, abs(old)):
                bad.append(f'{item.name} {old:.3f}/{new:.3f}')
        for p in h.find(h.now.ex, []).paths:
            if p[0].net_ex < held.LEAST:
                bad.append(f'{item.name} 남지 않는 길 {p[0].net_ex:.3f}')
    return n, bad


def _same(p):
    return base.dto.dump(replace(p, at=''))


def repeat(items):
    """-> 다른 것"""
    for item, _ in items:
        now = value.guess([item])[0]
        if now.ex:
            break
    else:
        return ['값을 어림할 글이 없다']
    q = ask.item_ask(item, PriceEstimate('search', now.ex * 1.1, None, None, True, 3, '확인', '확인', None))
    whole = plan.solve(q, 300)
    os.unlink(store.path(whole.id))
    short = plan.solve(q, 0.0)
    again = plan.solve(q, 300)
    plan.worn(whole.id, 100)                       # 끼워 잰 것을 채워도 solve의 답은 그대로다
    return [] if short.id == again.id == whole.id and short.state == '더 푸는 중' and not short.paths and whole.state == '다 풂' and _same(whole) == _same(again) == _same(plan.solve(q, 300)) else ['다시 풀면 답이 다르다']


def proving():
    """예상을 거래소에서 확인하는 차례. 값은 견본으로 바꿔 넣는다 -> 다른 것"""
    item = base.dto.sample('CraftTry')
    seen = lambda ex, n=3: PriceEstimate('search' if ex else 'none', ex, ex, ex, True, n, '확인', '확인', None)
    t = lambda k: replace(item, chance=0.5, ex=100.0, up_ex=40.0, seen=None, net_ex=None, path=replace(item.path, net_ex=30.0), gain=(str(k),))       # 지금 20, 재료 10
    p = replace(base.dto.sample('CraftPlan'), state='다 풂', tries=tuple(map(t, range(3))), ask=replace(base.dto.sample('CraftPlan').ask, worth=seen(20.0)))
    bad = []
    for prices, want in (((100.0,), [30.0]), ((20.0, 60.0), [-10.0, 10.0]), ((20.0, None), [-10.0, None]), (((5000.0, 2), 21.0), [None, -9.5])):
        answers = iter(seen(*x) if isinstance(x, tuple) else seen(x) for x in prices)
        with mock.patch.object(plan.value, 'price', side_effect=lambda _: replace(base.dto.sample('PriceReport'), best=next(answers))):
            got = plan.prove(p)
        if [x.net_ex for x in got.tries] != want or bool(won(got)) != bool(want[-1] and want[-1] > 0):
            bad.append(f'확인한 값 {prices}: {[x.net_ex for x in got.tries]}')
    return bad


def walking(g, items):
    """여러 번 만들어 본 것의 평균이 푼 답과 같은가. 갈래 그림의 확률은 칸마다 더하면 1이고, 이어지는 자리가 있나 -> (본 수, 다른 것)"""
    n, bad = 0, []
    for item in items:
        for column in (0, 1):
            key, b, i, row = g.worth(item, column)
            if row is None or row['action'] < 0:
                continue
            w, n = numbers.walk(b.table, key, g.solved(i).columns(column), column), n + 1
            for got, want in ((w.spent, row['cost']), (w.done, row['p'])):
                if abs(got.mean() - want) > 5 * got.std() / len(got) ** 0.5 + 0.01 * want:
                    bad.append(f'{item.name} 만들어 본 평균 {got.mean():.4f}, 푼 답 {want:.4f}')
            tree = g._branches(b, w)
            if not tree or any(abs(sum(x.chance for x in t.ways) - 1) > 1e-9 or any((x.next is None) == (x.end is None) or x.next is not None and x.next >= len(tree) for x in t.ways) for t in tree):
                bad.append(f'{item.name} 갈래 그림이 이어지지 않는다')
    return n, bad


NECKLACE = dict(name='품질 확인', slot='amulet', bases=('혈석 목걸이',), ilvls=(82,), implicit='', prefix=('생명증가5', '생명100', 'explicit.stat_2039822488:20 정신력30 희귀도1'),
                suffix=('근접레벨3', '화저30 냉저30 번저30 모든원소저항12', '힘25 민첩25'), worth_div=200, allow=(), ban=())


def quality():
    """품질을 발라 채운다고 본 완성품이, 그 기폭제로 줄마다 수치를 올려도 정말 목표를 넘나. 표를 풀지는 않는다 -> (본 완성품 수, 다른 것)"""
    bad = [] if [goals.raised(3, 20), goals.raised(3, 40), goals.raised(100, 20), goals.plain(120, 20), goals.plain(100, 40)] == [3, 4, 120, 100, 72] else ['품질의 셈이 다르다']
    t, n, seen = ninja.prices(), 0, set()
    for spec, step in ({**NECKLACE, 'suffix': (*NECKLACE['suffix'][:2], '*')}, 10), (NECKLACE, 1):        # '*' 칸에는 품질이 없어도 되는 줄이 놓인다. 완성품이 많아 열에 하나만 본다
        g = goals.Goal(base.dto.load(GearGoal, json.dumps(spec)), t.ex, t.ex_per_div)
        b = g.groups[0][0]
        for key, (value, _) in list(b.table.ends.items())[::step]:
            boost, weak = b.finish(key)
            n += 1
            if abs(value - (200 - b._boost_cost(boost))) > 1e-9 or bool(boost) != bool(weak) or boost and boost.quality > goals.QUALITY and not any(s == goals.MAX_QUALITY for c in numbers.codes(key) for o in b.tiers[(c >> 3) - 1] for s, *_ in o.ranges):
                bad.append(f'완성품의 값이나 품질이 다르다: {b.shape(key)}')
            for c in weak:
                if (step, c >> 3, boost.shift) in seen:
                    continue
                seen.add((step, c >> 3, boost.shift))
                side = b.lines[(c >> 3) - 1].side
                for o in b.tiers[(c >> 3) - 1]:
                    for stat, lo, hi in o.ranges:
                        lows = [want for _, level, want, *_ in g.targets.tests.get((side, stat), ()) if want is not None and level <= o.level]
                        rolls = [v for v in range(math.ceil(lo), int(hi) + 1) if lows and b.masks[(c >> 3) - 1] == g.targets.hits(side, stat, o.level, v)]
                        if lows and (stat not in boost.stats or not rolls or any(goals.raised(v, boost.use) < min(lows) or v >= min(lows) for v in rolls)):
                            bad.append(f'품질 {boost.use}%로 안 채워진다: {o.ko} {lo:g}~{hi:g}')
    # 이미 발린 기폭제: 글에 종류가 있으면 그것으로, 없고 여럿이 맞으면 모른다고 한다
    life = next(r for r in g.targets.kinds if r.when.get('raises') == 'life')
    o, stat, v = next((o, s, int(hi)) for o in b.options.values() for s, lo, hi in o.ranges if len(o.ranges) == 1 and s in life.when['stats'] and lo > 1 and lo <= goals.plain(int(hi), 20) < int(hi))
    line = ItemLine(o.ko, None, ((stat, v),), 'explicit', o.side, None, o.mod_id, False)
    item = Item('Rare', None, '혈석 목걸이', None, 'accessory.amulet', 82, None, 20, 0, (), False, False, True, (line,), {}, 1, {}, (), None)
    for props, want in (({}, None), ({'품질:life': 20.0}, 'life'), ({'품질:fire': 20.0}, 'fire')):
        x = replace(item, props=props)
        raw, kinds = b.raw(x).lines[0].stats[0][1], [r.when['raises'] for r in g.targets.kinds if b.owned(x, r)]
        if kinds != [want] * bool(want) or want and raw != (goals.plain(v, 20) if want == 'life' else v):
            bad.append(f'이미 발린 기폭제를 잘못 봄: {props} {o.ko} {v} -> {raw} {kinds}')
    # 목표의 기본 옵션이 모자란 아이템은 어느 명령에서도 판정하지 않는다
    g.implicit = gamedata.needs('호신부칸2')
    for count, want in ((1, False), (2, True)):
        try:
            g.place(replace(item, lines=(line, replace(line, side=None, kind='implicit', mod_id=None, stats=((g.implicit[0].stat.partition('.')[2], count),)))))
            got = True
        except ValueError:
            got = False
        if got != want:
            bad.append(f'기본 옵션을 잘못 봄: 호신부 {count}칸')
    return n, bad + ([] if len(seen) >= 4 else ['품질로 채우는 줄이 너무 적다'])


BOOTS = dict(name='절사 확인', slot='boots', bases=('타살리오의 각반',), ilvls=(82,), implicit='', prefix=('이속35', '방어구방어도증가80 방어구방어도160', '생명120'),
             suffix=('원소적용36', '화카저13 냉카저13 번카저13', '화저40 냉저40 번저40'), worth_div=328, allow=(), ban=())
WORN = (('IncreasedLife9', ('MovementVelocity6', 'LocalArmourAndStunThreshold6', 'IncreasedLife9', 'ColdResist8', 'ArmourAppliesToElementalDamage5', 'AbyssModArmourJewelleryAmanamuSuffixFireChaosResistance')),
        ('ReducedFreezeDuration3', ('MovementVelocity6', 'LocalIncreasedPhysicalDamageReductionRatingPercent6', 'IncreasedLife9', 'FireResist7', 'ArmourAppliesToElementalDamage5', 'ReducedFreezeDuration3')),
        ('IncreasedMana6', ('MovementVelocity6', 'LocalIncreasedPhysicalDamageReductionRatingPercent7', 'IncreasedMana6', 'ColdResist8', 'ArmourAppliesToElementalDamage5', 'AbyssModArmourJewelleryAmanamuSuffixFireChaosResistance')))     # 지워질 줄과 아이템의 줄. 마지막 것은 한 번에 완성될 수 있다


def _worn(name, mods, by):
    """등급의 가장 높은 수치로 지은 장화"""
    line = lambda m: ItemLine(by[m].ko, None, tuple((s, hi) for s, _, hi in by[m].ranges), 'desecrated' if m.startswith('Abyss') else 'explicit', by[m].side, None, m, False)
    return Item('Rare', name, BOOTS['bases'][0], None, 'armour.boots', 82, None, 0, 0, (), False, False, True, tuple(map(line, mods)), {}, 1, {}, (), None)


def _outcomes(b, key, act):
    """이 제작을 한 번 했을 때 [(상태, 확률)]. 못 하는 제작이면 빈 것"""
    run = numbers.Raiser(replace(b.table, actions=[act], ends={}, strict=(0,), root=0), key, 1e9, 1, 10**6, whole=True)
    run.solve([0.0] * run.n)
    return [(run.keys[i], p) for i, p in zip(*run.outcomes(0, 0, 0))] if 0 in run.first(0) else []


def fluxes():
    """번개 유동체가 바꾸는 줄: 단일 번개 저항이 있어도 이중 저항은 바뀌고, 단일 번개 저항이 두 줄이 되지는 않는다. 표를 풀지는 않는다 -> 다른 것"""
    bad, t, options = [], ninja.prices(), gamedata.craft_options(BOOTS['bases'][0])
    by, goal = {o.mod_id: o for o in options}, {**BOOTS, 'suffix': ('원소적용36', '번카저13', '번저40'), 'allow': ('crackling-flux',)}
    b = goals.Goal(base.dto.load(GearGoal, json.dumps(goal)), t.ex, t.ex_per_div).groups[0][0]
    fire, cold, light = (f'{x}Resist8' for x in ('Fire', 'Cold', 'Lightning'))
    both, turned = (f'AbyssModArmourJewellery{x}ChaosResistance' for x in ('KurgalSuffixCold', 'UlamanSuffixLightning'))
    act = next(a for a, _, r, *_ in b.actions if r.id == 'crackling-flux')
    key = lambda mods: b.decode(_worn('유동체 확인', mods, by))
    for mods, want in (((light, both), {(light, turned): 1.0}), ((light, fire, both), {(light, fire, turned): 1.0}), ((light, fire), {}), ((light, turned), {}),
                       ((cold, both), {(light, both): 0.5, (cold, turned): 0.5})):
        got, want = dict(_outcomes(b, key(mods), act)), {key(k): p for k, p in want.items()}
        if got.keys() != want.keys() or any(abs(got[k] - p) > 1e-9 for k, p in want.items()):
            bad.append(f"번개 유동체가 잘못 바꾼다: {' + '.join(by[m].ko for m in mods)} → {len(got)}가지, 맞는 것은 {len(want)}가지")
    return bad


def whittling():
    """절사의 징조가 아이템의 실제 요구 레벨로 가장 낮은 줄을 지우나: 첫 단계와, 새 줄이 하나 붙은 다음 단계. 목표와 가진 아이템 올리기(held) 둘 다 본다. 표를 풀지는 않는다 -> 다른 것"""
    bad, t, rules, options = [], ninja.prices(), gamedata.craft_rules(), gamedata.craft_options(BOOTS['bases'][0])
    g = goals.Goal(base.dto.load(GearGoal, json.dumps(BOOTS)), t.ex, t.ex_per_div)
    ends = g.groups[0][0].table.ends
    g._solved[0] = goals.Solved(goals.ordered(np.array([(k & 2**64 - 1, k >> 64, c, -2, v[c], 1.0, 0.0, (0, 0), (0, 0)) for k, v in ends.items() for c in (0, 1)], goals.ROW)))      # 완성품만 아는 표. 처음의 줄이 남아 있는 동안에 완성하는 길만 값이 있다
    by, items = {o.mod_id: o for o in options}, []

    def erased(b, key, act, mine):
        """{아이템의 줄: 지워질 확률}"""
        out = dict.fromkeys(mine.values(), 0.0)
        for k, p in _outcomes(b, key, replace(act, steps=act.steps[:1])):
            for c in numbers.codes(key):
                if c in mine and c not in numbers.codes(k):
                    out[mine[c]] += p
        return out
    for lowest, mods in WORN:
        item = _worn(lowest, mods, by)
        key, b, *_ = g.worth(item, 1)
        h = held.Held(item, options, rules, t.ex, value.guess, ask.budget_ex(), states=1)
        items.append(item)
        for what, b, key, code in (('목표', b, key, lambda x: b.decode(replace(item, lines=(x,)))), ('가진 아이템', h.book, h.run.keys[0], lambda x: h.book.own[item.lines.index(x)])):
            mine = {code(x): x.mod_id for x in item.lines}
            act = next(a for a, _, r, omens, _ in b.actions if r.id == 'perfect-chaos-orb' and [o.id for o in omens] == ['omen-of-whittling'] and not a.guess)
            first = erased(b, key, act, mine)
            if abs(first[lowest] - 1) > 1e-9:
                bad.append(f'{what}: 절사의 징조로 {lowest}({by[lowest].level})가 아닌 줄이 지워진다: {({m: round(p, 2) for m, p in first.items() if p})}')
            later = sorted(by[m].level for m in mods)[1]
            for k, _ in _outcomes(b, key, act):
                wrong = {m: round(p, 2) for m, p in erased(b, k, act, mine).items() if p > 1e-9 and by[m].level > later}
                if wrong:
                    bad.append(f'{what}: 새 줄이 붙은 뒤 {later}보다 높은 줄이 지워진다: {wrong}')
                    break
    n, wrong = walking(g, items)
    # 길만 남겨 둔 작은 표로 답해도 같다. 절사를 켤 길에 그 뒤에 붙은 줄이 있으면 실제 레벨을 모르므로 그 표로 답하지 않는다
    head, _, rows = g.way(items[-1], '').partition(b'\n')
    head, later = json.loads(head), _worn(items[-1].name, [{'IncreasedMana6': 'IncreasedMana8'}.get(m, m) for m in WORN[-1][1]], by)
    few = [goals.Goal(g.goal, t.ex, t.ex_per_div) for _ in range(2)]
    if [x.follow(head['base'], head['level'], head['kept'], rows, item) for x, item in zip(few, (items[-1], later))] != [True, False] or few[0].path(items[-1], 1, '', 0.0) != g.path(items[-1], 1, '', 0.0):
        bad.append('길만 남긴 표의 답이 다르다')
    return bad + wrong + ([] if n else ['절사의 징조로 만들어 본 것이 없다'])


def gloves():
    """-> ([(이름, 옛 확률, 새 확률, 옛 값, 새 값)], 만들어 본 수, 다른 것)"""
    with open(os.path.join(HERE, 'saved', 'gloves.json'), encoding='utf-8') as f:
        d = json.load(f)
    goal = base.dto.load(GearGoal, json.dumps(d['goal']))
    goal = replace(goal, ban=(*goal.ban, 'omen-of-whittling', 'omen-of-abyssal-echoes', 'essence-of-the-abyss:preserved-rib'))       # 옛 답이 셈하지 않은 제작
    g = goals.Goal(goal, d['prices'], d['per_div'])
    g.solve()
    out, items = [], []
    for r in d['rows']:
        item = base.dto.load(Item, json.dumps(r['item']))
        row = g.worth(item, 1)[3]
        items.append(item)
        out.append((item.name, r['p'], 0.0 if row is None else float(row['p']), r['value'], 0.0 if row is None else float(row['value'])))
    n, wrong = walking(g, items[:6])
    sample = base.dto.sample('Listing')
    top, more = sifted(g, [shopping.digest(g, i) for i in range(len(g.groups))], [replace(sample, id=str(k), item=x, price=Money(1, 'exalted', 1.0), alive=None) for k, x in enumerate(items)])
    return out, n, wrong + more + ([] if top else ['거르고 견줄 살 만한 장갑이 없다'])


def sifted(g, tables, listings):
    """요약표로 거르고 고른 살 만한 매물이, 거르지 않고 모두 푼 표에서 찾아 고른 것과 1등부터 끝까지 같은가 -> (1등 (매물 id, 남는 돈) | None, 다른 것)"""
    every, few = (shopping.Shopping(g, tables, 0.0, listings, loose) for loose in (float('-inf'), shopping.LOOSE))
    a, b = ([[(x.id, p.net_ex) for x, p in part] for part in s.offers()] for s in (every, few))
    best = max((x for part in a for x in part), key=lambda x: x[1], default=None)
    if '거르기' in sys.argv:
        print(f'매물 {len(every.samples):,}개 가운데 거르고 남은 것 {sum(x.likely for x in few.samples):,}개. 거르지 않고 본 가장 많이 남는 돈 {max((max(x.gain) for x in every.samples), default=0) / g.now_div:.2f} div. 살 만한 것 {[len(x) for x in a]}, 거른 뒤 {[len(x) for x in b]}')
    return best, [] if a == b else [f'거르고 고른 살 만한 것이 다르다: {a[0][:1]} {a[1][:1]} / {b[0][:1]} {b[1][:1]}']


def check() -> ToolStatus:
    small.by_hand()
    said, items = small.both_ways() + '. ' + small.newer(), _items()
    with frozen():
        n, bad = profits(items)
        bad += repeat(items)
        ends, wrong = quality()
        bad += whittling() + fluxes()
    bad += proving()
    bad += wrong
    rows, walked, wrong = gloves()
    bad += wrong + ([] if walked else ['만들어 본 매물이 없다'])
    off = sorted(abs(r[3] - r[4]) / r[3] for r in rows)
    if n < 10:
        bad.append(f'남는 돈을 견준 것이 {n}번뿐')
    if off[-1] > MOST_OFF or off[len(off) // 2] > USUAL_OFF:
        bad.append('장갑 답이 저장된 것과 다르다')
    line = f'작은 문제 {said}. 글 {len(items)}개로 남는 돈 {n}번이 옛 식과 같다. 품질까지 본 목걸이 완성품 {ends}개가 목표를 넘는다. 절사의 징조가 실제 요구 레벨이 가장 낮은 줄을 지운다. 유동체가 같은 저항 두 줄을 만들지 않고 이중 저항은 바꾼다. 만들어 본 {walked}번의 평균이 푼 답과 같다. 장갑 매물 {len(rows)}개의 값이 옛 답과 가운데 {off[len(off) // 2]:.2%}, 가장 크게 {off[-1]:.1%} 다르다'
    return ToolStatus('craft', not bad, line + ''.join(f' · {b}' for b in bad), None)


def look(path):
    """푼 표의 줄 수를 분열 줄 수와 값으로 나눠 센다"""
    s = goals.Solved.read(path)
    for c in (0, 1):
        rows = s.column(c)
        v = rows['value']
        lines = np.stack([(rows[h] >> np.uint64(16 * i)) & np.uint64(65535) for h in ('lo', 'hi') for i in range(4)])
        locks = ((lines & np.uint64(1)) > 0).sum(0)
        print(f'열 {c}: {len(rows):,}줄, 가장 큰 값 {v.max():.1f}, 줄 수마다 {np.bincount((lines > 0).sum(0)).tolist()}')
        for n in range(int(locks.max()) + 1):
            at = locks == n
            print(f'  분열 {n}줄: {at.sum():,} ' + ' '.join(f'>{t:g}:{(v[at] > t).sum():,}' for t in (0.01, 0.1, 0.5, 1, 2, 5, 10, 30)))


def differ(one, two):
    """같은 표를 두 코드로 푼 답의 차이"""
    a, b = goals.Solved.read(one), goals.Solved.read(two)
    for c in (0, 1):
        x, y = (dict(zip(zip(r['hi'].tolist(), r['lo'].tolist()), r['value'].tolist())) for r in (a.column(c), b.column(c)))
        gap = np.array([abs(x.get(k, 0) - y.get(k, 0)) for k in x.keys() | y.keys()])
        print(f'열 {c}: {len(x):,} / {len(y):,}줄, 가장 큰 차이 {gap.max():.2e}, 0.001 넘게 다른 것 {(gap > 1e-3).sum():,}')


def measure(name, levels, where):
    """목표의 표마다 크기와 푸는 시간. 저장된 풀이가 있어도 새로 푼다"""
    goal, t = setting.get(where).goals[name], ninja.prices()
    g = goals.Goal(replace(goal, ilvls=tuple(levels) or goal.ilvls), t.ex, t.ex_per_div)
    for group, path in zip(g.groups, g.paths):
        b = group[0]
        if '줄' in sys.argv:
            for i, x in enumerate(b.lines, 1):
                print(i, SIDES[x.side], x.group, x.copies, f'표시 {x.marks:08b}', [round(w, 3) for w in x.weights], b.label(i), '|', '; '.join(sorted({o.ko + f' @{o.level}' for o in b.tiers[i - 1]}))[:110])
            for a, title, *_ in b.actions:
                print(f'{a.cost:.4f}', title, '(추정)' if a.guess else '')
            continue
        print(f'{b.base} {b.level} (같은 표 {len(group)}벌): 줄 {[sum(x.side == s for x in b.lines) for s in (0, 1)]}, 제작 {len(b.actions)}, 완성품 {len(b.table.ends):,}', flush=True)
        at = time.time()
        goals.make(b.table, path)
        print(f'  {time.time() - at:.1f}초 · {path}')
        look(path)
        for x in market.stock(g.category, hours=24 * 30, alive_only=False) if '매물' in sys.argv else ():
            try:                                # 베이스와 레벨이 달라도 이 표의 것으로 친다. 두 코드의 답을 견줄 때 쓴다
                got = [g.worth(replace(x.item, base=b.base, ilvl=b.level), c)[3] for c in (0, 1)]
            except ValueError:
                continue
            if got[1] is not None:
                print('매물', x.id[:8], *(0 if r is None else f"{r['value']:.4f} {r['p']:.5f}" for r in got))


if __name__ == '__main__' and len(sys.argv) > 1:      # python3 -m app.craft.check 목걸이 82 [줄] [매물] [--setting 시험]
    if sys.argv[1] == '작은':
        small.by_hand()
        print(small.both_ways(), small.newer(), sep='\n')
    elif sys.argv[1] in ('절사', '유동체'):
        with frozen():
            print((whittling if sys.argv[1] == '절사' else fluxes)())
    elif sys.argv[1] == '거르기':                          # python3 -m app.craft.check 거르기 장갑. poe craft goal 장갑으로 푼 표와 지금 창고로 본다
        goal = setting.get(sys.argv[sys.argv.index('--setting') + 1] if '--setting' in sys.argv else '내빌드').goals[sys.argv[2]]
        need = plan._prepared(goal)
        g = plan._priced(goal, need)
        rows = plan._stock(g.category)
        few = shopping.Shopping(g, need['tables'], 0.0, rows)
        print(sifted(g, need['tables'], rows), walking(g, [x.listing.item for x in few.samples if x.likely][:40]))
    elif len(sys.argv) == 3 and sys.argv[2].endswith('.zst'):
        differ(*sys.argv[1:])
    else:
        look(sys.argv[1]) if sys.argv[1].endswith('.zst') else measure(sys.argv[1], [int(x) for x in sys.argv[2:] if x.isdigit()], sys.argv[sys.argv.index('--setting') + 1] if '--setting' in sys.argv else '내빌드')
elif __name__ == '__main__':
    for r in gloves()[0]:
        if abs(r[3] - r[4]) > 0.02 * r[3]:
            print(r[0], f'확률 옛 {r[1]:.5f} 새 {r[2]:.5f} · 값 옛 {r[3]:.3f} 새 {r[4]:.3f}')
    print(check())
