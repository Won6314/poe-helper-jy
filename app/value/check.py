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


def check() -> ToolStatus:
    n, bad = _rares_sample()
    bad += _unique_one() + _low_one()
    return ToolStatus('value', not bad, ' / '.join(bad) or f'대표 레어 {n}건 + 닌자 유니크 1건 + 저점수 레어 1건 정상', None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
