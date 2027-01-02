"""찾기: TreeAsk를 받아 찾고, 찾은 트리를 캐릭터 파일로 남겨 character가 견준 표를 돌려준다."""
from __future__ import annotations

import dataclasses
import glob
import os
import time

import numpy as np

from app import base, character, engine, gamedata, setting
from app.base import ToolError, dto
from app.contracts import CharacterFile, TreeAsk, TreeResult
from . import search
from .approx import Layout
from .graph import Graph, leap, spent
from .score import Goal


def folder(*parts) -> str:
    return base.var("tree", *parts)


def _name(name):
    if not name or name.startswith(".") or "/" in name or name == "orders":
        raise ToolError("bad_input", f"'{name}'은 결과의 이름으로 쓸 수 없다")
    return name


class Run:
    """찾기 하나에 드는 것: 지도, 재는 곳, 기준"""
    def __init__(self, ask: TreeAsk, rule=None):      # rule: 점검이 줄 기준. 없으면 유저세팅의 것
        self.ask, self.build = ask, character.get(ask.start)
        self.rule = rule or setting.get(self.build.setting).tree
        self.setup = setting.resolve(self.build.setting, self.rule.put)      # 트리를 찾을 때만 바꾸는 조건
        self.spec0 = character.sheet(ask.start).tree
        nodes = gamedata.nodes()
        for i in (*ask.lock, *([ask.anoint] if ask.anoint else [])):
            if i not in nodes:
                raise ToolError("not_found", f"노드 {i}가 없다")
        c, a, b = spent(self.spec0, nodes)
        most = self.build.level - 1 + self.rule.passive_points
        if c + max(a, b) > most or max(a, b) > self.rule.set_points:
            raise ToolError("bad_input", f"{ask.start}이 쓴 포인트(공용 {c}, 세트 {a}/{b})가 받은 것({most}, 세트마다 {self.rule.set_points})보다 많다",
                            "poe setting put tree.passive_points <수>")
        self.T = T = Graph(nodes, self.spec0, ask.level, self.rule, ban=(*self.rule.ban, *ask.ban))
        T.set_loose(leap(self.build.xml, nodes))
        if ask.anoint:
            T.set_anoint(ask.anoint)
        # 하한과 점수의 0점은 `지금`에서 잰다(사용자 12-27). 남의 빌드처럼 `지금`과 견줄 뜻이 없을 때만 출발 캐릭터에서
        ref = self.build if ask.floor_from == "start" or ask.start == "지금" else character.get("지금")
        m0 = engine.measure([ref], self.setup)[0]
        if m0.err:
            raise ToolError("engine", f"{ref.name}을 재지 못했다: {m0.err}")
        self.goal = Goal.make(self.rule, m0)
        self.no_skill = m0.missing
        keys = (*self.goal.up, *self.goal.floor)
        self.B = search.Bench(T, self.build, self.setup, self.goal, Layout(self.setup, keys))
        self.groups = (1, 2, 3)
        if ask.sets == "set2":
            self.groups = (3,)
            T.frozen = frozenset(np.flatnonzero((T.now == 1) | (T.now == 2)).tolist())
            T.total = min(T.total, T.size(T.now)[0] + T.setmax)
        elif ask.keep_all:
            T.frozen = frozenset(np.flatnonzero(T.now).tolist())

    def search(self):
        """→ (트리, 끝까지 봤나)"""
        ask, T, B = self.ask, self.T, self.B
        last = time.monotonic() + ask.minutes * 60
        end = last - min(45, 6 * ask.minutes)      # 끝의 몇 초는 남은 포인트를 쓰는 데 남긴다
        m = T.now
        if ask.lock:
            no = [i for i in ask.lock if i not in T.ix]
            if no:
                raise ToolError("bad_input", "찍을 수 없는 노드(잠김, 안 찍기로 함, 전직): " + ", ".join(f"{gamedata.node(i).ko}({i})" for i in no))
            if ask.sets == "set2":
                raise ToolError("bad_input", "세트 2만 찾을 때는 --lock을 쓸 수 없다")
            ks = [T.ix[i] for i in ask.lock]
            m, keep = T.grow(m, ks), dict(T.keep)
            T.keep.update({k: None for k in ks})
            m, done = search.climb(B, m, end, ask.swap_only, self.groups)
            if ask.lock_all:
                return self._last(m, done, last)
            T.keep = keep
        m, done = search.climb(B, m, end, ask.swap_only, self.groups)
        return self._last(m, done, last)

    def _last(self, m, done, end):
        if not self.T.fits(m):
            raise ToolError("busy", f"시간 안에 포인트 {self.T.total}개에 맞는 트리를 못 찾았다. --minutes를 늘린다")
        if self.ask.minutes:
            m = search.toward(self.B, m, end, self.groups)
        # 출발 트리보다 못하면 출발 트리를 그대로 준다(꼭 넣을 노드가 없을 때)
        if self.T.legal(self.T.now) and not self.ask.lock and (self.T.now != m).any() and self.B.score([self.T.now])[0] >= self.B.score([m])[0]:
            m = self.T.now
        return m, done


