"""제작을 푸는 한 곳. 목표, 아이템, 훑기가 모두 solve를 지난다.

같은 물음(ask)과 같은 입력(inputs)이면 id도 답도 같다. 푸는 일은 늘 뒤쪽 프로세스(work)가 하고 solve는 그것을 wait_sec까지 기다린다.
"""
import builtins, hashlib, json, os, time
from collections import Counter
from dataclasses import replace

from app import base, character, gamedata, market, ninja, setting, value
from app.base import ToolError
from app.contracts import FITS, CraftAsk, CraftPlan, CraftTry, FindQuery, GearGoal

from . import goals, held, numbers, scan, shopping, store, wearing
from .card import LEAST, gain, mats, money, odds as odds_text

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, 'config.json'), encoding='utf-8') as _f:
    _PC = json.load(_f)['plan']

MEMORY = min(_PC['memory_gb_cap'], base.MEMORY_GB) * 2**30
ENOUGH, FILLS = _PC['enough'], _PC['fills']
SHOWN = _PC['shown']
LOOKS, SEEK = _PC['looks'], _PC['seek']
TRIES, SELLERS = _PC['tries'], _PC['sellers']
CODE = ('held.py', 'wearing.py', 'table.py', 'numbers.py', 'plan.py', 'scan.py', 'goals.py', 'shopping.py', '../market/match.py', *numbers.SOURCES)
NOT_SEEN = f'징표로 {held.FORGE + 1}줄 이상 한꺼번에 바꾸기: 안 본 길'


def find_query(**kw) -> FindQuery:
    """안 적은 칸은 가리지 않는다"""
    return FindQuery(**{**dict(base=None, category=None, unique=None, name=None, seller=None, rarity='rare', need=(), some=(), without=(), ilvl=(None, None), corrupted=False, desecrated=None,
                               fractured=None, crafted=None, sockets_min=None, quality_min=None, armour_only=False, listed_within=None, price_ex=(None, None), price_div=None, count=30,
                               patient=False, note='', props_min={}, sums=()), **kw})


# ---- 입력 ----

def _hash(x) -> str:
    return hashlib.sha256(base.dto.dump(x).encode()).hexdigest()[:12]


def _rules() -> str:
    h = hashlib.sha256()
    for n in CODE:
        with open(os.path.join(HERE, n), 'rb') as f:
            h.update(f.read())
    return _hash([gamedata.craft_rules(), h.hexdigest()])


def _model(category) -> str:
    try:
        return value.model(category)[0].at
    except (ToolError, IndexError):
        return '없음'


def _weights(category):
    """저장된 옵션 점수. 어느 명령에서 불러도 같은 칸(부위의 첫 칸)을 본다"""
    slot = builtins.next(iter(FITS.get(category, ())), None)
    try:
        return character.weights('지금', slot, stored=True) if slot else []
    except ToolError:
        return []


def _me():
    """끼워 재는 값을 바꾸는 것: 지금 캐릭터와 재는 조건"""
    f = character.get('지금')
    return f.xml, setting.resolve(f.setting), setting.get(f.setting).score


def _goal(ask) -> GearGoal:
    known = setting.get(ask.setting).goals
    if ask.goal not in known:
        raise ToolError('not_found', f'그런 목표가 없다: {ask.goal}. 있는 것: {", ".join(known)}')
    return known[ask.goal]


def _category(ask):
    if ask.goal:
        return goals.category(_goal(ask))
    if ask.item:
        return ask.item.category
    if ask.scan.category:
        return ask.scan.category
    return builtins.next((o.category for o in _named(ask.scan.base)), None)


def _named(name):
    rows = market.stock(None, name)
    if not rows:
        raise ToolError('not_found', f'쌓인 매물에 {name}이 없다', fix=f'poe find --base "{name}"')
    return [x.item for x in rows[:1]]


def _rules_of(goal) -> str:
    """목표의 답을 바꾸는 것 가운데 시세와 매물이 아닌 것. 요약표(store.need)의 이름이다"""
    return _hash([_rules(), [gamedata.craft_options(b) for b in goal.bases], goal])


def _stock(category) -> list:
    """목표의 재료를 고를 매물. 사라진 것도 있다: 어느 검색에서 살 만한 것이 나오나를 센다"""
    return market.stock(category, hours=24 * shopping.DAYS, alive_only=False)


