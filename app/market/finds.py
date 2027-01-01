"""매물 찾기, 번호가 붙은 검색 기록(finds/<번호>.json), 창고 채우기."""
import collections, hashlib, itertools, json, math, os, re, time
from dataclasses import replace
from app import base, gamedata
from app.base import ToolError, dto
from app.contracts import FindQuery, FindResult, GearGoal, Listing, Money, ReadySearch, StatNeed
from . import limit, query, site, store

AGAIN = 4                   # 일부만 온 검색을 상한을 낮춰 다시 찾는 횟수
FILL_N = 30
FILL_EVERY = 3 * 3600       # 같은 조건은 이 안에 다시 찾지 않는다


# ---- 검색 기록 ----

def _numbers():
    return sorted(int(f[:-5]) for f in os.listdir(base.var('finds', '')) if f.endswith('.json') and f[:-5].isdigit())


def _keep(r: FindResult, mark: bool) -> FindResult:
    """번호를 정해 적는다. mark = 방금 찾은 매물이라 어느 검색에서 왔는지도 적는다"""
    with base.locked(base.var('finds', 'no')):
        nos = _numbers()
        no = (nos[-1] if nos else 0) + 1
        r = replace(r, no=no, listings=tuple(replace(x, no=f'{no}.{i}', search=f'f{no}' if mark else x.search) for i, x in enumerate(r.listings, 1)))
        base.write(base.var('finds', f'{no}.json'), dto.dump(r))
    return r


def result(no: int) -> FindResult:
    try:
        with open(base.var('finds', f'{no}.json'), encoding='utf-8') as f:
            text = f.read()
    except FileNotFoundError:
        nos = _numbers()
        raise ToolError('not_found', f'검색 {no}이 기록에 없다. ' + (f'있는 것: {nos[0]}~{nos[-1]}' if nos else '아직 찾은 적이 없다')) from None
    d = json.loads(text)
    if 'v' not in d:
        from . import old
        return old.result(d, no)
    # note와 sums는 12-27에 더한 칸이라 그날 먼저 쓴 파일 몇에는 없다
    return dto.build(FindResult, {'note': None, **d, 'query': d['query'] and {'sums': [], **d['query']}})


def history(n: int = 20) -> list[FindResult]:
    """새것부터"""
    return [result(no) for no in reversed(_numbers()[-n:])]


def number(listings: list[Listing], note: str) -> FindResult:
    """창고에서 고른 매물에 번호를 붙인다"""
    if not listings:
        raise ToolError('bad_input', '번호를 붙일 매물이 없다')
    return _keep(FindResult(v=1, no=0, at=site.now(), query=None, total=len(listings), cut=False, first_is_cheapest=False, via='창고', via_why=None, url=listings[0].url, listings=tuple(listings), note=note or None), False)


# ---- 찾기 ----

def _ex(x):
    return x.price.ex if x.price and x.price.ex is not None else math.inf


def _find(q: FindQuery, again: int) -> FindResult:
    body = query.body(q)
    whole = query.url(body['query'])
    a = site.search(body, q.count, q.patient)
    got, gone, sure, cut = store.read_all(a.raws, a.at, whole, query.capped(q)), store.gone_of(a.raws), not (a.cut or a.missed), a.cut
    low = min(map(_ex, got), default=math.inf)
    while cut and again and low < math.inf and q.price_div is None and (site.saved() or limit.room('search' if a.via == '카카오' else 'search_pob', q.patient)):
        cap = round(low * 0.97, 3)                  # 우리 시세와 거래소의 환율이 조금 달라 넉넉히 내린다
        if cap <= (q.price_ex[0] or 0):
            sure = not a.missed
            break
        part = replace(q, price_ex=(q.price_ex[0], cap))
        try:
            b = site.search(query.body(part), q.count, q.patient)
        except ToolError as e:                      # 앞에서 받은 것은 살린다
            base.log('market', 'again_fail', code=e.code, error=e.say[:200])
            break
        more = store.read_all(b.raws, b.at, whole, True)
        got, gone, cut, again = more + got, gone + store.gone_of(b.raws), b.cut, again - 1
        sure, low = not (b.cut or b.missed), min([cap, *map(_ex, more)])      # 이 값 아래를 다 봤으면 0건이어도 앞에서 본 것이 최저가다
    got = sorted({x.id: x for x in got}.values(), key=_ex)[:q.count]      # 영어 이름마다 나눠 찾거나 상한을 낮춰 다시 찾아 합친 것일 수 있다
    r = _keep(FindResult(v=1, no=0, at=a.at, query=q, total=a.total, cut=a.cut, first_is_cheapest=sure, via=a.via, via_why=a.why, url=whole, listings=tuple(got), note=a.note), True)
    store.put(r.listings, gone)
    return r


