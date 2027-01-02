"""트리의 모양: 노드 지도 위의 상태 배열(0 안 찍음, 1 공용, 2 세트 1, 3 세트 2)과 그것을 고치는 일. 재지 않는다."""
from __future__ import annotations

import json
import os
import re

import numpy as np

from app import base
from app.base import ToolError
from app.contracts import TreeSpec

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    LEAP = json.load(_f)["leap_radius"]

SET_KO = {0: "공용", 1: "세트 1", 2: "세트 2"}
ATTR_KO = {"Strength": "힘", "Dexterity": "민첩", "Intelligence": "지능"}


def _default_attr() -> str:
    return base.config().build["default_attr"]


def plain(n) -> bool:
    """포인트로 찍는 노드인가. 시작점, 전직, 이웃 없는 노드(퀘스트 보상)와 그림뿐인 노드는 아니다"""
    return n.kind not in ("start", "ascendancy", "image") and bool(n.links) and "Mastery" not in n.en


def spent(spec: TreeSpec, nodes) -> tuple[int, int, int]:
    """쓴 포인트 (공용, 세트 1, 세트 2)"""
    n = [0, 0, 0]
    for i, s in spec.nodes.items():
        if i in nodes and plain(nodes[i]):
            if s > 2:
                raise ToolError("bad_input", "무기 세트 3에 찍은 트리는 다루지 않는다")
            n[s] += 1
    return n[0], n[1], n[2]


def linked(have, want, start, nodes) -> set[int]:
    """시작점에서 이어진 노드 가운데 have와 want의 자리가 같은 것. have, want: 노드 → 세트"""
    links = {i: set() for i in have.keys() | start}
    for i in links:
        for j in nodes[i].links:
            if j in links:
                links[i].add(j)
                links[j].add(i)
    kept = set(start)
    for g in (0, 1, 2):
        q = [i for i in kept if i in start or have[i] == 0]
        while q:
            for j in links[q.pop()]:
                if j not in kept and have.get(j) == g and want.get(j) == g:
                    kept.add(j)
                    q.append(j)
    return kept


def adrift(have, start, nodes) -> set[int]:
    """길 없이 찍힌 노드. PoB는 허무의 산물(From Nothing)의 반경 안에서만 이렇게 찍게 한다"""
    return have.keys() - linked(have, have, start, nodes)


def leap(xml, nodes) -> set[int]:
    """허무의 산물이 든 캐릭터가 길 없이 찍을 수 있는 큰 노드: 주얼에 적힌 키스톤의 반경 안. PoB의 셈과 같다(키스톤에서 잰 거리)"""
    if "From Nothing" not in xml:
        return set()
    names = set(re.findall(r"Passives in Radius of (.+?) can be Allocated", xml))
    keys = [n for n in nodes.values() if n.kind == "keystone" and n.en in names]
    return {i for i, n in nodes.items() if n.kind == "notable" and plain(n) and not n.locked
            and any((n.x - k.x) ** 2 + (n.y - k.y) ** 2 <= LEAP ** 2 for k in keys)}


