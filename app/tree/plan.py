"""찍는 순서: `지금`에서 목표 트리까지의 순서표, 다음 할 일, 트리 화면의 표시. 목표와 자리가 같은 칸은 빼지 않는다."""
from __future__ import annotations

import os

import numpy as np

from app import base, character, engine, gamedata, setting
from app.base import ToolError, dto
from app.contracts import NextSteps, TreeMark, TreeMarks, TreePlan, TreeStep
from . import search
from .graph import ATTR_KO, Graph, adrift, linked, plain, spent
from .score import Goal

NOW = "지금"


def _path(goal):
    return base.var("tree", "orders", goal.replace("/", "_") + ".json")


def _use_path():
    return base.var("tree", "plan.json")


def _read(path) -> TreePlan | None:
    try:
        with open(path, encoding="utf-8") as f:
            return dto.load(TreePlan, f.read())
    except FileNotFoundError:
        return None


def _near(T, k, m):
    """게임에서 찾는 말: 찍혀 있는 가장 가까운 큰 노드에서 몇 칸인지"""
    d, _ = T.dist([k])
    q = [(d[j], j) for j in range(1, T.n) if j != k and m[j] and T.big0[j] and d[j] < 99]
    if not q:
        return "시작점 근처"
    n, j = min(q)
    return f"「{T.name(j)}」 " + ("바로 옆" if n == 1 else f"{n}칸")


def _taken(spec, nodes):
    """→ (포인트로 찍은 노드 → 세트, 시작점)"""
    return ({i: s for i, s in spec.nodes.items() if i in nodes and plain(nodes[i])},
            {i for i in spec.nodes if i in nodes and nodes[i].kind == "start"} or {i for i, n in nodes.items() if n.kind == "start"})


