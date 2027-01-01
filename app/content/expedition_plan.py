"""대탐험의 배치 찾기: 벽이 정해진 지도 한 장에서 폭약 놓을 자리를 찾는다. 벽은 받은 그대로 믿는다."""
import base64
import io
import json
import os
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage as nd
from scipy.sparse import csr_matrix

from app import base
from app.base import CPUS, ToolError
from app.contracts import ExpeditionRules, IsleAsk, IslePlan

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    _EXP = json.load(_f)['expedition']

SQUASH = _EXP['squash']
STEP = _EXP['step']
HAND = _EXP['hand']
BODY = tuple(_EXP['body'])
BLOCKED = '폭탄 둘레가 벽으로 막혀 있습니다'
WORKERS = int(os.environ.get('POE_CONTENT_WORKERS', max(2, CPUS)))      # 하나는 다듬고 하나는 새로 찾으므로 둘은 있어야 한다


@dataclass(frozen=True)
class Land:
    """배치를 찾을 지도. 자리는 벽 그림의 칸이고, origin을 더하면 지도 좌표다."""
    line: np.ndarray                        # 벽인 칸
    area: np.ndarray                        # 갈 수 있는 칸: 벽이 아니고 기폭 장치에서 이어진 곳
    icons: list                             # [(종류, x, y)]
    start: tuple                            # 기폭 장치
    origin: tuple


def land(ask: IsleAsk) -> Land:
    try:
        with Image.open(io.BytesIO(base64.b64decode(ask.wall))) as im:
            line = np.asarray(im.convert('1'))
    except (ValueError, OSError):
        raise ToolError('bad_input', '벽 그림을 읽을 수 없다') from None
    if line.shape != (ask.h, ask.w):
        raise ToolError('bad_input', f'벽 그림의 크기가 다르다: {line.shape[1]}x{line.shape[0]}, 적힌 것은 {ask.w}x{ask.h}')
    if not line.any():
        raise ToolError('bad_input', '벽이 하나도 없다')
    if not ask.icons or ask.n < 1:
        raise ToolError('bad_input', '아이콘이 없다' if not ask.icons else f'폭약은 1개부터다: {ask.n}')
    if any(not 0 <= i < len(ask.icons) for i in ask.must):
        raise ToolError('bad_input', f'꼭 넣을 것의 번호는 0~{len(ask.icons) - 1}이다: {ask.must}')
    x, y = ask.bomb[0] - ask.origin[0], ask.bomb[1] - ask.origin[1]
    if not (0 <= x <= ask.w - 1 and 0 <= y <= ask.h - 1):
        raise ToolError('bad_input', '기폭 장치가 지도 밖에 있다')
    line, lab = _free(line, round(x), round(y))
    return Land(line=line, area=lab == lab[round(y), round(x)], icons=[(kind, a - ask.origin[0], b - ask.origin[1]) for kind, a, b in ask.icons], start=(x, y), origin=ask.origin)


def _free(line, x, y):
    """기폭 장치 자리는 늘 갈 수 있는 곳이다. 그 그림을 벽으로 잘못 읽어 갇혔으면 그림 크기만큼 비운다. 가운데를 비껴 찍었을 수 있어 두 배까지 넓혀 본다."""
    gy, gx = np.ogrid[:line.shape[0], :line.shape[1]]
    far = np.hypot((gx - x) / BODY[0], (gy - y) / BODY[1])
    for size in (0, 1, 1.5, 2):
        open_ = line & (far > size) if size else line
        lab, _ = nd.label(~open_)
        if not open_[y, x] and ((lab == lab[y, x]) & (far > max(size, 1))).any():
            return open_, lab
    raise ToolError('bad_input', BLOCKED)


