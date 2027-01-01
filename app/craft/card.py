"""제작 카드: 옵션 표, 남는 제작, 내가 낄 때 좋은 제작. 장비 칸의 카드는 옵션 표와 확정 강화다(견줄 값이 없어 남는 돈은 셈하지 않는다)."""
import hashlib, json, os, re

from app import base, character, gamedata, ninja
from app.contracts import CardLine, CraftPlan, CraftTry, Item, Slot, SlotCard

from .table import fits

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    _CC = json.load(_f)['card']

QUALITY = _CC['quality']
RUNES = _CC['runes']
LEAST = _CC['least']
KIND = {'fractured': '분열', 'desecrated': '훼손', 'crafted': '제작'}
NUM = r'[+-]?\d+(?:\.\d+)?'
VERSION = _CC['version']


# ---- 글 ----

def money(ex: float) -> str:
    div, x = ninja.prices().ex_per_div, abs(ex)
    return ('-' if ex < 0 else '') + (f'{x / div:.1f} div' if x >= div else f'{x:.0f} ex' if x >= 10 else f'{x:.2g} ex')


def gain(ex: float) -> str:
    return ('+' if ex >= 0 else '') + money(ex)


def odds(p: float) -> str:
    x = p * 100
    return '0%' if x <= 0 else '0.01% 미만' if x < 0.01 else f'{x:.2f}%' if x < 1 else f'{x:.1f}%' if x < 10 else '99% 이상' if 99.5 <= x < 99.995 else f'{x:.0f}%'


def mats(step) -> str:
    return ' + '.join(ko + (f' {n}개' if n > 1 else '') for _, ko, n in step.materials)


def _split(text, value=None):
    """'공격 시 화염 피해 26~45 추가' -> ('공격 시 화염 피해 추가', '26~45'). 수가 여럿이면 옵션의 값인 것을 뗀다. 떼면 말이 끊기는 줄은 그대로 둔다"""
    found = list(re.finditer(rf'{NUM}(?:\s*~\s*{NUM})?\s*%?', text))
    size = lambda m: [abs(float(x)) for x in re.findall(r'\d+(?:\.\d+)?', m[0])]
    same = [m for m in found if value is not None and abs(sum(size(m)) / len(size(m)) - abs(value)) < 0.51]
    m = (same or found or [None])[0]
    if not m or re.match('[가-힣]', text[m.end():]):
        return text.strip(), None
    return re.sub(r'\s+', ' ', text[:m.start()] + ' ' + text[m.end():]).strip(), re.sub(r'\s', '', m[0])


def _line(kind, text):
    return CardLine(kind, text, None, None, None, None)


def options(item: Item) -> list[CardLine]:
    """옵션 한 줄에 한 행. 두 줄로 보이는 옵션의 둘째 줄은 쪽과 등급을 비운다"""
    tiers = {}
    if item.rarity in ('Rare', 'Magic') and item.base:
        try:
            tiers = {o.mod_id: o for o in gamedata.craft_options(item.base)}
        except base.ToolError:          # 옵션표가 없는 베이스는 등급의 수만 비운다
            pass
    out = []
    own = [x for x in item.lines if x.kind in ('explicit', *KIND) or x.kind is None]
    for x in sorted(own, key=lambda x: {'P': 0, 'S': 1}.get(x.side, 2)):
        o = tiers.get(x.mod_id)
        n = sum(1 for t in tiers.values() if (t.side, t.ladder) == (o.side, o.ladder) and t.weight != 0) if o and o.weight != 0 else 0
        for i, text in enumerate(['안 드러낸 훼손'] if x.hidden else x.text.split('\n')):
            name, value = (text, None) if x.hidden else _split(text, x.stats[min(i, len(x.stats) - 1)][1] if x.stats else None)
            out.append(CardLine('mod', name, None if i else x.side, f'T{x.tier}' + (f'/{n}' if n else '') if x.tier and not i else None, value, None if i else KIND.get(x.kind)))
    return out


