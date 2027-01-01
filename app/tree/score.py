"""점수: 유저세팅의 TreeRule로 잰 값(Measurement)을 매긴다. 여기에 적힌 수는 하한을 못 어기게 하는 벌점의 크기뿐이다."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

import numpy as np

from app import base
from app.base import ToolError

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    _SC = json.load(_f)["score"]

FLOOR_W = _SC["floor_w"]
PEN_ATTR = _SC["pen_attr"]
PEN_RES = _SC["pen_res"]
RES_CAP = float(base.files._blank()["build"]["res_cap"])
ATTRS = ("str", "dex", "int")


def slope(t):
    """값이 1% 오를 때의 점수. t = log2(값/충분한 선)."""
    return 2.0 ** np.where(t < 0, np.abs(t) ** _SC["slope_neg_exp"], -(t ** _SC["slope_pos_exp"]) / _SC["slope_pos_div"])


# 닫힌 식이 없어 slope를 ln(값)으로 쌓은 표를 한 번 만든다. 위에서부터 쌓아 선 근처의 작은 차이가 큰 수에 묻히지 않게 한다.
# 선의 1/4096보다 작은 값은 그 끝의 점수로 본다(10조 점이 넘는 벌점이라 0과 같다)
_T = np.linspace(-12.0, 12.0, 24577)
_U = -np.append(np.cumsum(((slope(_T[1:]) + slope(_T[:-1])) / 2)[::-1])[::-1], 0.0) * (_T[1] - _T[0]) * 100 * np.log(2)


def gain(value, base, enough):
    """올릴 값 하나의 점수: base에서 value까지 slope를 쌓은 값. PoB로 잰 값(Goal.score)과 표 근사(approx.Table)가 같이 쓴다. value는 수나 배열"""
    def u(x):
        return np.interp(np.log2(np.maximum(x / enough, 2.0 ** -12)), _T, _U)
    return u(value) - u(base)


@dataclass(frozen=True)
class Goal:
    """기준 캐릭터(`지금`이나 출발)를 재서 채운 기준"""
    base: dict           # 기준 캐릭터의 values. 점수의 0점
    up: tuple            # 올릴 key
    enough: dict         # 올릴 key → 충분한 선. 올릴 key마다 있어야 한다
    weight: dict         # 올릴 key → 비중
    floor: dict          # key → 필요한 값
    res: dict            # "res.fire" → 하한
    short: dict          # "str" → 기준 캐릭터도 모자란 만큼(봐준다)

    @classmethod
    def make(cls, rule, base):
        v = {**{k: rule.enough[k] for k in rule.raise_keys if k in base.missing and k in rule.enough}, **base.values}      # 기준 캐릭터에 없는 스킬의 값은 충분한 선을 0점으로 삼는다
        for k in (*rule.raise_keys, *rule.floor, *rule.floor_abs):
            if k not in v:
                raise ToolError("bad_input", f"트리 기준의 '{k}'를 재지 못했다: {base.missing.get(k, '유저세팅의 results에 없는 이름')}")
        bad = [k for k in rule.raise_keys if v[k] <= 0]
        if bad or not rule.raise_keys:
            raise ToolError("bad_input", f"올릴 값이 0이거나 없다: {', '.join(bad) or 'tree.raise_keys가 비었다'}")
        off = [k for k, n in rule.enough.items() if k not in rule.raise_keys or n <= 0]
        if off:
            raise ToolError("bad_input", f"충분한 선은 올릴 값(tree.raise_keys)에만, 0보다 크게 준다: {', '.join(off)}")
        empty = [k for k in rule.raise_keys if k not in rule.enough]
        if empty:
            raise ToolError("not_set", f"충분한 선이 비어 있어 점수를 매길 수 없다: {', '.join(empty)}", "사용자와 정한 선을 poe setting put tree.enough '{\"값의 이름\": 선}'으로 모두 적는다")
        floor = {k: v[k] * f for k, f in rule.floor.items()}
        for k, n in rule.floor_abs.items():
            floor[k] = max(n, floor.get(k, 0))
        res = {k: min(RES_CAP, x) for k, x in v.items() if re.match(r"res\d*\.", k)}
        short = {k[:-5]: max(0.0, v[k[:-5] + ".need"] - x) for k, x in v.items() if re.match(r"(str|dex|int)\d*\.have$", k) and k[:-5] + ".need" in v}
        return cls(dict(v), tuple(rule.raise_keys), dict(rule.enough), {k: rule.weight.get(k, 1.0) for k in rule.raise_keys}, floor, res, short)

    def lacks(self, v):
        """하한에 모자란 것 [(이름, 잰 값, 필요한 값)]"""
        out = [(k, v.get(k, 0.0), n) for k, n in self.floor.items() if v.get(k, 0.0) < n * (1 - 1e-6)]
        out += [(k, v.get(k, 0.0), n) for k, n in self.res.items() if v.get(k, 0.0) < n - 1e-6]
        for k, s in self.short.items():
            if v.get(k + ".have", 0) + s < v.get(k + ".need", 0) - 1e-6:
                out.append((k, v.get(k + ".have", 0), v[k + ".need"]))
        return out

    def parts(self, v) -> dict:
        """올릴 값마다의 점수(비중까지 곱한 것. 기준 캐릭터에서 0점)"""
        return {k: self.weight[k] * float(gain(v[k], self.base[k], self.enough[k])) for k in self.up}

    def score(self, meas) -> float:
        if meas.err or any(k not in meas.values for k in self.up):
            return -1e300      # 못 잰 것은 충분한 선에 한참 못 미치는 트리보다도 아래다
        v = meas.values
        s = sum(self.parts(v).values())
        for k, have, need in self.lacks(v):
            if k in self.floor:
                s -= 100 + FLOOR_W * 100 * (1 - have / need)
            else:
                s -= (PEN_RES if k in self.res else PEN_ATTR) * (need - have if k in self.res else need - have - self.short[k])
        return s
