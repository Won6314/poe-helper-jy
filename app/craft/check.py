"""짧은 확인: 대표 아이템 1개 남는 돈 계산 + 절사의 징조 1건 + 유동체 1건 + 거래소 확인 차례만 본다."""
import contextlib, json, os, shutil, sys, tempfile
from dataclasses import replace
from unittest import mock

from app import base, gamedata, ninja, value
from app.base import ToolError
from app.contracts import GearGoal, Item, ItemLine, ToolStatus

from . import ask, goals, held, numbers, plan, small, store
from .card import won

HERE = os.path.dirname(os.path.abspath(__file__))
CLIPS = os.path.join(HERE, '..', 'judge', 'clips.jsonl')

BOOTS = dict(name='절사 확인', slot='boots', bases=('타살리오의 각반',), ilvls=(82,), implicit='', prefix=('이속35', '방어구방어도증가80 방어구방어도160', '생명120'),
             suffix=('원소적용36', '화카저13 냉카저13 번카저13', '화저40 냉저40 번저40'), worth_div=328, allow=(), ban=())
WORN_ONE = ('IncreasedLife9', ('MovementVelocity6', 'LocalArmourAndStunThreshold6', 'IncreasedLife9', 'ColdResist8', 'ArmourAppliesToElementalDamage5', 'AbyssModArmourJewelleryAmanamuSuffixFireChaosResistance'))


def health() -> ToolStatus:
    if '제작' not in {t.name for t in gamedata.tables()}:
        return ToolStatus('craft', False, '받은 제작 자료가 없다', 'poe data refresh 제작')
    try:
        numbers.library()
        rules, prices = gamedata.craft_rules(), ninja.prices()
    except (ToolError, OSError, RuntimeError) as e:
        return ToolStatus('craft', False, getattr(e, 'say', None) or str(e), getattr(e, 'fix', None))
    return ToolStatus('craft', True, f'제작 규칙 {len(rules)}개, 재료 시세 {prices.at[5:16].replace("T", " ")}, 저장된 풀이 {len(store._plans())}개', None)


@contextlib.contextmanager
def frozen():
    with tempfile.TemporaryDirectory(prefix='poe-craft-') as var:
        shutil.copytree(os.path.join(base.ROOT, 'app', 'samples', 'e2e', 'var'), var, dirs_exist_ok=True)
        with mock.patch.dict(os.environ, POE_VAR=var, POE_MARKET='saved'):
            yield


def _one_item():
    with open(CLIPS, encoding='utf-8') as f:
        for row in map(json.loads, f):
            item = gamedata.read_clip(row['text'])
            if item.base and not held.why_not(item) and not held.why_not(item, options := gamedata.craft_options(item.base)):
                if value.guess([item])[0].ex:
                    return item, options
    return None, None


def _profit_one():
    item, options = _one_item()
    if not item:
        return ['대표 아이템을 찾지 못함']
    h = held.Held(item, options, gamedata.craft_rules(), ninja.prices().ex, value.guess, ask.budget_ex())
    if not h.known:
        return [f'{item.name}: 값을 어림하지 못함']
    h.run.solve(h.ex, held.HEAVIER[0])
    first = h.run.first(1)
    if not first:
        return []
    a = max(first, key=lambda k: first[k][0])
    i, p, spent, _ = h.run.flow(1, a)
    old = float((p * (h.ex[i] - h.ex[0] - spent)).sum())
    new = h._path(1, a, h.ex, '', 0.0)[0].net_ex
    return [] if abs(old - new) <= 1e-6 * max(1.0, abs(old)) else [f'{item.name} 남는 돈 다름 {old:.3f}/{new:.3f}']


def _worn(name, mods, by):
    line = lambda m: ItemLine(by[m].ko, None, tuple((s, hi) for s, _, hi in by[m].ranges), 'desecrated' if m.startswith('Abyss') else 'explicit', by[m].side, None, m, False)
    return Item('Rare', name, BOOTS['bases'][0], None, 'armour.boots', 82, None, 0, 0, (), False, False, True, tuple(map(line, mods)), {}, 1, {}, (), None)