def won(plan: CraftPlan | None) -> CraftTry | None:
    """거래소에서 확인해도 남는 것. prove는 남는 것을 찾으면 거기서 멈추므로 맨 뒤에만 있다"""
    t = plan.tries[-1] if plan and plan.tries else None
    return t if t and t.net_ex is not None and t.net_ex >= LEAST else None


def found(t: CraftTry) -> str:
    """예상한 결과의 실제 값"""
    if t.seen is None:
        return '아직 안 찾아봄'
    return f'실제 {money(t.seen.ex)}' if t.net_ex is not None else '한도에 걸려 못 찾음' if '한도' in t.seen.why else '비슷한 매물 없음'


def tried(plan) -> list[CardLine]:
    """해 볼 것을 먼저, 예상이 틀린 것을 뒤에"""
    good, out = won(plan), []
    way = lambda t: ' → '.join(map(mats, t.path.steps))
    what = lambda t: f"{odds(t.chance)} {', '.join(t.gain) or '줄만 지움'}"
    if good:
        out += [_line('head', '해 볼 제작'), _line('path', way(good)), _line('row', f'{what(good)} → {money(good.seen.ex)}에 팔기 (비슷한 매물로 확인)'),
                _line('row', f'평균 {gain(good.net_ex)} · 재료비 평균 {money(good.path.cost_ex)} · 손해 볼 확률 {odds(good.path.lose)}(어림)')]
    lost = [t for t in plan.tries if t is not good]
    if lost:
        out.append(_line('head', '예상은 이랬는데 실패' if lost[0].seen else '예상(아직 안 찾아봄)'))
    for t in lost:
        out += [_line('path', way(t)), _line('row', f'{what(t)} → 예상 {money(t.ex)}, {found(t)}')]
    return out


def card(item: Item, plan: CraftPlan | None) -> tuple[CardLine, ...]:
    """옵션 표와 제작 길. 길을 아직 안 풀었으면 옵션 표만"""
    out = options(item)
    if plan is None:
        return tuple(out)
    if plan.state == '더 푸는 중':
        return (*out, _line('head', '제작: 푸는 중'))
    if plan.tries:
        out += tried(plan)
    else:
        out.append(_line('head', plan.why or '해 볼 만한 제작 없음'))
    if plan.wear:
        out.append(_line('head', '내가 낄 때'))
        out += [_line('row', f"{mats(p.steps[0])} · {money(p.cost_ex)} · 잘 풀리면({odds(p.done)}) 지금 낀 것보다 {p.wear_pct:+.1f}%") for p in plan.wear]
    return tuple(out)


# ---- 장비 칸 ----

def _legal(rule, item):
    """확률 없이 되는 규칙 하나를 이 아이템에 쓸 수 있나. 희귀도는 규칙에 적힌 때만 본다"""
    w = rule.when
    return (rule.chance == 'certain' and not rule.steps and fits({k: v for k, v in w.items() if k != 'rarity'}, item.category or '', item.ilvl or 100)
            and item.rarity in w.get('rarity', (item.rarity,)) and not (item.corrupted and 'corrupted' in w.get('no', ())) and not (item.sanctified and 'sanctified' in w.get('no', ())))


