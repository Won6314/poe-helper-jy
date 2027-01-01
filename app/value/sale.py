"""아이템 하나의 값. 닌자 표에 있으면 그 값, 아니면 비슷한 매물을 market으로 찾아 셋째로 싼 값을 말한다.

근거는 이틀 안에 올라온 매물뿐이고 한 판매자는 한 번만 센다(사용자 12-19: 오래 묵은 1카는 시세가 아니다). 내 매물은 뺀다.
검색을 아끼는 곳은 둘뿐이다: 닌자 표에 값이 있는 것, 쓰레기로 정해진 분류. 같은 아이템은 한 시간 동안 저장된 답을 준다.
"""
import dataclasses, datetime, hashlib, itertools, json, os, re, time

from app import base, gamedata, market, ninja, setting
from app.base import ToolError, dto
from app.contracts import Item, Money, PriceEstimate, PriceReport, StatNeed
from app.value import fit, rare, said
from app.value.fit import affixes, nothing, query
from app.value.rare import FIRST, GOOD_ROLL, WITHIN, need as _need, options as _options, short as _short

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    _SC = json.load(_f)['sale']

RULES = _SC['rules']
NTH = _SC['nth']
HOURS = _SC['hours']
PILE = _SC['pile']
STALE_EX = _SC['stale_ex']
SURE_EX = _SC['sure_ex']
SAVED_S, UNIQUE_S = _SC['saved_s'], _SC['unique_s']
BANDS = tuple(tuple(b) for b in _SC['bands'])
NODE = _SC['node']
NODE_BASES = tuple(_SC['node_bases'])
PAIRS = _SC['pairs']
ONE_OFF = '옵션 가운데 하나'
FEW = _SC['few']
TOP_LEVEL = _SC['top_level']
HIGH = _SC['high']
RARITY_KO = {'Normal': '일반', 'Magic': '마법', 'Rare': '레어', 'Unique': '고유', 'Currency': '화폐', 'Gem': '젬', 'Other': '그 밖'}
CASTER = tuple(_SC['caster'])


# ---- 검색 하나 ----

@dataclasses.dataclass(frozen=True)
class Seen:                     # 검색 하나에서 본 것
    est: PriceEstimate
    raw: Money | None           # 가장 싼 매물의 올린 값
    n: int                      # 이틀 안의 서로 다른 판매자
    junk: bool                  # 바닥에 쌓였거나 오래 묵은 것뿐
    stale: bool

    @property
    def full(self):
        return self.n >= NTH


def _ready(q, label):
    """묻지 않고 만든 검색. 한글 이름을 모르면 거래소의 한글 화면이 못 찾으므로 None"""
    known = (q.base or q.category or q.unique) and not any(x and x.isascii() for x in (q.base, q.unique))
    return market.ready(q, label) if known else None


def _sellers(listings, at):
    """-> (이틀 안의 판매자마다 가장 싼 값들, 싼 순, 묵은 것의 가장 싼 값 | None). 내 매물은 뺀다"""
    own, now, sellers, old = base.config().account.split('#')[0], datetime.datetime.fromisoformat(at), {}, []
    for x in listings:
        if not x.price or x.price.ex is None or own and (x.seller or '').split('#')[0] == own:
            continue
        if x.listed_at and (now - datetime.datetime.fromisoformat(x.listed_at)).total_seconds() > HOURS * 3600:
            old.append(x.price)
        elif (who := x.seller or x.id) not in sellers or x.price.ex < sellers[who].ex:
            sellers[who] = x.price
    return sorted(sellers.values(), key=lambda p: p.ex), min(old, key=lambda p: p.ex, default=None)


def _ask(q, label) -> Seen:
    """찾아서 이틀 안의 셋째로 싼 값을 읽는다. 못 찾으면 오류의 search에 물으려던 검색을 달아 올린다.
    매물이 1만 건을 넘어 일부만 왔으면: 셋째 값이 이미 파는 선 이하면 그대로 바닥 값이고, 아니면 한 번만 더 찾는다(사용자 01-01)."""
    floor = setting.get().sell_min_ex
    low = lambda listings, at: len(p := _sellers(listings, at)[0]) >= NTH and p[NTH - 1].ex <= floor
    try:
        r = market.find(dataclasses.replace(q, note=label), again=1, done=low)
    except ToolError as e:
        e.search = _ready(q, label)
        raise
    got, old = _sellers(r.listings, r.at)
    n = len(got)
    est = PriceEstimate(kind='search', ex=None, lo=None, hi=None, enough=False, n=n, at=r.at, why='', search=market.ready(q, label, r.total))
    if n >= NTH:
        third = got[NTH - 1].ex
        sure = r.first_is_cheapest or third <= floor        # 이미 바닥이면 더 싼 것이 있어도 값이 그대로다
        pile = not q.unique and third <= floor and r.total >= PILE       # 고유는 바닥에 쌓여도 값으로 본다
        why = f'이틀 안 매물의 셋째 값, 비슷한 매물 {r.total:,}개' + (f'. {floor:g} ex 바닥에 쌓여 있다' if pile else '') + ('' if sure else '. 거래소가 일부만 줘 더 싼 것이 있을 수 있다')
        return Seen(dataclasses.replace(est, ex=third, lo=got[0].ex, hi=third, enough=sure, why=why), got[0], n, pile, False)
    if old and old.ex < STALE_EX:
        return Seen(dataclasses.replace(est, ex=old.ex, lo=old.ex, hi=old.ex, why=f'이틀 안 매물은 {n}개뿐이고 오래 안 팔린 것이 {old.amount:g} {old.currency}에 있다'), old, n, True, True)
    if n:
        return Seen(dataclasses.replace(est, ex=got[0].ex, lo=got[0].ex, hi=got[-1].ex, why=f'견줄 매물이 {n}개뿐이라 직접 확인. 가장 가까운 매물은 {got[0].amount:g} {got[0].currency}'), got[0], n, False, False)
    return Seen(dataclasses.replace(est, kind='none', why='이틀 안에 올라온 비슷한 매물이 없음' + (f'. 묵은 것은 {old.amount:g} {old.currency}부터' if old else '')), old, 0, False, False)


