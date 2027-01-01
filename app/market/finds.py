"""매물 찾기, 번호가 붙은 검색 기록(finds/<번호>.json), 창고 채우기."""
import collections, datetime, hashlib, itertools, json, math, os, re, time
from dataclasses import replace
from app import base, gamedata
from app.base import ToolError, dto
from app.contracts import FindQuery, FindResult, GearGoal, Listing, Money, ReadySearch, StatNeed
from . import limit, match, query, site, store

AGAIN = 4                   # 일부만 온 검색을 상한을 낮춰 다시 찾는 횟수
FILL_N = 30
FILL_EVERY = 3 * 3600       # 같은 조건은 이 안에 다시 찾지 않는다
SAME_MIN = 10               # 훑어보는 찾기(browse)는 같은 조건이면 이만큼 앞의 답을 그대로 준다
MANY = 24                   # 합친 목표 검색의 묶음에 거는 옵션 줄의 수. 거래소가 네 묶음에 24줄은 받았고(검색 2371) 36줄은 너무 복잡하다고 거절했다(01-01)
STORED_H = 24               # 훑어보는 찾기는 창고에서 이 안에 본 매물을 다시 받지 않는다(사용자 01-01)
COLLECT = 50                # 모아 받는 수의 기본. 검색 한 번이 주는 만큼이다
SHELF_H = 72                # 창고에서 고를 때(--stock) 이보다 오래된 값은 보지 않는다
WIDE = 200                  # 맞는 것이 이보다 많으면 앞쪽은 싼 쓰레기일 수 있다고 말한다
NEAR = 0.97                 # 값을 옮겨 다시 물을 때 겹치게 묻는 만큼
ENOUGH = 0.9                # 이만큼 모았으면 나머지를 채우려고 검색을 더 쓰지 않는다
OFF = 1.2                   # 거래소의 차례와 값이 이만큼 넘게 어긋나면 값이 바뀐 것으로 본다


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


def off(xs: list[Listing]) -> set[str]:
    """거래소의 차례(싼 순)와 값이 어긋나는 매물의 번호. 차례가 맞는 가장 긴 줄에 못 드는 것이다. 환율이 거래소와 조금 달라 OFF배까지는 봐준다. 값을 모르는 것은 말하지 않는다"""
    xs, runs = [x for x in xs if _ex(x) < math.inf], []
    for x in xs:
        runs.append(max((r for r in runs if _ex(r[-1]) <= _ex(x) * OFF), key=len, default=[]) + [x])
    return {x.id for x in xs} - {x.id for x in max(runs, key=len, default=[])}


def _rows(a, have, whole, capped):
    """답 하나 -> ([(매물, 차례를 정하는 값)], 이어 물을 값 | None). have = 다시 받지 않은 저장된 매물. 차례가 어긋난 저장된 값은 앞의 것의 값으로 줄을 세운다.
    이어 물을 값은 거래소가 줄 수 있는 만큼 꽉 채워 준 줄의 마지막 값이다. 줄이 여럿이면(영어 이름마다 하나) 가장 싼 쪽"""
    new = store.read_all(a.raws, a.at, whole, capped)
    fresh, out, ends = {x.id: x for x in new}, [], []
    for run in a.runs:
        xs = [fresh.get(i) or replace(have[i], alive=True, capped=capped, url=have[i].url or whole) for i in run if i in fresh or i in have and i not in a.raws]
        wrong = off(xs) - fresh.keys()
        at = next((_ex(x) for x in xs if x.id not in wrong and _ex(x) < math.inf), math.inf)
        for x in xs:
            key = at if x.id in wrong else _ex(x)
            at = key if key < math.inf else at
            out.append((x, key))
        ends += [at] if len(run) >= query.PAGE else []
    return out if a.runs else [(x, _ex(x)) for x in new], min(ends, default=None)


