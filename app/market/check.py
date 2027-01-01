"""짧은 확인: 최근 5건 표본(finds/listings.db)과 핵심 검색·한도·창고 규칙만 확인한다. 거래소에 묻지 않는다."""
import contextlib, datetime, json, os, shutil, tempfile, time
from dataclasses import replace
from unittest import mock
from app import base, gamedata
from app.base import ToolError, dto
from app.contracts import GearGoal, Money, StatNeed, ToolStatus
from . import finds, limit, match, query, site, store

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved')
SAMPLE_N = 5


def health() -> ToolStatus:
    blocked = {x.policy: x.blocked_until for x in limit.limits() if x.blocked_until}
    used = max((x for x in limit.limits() if x.policy == 'search_pob'), key=lambda x: x.window_sec)
    line = f'쌓인 매물 {store.rows_count()}개, {limit.span(used.window_sec)} 검색 {used.used}/{used.limit}' + ''.join(f', {limit.NAMES[k]} 막힘({t[11:16]}까지)' for k, t in blocked.items())
    return ToolStatus('market', not blocked, line, 'poe limit' if blocked else None)


def _plain(x):
    no = sorted((f for g in x.get('stats') or [] if g['type'] == 'not' for f in g['filters']), key=str)
    keep = [{'type': g['type'], 'filters': g['filters'], **({'value': g['value']} if g.get('value') else {})} for g in x.get('stats') or [] if g['type'] != 'not' and g.get('filters')]
    f = {k: v['filters'] for k, v in (x.get('filters') or {}).items() if v.get('filters')}
    return {'stats': keep, 'not': no, 'filters': f, **{k: x.get(k) for k in ('status', 'type', 'name', 'term')}}


def recent_queries():
    """최근 5건 finds/*.json 검색문 왕복 확인"""
    n, bad = 0, []
    for no in finds._numbers()[-SAMPLE_N:]:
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
            bad.append(f'{no}: 검색문 불일치')
    return n, bad


def recent_db():
    """최근 5건 listings.db 매물 읽기 및 조건 검사"""
    bad, n = [], 0
    for r in store.rows("rarity IN ('Rare', 'Magic', 'Normal') AND category IS NOT NULL ORDER BY seen_at DESC LIMIT ?", (SAMPLE_N,)):
        item = store._item(r['item'])
        n += 1
        have = {}
        for line in item.lines:
            for stat, v in line.stats if line.kind not in ('implicit', 'rune', 'enchant') else ():
                have[stat] = v if v is None or have.get(stat) is None else have[stat] + v
        need = tuple(StatNeed(f'explicit.{s}', v, None, f'explicit.{s}') for s, v in have.items())
        if need and item.base and query.impossible(query.new(need=need, base=item.base)):
            try:
                fixed = gamedata.read_pob(item.raw_en.replace('Rarity: MAGIC', 'Rarity: RARE', 1)) if item.raw_en else item
            except ToolError:
                fixed = item
            have2 = {stat: v for l in fixed.lines if l.kind not in ('implicit', 'rune', 'enchant') for stat, v in l.stats}
            need2 = tuple(StatNeed(f'explicit.{s}', v, None, f'explicit.{s}') for s, v in have2.items())
            if need2 and query.impossible(query.new(need=need2, base=fixed.base)):
                bad.append(f"{r['id'][:12]} {item.base}: 있는 매물을 막음")
    return n, bad


def limits_and_query():
    bad = []
    q = query.new(category='armour.gloves', props_min={'방어도': 300, '젬 레벨': 19}, sums=((60, (('explicit.stat_3372524247', 1), ('explicit.stat_2901986750', 3))),))
    if query.parse(query.body(q)['query']) != q:
        bad.append('합/방어 수치 검색문 왕복 오류')
    lines = lambda policy, lane: [limit.line(n, s, policy, lane) for n, s, _ in limit.RULES[policy]]
    if [lines('search_pob', k)[-1] for k in limit.LANES] != [300, 450, 600]:
        bad.append('PoB 한도 몫 오류')
    if query.impossible(query.new(category='armour.boots', need=gamedata.needs('생명300'))) is None:
        bad.append('불가능 조건을 안 막음')
    if query.impossible(query.new(category='accessory.ring', need=gamedata.needs('카저35'))) is not None:
        bad.append('가능한 조건을 막음')
    return bad


@contextlib.contextmanager
def _apart():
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


def flow_and_shelf():
    bad = []
    with _apart():
        x = site._answers()[0]
        q = query.parse(x['body']['query'], count=10, note='확인')
        r = finds.find(q)
        if not r.listings or finds.result(r.no) != r or store.rows_count() != len(r.listings):
            bad.append('찾기·창고 저장 오류')
        here = replace(q, price_ex=(None, None))
        at = datetime.datetime.fromisoformat(site.now())
        with mock.patch.object(site, 'now', lambda: (at + datetime.timedelta(hours=1)).isoformat(timespec='seconds')):
            sr = finds.shelf([here])
            if {y.id for y in sr.listings} != {y.id for y in r.listings}:
                bad.append('창고 거르기 결과 불일치')
    return bad


def check() -> ToolStatus:
    n_q, bad = recent_queries()
    n_db, bad_db = recent_db()
    bad += bad_db + limits_and_query() + flow_and_shelf()
    return ToolStatus('market', not bad, f'최근 검색 {n_q}건 · 최근 매물 {n_db}건 · 한도/조건/창고 정상' if not bad else f'{len(bad)}곳: ' + ' / '.join(bad[:5]), None if not bad else 'app/market을 고친다')


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
