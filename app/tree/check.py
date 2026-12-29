"""짧은 확인. ① 작은 구역의 트리를 모두 세어 묶음 탐색의 답과 견준다 ② 찾은 트리를 다시 잰 값이 character.compare와 같다.
python -m app.tree.check [구역 수] [찾는 분]"""
from __future__ import annotations

import copy
import dataclasses
import glob
import multiprocessing as mp
import os
import random
import resource
import shutil
import sys
import time

import numpy as np

from app import base, character, engine
from app.base import ToolError
from app.contracts import ToolStatus, TreeAsk
from . import core, search
from .approx import Layout
from .graph import Graph, plain
from .score import Goal, gain, slope

MOST = 60_000        # 구역 하나에서 세는 트리의 수
NAME = "확인용"
CURVE = {0.25: 7.1, 0.5: 2.0, 0.6: 1.55, 0.7: 1.29, 0.8: 1.13, 0.99: 1.0, 1: 1.0, 1.01: 1.0, 1.4: 0.97, 2: 0.79, 4: 0.157, 8: 0.00195}      # 사용자가 고른 곡선(12-29): 충분한 선의 배수 → 1%당 점수


def health() -> ToolStatus:
    n = len(glob.glob(glob.escape(core.folder()) + "/*/result.json"))
    plan = os.path.exists(base.var("tree", "plan.json"))
    return ToolStatus("tree", True, f"찾은 트리 {n}개, 화면에 쓰는 순서표 {'있음' if plan else '없음'}", None)


def _small(seed):
    """새로 쓸 수 있는 칸 몇십 개, 포인트 몇 개로 줄여 모든 트리를 센다 → (칸, 트리 수, 전수의 최고, 탐색의 최고)"""
    T0, tb, m = search.G["T"], search.G["tb"], search.G["m"]
    rng, T = random.Random(seed), copy.copy(T0)
    U = T.units(m)
    t = T.cut(m, rng.sample(U, min(6, len(U))))
    if t is None:
        return None
    start = T.prune(t, True)
    T.frozen = frozenset(np.flatnonzero(start).tolist())
    c0, a0, b0 = T.size(start)
    T.setmax, T.total = max(a0, b0) + 2, c0 + max(a0, b0) + 5
    edge = T.dist([0, *T.frozen])[0]
    near = [k for k in range(1, T.n) if T.big[k] and not start[k] and 2 <= edge[k] <= 4 and not tb.bad[k]]
    if not near:
        return None
    dc = T.dist([rng.choice(near)])[0]
    order = sorted((k for k in range(1, T.n) if not start[k] and edge[k] <= 5 and not tb.bad[k]), key=lambda k: (dc[k], k))
    for n in (30, 24, 19, 15, 11):      # 셀 수 있는 크기가 될 때까지 구역을 줄인다
        zone, seen, todo = sorted(order[:n]), {frozenset()}, [frozenset()]
        while todo and len(seen) <= MOST:
            got = dict(f := todo.pop())
            for g in (1, 2, 3):
                q = [sum(1 for x in got.values() if x == h) + (g == h) for h in (1, 2, 3)]
                side = max(a0 + q[1], b0 + q[2])
                if c0 + q[0] + side > T.total or side > T.setmax:
                    continue
                for k in zone:
                    if k in got or (g > 1 and T.conly[k]) or not any(j == 0 or start[j] in (1, g) or got.get(j) in (1, g) for j in T.adj[k]):
                        continue
                    h = f | {(k, g)}
                    if h not in seen:
                        seen.add(h)
                        todo.append(h)
        if len(seen) <= MOST:
            break
    else:
        return None
    best, trees, vec = tb.score(start), list(seen), tb.vec(start)
    for lo in range(0, len(trees), 5000):
        part = trees[lo:lo + 5000]
        v = sum(tb.part(s, np.stack([vec[s] + tb.D[s][[k for k, g in f if g in (1, w + 1)]].sum(0) for f in part])) for s, w in enumerate(tb.L.sets))
        for j in np.argsort(-v):
            if v[j] <= best:
                break
            t = start.copy()
            for k, g in part[j]:
                t[k] = g
            if T.legal(t) and (T.prune(t, True) == t).all():      # 막다른 작은 노드나 고리만 만드는 칸이 있으면 탐색도 안 찍는다
                best = float(v[j])
                break
    search.prepare(T, tb, start, near=sorted({0, *zone, *T.frozen}))
    _, got = search.walk(T, tb, start)
    s0 = tb.score(start)
    return len(zone), len(trees), best - s0, got - s0