def find(q: FindQuery, again: int = AGAIN, done=None, stored: bool = False) -> FindResult:
    """늘 거래소에 새로 묻는다. 값을 매기는 것은 이것만 쓴다. again = 일부만 온 답이면 상한을 낮춰 몇 번까지 다시 찾나. done(받은 매물들, 찾은 때)이 참이면 일부만 왔어도 더 찾지 않는다.
    stored는 browse만 켠다: 거래소가 준 번호 가운데 창고에서 STORED_H 안에 본 것은 다시 받지 않는다(그 매물의 seen_at은 그때 그대로다).
    count가 거래소가 한 번에 주는 수를 넘으면 마지막 값부터 이어 묻는다"""
    if no := query.impossible(q):                   # 한도를 잡기 전에
        raise no
    whole = query.url(query.body(q)['query'])
    rows = {}                                       # 매물 번호 → (매물, 차례를 정하는 값). 이어 받을 때만 쓴다

    def ask(part):
        have = {i: x for i, (x, _) in rows.items()}      # 이번에 이미 받은 것

        def pick(ids):
            have.update(store.recent([i for i in ids if i not in have], STORED_H) if stored else {})
            new = [i for i in ids if i not in have]
            odd = off([have[i] for i in ids if i in have])
            return new + [i for i in ids if i in odd][:-len(new) % 10]      # 어차피 보내는 받기(10개씩)의 빈자리에만
        a = site.search(query.body(part), min(part.count, query.PAGE), part.patient, *([pick] if stored or rows else []))
        return a, *_rows(a, have, whole, query.capped(part))
    a, got, end = ask(q)
    gone, sure, cut, note = store.gone_of(a.raws), not (a.cut or a.missed), a.cut, a.note
    low = min((k for _, k in got), default=math.inf)
    while cut and again and low < math.inf and q.price_div is None and not (done and done([x for x, _ in got], a.at)) and (site.saved() or limit.room('search' if a.via == '카카오' else 'search_pob', q.patient)):
        cap = round(low * NEAR, 3)                  # 우리 시세와 거래소의 환율이 조금 달라 넉넉히 내린다
        if cap <= (q.price_ex[0] or 0):
            sure = not a.missed
            break
        try:
            b, more, last = ask(replace(q, price_ex=(q.price_ex[0], cap)))
        except ToolError as e:                      # 앞에서 받은 것은 살린다
            base.log('market', 'again_fail', code=e.code, error=e.say[:200])
            break
        got, gone, cut, again, end = more + got, gone + store.gone_of(b.raws), b.cut, again - 1, cap if last is None else last
        sure, low = not (b.cut or b.missed), min([cap, *(k for _, k in more)])      # 이 값 아래를 다 봤으면 0건이어도 앞에서 본 것이 최저가다
    rows.update({x.id: (x, k) for x, k in got})
    unit = 1 if q.price_div is None else (d := store.money(1, 'divine')) and d.ex
    while q.count > query.PAGE and len(rows) < q.count * ENOUGH and unit and end is not None and end < math.inf:
        low, high = q.price_ex if q.price_div is None else q.price_div
        span = (max(low or 0, round(end / unit * NEAR, 3)), high)
        try:
            b, more, end = ask(replace(q, **{'price_ex' if q.price_div is None else 'price_div': span}))
        except ToolError as e:
            base.log('market', 'more_fail', code=e.code, error=e.say[:200])
            note = f'{len(rows)}개까지만 모음: {e.say}'
            break
        gone, note = gone + store.gone_of(b.raws), note or b.note
        if not (new := {x.id: (x, k) for x, k in more if x.id not in rows}):
            note = note or f'{len(rows)}개까지만 모음: 값이 비슷한 매물이 한 번에 받는 {query.PAGE}개보다 많아 그 뒤를 이어 묻지 못했다. 조건을 좁히거나 값의 아래 한도를 올린다'
            break
        rows.update(new)
    got = [x for x, _ in sorted(rows.values(), key=lambda r: r[1])[:q.count]]      # 영어 이름마다 나눠 찾거나 값을 옮겨 다시 찾아 합친 것일 수 있다
    r = _keep(FindResult(v=1, no=0, at=a.at, query=q, total=a.total, cut=a.cut, first_is_cheapest=sure, via=a.via, via_why=a.why, url=whole, listings=tuple(got), note=note), True)
    store.put([x for x in r.listings if x.seen_at >= r.at], gone)      # 저장된 것은 다시 적지 않는다. 본 때가 그대로여야 STORED_H가 지나면 새로 받는다
    return r


