"""캐릭터 파일끼리 재서 견준다. 모든 열을 한 엔진과 MeasureSetup 하나로 잰다. 기준 대비 %와 끼울지는 여기서만 셈한다."""
import concurrent.futures, dataclasses, math, re
from typing import Any

from app import base as _base, engine, gamedata
from app import setting as settings
from app.base import ToolError
from app.contracts import Affinity, AffinityStep, CharacterSummary, CompareColumn, CompareTable, GearStat, ModRow, ModSource, ModTable, ModText, Money, Numbers, NumbersTable

from . import files, pobfile
from .change import slot_ko
from .short import ELE, fill, lacks

CHARM = re.compile(r'(?:Has )?\+?(\d+) Charm Slots?\b')


# ---- 무엇이 바뀌었나 ----

def _chain(f, stop=None):
    """이 파일과 그 바탕들, 새것부터. stop의 이름이나 그 뒤 바뀐 바탕 앞에서 멈춘다"""
    out = []
    while f and f.name != stop and f.name not in (x.name for x in out):
        out.append(f)
        up = files.get(f.parent) if files.exists(f.parent) else None
        f = up if up and up.made_at == f.parent_at else None
    return out


def _origin(chain):
    """오며 바꾼 장비 {PoB의 칸들: Change}. 앞에서 바꾼 칸을 뒤에서 또 바꿨으면 뒤의 것만"""
    out = {}
    for c in (c for f in chain for c in reversed(f.changes) if c.kind == 'item'):
        out.setdefault(pobfile.pob_slots(c.slot), c)
    return out


def item_name(raw, got=None):
    if not raw:
        return '비어 있음'
    if not got:
        try:
            got = gamedata.read_pob(raw)
        except ToolError:
            return raw.split('\n')[1]
    kind = got.base or got.base_en or ''
    return f'{got.name}({kind})' if got.name and kind else got.name or kind


def gem_text(g):
    n, lv, q, on = g
    return f"{n} {lv}" + (f'/{q}%' if q not in ('0', 'nil') else '') + ('' if on else ' 꺼짐')


def node_ko(n):
    try:
        x = gamedata.node(n)
        return x.ko or x.en
    except ToolError:
        return str(n)


def _gear_changes(a, b, origin):
    ga, gb = pobfile.gear(a.xml), pobfile.gear(b.xml)
    out = {}
    for s in dict.fromkeys([*ga, *gb]):
        if pobfile.same_item(ga.get(s), gb.get(s)) or not (ours := pobfile.our_slot(s)):
            continue
        got = next((c.got for k, c in origin.items() if s in k), None)
        old, new = item_name(ga.get(s)), item_name(gb.get(s), got if gb.get(s) else None)
        out[s] = f'{slot_ko(ours)}: {old} → {new}' if old != new else f'{slot_ko(ours)}: {old} 옵션이 다름({_lines(ga[s], gb[s])})'
    return out


def _lines(a, b):
    a, b = pobfile.lines(a), pobfile.lines(b)
    return ' / '.join([f'-{x}' for x in a if x not in b] + [f'+{x}' for x in b if x not in a])


def _numbered(groups):
    """같은 스킬이 둘이면 차례로 갈라 둔다"""
    seen, out = {}, {}
    for n, g in groups:
        seen[n] = seen.get(n, 0) + 1
        out[n, seen[n]] = g
    return out


def _gem_changes(a, b):
    ga, gb, out = _numbered(pobfile.gems(a.xml)), _numbered(pobfile.gems(b.xml)), []
    for k in dict.fromkeys([*ga, *gb]):
        x, y = ga.get(k, ()), gb.get(k, ())
        if x != y:
            out.append(f'젬 {k[0]}: ' + ' / '.join([f'-{gem_text(v)}' for v in x if v not in y] + [f'+{gem_text(v)}' for v in y if v not in x]))
    return out


def _node_changes(a, b):
    (na, aa), (nb, ab) = pobfile.nodes(a.xml), pobfile.nodes(b.xml)
    out = []
    for word, ids, side in (('찍음', nb.keys() - na.keys(), nb), ('뺌', na.keys() - nb.keys(), na), ('세트 바꿈', {n for n in na.keys() & nb.keys() if na[n] != nb[n]}, nb)):
        by = {}
        for n in sorted(ids):
            by.setdefault(side[n], []).append(node_ko(n))
        out += [f"노드 {word} {len(v)}개{f'(세트 {s})' if s else ''}: {', '.join(v)}" for s, v in sorted(by.items())]
    again = [n for n in ab if n in na and aa.get(n) != ab[n]]
    return out + ([f'능력치 노드 다시 고름 {len(again)}개'] if again else [])


