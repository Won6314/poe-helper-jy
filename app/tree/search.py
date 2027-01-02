"""더 나은 트리 찾기. 묶음(큰 노드와 거기까지의 길)을 1~3개 빼고 다시 채운 것을 근사 표로 전부 셈해, 위의 것만 engine으로 재서 나아지면 옮긴다.
막히면 재 둔 다른 트리로 돌아가 이어 가고, 그래도 막히면 가지째(포인트의 15~30%) 빼 본다. 남은 포인트는 큰 노드로 가는 길에만 쓴다."""
from __future__ import annotations

import dataclasses
import itertools
import json
import math
import os
import random
import time

import numpy as np

from app import base, engine
from app.base import ToolError
from app.contracts import EngineChange
from .approx import Table

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    _SRC = json.load(_f)["search"]

CPU = _SRC["cpu"]
REACH = _SRC["reach"]
STEP = _SRC["step"]
TURN = _SRC["turn"]
G = {}               # 갈라져 나온 프로세스가 물려받는 것


def tree_change(spec) -> EngineChange:
    none = {f.name: None for f in dataclasses.fields(EngineChange)}
    return EngineChange(**{**none, "kind": "tree", "slots": (), "carry": False, "fit_runes": (), "corrupted": False, "node_set": 0, "node_off": False, "tree": spec})


class Bench:
    """상태 배열을 engine으로 재고 점수를 매긴다. 같은 트리는 다시 재지 않는다"""
    def __init__(self, T, build, setup, goal, layout):
        self.T, self.build, self.setup, self.goal, self.layout = T, build, setup, goal, layout
        self.seen, self.count = {}, 0

    def _run(self, specs):
        self.count += len(specs)
        return engine.measure_trees(self.build, specs, self.setup) if specs else []

    def rate(self, ms):
        """[(점수, TreeSpec, Measurement)]"""
        key = [(m.tobytes(), self.T.anoint, self.T.level) for m in ms]
        new = list({k: m for k, m in zip(key, ms) if k not in self.seen}.items())
        specs = [self.T.spec_of(m) for _, m in new]
        for (k, _), sp, r in zip(new, specs, self._run(specs)):
            self.seen[k] = (self.goal.score(r), sp, r)
        # 민첩이나 지능만 모자라면 힘 칸을 바꿔 다시 잰다
        again = []
        for k, m in new:
            r = self.seen[k][2]
            dex, int_ = (math.ceil(max((r.values.get(a + n + ".need", 0) - self.goal.short.get(a + n, 0) - r.values.get(a + n + ".have", 0) for n in ("", "2", "3")), default=0) / 5) for a in ("dex", "int"))
            if not r.err and (dex > 0 or int_ > 0):
                sp = self.T.spec_of(m, max(0, dex), max(0, int_))
                if sp != self.seen[k][1]:
                    again.append((k, sp))
        for (k, sp), r in zip(again, self._run([sp for _, sp in again])):
            s = self.goal.score(r)
            if s > self.seen[k][0]:
                self.seen[k] = (s, sp, r)
        return [self.seen[k] for k in key]

    def score(self, ms):
        return [q[0] for q in self.rate(ms)]

    def table(self, m):
        """지금 트리 m에서 노드 표를 뽑는다. 같은 글의 안 찍은 작은 노드는 하나만 잰다"""
        T = self.T
        d, _ = T.dist([0] + np.flatnonzero(m).tolist())
        rep, of = {}, {}
        for k in range(1, T.n):
            i = T.ids[k]
            if d[k] > REACH or i == T.anoint:
                continue
            n = T.info[i]
            key = i if m[k] or T.big[k] or not (n.lines_en or T.attr[k]) else (n.lines_en, bool(T.attr[k]))
            of[k] = rep.setdefault(key, i)
        _, sp, r = self.rate([m])[0]
        if r.err:
            raise ToolError("engine", f"트리를 재지 못했다: {r.err}")
        at = engine.edit(self.build, [tree_change(sp)])
        here = dataclasses.replace(self.build, xml=at.xml, level=sp.level)
        raw = engine.node_table(here, self.setup, sorted(set(of.values())), self.layout.scenes, T.new_jewel or None, True)
        self.count += len(set(of.values()))
        return Table(T, self.layout, self.goal, m, r, raw, of)