def find(ask: TreeAsk) -> TreeResult:
    return _find(ask)


def _find(ask, rule=None) -> TreeResult:
    _name(ask.name)
    path = folder(ask.name, "result.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with base.locked(path, 0):
        run = Run(ask, rule)
        m, done = run.search()
        _, spec, meas = run.B.rate([m])[0]
        T, nodes = run.T, run.T.info
        fill = f"새 주얼 홈 {len(spec.fill)}곳에 가정한 주얼" if spec.fill else None
        saved: CharacterFile = character.save_tree(f"트리 {ask.name}", ask.start, spec, (fill,) if fill else ())
        table = character.compare([saved.name], base=ask.start, put=run.rule.put)
        was, now = spent(run.spec0, nodes), spent(spec, nodes)
        more = now[0] + max(now[1:]) - was[0] - max(was[1:])
        notes = []
        if ask.level != run.build.level:
            notes.append(f"레벨 {run.build.level} → {ask.level}: 포인트 {abs(more)}개가 {'더' if more >= 0 else '덜'} 든 값")
        label = {r.key: r.label for r in run.setup.rules.results}
        notes += [f"하한에 모자람: {label.get(k) or label.get(k + '.have', k)} {have:,.1f}/{need:,.1f}" for k, have, need in run.goal.lacks(meas.values)]
        notes.append(f"값마다의 점수({'출발' if ask.floor_from == 'start' else '지금'} 캐릭터에서 0점): " + ", ".join(f"{label[k]} {p:+.1f}" for k, p in run.goal.parts(meas.values).items()))
        if none := [label[k] for k in run.goal.up if k in run.no_skill]:
            notes.append(f"0점을 충분한 선으로 둔 값(기준 캐릭터에 그 스킬이 없음): {', '.join(none)}")
        left = T.total - T.used(m)
        if left > 0:
            notes.append(f"남은 포인트 {left}개")
        if T.lost:
            notes.append("찍을 수 없어 뺀 노드: " + ", ".join(nodes[i].ko or nodes[i].en for i in T.lost))
        col = table.columns[0]
        table = dataclasses.replace(table, columns=(dataclasses.replace(col, notes=(*col.notes, *notes)),))
        off = differs(meas.values, col.now.values)
        if off:      # 보이는 값은 언제나 compare의 것이다
            base.log("tree", "찾을 때 잰 값과 견준 값이 다름", name=ask.name, key=off[0])
        a, b = run.spec0.nodes, spec.nodes
        result = TreeResult(v=1, ask=ask, character=saved.name, table=table, added=tuple(sorted(i for i in b if a.get(i) != b[i])),
                            removed=tuple(sorted(i for i in a if i not in b)), measured=run.B.count, stopped="더 나아지지 않음" if done else "시간")
        base.write(path, dto.dump(result))
        return result


def differs(a, b):
    """두 번 잰 값에서 다른 key"""
    return [k for k in a if k not in b or abs(a[k] - b[k]) > 1e-9 * max(1.0, abs(a[k]))]


def results() -> list[TreeResult]:
    out = []
    for p in sorted(glob.glob(glob.escape(folder()) + "/*/result.json"), key=os.path.getmtime, reverse=True):
        with open(p, encoding="utf-8") as f:
            out.append(dto.load(TreeResult, f.read()))
    return out
