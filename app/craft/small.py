"""작은 문제의 전수 대조. 규칙대로 손으로 앞으로 센 것과, 뒤에서부터 푸는 것, 가진 아이템에서 앞으로 펼치는 것이 모두 같아야 한다."""
import os
import tempfile
from itertools import combinations

from . import numbers
from .numbers import ADD, CHANGE, ERASE, LOCK, MADE, MARK, OFFER, PLAIN_MARKS, RARITY, Action, Line, Raiser, Step, Table, codes, pack, read


def _solve(t, mode=0):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "x")          # 연 채로 두면 윈도우에서는 다른 쪽이 못 연다
        t.solve(path, mode)
        if mode != 2:
            return list(read(path))
        with open(path, encoding="ascii") as f:
            return [tuple(map(int, x.split())) for x in f.read().splitlines()]


def _reveal(cost, pool, side=-1, count=3, extra=-1, more=0):
    return Action(cost, (Step(ERASE, side, full=1), Step(ADD, side, pool=pool, count=count, extra=extra, more=more, direction_pool=0, flag=OFFER)), forbid=OFFER)


def by_hand():
    """손으로 센 답: 지울 줄이 무작위인 것, 완성품을 더 올리는 것, 묶음의 비중이 다른 셋을 보는 것"""
    lines = [Line(i // 3, i, 1, PLAIN_MARKS, [1]) for i in range(6)]
    xs = [9, 17, 24, 32, 40, 48]
    t = Table((3, 3), (6, 6, 1, 1), lines, [_reveal(1, 0)], {pack([x + OFFER if x == y else x for x in xs]): [10] for y in xs[3:]})
    x = next(v for v in _solve(t) if v.key == pack(xs))
    assert (x.value, x.probability) == (6.5, 0.75), x
    t = Table((1, 0), (1, 1, 1, 1), [Line(0, i, 1, PLAIN_MARKS, [1]) for i in range(2)], t.actions, {8: [5, 10], 18: [10, 3]}, (0, 0))
    got = {v.goal: v.value for v in _solve(t) if v.key == 8}
    assert got == {0: 9, 1: 10}, got
    lines, ends = [], {}
    for i, (total, junk) in enumerate([(2, 1), (3, 0), (5, 3), (7, 6)]):
        lines += [Line(0, i, 1, PLAIN_MARKS, [w]) for w in (junk, total - junk)]
        ends[8 * len(lines) + OFFER] = [10]
    x = next(v for v in _solve(Table((1, 0), (1, 1, 1, 1), lines, t.actions, ends)) if not v.key)
    assert abs(x.probability - (1 - 261 / 3400)) < 1e-10, x


def newer() -> str:
    """등급 올리기, 요구 레벨이 가장 낮은 줄 지우기, 후보 다시 뽑기. 손으로 센 답과, 앞뒤로 푼 것의 대조"""
    level = [[0.5, 0.5, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
    lines = [Line(i // 2, i, 1, PLAIN_MARKS, [1], levels=x) for i, x in enumerate(level)] + [Line(2, g, 1, 1, [0]) for g in (1, 0)]
    magic, normal, rare = 40, 48, 1 << 2
    lowest, add = Step(ERASE, lowest=1), Step(ADD, pool=0)
    actions = [Action(0.5, (lowest,)), Action(0.1, (Step(RARITY, n=1, minimum=1), add), rarities=1), Action(0.2, (add,), opened=1, rarities=2), Action(0.3, (Step(RARITY, n=2, minimum=2), add), rarities=2),
               Action(0.15, (Step(ERASE, n=-1), Step(RARITY, n=2, minimum=3), add, add, add), forbid=LOCK, rarities=3), Action(0.4, (lowest, add)), Action(0.2, (Step(ERASE),), rarities=rare | 2),
               Action(0.6, (Step(ADD, pool=0, direction_pool=0, count=2, rerolls=1, flag=OFFER),), forbid=OFFER)]
    table = lambda ends, acts=actions: Table((2, 2), (4, 4, 1, 1), lines, acts, ends, lower=((0, 0), (1, 1)))
    value = lambda t, key: next((x.value for x in _solve(t) if x.key == key), 0.0)
    # 첫 줄은 레벨 1이나 2가 반반, 둘째는 1, 셋째는 2다: 첫 줄이 지워질 확률은 1/2 × 1/2, 둘째는 나머지
    for gone, p in ((8, 0.25), (16, 0.75), (24, 0)):
        got = value(table({pack({8, 16, 24} - {gone}): [10]}, actions[:1]), pack([8, 16, 24]))
        assert abs(got - max(0, 10 * p - 0.5)) < 1e-9, (gone, got)
    # 분열된 둘째 줄은 건너뛴다: 첫 줄과 셋째 줄 가운데 첫 줄이 지워질 확률은 1/2 + 1/2 × 1/2
    assert abs(value(table({pack([17, 24]): [10]}, actions[:1]), pack([8, 17, 24])) - 7) < 1e-9
    # 네 줄 가운데 하나를 보여 줄 때 한 번 다시 뽑으면 1 − (3/4)²
    one = Action(0.6, (Step(ADD, pool=0, count=1, more=0, direction_pool=-1, rerolls=1),))
    two = Action(0.6, (Step(ADD, pool=0, count=2, rerolls=1),))
    assert abs(value(table({8: [10]}, [two]), 0) - (10 * (1 - 0.5 ** 2) - 0.6)) < 1e-9 and abs(value(table({8: [10]}, [one]), 0) - (10 * (1 - 0.75 ** 2) - 0.6)) < 1e-9
    # 진화 뒤 제왕: 두 줄이 차례와 상관없이 바라는 둘일 확률은 4줄에서 첫 줄 2/4, 다음은 남은 3줄 가운데 1. 첫 줄이 틀리면 버린다
    assert abs(value(table({pack([8, 16]): [100]}, [actions[1], actions[3]]), normal) - (0.5 * (100 / 3 - 0.3) - 0.1)) < 1e-9
    states = [pack([*xs, *m]) for m, cap in (((), (2, 2)), ((magic,), (1, 1)), ((normal,), (0, 0))) for n in range(5) for xs in combinations([8 * i + f for i in range(1, 5) for f in (0, LOCK, OFFER)], n)
              if len({x // 8 for x in xs}) == n and sum(x < 24 for x in xs) <= cap[0] and sum(x >= 24 for x in xs) <= cap[1] and sum(bool(x & OFFER) for x in xs) <= 1]
    ends = {k: [10 if {c >> 3 for c in codes(k)} == {1, 2, 4} else 0] for k in states}
    same = numbers.library().mirror_check(table(ends).data())
    assert same > 0, '새 동작의 한 단계 확률이 앞과 뒤에서 다르다'
    t, worst = table({k: v for k, v in ends.items() if v[0]}), 0.0
    back = {x.key: x.value for x in _solve(t)}
    for root in states:
        run = Raiser(t, root, 1e9, 10**6, 10**6, whole=True)
        run.solve([ends[k][0] for k in run.keys])
        worst = max(worst, abs(run.values(0)[0][0] - back.get(root, 0.0)))
    assert worst < 1e-4, f'새 동작을 앞으로 푼 값이 뒤에서 푼 것과 {worst} 다르다'
    return f'새 동작 상태 {len(states)}개, 한 단계 {same}개, 차이 {worst:.1e}'


FLAGS = (0, LOCK, OFFER, MADE, LOCK | MADE)
NORMAL = [8, 16, 32, 40]


def _problem():
    lines = [Line(i // 3, i, 1, sum(1 << f for f in FLAGS), [int(8 * i + 8 in NORMAL), int(i % 3 == 2), int(i == 5)]) for i in range(6)]
    actions = [Action(0.4, (Step(ADD, pool=0),)), Action(0.6, (Step(ERASE),)), _reveal(0.7, 0, count=2, extra=1, more=1), _reveal(0.3, 1)]
    actions += [Action(0.15 * k, (Step(ERASE, n=k, choose=1, exclude=OFFER),) + (Step(ADD, flag=LOCK, pool=0),) * k, forbid=LOCK) for k in (1, 2, 3)]
    actions += [Action(0.5, (Step(ERASE, destination=1), Step(ADD, side=1, pool=2, flag=f)), forbid=MADE, blocked=(5,)) for f in (MADE, MADE | LOCK)]
    actions += [Action(0.4, (Step(MARK, flag=LOCK, exclude=OFFER, minimum=2),), forbid=LOCK), Action(0.7, (Step(ERASE, n=2), Step(ADD, side=1, pool=2))),
                Action(0.8, (Step(ADD, pool=0), Step(MARK, flag=LOCK, exclude=OFFER))), Action(0.3, (Step(CHANGE, changes=((8, 16, 1.0),)), Step(ADD, pool=0))),
                Action(0.9, (Step(ERASE, side=0), Step(ADD, pool=0)))]
    return lines, actions


def _side(x):
    return int(x >= 32)


def _legal(xs):
    return (len({x // 8 for x in xs}) == len(xs) and sum(map(_side, xs)) <= 1 and sum(not _side(x) for x in xs) <= 2 and all(sum(bool(x & f) for x in xs) <= 1 for f in (OFFER, MADE)))


def _forward(states):
    """제작마다 규칙을 손으로 옮겨 앞으로 이은 (앞, 뒤, 제작). 풀이의 코드를 쓰지 않는다"""
    edges = set()
    for xs in states:
        def emit(i, ys):
            if _legal(ys):
                edges.add((pack(xs), pack(ys), i))

        def without(cut):
            return [x for x in xs if x not in cut]
        free = [x for x in xs if not x & LOCK]
        for x in NORMAL:
            emit(0, [*xs, x])
        for x in free:
            emit(1, without([x]))
            if not _side(x):
                for y in NORMAL:
                    emit(13, [*without([x]), y])
        if not any(x & OFFER for x in xs):
            for x in free if len(xs) == 3 else [None]:
                rest = without([x])
                for y in range(8, 49, 8):
                    if any(_side(y) == _side(z) and _legal([*rest, z]) for z in NORMAL):
                        emit(2, [*rest, y | OFFER])
                        if y not in NORMAL:
                            emit(3, [*rest, y | OFFER])
        if len(free) == len(xs):
            for n in range(1, 4):
                for cut in combinations([x for x in xs if not x & OFFER], n):
                    for new in combinations(NORMAL, n):
                        emit(3 + n, without(cut) + [y | LOCK for y in new])
            can = [x for x in free if not x & OFFER]
            if len(can) >= 2:
                for x in can:
                    emit(9, without([x]) + [x | LOCK])
        if not any(x & MADE or x // 8 == 6 for x in xs):
            for x in free:
                if _side(x) or not any(map(_side, xs)):
                    for i, f in ((7, MADE), (8, MADE | LOCK)):
                        emit(i, without([x]) + [48 | f])
        for pair in combinations(free, 2):
            emit(10, without(pair) + [48])
        for x in NORMAL:
            ys = [*xs, x]
            if _legal(ys):
                for y in ys:
                    if not y & (LOCK | OFFER):
                        emit(11, [i | LOCK if i == y else i for i in ys])
        for x in free:
            if x // 8 == 1 and _legal(rest := without([x]) + [x + 8]):
                for y in NORMAL:
                    emit(12, rest + [y])
    return edges


def both_ways() -> str:
    lines, actions = _problem()
    states = [xs for n in range(4) for xs in combinations([i * 8 + f for i in range(1, 7) for f in FLAGS], n) if _legal(xs)]
    ends = {pack(xs): [10 if {x // 8 for x in xs} in ({1, 2, 4}, {1, 2, 6}) else 0] for xs in states}
    t = Table((2, 1), (3, 3, 1, 1), lines, actions, ends)
    hand, back = _forward(states), set(_solve(t, 2))
    assert hand == back, (list(hand - back)[:4], list(back - hand)[:4])
    same = numbers.library().mirror_check(t.data())
    assert same > 0, '한 단계의 확률이 앞과 뒤에서 다르다'
    full = {v.key: v for v in _solve(t, 1)}
    t.ends = {k: v for k, v in ends.items() if v[0]}
    cut = {v.key: v for v in _solve(t)}
    assert set(full) == set(cut) and max(abs(full[k].value - cut[k].value) for k in full) < 1e-7
    # 여러 번 잇는 길: 가진 아이템마다 앞으로 펼쳐 푼 값과 확률이 뒤에서 푼 것과 같다
    worst = 0.0
    for xs in states:
        root = pack(xs)
        run = Raiser(t, root, 1e9, 10**6, 10**6, whole=True)
        run.solve([ends[k][0] for k in run.keys])
        v, act = run.values(0)
        want = full[root].value if root in full else 0.0
        worst = max(worst, abs(v[0] - want))
        if act[0] >= 0:
            i, p, spent, _ = run.flow(0, int(act[0]))
            sold = sum(q * (ends[run.keys[j]][0] - c) for j, q, c in zip(i, p, spent))
            worst = max(worst, abs(sold - want))
    assert worst < 1e-4, f'앞으로 푼 값이 뒤에서 푼 것과 {worst} 다르다'
    return f'상태 {len(states)}개, 이은 것 {len(hand)}개, 한 단계 {same}개, 앞뒤의 가장 큰 차이 {worst:.1e}'