def find(q: FindQuery) -> FindResult:
    return _find(q, AGAIN)


def _find_each(qs: list[FindQuery]) -> list[FindResult]:
    """차례로 찾는다. 도중에 한도에 걸리면 찾은 데까지 주고, 마지막 것의 note에 까닭을 적는다"""
    out = []
    for q in qs:
        try:
            out.append(find(q))
        except ToolError as e:
            if e.code != 'blocked' or not out:
                raise
            out[-1] = replace(out[-1], note=' · '.join(filter(None, [out[-1].note, f'뒤의 검색 {len(qs) - len(out)}번은 못 함: {e.say}'])))
            break
    return out


def find_tiers(q: FindQuery, bands: tuple[tuple[float | None, float | None], ...]) -> list[FindResult]:
    """디바인으로 올린 값대마다 하나"""
    if any(x is not None for x in q.price_ex):
        raise ToolError('bad_input', '값대로 나눠 찾을 때는 ex 값 한도를 함께 쓸 수 없다')
    base_note = q.note
    return _find_each([replace(q, price_div=b, note=f"{base_note} · {'~'.join('' if x is None else f'{x:g}' for x in b)} div".strip(' ·')) for b in bands])


# ---- 확정 목표 ----

def _slots(goal: GearGoal):
    """목표의 칸마다 (글, 그 가운데 하나면 되는 조건들). 아무 줄이나 되는 칸('*')은 찾을 조건이 없어 뺀다"""
    return [(text, gamedata.needs(text, goal.bases)) for text in goal.prefix + goal.suffix if text != '*']


def _short(item, slots):
    """아이템에서 못 채운 칸 수. 같은 글이 두 칸이면 서로 다른 옵션으로 채워야 한다"""
    have = [(s, abs(v or 0)) for x in item.lines for s, v in x.stats]
    used, bad = collections.defaultdict(set), 0
    for text, needs in slots:
        hit = next((s for s, v in have if s not in used[text] and any(s == n.stat.split('.', 1)[1] and (n.min or 0) <= v <= (math.inf if n.max is None else n.max) for n in needs)), None)
        used[text].add(hit) if hit else None
        bad += not hit
    return bad