class _Plan:
    """폭약 자리의 그래프. 0번 자리는 기폭 장치다. 폭발은 벽을 넘고, 설치는 바로 앞 폭약에서 벽을 안 넘는 직선으로만 된다고 본다."""

    def __init__(self, m, scores, radius, reach):
        clear = nd.distance_transform_edt(~m.line)
        clear[~m.area] = 0
        ys, xs = np.mgrid[2:clear.shape[0]:STEP, 2:clear.shape[1]:STEP]
        ok = clear[ys, xs] >= 4
        index = np.full(ok.shape, -1)
        index[ok] = np.arange(1, ok.sum() + 1)
        self.at = np.r_[[m.start], np.c_[xs[ok], ys[ok]]].astype(float)
        self.score = np.asarray(scores, float)
        self.early = np.array([i[0] == '특수' for i in m.icons])      # 효과가 그 폭약과 뒤의 것에만 붙는다: 앞에서 터질수록 값지다
        self.n = 15
        n = len(self.at)
        ic = np.array([i[1:] for i in m.icons])
        gap = lambda p, q: np.hypot(p[:, None, 0] - q[None, :, 0], (p[:, None, 1] - q[None, :, 1]) / SQUASH)
        self.covers = gap(self.at, ic) <= radius
        self.covers[0] = False
        free = clear >= 2
        adj = np.zeros((n, n), bool)
        gx, gy = int(reach // STEP), int(reach * SQUASH // STEP)
        H, W = ok.shape
        for dy in range(0, min(gy, H - 1) + 1):
            for dx in range(-min(gx, W - 1), min(gx, W - 1) + 1):
                if (dy == 0 and dx <= 0) or np.hypot(dx * STEP, dy * STEP / SQUASH) > reach - .8:
                    continue
                a = index[:H - dy, max(0, -dx):W - max(0, dx)]
                b = index[dy:, max(0, dx):W - max(0, -dx)]
                a, b = a[both := (a > 0) & (b > 0)], b[both]
                t = np.linspace(0, 1, max(abs(dx), abs(dy)) * STEP // 2 + 2)
                x = self.at[a, 0].astype(int)[:, None] + np.rint(t * dx * STEP).astype(int)
                y = self.at[a, 1].astype(int)[:, None] + np.rint(t * dy * STEP).astype(int)
                see = free[y, x].all(1)
                adj[a[see], b[see]] = adj[b[see], a[see]] = True
        s = self.at[0]
        near = np.nonzero(gap(self.at[:1], self.at)[0] <= reach - .8)[0]
        room = min(2, clear[round(s[1]), round(s[0])])               # 기폭 장치가 벽에 바짝 붙어 있으면 그만큼만 띄운다
        for j in near[near > 0]:
            q = np.rint(s + (self.at[j] - s) * np.linspace(0, 1, 200)[:, None]).astype(int)
            adj[0, j] = (clear[q[:, 1], q[:, 0]] >= room).all()
        self.adj = adj
        self.next = [np.nonzero(a)[0] for a in adj]
        self._away = {}
        # hops[자리, 아이콘] = 그 아이콘을 터뜨리기까지 더 필요한 폭약 수
        g = csr_matrix(adj, dtype=np.float32)
        self.hops = np.where(self.covers, 0, 99)
        reached, k = self.covers.copy(), 0
        while True:
            k += 1
            new = (g @ reached.astype(np.float32) > 0) & ~reached
            if not new.any():
                break
            self.hops[new] = k
            reached |= new

    def value(self, chain):
        got, value = np.zeros(len(self.score), bool), 0.
        for k, i in enumerate(chain):
            new = self.covers[i] & ~got
            value += float((self.score * self.late(k))[new].sum())
            got |= new
        return value, got

    def late(self, k):
        """k번째 폭약에서 터질 때 점수에 곱할 값. 한가운데서 1배, 처음은 2배, 끝은 0에 가깝다."""
        return np.where(self.early, 2 * max(0, self.n + 1 - k) / (self.n + 1), 1.)

    def away(self, node):
        """node까지 더 필요한 폭약 수."""
        if node not in self._away:
            d = np.full(len(self.at), 99)
            d[node], on = 0, np.array([node])
            for k in range(1, 17):
                on = np.nonzero(self.adj[on].any(0) & (d == 99))[0]
                if not len(on):
                    break
                d[on] = k
            self._away[node] = d
        return self._away[node]

    def walk(self, head, n, rng, end=None, keep=(), width=40, score=None):
        """head의 마지막 폭약에서 n개를 이어 놓는 좋은 줄 하나. end가 있으면 그다음에 end로 이어져야 한다."""
        score = self.score if score is None else score
        got = self.covers[list(head) + list(keep)].any(0)
        if n == 0:
            return [] if end is None or self.adj[head[-1], end] else None
        gone = None if end is None else self.away(end)
        lure = score.clip(0) * np.where(self.hops < 9, .55 ** self.hops, 0) * rng.uniform(.2, .6)
        rows = [(head[-1], got, (), 0.)]
        for step in range(n):
            left = n - step
            cand = [self.next[r[0]] for r in rows]
            if gone is not None:
                cand = [c[gone[c] <= left] for c in cand]
            size = [len(c) for c in cand]
            if not sum(size):
                return None
            who, cand = np.repeat(np.arange(len(rows)), size), np.concatenate(cand)
            had = np.array([r[1] for r in rows])[who]
            now = had | self.covers[cand]
            sums = np.array([r[3] for r in rows])[who] + (now & ~had) @ (score * self.late(len(head) + step))
            rank = sums + ((lure[cand] * (self.hops[cand] < left)) * ~now).sum(1) + rng.random(len(cand)) * .5
            new, seen = [], set()
            for i in np.argsort(-rank)[:width * 12]:
                key = (int(cand[i]) // 3, now[i].tobytes())
                if key not in seen:
                    seen.add(key)
                    new.append((int(cand[i]), now[i], rows[who[i]][2] + (int(cand[i]),), float(sums[i])))
                    if len(new) == width:
                        break
            rows = new
        return list(max(rows, key=lambda r: r[3])[2])

    def search(self, n, seed, seconds, line=None):
        """한 줄의 토막을 떼어 다시 잇기를 되풀이한다."""
        rng, end = np.random.default_rng(seed), time.time() + seconds
        line = list(line) if line else [0] + (self.walk([0], n, rng, width=80) or [])
        value = self.value(line)[0]
        best, heat = (value, line), 2.
        while time.time() < end:
            score = self.score * rng.uniform(.75, 1.3, len(self.score)) if rng.random() < .6 else self.score
            i = int(rng.integers(1, 1 + n))
            w = int(rng.integers(1, 7))
            if i + w >= len(line):
                part = self.walk(line[:i], 1 + n - i, rng, score=score)
                tried = None if part is None else line[:i] + part
            else:                           # 가운데 토막. 개수가 바뀌면 줄의 끝에서 맞춘다
                size = max(0, w + int(rng.choice([-1, 0, 0, 1])))
                part = self.walk(line[:i], size, rng, line[i + w], line[i + w:], score=score)
                tried = None if part is None else line[:i] + part + line[i + w:]
                if tried is not None and len(tried) != 1 + n:
                    if len(tried) < 1 + n:
                        more = self.walk(tried, 1 + n - len(tried), rng, score=score)
                        tried = tried + (more or [])
                    else:
                        tried = tried[:1 + n]
            if tried is None:
                continue
            v = self.value(tried)[0]
            if v >= value or rng.random() < np.exp((v - value) / heat):
                line, value = tried, v
            if v > best[0]:
                best = (v, tried)
            heat = max(.4, heat * .99)
        return best


_plan = None


def _work(job):
    n, seed, seconds, line = job
    return _plan.search(n, seed, seconds, line=line)


def improve(ask: IsleAsk, scores: list[float], rules: ExpeditionRules, top=None, rounds=None, seconds=None):
    top = _EXP['top'] if top is None else top
    rounds = _EXP['rounds'] if rounds is None else rounds
    seconds = _EXP['seconds'] if seconds is None else seconds
    """배치를 찾으며 (한 만큼 0~100, 그때까지의 상위 IslePlan들)을 차례로 낸다. scores는 ask.icons의 차례다."""
    global _plan
    m, must = land(ask), list(ask.must)
    push = np.zeros(len(scores))
    push[must] = 1000
    radius = rules.radius * rules.radius_scale * (1 + ask.radius_pct / 100)
    reach = rules.reach * rules.reach_scale * (1 + ask.reach_pct / 100) * HAND
    _plan = _Plan(m, np.asarray(scores, float) + push, np.array([radius + rules.margin.get(k, 0) for k, *_ in m.icons]), reach)
    _plan.n = ask.n
    _plan.early &= push == 0                # 꼭 넣을 것은 순서로 깎지 않는다
    if not len(_plan.next[0]):
        raise ToolError('bad_input', BLOCKED)
    found, lines = {}, [None] * WORKERS
    with base.host.crew(WORKERS, __name__, '_plan') as pool:
        for k in range(rounds):
            new = pool.map(_work, [(ask.n, 100 * k + i, seconds, line) for i, line in enumerate(lines)], chunksize=1)
            found.update({tuple(line): v for v, line in new})
            good = sorted(new, key=lambda r: -r[0])
            lines = [line for _, line in new]
            lines[-2:] = [good[0][1], None]         # 하나는 가장 좋은 것을 다듬고, 하나는 새로 시작한다
            out = []
            for line, value in sorted(found.items(), key=lambda t: -t[1]):
                got = _plan.value(list(line))[1]
                if all((got ^ other).sum() >= 4 for _, other in out):
                    points = tuple((round(float(x + m.origin[0]), 1), round(float(y + m.origin[1]), 1)) for x, y in _plan.at[list(line)])
                    out.append((IslePlan(value=round(value - float(push[got].sum()), 1), points=points, got=tuple(np.nonzero(got)[0].tolist()), miss=tuple(i for i in must if not got[i])), got))
                if len(out) == top:
                    break
            yield 100 * (k + 1) / rounds, tuple(p for p, _ in out)
