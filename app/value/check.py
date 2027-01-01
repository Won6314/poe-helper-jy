"""짧은 확인. 옛 판정이 본 레어 50개(12-24~12-26)로 두 가지를 본다. 거래소에 묻지 않는다.

1. 검색 조건: 새 코드의 조건이 옛 코드(score-v5.1)의 것과 단마다 같은가. saved/old_queries.json은 옛 코드가 같은 복사 글로 만든 검색문이다.
2. 값과 판정: 그때 거래소가 준 답(saved/rares.json의 steps)을 그대로 주면 값과 팔기·버리기가 같은가. 조건이 같은 v5.1의 판정만 견줄 수 있다.
표를 보려면 python -m app.value.check"""
import contextlib, dataclasses, datetime, json, os
from unittest import mock

from app import base, gamedata, market, ninja
from app.base import ToolError
from app.contracts import FindResult, Listing, Money, ToolStatus, UniquePrice, UniqueTable
from app.value import fit, rare, sale

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved')
PSEUDO = 'pseudo.pseudo_total_elemental_resistance'     # 옛 기록에서 '원소 저항 합'의 이름
EQUIP = {'ar': '방어도', 'ev': '회피', 'es': '에너지 보호막'}


def health() -> ToolStatus:
    got = [m for m in map(fit.load, fit.CATS) if m and 'why' not in m]
    if not got:
        return ToolStatus('value', False, '잰 값 모델이 없다', 'poe price model --refit')
    old, held = min(got, key=lambda m: m['at']), sum('lack' in m for m in got)
    late = any(fit.age_s(fit.tried(m)) > fit.KEEP_S for m in got)
    return ToolStatus('value', not late, f"값 모델 {len(got)}부위{f'(매물이 적어 앞의 것을 쓰는 {held}부위)' if held else ''}, 가장 묵은 것 {old['category']} {old['at'][5:16]}", 'poe price model --refit' if late else None)


def _read(name):
    with open(os.path.join(SAVED, name), encoding='utf-8') as f:
        return json.load(f)


# ---- 검색 조건을 같은 모양으로 ----

def _new(q):
    """FindQuery -> 조건의 집합"""
    out = {('종류', q.category), ('베이스', q.base), ('이름', q.unique), ('등급', q.rarity), ('레벨', *q.ilvl), ('품질', q.quality_min), ('타락', q.corrupted), ('올린 때', q.listed_within)}
    out |= {(n.stat, n.min, n.max) for n in q.need} | {('방어', k, v) for k, v in q.props_min.items()}
    out |= {('몇 개 이상', n, frozenset((x.stat, x.min, x.max) for x in xs)) for n, xs in q.some}
    return out | {('합', low, frozenset(xs)) for low, xs in q.sums}


def _old(body):
    """옛 검색문 -> 조건의 집합"""
    q = body['query']
    f = {k: v['filters'] for k, v in q['filters'].items()}
    kind, level = f.get('type_filters', {}), f.get('type_filters', {}).get('ilvl', {})
    corrupted = {'true': True, 'false': False}.get(f.get('misc_filters', {}).get('corrupted', {}).get('option'))
    out = {('종류', kind.get('category', {}).get('option')), ('베이스', q.get('type')), ('이름', q.get('name')), ('등급', kind.get('rarity', {}).get('option', 'any')),
           ('레벨', level.get('min'), level.get('max')), ('품질', kind.get('quality', {}).get('min')), ('타락', corrupted), ('올린 때', f['trade_filters']['indexed']['option'])}
    out |= {('방어', EQUIP[k], v['min']) for k, v in f.get('equipment_filters', {}).items()}
    span = lambda x: (x['id'], x.get('value', {}).get('min'), x.get('value', {}).get('max'))
    for g in q.get('stats', ()):
        if g['type'] == 'and':
            out |= {span(x) for x in g['filters']}
        elif g['type'] == 'count':
            out.add(('몇 개 이상', g['value']['min'], frozenset(map(span, g['filters']))))
        else:
            out.add(('합', g['value']['min'], frozenset((x['id'], x['value']['weight']) for x in g['filters'])))
    return out


def conditions():
    """[(저장된 것, 아이템, 새 단들, 옛 단들)]. 단은 조건의 집합이다."""
    out = []
    for r, o in zip(_read('rares.json'), _read('old_queries.json')):
        item = gamedata.read_clip(r['text'])
        out.append((r, item, [_new(q) for q, *_ in sale.queries(item, fit.fresh(item.category))], [_old(s['body']) for s in o['steps']]))
    return out