def _inputs(ask) -> dict[str, str]:
    category = _category(ask)
    weights = _weights(category)
    options = [gamedata.craft_options(ask.item.base)] if ask.item and ask.item.base and not ask.goal and not held.why_not(ask.item) else []
    stock = scan.usable(ask.scan) if ask.scan else _stock(category) if ask.goal and not ask.item else None
    return {'prices': ninja.prices().at, 'model': _model(category), 'stock': '안 씀' if stock is None else _hash([[x.id, x.price, x.alive] for x in sorted(stock, key=lambda x: x.id)]),
            'weights': _hash([weights, *_me()]) if weights else '없음', 'rules': _rules_of(_goal(ask)) if ask.goal else _hash([_rules(), options, None])}


def _fill(ask) -> str | None:
    """훑기와 값 모델의 모자란 매물을 검색 하나씩 채우고 그때마다 다시 센다. 한 명령에서 다섯 번까지. 목표는 _stocked가 한다"""
    done, notes, category = 0, [], _category(ask)
    if ask.scan:
        q = ask.scan
        for within in ('1day', '3days', '1week'):
            if len(scan.usable(q)) >= ENOUGH or done >= FILLS:
                break
            did, why = market.fill(find_query(base=q.base, category=None if q.base else q.category, ilvl=q.ilvl, price_ex=q.price_ex, listed_within=within, note='제작 재료 훑기'))
            done += did
            notes += [] if did else [why]
    n, line = value.prepare(category, most=FILLS - done)
    return ' · '.join(([f'매물 검색 {done}번'] if done else []) + list(dict.fromkeys(notes)) + ([f'값 모델: {line}'] if line else [])) or None


# ---- 풀기 ----

def _blank(ask, inputs, plan_id, filled, **more) -> CraftPlan:
    return CraftPlan(**{**dict(v=1, id=plan_id, ask=ask, inputs=inputs, at=base.now(), state='다 풂', why=None, filled=filled, scale=None, paths=(), guessed=(), tries=(), wear=(), searches=(), used=(), possible=(),
                               finished=None, unknown=()), **more})


def _item(ask, measure=None) -> dict:
    """measure가 없으면 팔 때의 길만. 있으면 같은 길에 낄 때의 값까지(worn)"""
    item = ask.item
    why = held.why_not(item)
    options = [] if why else gamedata.craft_options(item.base)
    why = why or held.why_not(item, options)
    if why:
        return dict(state='못 풂', why=why)
    h = held.Held(item, options, gamedata.craft_rules(), ninja.prices().ex, value.guess, ask.budget_ex)
    got = h.find(ask.worth.ex if ask.worth else None, _weights(item.category) if measure else [], measure=measure, trust=float('inf'))
    keep = lambda g: tuple(p for p, guessed in got.paths if guessed == g and p.done >= ask.min_chance)
    tries = []
    for p, state, chance, ex, up in got.hits if not measure else ():
        made = wearing.made(item, *h._result(state)) if p.done >= ask.min_chance else None
        if made:
            tries.append(CraftTry(path=p, made=made, gain=h._change(h.run.keys[0], h.run.keys[state])[1], chance=min(1.0, chance), ex=ex, up_ex=up, seen=None, net_ex=None))
    return dict(why=got.why, tries=tuple(tries), scale=got.scale, paths=keep(False), guessed=keep(True), wear=tuple(p for p in got.wear if p.done >= ask.min_chance), unknown=(*got.unknown, NOT_SEEN))


def _scan(ask) -> dict:
    rows = scan.usable(ask.scan)
    if not rows:
        return dict(state='못 풂', why='분열, 훼손, 제작을 아는 매물이 창고에 없다')
    known, guessed, broken = scan.run(ask.scan, rows, gamedata.craft_rules(), ninja.prices().ex, ask.budget_ex, {c: _weights(c) for c in {x.item.category for x in rows}})
    keep = lambda part: [(x, p) for x, p in part if p.done >= ask.min_chance]
    paths, guesses = scan.numbered([keep(known), keep(guessed)], '제작 재료 훑기')
    return dict(paths=paths, guessed=guesses, why=None if paths else '사서 만들면 남는 매물이 없음', unknown=(*((f'매물 {broken}개: 셈하다 실패',) if broken else ()), NOT_SEEN))


def _heavy():
    """오래 걸리고 메모리를 많이 쓰는 것은 한 번에 하나"""
    return base.locked(base.var('craft', 'heavy'))