# 묶음 빼기와 다시 채우기 (표만 쓴다)
def options(m, x, depth=12, top=10):
    """지금 트리에 붙일 수 있는 묶음: 큰 노드마다 칸 수별로 가장 이득인 길. [(이득/포인트, 이득, 무리, 길, 새 값)]"""
    T, tb, Z, A = G["T"], G["tb"], G["near"], G["nadj"]
    n, (c, a, b), mz, sets = len(Z), T.size(m), m[Z], tb.L.sets
    row = np.arange(n)
    s0 = [tb.part(s, x[s][None])[0] for s in range(len(sets))]
    gain = [tb.part(s, x[s] + G["nD"][s]) - s0[s] for s in range(len(sets))]
    found = []
    root = T.reach(m, False)[Z] if T.loose else mz      # 길 없이 찍힌 칸에서는 길을 잇지 못한다
    for gr in (1, 2, 3):
        side = (max(a, b), a, b)[gr - 1]
        lim = min(depth, T.total - c - side) if gr == 1 else min(depth, T.setmax - side, T.total - c - side)
        if lim <= 0 or not G["groups"][gr]:
            continue
        src = (root == 1) | (root == gr)
        src[0] = True
        allow = (~src & (mz != 1) & ((mz == 0) | (root > 0)) & ~G["npin"] if gr == 1 and not G["zone"] else mz == 0) & G["nok"]
        if gr > 1:
            allow &= ~G["nconly"]
        gg = sum((gain[s] * (mz != w + 1) if gr == 1 else gain[s] for s, w in enumerate(sets) if gr in (1, w + 1)), np.zeros(n))
        goal = allow & G["nbig"]
        # b1/b2: 그 노드에서 끝나는 가장 좋은 길과, 다른 이웃에서 온 그다음 길(바로 되돌아가는 길을 막는다)
        touch = np.append(src, False)[A].any(1)
        b1 = np.full(n + 1, -1e9)
        b1[:n][src] = 0
        b2, a1, par = b1.copy(), np.full(n + 1, -1), []
        for d in range(1, lim + 1):
            back = a1[A] == row[:, None]
            V = np.where(back, b2[A], b1[A]) + gg[:, None]
            V[~allow] = -1e9
            V[A == n] = -1e9
            V[touch if d > 1 else ~touch] = -1e9      # 트리에 바로 붙은 노드는 길의 첫 칸으로만
            j1 = V.argmax(1)
            v1 = V[row, j1]
            V[row, j1] = -1e9
            j2 = V.argmax(1)
            v2 = V[row, j2]
            par.append((A[row, j1], A[row, j2], a1))
            b1, b2, a1 = np.append(v1, -1e9), np.append(v2, -1e9), np.append(A[row, j1], -1)
            w = np.where(goal, v1, -1e9)
            for t in np.argsort(-w)[:5]:
                if w[t] > 1e-3:
                    found.append((w[t] / d, w[t], gr, d, int(t), par))
    paths, seen = [], set()

    def take(rows, cnt):
        for _, _, gr, d, t, par in rows:
            if cnt <= 0:
                return
            p, best = [t], True
            for q in range(d - 1, 0, -1):      # 끝에서부터 거꾸로
                k = int(par[q][0 if best else 1][p[-1]])
                best = par[q][2][k] != p[-1]
                p.append(k)
            f = (gr, frozenset(p))
            if len(f[1]) == d and f not in seen:
                seen.add(f)
                paths.append((gr, [int(Z[k]) for k in p]))
                cnt -= 1
    take(sorted(found, key=lambda q: -q[0]), top)
    take(sorted(found, key=lambda q: -q[1]), 4)
    c_, a_, b_ = T.size(m)
    for k in T.loose:      # 길 없이 바로 찍는 큰 노드
        if m[k] or not T.big[k] or tb.bad[k]:
            continue
        for gr, side in ((1, max(a_, b_)), (2, a_), (3, b_)):
            free = T.total - c_ - side if gr == 1 else min(T.setmax, T.total - c_) - side
            if free > 0 and G["groups"][gr] and (gr, frozenset([k])) not in seen:
                paths.append((gr, [k]))
    if not paths:
        return []
    X = [np.stack([x[s] + tb.D[s][[k for k in p if m[k] != w + 1 and gr in (1, w + 1)]].sum(0) for gr, p in paths]) for s, w in enumerate(sets)]
    v = sum(tb.part(s, X[s]) - s0[s] for s in range(len(sets)))
    out = [(float(v[i]) / len(p), float(v[i]), gr, p, tuple(y[i] for y in X)) for i, (gr, p) in enumerate(paths) if v[i] > 1e-3]
    return sorted(out, key=lambda q: -q[0])


