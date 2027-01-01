"""짧은 확인. 거래소에 묻지 않는다. saved/의 것은 2026-12-27에 실제로 찾은 답 하나다(검색문, 검색 답, 매물 원문)."""
import collections, contextlib, datetime, itertools, json, os, shutil, tempfile, time
from dataclasses import replace
from unittest import mock
from app import base, gamedata
from app.base import ToolError, dto
from app.contracts import GearGoal, Money, StatNeed, ToolStatus
from . import finds, limit, match, query, site, store

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved')
EACH = 40                   # 있는 매물을 막지 않는지 볼 때 부위마다 보는 수. 전부는 python3 -m app.market.check


def health() -> ToolStatus:
    blocked = {x.policy: x.blocked_until for x in limit.limits() if x.blocked_until}
    used = max((x for x in limit.limits() if x.policy == 'search_pob'), key=lambda x: x.window_sec)
    line = f'쌓인 매물 {store.rows_count()}개, {limit.span(used.window_sec)} 검색 {used.used}/{used.limit}' + ''.join(f', {limit.NAMES[k]} 막힘({t[11:16]}까지)' for k, t in blocked.items())
    return ToolStatus('market', not blocked, line, 'poe limit' if blocked else None)


# ---- 저장된 검색의 조건을 다시 만들면 같은 검색문인가 ----

def _plain(x):
    """뜻이 같은 두 검색문이 같아지게: 빈 것은 빼고, 빼는 조건의 묶음 여럿은 하나로"""
    no = sorted((f for g in x.get('stats') or [] if g['type'] == 'not' for f in g['filters']), key=str)
    keep = [{'type': g['type'], 'filters': g['filters'], **({'value': g['value']} if g.get('value') else {})} for g in x.get('stats') or [] if g['type'] != 'not' and g.get('filters')]
    f = {k: v['filters'] for k, v in (x.get('filters') or {}).items() if v.get('filters')}
    return {'stats': keep, 'not': no, 'filters': f, **{k: x.get(k) for k in ('status', 'type', 'name', 'term')}}


def queries():
    """-> (본 수, 다른 것)"""
    n, bad = 0, []
    for no in finds._numbers():
        with open(base.var('finds', f'{no}.json'), encoding='utf-8') as f:
            d = json.load(f)
        if 'v' in d and not d['query']:
            continue
        n += 1
        x = query.decode(d['url'].rsplit('/', 1)[1])
        try:
            again = query.body(finds.result(no).query if 'v' in d else query.parse(x))['query']
        except (ValueError, ToolError) as e:
            bad.append(f'{no}: {e}')
            continue
        if _plain(again) != _plain(x):
            bad.append(f'{no}: {json.dumps(_plain(x), ensure_ascii=False)} → {json.dumps(_plain(again), ensure_ascii=False)}')
    return n, bad


def judge_query():
    """옛 판정이 찾던 조건(원소 저항 합, 방어 수치)이 검색문으로 갔다가 그대로 돌아오나"""
    q = query.new(category='armour.gloves', props_min={'방어도': 300, '젬 레벨': 19}, sums=((60, (('explicit.stat_3372524247', 1), ('explicit.stat_2901986750', 3))),))
    x = query.body(q)['query']
    group = {'type': 'weight', 'value': {'min': 60}, 'filters': [{'id': 'explicit.stat_3372524247', 'value': {'weight': 1}}, {'id': 'explicit.stat_2901986750', 'value': {'weight': 3}}]}
    return [] if group in x['stats'] and x['filters']['equipment_filters'] == {'filters': {'ar': {'min': 300}}} and query.parse(x) == q else [f'합과 방어 수치의 검색문이 다르다: {x}']


# ---- 한도 셈: 기대값은 옛 kakao.py의 시험에 있던 것 ----

def limits():
    now, bad = 1000.0, []
    hits = [now - 250 + i * 10 for i in range(15)]
    lines = lambda policy, lane: [limit.line(n, s, policy, lane) for n, s, _ in limit.RULES[policy]]
    low, high = ([(limit.cap(n, k), s) for n, s, _ in limit.RULES['search']] for k in (0.5, 0.8))
    for got, want in ((limit.parse('5:10:60,15:60:300'), [[5, 10, 60], [15, 60, 300]]), ([lines('search_pob', k) for k in limit.LANES], [[2, 5, 10, 42, n] for n in (300, 450, 600)]),
                      ([lines('fetch_pob', k)[-1] for k in limit.LANES], [500, 750, 1000]), ([lines('search', k) for k in limit.LANES], [[2, 7, 15, 300], [4, 12, 24, 450], [4, 12, 24, 600]]),
                      (limit.wait_for([], low, now), 0), (round(limit.wait_for([995.0, 999.0], low, now), 6), 5.0), (round(limit.wait_for(hits, low, now), 6), 50.0), (limit.wait_for(hits, high, now), 0),
                      ([sum(t > now - s for t in limit.merge([999.0], [[1, 10, 0], [1, 60, 0], [3, 300, 0], [9, 21600, 0]], now)) for s in (10, 300, 21600)], [1, 3, 9])):
        if got != want:
            bad.append(f'한도 셈 {got} ≠ {want}')
    return bad