# ---- 레어: 단계마다 넓혀 찾기 ----

def _band_ilvl(ilvl):
    return next(b for b in BANDS if (b[0] is None or (ilvl or 0) >= b[0]) and (b[1] is None or (ilvl or 0) <= b[1]))


def _special_cond(item):
    """특출난 항목이면 (sockets_min, quality_min), 아니면 (None, None)"""
    extra = special(item)
    return (item.sockets if '홈' in extra else None), (item.quality if '품질' in extra else None)


def queries(item, m):
    """레어를 찾는 차례 [(FindQuery, 저항 합을 거절당했을 때의 FindQuery | None, 뺀 옵션)]"""
    if item.category == 'map.waystone':         # 경로석은 옵션과 상관없이 등급(베이스 이름)이 값이다
        return [(query(base=item.base, corrupted=item.corrupted, listed_within=WITHIN), None, ())]
    extra = special(item)
    holes, qual = _special_cond(item)
    steps = rare.steps(item, m)
    if steps:
        out = [(q, rare.ask(item, s, summed=False) if q.sums else None, s.left_out) for s in steps for q in [rare.ask(item, s)]]
    else:
        out = [] if item.category in rare.table()['_bands'] else _plain(item)
    if not extra:
        return out
    put = lambda q: dataclasses.replace(q, corrupted=item.corrupted, sockets_min=holes, quality_min=qual) if q else None
    out = [(put(q), put(plain), left) for q, plain, left in out]
    lo, hi, _ = _band_ilvl(item.ilvl)
    where = dict(base=item.base) if item.base else dict(category=item.category)
    if where.get('base') or where.get('category'):
        base_q = query(**where, rarity='nonunique', ilvl=(lo, hi), corrupted=item.corrupted, sockets_min=holes, quality_min=qual, listed_within=WITHIN)
        out.append((base_q, None, ('특출난 베이스만',)))
        if qual and qual > 21:
            out.append((dataclasses.replace(base_q, quality_min=21), None, ('특출난 베이스(품질 21%+)',)))
    return out


def _plain(item):
    """좋은 옵션이 없는 것: 붙은 옵션 모두로, 하나도 없으면 옵션 하나가 다른 것까지. 맨 베이스의 바닥 값은 옵션이 없을 때만 본다(사용자 01-01)"""
    needs = tuple(_need(s, v, 1 if '|' in s else FIRST, _short(l.text)) for l in affixes(item) for s, v in l.stats)
    where = dict(base=item.base) if item.base else dict(category=item.category)
    if not needs:
        return [(query(**where, listed_within=WITHIN), None, ())] if item.base else []
    more = [(query(**where, some=((len(needs) - 1, needs),), listed_within=WITHIN), None, (ONE_OFF,))] if len(needs) > 1 else []
    return [(query(**where, need=needs, listed_within=WITHIN), None, ()), *more]


def _rare(item, label, m):
    """-> (본 것 [Seen], 고른 Seen, 뺀 옵션)"""
    seen, summed = [], True
    for q, plain, out in queries(item, m):
        if seen and seen[-1][0].raw and out == (ONE_OFF,):      # 옵션이 다 맞는 매물을 하나라도 봤으면 덜 맞는 것의 값으로 덮지 않는다(사용자 01-01: 4 div 주얼을 0.3 ex라고 했다)
            break
        try:
            try:
                s = _ask(q if summed or not plain else plain, label)
            except ToolError as e:
                if e.code != 'bad_input' or not plain or not summed:
                    raise
                summed = False                  # 저항 합을 못 찾으면 남은 단도 줄 수로 어림한다
                s = _ask(plain, label)
        except ToolError as e:
            if e.code != 'bad_input':           # 조건이 너무 복잡하다고 거절된 단만 건너뛴다
                raise
            continue
        seen.append((s, out))
        if s.full:
            return [x for x, _ in seen], s, out
    if not seen:
        return [], None, ()
    if seen[-1][0].junk:                    # 가장 넓게 찾아도 묵은 싼 것뿐
        return [x for x, _ in seen], *seen[-1]
    s, out = next((x for x in seen if x[0].n), seen[-1])      # 넓혀도 모자라면 낮은 값을 지어내지 않고 가장 덜 넓힌 단의 것을 말한다(사용자 12-25)
    return [x for x, _ in seen], s, out


# ---- 서판 ----

def _uses(item):
    """서판에 남은 횟수의 조건. 덜 남은 것은 싸므로 이만큼 이상 남은 것끼리 견준다"""
    got = [re.search(r'잔여 사용 횟수 (\d+)회|(\d+) uses? remaining', l.text) for l in item.lines] if item.category == 'map.tablet' else []
    return tuple(_need('pseudo_number_of_uses_remaining', float(m[1] or m[2]), 1, f'잔여 사용 횟수 {m[1] or m[2]}회', 'pseudo') for m in got if m)[:1]