def refill(m, first=0):
    """더 좋아지지 않을 때까지 포인트당 이득이 큰 묶음을 붙인다. first: 첫 묶음으로 몇째 후보를 쓸지"""
    T, m = G["T"], m.copy()
    x = G["tb"].vec(m)
    while True:
        o = []
        for q in options(m, x):
            t = m.copy()
            t[q[3]] = q[2]
            if T.fits(t):
                o.append(q)
        if first:      # 포인트당 이득 순과 총이득 순을 번갈아
            mix = [z for p in itertools.zip_longest(o, sorted(o, key=lambda q: -q[1])) for z in p if z]
            o = [z for i, z in enumerate(mix) if not any(z is y for y in mix[:i])]
        if first >= len(o):
            return m if first == 0 or not o else None
        q, first = o[first], 0
        m[q[3]] = q[2]
        x = list(q[4])


def _try(job):
    """(뺀 묶음 조합, 첫 후보 번호들) → 다시 채운 트리들"""
    combo, firsts = job
    T, tb = G["T"], G["tb"]
    if time.monotonic() > G["end"]:
        return []
    t = T.cut(G["m"], combo)
    if t is None:
        return []
    out = set()
    for f in firsts:
        r = refill(t, f)
        if r is None:
            break
        if len(firsts) > 1:      # 없어도 되는 작은 노드를 걷어 내고 다시 채운다
            c = T.prune(r, True)
            if (c != r).any():
                r = T.prune(refill(c), True)
        out.add(r.tobytes())
    return [(tb.score(np.frombuffer(k, "int8")), k, combo) for k in out]


def _spawn(jobs, chunk):
    if G["zone"]:
        return [z for q in jobs for z in _try(q)]
    with base.host.crew(CPU, __name__, "G") as p:
        return [z for r in p.imap_unordered(_try, jobs, chunk) for z in r]


def prepare(T, tb, m, end=math.inf, near=None, groups=(1, 2, 3)):
    """G를 채운다. near를 주면 그 칸들 안에서만 찾는다(작은 구역 대조)"""
    d, _ = T.dist([0] + np.flatnonzero(m).tolist())
    Z = np.flatnonzero(np.array(d) <= REACH) if near is None else np.asarray(near)
    loc = np.full(T.n + 1, len(Z), dtype=np.int64)
    loc[Z] = np.arange(len(Z))
    G.update(T=T, tb=tb, m=m, end=end, near=Z, nadj=loc[T.ADJ[Z]], nD=[D[Z] for D in tb.D], nbig=T.big[Z], nconly=T.conly[Z], npin=T.pinned[Z],
             nok=~tb.bad[Z], zone=near is not None, groups=[None] + [g in groups for g in (1, 2, 3)])


