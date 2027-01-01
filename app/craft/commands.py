"""poe craft goal, next, item, scan, odds, share"""
import json, os, re, sys
from dataclasses import replace

from app import base, character, gamedata, market, ninja, setting, value
from app.base import ToolError
from app.base.cmd import Cmd
from app.contracts import SLOT_KO, CardLine, CraftAsk, CraftPlan, Item, OptionOdds, SlotCard

from .ask import budget_ex, item_ask
from .card import gain, mats, money, odds as odds_text, options, slot_card, tried
from .diagnose import diagnose
from .odds import odds
from . import plan as planning
from .plan import find_query, note, solve, steps_text, worn

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    LEVEL = json.load(_f)['commands']['level_words']
SIDE = {'접두': 'P', '접미': 'S'}


# ---- 인자를 물음으로 ----

def _div(x):
    return x * ninja.prices().ex_per_div


def _item(source: str) -> tuple[Item, str | None]:
    """-(복사한 글), 칸 이름, 매물 번호 -> (아이템, 칸)"""
    if source == '-':
        return gamedata.read_clip(base.stdin()), None
    if m := re.fullmatch(r'(\d+)\.(\d+)', source):
        rows = market.result(int(m[1])).listings
        if not 1 <= int(m[2]) <= len(rows):
            raise ToolError('not_found', f'검색 {m[1]}에는 매물이 {len(rows)}개다: {source}')
        return rows[int(m[2]) - 1].item, None
    slot = next((s for s, ko in SLOT_KO.items() if source in (s, ko)), None)
    if not slot:
        raise ToolError('bad_input', f'{source}: 복사한 글이면 -, 매물이면 1329.4, 끼고 있는 것이면 칸 이름을 적는다({", ".join(SLOT_KO.values())})')
    item = character.worn('지금', slot)
    if not item:
        raise ToolError('not_found', f'{SLOT_KO[slot]} 칸이 비어 있다')
    return item, slot


def _worth(item):
    """판정과 같은 값. 못 구하면 모르는 채로 푼다"""
    try:
        return value.price(item).best
    except ToolError:
        return None


def _shown(plan: CraftPlan, a) -> CraftPlan:
    """글로 볼 때만 줄인다. --json은 푼 것 전부"""
    return plan if a.json else replace(plan, paths=plan.paths[:a.n], guessed=plan.guessed[:a.n], possible=plan.possible[:a.n])


# ---- 명령 ----

def _limits(p, wait, n):
    p.add_argument('--budget', type=float, help='재료비 상한(div)')
    p.add_argument('--min-p', type=float, default=0.0, help='완성 확률이 이보다 낮은 길은 뺀다(0~1)')
    p.add_argument('--wait', type=float, default=wait, help=f'기다릴 초(기본 {wait}). 넘으면 뒤에서 마저 풀고, 다시 부르면 이어서 기다린다')
    p.add_argument('--n', type=int, default=n, help='글로 보일 길의 수')


def _goal_args(p):
    p.add_argument('name', help='목표 이름(poe setting show goals)')
    p.add_argument('--setting', default='내빌드', help='목표가 든 유저세팅')
    p.add_argument('--with', dest='start', help='이 아이템에서 시작한다: 매물 번호 1329.4나 -(복사한 글)')
    p.add_argument('--saved', action='store_true', help='새로 풀지 않고 마지막으로 푼 것을 바로 보인다')
    p.add_argument('--no-fill', action='store_true', help='살 만한 매물이 아직 있는지 확인하지 않고, 하나도 없어도 새로 찾지 않는다')
    _limits(p, 20, 5)


def _goal(a):
    goals = setting.get(a.setting).goals
    if a.name not in goals:
        raise ToolError('not_found', f'그런 목표가 없다: {a.name}. 있는 것: {", ".join(goals) or "없음"}')
    item = _item(a.start)[0] if a.start else None
    if a.saved:
        return _shown(planning.saved(a.name, a.setting, item), a)
    ask = CraftAsk(goal=a.name, setting=a.setting, item=item, scan=None, worth=None, budget_ex=_div(goals[a.name].worth_div if a.budget is None else a.budget), min_chance=a.min_p)
    return _shown(solve(ask, a.wait, fill=not a.no_fill and not item), a)


def _next_args(p):
    p.add_argument('no', type=int, help='검색 번호 1329')
    p.add_argument('--n', type=int, default=10, help='글로 보일 매물 수')


def _next(a):
    return _shown(planning.next(a.no, base.session()), a)


def _item_args(p):
    p.add_argument('source', help='-(복사한 글), 칸 이름(장갑), 매물 번호(1329.4)')
    p.add_argument('--fill', action='store_true', help='값 모델의 근거가 모자라면 매물을 검색해 채운다')
    p.add_argument('--card', action='store_true', help='진단만 바로 보인다: 줄마다의 옵션 레벨, 절사가 지울 줄, 지금 되는 제작. 칸이면 확정 강화까지')
    _limits(p, 20, 3)