def stops():
    """세 몫이 저마다의 선에서 멈추고(사용자 01-01: 6시간 600번 가운데 300, 450, 600), 오래 걸릴 것은 바로 멈추고 곧 풀릴 것만 기다리나. 빈 폴더의 기록으로 보고 진짜 기록은 안 건드린다"""
    bad, dir_ = [], tempfile.mkdtemp(prefix='market-check-')

    def ask(hits, lane, of='search_pob'):
        """-> (오류 | None, 잔 초). 잠은 자지 않고 시계만 옮긴다. 카카오의 기록은 꽉 찬 채로 두어 PoB를 막지 않는지도 본다"""
        clock, slept = [time.time()], []

        def sleep(s):
            slept.append(s)
            clock[0] += s
        full = {k: [clock[0] - t for t in far(600)] for k in ('search', 'fetch')}
        rules = {k: {'rules': r, 'hits': [clock[0] - t for t in hits] if k == of else full.get(k, [])} for k, r in limit.RULES.items()}
        base.write(os.path.join(dir_, 'ratelimit.json'), json.dumps({'policies': rules}))
        with mock.patch.object(limit.time, 'time', lambda: clock[0]), mock.patch.object(limit.time, 'sleep', sleep), limit.urgent(lane == 'user'):
            try:
                room.append(limit.room('search_pob', lane == 'batch'))
                limit.reserve(('search_pob', 'fetch_pob'), lane == 'batch')
            except ToolError as e:
                return e, sum(slept)
        return None, sum(slept)
    far = lambda n, gap=35: [400 + i * gap for i in range(n)]     # 긴 구간에만 n번. 5분 안은 비어 있다
    room = []                                                     # 물을 때마다 다시 찾을 자리가 남았다고 봤나
    with mock.patch.object(limit, 'limit_folder', lambda: dir_):
        for lane, n, more in (('batch', 300, '급한 것(--wait 없이)은 150번'), ('realtime', 450, '--urgent를 붙여 150번'), ('user', 600, None)):
            if (got := ask(far(n - 1), lane)) != (None, 0):
                bad.append(f'{limit.LANES[lane]} 몫이 {n - 1}번에서 막힌다: {got}')
            e, slept = ask(far(n), lane)
            if not e or e.code != 'blocked' or slept or not e.until or f'{limit.LANES[lane]} 검색의 몫 {n}번을 다 씀(6시간에 {n}번)' not in e.say or (more not in (e.fix or '') if more else e.fix):
                bad.append(f'{limit.LANES[lane]} 몫이 {n}번에서 안 멈추거나 말이 다르다: {e}, {e and e.fix}, {slept:.0f}초')
            if room[-2:] != [True, False]:
                bad.append(f'{limit.LANES[lane]} 몫의 선 {n}번 앞뒤에서 다시 찾을 자리를 잘못 본다: {room[-2:]}')
        for lane, n in (('batch', 500), ('realtime', 750), ('user', 1000)):      # 받기는 3시간에 1000번
            if ask(far(n - 1, 10), lane, 'fetch_pob')[0] or not ask(far(n, 10), lane, 'fetch_pob')[0]:
                bad.append(f'{limit.LANES[lane]} 몫의 받기가 {n}번에서 안 멈춘다')
        e, slept = ask([5 + i for i in range(10)], 'batch')       # 1분에 10번. 46초 뒤에 풀린다
        if e or not 0 < slept <= limit.PATIENT_SEC:
            bad.append(f'곧 풀릴 것을 안 기다린다: {e}, {slept:.0f}초')
    shutil.rmtree(dir_)
    return bad


def moves():
    """한도 기록을 limit/ 폴더로 옮기기. 사본에서는 옛 자리를 그대로 쓰고, 원래 폴더에서는 한 번 옮긴 뒤 옛 자리에 새로 생긴 것을 안 읽는다"""
    bad = []
    with tempfile.TemporaryDirectory(prefix='market-check-') as top, mock.patch.object(limit, 'HOME', top):
        old, new = os.path.join(top, 'ratelimit.json'), os.path.join(top, 'limit', 'ratelimit.json')
        base.write(old, json.dumps({'policies': {'search': {'rules': limit.RULES['search'], 'hits': [time.time() - 9]}}}))
        with mock.patch.object(base, 'is_copy', lambda: True):
            limit.reserve(('search',))
            if os.path.exists(os.path.join(top, 'limit')) or not os.path.exists(old):
                bad.append('사본이 한도 기록을 옮긴다')
        with mock.patch.object(base, 'is_copy', lambda: False):
            limit.reserve(('search',))
            used = next(x.used for x in limit.limits() if x.policy == 'search' and x.window_sec == 21600)
            if os.path.exists(old) or not os.path.exists(new) or used != 3:
                bad.append(f'한도 기록을 옮기지 못한다: {used}번')
            base.write(old, '{}')                                 # 아직 안 끈 옛 코드가 새로 만든 것
            limit.reserve(('search',))
        with mock.patch.object(base, 'is_copy', lambda: True):
            if (used := next(x.used for x in limit.limits() if x.policy == 'search' and x.window_sec == 21600)) != 4:
                bad.append(f'옮긴 뒤 사본이 새 자리를 안 읽는다: {used}번')
    return bad


# ---- 저장된 답으로 끝까지: 찾기, 채우기 두 번, 두 프로세스의 번호 ----

@contextlib.contextmanager
def _apart():
    """POE_VAR을 빈 폴더로, 거래소를 saved/의 답으로"""
    keep, tmp, dirs = {k: os.environ.get(k) for k in ('POE_VAR', 'POE_MARKET')}, tempfile.mkdtemp(prefix='market-check-'), site.SAVED
    os.environ.update(POE_VAR=tmp, POE_MARKET='saved')
    site.SAVED = SAVED
    site._answers.cache_clear()
    try:
        yield
    finally:
        site.SAVED = dirs
        site._answers.cache_clear()
        for k, v in keep.items():
            os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(tmp)