class Order:
    def __init__(self, goal, via, lock):
        self.build = character.get(NOW)
        rule = setting.get(self.build.setting).tree
        self.setup = setting.resolve(self.build.setting, rule.put)
        now = character.sheet(NOW).tree
        self.targets = []
        for lv, name in (*sorted(via.items()), (None, goal)):
            spec = character.sheet(name).tree
            c, a, b = spent(spec, gamedata.nodes())
            self.targets.append((max(self.build.level, lv or max(spec.level, min(100, c + max(a, b) + 1 - rule.passive_points))), spec))      # poe swap으로 만든 목표는 레벨이 지금 그대로라 드는 포인트로 센다
        specs = [s for _, s in self.targets]
        self.last = specs[-1]
        nodes = gamedata.nodes()
        self.T = T = Graph(nodes, now, self.targets[-1][0], rule, allow={i for s in (now, *specs) for i in s.nodes})
        T.set_loose({i for name in (NOW, *via.values(), goal) if "From Nothing" in character.get(name).xml for i in adrift(*_taken(character.sheet(name).tree, nodes), nodes)})
        T.set_anoint(self.last.anoint)
        self.rule, self.spec0 = rule, now
        self.lock = []
        for i in lock:
            if i not in T.ix or i not in self.last.nodes:
                raise ToolError("bad_input", f"{i}은 목표 트리에 없는 노드다")
            self.lock.append(T.ix[i])
        m0 = engine.measure([self.build], self.setup)[0]
        if m0.err:
            raise ToolError("engine", f"{NOW}을 재지 못했다: {m0.err}")
        self.goal = Goal.make(rule, m0)
        self.B = search.Bench(T, self.build, self.setup, self.goal, None)
        self.steps, self.level = [], self.build.level

    def rate(self, ms):
        """목표가 고른 능력치 그대로 잰다"""
        T, new = self.T, {m.tobytes(): m for m in ms if m.tobytes() not in self.B.seen}
        specs = [T.spec_of(m, attr=self.last.attr) for m in new.values()]
        for k, r in zip(new, self.B._run(specs)):
            self.B.seen[k] = (self.goal.score(r), any(x[0] in self.goal.short for x in self.goal.lacks(r.values)))
        return [self.B.seen[m.tobytes()] for m in ms]

    def put(self, kind, k, m, to=None, was=None, note=""):
        T = self.T
        pick = ATTR_KO[self.last.attr.get(T.ids[k], "Strength")] if kind != "refund" and T.attr[k] else None
        self.steps.append(TreeStep(n=len(self.steps) + 1, level=self.level, kind=kind, node=T.ids[k], ko=T.name(k), to_set=to, from_set=was, where=_near(T, k, m) + note, pick=pick))

    def refund(self, m, goal):
        """목표와 자리가 다른 칸과 거기 매달린 칸을 끝에서부터 뺀다 → (남은 트리, 다시 찍을 칸의 앞 세트)"""
        T = self.T
        base_ = T.reach(np.where(m == goal, m, 0))
        rest, back = [k for k in range(1, T.n) if m[k] and not base_[k]], {}
        t, last = m.copy(), None
        while rest:
            ends = []
            for k in rest:
                u = t.copy()
                u[k] = 0
                if (T.reach(u) == u).all():
                    ends.append(k)
            d = T.dist([last])[0] if last is not None else [0] * T.n
            k = min(ends, key=lambda k: (t[k] == 1, d[k], k))      # 세트부터, 가까운 끝 칸끼리 이어서
            if goal[k]:
                back[k] = int(m[k]) - 1
            else:
                self.put("refund", k, t, was=int(m[k]) - 1)
            t[k] = 0
            rest.remove(k)
            last = k
        return base_, back

    def paths(self, m, goal):
        """goal 안에서 m에 붙일 수 있는 묶음 [(끝 칸, 길, 붙인 트리)]. 큰 노드가 없으면 남은 칸"""
        T, big, small = self.T, [], []
        for k in T.loose:
            if goal[k] and not m[k]:
                t = m.copy()
                t[k] = goal[k]
                (big if T.big0[k] else small).append((k, [k], t))
        tied = T.reach(m, loose=False)
        for g in (1, 2, 3):
            ok = (m == 0) & ((goal == 1) | (goal == g))
            d, before = T.dist([0] + np.flatnonzero((tied == 1) | (tied == g)).tolist(), ok)
            for k in range(1, T.n):
                if before[k] is None or goal[k] != g or k in T.loose:
                    continue
                p, j = [], k
                while before[j] is not None:
                    p.append(j)
                    j = before[j]
                t = m.copy()
                t[p] = goal[p]
                (big if T.big0[k] else small).append((k, p[::-1], t))
        return big or sorted(small, key=lambda q: len(q[1]))[:1]

    def reach_goal(self, m, target, level):
        T = self.T
        goal, lost = T.load(target)
        if lost:
            raise ToolError("bad_input", "목표 트리에 이어지지 않은 노드가 있다: " + ", ".join(map(str, lost[:5])))
        if T.used(goal) > level - 1 + self.rule.passive_points or max(T.size(goal)[1:]) > T.setmax:
            raise ToolError("bad_input", f"{level}레벨의 포인트로는 목표 트리를 다 찍을 수 없다")
        m, back = self.refund(m, goal)
        cur = self.rate([m])[0][0]
        while (m != goal).any():
            C = self.paths(m, goal)
            again = [q for q in C if any(k in back for k in q[1])]      # 뺐다가 다시 찍을 것부터
            locked = [q for q in C if any(k in self.lock for k in q[1])]
            C = again or locked or C
            V = self.rate([t for _, _, t in C]) if len(C) > 1 else [(0.0, False)]
            gain = [((v - cur) / max(T.used(t) - T.used(m), 0.5), -i) for i, ((v, _), (_, _, t)) in enumerate(zip(V, C))]
            fine = [i for i, (_, short) in enumerate(V) if not short] or range(len(C))
            i = max(fine, key=gain.__getitem__)
            end, p, m2 = C[i]
            for k in p:
                m = m.copy()
                m[k] = goal[k]
                self.level = max(self.level, T.used(m) + 1 - self.rule.passive_points)
                to, was = int(goal[k]) - 1, back.pop(k, None)
                note = f" · 「{T.name(end)}」까지 {p.index(k) + 1}/{len(p)}" if T.big0[end] and k != end else ""
                if was is None:
                    self.put("alloc", k, m, to, note=note)
                elif was == to:
                    self.put("alloc", k, m, to, note=note + " · 앞 칸을 옮기느라 같이 빠졌다가 제자리에 다시")
                else:
                    self.put("move", k, m, to, was, note)
            m = m2
            cur = self.rate([m])[0][0]
        self.level = max(self.level, level) if target is not self.last else self.level
        return m

    def run(self):
        T, m = self.T, self.T.now
        for k in [k for k in range(1, T.n) if T.attr[k] and m[k]]:      # 자리는 그대로이고 능력치만 다른 칸
            i = T.ids[k]
            if self.last.nodes.get(i) == m[k] - 1 and self.last.attr.get(i, "Strength") != self.spec0.attr.get(i, "Strength"):
                self.put("alloc", k, m, int(m[k]) - 1, note=" · 제자리에서 능력치만 바꾼다")
        for level, spec in self.targets:
            m = self.reach_goal(m, spec, level)
        return tuple(self.steps)