def changes(a, b):
    """파일 a에서 b로 가며 바뀐 것"""
    if a.xml == b.xml:
        return ()
    out = [*_gear_changes(a, b, _origin(_chain(b))).values(), *_gem_changes(a, b), *_node_changes(a, b)]
    if a.level != b.level:
        out.append(f'레벨: {a.level} → {b.level}')
    return tuple(out)


def _stale(f):
    """바탕이 그 뒤로 바뀌었나. 새로 받았어도 든 것이 같으면 옛것이 아니다"""
    if not f.parent:
        return None
    if not files.exists(f.parent):
        return f"바탕이던 '{f.parent}'이 지워졌다"
    p = files.get(f.parent)
    if p.made_at == f.parent_at:
        return None
    mine = {s for c in f.changes if c.kind == 'item' for s in pobfile.pob_slots(c.slot)}
    kinds = {c.kind for c in f.changes}
    moved = [s for s in _gear_changes(p, f, {}) if s not in mine and not ('anoint' in kinds and s == 'Amulet')]
    if moved or p.level != f.level or 'gem' not in kinds and not mine and _gem_changes(p, f) or f.made_by != 'tree' and 'node' not in kinds and _node_changes(p, f):
        return f"바탕이 옛것({(f.parent_at or '')[5:16].replace('T', ' ')}). 새로 받은 '{f.parent}'에 다시 하려면 poe redo \"{f.name}\""
    return None


# ---- 값과 재료 ----

def _money(origin):
    """매물에서 온 파츠의 값의 합 -> (Money | None, 값을 모르는 칸)"""
    bought = [c for c in origin.values() if c.source.kind == 'listing']
    unknown = [slot_ko(c.slot) for c in bought if not c.paid or c.paid.ex is None]
    total = None if unknown or not bought else round(sum(c.paid.ex for c in bought), 2)
    return None if total is None else Money(total, "exalted", total), unknown


def _materials(chain):
    buy = {}
    for n, k in (x for f in chain for x in f.buy):
        buy[n] = buy.get(n, 0) + k
    if not buy:
        return None
    try:
        from app import ninja
        ex = ninja.prices().ex
    except ToolError:
        ex = {}
    ko = lambda n: (row.ko if (row := gamedata.name(n)) else n)
    known = [ex[n] * k for n, k in buy.items() if ex.get(n) is not None]
    miss = [ko(n) for n in buy if ex.get(n) is None]
    return '옮기는 재료 ' + ', '.join(f'{ko(n)} {k}개' for n, k in buy.items()) + (f': 약 {sum(known):,.0f} ex 별도' if known else '') + (f" · 값 모름: {', '.join(miss)}" if miss else '')


# ---- 견주기 ----

def diff(now, was, key):
    """기준 대비 %. 못 재거나 기준이 0이거나 조건이 다르면 None"""
    a, b = now.values.get(key), was.values.get(key)
    return round((a / b - 1) * 100, 1) if now.cond == was.cond and a is not None and b else None


def _wear(score, base, col, pct, belts):
    """끼울지 -> (판정, 더한 %, 못 가린 까닭)"""
    if not score.wear or col.err:
        return None, None, None
    if score.belt_charms and belts[0] != belts[1] and (n := sum(int(m[1]) for x in pobfile.lines(belts[1]) if (m := CHARM.match(x)))) < score.belt_charms:
        return 'few_charms', None, f'허리띠의 호신부 칸이 {n}개라 견주지 않는다'
    if any(pct.get(k) is None for k in score.wear):
        return None, None, '끼울지의 기준이 되는 값을 못 쟀다'
    total = round(sum(pct[k] for k in score.wear), 1)
    cap = float(_base.config().build['res_cap'])
    broken = [f"{ko} {col.values['res.' + k]:g}%" for k, ko in ELE.items() if base.values.get('res.' + k, 0) >= cap > col.values.get('res.' + k, cap)]
    if score.keep_res and broken:
        return 'broken_res', total, f'저항이 {cap:g}% 아래로 깨짐: ' + ', '.join(broken)
    return 'wear' if total >= score.wear_min_pct else 'loss' if total <= -score.wear_min_pct else 'same', total, None