def _rule():
    """유저세팅의 트리 기준. 점검은 정한 선이 없어도 돌아야 하므로, 빈 선은 `지금`의 값으로 채운다"""
    ch = character.get("지금")
    rule = core.setting.get(ch.setting).tree
    v = engine.measure([ch], core.setting.resolve(ch.setting, rule.put))[0].values
    return dataclasses.replace(rule, enough={**{k: v[k] for k in rule.raise_keys if v.get(k, 0) > 0}, **rule.enough})


def formula():
    """→ (충분한 선의 배수마다 1%당 점수의 글, 정한 곡선과 같은가). 1%당 점수는 0.1% 올려 본 점수의 10배.
    선의 1/4에서 4배까지 한 번에 뛴 점수가 0.1%씩 오르며 더한 것과 같은지도 본다"""
    got = {x: 10 * float(gain(x * 1.0005, x * 0.9995, 1.0)) for x in CURVE}
    step = np.arange(np.log(0.25), np.log(4), 0.001) + 0.0005
    small_steps = float(sum(0.1 * slope(step / np.log(2))))
    jump = float(gain(4.0, 0.25, 1.0))
    text = " ".join(f"{x:g}배 {p:.3g}" for x, p in got.items()) + f", 1/4에서 4배까지 {jump:.1f}(잘게 더하면 {small_steps:.1f})"
    return text, all(abs(p / CURVE[x] - 1) < 0.06 for x, p in got.items()) and abs(jump - small_steps) < 0.5


def small(count, say=lambda *z: None):
    """→ (맞은 구역, 센 구역)"""
    run = core.Run(TreeAsk(name=NAME, start="지금", level=character.get("지금").level, sets="all", lock=(), lock_all=False, ban=(), anoint=None, swap_only=True, keep_all=False, minutes=0, floor_from="now"), _rule())
    m = run.T.prune(run.T.now, True)
    search.prepare(run.T, run.B.table(m), m)
    with mp.get_context("fork").Pool(min(search.CPU, count), maxtasksperchild=1) as p:      # 구역마다 새 프로세스: 줄어든 트리가 남지 않게
        rows = [r for r in p.imap(_small, range(count)) if r]
    hit = 0
    for n, trees, best, got in rows:
        same = abs(best - got) < 1e-6
        hit += same
        say(f"칸 {n} · 트리 {trees:,} · 전수 {best:.3f} · 탐색 {got:.3f}" + ("" if same else "  ← 다름"))
    return hit, len(rows)


def curve(say=lambda *z: None):
    """기준 값을 모두 수렴 값으로 돌리고(선은 `지금` 값의 2배, 1배, 절반) 하한을 비운 채, 표의 점수와 PoB로 잰 점수를 견준다
    → (출발 트리에서의 차이, 묶음 하나씩 뺀 트리에서 점수 변화의 가장 큰 차이)"""
    run = core.Run(TreeAsk(name=NAME, start="지금", level=character.get("지금").level, sets="all", lock=(), lock_all=False, ban=(), anoint=None, swap_only=True, keep_all=False, minutes=0, floor_from="now"), _rule())
    keys = tuple(dict.fromkeys((*run.rule.raise_keys, *run.rule.floor, *run.rule.floor_abs)))
    enough = {k: run.goal.base[k] * (2, 1, 0.5)[i % 3] for i, k in enumerate(keys)}
    rule = dataclasses.replace(run.rule, raise_keys=keys, floor={}, floor_abs={}, enough=enough, weight={k: (1.0, 0.5)[i % 2] for i, k in enumerate(keys)})
    m = run.T.prune(run.T.now, True)
    _, _, r = run.B.rate([m])[0]
    goal = Goal.make(rule, dataclasses.replace(r, values=run.goal.base))
    B = search.Bench(run.T, run.build, run.setup, goal, Layout(run.setup, goal.up))
    tb = B.table(m)
    cuts = [t for u in run.T.units(m)[:12] if (t := run.T.cut(m, [u])) is not None]
    s0, *real = B.score([m, *cuts])
    gaps = [abs((tb.score(t) - tb.score(m)) - (s - s0)) for t, s in zip(cuts, real)]
    for t, s in zip(cuts, real):
        say(f"수렴: 묶음 하나 뺌 · 표 {tb.score(t) - tb.score(m):+.3f} · PoB {s - s0:+.3f}")
    return abs(tb.score(m) - s0), max(gaps, default=0.0)