def flow():
    bad = []
    with _apart():
        x = site._answers()[0]
        q = query.parse(x['body']['query'], count=30, note='확인')
        r = finds.find(q)
        if not r.listings or any(not (y.item.raw_en and y.item.lines and y.price) for y in r.listings) or finds.result(r.no) != r:
            bad.append(f'저장된 답이 Listing으로 안 나온다: {len(r.listings)}개')
        if r.at != x['at'] or any(y.seen_at != x['at'] for y in r.listings):
            bad.append(f"저장된 답의 때가 아니다: {r.at}, 받은 때 {x['at']}")
        if store.rows_count() != len(r.listings) or store.get([r.listings[0].id])[r.listings[0].id].item != r.listings[0].item:
            bad.append('찾은 매물이 창고에 그대로 쌓이지 않았다')
        # 번호로 읽는 것은 거래소에 안 묻고, 다시 묻는 것은 여럿이어도 한 번이다. 사라진 것은 그 뒤로도 사라진 것이다
        refs, asked, real = [y.no for y in r.listings[:3]], [], site.fetch
        with mock.patch.object(site, 'fetch', lambda ids, patient: asked.append(ids) or real(ids, patient)):
            mine = [finds.listing(n) for n in refs]
            if asked or any(y.alive is not None or (y.item, y.seen_at) != (z.item, z.seen_at) for y, z in zip(mine, r.listings)):
                bad.append(f'저장된 매물을 읽는데 거래소에 묻거나 내용이 다르다: 물음 {len(asked)}번')
            if [y.alive for y in finds.recheck(refs)] != [True] * len(refs) or len(asked) != 1:
                bad.append(f'매물 {len(refs)}개를 한 번에 다시 받지 못했다: 물음 {len(asked)}번')
        store.put([], [mine[0].id])
        if [finds.listing(n).alive for n in refs[:2]] != [False, None]:
            bad.append('사라진 매물이 저장된 것을 읽을 때 드러나지 않는다')
        one, two = finds.fill(q), finds.fill(q)
        if (one[0], two[0]) != (True, False):
            bad.append(f'채우기 두 번: {one}, {two}')
        jobs = [base.spawn('market', 'number', list(r.listings[:1]), f'{i}') for i in range(4)]
        nos = [j.result().no for j in jobs]
        if len(set(nos)) != 4:
            bad.append(f'함께 붙인 번호가 겹친다: {nos}')
        # 카드의 제목은 찾은 조건으로, 찾은 조건이 없으면 아이템의 옵션으로 여는 검색이다. 판매자로는 안 거른다
        x = r.listings[0]
        if finds.like_url(x) != r.url or finds.like_url(finds.number([x], '확인').listings[0]) != r.url:
            bad.append('제목 링크가 찾은 조건의 검색이 아니다')
        like = query.parse(query.decode(finds.like_url(replace(x, no=None, search='')).rsplit('/', 1)[1]))
        if like.seller or like.base != x.item.base or not like.some:
            bad.append(f'찾은 조건이 없는 매물의 제목 링크: {like}')
        # '이 매물만 보기'는 옵션의 수치까지 똑같은 것만 찾고 판매자로 안 거른다. 거래소에 없는 줄은 빠지고, 줄이 많으면 거절되지 않을 만큼만 건다
        line = lambda *stats: replace(x.item.lines[0], kind='explicit', hidden=False, stats=stats)
        only = lambda item: query.parse(query.decode(query.item_url(item, x.seller, '').rsplit('/', 1)[1]))
        real = [s for y in r.listings for l in y.item.lines if l.kind not in ('implicit', 'rune', 'enchant') for s, _ in l.stats if query.known(f'explicit.{s}')]
        a, *many = dict.fromkeys(real)
        one = only(replace(x.item, lines=(line((a, 20.0)), line((a, 5.0), ('stat_0', 7.0)))))
        if one.seller or one.base != x.item.base or [(n.stat, n.min, n.max) for n in one.need] != [(f'explicit.{a}', 25, 25)]:
            bad.append(f'이 매물만 보는 조건: {one}')
        if len(many) < query.EXACT_MAX or len(only(replace(x.item, lines=(line(*((s, 1.0) for s in many)),))).need) != query.EXACT_MAX:
            bad.append(f'줄이 많은 매물({len(many)}줄)의 조건을 {query.EXACT_MAX}줄로 못 줄였다')
    return bad


