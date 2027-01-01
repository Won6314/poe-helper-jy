"""짧은 확인. 거래소에 묻지 않는다. saved/의 것은 2026-12-27에 실제로 찾은 답 하나다(검색문, 검색 답, 매물 원문)."""
import contextlib, json, os, shutil, tempfile, time
from dataclasses import replace
from unittest import mock
from app import base
from app.base import ToolError
from app.contracts import ToolStatus
from . import finds, limit, query, site, store

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved')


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


def check() -> ToolStatus:
    t = time.time()
    n, bad = queries()
    bad += judge_query() + limits() + stops() + moves() + flow() + roads()
    read = len(store.stock(None, hours=24 * 365))
    if not read:
        bad.append('창고에서 읽은 매물이 없다')
    line = f'검색문 {n}개, 창고 매물 {read}개를 읽음, {time.time() - t:.0f}초' if not bad else f'{len(bad)}곳: ' + ' / '.join(b[:400] for b in bad[:5])
    return ToolStatus('market', not bad, line, None if not bad else 'app/market을 고친다')
