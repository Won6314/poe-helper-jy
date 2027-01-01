"""FindQuery와 거래소의 검색문, 주소, 명령 사이를 옮긴다. 거래소에 묻지 않는다."""
import base64, collections, functools, gzip, itertools, json, math, re, shlex, urllib.parse, zlib
from app import base, gamedata
from app.base import ToolError
from app.contracts import FindQuery, StatNeed

FRACTURED, CRAFTED = 'pseudo.pseudo_number_of_fractured_mods', 'pseudo.pseudo_number_of_crafted_mods'
MISC = (('corrupted', 'corrupted'), ('desecrated', 'desecrated'))          # FindQuery의 칸, 거래소의 이름
HAS = (('fractured', FRACTURED, 'fractured_item'), ('crafted', CRAFTED, 'crafted'))      # 없는 것은 '그런 옵션이 1개 이상'을 빼서 찾는다(지금까지 쓰던 검색문)
PROPS = {'젬 레벨': 'gem_level', '지역 레벨': 'area_level'}
DEFENCE = {'방어도': 'ar', '회피': 'ev', '에너지 보호막': 'es'}
FLAGS = {'gem-level': '젬 레벨', 'area-level': '지역 레벨', 'ar': '방어도', 'ev': '회피', 'es': '에너지 보호막'}      # poe find의 선택 → props_min의 열쇠
WITHIN = ('1hour', '3hours', '12hours', '1day', '3days', '1week', '2weeks', '1month', '2months')
RARITY = ('any', 'nonunique', 'rare', 'magic', 'normal', 'unique')
PAGE, MOST = 50, 200         # 거래소가 검색 한 번에 주는 번호의 수(01-01), 한 물음에 이어 받는 수


def new(**kw):
    """안 적은 칸은 '안 가림'인 FindQuery"""
    return FindQuery(**{**dict(base=None, category=None, unique=None, name=None, seller=None, rarity='any' if kw.get('seller') else 'nonunique', need=(), some=(), without=(), ilvl=(None, None),
                               corrupted=None, desecrated=None, fractured=None, crafted=None, sockets_min=None, quality_min=None, armour_only=False, listed_within=None,
                               price_ex=(None, None), price_div=None, count=10, patient=False, note='', props_min={}, sums=()), **kw})


def _num(x):
    return int(x) if x == int(x) else x


def _span(lo, hi):
    return {k: _num(v) for k, v in (('min', lo), ('max', hi)) if v is not None}


def _filters(needs):
    return [{'id': n.stat, **({'value': v} if (v := _span(n.min, n.max)) else {})} for n in needs]


def _bad(say):
    raise ToolError('bad_input', say)


def _check(q):
    if not (q.base or q.category or q.unique or q.name or q.seller):
        _bad('베이스, 종류, 고유 이름, 이름, 판매자 가운데 하나는 있어야 한다')
    if not 1 <= q.count <= MOST:
        _bad(f'받을 매물 수는 1~{MOST}이다: {q.count}')
    if q.rarity not in RARITY:
        _bad(f'등급은 {", ".join(RARITY)}: {q.rarity}')
    if q.listed_within and q.listed_within not in WITHIN:
        _bad(f'올린 때는 {", ".join(WITHIN)}: {q.listed_within}')
    if q.price_div is not None and any(x is not None for x in q.price_ex):
        _bad('ex 값 한도와 디바인 값대는 함께 쓸 수 없다')
    for lo, hi in (q.price_ex, q.price_div or (None, None), q.ilvl):
        if any(x is not None and not (math.isfinite(x) and x >= 0) for x in (lo, hi)) or lo is not None and hi is not None and lo > hi:
            _bad(f'하한과 상한은 0 이상이고 하한이 더 클 수 없다: {lo}~{hi}')
    if (k := next((k for k in q.props_min if k not in PROPS and k not in DEFENCE), None)):
        _bad(f'모르는 수치: {k}. 쓸 수 있는 것: {", ".join([*PROPS, *DEFENCE])}')
    if q.armour_only and ('회피' in q.props_min or '에너지 보호막' in q.props_min):
        _bad('방어도만 있는 장비를 찾으면서 회피나 에너지 보호막의 하한을 줄 수 없다')
    if any(not xs for _, xs in q.sums):
        _bad('합의 하한에는 더할 옵션이 있어야 한다')


