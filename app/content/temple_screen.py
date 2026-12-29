"""바알 사원 콘솔 화면 읽기: 판 81칸과 앗지리의 석실, 왼쪽 카드, 메달리온.

격자: 입구에서 앗지리 쪽을 볼 때 f = 앞으로 1~9, s = 좌우 -4~+4(오른쪽이 +). 앗지리의 석실은 f10 s0, 입구는 f0 s0.
"""
import os

import numpy as np
from PIL import Image

from app.base import ToolError

# 아래 치수는 모두 1920x1080 화면의 픽셀
STEP = {'f+1': (26, -22.25), 'f-1': (-26, 22.25), 's+1': (26, 22.25), 's-1': (-26, -22.25)}   # 칸 중심에서 이웃과 맞닿은 변의 가운데까지
CARD_X = 284
MEDAL_X, MEDAL_Y = (1751.5, 1859.5), (548, 602, 656, 710, 764)      # 줄 수(1~3)에 따라 가운데 맞춤으로 놓인다
ICON_SIZE, MEDAL_SIZE = 40, 95
WIDE = {'희생실': 86}                               # 아이콘이 아니라 카드 칸을 다 채우는 그림
FLOOR = (38, 32, 23)
LUMA = np.array([.299, .587, .114], dtype=np.float32)
R = 22                                              # 방 아이콘을 견주는 창의 반폭
_y, _x = np.mgrid[-R:R + 1, -R:R + 1]
ICON_MASK = (abs(_x) / 36 + abs(_y) / 30 <= 1) & ~((_x > 6) & (_y > 7)) & ~((_x < -8) & (_y > 10))     # 등급 글자와 자물쇠 자리는 뺀다


def _norm(v):
    v = v - v.mean(-1, keepdims=True)
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-6)