# ---- 그때의 답을 그대로 주기 ----

def _brief(some, stats):
    """기록에 남은 만큼의 조건: (하나 빠져도 되나, {(이름, 하한)})"""
    return bool(some), frozenset(stats)


def _recorded(step):
    names = {PSEUDO: '합', **{f'equip.{k}': v for k, v in EQUIP.items()}}
    return _brief(step['some'], ((names.get(x['id'], x['id']), x['min']) for x in step['stats']))


def _asked(q):
    loose = [x for _, xs in q.some for x in xs]
    return _brief(loose, [(x.stat, x.min if x.min is not None else x.max) for x in (*q.need, *loose)] + [('합', low) for low, _ in q.sums] + list(q.props_min.items()))


@contextlib.contextmanager
def _then(r, item):
    """market.find가 그때의 답을 준다. 기록에 없는 조건이면 LookupError"""
    book, now = {_recorded(s): s for s in r['steps'] if s.get('stats')}, datetime.datetime.fromisoformat(r['at'])

    def one(i, ex, hours):
        at = (now - datetime.timedelta(hours=hours)).isoformat()
        return Listing(no=None, id=str(i), item=item, price=Money(ex, 'exalted', ex), seller=f'판매자{i}', listed_at=at, seen_at=at, alive=None, gold=None, capped=False, search='', url='')

    def find(q, **_):
        s = book.pop(_asked(q), None)
        if not s:
            raise LookupError
        rows = [one(i, ex, 1) for i, ex in enumerate(s['prices_ex'])] + ([one('묵은 것', s['stale_ex'], 72)] if s['stale_ex'] is not None else [])
        return FindResult(v=1, no=0, at=r['at'], query=q, total=s['total'], cut=False, first_is_cheapest=True, via='창고', via_why=None, url='', listings=tuple(rows), note=None)
    with mock.patch.object(market, 'find', find):
        yield
    if book:                    # 그때 찾은 단을 다 안 찾았다: 그 뒤 모델이 바뀌어 넓히는 단이 다르다
        raise LookupError


def _said(line):
    """옛 판정 줄 -> sell | junk | unknown"""
    line = line.removeprefix('팔기: ')
    return 'sell' if line.startswith('팔기') else 'junk' if line.startswith('버리기') else 'unknown'


def answers():
    """[(저장된 것, 옛 값, PriceReport | None(그때와 조건이 달라 못 견줌))]. 옛 판정이 v5.1인 것만"""
    out = []
    for r in _read('rares.json'):
        if r['version'] != 'score-v5.1' or not r['says']:
            continue
        item, last = gamedata.read_clip(r['text']), r['steps'][-1]
        old = last['floor_ex'] if last['n'] >= 3 else next((s['prices_ex'][0] for s in r['steps'] if s['n']), None)
        try:
            with _then(r, item):
                p = sale._price(item, item.name)[0]
        except LookupError:
            p = None
        out.append((r, old, p))
    return out


def empty():
    """비슷한 매물이 하나도 없을 때의 판정 [(저장된 것, 옛 판정의 글, 새 판정)]"""
    def find(q, **_):
        return FindResult(v=1, no=0, at=base.now(), query=q, total=0, cut=False, first_is_cheapest=True, via='창고', via_why=None, url='', listings=(), note=None)
    with mock.patch.object(market, 'find', find):
        return [(r, o['says'], sale._price(gamedata.read_clip(r['text']), r['name'])[0].verdict) for r, o in zip(_read('rares.json'), _read('old_queries.json'))]


def others():
    """유물, 노드 목걸이, 안 감정한 고유, 젬, 경로석 [(저장된 것, 새 단들, 옛 단들, PriceReport)]. 매물이 없다고 해서 마지막 단까지 간다."""
    out = []
    for r, o in zip(_read('others.json'), _read('old_others.json')):
        sent = []

        def find(q, **_):
            sent.append(_new(q))
            return FindResult(v=1, no=0, at=base.now(), query=q, total=0, cut=False, first_is_cheapest=True, via='창고', via_why=None, url='', listings=(), note=None)
        with mock.patch.object(market, 'find', find), mock.patch.object(sale, '_saved', lambda *a: None), mock.patch.object(sale, '_keep', lambda *a: None), mock.patch.object(sale, '_read_classes', dict), mock.patch.object(ninja, 'unique_prices', side_effect=ToolError('outside', '시험')):
            p = sale._price(gamedata.read_clip(r['text']), r['what'])[0]
        out.append((r, sent, [_old(s['body']) for s in o['steps']], p))
    return out