def _column(f, now, full, b, was, score):
    chain = _chain(f, b.name)
    origin = _origin(chain)
    price, unknown = _money(origin)
    keys = [k for k in dict.fromkeys([*score.rows, *score.wear, *was.values, *now.values]) if not k.endswith('.need') and not k.startswith('hands.')]
    pct = {k: None if now.err else diff(now, was, k) for k in keys}
    belts = [pobfile.gear(x.xml).get('Belt', '') for x in (b, f)]
    wear, total, why = _wear(score, was, now, pct, belts)
    fresh = [u for u in now.unread if u not in was.unread]
    notes = [f'못 쟀다: {now.err}'] if now.err else [why] if why else []
    notes += lacks(now, full) if f.xml != b.xml and not now.err else []
    notes += [f"{slot_ko(c.slot)} 착용 레벨 {c.got.need_level}(지금 {f.level})" for c in origin.values() if c.got and (c.got.need_level or 0) > f.level]
    notes += sorted(dict.fromkeys(x for g in chain for x in g.carried), key=lambda x: not x.startswith('잃는 것'))
    notes += [x for x in (_materials(chain), _stale(f)) if x]
    notes += [f"값을 안 적은 매물: {', '.join(unknown)}"] if unknown else []
    notes += ['PoB가 못 읽은 줄(값에 안 들어감. 0이라는 뜻이 아니다): ' + ' / '.join(fresh[:6]) + (f' 외 {len(fresh) - 6}줄(--json의 unread)' if len(fresh) > 6 else '')] if fresh else []
    return CompareColumn(character=f.name, price=price, now=now, diff_pct=pct, filled=full, wear=wear, wear_pct=total, notes=tuple(notes))


def _rows(setup, score):
    label = {r.key: r.label for r in setup.rules.results}
    return tuple((k, label.get(k, k)) for k in score.rows)


def _korean(m):
    """내역의 글을 한국어로. 장비 옵션 줄은 옵션 이름표로 옮기고, 못 옮긴 것은 영어 그대로 둔다"""
    if not m.detail:
        return m
    ko = korean_lines([r.line for r in m.detail])
    return dataclasses.replace(m, detail=tuple(dataclasses.replace(r, line='PoB 안에서 셈한 몫' if re.match(r'\S+ = \w+\|', r.line) else ko.get(r.line, r.line), source=_source(r.source)) for r in m.detail))


def korean_lines(lines):
    """{영어 옵션 줄: 한국어}. 줄을 시험용 주얼 하나에 모아 gamedata가 읽게 한다"""
    lines = list(dict.fromkeys(x for x in lines if x and x.isascii()))
    if not lines:
        return {}
    try:
        item = gamedata.read_pob('\n'.join(['Rarity: RARE', 'Lines', _base.config().build['default_jewel'], 'Implicits: 0', *lines]))
    except ToolError:
        return {}
    return {x.en: x.text for x in item.lines if x.en and x.text}


ENEMY_RES = {'own': '적이 원래 가진 저항', 'cut': '깎은 합', 'scale': '적 저항의 증감', 'set': '정해진 저항으로 바뀜', 'limit': '저항의 상한이나 하한', 'lowest': '가장 낮은 원소 저항으로 침'}


def _source(s):
    kind, _, what = s.partition(':')
    if kind == 'node':
        return '노드 ' + node_ko(int(what) if what.isdigit() else what)
    if kind == 'item':
        ours = pobfile.our_slot(what)
        return slot_ko(ours) if ours else what
    if kind == 'enemy':
        return ENEMY_RES[what]
    if kind == 'gem':
        return f'젬 {what}'
    return f'주얼 {what}' if kind == 'jewel' else re.sub(r'\^x[0-9A-Fa-f]{6}|\^\d', '', what) if kind == 'other' else s