def _tablet(item, label):
    """레어 서판: 옵션 모두로 찾고, 견줄 것이 모자라면 옵션마다 찾아 가장 비싼 것과 비싼 둘이 함께 붙은 것을 본다.
    어느 옵션이 비싼지의 표는 없다. 옵션을 빼고 넓히면 비싼 옵션이 가려져 바닥 값이 나온다(사용자 01-01: 10 div짜리를 37 ex라고 했다).
    -> (본 것, 고른 Seen, 뺀 옵션, 매물이 모자란 옵션이 있어 정할 수 없나)"""
    lines = [(s, v, _short(l.text)) for l in affixes(item) for s, v in l.stats]
    ask = lambda ls: _ask(query(base=item.base, rarity='nonunique', corrupted=item.corrupted, listed_within=WITHIN, need=(*(_need(s, v, FIRST, t) for s, v, t in ls), *_uses(item))), label)
    whole = ask(lines)
    if whole.full or len(lines) < 2:
        return [whole], whole, (), False
    worth = lambda x: (x[0].est.ex or 0, not x[0].junk)
    one = sorted(((ask([l]), [l]) for l in lines), key=worth, reverse=True)
    few = [ls[0][2] for s, ls in one if not s.full and not s.junk]
    seen = [x for x in one if x[0].full or x[0].junk]
    if len(lines) > 2 and len(seen) > 1 and seen[1][0].est.ex > setting.get().sell_min_ex:       # 둘째 옵션도 값이 있을 때만
        both = ask(two := seen[0][1] + seen[1][1]), two
        seen += [both] if both[0].full else []
        one.append(both)
    tried = [whole, *(s for s, _ in one)]
    if not seen:
        return tried, whole, (), False
    s, ls = max(seen, key=worth)
    why = f"{' + '.join(t for *_, t in ls)}만으로 본 값이라 더 비쌀 수 있다. {s.est.why}" + (f". 견줄 매물이 모자란 옵션: {', '.join(few)}" if few else '')
    return tried, dataclasses.replace(s, est=dataclasses.replace(s.est, enough=s.est.enough and not few, why=why)), tuple(t for l in lines if l not in ls for t in [l[2]]), bool(few)


# ---- 일반, 마법, 그 밖: 분류로 찾기 ----

def special(item) -> str:
    """특출난 것이면 무엇이 특출난지: "특출난 · 3홈 · 품질 25%". 아니면 ''.
    품질이 최대(20%)를 넘거나 보통 뚫을 수 있는 것보다 홈이 많은 장비(일반·마법·희귀·고유)다(사용자 01-02)."""
    if item.rarity not in ('Normal', 'Magic', 'Rare', 'Unique') or not (item.category or '').startswith(('armour.', 'weapon.', 'accessory.', 'flask')):
        return ''
    most = next(r for r in gamedata.craft_rules() if r.id == 'artificers').when['sockets'].get(item.category)
    got = [f'{item.sockets}홈'] if most and (item.sockets or 0) > most else []
    got += [f'품질 {item.quality}%'] if (item.quality or 0) > 20 else []
    return ' · '.join(['특출난', *got]) if got else ''



def _mods(item):
    """마법 옵션마다 [(스탯, 하한, 최고 굴림의 몇 할, 글)]. 하한은 그 옵션이 속한 등급의 바닥이다."""
    out, options = [], _options(item.base)
    for l in affixes(item):
        for s, v in l.stats:
            if v is None:
                continue
            tops = sorted({max(abs(a), abs(b)) for o in options if o.weight != 0 and len(o.ranges) == 1 for t, a, b in o.ranges if t == s})
            if not tops:
                out.append((s, rare.least(v, FIRST, _short(l.text)), None, _short(l.text)))
                continue
            tier = next((x for x in tops if x >= abs(v)), tops[-1])
            under = max((x for x in tops if x < tier), default=0)
            out.append((s, under + 1 if float(tier).is_integer() else round(under + 0.01, 2), abs(v) / tops[-1], _short(l.text)))
    if len(out) > 1:        # 낮은 등급끼리 묶으면 매물이 없어 호가가 튄다. 둘 다 낮으면 베이스만 본다
        out = [x for x in out if x[2] is None or x[2] >= GOOD_ROLL]
    return sorted(out)


def _class(item):
    """-> (분류의 글, 검색)"""
    c = 'C' if item.corrupted else ''
    if item.rarity in ('Normal', 'Magic'):
        lo, hi, band = _band_ilvl(item.ilvl)
        mods = _mods(item) if item.rarity == 'Magic' else []
        extra = special(item)               # 홈이나 품질이 넘치는 것끼리만 견준다(사용자 12-31: 특출난 활을 보통 활의 값으로 봤다)
        holes, quality = _special_cond(item)
        uses = _uses(item)
        return '|'.join([item.rarity, item.base_en or item.base, band, c, *([extra] if extra else []), *(f'{s}>={v:g}' for s, v, *_ in mods), *(f'남은 횟수>={n.min:g}' for n in uses)]), \
            query(base=item.base, rarity=item.rarity.lower(), ilvl=(lo, hi), corrupted=item.corrupted, listed_within=WITHIN, need=(*(_need(s, v, 1, t) for s, v, _, t in mods), *uses), sockets_min=holes, quality_min=quality)
    props = {k: v for k, v in sorted(item.props.items()) if k in ('젬 레벨', '지역 레벨')}
    quality = item.quality if item.rarity == 'Gem' and item.quality else None
    name = item.base or item.name
    read = item.corrupted or item.ilvl or item.lines or item.props or item.quality       # 이름만 물은 것은 타락했는지 모른다. 16등급 경로석은 '타락 안 한 것'으로 찾으면 0건이다
    return '|'.join([item.rarity, name, c, *(f'{k}>={v:g}' for k, v in props.items()), *([f'품질>={quality}'] if quality else [])]), \
        query(base=name, rarity='any', corrupted=item.corrupted if read else None, quality_min=quality, props_min=props, listed_within=WITHIN)