def roads():
    """검색은 PoB로만 간다. 안 되면 까닭을 내고 멈춘다. 웹 화면(POE_MARKET=kakao)만 카카오에 묻고, 한도(429)면 거기서도 안 간다. 영어 이름이 여럿이면 나눠 물어 합친다. 아무것도 보내지 않는다"""
    with open(os.path.join(SAVED, '루비.json'), encoding='utf-8') as f:
        x = json.load(f)
    sent, counted, bad, ok = [], [], [], lambda b: {'status': 200, 'headers': {}, 'body': b}

    def kakao(path, body=None):
        sent.append(path)
        return ok(x['search'] if path.startswith('search') else {'result': x['entries']})

    class Pob:
        def search(self, body):
            sent.append(next((body['query'][k] for k in ('term', 'name', 'type') if body['query'].get(k)), None))
            return ok(x['search'])

        def fetch(self, ids, no):
            return ok({'result': [e for e in x['entries'] if e and e['id'] in ids]})

    def pob(code=None):
        @contextlib.contextmanager
        def f():
            if code:
                raise ToolError(code, '시험', until=base.now())
            yield Pob()
        return f

    def ask(code, mode, body=x['body']):
        sent.clear()
        with mock.patch.dict(os.environ, {'POE_MARKET': mode}), mock.patch.object(site.account, 'open_pob', pob(code)):
            try:
                a = site.search(body, 10, False)
                return a.via, a.why, len(a.raws), a.total
            except ToolError as e:
                return e.code
    n, total = len(x['entries']), x['search'].get('total') or 0
    named = lambda t, k='term': {**x['body'], 'query': {k: t, 'stats': [], 'filters': {}}}
    with mock.patch.object(site, '_kakao', kakao), mock.patch.object(limit, 'reserve', lambda *a: counted.append(a[0])), mock.patch.object(limit, 'after', lambda *a: None), mock.patch.object(base, 'log', lambda *a, **k: None):
        for what, code, mode, want in (('PoB', None, '', [('search_pob', 'fetch_pob')]), ('카카오', 'not_set', 'kakao', [('search_pob', 'fetch_pob'), ('search', 'fetch')])):
            counted.clear()
            ask(code, mode)
            if counted != want:
                bad.append(f'{what}로 찾을 때 세는 한도: {counted}, 바라는 것 {want}')
        for what, got, want, went in (('PoB', ask(None, ''), ('PoB', None, n, total), 1), ('PoB가 안 될 때', ask('outside', ''), 'outside', 0), ('로그인이 풀렸을 때', ask('not_set', ''), 'not_set', 0),
                                      ('한도', ask('blocked', 'kakao'), 'blocked', 0), ('웹 화면', ask('not_set', 'kakao'), ('카카오', '시험', n, total), 2)):
            if got != want:
                bad.append(f'{what}: {got}, 바라는 것 {want}')
        for ko, want, *k in (('시신의 손가락', ['Corpse Finger']), ('휴거불꽃', ['Rapture Spark']), ('시신의 유물', ['Corpse Relic', 'Corpse Remains', 'Corpse Remnant']), ('없는 이름', []),
                             ('이중성', ['Duality'], 'name'), ('도이드리의 파멸', ["Doedre's Damning"], 'name'), ('팽팽한 석궁', ['Taut Crossbow', 'Tense Crossbow'], 'type')):
            got = ask(None, '', named(ko, *k))
            if sorted(sent) != want or (got == 'bad_input') != (not want):
                bad.append(f'{ko}: {sent}로 찾음({got})')
    # 영어 이름 둘을 합치면 물은 차례와 상관없이 값순이고 count개까지다. 하나를 한도로 못 물었으면 첫째를 최저가라고 하지 않는다
    es = [e for e in x['entries'] if e]
    half = [es[len(es) // 2:], es[:len(es) // 2]]      # 비싼 쪽을 먼저 묻는다
    for stop in (False, True):
        turn = iter(half)

        def one(use, reserve, patient):
            part = next(turn)
            if stop and part is half[1]:
                raise ToolError('blocked', '시험', until=base.now())
            return use(type('P', (), {'search': lambda s, b: ok({**x['search'], 'result': [e['id'] for e in part], 'total': len(part), 'inexact': False}), 'fetch': lambda s, ids, no: ok({'result': [e for e in part if e['id'] in ids]})})())
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'POE_MARKET': '', 'POE_VAR': d}), mock.patch.object(site, '_by_pob', one), mock.patch.object(limit, 'reserve', lambda *a: None), \
                mock.patch.object(limit, 'after', lambda *a: None):
            r = finds.find(query.new(base='팽팽한 석궁', count=5))
        ex = [finds._ex(y) for y in r.listings]
        if ex != sorted(ex) or len(ex) != 5 or r.first_is_cheapest == stop:
            bad.append(f"나눠 찾아 합친 것({'하나는 못 물음' if stop else '둘 다'}): {ex}, 첫째가 최저가 {r.first_is_cheapest}")
    return bad


def again() -> list[str]:
    """일부만 온 답을 몇 번 찾나: 그냥은 다섯 번까지, again을 주면 그만큼 더, done이 참이면 더 안 찾는다"""
    bad, x = [], dto.sample('Listing')
    for how, want in (({}, 5), ({'again': 1}, 2), ({'again': 1, 'done': lambda got, at: True}, 1), ({'done': lambda got, at: len(got) > 1}, 2)):
        sent = []

        def search(body, count, patient):
            sent.append(body)
            return site.Answer(at=base.now(), total=100000, cut=True, raws={}, via='PoB', why=None, note=None)
        rows = lambda *a: [replace(x, id=str(len(sent)), price=Money(100 / len(sent), 'exalted', 100 / len(sent)))]
        with mock.patch.object(site, 'search', search), mock.patch.object(store, 'read_all', rows), mock.patch.object(store, 'put', lambda *a: None), mock.patch.object(finds, '_keep', lambda r, mark: r), mock.patch.object(limit, 'room', lambda *a: True):
            r = finds.find(query.new(base='에메랄드'), **how)
        if len(sent) != want or r.first_is_cheapest:
            bad.append(f'다시 찾기 {sorted(how)}: {len(sent)}번, {want}번이어야 함')
    return bad


# ---- 게임에 없는 조건 막기: 있는 매물은 하나도 막지 않아야 한다 ----

def _asks(item):
    """그 아이템의 접두와 접미를 수치까지 모두 건 조건. 베이스로 하나, 부위로 하나"""
    have = {}
    for line in item.lines:
        for stat, v in line.stats if line.kind not in ('implicit', 'rune', 'enchant') else ():
            have[stat] = v if v is None or have.get(stat) is None else have[stat] + v      # 거래소는 같은 옵션 두 줄을 더해서 본다
    need = tuple(StatNeed(f'explicit.{s}', v, None, f'explicit.{s}') for s, v in have.items())
    return [query.new(need=need, **kw) for kw in ({'base': item.base}, {'category': item.category}) if need and all(kw.values())]