def same_value(minutes, say=lambda *z: None):
    """찾은 트리를 measure_trees로 다시 잰 값과 compare의 값에서 다른 key"""
    ch = character.get("지금")
    try:
        r = core._find(TreeAsk(name=NAME, start="지금", level=ch.level, sets="all", lock=(), lock_all=False, ban=(), anoint=None, swap_only=True, keep_all=False, minutes=minutes, floor_from="now"), _rule())
        spec = character.sheet(r.character).tree
        rule = core.setting.get(ch.setting).tree
        have = character.sheet("지금").tree.jewels      # 새로 연 홈의 주얼은 `지금`에 없으니 넣었다고 칠 것으로 준다
        again = dataclasses.replace(spec, jewels=tuple(i for i in spec.jewels if i in have), fill={i: rule.new_jewel for i in spec.jewels if i not in have})
        got = engine.measure_trees(ch, [again], r.table.setup)[0]
        now = r.table.columns[0].now
        nodes = core.gamedata.nodes()
        T = Graph(nodes, spec, ch.level, rule, allow=spec.nodes)      # 순서표가 쓰는 지도
        locked = [i for i in spec.nodes if i in nodes and nodes[i].locked and plain(nodes[i])]
        flat = [i for i in {*spec.nodes, *T.ids} if i in nodes and nodes[i].kind == "image"]
        say(f"지도의 노드 {T.n}개, 그림뿐인 노드 {sum(n.kind == 'image' for n in nodes.values())}개 가운데 지도에 든 것 {len(flat)}개")
        say(f"찾기: 잰 횟수 {r.measured}, {r.stopped}, 넣음 {len(r.added)}, 뺌 {len(r.removed)}, 바뀐 % " + ", ".join(f"{k} {v:+.2f}" for k, v in r.table.columns[0].diff_pct.items() if v))
        say("주의:", " / ".join(r.table.columns[0].notes) or "없음")
        if got.err or now.err:
            raise ToolError("engine", got.err or now.err)
        return core.differs(got.values, now.values) + [f"잠긴 노드 {i}" for i in locked] + [f"그림뿐인 노드 {i}" for i in flat] + ([] if got.cond == now.cond else ["cond"])
    finally:
        try:
            character.remove(f"트리 {NAME}")
        except ToolError:
            pass
        shutil.rmtree(core.folder(NAME), ignore_errors=True)




def check(count: int = 4, minutes: float = 0.0, say=lambda *z: None) -> ToolStatus:
    try:
        hit, n = small(count, say)
        at, gap = curve(say)
        off = same_value(minutes, say)
    except ToolError as e:
        return ToolStatus("tree", False, f"확인하지 못함: {e.say}", e.fix)
    per, right = formula()
    ok = n > 0 and hit == n and not off and at < 1e-6 and right
    return ToolStatus("tree", ok, f"작은 구역 {hit}/{n} 같음, 1%당 점수 {per}, 수렴 점수의 표와 PoB 차이 {at:.3f}(묶음을 빼면 {gap:.2f}점까지), 찾은 트리의 값 {'같음' if not off else '다름: ' + ', '.join(off[:4])}", None)


if __name__ == "__main__":
    t = time.monotonic()
    print(check(int(sys.argv[1]) if len(sys.argv) > 1 else 4, float(sys.argv[2]) if len(sys.argv) > 2 else 0.0, print))
    gb = [resource.getrusage(w).ru_maxrss / 1e6 for w in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    print(f"{time.monotonic() - t:.0f}초, 최대 메모리 나 {gb[0]:.2f}GB, 자식 하나 {gb[1]:.2f}GB")