def compare(names: list[str], base: str = '지금', setting: str | None = None, put: dict[str, Any] | None = None, detail: bool = False) -> CompareTable:
    b, cols = files.get(base), [files.get(n) for n in names]
    use = setting or b.setting
    setup, score = settings.resolve(use, put), settings.get(use, put).score
    every = [b, *cols]
    got = engine.measure(every, setup, detail=detail)
    if got[0].err:
        raise ToolError('engine', f"'{b.name}'을 못 쟀다: {got[0].err}")
    fulls = fill(every, got, setup)
    got = [_korean(m) for m in got] if detail else got
    for f in every:
        files.used(f.name)
    return CompareTable(base=got[0], base_notes=tuple(lacks(got[0], fulls[0])), setup=setup, rows=_rows(setup, score),
                        columns=tuple(_column(f, m, full, b, got[0], score) for f, m, full in zip(cols, got[1:], fulls[1:])),
                        changes={f.name: changes(b, f) for f in cols})


# ---- 수치와 출처 ----

def _use(f, skill, want):
    """그 스킬을 쓰는 무기 세트. 장면이 정한 세트에서 안 쓰면 쓰는 세트. 안 쓰면 None"""
    on = [i for x in engine.sheet(f).skills if x.name == skill for i, y in enumerate(x.weapon_sets[:2], 1) if y]
    return want if want in on else min(on, default=None)


def numbers(people: list[tuple[str, str]], skill: str, show: tuple[str, ...] = (), open: str | None = None, scene: str | None = None, setting: str | None = None, put: dict[str, Any] | None = None) -> NumbersTable:
    """people = [(캐릭터 파일, 보일 이름)]. 모두 첫 캐릭터의 유저세팅으로 잰다. 그 스킬의 첫 장면을 쓰고, 없으면 잡몹 장면의 스킬만 바꾼다"""
    fs = [files.get(n) for n, _ in people]
    setup = settings.resolve(setting or fs[0].setting, put)
    every = [s for s in setup.rules.scenes if not s.trigger]
    at = next((s for s in every if s.skill == skill and scene in (None, s.name)), None)
    if scene and not at:
        raise ToolError('bad_input', f"{skill}의 장면이 아니다: {scene}. 있는 것: {', '.join(f'{s.name}({s.about})' for s in every if s.skill == skill) or '없음'}")
    if not at:
        at = next((s for s in every if s.against == 'mob'), None) or every[0]
        at = dataclasses.replace(at, name='numbers', skill=skill, part={}, lines=(), about=f'{at.about}에서 스킬만 {skill}로 바꿈')
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        sets = list(pool.map(lambda f: _use(f, skill, at.weapon_set), fs))
    got = {}
    for w in {x for x in sets if x}:
        some = [f for f, x in zip(fs, sets) if x == w]
        once = dataclasses.replace(setup, rules=dataclasses.replace(setup.rules, scenes=(dataclasses.replace(at, weapon_set=w),), results=()))
        got.update({m.character: m for m in engine.numbers(some, once, at.name)})
    lines = [t for m in got.values() for r in m.rows for t in (r.line, r.part)] + [x.line for m in got.values() for x in m.affinities]
    ko = {**korean_lines(lines), 'corrupted': '타락으로 바뀐 레벨'}
    say = lambda t: t and ('' if re.match(r'\S+ = \w+\|', t) else ko.get(t, t))
    out = []
    for f, (_, title) in zip(fs, people):
        m = got.get(f.name) or Numbers(f.name, title, None, (), {}, (), (), (), f'{skill}을 안 쓴다')
        rows = tuple(dataclasses.replace(r, source=_source(r.source), line=say(r.line), part=say(r.part), grown=tuple((_source(s), v) for s, v in r.grown)) for r in m.rows if r.on or not r.source.startswith('other:'))      # 꺼진 채인 PoB 공통 규칙은 누구에게나 같아 뺀다
        seen = tuple(dataclasses.replace(x, line=ko.get(x.line, x.line)) for x in m.affinities)
        out.append(dataclasses.replace(m, title=title, rows=rows, affinities=seen, notes=_miscounted(f, m) + tuple(f'{g}: 합이 안 맞는다. 줄의 합 {a:.4g}, PoB가 더한 값 {b:.4g}' for g, a, b in _unequal(m))))
        files.used(f.name)
    return NumbersTable(skill=skill, about=at.about, setup=setup.label, people=tuple(out), show=show, open=open)


def total(rows, group):
    """켜진 줄의 합. 증폭은 곱한다. 참거짓 옵션은 하나라도 켜지면 1"""
    vs = [r.value for r in rows if r.group == group and r.on]
    if group.endswith('More'):
        n = 1.0
        for v in vs:
            n *= 1 + v / 100
        return (n - 1) * 100
    return float(any(vs)) if group.endswith('Ignore') else sum(vs)


