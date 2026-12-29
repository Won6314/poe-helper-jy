"""살 재료 훑기: 쌓인 매물마다 사서 올리면 얼마 남나. 모두 한 단계까지만 얕게 보고, 나은 것만 끝까지 편다."""
import multiprocessing
from dataclasses import replace

from app import base, gamedata, market, value
from app.base import ToolError
from app.contracts import CraftPath, FindQuery, Listing

from . import held, numbers

PROCS, DEEP = 4, 32                         # 프로세스 수, 끝까지 펼 매물 수
SHALLOW = dict(states=1, cells=3000, many=1)
_job = {}


def fits(q: FindQuery, x: Listing) -> bool:
    """훑기에서 가려 볼 조건: 베이스, 부위, 레벨, 올린 값"""
    lo, hi = q.price_ex
    return ((not q.base or x.item.base == q.base) and (not q.category or x.item.category == q.category) and x.price is not None and x.price.ex is not None
            and (lo is None or x.price.ex >= lo) and (hi is None or x.price.ex <= hi) and (q.ilvl[0] or 0) <= (x.item.ilvl or 0) <= (q.ilvl[1] or 100))


def usable(q: FindQuery) -> list[Listing]:
    """창고에서 제작을 셈할 수 있는 매물. 분열, 훼손, 제작을 모르는 옛 기록은 뺀다"""
    if not (q.base or q.category):
        raise ToolError('bad_input', '훑을 베이스나 부위가 있어야 한다')
    out = []
    for x in market.stock(q.category, q.base):
        if fits(q, x) and x.item.base:
            try:
                bad = held.why_not(x.item, _options(x.item.base))
            except ToolError:
                continue
            out += [] if bad else [x]
    return sorted(out, key=lambda x: x.id)


def _options(base):
    known = _job.setdefault('options', {})
    if base not in known:
        known[base] = gamedata.craft_options(base)
    return known[base]


def _one(given):
    i, how = given
    x = _job['rows'][i]
    try:
        h = held.Held(x.item, _options(x.item.base), _job['rules'], _job['prices'], value.guess, _job['budget'], **how)
        got = h.find(x.price.ex, _job['weights'].get(x.item.category, []), start=x.item.name or x.item.base, buy=x.price.ex)
    except (ToolError, RuntimeError, AssertionError) as e:        # 한 매물이 깨져도 나머지는 본다
        return i, None, None, f'{type(e).__name__}: {e}'
    first = lambda g: next((p for p, guessed in got.paths if guessed == g), None)
    return i, first(False), first(True), None


def run(q: FindQuery, rows: list[Listing], rules, prices, budget, weights) -> tuple[list[tuple[Listing, CraftPath]], list[tuple[Listing, CraftPath]], int]:
    """-> (출처 있는 확률로 남는 매물과 길, 추정이 든 것, 셈하다 실패한 수). 저마다 남는 돈이 큰 것부터 q.count개"""
    now = value.guess([x.item for x in rows])
    trust = lambda x, p: p.ex and 1 / held.TRUST <= x.price.ex / p.ex <= held.TRUST
    _job.update(rows=[x for x, p in zip(rows, now) if trust(x, p)], rules=rules, prices=prices, budget=budget, weights=weights)
    if not _job['rows']:
        return [], [], 0
    numbers.library()                        # 갈라지기 전에 만들어 둔다
    with multiprocessing.get_context('fork').Pool(min(PROCS, base.CPUS)) as pool:
        shallow = pool.map(_one, [(i, SHALLOW) for i in range(len(_job['rows']))], chunksize=4)
        deep = set()
        for at in (1, 2):
            deep |= {r[0] for r in sorted((r for r in shallow if r[at]), key=lambda r: (-r[at].net_ex, r[0]))[:DEEP]}
        full = pool.map(_one, [(i, {}) for i in sorted(deep)], chunksize=1)
    out = []
    for at in (1, 2):
        best = sorted((r for r in full if r[at]), key=lambda r: (not r[at].enough, -r[at].net_ex, _job['rows'][r[0]].id))[:q.count]
        out.append([(_job['rows'][r[0]], r[at]) for r in best])
    return *out, sum(bool(r[3]) for r in shallow + full)


def numbered(found: list[list[tuple[Listing, CraftPath]]], note: str) -> list[tuple[CraftPath, ...]]:
    """고른 매물에 검색 번호를 붙인다"""
    rows = list({x.id: x for part in found for x, _ in part}.values())
    if not rows:
        return [() for _ in found]
    no = {x.id: x.no for x in market.number(rows, note).listings}
    return [tuple(replace(p, listing=no[x.id]) for x, p in part) for part in found]
