"""후보를 추리는 근사 점수. engine.node_table의 표로 트리 하나를 재지 않고 셈한다. 이 값은 모듈 밖으로 나가지 않는다."""
from __future__ import annotations

import math

import numpy as np

from app.base import ToolError
from .score import ATTRS, FLOOR_W, PEN_ATTR, PEN_RES, gain

TYPES = ("Physical", "Lightning", "Cold", "Fire", "Chaos")
RES = {"fire": "fr", "cold": "cr", "lightning": "lr", "chaos": "xr"}
DMG = ("hit", "hitc", "hita", "stun")      # 증가와 치명타가 듣는 값. hita = 한 방 × (1 + 여진 확률)
VALUES = (*DMG, "ehp", "phys", "ele")
COL = [*("i" + t for t in TYPES), "cm", "cc", "ab", "ai", "blk", "bmax", "acc", "life", "str", "dex", "int", "fr", "cr", "lr", "xr", *("R" + v for v in VALUES)]
CI = {k: i for i, k in enumerate(COL)}
REAL = [k for k in COL if k[0] != "R"]
DEFAULT = {"cm": 1.0}


def column(rule) -> str | None:
    """ResultRule의 식 → 노드 표의 칸"""
    e = rule.value
    if "Speed" in e or "Ignite" in e:
        return None
    if "AverageHit" in e or "noCritHit" in e:
        return "hita" if "AftershockEffect" in e else "hitc" if "HitChance" in e else "hit"
    if "TotalEHP" in e:
        return "ehp"
    if "tun" in e:
        return "stun"
    if "MaximumHitTaken" in e and "Chaos" not in e:
        return "phys" if "Physical" in e else "ele"
    return None


class Layout:
    """어느 장면의 어느 칸을 볼까. TreeRule의 key마다 하나"""
    def __init__(self, setup, keys):
        rules = {r.key: r for r in setup.rules.results}
        scenes = {s.name: s for s in setup.rules.scenes}
        self.at, names = {}, []
        for k in dict.fromkeys(keys):
            col = column(rules[k]) if k in rules else None
            if col is None:
                raise ToolError("bad_input", f"'{k}'는 트리 찾기의 기준으로 쓸 수 없다. 한 방, 기절 축적, EHP, 물리·원소 최대 한 방만 된다")
            if rules[k].scene not in names:
                names.append(rules[k].scene)
            self.at[k] = (names.index(rules[k].scene), col)
        self.scenes = tuple(names)
        self.sets = tuple(scenes[n].weapon_set for n in names)
        self.first = tuple(w not in self.sets[:i] for i, w in enumerate(self.sets))      # 저항과 능력치는 무기 세트마다 한 번만 본다


def _scene(row, name):
    p = name + "."
    v = {k[len(p):]: x for k, x in row.items() if k.startswith(p)}
    if "hit" in v:
        v["hitc"] = v["hit"] * v["hstun"] / v["stun"] if v.get("stun") and "hstun" in v else v["hit"]
        v["hita"] = v["hit"] * v.get("after", 1.0)
    return v