def _raise(a):
    item, slot = _item(a.source)
    if a.card and not slot:
        return diagnose(item)
    if a.card:
        made = slot_card(slot, item)        # 앞의 옵션 표 자리에 진단을 넣고, 뒤의 확정 강화는 그대로 둔다
        return replace(made, lines=(*diagnose(item, named=False), *made.lines[len(options(item)):]))
    ask = item_ask(item, _worth(item))
    plan = solve(replace(ask, budget_ex=ask.budget_ex if a.budget is None else _div(a.budget), min_chance=a.min_p), a.wait, fill=a.fill)
    if plan.state == '다 풂':
        try:
            plan = worn(plan.id, a.wait)
        except ToolError as e:      # 팔 때의 길은 그대로 보인다
            print(f'내가 낄 때는 못 쟀다: {e.say}', file=sys.stderr)
    plan = planning.prove(plan)
    return _shown(plan, a)


def _scan_args(p):
    p.add_argument('--base', help='베이스 "거대한 미트"')
    p.add_argument('--cat', help='부위 accessory.ring')
    p.add_argument('--ilvl', help='79나 79~82')
    p.add_argument('--max', type=float, help='살 값의 상한(div)')
    p.add_argument('--no-fill', action='store_true', help='창고에 매물이 모자라도 검색하지 않는다')
    _limits(p, 120, 10)


def _scan(a):
    if not (a.base or a.cat):
        raise ToolError('bad_input', '--base나 --cat을 적는다')
    m = re.fullmatch(r'(\d+)(~(\d+)?)?', a.ilvl or '0~')
    if not m:
        raise ToolError('bad_input', f'--ilvl은 79나 79~82처럼 적는다: {a.ilvl}')
    q = find_query(base=a.base, category=None if a.base else a.cat, ilvl=(int(m[1]) or None, int(m[3]) if m[3] else None), price_ex=(None, None if a.max is None else _div(a.max)), count=a.n)
    return solve(CraftAsk(goal=None, setting='내빌드', item=None, scan=q, worth=None, budget_ex=budget_ex() if a.budget is None else _div(a.budget), min_chance=a.min_p), a.wait, fill=not a.no_fill)


def _odds_args(p):
    p.add_argument('base', nargs='+', help='베이스 거대한 미트')
    p.add_argument('--ilvl', type=int, default=81)
    p.add_argument('--have', default='', help='이미 붙은 옵션 "생명100, 화저30"')
    p.add_argument('--min', default='일반', help=f'옵션의 최소 레벨. 수나 {", ".join(LEVEL)}')
    p.add_argument('--side', choices=list(SIDE))
    p.add_argument('--draws', type=int, default=1, help='이만큼 보여 줄 때 그 가운데 있을 확률(1~3)')
    p.add_argument('--tiers', action='store_true', help='등급마다 나눠서')


def _odds(a):
    if a.min not in LEVEL and not a.min.isdigit():
        raise ToolError('bad_input', f'--min은 수나 {", ".join(LEVEL)}이다: {a.min}')
    got = odds(' '.join(a.base), a.ilvl, [x.strip() for x in a.have.split(',') if x.strip()], LEVEL[a.min] if a.min in LEVEL else int(a.min), SIDE.get(a.side), a.draws)
    if a.tiers:
        return got
    whole = {}
    for ko, _, p in got.rows:
        whole[ko] = whole.get(ko, 0.0) + p
    return replace(got, rows=tuple((ko, None, p) for ko, p in whole.items()))


def _share_args(p):
    p.add_argument('no', help='craft next나 craft scan이 보인 매물 번호 1329.4')
    p.add_argument('--title', default='제작 재료')


def _share(a):
    ok, said = market.share((a.no,), a.title, {a.no: note(a.no, base.session())})
    return '채팅에 띄웠다' if ok else '채팅에 못 띄웠다. 아래를 답에 붙인다\n\n' + said


# ---- 글 ----

def _path(p, from_goal, tag=''):
    head = ' · '.join(filter(None, [p.listing, p.start + tag, f'산 값 {money(p.buy_ex)}' if p.buy_ex else None]))
    if from_goal:
        return head + '\n   ' + steps_text(p).replace('\n', '\n   ')
    _, *steps = steps_text(p).split('\n')
    net = '남는 돈 모름' if p.net_ex is None else f'평균 {gain(p.net_ex)}' + ('' if p.enough else '(근거 부족)') + f' · 손해 볼 확률 {odds_text(p.lose)} · 망하면 {gain(p.worst_ex)}'
    wear = '' if p.wear_pct is None else f' · 끼면 지금 낀 것보다 {p.wear_pct:+.1f}%'
    return '\n   '.join([head, f'{net} · 재료비 평균 {money(p.cost_ex)}{wear}', *steps])