def capped(q):
    """값 한도를 건 검색인가"""
    return any(x is not None for x in (*q.price_ex, *(q.price_div or ())))


def body(q: FindQuery) -> dict:
    """거래소 검색문(한글). 화폐 조건은 걸지 않고 싼 순으로 받는다. 걸면 다른 화폐로 올린 매물이 빠진다"""
    _check(q)
    stats = [{'type': 'and', 'filters': _filters(q.need)}] + [{'type': 'count', 'value': {'min': n}, 'filters': _filters(xs)} for n, xs in q.some]
    stats += [{'type': 'weight', 'value': {'min': _num(low)}, 'filters': [{'id': stat, 'value': {'weight': _num(w)}} for stat, w in xs]} for low, xs in q.sums]
    tf = {} if q.rarity == 'any' else {'rarity': {'option': q.rarity}}
    if q.category:
        tf['category'] = {'option': q.category}
    if v := _span(*q.ilvl):
        tf['ilvl'] = v
    if q.quality_min:
        tf['quality'] = {'min': q.quality_min}
    eq = {'ar': {'min': 1}, 'ev': {'max': 0}, 'es': {'max': 0}} if q.armour_only else {}
    eq.update({DEFENCE[k]: {'min': _num(v)} for k, v in q.props_min.items() if k in DEFENCE})
    if q.sockets_min:
        eq['rune_sockets'] = {'min': q.sockets_min}
    misc = {name: {'option': str(getattr(q, k)).lower()} for k, name in MISC if getattr(q, k) is not None}
    misc.update({name: {'option': 'true'} for k, _, name in HAS if getattr(q, k)})
    misc.update({PROPS[k]: {'min': _num(v)} for k, v in q.props_min.items() if k in PROPS})
    no = _filters(q.without) + [{'id': stat, 'value': {'min': 1}} for k, stat, _ in HAS if getattr(q, k) is False]
    if no:
        stats.append({'type': 'not', 'filters': no})
    tr = {}
    if q.listed_within:
        tr['indexed'] = {'option': q.listed_within}
    if q.seller:
        tr['account'] = {'input': q.seller}
    if q.price_div is not None:
        tr['price'] = {'option': 'divine', **_span(*q.price_div)}
    elif v := _span(*q.price_ex):
        tr['price'] = v
    f = {'type_filters': {'filters': tf}, **{k: {'filters': v} for k, v in (('equipment_filters', eq), ('misc_filters', misc), ('trade_filters', tr)) if v}}
    x = {'status': {'option': 'any' if q.seller else 'securable'}, 'stats': stats, 'filters': f, **{k: v for k, v in (('term', q.name), ('name', q.unique), ('type', q.base)) if v}}
    return {'query': x, 'sort': {'price': 'asc'}}


def same(q: FindQuery) -> str:
    """거래소가 같은 검색으로 보는 조건이면 같은 글. 옵션을 적은 차례와 낱말은 상관없다"""
    x, flat = body(q)['query'], lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False)
    return flat({**x, 'stats': sorted(({**g, 'filters': sorted(g['filters'], key=flat)} for g in x['stats']), key=flat)})