def _again(item):
    """줄의 글로 다시 읽은 아이템. 분열 줄이 여럿이면 거래소가 글과 번호를 엇갈려 준 매물이 있어, 번호로 읽은 것과 다를 수 있다. 못 읽으면 그대로"""
    try:
        if item.raw_en:
            return gamedata.read_pob(item.raw_en.replace('Rarity: MAGIC', 'Rarity: RARE', 1))      # 마법은 이름 줄이 없다
        own = dict.fromkeys(x.text for x in item.lines if x.kind not in ('implicit', 'rune', 'enchant') and x.text)
        return gamedata.read_lines(item.base, list(own))
    except ToolError:
        return item


def real(each=None):
    """창고의 고유 아닌 매물(each면 부위마다 그만큼)을 그대로 조건으로 -> (본 수, 막힌 것, 거래소의 줄과 번호가 어긋나 잘못 읽힌 것의 수)"""
    n, bad, off = collections.Counter(), [], 0
    where = "rarity IN ('Rare', 'Magic', 'Normal') AND category=? ORDER BY id" + (f' LIMIT {each}' if each else '')
    for (cat,) in {(r['category'],) for r in store.rows("category IS NOT NULL GROUP BY category")}:
        for r in store.rows(where, (cat,)):
            item = store._item(r['item'])
            asks = _asks(item)
            n[cat] += bool(asks)
            no = next(filter(None, map(query.impossible, asks)), None)
            if no or not each:
                again = next(filter(None, map(query.impossible, _asks(_again(item)))), None)
                off += bool(no and not again)
                no = again
            if no:
                bad.append(f"{r['id'][:12]} {item.base}: {no.say}")
    return n, bad, off


def past():
    """지난 검색 -> (나온 것이 있던 수, 그 가운데 막히는 것, 0건이던 수, 그 가운데 막히는 것)"""
    hit, zero = [], []
    for no in finds._numbers():
        r = finds.result(no)
        if r.query and r.via != '창고':
            e = query.impossible(r.query)
            (hit if r.total else zero).append(e and f'{no}: {e.say}')
    return len(hit), [x for x in hit if x], len(zero), [x for x in zero if x]


def never():
    """게임에 없는 조건은 한도를 잡기 전에 막고, 있을 수 있는 것은 두나. 여럿을 찾을 때는 그 검색만 건너뛰나"""
    need = lambda t: gamedata.needs(t)
    bad = []
    for kw, text, want in (({'base': '타살리오의 각반'}, '이속35 방어도증가80', '방어구방어도증가80'), ({'category': 'accessory.amulet'}, '방어구방어도증가20', '방어도증가20'), ({'category': 'weapon.twomace'}, '근접레벨5 공격레벨3', '--any'),
                           ({'category': 'armour.boots'}, '생명300', '하한'), ({'category': 'accessory.ring'}, '카저35', None), ({'category': 'weapon.twomace', 'rarity': 'any'}, '근접레벨5 공격레벨3', None)):
        e = query.impossible(query.new(need=need(text), **kw))
        if (e is None) != (want is None) or e and want not in e.fix:
            bad.append(f'{kw} {text}: {e}, 바라는 것 {want}')
    x, sent = site_answer(), []
    with _apart(), mock.patch.object(site, 'search', lambda *a: sent.append(a) or x):
        ok, no = query.new(category='armour.boots', need=need('이속30')), query.new(category='armour.boots', need=need('생명300'))
        got = finds._find_each([no, ok])
        if len(got) != 1 or len(sent) != 1 or '건너뛴 검색 1번' not in (got[0].note or ''):
            bad.append(f'안 되는 검색만 건너뛰지 않는다: 물음 {len(sent)}번, {[r.note for r in got]}')
        for f in (lambda: finds.find(no), lambda: finds._find_each([no, no])):
            try:
                f()
                bad.append('게임에 없는 조건을 거래소에 보낸다')
            except ToolError as e:
                if e.code != 'bad_input' or len(sent) != 1:
                    bad.append(f'막은 까닭이나 물은 수가 다르다: {e.code}, {len(sent)}번')
    return bad


# ---- 합친 목표 찾기와 앞의 답 ----

GOAL = dict(name='확인', slot='ring1', ilvls=(80,), implicit='', worth_div=1.0, allow=(), ban=())
GOALS = (GearGoal(**{**GOAL, 'slot': 'gloves'}, bases=('거대한 미트', '바알 미트', '파괴자 미트', '화려한 미트', '기사의 미트', '거신 미트'), prefix=('화염@60', '번개@60 냉기@60 물리@60', '생명120'),
                  suffix=('근접레벨2', '원소적용32', '치확20 치피25 공격범위10 처치생명41 냉저30 번저30 힘25')),
         GearGoal(**GOAL, bases=('토파즈 반지', '사파이어 반지', '루비 반지', '자수정 반지'), prefix=('화염@65', '번개@54 냉기@54', '생명100'), suffix=('화저30 냉저30 번저30', '화저30 냉저30 번저30', '*')),
         GearGoal(**GOAL, bases=('토파즈 반지',), prefix=('화염@65', '번개@54 냉기@54', '생명100'), suffix=('카저16', '화저30 냉저30 번저30 모든원소저항12', '*')),
         GearGoal(**GOAL, bases=('토파즈 반지', '사파이어 반지', '루비 반지', '자수정 반지'), prefix=('화염@65', '번개@60 냉기@60', '생명120 화염피해23'), suffix=('기절방파20', '번카저15 냉카저15 화카저15', '화저30 냉저30 번저30 모든원소저항15')))