def find_goal(goal: GearGoal, miss: int = 0, count: int = 10, max_ex: float | None = None, patient: bool = False) -> list[FindResult]:
    """확정 목표의 완성품. miss = 모자라도 되는 칸 수. 그만큼의 칸을 하나씩 빼고 찾아 검색이 여러 번이다. 뺀 칸은 note에 있다"""
    if not 0 <= miss <= 2:
        raise ToolError('bad_input', '모자라도 되는 칸은 0~2개다')
    slots, qs, asked = _slots(goal), [], set()
    if not slots:
        raise ToolError('bad_input', f'{goal.name}: 목표의 옵션이 아직 정해지지 않았다')
    fixed = gamedata.needs(goal.implicit, goal.bases) if goal.implicit else ()
    one = goal.bases[0] if len(goal.bases) == 1 else None
    category = None if one else gamedata.read_lines(goal.bases[0], []).category
    for drop in itertools.combinations(range(len(slots)), miss):
        use = [s for i, s in enumerate(slots) if i not in drop]
        need = fixed + tuple(n for _, ns in use if len(ns) == 1 for n in ns)
        texts = [t for t, ns in use if len(ns) > 1]
        some = tuple((texts.count(t), dict(use)[t]) for t in dict.fromkeys(texts))
        if (need, some) in asked:
            continue
        asked.add((need, some))
        note = f'목표 {goal.name}' + (' · 뺀 칸: ' + ', '.join(slots[i][0] for i in drop) if drop else '')
        qs.append(query.new(base=one, category=category, rarity='rare', need=need, some=some, corrupted=False, price_ex=(None, max_ex), count=count, patient=patient, note=note))
    # 거래소의 조건은 지났는데 옵션으로 읽으면 모자란 것(두 줄이 더해져 보인 값)과 다른 베이스는 뺀다. 번호는 그대로다
    return [replace(r, listings=tuple(x for x in r.listings if (one or x.item.base in goal.bases) and _short(x.item, slots) <= miss)) for r in _find_each(qs)]


# ---- 창고 채우기 ----

