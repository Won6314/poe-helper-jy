"""짧은 확인: 대표 레어 3건과 핵심 판정 규칙(동명 노드·서판·닌자 유니크·바닥 방어)만 확인한다. 거래소에 묻지 않는다."""
import contextlib, dataclasses, datetime, json, os
from unittest import mock

from app import base, gamedata, market, ninja
from app.contracts import FindResult, Listing, Money, ToolStatus, UniquePrice, UniqueTable
from app.value import fit, rare, sale

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved')
PSEUDO = 'pseudo.pseudo_total_elemental_resistance'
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


def _recorded(step):
    names = {PSEUDO: '합', **{f'equip.{k}': v for k, v in EQUIP.items()}}
    return bool(step['some']), frozenset((names.get(x['id'], x['id']), x['min']) for x in step['stats'])


def _asked(q):
    loose = [x for _, xs in q.some for x in xs]
    return bool(loose), frozenset([(x.stat, x.min if x.min is not None else x.max) for x in (*q.need, *loose)] + [('합', low) for low, _ in q.sums] + list(q.props_min.items()))


@contextlib.contextmanager
def _then(r, item):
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
    if book:
        raise LookupError


def _said(line):
    line = line.removeprefix('팔기: ')
    return 'sell' if line.startswith('팔기') else 'junk' if line.startswith('버리기') else 'unknown'


def _rares_sample():
    """v5.1 저장 레어 중 조건이 맞는 대표 3건까지 값·판정 일치 확인"""
    checked, bad = 0, []
    for r in _read('rares.json'):
        if r['version'] != 'score-v5.1' or not r['says']:
            continue
        item, last = gamedata.read_clip(r['text']), r['steps'][-1]
        old = last['floor_ex'] if last['n'] >= 3 else next((s['prices_ex'][0] for s in r['steps'] if s['n']), None)
        try:
            with _then(r, item):
                p = sale._price(item, item.name)[0]
        except LookupError:
            continue
        checked += 1
        if not ((p.best.ex == old or old is None and p.best.kind != 'search') and p.verdict == _said(r['says'])):
            bad.append(f"레어 {r['name']}: 옛 {old}/{_said(r['says'])} ≠ 새 {p.best.ex}/{p.verdict}")
        if checked >= 3:
            break
    if not checked:
        bad.append('견줄 레어 표본 없음')
    return checked, bad


def _unique_one():
    got, rolls = gamedata.unique('물결 분쇄기'), gamedata.unique_rolls('물결 분쇄기')
    put = lambda s, v: v if s not in rolls else (sum(rolls[s]) / 2 if rolls[s][0] < 0 else rolls[s][0] + (rolls[s][1] - rolls[s][0]) * 0.3)
    low = dataclasses.replace(got, identified=True, skills={'Anchor Drop': 19}, lines=tuple(dataclasses.replace(l, stats=tuple((s, put(s, v)) for s, v in l.stats)) for l in got.lines))
    rows = (UniquePrice(name='Tidebreaker', base=low.base_en, ex=4.0, listings=4844, corrupted=False, options=0, rolls=(), skills=(), at=base.now()),)
    with mock.patch.object(ninja, 'unique_prices', lambda **_: UniqueTable(1, base.now(), 18.0, rows, {})), mock.patch.object(sale, '_saved', lambda *a: None), mock.patch.object(sale, '_keep', lambda *a: None):
        p = sale.price(low)
    return [] if (p.verdict, p.best.ex, p.best.kind) == ('sell', 4.0, 'table') else [f'닌자 유니크 오류: {p.verdict} {p.best.ex} {p.best.kind}']


def _low_one():
    item = dataclasses.replace(gamedata.read_lines('루비 반지', ['생명력 최대치 +12']), identified=True)
    find = lambda q, **_: FindResult(v=1, no=0, at=base.now(), query=q, total=0, cut=False, first_is_cheapest=True, via='창고', via_why=None, url='', listings=(), note=None)
    with mock.patch.object(market, 'find', find):
        band, p = rare.band(item), sale._price(item, item.base)[0]
    return [] if (band, p.verdict) == ('low', 'unknown') else [f'저점수 레어 오류: {band} {p.verdict}']