def _miscounted(f, m):
    """친화의 장비를 PoB와 닌자가 다르게 세면 켜진 줄이 게임과 다를 수 있다"""
    said = next((x.removeprefix(files.COUNTED) for x in f.carried if x.startswith(files.COUNTED)), None)
    them = dict(x.rsplit(' ', 1) for x in said.split(', ')) if said else {}
    return tuple(f'친화의 {tag} 장비: PoB는 {n}개, 닌자는 {them.get(tag, 0)}개로 셌다' for tag, n in {x.tag: x.items for x in m.affinities}.items() if said and int(them.get(tag, 0)) != n)


def _unequal(m):
    return [(g, a, b) for g, b in m.totals.items() if abs((a := total(m.rows, g)) - b) > max(0.05, abs(b) * 0.005)]


def summary(name: str = '지금') -> CharacterSummary:
    f = files.get(name)
    setup, score = settings.resolve(f.setting), settings.get(f.setting).score
    now = engine.measure([f], setup)[0]
    gear = {s: gamedata.read_pob(raw) for p, raw in pobfile.gear(f.xml).items() if (s := pobfile.our_slot(p))}
    return CharacterSummary(character=f.name, level=f.level, char_class=f.char_class, taken_at=f.made_at, gear=gear, rows=_rows(setup, score), now=now,
                            warnings=tuple([f'못 쟀다: {now.err}'] if now.err else lacks(now, fill([f], [now], setup)[0])), label=setup.label, setting=f.setting)



# ---- 옵션을 모두 모아 합치기(mods) ----

SUPPORTED = 'while a Supported Skill is active'      # 이 말로 끝나는 젬 줄은 캐릭터 전체에 듣는다
MORE = re.compile(r'\{0\}% (?:more|less)\b')
SETS = {0: '캐릭터 전체', 1: '무기 세트 1', 2: '무기 세트 2', 3: '무기 세트 3'}
HAND = {'Weapon 1': 1, 'Weapon 2': 1, 'Weapon 1 Swap': 2, 'Weapon 2 Swap': 2}
PICKED = {'str': 'Strength', 'dex': 'Dexterity', 'int': 'Intelligence'}


def together(m, kind, home, side):
    """무엇끼리 합치나(사용자 12-28). 열쇠가 같은 줄이 한 줄이 된다 -> ((어디에 듣나의 차례, 이름), 문구, 같아야 하는 수들), 앞에서 더하는 빈칸의 수
    m = ModText, home = 그 장비나 스킬의 (차례, 이름), side = 무기 세트(0 = 공용)"""
    adds = 2 if '{0} to {1}' in m.en and 'damage' in m.en.lower() else 1      # 피해 범위만 앞뒤를 따로 더한다. 나머지는 둘째 빈칸부터 같아야 합친다
    if kind == 'enemy':
        return ENEMY_RES[what]
    if kind == 'gem':
        where = (4, 0, '스킬이 켜져 있는 동안 캐릭터 전체') if m.line.endswith(SUPPORTED) else (6, *home)
    elif m.local or m.local is None and m.stats:      # 장비 한정이거나 못 가른 줄은 그 장비에만
        where = (5, *home)
    else:
        where = (side, 0, SETS[side])
    return (where, m.en.lower(), m.values[adds:]), adds


def _places(xml):
    """입은 장비와 쓰는 홈의 주얼 [(칸 이름, 종류, 이름, 무기 세트, 옵션들, PoB의 칸)], 노드 {번호: (무기 세트, 준 것 | None)}, 알릴 것"""
    alloc, _ = pobfile.nodes(xml)
    nodes, left, out, notes = {n: (s, None) for n, s in alloc.items()}, dict(pobfile.gear(xml)), {}, []
    while ready := [s for s in left if not s.startswith('Jewel ') or int(s[6:]) in nodes]:      # 바르기나 주얼이 연 홈의 주얼도 센다
        for s in ready:
            raw = left.pop(s)
            side = nodes[int(s[6:])][0] if s.startswith('Jewel ') else HAND.get(s, 0)
            ours = pobfile.our_slot(s)
            place, name, mods = slot_ko(ours) if ours else s, item_name(raw), gamedata.pob_mods(raw)
            out[s] = (place, 'jewel' if 'Jewel' in s else 'gear', name, side, mods, s)
            for m in mods:
                if m.line.startswith('Allocates ') and not gamedata.granted(m.line):
                    notes.append(f'어느 노드인지 못 찾음: {place}의 "{m.line}"')
                for n in gamedata.granted(m.line):
                    nodes.setdefault(n, (side, f'{place} {name}이 줌'))
    notes += [f'안 찍은 홈의 주얼이라 뺌: {slot_ko(pobfile.our_slot(s))} {item_name(raw)}' for s, raw in left.items()]
    return [out[s] for s in pobfile.gear(xml) if s in out], nodes, notes