def _picture(path, size, side, back):
    ic = Image.open(path).convert('RGBA')
    ic = ic.resize((size, round(size * ic.height / ic.width)), Image.LANCZOS)
    full = max(side, size + (size - side) % 2)
    bg = Image.new('RGBA', (full, full), back + (255,))
    bg.alpha_composite(ic, ((full - ic.width) // 2, (full - ic.height) // 2))
    cut = (full - side) // 2
    return np.asarray(bg.convert('RGB'), dtype=np.float32)[cut:cut + side, cut:cut + side]


def _gray(v):
    return np.repeat((v @ LUMA)[..., None], 3, -1)


class _Screen:
    def __init__(self, path, rooms, medals):
        im = Image.open(path).convert('RGB')
        if abs(im.width / im.height - 16 / 9) > .01:
            raise ToolError('bad_input', f'16:9 화면만 읽는다: {im.width}x{im.height}')
        if im.size != (1920, 1080):
            im = im.resize((1920, 1080), Image.LANCZOS)
        self.a = np.asarray(im, dtype=np.float32)
        self.names = {p: name for name, p in rooms.items()}
        self.files = list(self.names)
        self.pics = np.array([_picture(fn, WIDE.get(self.names[fn], ICON_SIZE), 2 * R + 1, FLOOR)[ICON_MASK] for fn in self.files])
        self.vecs = _norm(np.concatenate([self.pics, _gray(self.pics)]).reshape(2 * len(self.files), -1))
        self.jobs, folder = medals, os.path.dirname(self.files[0])
        self.medals = {k: _picture(os.path.join(folder, f'Medallion{k}.webp'), MEDAL_SIZE, MEDAL_SIZE, (12, 13, 13))[14:64, 22:73] for k in medals}

    def at(self, x, y, r=1):
        x, y = round(x), round(y)
        return self.a[y - r:y + r + 1, x - r:x + r + 1].reshape(-1, 3).mean(0)

    def highlighted(self, x, y):
        """고른 카드나 메달리온을 쓸 수 있다는 초록 테두리가 네 꼭짓점에 있는가."""
        x, y = round(x), round(y)
        tips = (self.a[y, x - 48:x - 43], self.a[y, x + 44:x + 49], self.a[y - 41:y - 37, x], self.a[y + 38:y + 42, x])
        return all(bool(((t[:, 1] > 50) & (t[:, 1] - t[:, 0] > 6)).any()) for t in tips)

    def is_open(self, x, y, d, line, beyond):
        """d 쪽 통로가 열렸나. 노란 테두리가 지날 자리(line)가 끊겼고 그 너머(beyond)에 바닥이 이어져 있어야 한다.
        거리는 이웃과 맞닿은 변이 1. 가운데 홈·빨간 줄·등급 글자는 조금 비켜서 본다."""
        dx, dy = STEP[d]
        c = (self.at(x + dx * beyond + dx * .2, y + dy * beyond - dy * .2) + self.at(x + dx * beyond - dx * .2, y + dy * beyond + dy * .2)) / 2
        border = [self.at(x + dx * (k + .1), y + dy * (k - .1), 0) for k in np.arange(line - .04, line + .05, .02)]
        return bool(c[0] > 24 and c[0] - c[2] > 8) and not any(p[0] > 50 and p[0] - p[1] < 25 for p in border)

    def red(self, x, y):
        """동력의 빨간 줄이 보이는 방향 수."""
        return int(sum(max(c[0] - c[1] for c in (self.at(x + dx * k, y + dy * k, 0) for k in (.6, .66, .72))) > 45 for dx, dy in STEP.values()))

    def icon(self, x, y):
        """방 아이콘. 닮은 정도가 낮거나 다음 후보와 가까우면 name은 None이고 guess에 가장 가까운 후보를 둔다."""
        x, y, n = round(x), round(y), len(self.files)
        ps = np.array([self.a[y + dy - R:y + dy + R + 1, x + dx - R:x + dx + R + 1][ICON_MASK] for dy in range(-2, 3) for dx in range(-2, 3)])
        sc = self.vecs @ _norm(ps.reshape(len(ps), -1)).T
        by_room = np.maximum(sc[:n].max(1), sc[n:].max(1))
        second, i = by_room.argsort()[-2:]
        name, score = self.names[self.files[i]], float(by_room[i])
        # 회색: 아이콘 자리에 원본의 색이 얼마나 남았나. 겹친 초록 표시는 뺀다
        p, t = ps[np.maximum(sc[i], sc[n + i]).argmax()], self.pics[i]
        keep = ((p[:, 1] - p[:, 0]) - (t[:, 1] - t[:, 0]) < 25) & (abs(t - FLOOR).sum(1) > 40)
        cp, ct = (p - _gray(p))[keep], (t - _gray(t))[keep]
        color = float((cp * ct).sum() / (ct * ct).sum())
        ok = score >= .6 and score - by_room[second] >= .1
        return {'name': name if ok else None, 'guess': name, 'score': round(score, 2), 'gray': color < .5 if ok else None}

    def tier(self, x, y):
        """등급 글자의 세로획. 첫 획은 늘 같은 자리에 오고, II와 III은 획이 5픽셀 간격으로 이어진다."""
        x, y = round(x), round(y)
        rows = self.a[y + 11:y + 16, :, 1]                 # 초록 값: 빨간 동력 줄이 겹쳐도 획만 밝다
        stroke = [(ink := rows[:, x + c:x + c + 2].max(1).min()) > 110 and rows[:, x + c - 1].max() < ink * .6 for c in (9, 14, 20)]
        if not stroke[0]:
            return 1
        return 4 if not stroke[1] else 3 if stroke[2] else 2

    def tile(self, x, y):
        """판의 칸이나 카드 그림 하나."""
        tips = [self.at(x + dx, y + dy) for dx, dy in ((-39, 0), (39, 0), (0, -33), (0, 33))]
        gold = sum(c[0] > 65 and c[0] - c[2] > 25 and c[0] >= c[1] for c in tips)      # 방은 네 꼭짓점에 노란 장식이 있다
        if gold == 4:
            x0, y0 = round(x), round(y)
            tier, ink = self.tier(x, y), self.a[y0 + 13, x0 + 9:x0 + 11].max(0)
            return {'kind': 'room', **self.icon(x, y), 'tier': tier, 'boosted': bool(tier > 1 and ink[1] - ink[0] > 45),      # 초록 글자 = 메달리온으로 올린 방
                    'locked': bool(self.a[y0 + 13:y0 + 19, x0 - 14:x0 - 10, 2].mean() > 90),
                    'open': [d for d in STEP if self.is_open(x, y, d, .79, 1)], 'power': self.red(x, y) >= 2}
        arms = [d for d in STEP if self.is_open(x, y, d, .42, .7)]
        if arms and not gold:
            x0, y0 = round(x), round(y)
            return {'kind': 'path', 'open': arms, 'power': self.red(x, y) > 0, 'locked': bool(self.a[y0 + 13:y0 + 19, x0 - 14:x0 - 10, 2].mean() > 90)}
        dark = max(self.at(x + dx * k, y + dy * k).max() for dx, dy in STEP.values() for k in (0, .35, .7)) < 45
        return {'kind': 'empty' if dark and not gold else 'unknown'}

    def cards(self):
        """카드 바깥 마름모의 주황 테두리를 위에서 아래로 훑어 찾는다(카드 수에 따라 자리가 바뀐다)."""
        hot = (self.a[:, :, 0] > 85) & (self.a[:, :, 0] - self.a[:, :, 2] > 35)
        hot = hot | np.roll(hot, 1, 1) | np.roll(hot, -1, 1)
        ys = np.arange(150, 870)
        k = np.linspace(.1, .9, 9)
        fit = np.mean([hot[np.clip(ys + round(sy * 49.5 * (1 - q)), 0, 1079), round(CARD_X + sx * 56.5 * q)] for q in k for sx in (-1, 1) for sy in (-1, 1)], 0)
        found = []
        while fit.max() >= .7:
            y = float(ys[fit == fit.max()][0])
            top = ys[(fit == fit.max()) & (abs(ys - y) < 10)].mean()
            found.append(top)
            fit[abs(ys - top) < 60] = 0
        tiles = [self.tile(CARD_X - .5, y + 1) for y in sorted(found)]
        return [{k: v for k, v in t.items() if k in ('kind', 'name', 'guess', 'score', 'open') and (k != 'open' or t['kind'] == 'path')} for t in tiles]

    def medallions(self):
        out = []
        for y in MEDAL_Y:
            for x in MEDAL_X:
                x0 = round(x)
                lum = self.a[y - 41:y - 37, x0 - 40:x0 + 40].mean((1, 2))        # 상자 위 테두리
                if lum[3] < 60 or lum[0] > 40:
                    continue
                room = self.icon(x, y)
                if room['name'] and room['score'] >= .75:
                    out.append({'key': 'BonusRoom', 'room': room['name'], 'score': room['score']})
                    continue
                sc = {}
                for k, t in self.medals.items():
                    sc[k] = max(float((_norm(self.a[y - 24 + dy:y + 26 + dy, x0 - 25 + dx:x0 + 26 + dx].ravel()) * _norm(t.ravel())).sum()) for dy in range(-2, 3) for dx in range(-2, 3))
                a, b = sorted(sc, key=sc.get, reverse=True)[:2]
                ok = sc[a] >= .6 and sc[a] - sc[b] >= .1
                out.append({'key': a if ok else None, 'guess': self.jobs[a], 'score': round(sc[a], 2)})
        return out


def scan(img_path, rooms, medals):
    """rooms: 방 이름 -> 그림의 자리, medals: 메달리온의 열쇠 -> 하는 일."""
    scr = _Screen(img_path, rooms, medals)
    cells = []
    for f in range(1, 11):
        for s in range(-4, 5) if f < 10 else (0,):
            x, y = 700 + 52 * (f + s), 742 - 44.5 * (f - s)
            cells.append({'f': f, 's': s, **scr.tile(x, y), 'target': scr.highlighted(x, y)})
    if not any(c['kind'] == 'room' for c in cells):
        raise ToolError('bad_input', f'사원 콘솔 화면이 아니거나 판이 가려졌다: {img_path}')
    # 카드를 든 채 마우스를 올린 초록 칸에는 아직 놓지 않은 카드가 비쳐 보인다. 초록 방만 있으면 메달리온을 쓸 방을 고르는 중이다
    card_mode = any(c['target'] and c['kind'] != 'room' for c in cells)
    for i, c in enumerate(cells):
        if card_mode and c['target'] and c['kind'] != 'empty':
            cells[i] = {'f': c['f'], 's': c['s'], 'kind': 'empty', 'target': True, 'preview': True}
    return {'cells': cells, 'cards': scr.cards(), 'medallions': scr.medallions()}
