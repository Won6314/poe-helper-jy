"""돈 셈. 적을 때 굳힌 ex와 환율만 쓰고, 볼 때의 시세로 바꾸지 않는다."""
from __future__ import annotations

import collections

from app.contracts import LedgerItem, LedgerMoney, LedgerSummary

GUESS = "추정"       # 총액이 이 출처면 '약'이다


def cost(d: LedgerItem) -> float | None:
    """재료비(ex). 단계가 없거나 하나라도 모르면 None."""
    ex = [s.cost_ex for s in d.steps]
    return sum(ex) if ex and None not in ex else None


def both(d: LedgerItem) -> float | None:
    """산 값과 재료비를 다 알 때 그 합(ex)."""
    b, c = d.buy and d.buy.money.ex, cost(d)
    return None if b is None or c is None else b + c


def net(d: LedgerItem) -> float | None:
    """남은 돈(div) = 판 값 - 들어간 돈. 들어간 돈은 산 값과 재료비의 합, 모르면 적어 둔 총액이다."""
    if not d.sold:
        return None
    s, put = d.sold.money, both(d)
    if put is None and d.spent:
        if s.currency == d.spent.money.currency == "divine":
            return s.amount - d.spent.money.amount
        put = d.spent.money.ex
    if put is None or s.ex is None or not d.sold.ex_per_div:
        return None
    return (s.ex - put) / d.sold.ex_per_div


def guessed(d: LedgerItem) -> bool:
    return both(d) is None and bool(d.spent) and d.spent.source == GUESS


def rate(d: LedgerItem) -> float | None:
    """재료비를 div로 보일 환율: 팔았으면 판 때, 아니면 산 때."""
    return next((m.ex_per_div for m in (d.sold, d.buy) if m and m.ex_per_div), None)


def in_div(m: LedgerMoney) -> float | None:
    if m.money.currency == "divine":
        return m.money.amount
    return m.money.ex / m.ex_per_div if m.money.ex is not None and m.ex_per_div else None


def ratio(d: LedgerItem) -> float | None:
    """판 값 ÷ 마지막으로 권한 값."""
    asked = in_div(d.advised[-1]) if d.sold and d.advised else None
    got = in_div(d.sold) if asked else None
    return None if got is None else got / asked


def _avg(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def total(items: list[LedgerItem], n: int, unlinked: int) -> LedgerSummary:
    sold = [d for d in items if d.sold]
    nets = [x for x in map(net, sold) if x is not None]
    made = collections.defaultdict(list)
    for d in items:
        if d.made:
            made[d.way or "방법 안 적음"].append(d)
    ways = []
    for way, ds in sorted(made.items(), key=lambda kv: -len(kv[1])):
        left = _avg(map(net, ds))
        ways.append((way, len(ds), sum(d.sold is not None for d in ds), left))
    return LedgerSummary(items=tuple(items[::-1][:n]), sold=len(sold), net_div=sum(nets) if nets else None,
                         counted=len(nets), skipped=len(sold) - len(nets), ways=tuple(ways), total=len(items),
                         approx=sum(net(d) is not None and guessed(d) for d in sold), unlinked=unlinked,
                         sold_avg_div=_avg(in_div(d.sold) for d in sold), sold_vs_asked=_avg(map(ratio, sold)))