def _tree(p) -> str:
    """갈래 그림을 글로. 칸마다 이때의 줄, 바를 것, 그다음에 어디로 가나"""
    out = []
    for i, b in enumerate(p.branches, 1):
        out.append(f"({i}) {' · '.join(b.have) or '목표의 줄이 없음'}{' (추정)' if b.assumed else ''}\n    {mats(b)} · 여기서 평균 {money(b.cost_ex)}")
        for w in b.ways:
            moved = ' '.join([*(f'+{t}' for t in w.gain), *(f'−{t}' for t in w.lose)])
            out.append(f"    {odds_text(w.chance)} → {w.end or f'({w.next + 1})'}" + (f' {moved}' if moved else ''))
    return '\n'.join(out)


def _chance(c) -> str:
    after = '' if c.done_after is None else f'\n   성공하면: 완성 {odds_text(c.done_after)} · 더 드는 재료비 평균 {money(c.left_ex)}'
    before = [f"{i}. {mats(s)}: {', '.join(s.gain) or '줄만 지움'} {odds_text(s.chance)}{' (추정)' if s.assumed else ''}" for i, s in enumerate(c.before, 1)]
    return '\n   '.join([' · '.join(filter(None, [c.listing, c.start])), *before, f'거는 것: {mats(c)} {money(c.cost_ex)}', c.luck, '나올 수 있는 것: ' + ', '.join(c.candidates)]) + after


def _plan(x: CraftPlan) -> str:
    out = [f'제작 {x.id} · {x.state} · {x.at[5:16]}']
    if x.ask.goal and not x.ask.item:
        must, pairs = planning.required(x)
        out += [f'\n[처음부터 붙어 있어야 하는 줄] {" · ".join(must) or "없음"}'] if must or pairs else []
        out += [f'[둘 다 없으면 안 되는 것] {" · ".join(" + ".join(p) for p in pairs)}'] if pairs else []
        out += [''] if (must or pairs) and (x.filled or x.why) else []
    out += [t for t in (x.filled, x.why) if t]
    out += ['', *map(_line, tried(x))] if x.tries else []
    for title, rows in (('남는 길(값은 모두 어림)' if x.tries else '남는 길', x.paths), ('추정: 확률의 출처가 없는 단계가 든 길', x.guessed), ('내가 낄 때 좋은 길', x.wear)):
        if rows:
            out += [f'\n[{title}]', *(f'{i}. {_path(p, x.ask.goal is not None)}' for i, p in enumerate(rows, 1))]
    if x.ask.goal and x.ask.item:           # 아이템 하나를 물었을 때만 그린다. 매물 여럿이면 --with로 다시 묻는다
        out += [f'\n[갈래{tag}] 자주 지나는 곳만. 되풀이하는 것은 접었다\n{_tree(p)}' for rows, tag in ((x.paths, ''), (x.guessed, ': 추정')) for p in rows if p.branches]
    if x.possible:
        out += ['\n[가능한 길: 확률이 공개되지 않은 제작에 건다. 남는 돈을 셈하지 않는다]', *(f'{i}. {_chance(c)}' for i, c in enumerate(x.possible, 1))]
    if x.searches:
        out.append('\n[살 것의 검색] 돌린 뒤 poe craft next <검색 번호>')
    for i, s in enumerate(x.searches, 1):
        out.append(f'{i}. {s.label}' + ('' if s.expect is None else f' · 예상 {s.expect}건') + f'\n   {s.command}\n   {s.url}')
    if x.finished:
        out.append(f'\n[완성품을 바로 사는 검색]\n   {x.finished.command}\n   {x.finished.url}')
    if x.unknown:
        out.append(f'\n셈에 없는 것: {" · ".join(x.unknown)}')
    return '\n'.join(out)


def _odds_say(x: OptionOdds) -> str:
    if x.weight_total is None:
        return f'{x.base}: 옵션의 비중을 모르는 베이스다'
    rows = [f'{odds_text(p):>8}  {ko}' + ('' if tier is None else f' · {tier}등급') for ko, tier, p in x.rows]
    return '\n'.join([f'{x.base} · 아이템 레벨 {x.ilvl} · 비중 합 {x.weight_total:,.0f}', *rows, '비중은 Craft of Exile의 추정값이다. 훼손으로만 붙는 옵션은 빠져 있다'])


def _line(c: CardLine) -> str:
    side = {'P': '접두', 'S': '접미', None: None}[c.side]
    return ('' if c.kind == 'head' else '  ') + ' '.join(t for t in (side, c.text, c.tier, c.value, c.tag) if t)


def text(x) -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, SlotCard):
        return '\n'.join([f'{SLOT_KO.get(x.slot, x.slot)} · {x.title} · 재료 시세 {x.prices_at[5:16]}', *map(_line, x.lines)])
    if isinstance(x, list):
        return '\n'.join(map(_line, x))
    return _odds_say(x) if isinstance(x, OptionOdds) else _plan(x)


COMMANDS = {
    'craft goal': Cmd(_goal_args, _goal, text),
    'craft next': Cmd(_next_args, _next, text),
    'craft item': Cmd(_item_args, _raise, text),
    'craft scan': Cmd(_scan_args, _scan, text),
    'craft odds': Cmd(_odds_args, _odds, text),
    'craft share': Cmd(_share_args, _share, text),
}