def parse(x: dict, count: int = 10, note: str = '') -> FindQuery:
    """검색문 -> FindQuery. 저장된 옛 검색을 읽을 때 쓴다. FindQuery로 못 옮기는 조건이 있으면 ValueError"""
    left = {k: dict(v.get('filters') or {}) for k, v in (x.get('filters') or {}).items()}
    get = lambda g, k, part=None: (lambda v: v if v is None or part is None else v.get(part))(left.get(g, {}).pop(k, None))
    span = lambda v: (v.get('min'), v.get('max')) if v else (None, None)
    flag = lambda k: {'true': True, 'false': False, None: None}[get('misc_filters', k, 'option')]
    needs = lambda g: tuple(StatNeed(f['id'], *span(f.get('value')), f['id']) for f in g.get('filters') or [] if not f.get('disabled'))
    need, some, sums, without, off = (), [], [], (), {}
    for g in x.get('stats') or []:
        if g['type'] == 'and':
            need += needs(g)
        elif g['type'] == 'count' and set(g['value']) == {'min'}:
            some.append((int(g['value']['min']), needs(g)))
        elif g['type'] == 'weight' and set(g['value']) == {'min'}:
            sums.append((g['value']['min'], tuple((f['id'], f['value']['weight']) for f in g['filters'])))
        elif g['type'] == 'not':
            without += needs(g)
        else:
            raise ValueError(f"옮길 수 없는 묶음: {g['type']}")
    for k, stat, _ in HAS:
        if any((n.stat, n.min, n.max) == (stat, 1, None) for n in without):
            off[k], without = False, tuple(n for n in without if n.stat != stat)
    eq = {k: get('equipment_filters', k) for k in ('ar', 'ev', 'es')}
    pure = eq['ev'] == eq['es'] == {'max': 0} and set(eq['ar'] or ()) == {'min'}
    low = {k: eq[name]['min'] for k, name in DEFENCE.items() if eq[name] and set(eq[name]) == {'min'} and not (pure and eq[name]['min'] == 1)}
    if not pure and any(eq[name] and k not in low for k, name in DEFENCE.items()):
        raise ValueError(f'옮길 수 없는 방어 조건: {eq}')
    price = get('trade_filters', 'price')
    div = price and price.get('option')
    if div not in (None, 'divine'):
        raise ValueError(f'옮길 수 없는 값 조건: {price}')
    q = new(base=x.get('type'), unique=x.get('name'), name=x.get('term'), rarity=get('type_filters', 'rarity', 'option') or 'any', category=get('type_filters', 'category', 'option'),
            seller=get('trade_filters', 'account', 'input'), need=need, some=tuple(some), without=without, ilvl=span(get('type_filters', 'ilvl')),
            corrupted=flag('corrupted'), desecrated=flag('desecrated'), fractured=flag('fractured_item') or off.get('fractured'), crafted=flag('crafted') or off.get('crafted'),
            sockets_min=get('equipment_filters', 'rune_sockets', 'min'), quality_min=get('type_filters', 'quality', 'min'), armour_only=pure, sums=tuple(sums),
            listed_within=get('trade_filters', 'indexed', 'option'), price_ex=(None, None) if div else span(price), price_div=span(price) if div else None,
            props_min={k: v['min'] for k, name in PROPS.items() if (v := get('misc_filters', name))} | low, count=count, note=note)
    if rest := {k: v for k, v in left.items() if v}:
        raise ValueError(f'옮길 수 없는 조건: {rest}')
    return q


# ---- 주소. 거래소의 검색 번호는 검색문 자체를 gzip으로 누른 글이라 묻지 않고 만든다(서버가 주는 번호와 바이트까지 같다) ----

def encode(x: dict) -> str:
    raw = json.dumps(x, separators=(',', ':'), ensure_ascii=False).encode()
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    g = b'\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03' + c.compress(raw) + c.flush() + zlib.crc32(raw).to_bytes(4, 'little') + (len(raw) & 0xffffffff).to_bytes(4, 'little')
    return base64.urlsafe_b64encode(g).decode().rstrip('=')


def decode(qid: str) -> dict:
    return json.loads(gzip.decompress(base64.urlsafe_b64decode(qid + '=' * (-len(qid) % 4))))


def url(x: dict) -> str:
    return f"{base.config().kakao['site']}/{urllib.parse.quote(base.config().league)}/{encode(x)}"


def known(stat):
    """거래소에 그 번호의 옵션이 있나"""
    try:
        return bool(gamedata.stats(stat))
    except ToolError:
        return False


EXACT_MAX = 9      # 로그인하지 않은 카카오는 옵션 10줄이면 '너무 복잡합니다'로 거절한다(12-30에 9줄은 됨)


def _exact(v):
    """그 수치만. 소수는 화면에서 반올림한 것일 수 있어 조금 넓힌다"""
    return (v, v) if v is None or v == int(v) else (round(v - 0.05, 2), round(v + 0.05, 2))