def order(goal: str, via: dict[int, str], lock: tuple[int, ...]) -> TreePlan:
    path = _path(goal)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with base.locked(path, 0):
        plan = TreePlan(v=1, goal=goal, via=dict(via), lock=tuple(lock), made_at=base.now(), steps=Order(goal, via, lock).run())
        base.write(path, dto.dump(plan))
    return plan


def use(goal: str) -> TreePlan:
    plan = _read(_path(goal))
    if plan is None:
        raise ToolError("not_found", f"'{goal}'의 순서표가 없다", f'poe tree order "{goal}"')
    with base.locked(_use_path()):
        base.write(_use_path(), dto.dump(plan))
    return plan


def done(step: TreeStep, spec) -> bool:
    at = spec.nodes.get(step.node)
    if step.kind == "refund":
        return at != step.from_set
    if at is None or at != step.to_set and (at != 0 or step.kind == "move"):      # 공용에 있으면 세트에 찍은 것으로 친다. 공용에서 옮길 칸은 옮겨야 끝난다
        return False
    return step.pick is None or ATTR_KO[spec.attr.get(step.node, "Strength")] == step.pick


def left_steps(character_: str = NOW, most: int | None = 6) -> NextSteps:
    build, spec = character.get(character_), character.sheet(character_).tree
    rule, nodes = setting.get(build.setting).tree, gamedata.nodes()
    c, a, b = spent(spec, nodes)
    got = build.level - 1 + rule.passive_points
    plan = _read(_use_path())
    todo = [s for s in plan.steps if not done(s, spec)] if plan else []
    why = None if todo else "순서표가 없다" if plan is None else "순서표를 다 했다"
    return NextSteps(passive_left=max(0, got - c - max(a, b)), set_left=tuple(max(0, min(rule.set_points - x, got - c - x)) for x in (a, b)),
                     done=len(plan.steps) - len(todo) if plan else 0, total=len(plan.steps) if plan else 0, steps=tuple(todo[:most]), why_none=why)


def next(character: str = NOW) -> NextSteps:
    return left_steps(character)


def diff(now, goal, nodes):
    """지금 → 목표의 차이 {노드: (kind, from, to)}. 바꿀 칸 뒤에 달려 같이 빠졌다가 다시 찍히는 것도 move다"""
    (have, start), (want, _) = _taken(now, nodes), _taken(goal, nodes)
    kept = linked(have, want, start, nodes) | {i for i in adrift(have, start, nodes) if want.get(i) == have[i]}
    out = {i: ("move", s, want[i]) if i in want else ("refund", s, s) for i, s in have.items() if i not in kept}
    out.update({i: ("alloc", -1, s) for i, s in want.items() if i not in have})
    return out


import json
import os

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    SIZE = dict(json.load(_f)["overlay_size"])
LOOK = {"image": "OnlyImage", "start": "ClassStart", "keystone": "Keystone", "notable": "Notable", "jewel": "Socket"}


def marks(character: str = NOW) -> TreeMarks:
    from app import character as ch
    plan = _read(_use_path())
    if plan is None:
        raise ToolError("not_set", "화면에 쓸 순서표가 없다", 'poe tree use "<캐릭터>"')
    nodes = gamedata.nodes()
    # 화면의 원과 맞출 점. 전직 노드는 게임에서 이 자리에 그려지지 않아 넣으면 엉뚱한 곳에 맞는다
    ids = sorted(i for i, n in nodes.items() if plain(n) or n.kind in ("image", "notable", "jewel") or n.kind == "start" and any(j in nodes and plain(nodes[j]) for j in n.links))
    at = {i: k for k, i in enumerate(ids)}
    edges = sorted({(min(at[i], at[j]), max(at[i], at[j])) for i in ids for j in nodes[i].links if j in at and j != i})
    n = {}
    for s in reversed(plan.steps):
        n[s.node] = s.n
    rows = [TreeMark(id=i, x=round(nodes[i].x, 1), y=round(nodes[i].y, 1), t=LOOK.get(nodes[i].kind, "Normal"), kind=k, from_=a, to=b, step=n.get(i, 999), ko=nodes[i].ko)
            for i, (k, a, b) in diff(ch.sheet(character).tree, ch.sheet(plan.goal).tree, nodes).items()]
    rows.sort(key=lambda r: (r.step, r.id))
    return TreeMarks(v=2, ts=base.now(), nodes_x=tuple(round(nodes[i].x, 1) for i in ids), nodes_y=tuple(round(nodes[i].y, 1) for i in ids), nodes_r=tuple(SIZE.get(nodes[i].kind, 0) for i in ids),
                     edges_a=tuple(a for a, _ in edges), edges_b=tuple(b for _, b in edges), markers=tuple(rows),
                     counts={k: sum(r.kind == k for r in rows) for k in ("refund", "move", "alloc")})