def _priced(goal, fixed) -> goals.Goal:
    """굳힌 시세로 푼 표를 쓰고, 보일 재료비와 값은 지금 시세로 세는 목표"""
    return goals.Goal(goal, fixed['ex'], fixed['ex_per_div'], ninja.prices())


def _ready(need) -> bool:
    """요약표와 푼 표가 다 있나. 있으면 쓴 것으로 쳐서 지우는 때를 미룬다"""
    paths = [base.var('craft', t['file']) for t in need and need['tables'] or ()]
    if not paths or not all(map(os.path.exists, paths)):
        return False
    for p in paths:
        os.utime(p)
    return True


def _prepared(goal) -> dict:
    """하루 동안 쓸 푼 표와 그 요약표. 없는 것만 푼다. 목표마다 하루의 처음 한 번은 오래 걸린다"""
    rules = _rules_of(goal)
    need = store.fixed(rules)
    if _ready(need):
        return need
    g = _priced(goal, need)
    g.solve()
    if need['tables'] is None:
        need |= {'words': [g.targets.word(i) for i in range(len(g.targets.slots))], 'tables': []}
        for i in range(len(g.groups)):
            need['tables'].append(shopping.digest(g, i))
            g.drop(i)
        store.summed(rules, need)
    return need


def required(plan: CraftPlan) -> tuple[list[str], list[tuple[str, str]]]:
    """그 목표에서 처음부터 붙어 있어야 하는 칸들과, 둘 다 없으면 안 되는 짝들. 요약표가 없으면 빈 것"""
    need = store.solved(plan.inputs['rules'])
    return shopping.required(need['words'], need['tables']) if need and need['tables'] else ([], [])


def saved(name: str, where: str, item) -> CraftPlan:
    """새로 풀지 않고 마지막으로 푼 것. 언제 시세로 풀었는지와, 그 뒤에 목표나 규칙이 바뀌었는지를 적는다"""
    plan = store.saved(name, where, item)
    if not plan:
        raise ToolError('not_found', f'{name}: 저장된 풀이가 없다', fix='--saved를 빼고 부르면 새로 푼다')
    store.remember(base.session(), plan.id)            # 이어서 craft next를 부를 수 있게
    now = plan.ask.goal in setting.get(where).goals and _inputs(plan.ask)['rules'] == plan.inputs['rules']
    said = f"새로 풀지 않은 것이다. 재료 시세는 {plan.inputs['prices'][5:16].replace('T', ' ')}의 것" + ('' if now else '. 그 뒤에 목표나 제작 규칙이 바뀌어 지금 답과 다를 수 있다')
    return replace(plan, why=' · '.join(filter(None, [said, plan.why])))


def _luck(g, known, guessed) -> list:
    """보일 매물마다, 확률을 모르는 제작에 거는 길 가운데 가장 낮은 확률로 이기는 것 하나. 나머지는 그 매물을 --with로 물으면 나온다"""
    shown = {x.id: (x, p) for x, p in (*known[:SHOWN], *guessed[:SHOWN])}
    return [(x, c) for x, p in shown.values() for c in g.chances(x.item, p.start, None, p.buy_ex)[:1]]


def _unknown(g) -> tuple[str, ...]:
    return (*dict.fromkeys(u for group in g.groups for b in group for u in b.unknown()),)


def _shop(ask, need) -> dict:
    """창고의 매물 가운데 살 만한 것과, 새로 찾을 검색"""
    goal = _goal(ask)
    g = _priced(goal, need)
    shop = shopping.Shopping(g, need['tables'], ask.min_chance, _stock(g.category))
    known, guessed = shop.offers()
    paths, guesses, possible = scan.numbered([known, guessed, _luck(g, known, guessed)], f'목표 {goal.name}의 재료')
    searches = tuple(shop.ready(t) for t in shop.plan())
    most, least = f'{shopping.KEEP:.0%}', f'완성 확률이 {ask.min_chance:.3g} 이상이면서 ' if ask.min_chance else ''
    why = None if paths or guesses else f'창고에 있는 매물 가운데 사서 만들면 {least}완성품 값의 {most} 넘게 남는 것이 없다' if searches else f'이 목표는 재료를 거저 얻어도 {least}완성품 값의 {most}가 남는 길이 없다'
    return dict(paths=paths, guessed=guesses, possible=possible, searches=searches, finished=shop.finished(), why=' · '.join(filter(None, [why, _lost(g)])) or None, unknown=_unknown(g))