def exact(item) -> FindQuery | None:
    """이 물건과 베이스(고유는 이름까지), 아이템 레벨, 모든 옵션의 수치가 똑같은 것만 찾는 조건(사용자 12-30 '정확히 옵션 딱맞는것만'). 한글 이름을 모르거나 걸 옵션이 없으면 None"""
    korean = lambda s: bool(s) and not s.isascii()                          # 한글 화면은 영어 이름을 못 찾는다
    have = {}
    for line in item.lines:
        if line.kind == 'rune' or line.hidden:                              # 룬은 바꿔 끼울 수 있다
            continue
        for stat, v in line.stats:
            k = f"{line.kind if line.kind in ('implicit', 'enchant') else 'explicit'}.{stat}"      # 분열, 훼손, 제작도 explicit으로 찾아진다
            if known(k):                                                    # 거래소에 없는 줄만 뺀다
                have[k] = v if v is None or have.get(k) is None else have[k] + v      # 거래소는 같은 옵션 두 줄을 더해서 본다
    unique = item.rarity == 'Unique'
    if not korean(item.base) or not (korean(item.name) if unique else have):
        return None
    rarity = {'Unique': 'unique', 'Rare': 'rare', 'Magic': 'magic', 'Normal': 'normal'}.get(item.rarity, 'any')
    first = sorted(have.items(), key=lambda x: (('explicit', 'enchant', 'implicit').index(x[0].split('.')[0]), x[1] is None))[:EXACT_MAX]      # 매물마다 다른 줄부터. 고정 옵션은 같은 베이스면 거의 같다
    return new(base=item.base, unique=item.name if unique else None, rarity=rarity, ilvl=(item.ilvl, item.ilvl), corrupted=item.corrupted, need=tuple(StatNeed(k, *_exact(v), k) for k, v in first))


def item_url(item, seller, whole: str) -> str:
    """그 물건만 나오는 주소. 옵션으로 못 만들면 판매자와 이름이나 베이스로, 그것도 모르면 검색 전체의 주소"""
    if q := exact(item):
        return url({**body(q)['query'], 'status': {'option': 'any'}})
    who = {'trade_filters': {'filters': {'account': {'input': seller}}}}
    stats = [{'type': 'and', 'filters': []}]                                # 비어 있어도 없으면 거래소 화면이 조건을 못 읽는다
    if seller and item.name and not item.name.isascii():
        return url({'status': {'option': 'any'}, 'stats': stats, 'filters': who, 'term': item.name})
    if seller and item.base:
        return url({'status': {'option': 'securable'}, 'stats': stats, 'filters': who, 'type': item.base})
    return whole


# ---- 명령 ----

def _words(needs):
    def word(n):
        s = n.label if n.label and n.label != n.stat else n.stat + (':' + '~'.join('' if x is None else f'{x:g}' for x in (n.min, n.max)).rstrip('~') if (n.min, n.max) != (None, None) else '')
        return f'"{s}"' if re.search(r'\s', s) else s
    return ' '.join(map(word, needs))


def _range(lo, hi):
    return ('' if lo is None else f'{lo:g}') + ('' if lo == hi else '~' + ('' if hi is None else f'{hi:g}'))