def _meets(q, item):
    """거래소처럼 본다: 접두와 접미의 같은 옵션은 더하고, 묶음마다 맞는 조건의 수를 센다"""
    have = collections.defaultdict(float)
    for line in item.lines:
        for s, v in line.stats if line.kind not in ('implicit', 'rune', 'enchant') else ():
            have[s] += v or 0
    ok = lambda n: (s := n.stat.split('.', 1)[1]) in have and (n.min is None or have[s] >= n.min) and (n.max is None or have[s] <= n.max)
    return all(map(ok, q.need)) and all(sum(map(ok, xs)) >= k for k, xs in q.some)


def goals():
    """합친 검색 하나가 나눠 찾던 것을 하나도 안 빠뜨리고, 한 칸의 옵션을 여럿 가진 헛것은 안 받나. 만든 아이템(칸마다 첫 옵션과 마지막 옵션)과 창고의 매물로 본다"""
    bad, seen, met = [], 0, 0
    for goal, miss in itertools.product(GOALS, (1, 2)):
        slots, line = finds._slots(goal), gamedata.read_lines(goal.bases[0], ['생명력 최대치 +100']).lines[0]
        whole, parts = finds._goal_queries(goal, miss)
        if len(whole) != 1:
            bad.append(f'{goal.bases[0]}: 합치지 못한다')
            continue
        made = []
        for at, drop in itertools.product((0, -1), itertools.combinations(range(len(slots)), miss)):
            picks, used = [], set()
            for i, (text, ns) in enumerate(slots):
                n = next(n for n in (ns[::-1] if at else ns) if (text, n.stat) not in used)
                used.add((text, n.stat))
                picks += [] if i in drop else [n]
            made.append(replace(gamedata.read_lines(goal.bases[0], []), lines=tuple(replace(line, kind='explicit', stats=((n.stat.split('.', 1)[1], n.min),)) for n in picks)))
        if any(not _meets(whole[0], x) or len(finds._lacks(x, slots)) != miss for x in made):
            bad.append(f'{goal.bases[0]}: {miss}칸 모자란 것을 합친 검색이 빠뜨린다')
        for x in store.stock(made[0].category, hours=24 * 365, alive_only=False):
            old = any(_meets(q, x.item) for q in parts) and len(finds._lacks(x.item, slots)) <= miss
            hit = _meets(whole[0], x.item)
            seen, met = seen + old, met + hit
            if old and not hit:
                bad.append(f'{goal.bases[0]}: 합친 검색이 창고의 {x.id[:12]}을 빠뜨린다')
    slots = finds._slots(GOALS[0])
    junk = replace(made[0], lines=tuple(replace(line, kind='explicit', stats=((n.stat.split('.', 1)[1], n.min),)) for n in (slots[0][1][0], *slots[1][1], *slots[5][1])))      # 접두 셋이 두 칸, 접미 일곱이 한 칸
    if _meets(finds._goal_queries(GOALS[0], 1)[0][0], junk):
        bad.append('두 칸 넘게 모자란 것이 합친 검색에 든다')
    twice = replace(GOALS[2], suffix=('화저30 냉저30', '번저30 냉저30', '카저16'))      # 냉기 저항 하나가 두 칸을 채운다
    if finds._goal_queries(twice, 1)[0] or len(finds._goal_queries(twice, 1)[1]) != 6 or finds._goal_queries(GOALS[0], 0)[0]:
        bad.append('합칠 수 없는 목표를 합치거나 나누지 못한다')
    return bad, seen, met


def before():
    """훑어보는 찾기만 10분 안의 같은 조건에 앞의 답을 주고, find와 채우기는 늘 새로 묻는다"""
    bad, sent = [], []
    with _apart():
        os.environ['POE_MARKET'] = ''
        raws = {e['id']: e for e in site._answers()[0]['entries'] if e}
        q = query.parse(site._answers()[0]['body']['query'], count=20)
        q = replace(q, need=gamedata.needs('생명100 카저15'))
        turned = replace(q, need=tuple(replace(n, label='다른 낱말') for n in q.need[::-1]))
        with mock.patch.object(site, 'search', lambda body, n, *a: sent.append(n) or site.Answer(base.now(), 99, False, dict(list(raws.items())[:n]), 'PoB', None, None)):
            first, clock = finds.browse(q), datetime.datetime.now(store.KST)
            for what, ask, minutes, want in (('차례와 낱말만 다른 것', lambda: finds.browse(turned), 9, 0), ('덜 받는 것', lambda: finds.browse(replace(q, count=3)), 9, 0), ('더 받는 것', lambda: finds.browse(replace(q, count=30)), 0, 1),
                                             ('--fresh', lambda: finds.browse(q, True), 0, 1), ('값을 매기는 찾기', lambda: finds.find(q), 0, 1), ('11분 뒤', lambda: finds.browse(q), 11, 1)):
                sent.clear()
                with mock.patch.object(site, 'now', lambda: (clock + datetime.timedelta(minutes=minutes)).isoformat(timespec='seconds')):
                    r = ask()
                if len(sent) != want or not want and (r.no not in range(first.no, first.no + 9) or f'{minutes}분 전 답' not in r.note):
                    bad.append(f'{what}: 물음 {len(sent)}번, 바라는 것 {want}번. {r.note}')

    def refuse(body, n, *a):
        sent.append(n)
        if len(sent) == 1:
            raise ToolError('bad_input', '너무 복잡하다')
        return site_answer()
    sent.clear()
    with _apart(), mock.patch.object(site, 'search', refuse), mock.patch.object(base, 'log', lambda *a, **k: None):
        if len(finds.find_goal(GOALS[0], 1)) != 6 or sent != [finds.COLLECT] * 7:
            bad.append(f'거절된 합친 검색을 나누지 않는다: {sent}')
        sent[:] = [0]
        if len(finds.find_goal(GOALS[0], 1, each=True, fresh=True)) != 6 or sent[1:] != [finds.COLLECT] * 6:
            bad.append(f'--each가 빠진 칸마다 묻지 않는다: {sent[1:]}')
    with _apart(), mock.patch.object(site, 'search', lambda *a: replace(site_answer(), total=60)):
        one, many = finds.find_goal(GOALS[0], 1), finds.find_goal(GOALS[0], 1, each=True)
        if '--each(검색 6번)' not in (one[0].note or '') or any('--each' in (r.note or '') for r in many):
            bad.append(f'덜 본 것을 보는 길을 말하지 않는다: {one[0].note}')
    return bad