def _before(q: FindQuery) -> FindResult | None:
    """SAME_MIN 안에 같은 조건으로 끝까지 받은 답. 덜 받은 답(note가 있다)과 더 적게 받은 답은 아니다"""
    want, at = query.same(q), query.url({}).rsplit('/', 1)[0]
    for no in reversed(_numbers()):
        r = result(no)
        if r.at < store.ago(SAME_MIN / 30):         # 오래 걸린 검색은 번호가 늦다. 두 배까지만 본다
            return None
        if r.query and not r.note and r.at >= store.ago(SAME_MIN / 60) and r.query.count >= q.count and (r.first_is_cheapest or not r.cut) and r.url.rsplit('/', 1)[0] == at and query.same(r.query) == want:
            return r
    return None


def _told(r: FindResult, rest: str = '') -> FindResult:
    """모은 수, 값의 폭, 저장된 것을 쓴 수를 note의 둘째 줄부터 적는다. rest = 덜 봤을 때 못 본 것을 보는 길. 기록에는 남기지 않는다"""
    xs, old, said = r.listings, [x.seen_at for x in r.listings if x.seen_at < r.at], []
    if r.query.count > 10 and xs:
        odd, div = off(list(xs)), store.money(1, 'divine')
        ex = [v for x in xs if x.id not in odd and (v := _ex(x)) < math.inf]
        unit, name = (div.ex, 'div') if div and div.ex and ex and max(ex) >= div.ex else (1, 'ex')
        show = lambda v: f'{v / unit:.1f}'.removesuffix('.0')
        said.append(f'조건에 맞는 매물 {r.total}개 가운데 싼 {len(xs)}개를 모음' + (f'({show(min(ex))}~{show(max(ex))} {name})' if ex else ''))
    if r.total > len(xs) and (rest or r.query.count > 10 and r.total > WIDE):
        said.append(f'싼 {len(xs)}개만 봤다. ' + (rest or '앞쪽은 싼 쓰레기일 수 있다 → 조건을 더 좁히거나 값의 아래 한도를 건다(poe find는 --min-ex, poe find goal은 --min)'))
    if old:
        when = lambda t: t[5:16].replace('T', ' ')
        said.append(f'새로 받은 것 {len(xs) - len(old)}개, 저장된 것 {len(old)}개({when(min(old))}~{when(max(old))}에 본 값)')
    return replace(r, note='\n'.join([r.note or '', *said])) if said else r


def browse(q: FindQuery, fresh: bool = False, rest: str = '') -> FindResult:
    """사람이 훑어보는 찾기. 묵은 것(SAME_MIN 안의 앞의 답, STORED_H 안에 본 매물)을 다시 쓰는 길은 이 함수 하나이고, 부르는 곳은 poe find(commands._fresh가 가린다)와 find_goal뿐이다.
    find, find_tiers, fill, refresh는 늘 새로 묻는다: 값 매기기, 인게임 판정, 장부, 제작 재료, share, watch, --check. fresh면 이것도 그렇다"""
    if no := query.impossible(q):
        raise no
    if old := None if fresh else _before(q):
        age = datetime.datetime.fromisoformat(site.now()) - datetime.datetime.fromisoformat(old.at)
        return _told(replace(old, query=q, listings=old.listings[:q.count], note=f'{max(0, int(age.total_seconds() // 60))}분 전 답(새로 물으려면 --fresh)'), rest)
    return _told(find(q, stored=not fresh), rest)