def low():
    """점수가 낮고 비슷한 매물도 없는 레어의 판정"""
    item = dataclasses.replace(gamedata.read_lines('루비 반지', ['생명력 최대치 +12']), identified=True)
    find = lambda q, **_: FindResult(v=1, no=0, at=base.now(), query=q, total=0, cut=False, first_is_cheapest=True, via='창고', via_why=None, url='', listings=(), note=None)
    with mock.patch.object(market, 'find', find):
        return rare.band(item), sale._price(item, item.base)[0]


def twins():
    """이름이 같은 할당 노드(복수 = 3188 Revenge, 17762 Vengeance)의 판정이 틀린 것 [글]. 값은 지어낸 것이다."""
    text = '아이템 종류: 목걸이\n아이템 희귀도: 일반\n뒤틀린 목걸이\n--------\n아이템 레벨: 80\n--------\n{ 향상 }\n할당 복수\n{ 향상 }\n할당 지속되는 독소\n--------\n{ 고정 속성 부여 }\n접두어 속성 부여의 최대 개수 -1개'
    jewel = dataclasses.replace(gamedata.read_clip(text), rarity='Unique', name='시험', base='루비', base_en='Ruby', category='jewel')
    a, b, c = '3188', '17762', '61741'
    both = gamedata.read_clip(text.replace('지속되는 독소', '복수'))          # 같은 이름이 두 줄: 둘 다 붙은 것
    cases = [       # (무엇, 아이템, {노드들: 값}, 검색 수, 판정, 값, 까닭에 남나)
        ('값이 같음', None, {}, 3, 'sell', 1, False), ('한쪽만 비쌈', None, {b: 30}, 4, 'unknown', 30, True), ('함께 붙은 것만 비쌈', None, {b: 2, b + c: 50}, 4, 'unknown', 50, True),
        ('조금 다름', None, {a: 5, b: 6}, 5, 'sell', 6, True), ('다른 노드가 더 비쌈', None, {b: 30, c: 40}, 5, 'sell', 40, False), ('한쪽은 매물 없음', None, {a: None, c: None}, 3, 'unknown', 1, True),
        ('고유 주얼', jewel, {b: 30}, 4, 'unknown', 30, True), ('둘 다 붙음', both, {b: 30}, 3, 'sell', 30, False)]
    bad = []
    for what, item, prices, n, verdict, ex, noted in cases:
        sent = []

        def ask(q, label):
            sent.append(q)
            v = prices.get(''.join(x.stat.split('|')[1] for x in q.need), 1)
            est = dataclasses.replace(sale.nothing('시험'), kind='none' if v is None else 'search', ex=v, enough=v is not None, n=0 if v is None else 3)
            return sale.Seen(est, None, est.n, False, False)
        with mock.patch.object(sale, '_ask', ask):
            p = sale._price(item or gamedata.read_clip(text), what)[0]
        got = len(sent), p.verdict, p.best.ex, '이름이 같은 노드가 둘' in p.best.why
        if got != (n, verdict, ex, noted) or p.best.enough == noted or {x.label for q in sent for x in q.need if a in x.stat or b in x.stat} != {'할당 복수(Revenge)', '할당 복수(Vengeance)'}:
            bad.append(f'{what}: {got} · {p.best.why}')
    tags = [t for i in ('45177', '48006') for _, t in sale._twins(sale.NODE + i, '할당', 'enchant')]
    return bad + ([] if len(set(tags)) == 4 else [f'영어도 같은 노드를 못 가름: {tags}'])