def command(q: FindQuery) -> str:
    """그대로 붙여 쓰는 poe find 한 줄"""
    a = []
    put = lambda k, v: a.extend((k, str(v))) if v not in (None, '') else None
    put('--base', q.base), put('--cat', q.category), put('--unique', q.unique), put('--name', q.name), put('--seller', q.seller)
    if q.rarity != ('unique' if q.unique else 'any' if q.seller else 'nonunique'):
        put('--rarity', q.rarity)
    put('--need', _words(q.need)), put('--not', _words(q.without))
    for n, xs in q.some:
        put('--any', f'{n}: {_words(xs)}')
    if q.ilvl != (None, None):
        put('--ilvl', _range(*q.ilvl) if q.ilvl[0] != q.ilvl[1] else f'{q.ilvl[0]}~{q.ilvl[1]}')
    a += [f"--{'' if getattr(q, k) else 'un'}{k}" for k in ('corrupted', 'desecrated', 'fractured', 'crafted') if getattr(q, k) is not None]
    put('--sockets', q.sockets_min), put('--quality', q.quality_min), put('--recent', q.listed_within)
    for low, xs in q.sums:
        put('--sum', f'{low:g}: ' + ' '.join(f'{stat}*{w:g}' for stat, w in xs))
    for flag, k in FLAGS.items():
        put('--' + flag, q.props_min.get(k) and f'{q.props_min[k]:g}')
    put('--min-ex', q.price_ex[0]), put('--max-ex', q.price_ex[1])
    if q.price_div:
        put('--div', '~'.join('' if x is None else f'{x:g}' for x in q.price_div))
    a += ['--pure-ar'] * q.armour_only + ['--wait'] * q.patient
    if q.count != 10:
        put('--n', q.count)
    return 'poe find ' + ' '.join(map(shlex.quote, a))


# ---- 게임에 있을 수 있는 조건인가. 확실히 없는 것만 말하고, 자료가 없거나 다른 길이 있으면 말하지 않는다 ----

AFFIX = ('explicit', 'fractured', 'desecrated', 'crafted')      # 거래소의 explicit은 접두와 접미만 더해 본다. 고정 옵션, 타락 인챈트, 룬은 번호가 따로다
# 한 줄의 수치가 등급의 최대치보다 커지는 길을 모두 겹친 배수. 수치는 craft_pools.json(PoB)과 craft_rules.json
SPREAD = 1.22                       # 성화가 저마다 0.78~1.22배로 바꾼다. 타락이 바꾸는 폭은 자료가 없어 같다고 본다
RESIST = 1 + 0.30 * SPREAD          # 군왕의 합금: 저항 옵션 규모 20~30%
SUFFIX = 1 + 0.60 * SPREAD          # 주얼의 접두어·접미어 효과 40~60%
MOLTEN = 1 + 0.40 * SPREAD          # 파괴 룬의 무기: 원소와 그 원소의 규모 20%씩, 속도와 치명타는 30%
GROWN = {'accessory.ring': 1.7 * RESIST, 'accessory.amulet': 1.7 * RESIST, 'accessory.belt': RESIST, 'jewel': 1.2 * SUFFIX, 'weapon': MOLTEN}      # 기폭제 품질: 균열 반지 40 + 균열의 에센스 20 + 주입기 10, 주얼은 20
CHEST = 'armour.chest'              # 메드베드의 보살핌을 박은 갑옷에는 '영혼' 옵션이 더 붙는데, 거의 모든 옵션과 겹친다
# 옵션표(craft_options)에 없는 길로 더 크게, 또는 다른 묶음으로 붙는 옵션: 시간술·광폭화·부패·지정사수 룬(PoB의 …Influence), 창세의 나무(Genesis…), 카오스로 바뀐 것(Converted…). 이것은 판단하지 않는다
UNSURE = {'armour.boots': ('stat_258119672', 'stat_924253255', 'stat_3377888098', 'stat_2250533757'), 'armour.helmet': ('stat_3143918757',),
          'armour.gloves': ('stat_1303248024', 'stat_1829102168', 'stat_587431675', 'stat_2557965901'), 'accessory.amulet': ('stat_458438597',),
          'accessory.ring': ('stat_2974417149', 'stat_2074866941', 'stat_3482326075', 'stat_1691403182', 'stat_124131830', 'stat_458438597'),
          'accessory.belt': ('stat_789117908', 'stat_458438597', 'stat_2162097452'), 'weapon.staff': ('stat_3398787959',), 'weapon.wand': ('stat_3398787959',)}