def _idle(m, U, rng):
    """점수에 보태는 것이 없는 묶음들(하한이 남아도는 방어 노드 따위). 함께 덜어 내면 하나씩으로는 안 보이는 자리가 빈다"""
    T, tb, out = G["T"], G["tb"], []
    s0 = tb.score(m)
    for q in rng.sample(U, len(U)):
        t = T.cut(m, [*out, q])
        if t is not None and tb.score(t) >= s0 - 0.02:
            out.append(q)
    return out


def diverse(rows, most=2):
    """(점수, …) 차례에서 점수가 같은 것은 most개까지만"""
    n = {}
    for r in rows:
        k = round(r[0], 2)
        n[k] = n.get(k, 0) + 1
        if n[k] <= most:
            yield r


def neighbours(T, m, frac=0.0, rng=None, count=6000):
    """frac 0: 묶음 0~3개를 전부. frac>0: 서로 가까운 묶음을 포인트의 frac만큼 가지째. 근사 점수가 큰 것부터 [(점수, 트리)]"""
    G["m"] = m
    U = T.units(m)
    if not frac:
        jobs = [((), range(24))] + [(c, range({1: 24, 2: 4, 3: 1}[n])) for n in (1, 2, 3) for c in itertools.combinations(U, n)]
        found, best = _spawn(jobs, 16), {}
        for v, _, c in found:
            best[c] = max(best.get(c, -1e9), v)
        found += _spawn([(c, range(1, 24)) for c in sorted(best, key=lambda c: -best[c])[:400] if c], 4)
        idle = {frozenset(_idle(m, U, random.Random(i))) for i in range(3)} - {frozenset()}
        jobs = {}
        for z, n in itertools.product(sorted(idle, key=len), (2, 1, 0)):
            jobs.update({tuple(sorted({*z, *c}, key=lambda q: q[0])): (8, 4, 1)[n] for c in itertools.combinations(U, n)})
        found += _spawn([(c, range(n)) for c, n in sorted(jobs.items(), key=lambda z: [q[0] for q in z[0]]) if len(c) > 1], 8)
    elif not U:
        return []
    else:
        near = {k: T.dist([k])[0] for k, _ in U}
        goal, jobs = frac * sum(T.size(m)), set()
        for _ in range(count):
            s, c, z = rng.choice(U), [], set()
            for q in sorted(U, key=lambda q: near[s[0]][q[0]] + rng.random() * 8):
                c.append(q)
                z |= q[1]
                if len(z) >= goal:
                    break
            jobs.add(tuple(sorted(c, key=lambda q: q[0])))
        found = _spawn([(c, (0, 1, 2)) for c in sorted(jobs, key=lambda c: [q[0] for q in c])], 8)
    out = {}
    for v, k, _ in found:
        out[k] = max(out.get(k, -1e9), v)
    out.pop(m.tobytes(), None)
    return [(v, np.frombuffer(k, "int8").copy()) for k, v in sorted(out.items(), key=lambda q: (-q[1], q[0]))]


MORE = {0.0: 0.15, 0.15: 0.22, 0.22: 0.30}


def walk(T, tb, m):
    """표만 보고 더 나아지지 않을 때까지 옮긴다. 작은 구역 대조에만 쓴다"""
    cur = tb.score(m)
    while True:
        L = [q for q in neighbours(T, m) if T.legal(q[1])]
        if not L or L[0][0] <= cur + 1e-6:
            return m, cur
        cur, m = L[0]