def _gem_rows(xml, notes):
    """[(ModText, ModSource, (차례, 스킬 이름))]"""
    groups, num = pobfile.sockets(xml), lambda v: int(v) if (v or '').lstrip('-').isdigit() else 0
    ask = [{'gem': g.get('gemId'), 'skill': g.get('skillId'), 'name': g.get('nameSpec') or '?', 'level': max(1, num(g.get('level')) + num(g.get('corruptLevel'))), 'quality': num(g.get('quality'))} for _, _, gs in groups for g in gs]
    got, out, seen, homes, lost = iter(zip(ask, engine.gems(ask))), [], {}, {}, []
    for slot, source, gs in groups:
        mine = [next(got) for _ in gs]
        ours = slot and pobfile.our_slot(slot)
        by = f"{slot_ko(ours) if ours else slot} 장비의 스킬" if slot else '노드의 스킬' if (source or '').startswith('Tree:') else ''
        skill, main = '', None
        for i, (q, g) in enumerate(mine):
            if i == 0 or not g.support and g.found:      # 묶음 안의 다른 스킬 젬은 제 스킬이다
                skill = g.name + (f'({by})' if by else f'({mine[0][1].name}에 끼움)' if i else '')
                seen[skill] = seen.get(skill, 0) + 1
                skill += f' #{seen[skill]}' if seen[skill] > 1 else ''
                main = main or skill
            home = main if g.support or not g.found else skill
            name = f"{g.name} {q['level']}레벨" + (f"/{q['quality']}%" if q['quality'] else '')
            texts = [(part, gamedata.gem_mod(*x)) for part, lines in g.parts for x in lines]
            if not texts:
                lost.append(g.name + ('' if g.found else '(PoB에 없는 젬)'))
                texts = [('', ModText(g.name, g.name, None, (), (), False, None, None, ()))]
            for part, m in texts:
                at = home + (f' · {part}' if part else '')
                out.append((m, ModSource('gem', name, at, m.values, m.line, None), (homes.setdefault(at, len(homes)), at)))
    return out, notes + ([f"문구를 못 찾아 이름만 보인 젬 {len(lost)}개: {', '.join(lost)}"] if lost else [])


GEAR_STATS = {'방어': {'Armour': '방어도', 'Evasion': '회피', 'EnergyShield': '에너지 보호막', 'Ward': '룬 수호', 'BlockChance': '막기 확률'},
              '공격': {**{t + e: f'{ko} 피해' for t, ko in (('Physical', '물리'), ('Fire', '화염'), ('Cold', '냉기'), ('Lightning', '번개'), ('Chaos', '카오스')) for e in ('Min', 'Max')}, 'CritChance': '치명타 확률', 'AttackRate': '공격 속도'}}
LEGACY_UP = 'local_unique_mages_legacy_effect_+%_per_duplicate_mages_legacy'


def _gear_stats(read, gear, only, words):
    """아이템 자체의 수치 -> (장비마다, 무기 세트마다의 합). read = [(_places의 장비, engine.item_stats의 것)]. words는 장비 이름이나 수치 이름에서 찾는다"""
    kinds = {k: ko for sort, x in GEAR_STATS.items() if not only or sort == only for k, ko in x.items()}
    full, shown = [], []
    for (place, _, name, side, _, _), (v, _) in read if kinds else ():
        full.append(GearStat(place, name, side, {k: x for k, x in v.items() if k in kinds}))
        whole = all(w in f'{place} {name}'.lower() for w in words)
        shown.append(dataclasses.replace(full[-1], values={k: x for k, x in full[-1].values.items() if whole or all(w in f'{kinds[k]} {k}'.lower() for w in words)}))
    add = [k for k in GEAR_STATS['방어'] if k != 'BlockChance' and any(k in g.values for g in full) and all((k in a.values) == (k in b.values) for a, b in zip(full, shown))]
    totals = {str(s): {k: sum(g.values.get(k, 0) for g in full if g.weapon_set in (0, s)) for k in add} for s in (1, 2) if s == 1 or any(g[3] == 2 for g in gear)} if add else {}
    return tuple(g for g in shown if g.values), totals