def _lost(g) -> str | None:
    """시세표에서 빠진 재료 때문에 뺀 길이 있으면 그 재료들"""
    ko = lambda m: n.ko if (n := gamedata.name(m)) else m
    return f'지금 시세를 모르는 재료가 들어 뺀 길이 있다: {", ".join(sorted(map(ko, g.lost)))}' if g.lost else None


def _when(at: str) -> str:
    return at[5:16].replace('T', ' ')


def _followed(g, rules, item) -> tuple[goals.Goal, str] | None:
    """앞서 물은 재료의 길 안에 있는 아이템이면, 큰 표 없이 그 길에 남긴 것으로 답할 목표와 그것을 푼 시세의 때. g = 오늘 굳힌 시세의 목표"""
    mark = lambda ex, per_div: _hash([ex, per_div])
    known = {mark(g.prices, g.per_div): g}          # 하나 만드는 데 몇 초 걸린다
    for path in store.ways(rules):
        head, _, rows = goals.unpacked(path).partition(b'\n')
        head = json.loads(head)
        at = mark(head['ex'], head['ex_per_div'])
        g = known[at] = known.get(at) or _priced(g.goal, head)
        if g.follow(head['base'], head['level'], head['kept'], rows, item):
            os.utime(path)
            return g, head['at']
    return None


def _leave(g, rules, item, at) -> None:
    """이 아이템의 길에서 지나는 상태를 따로 남긴다. 큰 표를 지운 뒤에도 그 길 안의 --with에 바로 답하게. at = 표를 푼 시세의 때"""
    data = g.way(item, at)
    if data:
        goals.packed(store.way_path(rules, data), data)


def leave_work(ask: CraftAsk) -> bool:
    """뒤쪽 프로세스에서 ask.item의 길을 남긴다. 큰 표가 이미 없으면 못 남긴다"""
    base.host.limit_memory(MEMORY)
    goal = _goal(ask)
    rules = _rules_of(goal)
    need = store.solved(rules)
    if not _ready(need):
        return False
    _leave(_priced(goal, need), rules, ask.item, need['at'])
    return True


def _from(ask) -> dict:
    """가진 아이템에서 목표까지. 이미 산 것이라 20%를 따지지 않는다. 푼 표가 있으면 그것으로, 없으면 앞서 물은 재료의 길로, 그것도 없으면 이 아이템의 분열 줄이 든 표만 푼다"""
    goal = _goal(ask)
    rules = _rules_of(goal)
    fixed = store.fixed(rules, keep=True)
    g = _priced(goal, fixed)
    try:
        i, _, _ = g.place(ask.item)
        old = None if os.path.exists(g.paths[i]) else _followed(g, rules, ask.item)
        if not old:
            with _heavy():
                g.solve(ask.item)
        (g, at), out = old or (g, fixed['at']), [(), ()]
        for column in (0, 1):
            p = g.path(ask.item, column, '지금 이 아이템', 0.0)
            if p and p.done >= ask.min_chance and (not column or any(s.assumed for s in p.steps)):
                out[column] = (p,)
        possible = g.chances(ask.item, '지금 이 아이템', None, 0.0)
        if not old:
            _leave(g, rules, ask.item, at)
    except ValueError as e:
        return dict(state='못 풂', why=str(e), unknown=_unknown(g))
    lost = _lost(g)
    why = [f'앞서 물은 재료의 길에 남긴 것으로 답했다. 순서와 확률은 {_when(at)} 시세로 고른 것이고, 재료비와 값은 지금 시세다' + ('' if out[0] or lost else '. 출처 있는 확률만으로 남는 길이 있는지는 거기에 없다') if old
           else None if out[0] or lost else '확률을 셈할 수 있는 제작만으로 이 아이템에서 목표까지 가는 길은 재료비가 완성품 값보다 비싸다', lost]
    return dict(paths=out[0], guessed=out[1], possible=possible, why=' · '.join(filter(None, why)) or None, unknown=(*_unknown(g), *(('기폭제에 거는 길: 푼 표를 지워 안 셈',) if old else ())))