def shelf(qs: list[FindQuery], hours: int = STORED_H, keep=None) -> FindResult:
    """거래소에 묻지 않고 창고에서 고른다: qs 가운데 하나에 맞고 keep(안 주면 모두)이 참인 매물을 싼 순으로 qs[0].count개. 값은 저마다 seen_at에 본 것이다.
    번호를 붙이되 query가 None이고 via가 창고라, 거래소에 물은 기록이나 10분 안의 앞의 답(_before)으로 쓰이지 않는다"""
    q = qs[0]
    if not 1 <= hours <= SHELF_H:
        raise ToolError('bad_input', f'창고에서 볼 시간은 1~{SHELF_H}시간이다: {hours}')
    url = query.url(query.body(q)['query'])
    if no := next(filter(None, map(match.cannot, qs)), None) or (query.impossible(q) if len(qs) == 1 else None):
        raise no
    thing = q.base if q.base and not q.base.isascii() else None
    pool = [x for x in store.seen(hours, q.category) if not thing or thing in (x.item.base, x.item.name)]      # 젬과 화폐는 베이스가 아니라 이름에 적혀 있다
    hit = sorted((x for x in pool if any(match.matches(p, x) for p in qs) and (not keep or keep(x))), key=_ex)
    xs, note = hit[:q.count], f'창고에서 고름: {q.note}'
    r = number(xs, note) if xs else FindResult(v=1, no=0, at=site.now(), query=None, total=0, cut=False, first_is_cheapest=False, via='창고', via_why=None, url=url, listings=(), note=note)
    where = ' · '.join(filter(None, [q.base or q.category, f'{hours}시간 안에 본 것']))
    return replace(r, note='\n'.join([note, f'창고 {len(pool)}개({where}) 가운데 {len(hit)}개, 거래소에는 안 물음' + (f'. 싼 {len(xs)}개만 보임(더 보려면 --n)' if len(hit) > len(xs) else ''),
                                       '여기 없다고 시장에 없는 것은 아니다. 값은 매물마다 적힌 때에 본 것이고 지금 있는지는 모른다']))


def _find_each(qs: list[FindQuery], ask=None) -> list[FindResult]:
    """ask(안 주면 find)로 차례로 찾는다. 도중에 한도에 걸리면 찾은 데까지 준다. 게임에 없는 조건은 그 검색만 건너뛴다(모두 그러면 오류다). 까닭은 마지막 것의 note에 적는다"""
    out, said, asked = [], [], [(q, query.impossible(q)) for q in qs]
    qs, never = [q for q, e in asked if not e], [e for _, e in asked if e]
    if never and not qs:
        raise never[0]
    if never:
        said.append(f'건너뛴 검색 {len(never)}번(게임에 없는 조건이라 0건이다): ' + ' / '.join(dict.fromkeys(e.say for e in never)))
    for q in qs:
        try:
            out.append((ask or find)(q))
        except ToolError as e:
            if e.code != 'blocked' or not out:
                raise
            said.append(f'뒤의 검색 {len(qs) - len(out)}번은 못 함: {e.say}')
            break
    if said:
        out[-1] = replace(out[-1], note=' · '.join(filter(None, [out[-1].note, *said])))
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


def _lacks(item, slots):
    """아이템이 못 채운 칸의 글들. 같은 글이 두 칸이면 서로 다른 옵션으로 채워야 한다. 고정 옵션, 룬, 인챈트는 칸을 채우지 않는다"""
    have = [(s, abs(v or 0)) for x in item.lines if x.kind not in ('implicit', 'rune', 'enchant') for s, v in x.stats]
    used, bad = collections.defaultdict(set), []
    for text, needs in slots:
        hit = next((s for s, v in have if s not in used[text] and any(s == n.stat.split('.', 1)[1] and (n.min or 0) <= v <= (math.inf if n.max is None else n.max) for n in needs)), None)
        used[text].add(hit) if hit else None
        bad += [] if hit else [text]
    return bad