def sure(item: Item, weights) -> list[CardLine]:
    """확정 강화: 품질, 홈, 룬, 촉매, 바르기. 무엇이 좋은지는 PoB로 잰 점수(ModWeight)로만 고른다"""
    prices, rules, out = ninja.prices().ex, [r for r in gamedata.craft_rules() if _legal(r, item)], []
    cost = lambda name, n=1: money(prices[name] * n) if name in prices else '값 모름'
    room = QUALITY - (item.quality or 0)
    holes = item.sockets
    catalysts = []
    for r in rules:
        kind = r.id.split(':')[0]
        if r.when.get('reason') == '품질' and room > 0 and len(r.materials) == 1:
            if 'catalyst' in kind:
                stats = set(r.when.get('stats', ()))
                score = sum(w.gain_pct / w.tried * v for x in item.lines if x.side for s, v in x.stats if s in stats and v is not None
                            for w in weights if w.kind == 'mod' and w.tried and w.stat.split('.', 1)[-1] == s)
                if score > 0:
                    catalysts.append((score * room / 100, r))
            else:
                out.append(f"{r.ko} {cost(r.materials[0][0], room)} · 품질 {item.quality or 0} → {QUALITY}%")
        elif r.id == 'artificers' and holes is not None and holes < r.when.get('sockets', {}).get(item.category, 0):
            holes += 1
            out.append(f"{r.ko} {cost('artificers')} · 홈 {item.sockets} → {holes}")
    if catalysts:
        score, r = max(catalysts, key=lambda x: (x[0], x[1].id))
        out.append(f'{r.ko} {cost(r.materials[0][0], room)} · 촉매 품질 {item.quality or 0} → {QUALITY}% · 점수 {score:+.1f}%')
    if holes != 0:
        out += _runes(item, holes, [w for w in weights if w.kind == 'rune'], prices, cost)
    if any(r.id == 'anoint' for r in rules) and not any(x.kind == 'enchant' for x in item.lines):
        good = sorted((w for w in weights if w.kind == 'anoint' and w.gain_pct > 0), key=lambda w: (-w.gain_pct, w.stat))
        out += [f'바르기: {w.text} · 점수 {w.gain_pct:+.1f}%' for w in good[:1]]
    return [_line('row', t) for t in out]


def _runes(item, holes, weights, prices, cost):
    """빈 홈이 없으면 박힌 것 가운데 가장 덜 좋은 것을 빼는 손해까지 센다. 점수가 같으면 싼 것"""
    names = {w.stat: (row.id if (row := gamedata.name(w.stat)) else w.stat) for w in weights}
    score = {w.stat: w.gain_pct for w in weights}
    full = bool(holes) and len(item.runes) >= holes
    lost, blind = 0.0, False
    if full:
        known = [score[r] for r in item.runes if r in score]
        lost, blind = min(known, default=0.0), len(known) < len(item.runes)
    how = '홈 수를 보고 끼우기' if holes is None else '박힌 것과 바꾸기' + ('(박힌 것의 점수는 모름)' if blind else '') if full else '홈을 뚫고 끼우기' if not item.sockets else '빈 홈에 끼우기'
    out, seen = [], set()
    for w in sorted((w for w in weights if w.stat not in item.runes), key=lambda w: (-w.gain_pct, prices.get(names[w.stat], float('inf')), w.stat)):
        if w.gain_pct - lost < 0.05 or w.gain_pct in seen:
            continue
        seen.add(w.gain_pct)
        out.append(f'{w.text} {cost(names[w.stat])} · 점수 {w.gain_pct - lost:+.1f}% · {how}')
    return out[:RUNES]


def _saved():
    try:
        with open(base.var('craft', 'slots.json'), encoding='utf-8') as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    return d['rows'] if d.get('v') == 1 else {}


def slot_card(slot: Slot, item: Item) -> SlotCard:
    at, weights = ninja.prices().at, character.weights('지금', slot, stored=True)
    key = hashlib.sha256(json.dumps([VERSION, base.dto.plain(item), at, base.dto.plain(weights)], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    have = _saved().get(slot)
    if have and have['key'] == key:
        return base.dto.load(SlotCard, json.dumps(have['card']))
    ways = sure(item, weights)
    made = SlotCard(slot, item.name or item.base or '', (*options(item), *([_line('head', '확정 강화')] if ways else []), *ways), at)
    where = base.var('craft', 'slots.json')
    with base.locked(where):
        base.write(where, json.dumps({'v': 1, 'rows': {**_saved(), slot: {'key': key, 'card': base.dto.plain(made)}}}, ensure_ascii=False))
    return made