def gather():
    """50개를 넘으면 이어 받고, 창고에서 24시간 안에 본 것은 다시 안 받고, 차례가 어긋난 저장된 값은 어차피 보내는 받기의 빈자리에서 새로 받나. 값을 매기는 find는 다 받는다. 아무것도 보내지 않는다"""
    with open(os.path.join(SAVED, '루비.json'), encoding='utf-8') as f:
        raw = next(e for e in json.load(f)['entries'] if e)
    price, asked, got, gave, bad = {f'{i:064x}': float(i) for i in range(1, 131)}, [], [], [], []
    ok, clock = lambda b: {'status': 200, 'headers': {}, 'body': b}, [datetime.datetime.now(store.KST)]

    class Pob:
        def search(self, body):
            span = body['query']['filters'].get('trade_filters', {}).get('filters', {}).get('price', {})
            hit = sorted((i for i, p in price.items() if span.get('min', 0) <= p <= span.get('max', 1e9)), key=price.get)
            asked.append(span)
            return ok({'id': 'x', 'total': len(hit), 'result': hit[:query.PAGE]})

        def fetch(self, ids, no):
            got.extend(ids)
            return ok({'result': [{**raw, 'id': i, 'listing': {**raw['listing'], 'price': {'amount': price[i], 'currency': 'exalted'}}} for i in ids]})

    def see(what, want, ask, hours=0):
        """want = (검색, 새로 받은 수, 돌려준 자리)"""
        asked.clear(), got.clear(), gave.clear()
        clock[0] += datetime.timedelta(hours=hours)
        r = ask()
        ex = [x.price.ex for x in r.listings]
        if (len(asked), len(got), len(gave)) != want or ex != sorted(ex) or len({x.id for x in r.listings}) != len(ex):
            bad.append(f'{what}: 검색 {len(asked)}, 받음 {len(got)}, 돌려준 자리 {len(gave)}, 바라는 것 {want}. 매물 {len(ex)}개 {ex[:3]}~{ex[-3:]}')
        return r
    q = query.new(base='루비', count=50)
    with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'POE_MARKET': '', 'POE_VAR': d}), mock.patch.object(site, '_by_pob', lambda use, *a: use(Pob())), mock.patch.object(limit, 'reserve', lambda *a: None), \
            mock.patch.object(limit, 'after', lambda *a: None), mock.patch.object(limit, 'back', gave.append), mock.patch.object(store, '_unit', lambda c: 1.0), mock.patch.object(base, 'now', lambda: clock[0].isoformat(timespec='seconds')):
        r = see('100개 모으기', (2, 98, 0), lambda: finds.browse(replace(q, count=100)))      # 둘째 검색은 50 × 0.97부터라 49와 50이 겹친다. 그 둘은 다시 안 받는다
        if len(r.listings) != 98 or '130개 가운데 싼 98개' not in r.note:
            bad.append(f'모은 수나 말이 다르다: {len(r.listings)}개, {r.note}')
        r = see('23시간 뒤', (1, 0, 1), lambda: finds.browse(q), 23)
        if not all(x.seen_at < r.at and x.alive for x in r.listings) or '저장된 것 50개' not in r.note:
            bad.append(f'저장된 것의 본 때가 안 남는다: {r.note}')
        from . import commands
        if (text := commands.text(r)).count('에 본 값') != 51:      # 모은 줄 하나와 매물마다 하나
            bad.append(f'언제 본 값인지 안 보인다: {text[:300]}')
        price[f'{5:064x}'], price['f' * 64] = 40.5, 0.5      # 다섯째가 값을 올렸고 새 매물이 하나 올라왔다
        r = see('값이 바뀐 것', (1, 2, 0), lambda: finds.browse(q), 0.5)
        if next(x for x in r.listings if x.id == f'{5:064x}').price.amount != 40.5:
            bad.append('차례가 어긋난 저장된 값을 새로 받지 않는다')
        see('값을 매기는 찾기', (1, 50, 0), lambda: finds.find(q))
        see('24시간이 지난 뒤', (1, 50, 0), lambda: finds.browse(q), 24.01)
        see('--fresh', (1, 50, 0), lambda: finds.browse(q, True))
        price.update({i: 7.0 for i in price})
        if '이어 묻지 못했다' not in (see('같은 값이 몰린 것', (2, 50, 1), lambda: finds.browse(replace(q, count=100), True)).note or ''):
            bad.append('이어 받지 못한 까닭을 말하지 않는다')
    return bad