def tablets():
    """서판의 판정이 틀린 것 [글]. 값은 지어낸 것이다. 네 옵션: 마법 몬스터(a), 희귀 몬스터 수(b), 공물 감소(c), 징조일 확률(d)"""
    line = '{{ {}어 속성 부여 "시험" (등급: 1) }}\n{}\n'
    a, b, c, d = 'stat_3873704640', 'stat_3793155082', 'stat_2282052746', 'stat_4219853180'
    head = '아이템 종류: 서판\n아이템 희귀도: {}\n{}의식 서판\n--------\n아이템 레벨: 80\n--------\n{{ 고정 속성 부여 }}\n지도에 의식 제단 추가\n잔여 사용 횟수 7회\n--------\n'
    body = ''.join(line.format(k, t) for k, t in (('접두', '지도에 마법 몬스터 36(30-40)% 증가'), ('접두', '지도에 희귀 몬스터 수 25(20-30)% 증가'),
                   ('접미', '지도 내 의식 제단에서 헌정품을 무작위 변경하는 데 소모되는 공물 점수 30(30-20)% 감소'), ('접미', '지도 내 의식 헌정품이 징조일 확률 35(30-70)% 증가')))
    odd = line.format('접미', '지도에 없는 시험 옵션 2회 허용')
    four = frozenset((a, b, c, d))
    cases = [       # (무엇, 글, {옵션들: (값, 매물 수)}, 검색 수, 판정, 값)
        ('옵션 모두로 충분', body, {four: (40, 3), d: (90, 3)}, 1, 'sell', 40), ('옵션 하나가 비쌈', body, {four: (None, 0), d: (90, 3)}, 5, 'sell', 90),
        ('둘이 함께면 더 비쌈', body, {four: (None, 0), c: (5, 3), d: (9, 3), frozenset((c, d)): (70, 3)}, 6, 'sell', 70),
        ('한 옵션은 매물이 없음', body, {four: (None, 0), d: (9, 3), b: (None, 0)}, 5, 'unknown', 9), ('못 읽은 줄', body + odd, {four: (40, 3)}, 1, 'unknown', 40)]
    bad = []
    for what, text, prices, n, verdict, ex in cases:
        sent = []

        def ask(q, label):
            sent.append(q)
            key = frozenset(x.stat.split('.')[1] for x in q.need if not x.stat.startswith('pseudo.'))
            v, k = prices.get(key) or prices.get(next(iter(key)) if len(key) == 1 else None) or (1, 3)
            return sale.Seen(dataclasses.replace(sale.nothing('시험'), kind='none' if v is None else 'search', ex=v, enough=k > 2, n=k), None, k, False, False)
        item = gamedata.read_clip(head.format('희귀', '시험\n') + text)
        with mock.patch.object(sale, '_ask', ask):
            p = sale._price(item, what)[0]
        got = len(sent), p.verdict, p.best.ex
        if got != (n, verdict, ex) or any(q.base != '의식 서판' or [x.min for x in q.need if x.stat.startswith('pseudo.')] != [7] for q in sent) or ('못 읽은 옵션' in p.best.why) != (odd in text):
            bad.append(f'{what}: {got} · {p.best.why}')
    item = gamedata.read_clip(head.format('마법', '') + body.split('{ 접미')[0])
    key, q = sale._class(item)
    if '남은 횟수>=7' not in key or len(q.need) != 3:
        bad.append(f'마법 서판의 분류에 남은 횟수나 옵션이 없음: {key}')
    count = rare.need(a, 2.0, rare.FIRST, '헌정품 무작위 변경 추가 2회 허용'), rare.need(a, 30.0, rare.FIRST, '마법 몬스터 30% 증가')
    return bad + ([] if [x.min for x in count] == [2, 25.5] else [f'개수의 하한이 틀림: {count}'])