def fill(q: FindQuery) -> tuple[bool, str]:
    q = replace(q, count=FILL_N)
    key = hashlib.sha256(json.dumps(query.body(q)['query'], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]
    path = base.var('fill.json')

    def marks(change):
        with base.locked(path):
            try:
                with open(path, encoding='utf-8') as f:
                    m = json.load(f)
            except FileNotFoundError:
                m = {}
            m = {k: t for k, t in m.items() if time.time() - t < FILL_EVERY}
            found = key in m
            change(m)
            base.write(path, json.dumps(m))
            return found
    if marks(lambda m: m.setdefault(key, time.time())):      # 먼저 적고 찾는다. 두 프로세스가 같은 조건을 함께 찾지 않는다
        return False, f'{FILL_EVERY // 3600}시간 안에 찾음'
    try:
        r = _find(q, 0)
    except ToolError as e:
        marks(lambda m: m.pop(key, None))
        return False, str(e)
    except BaseException:
        marks(lambda m: m.pop(key, None))
        raise
    return True, f'{len(r.listings)}개 받음(검색 {r.no})'


# ---- 누르기만 하면 되는 검색 ----

def ready(q: FindQuery, label: str, expect: int | None = None) -> ReadySearch:
    return ReadySearch(label=label, command=query.command(q), url=query.url(query.body(q)['query']), query=q, expect=expect)


# ---- 비슷한 매물을 여는 주소 ----

LIKE_PART, LIKE_LOW = 2 / 3, 0.8      # 찾은 조건이 없는 매물: 옵션의 3분의 2 이상이, 저마다 지금 수치의 80% 이상


def _like(i) -> FindQuery | None:
    """아이템의 옵션으로 만든 조건. 고유는 이름으로, 나머지는 베이스와 등급으로 좁힌다. 한글 이름을 모르면 None"""
    korean = lambda s: bool(s) and not s.isascii()
    unique = i.rarity == 'Unique'
    if not korean(i.name if unique else i.base):
        return None
    have = {}
    for line in i.lines:
        if line.kind in ('implicit', 'rune', 'enchant') or line.hidden:
            continue
        for stat, v in line.stats:
            if query.known(f'explicit.{stat}'):
                have[stat] = v if v is None or have.get(stat) is None else have[stat] + v      # 거래소는 같은 옵션 두 줄을 더해서 본다
    needs = tuple(StatNeed(f'explicit.{s}', math.floor(v * LIKE_LOW * 10) / 10 if v and v > 0 else None, None, f'explicit.{s}') for s, v in have.items())
    rarity = {'Unique': 'unique', 'Rare': 'rare', 'Magic': 'magic', 'Normal': 'normal'}.get(i.rarity, 'any')
    return query.new(base=i.base if korean(i.base) else None, unique=i.name if unique else None, rarity=rarity, corrupted=None if i.corrupted else False,
                     some=((math.ceil(len(needs) * LIKE_PART), needs),) if needs else ())


def like_url(x: Listing) -> str | None:
    """이 매물을 찾을 때 쓴 조건으로 여는 검색. 판매자나 이름으로 찾은 것과 창고에서 꺼낸 것은 아이템의 옵션으로 만든다"""
    for no in filter(None, [x.no and x.no.split('.')[0], x.search[1:] if re.fullmatch(r'f\d+', x.search or '') else None]):
        try:
            r = result(int(no))
        except ToolError:                       # 12-30 전에 지워진 검색(그때까지는 최근 300개만 남겼다)
            continue
        if r.query and r.url and not r.query.seller and not r.query.name:
            return r.url
    q = _like(x.item)
    return query.url(query.body(q)['query']) if q else None


# ---- 매물 하나 ----

def refresh(xs: list[Listing], patient: bool = False) -> list[Listing]:
    """번호로 다시 받아 남아 있는지와 지금 값을 채운다. 물음의 답이 없는 것은 alive=None"""
    raws = site.fetch(list(dict.fromkeys(x.id for x in xs)), patient)
    now, gone = {x.id: x for x in store.read_all(raws, site.now())}, set(store.gone_of(raws))
    out = []
    for x in xs:
        n = now.get(x.id)
        out.append(replace(n, no=x.no, capped=x.capped, search=x.search, url=n.url or x.url) if n else replace(x, alive=False if x.id in gone else None))
    store.put([x for x in out if x.id in now], list(gone))
    return out


def _latest(x: Listing) -> Listing:
    """검색 기록의 매물을 그 뒤에 본 것으로 바꾼다. 지금 있는지는 모르므로 alive는 False(사라진 것을 봤다)나 None이다. ex는 지금 시세로 셈한다"""
    y = store.get([x.id]).get(x.id)
    if y and y.seen_at > x.seen_at:
        return replace(y, no=x.no, capped=x.capped, search=x.search, url=y.url or x.url)
    price = x.price and (store.money(x.price.amount, x.price.currency) if x.price.currency else x.price)
    return replace(x, alive=False if y and y.alive is False else None, price=price, url=query.item_url(x.item, x.seller, x.url))      # 옛 기록에는 옛 방식의 주소가 적혀 있다


def saved(ref: str) -> Listing:
    """저장된 매물. '1328.1'이나 거래소의 매물 id(앞부분만도 됨)"""
    if m := re.fullmatch(r'(\d{1,9})\.(\d+)', ref.strip()):
        r = result(int(m[1]))
        if not 1 <= int(m[2]) <= len(r.listings):
            raise ToolError('not_found', f'검색 {m[1]}에는 매물이 {len(r.listings)}개다: {ref}')
        return _latest(r.listings[int(m[2]) - 1])
    ids = [r['id'] for r in store.rows('id>=? AND id<?', (ref, ref + 'g'))] if re.fullmatch(r'[0-9a-f]{8,64}', ref) else []
    if len(ids) != 1:
        raise ToolError('not_found', f'그런 매물이 없다: {ref}. 1328.1처럼 검색 번호와 차례를 적거나 거래소의 매물 id를 준다')
    return store.get(ids)[ids[0]]


def listing(ref: str) -> Listing:
    """저장된 매물 가운데 가장 늦게 본 것. 거래소에 묻지 않는다(사용자 12-30 '한번 받은 매물은 평생 활용 가능'). 언제 본 값인지는 seen_at, 다시 묻는 것은 recheck"""
    return saved(ref)


def recheck(refs: list[str]) -> list[Listing]:
    """아직 있는지와 지금 값을 한꺼번에 다시 받아 적는다. 못 물은 것(한도 등)은 alive=None"""
    xs = [saved(r) for r in refs]
    try:
        return refresh(xs)
    except ToolError as e:
        base.log('market', 'recheck_fail', code=e.code, error=e.say[:200])
        return [replace(x, alive=None) for x in xs]