def _salvage(item):
    """부술 때 나오는 것: 품질 5%마다 품질 화폐 하나, 홈 하나마다 장인의 조각 하나(장인의 오브의 1/10)"""
    cat, ex = item.category or '', ninja.prices().ex
    kind = 'bauble' if cat.startswith(('flask', 'charm')) else 'scrap' if cat.startswith('armour.') and cat != 'armour.quiver' else 'etcher' if cat in CASTER else 'whetstone' if cat.startswith('weapon.') else None
    got = [(ex.get(kind), (item.quality or 0) // 5, '품질 화폐')] if kind else []
    got = [x for x in got + [(ex['artificers'] / 10 if 'artificers' in ex else None, item.sockets or 0, '장인의 조각')] if x[1] and x[0]]
    if not got:
        return None
    v = round(sum(p * n for p, n, _ in got), 2)
    return PriceEstimate(kind='salvage', ex=v, lo=v, hi=v, enough=True, n=0, at=ninja.prices().at, why='부수면 ' + ', '.join(f'{t} {n}개' for _, n, t in got), search=None)


def _classes():
    return base.var('classes.json')


def _read_classes():
    """{분류: {by, at, label}}. 처음에는 옛 judge_classes.json의 버리기만 옮긴다."""
    rows = _read(_classes())
    if rows is not None:
        return rows
    out = {}
    names = {'gem_level': '젬 레벨', 'area_level': '지역 레벨', 'quality': '품질'}
    for k, e in ((_read(base.var('judge_classes.json')) or {}).get('classes') or {}).items():
        if e.get('verdict') == '버리기' and e.get('src') in ('거래소 검색', '사용자') and e.get('reason') != 'stale':
            k = '|'.join('>='.join([names.get(p[0], p[0].removeprefix('explicit.')), *p[1:]]) for p in (x.split('>=') for x in k.split('|')))
            out[k] = {'by': '사용자' if e['src'] == '사용자' else '검색', 'at': e['checked_iso'], 'label': e['label']}
    return out


def _read(path):
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
    except FileNotFoundError:
        return None
    if 'rows' not in d:
        return d
    if d.get('v') != 1:
        raise ToolError('bad_input', f'{path}의 판이 다르다: {d.get("v")}')
    return d['rows']


def _save(path, rows):
    base.write(path, json.dumps({'v': 1, 'rows': rows}, ensure_ascii=False))


def _mark(key, on, by, label=None):
    with base.locked(_classes()):
        rows = _read_classes()
        if on:
            rows[key] = {'by': by, 'at': base.now(), 'label': label or key}
        else:
            rows.pop(key, None)
        _save(_classes(), rows)


def junk(class_key: str, on: bool) -> None:
    if class_key.split('|')[0] not in ('Normal', 'Magic', 'Currency', 'Gem', 'Other') or class_key.count('|') < 2:
        raise ToolError('bad_input', f'쓰레기로 정할 수 있는 것은 일반, 마법, 화폐, 젬의 분류뿐이다: {class_key}')
    _mark(class_key, on, '사용자')


# ---- 고유, 유물, 노드 ----

def _ninja(name, base_ko, base_en):
    """닌자의 유니크 표에서 본 값(PriceEstimate)과 그 줄 | None. 표에 없거나, 매물이 적거나, 표를 못 받으면 None"""
    try:
        en = {r.en for r in gamedata.names('Unique') if r.ko == name}
        rows = [r for r in ninja.unique_prices(base_en=base_en, corrupted=False).rows if r.name in en and r.listings >= FEW]      # 영어 베이스를 모르면(서판) 이름만으로. 베이스가 여럿이면 모르는 것
    except ToolError:
        return None
    if len(rows) != 1:
        return None
    r = rows[0]
    return PriceEstimate(kind='table', ex=r.ex, lo=r.ex, hi=r.ex, enough=True, n=r.listings, at=r.at, why=f'닌자 기준 시세 {r.ex:.3g} ex, 매물 {r.listings:,}개', search=_ready(_named(base_ko, name), name)), r


def _high(item):
    """굴림이 범위의 좋은 끝에 있는 줄의 조건. 값이 음수인 옵션은 어느 쪽이 좋은지 몰라 양 끝을 다 보고, 비슷한 값끼리만 견준다"""
    try:
        rolls = gamedata.unique_rolls(item.name)
    except ToolError:                       # 굴림 범위를 모르는 고유
        return []
    out = []
    for s, v, t in [(s, v, _short(l.text)) for l in affixes(item) for s, v in l.stats if '|' not in s and v is not None]:
        lo, hi = rolls.get(s, (0, 0))
        at = (v - lo) / (hi - lo) if hi > lo else 0
        if v >= 0 and at >= HIGH:
            out.append(_need(s, v, 0.9, t))
        elif v < 0 and hi > lo and not 1 - HIGH < at < HIGH:
            out.append(StatNeed(stat=f'explicit.{s}', min=round(v * 1.1, 1), max=round(v * 0.9, 1), label=t))
    return out


def _levels(item):
    """주는 스킬이 TOP_LEVEL 이상인 것: [(글, 조건 | None)]. 조건이 None이면 거래소 표에 없는 스킬이라 물을 수 없다"""
    out = []
    for en, n in item.skills.items():
        if n >= TOP_LEVEL:
            try:
                x = gamedata.stats('부여' + en)[0]
                text = (x.ko or en).replace('스킬 부여: ', '').replace('#', str(n))
                out.append((text, StatNeed(stat=x.stat, min=float(n), max=None, label=text)))
            except ToolError:
                out.append((f'{n}레벨 {en}', None))
    return out


def _unique(item, label):
    """닌자 기준 시세로 본다(사용자 01-01: 유니크는 매번 검색할 필요 없다). 닌자 값은 이름마다 하나라 굴림을 모르므로, 아래는 거래소에 묻는다.
    - 특출난 것(품질 > 20 또는 홈 통상 한계 초과): 닌자 시세 금지, 홈·품질·타락 여부를 고정해 거래소에 직접 묻는다(사용자 01-02)
    - 굴림이 높은 줄이 있거나 주는 스킬이 20레벨 이상인 것(물결 분쇄기는 닻 낙하 19레벨이 2 ex, 20레벨이 8,000 ex였다): 그 조건으로 한 번만. 견줄 것이 없으면 닌자 값만으로 팔지 말지 정하지 않는다
    - 타락, 분열처럼 본디와 다른 것, 고르는 옵션이 있는 것, 1 div 이상인 것, 닌자가 모르는 것: 선택형 옵션과 높은 굴림 → 선택형만 → 이름만
    -> (본 것, 고른 Seen, 뺀 옵션, 정할 수 없나)"""
    choice = [_need(s, v, 1, _short(l.text)) for l in affixes(item) for s, v in l.stats if '|' in s]
    levels, got, extra = _levels(item), None, special(item)
    holes, qual = _special_cond(item)
    high, blind = _high(item) + [n for _, n in levels if n], [t for t, n in levels if not n]
    if not (extra or choice or item.corrupted or item.sanctified or any(l.kind in ('fractured', 'desecrated', 'crafted') for l in item.lines)):
        got = _ninja(item.name, item.base, item.base_en)
    if got and not got[1].options and got[1].ex < ninja.prices().ex_per_div:
        est, left = got[0], tuple(n.label for n in high)
        by = lambda **k: Seen(dataclasses.replace(est, **k), None, est.n, False, False)
        if blind:
            return [by()], by(enough=False, why=f"{est.why}. 스킬 레벨({', '.join(blind)})을 조건으로 걸 수 없어 더 비쌀 수 있다"), (*left, *blind), True
        if not high:
            return [by()], by(), (), False
        try:
            s = _ask(query(base=item.base, unique=item.name, rarity='any', need=tuple(high), listed_within=WITHIN), label)
        except ToolError as e:
            if e.code != 'bad_input':
                raise
            return [by()], by(enough=False, why=f"{est.why}. 굴림이 높은 옵션({', '.join(left)})으로는 못 찾아 더 비쌀 수 있다"), left, True
        if s.raw:
            return [by(), s], s, (), False
        return [by(), s], by(enough=False, why=f"{est.why}. 굴림이 높은 옵션({', '.join(left)})이 같은 매물이 없어 더 비쌀 수 있다"), left, True
    plans = ([choice + high] if choice and high else []) + ([choice] if choice else [high] if high else []) + [[]]
    plans = [choice + high] if levels and high else plans      # 20레벨 스킬을 뺀 값으로는 덮지 않는다
    extra_kw = dict(corrupted=item.corrupted, sockets_min=holes, quality_min=qual) if extra else {}
    seen, picked = [], []
    for need in plans:
        if seen and seen[-1].raw and not need:      # 옵션이 맞는 매물을 하나라도 봤으면 이름만의 값으로 덮지 않는다
            need = plans[len(seen) - 1]
            break
        try:
            s = _ask(query(base=item.base, unique=item.name, rarity='any', need=tuple(need), listed_within=WITHIN, **extra_kw), label)
        except ToolError as e:
            if e.code != 'bad_input':
                raise
            continue
        seen.append(s)
        picked = need
        if s.full:
            break
    if extra and qual and qual > 21 and (not seen or not seen[-1].full):
        fb_need = picked if (seen and seen[-1].raw) else choice
        try:
            fb = _ask(query(base=item.base, unique=item.name, rarity='any', need=tuple(fb_need), listed_within=WITHIN, corrupted=item.corrupted, sockets_min=holes, quality_min=21), label)
            seen.append(fb)
            if fb.full or not (seen[0].raw if len(seen) > 1 else None):
                picked = fb_need
        except ToolError as e:
            if e.code != 'bad_input':
                raise
    left = tuple(n.label for n in plans[0] if n not in picked)
    best = next((s for s in reversed(seen) if s.full), next((s for s in seen if s.raw), seen[-1] if seen else None))
    return seen, best, (*left, *blind) if seen else (), bool(blind)


def _relic(item, label):
    """유물: 옵션 모두로 찾고, 모자라면 하나씩 찾아 가장 비싼 쪽"""
    lines = [(s, v, l.text) for l in affixes(item) for s, v in l.stats]
    ask = lambda ls, mult: _ask(query(category=item.category, rarity='magic', need=tuple(_need(s, v, mult, _short(t), 'sanctum') for s, v, t in ls), listed_within=WITHIN), label)
    seen = [ask(lines, FIRST)] if len(lines) > 1 else []
    if seen and seen[0].full or not lines:
        return seen, seen[0] if seen else None, ()
    one = [(ask([l], 0.9), l) for l in lines]
    seen += [s for s, _ in one]
    full = [x for x in one if x[0].full]
    if not full:
        return seen, seen[0], ()
    s, l = max(full, key=lambda x: x[0].est.ex)
    return seen, s, tuple(_short(t) for x, _, t in lines if x != l[0])


def _twins(stat, text, kind):
    """노드 한 줄이 뜻할 수 있는 것 [(StatNeed, 가르는 이름 | None)]. '할당 복수'는 Revenge와 Vengeance 둘이다. 영어도 같으면 번호로 가른다."""
    rows = gamedata.twins(stat)
    if len(rows) == 1:
        return [(_need(stat, None, 1, _short(text), kind), None)]
    names = [(en or '').removeprefix('Allocates ') for _, en in rows]
    tags = [n if n and names.count(n) == 1 else f"{n} {s.split('|')[1]}".strip() for n, (s, _) in zip(names, rows)]
    return [(_need(s, None, 1, f'{_short(text)}({t})', kind), t) for (s, _), t in zip(rows, tags)]


def _nodes(item, label, nodes):
    """노드마다 찾고, 하나라도 바닥 값보다 비싸면 함께 붙은 것도 찾는다. 가장 비싼 쪽이 값이다.
    이름이 같은 노드는 저마다 따로 찾는다. 한 검색에 '둘 중 하나'로 묶으면 싼 쪽의 값만 나온다.
    -> (본 것, 고른 Seen, 뺀 옵션, 어느 노드인지에 따라 값이나 팔지가 크게 달라 정할 수 없나)"""
    floor = setting.get().sell_min_ex
    holes, qual = _special_cond(item)
    extra_kw = dict(corrupted=item.corrupted, sockets_min=holes, quality_min=qual) if special(item) else {}
    who = dict(base=item.base, unique=item.name, rarity='any', **extra_kw) if item.rarity == 'Unique' else dict(base=item.base, rarity='normal', **extra_kw)
    ask = lambda ls: _ask(query(**who, need=tuple(ls), listed_within=WITHIN), label)
    ids = lambda ls: frozenset(n.stat for n in ls)
    worth = lambda s: (s.est.ex or 0, not s.junk)
    sides, seen = [_twins(*x) for x in nodes], {}               # seen: {찾은 노드들: Seen}
    for n, _ in itertools.chain(*sides):
        if ids([n]) not in seen:
            seen[ids([n])] = ask([n])
    good = [g for side in sides if (g := [n for n, _ in side if (seen[ids([n])].est.ex or 0) >= floor])]
    both = {ids(ls): ls for ls in itertools.product(*good) if len(ids(ls)) == len(ls) > 1 and any(seen[ids([n])].est.ex > floor for n in ls)}      # 모두 바닥 값이면 함께 붙은 것도 찾지 않는다(사용자 01-01)
    for k in sorted(both, key=lambda k: -sum(seen[ids([n])].est.ex for n in both[k]))[:PAIRS]:
        seen[k] = ask(both[k])
    top = max(seen, key=lambda k: worth(seen[k]))
    s, left = seen[top], tuple(_short(t) for side, (_, t, _) in zip(sides, nodes) if not any(n.stat in top for n, _ in side))
    maybe = {}                                                  # 이 물건일 수 있는 노드 묶음마다 [가르는 이름, 값]
    for pick in itertools.product(*sides):
        k = ids([n for n, _ in pick])
        if len(k) == len(pick):                                 # 같은 이름이 두 줄이면 둘 다 붙은 것이라 헷갈릴 것이 없다
            maybe[k] = ' + '.join(t for _, t in pick if t), max((x for i, x in seen.items() if i <= k), key=worth).est.ex
    values = {ex for _, ex in maybe.values()}
    if len(values) < 2:
        return list(seen.values()), s, left, False
    said = ', '.join(f"{t}면 {'시세 모름' if ex is None else f'{ex:.3g} ex'}" for t, ex in maybe.values())
    est = dataclasses.replace(s.est, enough=False, why=f'이름이 같은 노드가 둘이라 확인해야 한다: {said}. {s.est.why}')
    far = None in values or max(values) > 2 * min(values) or min(values) < floor <= max(values)
    return list(seen.values()), dataclasses.replace(s, est=est), left, far


def _named(base_ko, name):
    return query(base=base_ko, unique=name, rarity='any', listed_within=WITHIN)


def _unique_floor(base_ko, name):
    """이름만으로 찾은 셋째 값 -> (ex | None, 모르는 까닭 | None). 하루 안에 찾은 것은 그대로 쓴다."""
    key = f'고유|{RULES}|{base_ko}|{name}'
    row = _saved(key, UNIQUE_S)
    if row:
        return tuple(row)
    try:
        r = _ask(_named(base_ko, name), name)
    except ToolError as e:
        return None, _why(e)
    got = (r.est.ex, None) if r.full else (None, r.est.why)
    _keep(key, got)
    return got




# ---- 한 시간 저장 ----

def _cache():
    return base.var('price-cache.json')


def _saved(key, age_s):
    e = (_read(_cache()) or {}).get(key)
    return e['got'] if e and time.time() - e['t'] < age_s else None


def _keep(key, got):
    with base.locked(_cache()):
        now = time.time()
        rows = {k: e for k, e in (_read(_cache()) or {}).items() if now - e['t'] < UNIQUE_S}
        _save(_cache(), {**rows, key: {'t': now, 'got': got}})


# ---- 값 하나 ----

def _why(e):
    if e.code == 'blocked' and e.fix:       # 더 쓸 수 있는 몫이 남았다
        return f'{e.say}. {e.fix}'
    return f'거래소 한도에 걸림({(e.until or "")[11:16]}까지)' if e.code == 'blocked' else f'찾지 못함: {e.say}'


def _table(item):
    """닌자 표에 있는 것의 값 | None"""
    level = item.props.get('젬 레벨')
    row = None
    for text in ([f'{item.name} ({level:g}레벨)'] if level else []) + [item.name or item.base]:
        row = row or (gamedata.name(text) if text else None)
    t = ninja.prices()
    if not row or row.id not in t.ex:
        return None
    one, n = t.ex[row.id], max(1, item.count)
    ex = one * n
    return PriceEstimate(kind='table', ex=ex, lo=ex, hi=ex, enough=True, n=0, at=t.at, why='poe.ninja 시세' + (f', 하나에 {one:.3g} ex × {n}' if n > 1 else ''), search=None)


def _spare(item):
    """검색 없이 정한 판정에 붙일 검색: 일반과 마법과 그 밖은 분류의 것, 나머지는 이 아이템의 옵션이나 베이스나 이름"""
    holes, qual = _special_cond(item)
    extra_kw = dict(corrupted=item.corrupted, sockets_min=holes, quality_min=qual) if special(item) else {}
    if item.rarity == 'Magic' and (item.category or '').startswith('sanctum'):
        return query(category=item.category, rarity='magic', listed_within=WITHIN)
    if item.rarity == 'Unique':
        return query(base=item.base, unique=item.name, rarity='any', listed_within=WITHIN, **extra_kw) if item.identified and item.name and item.name != item.base else query(base=item.base, rarity='unique', listed_within=WITHIN, **extra_kw)
    if item.rarity == 'Rare':
        q = next((q for q, *_ in _plain(item)), query())
        return dataclasses.replace(q, **extra_kw) if extra_kw else q
    return _class(item)[1]


def price(item: Item, urgent: bool = False) -> PriceReport:
    """urgent = 거래소 한도의 사용자 몫까지 쓴다(market.urgent)"""
    rep = _priced(item, urgent)
    asked = any(e.search for e in (rep.best, *rep.tried))
    if not asked and rep.best.kind != 'table':
        rep = dataclasses.replace(rep, best=dataclasses.replace(rep.best, search=_ready(_spare(item), rep.label)))
    return said.told(rep, item, asked)


def _priced(item, urgent):
    key = hashlib.sha1((RULES + dto.dump(item)).encode()).hexdigest()[:16]
    old = _saved(key, SAVED_S)
    if old:
        try:
            return dto.load(PriceReport, json.dumps(old))
        except ToolError:       # PriceReport의 모양이 바뀌기 전에 저장한 것은 버리고 새로 매긴다
            pass
    level = f', {item.ilvl}' if item.ilvl and item.rarity in ('Normal', 'Magic', 'Rare') else ''
    label = f"{item.name if item.rarity not in ('Normal', 'Magic', 'Rare') and item.name else item.base or item.name or ('유물' if item.category == 'sanctum.relic' else '이름 없는 것')}({RARITY_KO[item.rarity]}{level}{', 타락' if item.corrupted else ''}{', ' + extra if (extra := special(item)) else ''})"
    with market.urgent(urgent):
        rep, keep = _price(item, label)
    if keep:
        _keep(key, json.loads(dto.dump(rep)))
    return rep


def _price(item, label):
    """-> (PriceReport, 저장해도 되나). 한도나 오류로 못 찾은 답은 저장하지 않는다."""
    floor, tried, class_key, search, bad, doubt = setting.get().sell_min_ex, [], None, None, False, False
    extra = special(item)
    unread = item.unknown if item.rarity in ('Rare', 'Magic') and item.identified else ()        # 고유는 이름이 값을 정하고, 못 읽은 줄에 이야기 글이 섞인다

    def report(best, raw=None, left=(), trash=False, keep=True):
        if unread:
            best = dataclasses.replace(best, enough=False, why=f"못 읽은 옵션이 있어 값을 정할 수 없다: {' / '.join(map(_short, unread))}. {best.why}")
        sure = best.kind in ('table', 'salvage') or best.kind == 'search' and best.n >= NTH      # 매물이 모자라거나 어림한 값으로는 팔기도 버리기도 말하지 않는다
        band = rare.band(item) if item.rarity == 'Rare' and item.identified and not extra else None
        if doubt or unread:         # 이름이 같은 노드 가운데 어느 것인지, 매물이 모자란 서판 옵션, 못 읽은 줄에 따라 값이 크게 다르다
            verdict = 'unknown'
        elif trash or best.kind == 'known_junk':
            verdict = 'junk'
        elif not sure or best.ex is None:
            verdict = 'sell' if band == 'high' and best.kind != 'search' and search else 'unknown'      # 좋은 옵션이 많은데 비슷한 매물이 아예 없는 것
        elif band and best.ex < SURE_EX:
            verdict = 'sell' if band == 'high' or band == 'mid' and best.ex >= floor else 'junk'
        else:
            verdict = 'sell' if best.ex >= floor else 'junk'
        return PriceReport(v=1, label=label, verdict=verdict, best=best, tried=tuple(tried), raw=raw, left_out=tuple(left), class_key=class_key), keep

    if item.rarity in ('Currency', 'Gem', 'Other') and (est := _table(item)):
        tried.append(est)
        return report(est)
    if item.rarity in ('Normal', 'Magic') and not extra and (est := _salvage(item)):
        tried.append(est)
    salvage = tried[0] if tried else None
    if not item.identified and item.rarity in ('Magic', 'Rare'):
        est = nothing('감정한 뒤 다시 복사하면 값을 본다')
        tried.append(est)
        return report(salvage if salvage and salvage.ex >= floor else est)
    relic = item.rarity == 'Magic' and (item.category or '').startswith('sanctum')       # 유물은 이름이 아니라 종류와 옵션으로 찾는다
    if not (item.base or item.name or relic):
        est = nothing('이름을 몰라 찾을 수 없음')
        tried.append(est)
        return report(est)
    nodes = [(s, l.text, l.kind or 'explicit') for l in item.lines for s, _ in l.stats if s.startswith(NODE)]
    nodes = nodes if item.base_en in NODE_BASES or item.rarity == 'Unique' and item.category == 'jewel' else []
    if item.rarity not in ('Rare', 'Unique') and not nodes and not relic:
        class_key, q = _class(item)
        known = _read_classes().get(class_key) if not extra else None
        if known and not unread:
            est = dataclasses.replace(nothing(f"쓰레기로 정해진 분류({known['by']} {known['at'][5:10]})", known['at']), kind='known_junk')
            tried.append(est)
            return report(salvage if salvage and salvage.ex >= floor else est)
    m = fit.fresh(item.category) if item.rarity == 'Rare' and not extra else None
    guess = fit.estimate(m, [item])[0] if m else None
    if guess:
        tried.append(guess)
    try:
        if nodes:
            seen, search, left, doubt = _nodes(item, label, nodes)
        elif relic:
            seen, search, left = _relic(item, label)
        elif item.rarity == 'Rare' and item.category == 'map.tablet':
            seen, search, left, doubt = _tablet(item, label)
        elif item.rarity == 'Rare':
            seen, search, left = _rare(item, label, m)
        elif item.rarity == 'Unique' and item.identified and item.name and item.name != item.base:
            seen, search, left, doubt = _unique(item, label)
        elif item.rarity == 'Unique':
            return _unidentified(item, tried, report)
        else:
            search, left = _ask(q, label), ()
            seen = [search]
            if extra and item.rarity == 'Magic' and q.need and not search.full and not search.raw:
                fb = _ask(dataclasses.replace(q, need=()), label)
                seen.append(fb)
                if fb.full or fb.raw:
                    search, left = fb, ('특출난 베이스만',)
            if not search.full and extra and q.quality_min and q.quality_min > 21:      # 같은 품질의 것이 모자라면 품질이 넘치는 것 모두와 견준다. 낮은 쪽의 값이라 부풀지 않는다
                base_q = dataclasses.replace(q, need=() if left else q.need, quality_min=21)
                fb = _ask(base_q, label)
                seen.append(fb)
                if fb.full or not search.raw:
                    search = fb
        tried += [s.est for s in seen]
    except ToolError as e:
        bad, left = True, ()
        tried.append(dataclasses.replace(nothing(_why(e)), search=getattr(e, 'search', None)))
    est = search.est if search else None
    if est and est.ex is not None and guess and 'lack' not in m and max(est.ex, guess.ex) > 2 * min(est.ex, guess.ex):      # 어림과 찾은 값이 두 배 넘게 다르면 순위에는 못 쓴다. 앞의 모델의 어림은 지금 매물을 의심할 근거가 못 된다
        est = dataclasses.replace(est, enough=False, why=est.why + f'. 어림({guess.ex:.3g} ex)과 두 배 넘게 다름')
    if class_key and not extra and search and not unread and (search.junk and not search.stale or search.full and est.ex < floor):
        _mark(class_key, True, '검색', label)
    if est and (est.ex is not None or search.junk):
        if salvage and salvage.ex > (est.ex or 0) and (est.ex is not None or salvage.ex >= floor):
            return report(salvage, search.raw, left, keep=not bad)
        return report(est, search.raw, left, trash=search.junk, keep=not bad)
    if salvage and salvage.ex >= floor and not extra:      # 특출난 것은 견줄 매물이 없다고 부수라고 하지 않는다
        return report(salvage, keep=not bad)
    if guess:
        why = tried[-1].why if bad or est else '값을 크게 올리는 옵션이 없어 찾지 않음'
        return report(dataclasses.replace(guess, why=f'{why}. {guess.why}'), keep=not bad)
    return report(est or tried[-1] if tried else nothing('찾을 조건이 없음'), keep=not bad)


def _could_be(item):
    """이 베이스에서 나올 수 있는 유니크의 이름. PoB의 목록에 없는 것(관문파괴자)은 닌자 표에서 더한다"""
    names = [r.ko for r in gamedata.uniques(item.base)] if item.base else []
    try:
        seen = {r.name for r in ninja.unique_prices(base_en=item.base_en, corrupted=False).rows} if item.base_en else set()
    except ToolError:
        seen = set()
    return names + [r.ko for r in gamedata.names('Unique') if r.en in seen and r.ko not in names]


def _unidentified(item, tried, report):
    """안 감정한 고유: 나올 수 있는 것마다의 값. 하나뿐이면 그 값, 여럿이면 가장 비싼 것을 말하되 믿을 만하지는 않다. 특출난 것은 닌자를 쓰지 않고 조건으로 직접 묻는다."""
    extra = special(item)
    holes, qual = _special_cond(item)
    extra_kw = dict(corrupted=item.corrupted, sockets_min=holes, quality_min=qual) if extra else {}
    names = _could_be(item)
    if not names:
        s = _ask(query(base=item.base or item.name, rarity='unique', listed_within=WITHIN, **extra_kw), item.base or item.name)
        tried.append(s.est)
        return report(s.est, s.raw, trash=s.junk)
    table = {} if extra else {n: got[0] for n in names if not item.corrupted and (got := _ninja(n, item.base, item.base_en))}
    rest = [n for n in names if n not in table]
    each, asked = [], rest[:5]                  # 닌자가 모르는 것만 거래소에 묻는다
    for n in names:
        if n in table:
            each.append((n, table[n]))
        elif n in asked:
            if extra:
                try:
                    s = _ask(query(base=item.base, unique=n, rarity='any', listed_within=WITHIN, **extra_kw), n)
                    if not s.full and qual and qual > 21:
                        fb = _ask(query(base=item.base, unique=n, rarity='any', listed_within=WITHIN, corrupted=item.corrupted, sockets_min=holes, quality_min=21), n)
                        if fb.full or not s.raw:
                            s = fb
                    each.append((n, s.est))
                except ToolError as e:
                    each.append((n, nothing(_why(e))))
            else:
                ex, why = _unique_floor(item.base, n)
                each.append((n, PriceEstimate(kind='none' if ex is None else 'search', ex=ex, lo=ex, hi=ex, enough=ex is not None, n=0 if ex is None else NTH, at=base.now(), why=why or f'{n}의 셋째 값', search=_ready(_named(item.base, n), n))))
    text = ' · '.join(f'{n} {e.ex:.3g} ex' + ('(거래소)' if table and e.kind == 'search' else '') if e.ex is not None else f'{n} 모름({e.why})' for n, e in each) + (f' · 그 밖에 {len(rest) - 5}종' if len(rest) > 5 else '')
    known, top = [e.ex for _, e in each if e.ex is not None], max((e for _, e in each), key=lambda e: e.ex or 0)
    est = dataclasses.replace(top, lo=min(known, default=None), hi=max(known, default=None), enough=bool(known) and len(names) == 1, why=f"안 감정한 고유, {'닌자 기준 시세' if table else '나올 수 있는 것'}: {text}")
    tried += [e for _, e in each] if len(each) > 1 else []
    tried.append(est)
    return report(est, keep=not any(e.why.startswith(('거래소 한도', '찾지 못함')) for _, e in each))      # 못 물은 것이 있으면 저장하지 않는다(_why의 글)