def next(no: int, session: str) -> CraftPlan:
    """그 대화의 마지막 목표 계획에 이어, 검색 하나의 매물을 판정한다. 같은 번호를 다시 주면 다시 보일 뿐이다"""
    plan, result = store.last(session), market.result(no)
    goal = _goal(plan.ask)
    need = store.solved(_rules_of(goal))              # 하루가 넘었어도 표가 남아 있으면 그것으로 답한다
    if not _ready(need):
        raise ToolError('not_found', f'{goal.name}: 푼 표가 없다. 하루 안 쓰면 지운다', fix=f'poe craft goal {goal.name}' + ('' if plan.ask.setting == '내빌드' else f' --setting {plan.ask.setting}') + ' 뒤에 다시 부른다')
    g = _priced(goal, need)
    seen = {x.id for n in plan.used if n != no for x in market.result(n).listings}
    shop = shopping.Shopping(g, need['tables'], plan.ask.min_chance, list(result.listings))
    good, maybe = shop.offers(seen)
    known, guessed = ([replace(p, listing=x.no) for x, p in part] for part in (good, maybe))
    possible = tuple(replace(p, listing=x.no) for x, p in _luck(g, good, maybe))
    left = tuple(s for s in plan.searches if result.query is None or _same(s.query) != _same(result.query))
    skipped = Counter(x.why for x in shop.samples if x.why)
    outside = len(result.listings) - len(shop.samples)
    notes = [f'{no}번 {len(result.listings)}개 가운데 살 만한 것 {len({x.id for x, _ in (*good, *maybe)})}개'] + [f'{k} {n}개' for k, n in skipped.items()] + ([f'목표 밖의 베이스나 레벨 {outside}개'] if outside else [])
    old = sum(x.seen_at < result.at for x in result.listings)
    notes += [f'{old}개의 산 값은 앞서 본 것이라 바뀌었을 수 있다. 사기 전에 poe share로 본다'] if old else []
    notes += [f'순서와 확률은 {_when(need["at"])} 시세로 푼 것'] if time.time() - need['made'] > store.FRESH else []
    notes += [lost] if (lost := _lost(g)) else []
    used = (*(n for n in plan.used if n != no), no)
    inputs = _inputs(plan.ask)
    made = replace(plan, id=store.name(plan.ask, inputs, f'{plan.id} {used}'), inputs=inputs, at=base.now(), paths=tuple(known), guessed=tuple(guessed), possible=possible, searches=left, used=used, why=' · '.join(notes))
    store.save(made)
    store.remember(session, made.id)
    return made


def _same(q: FindQuery):
    """받은 수와 메모만 다른 검색은 같은 검색이다"""
    return replace(q, count=1, note='', patient=False)


def note(no: str, session: str) -> str:
    """매물 카드에 붙일 순서. 매물의 번호는 next나 훑기가 보인 것이다"""
    plan = store.last(session)
    p = builtins.next((p for p in (*plan.paths, *plan.guessed) if p.listing == no), None)
    if not p:
        search, _, _ = no.partition('.')
        plan = next(int(search), session) if search.isdigit() else plan
        p = builtins.next((p for p in (*plan.paths, *plan.guessed) if p.listing == no), None)
    if not p:
        raise ToolError('not_found', f'{no}: 이 대화의 계획에서 살 만하다고 본 매물이 아니다')
    if plan.ask.goal:
        try:
            left = base.fresh('craft', 'leave_work', replace(plan.ask, item=_listed(no).item), timeout_s=120)
        except ToolError as e:              # 못 남겨도 순서는 보인다. 그 재료의 --with가 다시 풀 뿐이다
            left = e.say
        if left is not True:
            base.log('craft', 'leave_fail', no=no, error=str(left)[:200])
    return steps_text(p)


def _listed(no: str):
    """검색에 적힌 매물. '1310.2'"""
    search, _, at = no.partition('.')
    return market.result(int(search)).listings[int(at) - 1]


def steps_text(p) -> str:
    high = '' if p.cost_high_ex is None else f'(열 번에 한 번은 {money(p.cost_high_ex)} 넘게)'
    head = f"완성 {odds_text(p.done)} · 재료비 평균 {money(p.cost_ex)}{high}" + ('' if p.net_ex is None else f' · 평균 {gain(p.net_ex)}')
    rows = [f"{i}. {mats(s)}: {', '.join(s.gain) or '줄만 지움'} {odds_text(s.chance)}{' (추정)' if s.assumed else ''}" + (f" ← {', '.join(s.lose)}" if s.lose else '') for i, s in enumerate(p.steps, 1)]
    return '\n'.join([head, *rows])