def _merged(slots, miss):
    """miss칸까지 모자란 것을 하나도 안 빠뜨리는 검색 하나의 묶음들(FindQuery.some). 칸마다 서로 다른 옵션이 채우므로, 칸을 어떻게 골라도 고른 칸의 옵션 가운데 (고른 칸 수 − miss)개 이상이 있다.
    모든 칸의 묶음 하나로는 한 칸의 옵션을 여럿 가진 싼 것이 1만 건 넘게 맞는다(01-01 장갑). 그래서 옵션이 여럿인 칸을 빼거나 하나만 넣은 묶음을 먼저 걸고 MANY줄이 차면 그친다.
    옵션이 하나뿐인 칸이 적으면 그것으로는 못 거르므로 모든 칸의 묶음을 먼저 건다.
    한 옵션이 글이 다른 두 칸을 채울 수 있으면 그 셈이 안 맞고, 남는 칸이 없으면 걸 조건이 없다: ()"""
    each, times = dict(slots), collections.Counter(text for text, _ in slots)
    stats = [s for ns in each.values() for s in {n.stat for n in ns}]
    if len(stats) != len(set(stats)):
        return ()
    alone, many = [t for t in each if len(each[t]) == 1], [t for t in each if len(each[t]) > 1]
    out, lines = [], 0
    small, every = [(), *((t,) for t in many)], [tuple(many)]
    for more in dict.fromkeys(small + every if sum(times[t] for t in alone) - miss > 1 else every + small):
        on = alone + list(more)
        needs, least = tuple(n for t in on for n in each[t]), sum(times[t] for t in on) - miss
        if least > 0 and lines + len(needs) <= MANY:
            out.append((least, needs))
            lines += len(needs)
    return tuple(out)


def _split(slots, miss):
    """뺄 칸을 고르는 조합마다 (need, some, 뺀 칸의 글들)"""
    out = {}
    for drop in itertools.combinations(range(len(slots)), miss):
        use = [s for i, s in enumerate(slots) if i not in drop]
        texts = [t for t, ns in use if len(ns) > 1]
        out.setdefault((tuple(n for _, ns in use if len(ns) == 1 for n in ns), tuple((texts.count(t), dict(use)[t]) for t in dict.fromkeys(texts))), [slots[i][0] for i in drop])
    return [(need, some, drop) for (need, some), drop in out.items()]


def _goal_queries(goal: GearGoal, miss: int, **kw) -> tuple[list[FindQuery], list[FindQuery]]:
    """-> (합친 검색 하나 | 합칠 수 없으면 빈 것, 나눈 검색들)"""
    slots = _slots(goal)
    fixed = gamedata.needs(goal.implicit, goal.bases) if goal.implicit else ()
    one = goal.bases[0] if len(goal.bases) == 1 else None
    new = lambda need, some, note: query.new(base=one, category=None if one else gamedata.read_lines(goal.bases[0], []).category, rarity='rare', need=fixed + need, some=some, corrupted=False, note=f'목표 {goal.name}{note}', **kw)
    some = _merged(slots, miss) if miss else None
    return [new((), some, f' · {miss}칸까지 모자란 것')] if some else [], [new(need, x, ' · 뺀 칸: ' + ', '.join(drop) if drop else '') for need, x, drop in _split(slots, miss)]


def _suits(x, goal, slots, miss) -> bool:
    """목표의 베이스이고 miss칸까지 모자란 것"""
    return (len(goal.bases) == 1 or x.item.base in goal.bases) and len(_lacks(x.item, slots)) <= miss


def _lacking(xs, slots, miss) -> str:
    """무엇이 모자란지와 그 매물의 차례"""
    kinds = collections.defaultdict(list)
    for x in xs if miss else ():
        kinds[', '.join(_lacks(x.item, slots)) or '없음'].append(x.no.split('.')[1])
    return '모자란 칸: ' + ' / '.join(f"{k}({' '.join(v)})" for k, v in kinds.items()) if kinds else ''