def waste():
    """더 찾거나 맨 베이스 값으로 덮은 것 [글]. 값은 지어낸 것이다"""
    gem = dataclasses.replace(gamedata.read_lines('에메랄드', ['공격 속도 3% 증가', '치명타 피해 보너스 15% 증가']), identified=True)
    name = dataclasses.replace(gem, rarity='Currency', name='경로석 (16등급)', base=None, base_en=None, category=None, ilvl=None, lines=(), props={}, quality=None)      # poe price <이름>
    bare = [(0.3, 1)] * 3
    cases = [       # (무엇, 아이템, 검색마다의 [(값, 몇 시간 전)], 일부만 왔나, 검색 수, 다시 찾기를 그만두나, 판정, 값, 믿을 만한가)
        ('하나 찾음', gem, [[(1327, 1)], bare], False, 1, False, 'unknown', 1327, False), ('묵은 비싼 것뿐', gem, [[(900, 90)], bare], False, 1, False, 'unknown', None, False),
        ('하나도 없음', gem, [[], []], False, 2, False, 'unknown', None, False), ('하나 빼면 있음', gem, [[], [(40, 1)] * 3], False, 2, False, 'sell', 40, True), ('일부만 왔지만 바닥', gem, [bare], True, 1, True, 'junk', 0.3, True),
        ('일부만 왔고 셋째가 비쌈', gem, [[(0.5, 1), (0.6, 1), (30, 1)]], True, 1, False, 'sell', 30, False), ('이름만 물은 경로석', name, [[(30, 1)] * 3], False, 1, False, 'sell', 30, True)]
    bad = []
    for what, item, pages, cut, n, stop, verdict, ex, enough in cases:
        sent, now = [], datetime.datetime.fromisoformat(base.now())

        def find(q, again=4, done=None):
            rows = tuple(Listing(no=None, id=str(i), item=item, price=Money(p, 'exalted', p), seller=f'판매자{i}', listed_at=(now - datetime.timedelta(hours=h)).isoformat(), seen_at=now.isoformat(),
                                 alive=None, gold=None, capped=False, search='', url='') for i, (p, h) in enumerate(pages[len(sent)]))
            sent.append((q, again, done(rows, now.isoformat())))
            return FindResult(v=1, no=0, at=now.isoformat(), query=q, total=100000 if cut or pages[len(sent) - 1] is bare else len(rows), cut=cut, first_is_cheapest=not cut, via='창고', via_why=None, url='', listings=rows, note=None)
        with mock.patch.object(market, 'find', find), mock.patch.object(sale, '_read_classes', dict), mock.patch.object(sale, '_mark', lambda *a: None), mock.patch.object(sale, '_table', lambda item: None), mock.patch.object(fit, 'fresh', lambda c: None):
            p = sale._price(item, what)[0]
        got = len(sent), sent[-1][2], p.verdict, p.best.ex, p.best.enough
        if got != (n, stop, verdict, ex, enough) or sent[0][1] != 1 or item is name and sent[0][0].corrupted is not None:
            bad.append(f'{what}: {got} · {p.best.why}')
    return bad


def uniques():
    """유니크를 닌자 기준 시세로 본 판정이 틀린 것 [글]. 값과 매물은 지어낸 것이고 굴림의 범위는 게임 자료의 것이다"""
    def made(name, at, **more):         # 굴림을 모두 범위의 그 자리에 둔 것. 음수인 옵션은 가운데
        got, rolls = gamedata.unique(name), gamedata.unique_rolls(name)
        put = lambda s, v: v if s not in rolls else (sum(rolls[s]) / 2 if rolls[s][0] < 0 else rolls[s][0] + (rolls[s][1] - rolls[s][0]) * at)
        return dataclasses.replace(got, identified=True, lines=tuple(dataclasses.replace(l, stats=tuple((s, put(s, v)) for s, v in l.stats)) for l in got.lines), **more)
    low, tide, coil = made('물결 분쇄기', 0.3), made('물결 분쇄기', 1), made('번개 도선', 1)
    lv = lambda n, skill='Anchor Drop': dataclasses.replace(low, skills={skill: n})
    plain = dataclasses.replace(made('번개 도선', 0.3), identified=False, name=None, lines=())
    cases = [       # (무엇, 아이템, 닌자의 (값, 매물 수, 고르는 옵션), 거래소의 답들(값, 매물 수), 검색 수, 판정, 값, 종류)
        ('닻 낙하 19레벨', lv(19), (4, 4844, 0), [], 0, 'sell', 4, 'table'), ('닻 낙하 20레벨', lv(20), (4, 4844, 0), [(7963, 3)], 1, 'sell', 7963, 'search'), ('20레벨, 매물 없음', lv(20), (4, 4844, 0), [(None, 0)], 1, 'unknown', 4, 'table'),
        ('20레벨, 조건에 없는 스킬', lv(20, 'No Such Skill'), (4, 4844, 0), [], 0, 'unknown', 4, 'table'), ('20레벨, 타락, 매물 없음', dataclasses.replace(lv(20), corrupted=True), (4, 4844, 0), [(None, 0)], 1, 'unknown', None, 'none'),
        ('낮은 굴림', low, (4, 4844, 0), [], 0, 'sell', 4, 'table'), ('낮은 굴림, 바닥', low, (0.2, 4844, 0), [], 0, 'junk', 0.2, 'table'), ('물결 분쇄기 높은 굴림', tide, (4, 4844, 0), [(900, 3)], 1, 'sell', 900, 'search'),
        ('번개 도선 높은 굴림', coil, (1.1, 3869, 0), [(93, 3)], 1, 'sell', 93, 'search'), ('높은 굴림, 한 개뿐', tide, (4, 4844, 0), [(900, 1)], 1, 'unknown', 900, 'search'),
        ('높은 굴림, 매물 없음', tide, (0.2, 4844, 0), [(None, 0)], 1, 'unknown', 0.2, 'table'), ('비싼 것', low, (5000, 90, 0), [(4800, 3)], 1, 'sell', 4800, 'search'), ('고르는 옵션', low, (4, 90, 2), [(50, 3)], 1, 'sell', 50, 'search'),
        ('닌자 매물이 적음', low, (4, 3, 0), [(50, 3)], 1, 'sell', 50, 'search'), ('타락', dataclasses.replace(low, corrupted=True), (4, 4844, 0), [(50, 3)], 1, 'sell', 50, 'search'), ('안 감정한 것', plain, (1.1, 3869, 0), [], 0, 'sell', 1.1, 'table')]
    bad = []
    for what, item, (ex, n, options), answers, asks, verdict, value, kind in cases:
        sent = []
        en = {r.ko: r.en for r in gamedata.names('Unique')}
        rows = tuple(UniquePrice(name=en[x], base=item.base_en, ex=ex, listings=n, corrupted=False, options=options, rolls=(), skills=(), at=base.now()) for x in [item.name or '번개 도선'])

        def ask(q, label):
            v, k = answers[len(sent)]
            sent.append(q)
            est = dataclasses.replace(sale.nothing('시험'), kind='none' if v is None else 'search', ex=v, enough=k > 2, n=k, search=market.ready(q, label))
            return sale.Seen(est, None if v is None else Money(v, 'exalted', v), k, False, False)
        with mock.patch.object(ninja, 'unique_prices', lambda **_: UniqueTable(1, base.now(), 18.0, rows, {})), mock.patch.object(sale, '_ask', ask), mock.patch.object(sale, '_saved', lambda *a: None), mock.patch.object(sale, '_keep', lambda *a: None):
            p = sale.price(item)
        got = len(sent), p.verdict, p.best.ex, p.best.kind
        level = [n for q in sent for n in q.need if n.stat == 'skill.anchor_drop' and n.min == 20]
        if got != (asks, verdict, value, kind) or bool(level) != ('20레벨' in what and asks > 0) or not p.best.search or kind == 'table' and '닌자 기준 시세' not in p.best.why:
            bad.append(f'{what}: {got} · {p.best.why}')
    return bad