class Table:
    """트리 m0에서 뽑은 표. of: 칸 → 표에 있는 대표 노드 번호"""
    def __init__(self, G, L, goal, m0, meas, raw, of):
        self.G, self.L, self.goal, self.m0 = G, L, goal, m0
        self.act = [(m0 == 1) | (m0 == w + 1) for w in L.sets]
        self.b, self.D, self.c, self.cv, self.wt, self.terms, self.cols = [], [], [], [], [], [], []
        self.bad = np.zeros(G.n, bool)
        for k, i in of.items():
            self.bad[k] = i in raw.failed or i not in raw.nodes
        for s, name in enumerate(L.scenes):
            b = _scene(raw.base, name)
            self.b.append(b)
            hits = np.array([b.get("h" + t, 0.0) for t in TYPES])
            self.wt.append(hits / hits.sum() if hits.sum() else np.full(5, 0.2))
            cv = {}
            for c in ("arm", "eblk", "acc", "life"):
                pts = raw.curves.get(f"{name}.{c}")
                if not pts or c not in b:
                    continue
                pts = sorted([b, *(_scene({name + "." + k: x for k, x in p.items()}, name) for p in pts)], key=lambda p: p[c])
                cv[c] = (np.array([p[c] for p in pts]), {v: np.array([self._ratio(p, b, v) for p in pts]) for v in VALUES})
            self.cv.append(cv)
            x0 = np.array([1.0 if k == "ab" else b.get(k, DEFAULT.get(k, 0.0)) if k[0] != "R" else 0.0 for k in COL])
            D = np.zeros((G.n, len(COL)))
            memo = {}
            for k, i in of.items():
                if self.bad[k]:
                    continue
                on = bool(self.act[s][k])
                if (i, on) not in memo:
                    memo[i, on] = self._delta(s, b, x0, _scene(raw.nodes[i], name), -1 if on else 1)
                D[k] = memo[i, on]
            self.D.append(D)
            self.c.append(x0 - D[self.act[s]].sum(0))
            v = meas.values
            self.terms.append(([(col, v[k], goal.base[k], goal.enough[k], goal.weight[k]) for k, (z, col) in L.at.items() if z == s and k in goal.up],
                               [(col, max(v[k], 1e-9) / goal.floor[k]) for k, (z, col) in L.at.items() if z == s and goal.floor.get(k, 0) > 0]))
            self.cols.append(tuple({c for q in self.terms[s] for c, *_ in q}))

    @staticmethod
    def _ratio(p, b, v):
        return math.log(max(p.get(v, 0.0), 1e-9) / max(b.get(v, 0.0), 1e-9))

    def _delta(self, s, b, x0, r, sign):
        """노드 하나가 듣기 시작할 때 각 칸이 바뀌는 만큼. 칸으로 설명되지 않는 나머지는 R에 비율(로그)로 넣는다"""
        d = np.zeros(len(COL))
        for k in REAL:
            if k in r and k in b and k not in ("ab", "ai") and k[1:] not in TYPES:
                d[CI[k]] = (r[k] - b[k]) * sign
        for j, t in enumerate(TYPES):
            d[j] = r.get("i" + t, 0.0)
        d[CI["ai"]] = r.get("ai", 0.0)
        if b.get("arm", 0) > 0 and "arm" in r:
            ai = b.get("ai", 0.0)
            d[CI["ab"]] = sign * (r["arm"] / b["arm"] / ((100 + ai + sign * d[CI["ai"]]) / (100 + ai)) - 1)
        p0, p1 = self._log(s, x0[None]), self._log(s, (x0 + sign * d)[None])
        for v in VALUES:
            if v in r and v in b:
                e = sign * (self._ratio(r, b, v) - float(p1[v][0] - p0[v][0]))
                d[CI["R" + v]] = 0.0 if abs(e) < 0.006 and abs(r.get("arm", 0) - b.get("arm", 0)) > 1 else e      # 방어도 1,000 단위 계단의 잔떨림은 버린다
        return d

    def _log(self, s, X, cols=VALUES):
        """출발 값에 대한 비율(로그)"""
        b = self.b[s]
        i0 = np.array([1 + b.get("i" + t, 0.0) / 100 for t in TYPES])
        inc = ((1 + X[:, :5] / 100).clip(0.01) / i0 * self.wt[s]).sum(1)

        def crit(cc, cm):
            return 1 - np.clip(cc, 0, 100) / 100 * (1 - cm)
        dmg = np.log(inc.clip(1e-6)) + np.log(np.maximum(crit(X[:, CI["cc"]], X[:, CI["cm"]]), 1e-6) / crit(b.get("cc", 0.0), b.get("cm", 1.0)))
        ai = b.get("ai", 0.0)
        val = {"arm": b.get("arm", 0.0) * X[:, CI["ab"]].clip(0) * (100 + X[:, CI["ai"]]).clip(0) / (100 + ai),
               "eblk": np.minimum(X[:, CI["blk"]], X[:, CI["bmax"]]), "acc": X[:, CI["acc"]], "life": X[:, CI["life"]]}
        out = {}
        for v in cols:
            y = X[:, CI["R" + v]] + (dmg if v in DMG else 0)
            for c, (xs, ys) in self.cv[s].items():
                y = y + np.interp(val[c], xs, ys[v])
            out[v] = y
        return out

    def part(self, s, X):
        """장면 s가 점수에 보태는 몫. X: (…, 칸)"""
        L, v = self._log(s, X, self.cols[s]), np.zeros(len(X))
        up, floor = self.terms[s]
        for col, now, base, enough, weight in up:
            v += weight * gain(np.exp(L[col]) * now, base, enough)
        for col, f in floor:
            v -= FLOOR_W * 100 * np.maximum(0, 1 - np.exp(L[col]) * f)
        b = self.b[s]
        if not self.L.first[s]:
            return v
        n = "" if self.L.sets[s] == 1 else str(self.L.sets[s])
        if all(k in b and "r" + k in b for k in ATTRS):
            lack = [np.maximum(0, b["r" + k] - self.goal.short.get(k + n, 0.0) - X[:, CI[k]]) for k in ATTRS]
            swap = 5 * (np.ceil(lack[1] / 5) + np.ceil(lack[2] / 5))      # 모자란 민첩·지능은 힘 칸을 바꿔 채운다(search.Bench가 실제로 바꿔 잰다)
            v -= PEN_ATTR * np.maximum(0, lack[0] + np.where(lack[1] + lack[2] > 0, np.maximum(0, swap - np.maximum(0, X[:, CI["str"]] - b["rstr"])), 0))
        for e, k in RES.items():
            need = self.goal.res.get(f"res{n}.{e}", self.goal.res.get("res." + e))
            if k in b and need is not None and (n == "" or f"res{n}.{e}" in self.goal.res):
                v -= PEN_RES * np.maximum(0, need - X[:, CI[k]])
        return v

    def vec(self, m):
        return [c + D[(m == 1) | (m == w + 1)].sum(0) for c, D, w in zip(self.c, self.D, self.L.sets)]

    def score(self, m):
        return float(sum(self.part(s, x[None])[0] for s, x in enumerate(self.vec(m))))