def _fits(r, goal, miss):
    """목표에 맞는 것만 남기고 무엇이 모자란지 적는다. 합친 검색에는 한 칸의 옵션을 둘 가진 헛것이 섞이고, 거래소는 두 줄을 더해 본다. 번호는 그대로다"""
    slots = _slots(goal)
    out = tuple(x for x in r.listings if _suits(x, goal, slots, miss))
    said = ' · '.join(filter(None, [f'받은 {len(r.listings)}개 가운데 목표에 맞는 것 {len(out)}개', _lacking(out, slots, miss)]))
    return replace(r, listings=out, note=f"{r.note or ''}\n{said}")


def find_goal(goal: GearGoal, miss: int = 0, count: int = COLLECT, max_ex: float | None = None, patient: bool = False, fresh: bool = False, min_ex: float | None = None, each: bool = False, stock: int | None = None) -> list[FindResult]:
    """확정 목표의 완성품. miss = 모자라도 되는 칸 수. 합친 검색 하나로 찾고, each이거나 합칠 수 없거나 거래소가 거절하면 그만큼의 칸을 빼는 조합마다 찾는다(뺀 칸은 query.note).
    note의 첫 줄은 FindResult의 덧말이고 그 뒤는 사람이 읽는 줄이다. fresh = 앞의 답과 저장된 매물을 쓰지 않는다. stock = 거래소에 묻지 않고 창고에서 이 시간 안에 본 것만 고른다(shelf)"""
    if not 0 <= miss <= 2:
        raise ToolError('bad_input', '모자라도 되는 칸은 0~2개다')
    if not _slots(goal):
        raise ToolError('bad_input', f'{goal.name}: 목표의 옵션이 아직 정해지지 않았다')
    whole, parts = _goal_queries(goal, miss, price_ex=(min_ex, max_ex), count=count, patient=patient)
    if stock is not None:
        if patient or fresh or each:
            raise ToolError('bad_input', '창고에서 고를 때(--stock)는 거래소에 묻지 않으므로 --wait, --fresh, --each와 함께 못 쓴다')
        slots = _slots(goal)
        r = shelf([replace(p, note=f'목표 {goal.name}' + (f' · {miss}칸까지 모자란 것' if miss else '')) for p in parts], stock, lambda x: _suits(x, goal, slots, miss))
        return [replace(r, note='\n'.join(filter(None, [r.note, _lacking(r.listings, slots, miss)])))]
    rest = f"비싼 칸이 빠진 것은 안 보일 수 있다 → --each(검색 {sum(not query.impossible(p) for p in parts) * math.ceil(count / query.PAGE)}번) 또는 --min(값의 아래 한도, ex)"
    ask = lambda q: browse(q, fresh, rest if q in whole else '')
    try:
        rs = _find_each(parts if each or not whole else whole, ask)
    except ToolError as e:
        if each or not whole or e.code != 'bad_input':
            raise
        base.log('market', 'goal_split', goal=goal.name, error=e.say[:200])
        rs = _find_each(parts, ask)
    return [_fits(r, goal, miss) for r in rs]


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
        r = find(q, 0)
    except ToolError as e:
        marks(lambda m: m.pop(key, None))
        return False, str(e)
    except BaseException:
        marks(lambda m: m.pop(key, None))
        raise
    return True, f'{len(r.listings)}개 받음(검색 {r.no})'


# ---- 누르기만 하면 되는 검색 ----

def ready(q: FindQuery, label: str, expect: int | None = None) -> ReadySearch:
    """값을 매기거나 살 것을 고르려고 누르는 검색. 나온 값으로 남는 돈을 세므로 명령은 늘 새로 받는다(--fresh)"""
    return ReadySearch(label=label, command=query.command(q) + ' --fresh', url=query.url(query.body(q)['query']), query=q, expect=expect)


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