def work(ask: CraftAsk, plan_id: str, filled: str | None) -> None:
    """뒤쪽 프로세스에서 하나를 풀어 저장한다. 같은 id를 이미 풀고 있으면 끝나기를 기다리고 만다"""
    base.host.limit_memory(MEMORY)
    with base.locked(store.path(plan_id)):
        need = None
        if ask.goal and not ask.item:
            with _heavy():                          # 몇 분 걸린다. 그사이 시세가 바뀌면 아래에서 새것으로 다시 센다
                need = _prepared(_goal(ask))
        if store.load(plan_id):
            return
        inputs = _inputs(ask)
        if store.name(ask, inputs) != plan_id:
            raise ToolError('busy', '푸는 사이에 시세나 매물이 바뀌었다. 다시 부르면 새것으로 푼다')
        if ask.scan or need:
            with _heavy():
                got = _scan(ask) if ask.scan else _shop(ask, need)
        else:
            got = _from(ask) if ask.goal else _item(ask)
        store.save(_blank(ask, inputs, plan_id, filled, **got))


def wear_work(plan_id: str, where: str) -> None:
    """뒤쪽 프로세스에서 저장된 답의 길들과 낄 때의 후보를 끼워 재서 where에 따로 둔다. solve의 답은 그대로 남는다"""
    base.host.limit_memory(MEMORY)
    with base.locked(where):
        if os.path.exists(where):
            return
        plan = store.get(plan_id)
        got = _item(plan.ask, lambda ends: wearing.measure([wearing.made(plan.ask.item, *e) for e in ends]))
        pct = {p.steps: p.wear_pct for p in (*got['paths'], *got['guessed'])}      # 그사이 시세가 바뀌어 달라진 길은 못 잰 것으로 둔다
        mine = lambda ps: tuple(replace(p, wear_pct=pct.get(p.steps)) for p in ps)
        base.write(where, base.dto.dump(replace(plan, paths=mine(plan.paths), guessed=mine(plan.guessed), wear=got['wear'])))


def prove(plan: CraftPlan) -> CraftPlan:
    """많이 남을 것부터 그 결과를 거래소에서 찾아 다시 셈한다. 남으면 거기서 멈추고 안 맞으면 다음 것, TRIES개까지(사용자 12-27).
    찾은 결과에는 찾은 값을 쓰고, 나머지 비싸지는 결과는 찾은 값이 예상보다 낮을 때 같은 비율로 낮춘다"""
    if plan.state != '다 풂' or not plan.tries or any(t.seen for t in plan.tries):
        return plan
    now, done = plan.ask.worth.ex, []
    for t in plan.tries[:TRIES]:
        seen, net = value.price(t.made).best, None
        if seen.kind == 'search' and seen.ex is not None and seen.n >= SELLERS:
            rest = t.up_ex - t.chance * (t.ex - now)
            net = t.path.net_ex + t.chance * (seen.ex - t.ex) + rest * (min(1.0, max(0.0, (seen.ex - now) / (t.ex - now))) - 1)
        done.append(replace(t, seen=seen, net_ex=net))
        if net is not None and net >= LEAST:
            break
    return replace(plan, tries=tuple(done))


def worn(plan_id: str, wait_sec: float = 30) -> CraftPlan:
    """저장된 답에 지금 캐릭터가 끼면 얼마나 나은지를 채운다. 아이템을 올리는 답만 잰다"""
    end, plan = time.monotonic() + wait_sec, store.get(plan_id)
    if plan.state != '다 풂' or not plan.ask.item or plan.ask.goal:
        return plan
    weights = _weights(plan.ask.item.category)
    if not weights:
        return plan
    where = base.var('craft', f'{plan_id}.{_hash([weights, *_me()])}.worn')       # 캐릭터가 바뀌면 다시 잰다
    if not os.path.exists(where):
        job = base.spawn('craft', 'wear_work', plan_id, where)
        while not job.done() and time.monotonic() < end:
            time.sleep(0.02)
        if not job.done():
            raise ToolError('busy', f'{wait_sec:g}초 안에 다 못 쟀다. 다시 부르면 이어서 기다린다')
        job.result()
    os.utime(where)
    with open(where, encoding='utf-8') as f:
        return base.dto.load(CraftPlan, f.read())