class Graph:
    def __init__(self, nodes, spec: TreeSpec, level: int, rule, ban=(), allow=()):
        """nodes: gamedata.nodes(). allow: 잠겼거나 빼기로 한 것이라도 지도에 둘 노드(순서표에서 지금 찍혀 있는 것)"""
        self.info, self.spec, self.level = nodes, spec, level
        self.total, self.setmax = level - 1 + rule.passive_points, rule.set_points
        shut = {i for i, n in nodes.items() if n.locked} | set(ban)
        shut -= set(allow)
        self.fix = {i: s for i, s in spec.nodes.items() if i not in nodes or not plain(nodes[i])}
        ok = {i for i, n in nodes.items() if plain(n) and i not in shut}
        starts = [i for i, n in nodes.items() if n.kind == "start" and any(j in nodes and plain(nodes[j]) for j in n.links)]
        self.start = next((i for i in starts if i in spec.nodes), None)
        if self.start is None:      # 엔진이 시작점을 안 적었으면 찍은 노드가 붙어 있는 시작점
            self.start = next((i for i in starts if any(j in spec.nodes for j in nodes[i].links)), None)
        if self.start is None:
            raise ToolError("bad_input", "트리의 시작점을 찾지 못했다")
        links = {i: set() for i in ok | {self.start}}
        for i in links:
            for j in nodes[i].links:
                if j in links and j != i:
                    links[i].add(j)
                    links[j].add(i)
        seen, q = {self.start}, [self.start]
        while q:
            for j in links[q.pop()]:
                if j not in seen:
                    seen.add(j)
                    q.append(j)
        self.ids = [self.start] + sorted(seen - {self.start})
        self.ix = {i: k for k, i in enumerate(self.ids)}
        n = self.n = len(self.ids)
        self.adj = [sorted(self.ix[j] for j in links[i] if j in self.ix) for i in self.ids]
        width = max(map(len, self.adj))
        self.ADJ = np.full((n, width), n, dtype=np.int64)
        for k, a in enumerate(self.adj):
            self.ADJ[k, :len(a)] = a
        kind = [nodes[i].kind for i in self.ids]
        self.big0 = np.array([z in ("notable", "keystone", "jewel") for z in kind])
        self.sock = np.array([z == "jewel" for z in kind])
        self.conly = self.sock | np.array([z == "keystone" for z in kind])      # 공용으로만 찍는 것
        self.attr = np.array([z == "attribute" for z in kind])
        self.new_jewel = rule.new_jewel
        self.loose = frozenset()      # 길이 없어도 되는 칸(set_loose)
        self.now, self.lost = self.load(spec)
        self.anoint = spec.anoint
        self.keep = {self.ix[i]: None if s is None else s + 1 for i, s in rule.keep.items()
                     if i in self.ix and self.now[self.ix[i]] and (s is None or self.now[self.ix[i]] == s + 1)}
        self.frozen = frozenset()
        self.set_anoint(spec.anoint)

    def set_anoint(self, i):
        """바른 노드는 찍어도 더 얻는 것이 없으니 큰 노드로 보지 않는다. 길로는 지나갈 수 있다"""
        self.anoint, self.big = i, self.big0.copy()
        if i in self.ix:
            self.big[self.ix[i]] = False
            self.keep.pop(self.ix[i], None)

    def set_loose(self, ids):
        """길 없이 찍어도 되는 노드를 정하고 지금 트리를 다시 읽는다"""
        self.loose = frozenset(self.ix[i] for i in ids if i in self.ix)
        self.now, self.lost = self.load(self.spec)

    @property
    def pinned(self):
        """세트를 옮기면 안 되는 칸"""
        o = np.zeros(self.n, bool)
        o[list(self.frozen) + [k for k, g in self.keep.items() if g]] = True
        return o

    # 읽고 쓰기
    def load(self, spec):
        """TreeSpec → (상태 배열, 이 지도에서 찍을 수 없어 버린 노드)"""
        m, lost = np.zeros(self.n, "int8"), []
        for i, s in spec.nodes.items():
            if s > 2:
                raise ToolError("bad_input", "무기 세트 3에 찍은 트리는 다루지 않는다")
            if i in self.ix:
                m[self.ix[i]] = s + 1
            elif i in self.info and plain(self.info[i]):
                lost.append(i)
        m[0] = 0
        r = self.reach(m)
        return r, lost + [self.ids[k] for k in np.flatnonzero((m > 0) & (r == 0))]

    def spec_of(self, m, dex=0, int_=0, attr=None) -> TreeSpec:
        """상태 배열 → TreeSpec. 민첩·지능으로 골라 둔 칸이 빠지면 다른 공용 칸이 이어받고, dex와 int_만큼 더 바꾼다. attr를 주면 그대로 쓴다"""
        got = {self.ids[k]: int(m[k]) - 1 for k in range(1, self.n) if m[k]}
        nodes = {**self.fix, **got}
        slots = [i for i in sorted(nodes) if i in self.info and self.info[i].kind == "attribute"]
        default_attr = _default_attr()
        if attr is None:
            pick = {i: self.spec.attr[i] for i in slots if self.spec.attr.get(i, default_attr) != default_attr}
            free = [i for i in slots if i not in pick and nodes[i] == 0]
            for word, more in (("Dexterity", dex), ("Intelligence", int_)):
                want = sum(1 for v in self.spec.attr.values() if v == word) + more
                while sum(1 for v in pick.values() if v == word) < want and free:
                    pick[free.pop()] = word
        else:
            pick = attr
        jewels = tuple(i for i in self.spec.jewels if i in nodes)
        fill = {i: self.new_jewel for i in got if self.sock[self.ix[i]] and i not in jewels} if self.new_jewel else {}
        return TreeSpec(level=self.level, nodes=nodes, attr={i: pick.get(i, default_attr) for i in slots}, jewels=jewels, fill=fill, anoint=self.anoint)

    # 모양
    def reach(self, m, loose=True):
        """시작점에 이어진 것만 남긴다: 공용은 공용끼리, 세트는 공용과 자기 세트로. 길이 없어도 되는 칸은 그대로 두지만 거기서 더 잇지는 않는다"""
        L, r = m.tolist(), np.zeros_like(m)
        seen, q = {0}, [0]
        while q:
            for k in self.adj[q.pop()]:
                if L[k] == 1 and k not in seen:
                    seen.add(k)
                    q.append(k)
        r[list(seen)] = 1
        for g in (2, 3):
            s2, q = set(seen), list(seen)
            while q:
                for k in self.adj[q.pop()]:
                    if L[k] == g and k not in s2:
                        s2.add(k)
                        q.append(k)
                        r[k] = g
        if loose and self.loose:
            z = list(self.loose)
            r[z] = m[z]
        r[0] = 0
        return r

    def leaves(self, m):
        """막다른 작은 노드"""
        L = m.tolist()
        L[0] = 1
        return [k for k in range(1, self.n) if L[k] and not self.big[k]
                and sum(1 for j in self.adj[k] if L[j] and (L[k] == 1 or L[j] in (1, L[k]))) <= 1]

    def prune(self, m, full=False):
        """큰 노드로 이어지지 않는 작은 노드를 뺀다. full이면 없어도 나머지가 다 이어지는 작은 노드(고리)까지"""
        m = m.copy()
        held = self.frozen | set(self.keep)
        while True:
            q = [k for k in self.leaves(m) if k not in held]
            if not q:
                break
            m[q] = 0
        if full:
            for k in [k for k in self.rings(m) if not self.big[k] and k not in held]:
                if m[k]:
                    t = m.copy()
                    t[k] = 0
                    if (self.reach(t) == t).all():
                        m = self.prune(t)
        return m

    def rings(self, m):
        """고리에 든 칸. 고리 밖의 칸은 빼면 뒤가 끊긴다"""
        out = np.zeros(self.n, bool)
        for g in (2, 3):
            z = np.append((m == 1) | (m == g), False)
            z[0] = True
            while True:      # 끝 칸부터 벗겨 낸다
                keep = z[:-1] & (z[self.ADJ].sum(1) >= 2)
                if (keep == z[:-1]).all():
                    break
                z[:-1] = keep
            out |= z[:-1]
        out[0] = False
        return np.flatnonzero(out).tolist()

    def size(self, m):
        return tuple(int((m == g).sum()) for g in (1, 2, 3))

    def used(self, m):
        c, a, b = self.size(m)
        return c + max(a, b)

    def fits(self, m):
        c, a, b = self.size(m)
        return c + max(a, b) <= self.total and max(a, b) <= self.setmax

    def legal(self, m):
        return self.fits(m) and not (self.conly & (m > 1)).any() and bool((self.reach(m) == m).all())

    def kept(self, m, was):
        """빼지 않기로 한 것이 그대로인가"""
        return all(m[k] and (g is None or m[k] == g) for k, g in self.keep.items() if was[k])

    def units(self, m):
        """뺄 수 있는 묶음: 큰 노드 하나와, 그것이 빠지면 끊기거나 쓸모없어지는 것 전부"""
        out = []
        for k in range(1, self.n):
            if not m[k] or not self.big[k] or k in self.keep or k in self.frozen:
                continue
            t = m.copy()
            t[k] = 0
            t = self.prune(self.reach(t), True)
            if self.kept(t, m) and all(t[j] for j in self.frozen):
                out.append((k, frozenset(np.flatnonzero((m > 0) & (t == 0)).tolist())))
        return out

    def cut(self, m, combo):
        t = m.copy()
        for _, z in combo:
            t[list(z)] = 0
        t = self.prune(self.reach(t))
        return t if self.kept(t, m) and all(t[j] for j in self.frozen) else None

    def dist(self, src, ok=None):
        """src에서의 칸 수와 앞 칸. ok를 주면 그 칸만 밟는다"""
        d, before = [99] * self.n, [None] * self.n
        q = list(dict.fromkeys(src))
        for k in q:
            d[k] = 0
        for c in q:
            for j in self.adj[c]:
                if d[j] == 99 and (ok is None or ok[j]):
                    d[j], before[j] = d[c] + 1, c
                    q.append(j)
        return d, before

    def grow(self, m, ks):
        """ks까지 가까운 것부터 공용으로 잇는다. 길에 있던 세트 노드는 공용이 된다"""
        m, todo = m.copy(), [k for k in ks if m[k] != 1]
        while todo:
            r = self.reach(m, False)      # 길 없이 찍힌 칸에서는 잇지 못하고, 그 칸을 지나가지도 않는다
            ok = (~self.pinned | (m == 1)) & ((m == 0) | (r > 0))
            d, before = self.dist([0] + np.flatnonzero(r == 1).tolist(), ok)
            k = min(todo, key=lambda k: d[k])
            if d[k] == 99:
                raise ToolError("bad_input", f"{self.name(k)}까지 갈 길이 없다")
            todo.remove(k)
            while k and m[k] != 1:
                m[k] = 1
                k = before[k]
            m = self.reach(m)
        return m

    def name(self, k):
        n = self.info[self.ids[k]]
        return n.ko or n.en