@functools.lru_cache(None)
def _rolls(base):
    """{옵션: {(쪽, 묶음): 한 줄의 최대}}, {한 줄에 함께 든 옵션 둘}"""
    tops, pairs = collections.defaultdict(dict), set()
    category = gamedata.read_lines(base, []).category
    more = SPREAD * GROWN.get(category, GROWN.get(category.split('.')[0], 1))
    for o in gamedata.craft_options(base):
        for stat, _, hi in o.ranges:
            if stat not in UNSURE.get(category, ()):
                tops[stat][o.side, o.group] = max(tops[stat].get((o.side, o.group), 0), hi)
        pairs |= {frozenset(x) for x in itertools.combinations([s for s, *_ in o.ranges], 2)}
    for v in tops.values() if category == CHEST else ():
        v[None, '영혼'] = math.inf
    return dict(tops), pairs, more


def _bases(q):
    """조건에 맞는 베이스마다의 옵션표. 고유가 섞이거나 옵션표가 없으면 ()"""
    if q.rarity in ('any', 'unique') or q.unique or not (q.base or q.category):
        return ()
    try:
        return tuple(map(_rolls, (q.base,) if q.base else gamedata.bases(q.category)))
    except ToolError:
        return ()


@functools.lru_cache(None)
def _name(sid):
    try:
        return next((r for r in gamedata.stats(sid) if r.stat == sid), None)
    except ToolError:
        return None


@functools.lru_cache(None)
def _twin(sid):
    """'(특정)'만 다른 옵션. 없으면 None"""
    if not (mine := _name(sid)):
        return None
    want = mine.en.replace(' (Local)', '') if '(Local)' in mine.en else mine.en + ' (Local)'
    try:
        return next((r for r in gamedata.stats(want) if r.en == want and r.stat.startswith('explicit.')), None)
    except ToolError:
        return None


def _stat(n):
    kind, _, stat = n.stat.partition('.')
    return stat if kind in AFFIX else None


def _alone(n, rolls, where):
    """그 조건 하나가 안 되는 까닭 (말, 고치는 법) | None"""
    stat = _stat(n)
    have = [(sum(t[stat].values()), more) for t, _, more in rolls if stat in t]
    if stat and not have:
        twin = _twin('explicit.' + stat)
        if twin and stat not in itertools.chain(*UNSURE.values()) and any(twin.stat.split('.', 1)[1] in t for t, *_ in rolls):
            word = twin.word or ''.join((twin.ko or twin.en).replace('#%', '').replace('#', '').split())
            return f"{where}에는 '{_name('explicit.' + stat).ko}' 옵션이 안 붙고 '{twin.ko}' 옵션만 붙는다({n.label})", f"'{word}{'' if n.min is None else f'{n.min:g}'}'로 적는다"
    if have and n.min is not None and n.min > max(top * more or math.inf for top, more in have):      # 최대가 0이면 수치의 자료가 없는 것이다
        top, most = max(t for t, _ in have), max(t * m for t, m in have)
        return f"{where}의 '{_name('explicit.' + stat).ko}' 옵션은 최대 {top:g}이고, 품질과 성화로 키워도 {math.floor(most):g}까지다({n.label})", '하한을 낮춘다'
    return None


def _together(a, b, rolls, where):
    """두 조건이 어느 베이스에서도 한 아이템에 함께 못 붙는 까닭 | None"""
    x, y = _stat(a), _stat(b)
    if not x or not y or x == y or not all(x in t and y in t and len(t[x]) == 1 and t[x].keys() == t[y].keys() and frozenset((x, y)) not in pairs for t, pairs, _ in rolls):
        return None
    return f'{where}의 {a.label} · {b.label}: 같은 묶음이라 한 아이템에 함께 못 붙는다', '둘 가운데 하나만 적는다. 어느 쪽이든 되면 --any "1: …"로 적는다'


def impossible(q) -> ToolError | None:
    """있을 수 없는 조건이면 그 까닭. 아니거나 모르면 None"""
    if not (rolls := _bases(q)):
        return None
    where = q.base or q.category
    why = next(filter(None, [_alone(n, rolls, where) for n in q.need] + [_together(a, b, rolls, where) for a, b in itertools.combinations(q.need, 2)]), None)
    for k, xs in q.some:
        bad = [w for n in xs if (w := _alone(n, rolls, where))]
        why = why or (bad[0] if len(xs) - len(bad) < k else None)
    return ToolError('bad_input', *why) if why else None