def _check(ask):
    if ask.scan and (ask.goal or ask.item) or not (ask.scan or ask.goal or ask.item):
        raise ToolError('bad_input', '목표, 아이템, 훑기 가운데 하나로 묻는다(목표와 아이템은 함께 된다)')
    if not ask.budget_ex > 0 or not 0 <= ask.min_chance <= 1:
        raise ToolError('bad_input', f'예산은 0보다 크고 확률의 하한은 0~1이다: {ask.budget_ex}, {ask.min_chance}')


def solve(ask: CraftAsk, wait_sec: float, fill: bool = False) -> CraftPlan:
    """fill이면 모자란 매물을 채운다. 목표로 살 것을 물었으면 살 만한 매물이 아직 있는지 보고, 하나도 없을 때만 새로 찾는다"""
    _check(ask)
    end, shop = time.monotonic() + wait_sec, ask.goal and not ask.item
    plan = _answer(ask, wait_sec, end, _fill(ask) if fill and not ask.goal else None)
    return _stocked(plan, wait_sec, end) if fill and shop else plan


def _stocked(plan, wait_sec, end) -> CraftPlan:
    """살 만한 매물이 아직 있는지 위에서부터 보고, 하나도 없으면 새로 찾는다"""
    seen, tried, said = {}, [], []              # seen = {매물 id: 아직 있나(None은 확인 못 함)}
    offers = lambda: {_listed(p.listing).id: p.listing for p in sorted((*plan.paths, *plan.guessed), key=lambda p: -p.net_ex)} if plan.state == '다 풂' else {}
    have = offers()
    if look := list(have.items())[:LOOKS]:
        seen = {i: x.alive for (i, _), x in zip(look, market.recheck([no for _, no in look]))}      # 한 번에 묻는다
        plan = _answer(plan.ask, wait_sec, end, None)       # 사라진 것과 값이 바뀐 것을 다시 센다
        have = offers()
    while plan.state == '다 풂' and not have and len(tried) < SEEK:
        s = builtins.next((s for s in plan.searches if _same(s.query) not in tried), None)
        if not s:
            break
        tried.append(_same(s.query))
        did, why = market.fill(s.query)
        said.append(f'새로 찾음: {s.label} · {why}' if did else f'새로 못 찾음: {s.label} · {why}')
        if did:
            plan = _answer(plan.ask, wait_sec, end, None)
            have = offers()
    word = {True: '있음', None: '확인 못 함'}
    looked = [f'{have[i]} {word[x]}' for i, x in seen.items() if i in have and x in word]
    gone, moved = sum(x is False for x in seen.values()), sum(x is not False and i not in have for i, x in seen.items()) if plan.state == '다 풂' else 0
    looked += [f'사라진 것 {gone}개 뺌'] if gone else []
    looked += [f'값이 바뀌어 살 만하지 않은 것 {moved}개 뺌'] if moved else []
    looked += ['나머지는 확인 안 함'] if seen and any(i not in seen for i in have) else []
    return replace(plan, filled='\n'.join([*(['아직 있나: ' + ' · '.join(looked)] if looked else []), *said]) or None)


def _answer(ask, wait_sec, end, filled) -> CraftPlan:
    if ask.goal:
        session = base.session()
    for turn in range(2):
        inputs = _inputs(ask)
        plan_id = store.name(ask, inputs)
        have = store.load(plan_id)
        if ask.goal and (have or not store.about(session, ask)):       # 같은 목표를 새로 푸는 동안에는 craft next가 앞의 계획에 잇는다
            store.remember(session, plan_id)
        if have and (not ask.goal or ask.item or _ready(store.need(inputs['rules']))):      # 큰 표가 지워졌으면 다시 만든다. craft next가 쓴다
            return have
        job = base.spawn('craft', 'work', ask, plan_id, filled)
        while not job.done() and time.monotonic() < end:
            time.sleep(0.02)
        if not job.done():
            return _blank(ask, inputs, plan_id, filled, state='더 푸는 중', why=f'{wait_sec:g}초 안에 다 못 풀었다. 다시 부르면 이어서 기다린다')
        try:
            job.result()
            if ask.goal:
                store.remember(session, plan_id)
            return store.get(plan_id)
        except ToolError as e:
            if e.code != 'busy' or turn:
                raise