def links():
    """거래소가 한도로 안 답할 때와 찾지 않고 정할 때에도 조건과 주소가 나오나 [(무엇, 나온 줄들, 빠진 것 | None)]"""
    blocked = ToolError('blocked', '한도', until='2026-12-27T17:20:00+09:00')
    plain = dataclasses.replace(gamedata.read_lines('루비 반지', ['마나 최대치 +12']), identified=True)
    belt = dataclasses.replace(plain, rarity='Normal', base='특수 허리띠', base_en='Utility Belt', category='accessory.belt', lines=(), ilvl=70)
    junk = {sale._class(belt)[0]: {'by': '시험', 'at': '2026-12-27', 'label': '시험'}}
    cases = [(r['name'], gamedata.read_clip(r['text']), {}, True) for r in _read('rares.json')] + [(r['what'], gamedata.read_clip(r['text']), {}, True) for r in _read('others.json')]
    cases += [('찾을 옵션이 없는 레어', plain, {}, False), ('쓰레기로 정한 분류', belt, junk, False), ('부수는 값', dataclasses.replace(belt, sockets=200), junk, False), ('미감정 레어', dataclasses.replace(plain, lines=(), identified=False), {}, False)]
    out, site = [], base.config().kakao['site'] + '/'
    for what, item, classes, asks in cases:
        with mock.patch.object(market, 'find', side_effect=blocked) as find, mock.patch.object(sale, '_saved', lambda *a: None), mock.patch.object(sale, '_keep', lambda *a: None), mock.patch.object(sale, '_read_classes', lambda: classes):
            p = sale.price(item)
        if p.best.kind == 'table' and not p.best.search:           # 화폐의 시세표 값에는 거래소 주소가 없다
            continue
        found = [e.search for e in (p.best, *p.tried) if e.search]
        asks = asks and p.best.kind != 'table'          # 닌자 기준 시세로 본 유니크는 묻지 않는다
        tag = '못 찾음' if asks else '값을 본 검색 아님'
        out.append((what, [f'{s.label} | {line}' for s in found for line in s.query.note.split('\n')],
                    None if found and all(s.url.startswith(site) and s.url.isascii() and s.query.note.startswith(f'넣은 조건({tag})') and s.label.endswith(tag) for s in found) and find.called == asks else f'{what}: 조건이나 주소가 안 나옴'))
    return out