def _special_cases():
    """특출난(홈 통상 한계 초과 · 품질 > 20) 고유/레어/일반은 닌자·쓰레기분류·어림을 건너뛰고 sockets/quality/corrupted 고정 쿼리를 쓴다."""
    bad, asked = [], []
    now = base.now()

    def fake_find(q, **_):
        asked.append(q)
        rows = tuple(Listing(no=None, id=str(i), item=None, price=Money(1000.0 + i * 100, 'exalted', 1000.0 + i * 100),
                             seller=f'판매자{i}', listed_at=now, seen_at=now, alive=None, gold=None, capped=False, search='', url='') for i in range(3))
        return FindResult(v=1, no=0, at=now, query=q, total=10, cut=False, first_is_cheapest=True, via='창고', via_why=None, url='', listings=rows, note=None)

    helm = gamedata.read_clip("아이템 종류: 투구\n아이템 희귀도: 고유\n찬란한 슬픔\n레이스 두건\n--------\n홈: S S \n--------\n아이템 레벨: 82\n--------\n스킬 부여: 19레벨 광휘\n--------\n회피 83% 증가\n생명력 최대치 +39\n화염 저항 +28%")
    if sale.special(helm) != '특출난 · 2홈':
        bad.append(f'2홈 고유 특출난 판별 오류: {sale.special(helm)!r}')
    rows = (UniquePrice(name='Radiant Grief', base=helm.base_en, ex=4.2, listings=5000, corrupted=False, options=0, rolls=(), skills=(), at=now),)
    with mock.patch.object(ninja, 'unique_prices', lambda **_: UniqueTable(1, now, 18.0, rows, {})), \
            mock.patch.object(market, 'find', fake_find), \
            mock.patch.object(sale, '_saved', lambda *a: None), mock.patch.object(sale, '_keep', lambda *a: None):
        p = sale.price(helm)
        if not asked or p.best.kind != 'search' or asked[-1].sockets_min != 2 or asked[-1].corrupted is not False:
            bad.append(f'2홈 미타락 고유 쿼리 오류: kind={p.best.kind} q={asked[-1] if asked else None}')
        corr_q = dataclasses.replace(helm, sockets=1, quality=25, corrupted=True)
        asked.clear()
        p2 = sale.price(corr_q)
        if not asked or p2.best.kind != 'search' or asked[-1].quality_min != 25 or asked[-1].corrupted is not True:
            bad.append(f'25% 타락 고유 쿼리 오류: kind={p2.best.kind} q={asked[-1] if asked else None}')
        rare_helm = dataclasses.replace(gamedata.read_lines('레이스 두건', ['회피 10% 증가']), rarity='Rare', identified=True, sockets=2, ilvl=82, corrupted=False)
        asked.clear()
        p3 = sale._price(rare_helm, '레이스 두건')[0]
        if not asked or p3.best.kind != 'search' or not any(q.sockets_min == 2 and q.corrupted is False for q in asked):
            bad.append(f'2홈 저점수 레어 쿼리 오류: kind={p3.best.kind} q={asked}')
        chest = dataclasses.replace(gamedata.read_lines('정복자 판금 갑옷', []), rarity='Normal', identified=True, sockets=3, ilvl=82, corrupted=False)
        ck = sale._class(chest)[0]
        asked.clear()
        with mock.patch.object(sale, '_read_classes', return_value={ck: {'by': '검색', 'at': now, 'label': 'x'}}):
            p4 = sale._price(chest, '정복자 판금 갑옷')[0]
        if not asked or p4.best.kind != 'search' or asked[-1].sockets_min != 3 or asked[-1].corrupted is not False:
            bad.append(f'3홈 일반 갑옷 쓰레기분류 우회 실패: kind={p4.best.kind} q={asked}')
    return bad


def check() -> ToolStatus:
    n, bad = _rares_sample()
    bad += _unique_one() + _low_one() + _special_cases()
    return ToolStatus('value', not bad, ' / '.join(bad) or f'대표 레어 {n}건 + 닌자 유니크 1건 + 저점수 레어 1건 + 특출난 4건 정상', None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
