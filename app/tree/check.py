"""짧은 확인: 곡선 공식과 대표 1회 트리 점수 계산을 본다."""
from __future__ import annotations

import dataclasses
import glob
import math
import os

import numpy as np

from app import base, character, engine
from app.base import ToolError
from app.contracts import ToolStatus, TreeAsk
from . import core
from .graph import Graph
from .score import gain, slope

NAME = "확인용"
CURVE = {0.25: 7.1, 0.5: 2.0, 0.6: 1.55, 0.7: 1.29, 0.8: 1.13, 0.99: 1.0, 1: 1.0, 1.01: 1.0, 1.4: 0.97, 2: 0.79, 4: 0.157, 8: 0.00195}


def health() -> ToolStatus:
    n = len(glob.glob(glob.escape(core.folder()) + "/*/result.json"))
    plan = os.path.exists(base.var("tree", "plan.json"))
    return ToolStatus("tree", True, f"찾은 트리 {n}개, 화면에 쓰는 순서표 {'있음' if plan else '없음'}", None)


def _rule():
    ch = character.get("지금")
    rule = core.setting.get(ch.setting).tree
    v = engine.measure([ch], core.setting.resolve(ch.setting, rule.put))[0].values
    return dataclasses.replace(rule, enough={**{k: v[k] for k in rule.raise_keys if v.get(k, 0) > 0}, **rule.enough})


def formula():
    got = {x: 10 * float(gain(x * 1.0005, x * 0.9995, 1.0)) for x in CURVE}
    step = np.arange(np.log(0.25), np.log(4), 0.001) + 0.0005
    small_steps = float(sum(0.1 * slope(step / np.log(2))))
    jump = float(gain(4.0, 0.25, 1.0))
    ok = all(abs(p / CURVE[x] - 1) < 0.06 for x, p in got.items()) and abs(jump - small_steps) < 0.5
    return f"1/4→4배 {jump:.1f}(적분 {small_steps:.1f})", ok


def check() -> ToolStatus:
    try:
        ch = character.get("지금")
        rule = _rule()
        run = core.Run(TreeAsk(name=NAME, start="지금", level=ch.level, sets="all", lock=(), lock_all=False, ban=(), anoint=None, swap_only=True, keep_all=False, minutes=0, floor_from="now"), rule)
        m = run.T.prune(run.T.now, True)
        score, _, r = run.B.rate([m])[0]
        nodes = core.gamedata.nodes()
        T = Graph(nodes, character.sheet("지금").tree, ch.level, rule)
        flat = [i for i in T.ids if i in nodes and nodes[i].kind == "image"]
    except ToolError as e:
        return ToolStatus("tree", False, f"확인하지 못함: {e.say}", e.fix)
    per, right = formula()
    ok = right and not r.err and math.isfinite(score) and not flat
    return ToolStatus("tree", ok, f"점수 1회 {score:.3f}, 곡선 {per}, 지도 노드 {T.n}개" + (f" · 그림뿐인 노드 {len(flat)}개" if flat else "") + (f" · 오류 {r.err}" if r.err else ""), None)


if __name__ == "__main__":
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