def _outcomes(b, key, act):
    run = numbers.Raiser(replace(b.table, actions=[act], ends={}, strict=(0,), root=0), key, 1e9, 1, 10**6, whole=True)
    run.solve([0.0] * run.n)
    return [(run.keys[i], p) for i, p in zip(*run.outcomes(0, 0, 0))] if 0 in run.first(0) else []


def _whittling_one():
    t, options = ninja.prices(), gamedata.craft_options(BOOTS['bases'][0])
    by = {o.mod_id: o for o in options}
    lowest, mods = WORN_ONE
    item = _worn(lowest, mods, by)
    b0 = goals.Goal(base.dto.load(GearGoal, json.dumps(BOOTS)), t.ex, t.ex_per_div).groups[0][0]
    b = b0.keep(b0.levels_of(b0.raw(item)))
    key = b.decode(b.raw(item))
    mine = {b.decode(replace(item, lines=(x,))): x.mod_id for x in item.lines}
    act = next(a for a, _, r, omens, _ in b.actions if r.id == 'perfect-chaos-orb' and [o.id for o in omens] == ['omen-of-whittling'] and not a.guess)
    erased = dict.fromkeys(mine.values(), 0.0)
    for k, p in _outcomes(b, key, replace(act, steps=act.steps[:1])):
        for c in numbers.codes(key):
            if c in mine and c not in numbers.codes(k):
                erased[mine[c]] += p
    return [] if abs(erased[lowest] - 1) <= 1e-9 else [f'절사의 징조가 {lowest} 대신 {erased}를 지움']


def _flux_one():
    t, options = ninja.prices(), gamedata.craft_options(BOOTS['bases'][0])
    by = {o.mod_id: o for o in options}
    goal = {**BOOTS, 'suffix': ('원소적용36', '번카저13', '번저40'), 'allow': ('crackling-flux',)}
    b = goals.Goal(base.dto.load(GearGoal, json.dumps(goal)), t.ex, t.ex_per_div).groups[0][0]
    light, fire = 'LightningResist8', 'FireResist8'
    both, turned = 'AbyssModArmourJewelleryKurgalSuffixColdChaosResistance', 'AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance'
    act = next(a for a, _, r, *_ in b.actions if r.id == 'crackling-flux')
    key = lambda ms: b.decode(_worn('유동체 확인', ms, by))
    got1 = dict(_outcomes(b, key((light, both)), act))
    got2 = dict(_outcomes(b, key((light, fire)), act))
    if got1 != {key((light, turned)): 1.0} or got2:
        return [f'유동체 오류: 이중저항 {len(got1)}가지, 단일중복 {len(got2)}가지']
    return []


def proving():
    item = base.dto.sample('CraftTry')
    seen = lambda ex, n=3: replace(base.dto.sample('PriceEstimate'), kind='search' if ex else 'none', ex=ex, lo=ex, hi=ex, enough=True, n=n)
    t = lambda k: replace(item, chance=0.5, ex=100.0, up_ex=40.0, seen=None, net_ex=None, path=replace(item.path, net_ex=30.0), gain=(str(k),))
    p = replace(base.dto.sample('CraftPlan'), state='다 풂', tries=tuple(map(t, range(3))), ask=replace(base.dto.sample('CraftPlan').ask, worth=seen(20.0)))
    answers = iter([seen(20.0), seen(60.0)])
    with mock.patch.object(plan.value, 'price', side_effect=lambda _: replace(base.dto.sample('PriceReport'), best=next(answers))):
        got = plan.prove(p)
    return [] if [x.net_ex for x in got.tries] == [-10.0, 10.0] and bool(won(got)) else [f'확인 차례 오류: {[x.net_ex for x in got.tries]}']


def check() -> ToolStatus:
    with frozen():
        bad = _profit_one() + _whittling_one() + _flux_one()
    bad += proving()
    return ToolStatus('craft', not bad, ' / '.join(bad) or '대표 1개 남는 돈 + 절사의 징조 1건 + 유동체 1건 + 확인 차례 정상', None)


if __name__ == '__main__':
    if sys.argv[1:] == ['작은']:
        small.by_hand()
        print(small.both_ways(), small.newer(), sep='\n')
    else:
        r = check()
        print(r.line)
        raise SystemExit(not r.ok)