def _legacy(m, up, twice):
    """유산의 (실제로 들어가는 수들, 효과 뒤에 붙일 글). PoB의 CalcPerform.lua와 같다: 내림(원문 수 × (1 + 중복 수 × 효과))"""
    got = re.findall(r'(?<!within )(?<![\d.])[+-]?(\d+(?:\.\d+)?)(%?)', m.effect)
    real = tuple(float(math.floor((1 + twice * (up / 100)) * float(n))) for n, _ in got)
    return real, f" → {', '.join(f'{v:.10g}{p}' for v, (_, p) in zip(real, got))}(중복 {twice}개, 효과 {twice * up:.10g}% 증가)" if twice and up else ''


def _affinity(line, read, side):
    """친화를 주는 줄 -> Affinity | None. i번째 효과는 그 이름표의 옵션이 있는 장비가 i개면 켜진다. 빈 무기 칸은 안 센다(PoB와 같다). side = 친화를 준 장비의 무기 세트(0 = 공용)"""
    got = gamedata.affinity(line)
    if not got:
        return None
    tag, lines = got
    sets = [s for s in (1, 2) if s == 1 or any(g[3] == 2 for g, _ in read)]
    items = {str(s): tuple(f'{g[0]}: {g[2]}' for g, (_, tags) in read if g[3] in (0, s) and tag in tags) for s in sets}
    steps = []
    for need, en in enumerate(lines, 1):
        for m in gamedata.node_mods((en,)) if en else ():
            text = gamedata.fill(m.ko, [f'{v:.10g}' for v in m.values]) if m.ko else en
            steps.append(AffinityStep(need, text, en, tuple(s for s in sets if side in (0, s) and len(items[str(s)]) >= need), m.kinds))
    return Affinity(tag, items, tuple(steps))


UNSORTED_LEFT = '분류 안 된 줄'