def alike():
    """거래소가 준 답을 저장된 것으로 다시 걸러도 모두 맞나 -> (본 매물 수, 거를 수 없는 조건의 검색 수, 어긋난 것)"""
    n, skipped, bad = 0, 0, []
    for no in finds._numbers():
        r = finds.result(no)
        if not r.query or r.via == '창고' or not r.listings:
            continue
        if match.cannot(r.query):
            skipped += 1
            continue
        q = replace(r.query, price_ex=(None, None), listed_within=None)      # 값과 올린 때는 그때의 시세와 시각으로 걸었다
        for x in r.listings:
            n += 1
            if x.item.rarity == 'Unique' and not x.item.name:                     # 미확인 고유는 이름이 안 와서 창고에서 못 가린다
                continue
            if not match.matches(q, x) and not match.matches(q, replace(x, item=_again(x.item))):      # 분열 줄의 글과 번호를 엇갈려 읽은 옛 기록은 글로 다시 읽는다
                bad.append(f'{x.no} {x.item.rarity} {x.item.name} {x.item.base} {r.at[5:10]}: {q.note}')
    return n, skipped, bad


def shelves():
    """창고에서 고르기: 거래소에 안 묻고, 번호가 붙어 링크와 껴보기로 이어지고, 앞의 답으로 쓰이지 않고, 기간과 사라진 것과 못 거르는 조건을 가리나"""
    from . import cards
    bad = []
    with _apart():
        q = query.parse(site._answers()[0]['body']['query'], count=20)
        found, at = finds.find(q), datetime.datetime.fromisoformat(site.now())
        here = replace(q, price_ex=(None, None))      # 빈 폴더에는 시세가 없어 ex를 모른다
        never_ask = mock.Mock(side_effect=AssertionError('거래소에 묻는다'))
        later = lambda hours: mock.patch.object(site, 'now', lambda: (at + datetime.timedelta(hours=hours)).isoformat(timespec='seconds'))
        with mock.patch.object(site, 'search', never_ask), mock.patch.object(site, 'fetch', never_ask), later(1):
            r = finds.shelf([here])
            if {x.id for x in r.listings} != {x.id for x in found.listings} or finds._before(here) or r.query or any(x.alive is not None or x.seen_at != found.at for x in r.listings):
                bad.append(f'창고에서 고른 것이 찾은 것과 다르거나 앞의 답이 된다: {len(r.listings)}개')
            if finds.listing(r.listings[0].no).id != r.listings[0].id or finds.like_url(r.listings[0]) != found.url:
                bad.append('창고에서 고른 번호가 매물로 이어지지 않는다')
            store.put([], [r.listings[0].id])
            if r.listings[0].id in {x.id for x in finds.shelf([here]).listings}:
                bad.append('사라진 것을 본 매물을 창고에서 고른다')
        with later(25):
            if finds.shelf([here]).listings or finds.shelf([here]).no or not finds.shelf([here], 48).listings:
                bad.append('창고에서 보는 시간이 안 맞는다')
        if r.listings[1].id not in {x.id for x in finds.recheck([r.listings[1].no])} or found.url not in cards.card((r.listings[1].no,), {}):
            bad.append('창고에서 고른 번호를 다시 못 묻는다')
        for words, no in (('총저항50', True), ('빈접두1', False)):
            if bool(match.cannot(replace(q, need=gamedata.needs(words)))) != no:
                bad.append(f'못 거르는 조건을 잘못 가린다: {words}')
    return bad


def site_answer():
    return site.Answer(base.now(), 0, False, {}, 'PoB', None, None)


def check() -> ToolStatus:
    t = time.time()
    n, bad = queries()
    missed, whole, met = goals()
    bad += judge_query() + limits() + stops() + moves() + flow() + roads() + never() + again() + missed + before() + gather() + shelves()
    again_n, _, off = alike()
    bad += [f'거래소가 준 매물이 저장된 것으로는 조건에 안 맞는다: {x}' for x in off] if len(off) * 1000 > again_n else []      # 점검하는 사이에도 쌓이는 진짜 기록이라 1,000개에 하나까지는 말만 한다
    asked, wrong, _ = real(EACH)
    hit, lost, *_ = past()
    bad += [f'있는 매물을 막는다: {x}' for x in wrong] + [f'나왔던 검색을 막는다: {x}' for x in lost]
    read = len(store.stock(None, hours=24 * 365))
    if not read:
        bad.append('창고에서 읽은 매물이 없다')
    line = f'검색문 {n}개, 창고 매물 {read}개를 읽음, 매물 {sum(asked.values())}개와 나왔던 검색 {hit}개를 안 막음, 목표에 모자란 매물 {whole}개를 합친 검색({met}개가 맞음)이 안 빠뜨림, 거래소가 준 매물 {again_n}개가 저장된 것으로도 조건에 맞음{f"(어긋난 것 {len(off)}개: {off[0]})" if off else ""}, {time.time() - t:.0f}초' if not bad else f'{len(bad)}곳: ' + ' / '.join(b[:400] for b in bad[:5])
    return ToolStatus('market', not bad, line, None if not bad else 'app/market을 고친다')


if __name__ == '__main__':      # 창고 전부와 지난 검색 전부
    n, bad, off = real()
    hit, lost, zero, saved = past()
    print(f'매물 {sum(n.values())}개 가운데 막힘 {len(bad)}, 잘못 읽힌 것 {off}: ' + ', '.join(f'{k} {v}' for k, v in sorted(n.items())), *bad, sep='\n  ')
    print(f'나온 것이 있던 검색 {hit}개 가운데 막힘 {len(lost)}', *lost, sep='\n  ')
    n, skipped, bad = alike()
    print(f'거래소가 준 매물 {n}개를 저장된 것으로 다시 거르면 어긋남 {len(bad)}, 못 거르는 검색 {skipped}개', *bad, sep='\n  ')
    print(f'0건이던 검색 {zero}개 가운데 막힘 {len(saved)}', *saved, sep='\n  ')