def _same(old, r, p):
    return p is not None and (p.best.ex == old or old is None and p.best.kind != 'search') and p.verdict == _said(r['says'])


def check() -> ToolStatus:
    rows, got = conditions(), answers()
    same, both = sum(new == old for _, _, new, old in rows), sum(_same(old, r, p) for r, old, p in got)
    comparable = sum(p is not None for *_, p in got)
    thrown = sum(v == 'junk' for *_, v in empty())
    rest = others()
    bad = sum(sorted(map(sorted_text, new)) != sorted(map(sorted_text, old)) for _, new, old, _ in rest)
    (band, p), twin, slab, more, name, lost = low(), twins(), tablets(), waste(), uniques(), [x for *_, x in links() if x]
    return ToolStatus('value', both == comparable >= 10 and not thrown and not bad and not twin and not slab and not more and not name and not lost and (band, p.verdict) == ('low', 'unknown'),      # 값 모델을 날마다 다시 재므로 넓히는 단은 옛것과 점점 달라진다(12-27 37개, 12-28 34개). 수는 보이기만 한다
                      f'레어 {len(rows)}개 가운데 {same}개의 검색 조건이 옛 코드와 모든 단에서 같다. 그때의 답을 준 {comparable}개 가운데 {both}개의 값과 판정이 같다. 매물이 없을 때 버리기라고 한 것 {thrown}개. 다른 종류 {len(rest)}개 가운데 조건이 다른 것 {bad}개. 이름이 같은 노드의 판정이 틀린 것 {len(twin)}개. 서판의 판정이 틀린 것 {len(slab)}개. 더 찾거나 바닥 값으로 덮은 것 {len(more)}개. 닌자 기준으로 본 유니크가 틀린 것 {len(name)}개. 못 찾았을 때 조건과 주소가 빠진 것 {len(lost)}개' + ''.join(f'. {x}' for x in twin + slab + more + name + lost), None)


def _say(x):
    return x[0] + ' ' + ' '.join(f'{len(v)}개 {sorted(map(str, v))}' if isinstance(v, frozenset) else str(v) for v in x[1:])


def sorted_text(step):
    return ' / '.join(sorted(map(_say, step)))


def _show():
    say = _say
    for r, item, new, old in conditions():
        print(f"{'같음' if new == old else '다름'} {r['at'][5:16]} {r['cat']} {r['name']} ({r['version']}) 새 {len(new)}단 옛 {len(old)}단")
        for i in range(max(len(new), len(old)) if new != old else 0):
            a, b = (x[i] if i < len(x) else set() for x in (new, old))
            print(f'  {i + 1}단 새것에만: {sorted(map(say, a - b))}\n      옛것에만: {sorted(map(say, b - a))}')
    print()
    for r, old, p in answers():
        print(f"{'못 견줌' if p is None else '같음' if _same(old, r, p) else '다름'} {r['name']} 옛 {old} {_said(r['says'])} · 새 {p and p.best.ex} {p and p.verdict} · {r['says'][:60]}")
    print()
    for r, old, new in empty():
        if _said(old) != new:
            print(f"매물이 없을 때 다름 {r['name']} · 옛 {old[:60]} · 새 {new}")
    for r, new, old, p in others():
        a, b = {sorted_text(x) for x in new}, {sorted_text(x) for x in old}
        print(f"{'같음' if a == b and len(new) == len(old) else '다름'} {r['what']} {r['at'][5:16]} 새 {len(new)}번 옛 {len(old)}번 · 새 판정 {p.verdict} {p.best.kind} {p.best.ex} · 옛 {r['says'][0][:50]}")
        for t in sorted(a ^ b):
            print('   ' + ('새것에만 ' if t in a else '옛것에만 ') + t)
    for what, lines, lost in links():
        print(f"{lost or '주소 있음'} {what}", *lines, sep='\n   ')
    band, p = low()
    print(f'점수 {band}, 매물 없음 → {p.verdict} · {p.best.why}')


if __name__ == '__main__':
    _show()
    print(check().line)