def mods(name: str, open: int | None = None,find: str | None = None, sort: str | None = None) -> ModTable:
    """옵션을 모두 모아 문구가 같은 것끼리 합친다. 재지 않는다. find의 낱말이 모두 든 줄이나 sort의 분류만 남겨도 번호는 전체의 것이다"""
    f = files.get(name)
    gear, nodes, notes = _places(f.xml)
    raws, worn = pobfile.gear(f.xml), [g for g in gear if g[1] == 'gear']
    read = list(zip(worn, engine.item_stats([(raws[g[5]], 2 if g[5].startswith('Weapon 2') else 1) for g in worn], f.level)))
    rows, lines = [], 0
    for i, (place, kind, title, side, texts, _) in enumerate(gear):
        for m in texts:
            lines += m.line.count('\n') + 1
            what = 'rune' if (m.affix or '').startswith('룬') else kind
            rows.append((m, ModSource(what, title, place, m.values, m.line, m.affix), kind, (i, f'{place}: {title}'), side))
    _, attr = pobfile.nodes(f.xml)
    picked, gone = pobfile.picked(f.xml), []
    for n, (side, by) in sorted(nodes.items(), key=lambda x: (x[1][0], x[0])):
        said = gamedata.node_lines(n, picked.get(n), PICKED.get(attr.get(n)))
        if said is None:
            gone.append(str(n))
            continue
        for m in gamedata.node_mods(said):
            rows.append((m, ModSource('node', node_ko(n), (f'세트 {side}' if side else '공용') + (f', {by}' if by else ''), m.values, m.line, None), 'node', (0, ''), side))
    gems, notes = _gem_rows(f.xml, notes)
    rows += [(m, s, 'gem', home, 0) for m, s, home in gems]
    groups = {}
    for m, s, kind, home, side in rows:
        key, adds = together(m, kind, home, side)
        groups.setdefault(key, (adds, []))[1].append((m, s))
    held = [m.en for m, *_ in rows if m.effect]
    twice, up = len(held) - len(set(held)), sum(m.values[0] for m, *_ in rows if LEGACY_UP in m.stats)
    out = []
    for no, (key, (adds, got)) in enumerate(sorted(groups.items(), key=lambda x: x[0][0]), 1):
        m, apart = got[0][0], bool(MORE.search(got[0][0].en))
        each = [x.values for x, _ in got]
        first = [tuple(round(sum(v[i] for v in each), 4) for i in range(min(adds, len(m.values))))] if not apart else [(v[0],) for v in each]
        vals = [' · '.join(f'{v[i]:.10g}' for v in first) for i in range(len(first[0]))] + [f'{v:.10g}' for v in m.values[adds:]]
        ko = next((x.ko for x, _ in got if x.ko), None)
        real, more = _legacy(m, up, twice) if m.effect else ((), '')
        fam = _affinity(m.line, read, key[0][0] if key[0][0] in SETS else 0)
        seen = {k for x, _ in got for k in x.kinds} | {k for x in (fam.steps if fam else ()) if x.on for k in x.kinds}
        said = lambda t: (gamedata.fill(t, vals) if m.stats else t) + (f': {m.effect}{more}' if m.effect else '')
        out.append(ModRow(no, key[0][2] if key[0][0] < 6 else '젬 ' + key[0][2], said(ko or m.en), said(m.en), tuple(x for v in first for x in v) if apart else first[0] + m.values[adds:], apart, m.stats,
                          any(x.local is None and bool(x.stats) for x, _ in got), real, tuple(s for _, s in got), tuple(k for k in gamedata.SORTS if k in seen), fam))
    raw = [r for r in out if not r.stats and not (r.sources[0].kind == 'gem' and r.sources[0].name.startswith(r.text))]      # 이름만 보인 젬은 위에서 알렸다
    new, old = next((m[1] for t in gamedata.tables() if t.name == '트리' for m in [re.search(r'passive-skill-tree/([\d.]+)/', t.source)] if m), None), pobfile.tree_version(f.xml)
    notes += [f'옛 트리({old})의 빌드다. 노드의 문구는 지금 판({new})의 것이라 그 빌드의 실제와 다를 수 있다'] if new and old and old != new else []
    notes += [f'지금 트리에 없는 노드 {len(gone)}개: ' + ', '.join(gone)] if gone else []
    notes += [f'틀을 못 찾아 원문 그대로인 줄 {len(raw)}개: ' + ', '.join(str(r.no) for r in raw)] if raw else []
    unsure = [r for r in out if r.unsure]
    notes += [f'장비 한정인지 자료로 못 갈라 그 장비에만 둔 줄 {len(unsure)}개: ' + ', '.join(str(r.no) for r in unsure)] if unsure else []
    if open is not None and not 1 <= open <= len(out):
        raise ToolError('bad_input', f'번호는 1부터 {len(out)}까지다: {open}')
    if open is not None:
        out = [out[open - 1]]
    words = (find or '').lower().split()
    flat = lambda s: re.sub(r'[ ·]', '', s)
    only = next((k for k in (*gamedata.SORTS, gamedata.UNSORTED) if sort and flat(k) == flat(sort)), None)
    if sort and not only:
        raise ToolError('bad_input', f"그런 분류가 없다: {sort}. 있는 것: {', '.join((*gamedata.SORTS, gamedata.UNSORTED))}")
    stats, totals = _gear_stats(read, gear, only, words) if open is None else ((), {})
    said = lambda r: '\n'.join((r.text, r.en, *(t for x in (r.affinity.steps if r.affinity else ()) for t in (x.text, x.en)))).lower()
    out = [r for r in out if all(w in said(r) for w in words)]
    left = sum(not r.kinds for r in out) if only and only != gamedata.UNSORTED and open is None else 0      # 한 분류만 보면 분류 못 한 줄이 빠진 것을 모른다
    notes += [f'{UNSORTED_LEFT} {left}개는 여기에 없다. 보기: poe mods "{name}"' + (f' --find "{find}"' if words else '') + f' --kind "{gamedata.UNSORTED}"'] if left else []
    return ModTable(name, stats, totals, tuple(r for r in out if not only or only in (r.kinds or (gamedata.UNSORTED,))), open, only, lines, tuple(notes))