def climb(B, m, end, swap_only, groups):
    """잰 트리 가운데 점수가 가장 큰 것부터 펼친다 → (가장 나은 트리, 끝까지 봤나).
    나아지는 동안은 언덕 오르기와 같고, 막히면 전에 재 둔 다음 트리로 돌아가 다른 길을 간다: 첫 걸음의 작은 차이로 답이 갈리기 때문이다"""
    T, rng, frac, stuck = B.T, random.Random(1), 0.0, 0
    m = T.prune(m, True)
    cur = B.score([m])[0] if T.legal(m) else -1e18      # 포인트를 넘긴 채 시작했으면 넘지 않는 것 가운데 가장 나은 것으로 먼저 옮긴다
    best, top, been, pool, tb, seen = m, cur, set(), {}, None, []      # seen: 펼친 트리의 점수

    def mark(t):      # 큰 노드가 같으면 같은 트리로 본다
        return (t * T.big).tobytes()
    while time.monotonic() < end:
        been.add(mark(m))
        seen.append(round(cur, 2))
        if tb is None or stuck == 0:      # 돌아간 길에서는 앞의 표를 그대로 쓴다
            tb = B.table(m)
        prepare(T, tb, m, end - 15, groups=groups)      # 추린 것을 잴 시간은 남긴다
        L = list(diverse(q for q in neighbours(T, m, frac, rng) if T.legal(q[1]) and T.kept(q[1], m)))
        plus, was = tb.score(m) - cur, top
        for lo in range(0, 180, 60):
            q = L[lo:lo + 60]
            if not q or time.monotonic() > end:
                break
            V = B.score([t for _, t in q])
            off = sorted(abs(a - plus - v) for (a, _), v in zip(q, V))
            base.log("tree", "추린 것을 잼", n=len(q), best=round(max(V), 2), was=round(cur, 2), top=round(top, 2), frac=frac, off_mid=round(off[len(off) // 2], 2), left=round(end - time.monotonic()))
            for (_, t), v in zip(q, V):
                if v > pool.get(mark(t), (-1e9,))[0]:
                    pool[mark(t)] = v, t
            i = max(range(len(q)), key=V.__getitem__)
            if V[i] > top + STEP:
                best, top = q[i][1], V[i]
            if V[i] > cur + STEP:
                break
        if time.monotonic() > end:
            break
        if top > was:      # 가장 나은 트리가 새로 나왔다
            stuck, frac = 0, 0.0
        elif swap_only:
            return best, time.monotonic() < end - 15      # 끝이 가까우면 후보를 다 못 만든 것이라 끝까지 봤다고 하지 않는다
        elif frac:
            if frac not in MORE:
                return best, time.monotonic() < end - 15      # 끝이 가까우면 후보를 다 못 만든 것이라 끝까지 봤다고 하지 않는다
            frac = MORE[frac]
        else:
            stuck += 1
            frac = MORE[0.0] if stuck >= TURN else 0.0      # 여러 길이 다 막히면 가장 나은 트리에서 가지째 빼 본다
        left = [(v, k) for k, (v, _) in pool.items() if k not in been and v > -1e8 and seen.count(round(v, 2)) < 2]
        if frac or not left:
            frac, m, cur = frac or MORE[0.0], best, top
        else:
            cur, k = max(left)
            m = pool[k][1]
    return best, False


def toward(B, m, end, groups):
    """남은 포인트를 큰 노드로 가는 길의 앞부분에 쓴다. 다 가지 못해도 그쪽으로만 찍는다"""
    T = B.T
    while time.monotonic() < end:
        c, a, b = T.size(m)
        cand = {}
        for g in groups:
            side = (max(a, b), a, b)[g - 1]
            left = T.total - c - side if g == 1 else min(T.setmax - side, T.total - c - side)
            if left <= 0:
                continue
            root = T.reach(m, False)
            d, before = T.dist([0] + np.flatnonzero((root == 1) | (root == g)).tolist(), (m == 0) & ~(T.conly & (g > 1)))
            for k in [k for k in range(1, T.n) if T.big[k] and not m[k] and d[k] <= REACH]:
                p, j = [], k
                while before[j] is not None:
                    p.append(j)
                    j = before[j]
                t = m.copy()
                t[p[::-1][:left]] = g
                if T.legal(t):
                    cand[t.tobytes()] = t
        if not cand:
            return m
        tb = B.table(m)
        L = sorted(cand.values(), key=lambda t: -tb.score(t))[:40]
        V = B.score([m] + L)
        i = max(range(len(V)), key=V.__getitem__)
        if i == 0 or V[i] < V[0] + 0.02:
            return m
        m = L[i - 1]
    return m
