"""창고 화면 읽기: 어느 탭인가, 칸마다 무엇이 몇 개인가.

칸의 그림을 게임 그림(icons.py)과 견주고, 개수와 등급 글자는 견본에서 뽑은 본(glyphs.json)과 견준다.
가려졌거나 둘째 후보와 가까우면 모름(None)으로 둔다. 틀린 수보다 모름이 낫다.
"""
import functools, glob, json, os, re
from dataclasses import dataclass

import numpy as np
from PIL import Image

from app.base import ToolError

from . import icons

HERE = os.path.dirname(os.path.abspath(__file__))
# 아래 치수는 모두 1920×1080 화면의 픽셀
SIZE = 53                                       # 게임 그림을 화면에 그리는 크기
R = 23                                          # 칸을 견주는 창의 반폭
FULL, GHOST = (2, 2, 29), (16, 11, 4)           # 물건이 있는 칸과, 흐린 그림만 있는 빈 칸의 바탕색
NUMBER, WORD = (-20.5, -20.5), (21.5, 8.5)      # 칸의 가운데에서 개수의 왼쪽 위와 등급 글자의 오른쪽 위까지
WIDE = {**dict.fromkeys('0123456789', 8), 'I': 4, 'V': 8, 'X': 8}      # 글자마다 차지하는 너비
FAR = 4                                         # 화면이 이만큼 어긋난 것까지 맞춘다
HALF = (-1, -.5, 0, .5, 1)
ICON = np.ones((2 * R, 2 * R), bool)            # 그림을 견줄 자리. 개수와 등급 글자의 자리는 뺀다
ICON[:17, :35] = ICON[-18:, -34:] = False
CORNERS = np.s_[:3, -3:], np.s_[:3, :3], np.s_[-3:, :3], np.s_[-3:, -3:]      # 오른쪽 위부터
ROMAN = [a + b for a in ('', 'X') for b in ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX')] + ['XX']
# 믿는 정도. check.py가 견본을 흐리게, 어긋나게, 밝게, 가려 보며 틀린 것을 안 내는지 본다
SAME, GHOSTLY, EMPTY = .85, .55, .7             # 물건의 그림, 빈 칸의 흐린 그림, 자유 칸의 빈 무늬
DIGIT, DIGIT_GAP = .8, .08                      # 숫자, 둘째 후보와의 차이
TAIL = 30                                       # 숫자가 끝난 뒤의 자리와 게임 그림의 밝기 차이


@dataclass(frozen=True)
class Seen:
    state: str                                  # 있음, 빔, 모름(가려짐)
    id: str | None = None
    n: int | None = None
    score: float = 0.                           # 그림이 닮은 정도


def _norm(v):
    v = v - v.mean(-1, keepdims=True)
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-6)


def _like(v, t):
    """(닮은 정도, v가 t의 몇 배로 진한가)"""
    v, t = v.ravel() - v.mean(), t.ravel() - t.mean()
    return float(v @ t / (np.linalg.norm(v) * np.linalg.norm(t) + 1e-6)), float(v @ t / (t @ t + 1e-6))


@functools.cache
def tabs():
    out = []
    for path in sorted(glob.glob(os.path.join(HERE, 'tabs', '*.json'))):
        with open(path, encoding='utf-8') as f:
            out.append(json.load(f))
    return out


@functools.cache
def _glyphs():
    """글자 -> 밝기. 둘레 한 픽셀의 검은 테두리까지 들고, 견주지 않을 자리는 -1"""
    with open(os.path.join(HERE, 'glyphs.json'), encoding='utf-8') as f:
        return {k: np.array(v, dtype=np.float32) for k, v in json.load(f).items()}


@functools.cache
def _ink(text, x, y):
    """글을 그린 것 -> (밝기, 견줄 자리). x, y = 0이나 0.5. 반 픽셀은 이웃과 고르게 섞는다. 글자는 (1, 1)에서 시작한다"""
    h = max(_glyphs()[c].shape[0] for c in text)
    a = np.full((h + 1, sum(WIDE[c] for c in text) + 3), -1, dtype=np.float32)
    at = 0
    for c in text:
        t = _glyphs()[c]
        a[:h, at:at + t.shape[1]] = np.maximum(a[:h, at:at + t.shape[1]], t)
        at += WIDE[c]
    for axis, half in ((1, x), (0, y)):
        if half:
            b = np.roll(a, 1, axis)
            a = np.where((a >= 0) & (b >= 0), (a + b) / 2, -1)
    return a, a >= 0


@functools.lru_cache(20000)
def _render(path, x, y, back):
    """그림을 화면의 크기로 그린 창. x, y = 창의 가운데에서 칸의 가운데까지"""
    im = icons.picture(path)
    big, k = Image.new('RGBA', (im.width + 200, im.height + 200)), im.width / SIZE
    big.paste(im, (100, 100))
    x, y = big.width / 2 - x * k, big.height / 2 - y * k
    small = big.resize((2 * R, 2 * R), Image.BICUBIC, box=(x - R * k, y - R * k, x + R * k, y + R * k))
    out = Image.new('RGBA', small.size, back + (255,))
    out.alpha_composite(small)
    return np.asarray(out.convert('RGB'), dtype=np.float32)


@functools.cache
def _bank(back):
    """한 칸짜리 그림 전부"""
    files = [f for f in icons.groups() if icons.picture(f).width == icons.picture(f).height <= 108]
    return files, _norm(np.array([_render(f, 0, 0, back)[ICON].ravel() for f in files]))


def pattern(v):
    """창의 무늬: 밝기를 두 픽셀씩 줄인 것"""
    return v.mean(-1).reshape(R, 2, R, 2).mean((1, 3))


def _word(i):
    """이 품목의 그림에 겹쳐 적히는 등급 글자"""
    level = re.search(r'-(\d+)$', i)
    return ROMAN[int(level[1])] if level and int(level[1]) < len(ROMAN) else 'II' if i.startswith('greater-') else 'III' if i.startswith('perfect-') else ''


class Screen:
    def __init__(self, path):
        with Image.open(path) as im:
            im = im.convert('RGB')
        if abs(im.width / im.height - 16 / 9) > .01 or im.width < 1900:
            raise ToolError('bad_input', f'16:9 게임 화면 전체(1920×1080부터)만 읽는다: {im.width}×{im.height}')
        if im.size != (1920, 1080):
            im = im.resize((1920, 1080), Image.LANCZOS)
        self.a = np.asarray(im, dtype=np.float32)
        self.low = self.a.min(-1)                 # 흰 글자는 여기서 가장 뚜렷하다
        self.of = {i: f for f, ids in icons.groups().items() for i in ids}

    def window(self, x, y):
        return self.a[int(y) - R:int(y) + R, int(x) - R:int(x) + R]

    def place(self, tab):
        """이 탭으로 보면 -> (그림이 맞는 칸의 몫, 어긋난 만큼)"""
        cells = [c for c in tab['cells'].values() if c[2] in self.of]
        want = _norm(np.array([_render(self.of[i], x % 1, y % 1, FULL)[ICON].mean(-1) for x, y, i in cells]))
        gray = self.a.mean(-1, keepdims=True)
        fit = {(dx, dy): (want * _norm(np.array([gray[int(y) + dy - R:int(y) + dy + R, int(x) + dx - R:int(x) + dx + R, 0][ICON] for x, y, _ in cells]))).sum(-1)
               for dx in range(-FAR, FAR + 1) for dy in range(-FAR, FAR + 1)}
        best = max(fit, key=lambda at: np.median(fit[at]))
        return float((fit[best] > .5).sum() / len(tab['cells'])), best

    def fit(self, path, x, y, back):
        """(닮은 정도, 진한 정도, 그린 창, 맞춘 가운데). 한 픽셀 안에서 가장 잘 맞는 자리로"""
        v = self.window(x, y)[ICON]
        return max(((*_like(v, (t := _render(path, x % 1 + dx, y % 1 + dy, back))[ICON]), t, (x + dx, y + dy)) for dx in HALF for dy in HALF), key=lambda r: r[0])

    def rivals(self, x, y, back):
        """이 칸과 가장 닮은 그림 여섯: [(닮은 정도, 진한 정도, 그린 창, 맞춘 가운데, 그림)]"""
        files, bank = _bank(back)
        near = _norm(np.array([self.window(x + dx, y + dy)[ICON].ravel() for dx in (-1, 0, 1) for dy in (-1, 0, 1)]))
        return sorted(((*self.fit(files[k], x, y, back), files[k]) for k in (bank @ near.T).max(1).argsort()[-6:]), key=lambda r: -r[0])

    def clear(self, x, y, bare, corners):
        """칸의 귀퉁이가 그대로 보이나. 창이 칸을 가리면 귀퉁이부터 가린다"""
        return all(abs(self.window(x, y)[c].mean((0, 1)) - bare[c].mean((0, 1))).max() < 15 for c in corners)

    # ---- 글자 ----

    def digits(self, x, y, least=.5):
        """그 자리의 숫자 후보 [(닮은 정도, 숫자)], 좋은 것부터. 밝기가 흰 글자의 least배가 안 되면 0"""
        out, X, Y = [], int(x) - 1, int(y) - 1
        for c in '0123456789':
            t, mask = _ink(c, x % 1, y % 1)
            score, gain = _like(self.low[Y:Y + t.shape[0], X:X + t.shape[1]][mask], t[mask])
            out.append((score if gain > least else 0., c))
        return sorted(out, reverse=True)

    def number(self, x, y, bare=None, X=0, Y=0):
        """칸 왼쪽 위의 개수 | None. x, y = 칸의 가운데, bare = 글자 없는 그림의 창(무엇인지 모르면 None), X, Y = 그 창의 가운데"""
        _, x, y = max((self.digits(x + NUMBER[0] + dx, y + NUMBER[1] + dy)[0][0], x + NUMBER[0] + dx, y + NUMBER[1] + dy) for dx in HALF for dy in HALF)
        text = ''
        while True:
            (score, c), (second, _) = self.digits(x + 8 * len(text), y)[:2]
            if score < DIGIT or len(text) == 5:
                break
            if score - second < DIGIT_GAP:
                return None
            text += c
        if not text or text[0] == '0' or score > DIGIT - .15:
            return None
        if bare is not None:                      # 가려진 뒷자리를 빼고 읽지 않게, 숫자가 끝난 자리에 게임 그림이 그대로 보이는지 본다
            l, t = round(x) + 8 * len(text) + 1, round(y)
            if abs(self.low[t:t + 11, l:l + 7] - bare.min(-1)[t - Y + R:t - Y + R + 11, l - X + R:l - X + R + 7]).mean() > TAIL or not self.clear(X, Y, bare, CORNERS[:1]):
                return None
        return int(text)

    def word(self, x, y, bare):
        """칸 오른쪽 아래의 등급 글자('' = 없음) | None. 게임 그림 위에 글을 그려 보고 화면과 가장 가까운 것"""
        low, seen, best = bare.min(-1), self.window(x, y).min(-1), []
        right, top = round(x % 1 + WORD[0]) + R, round(y % 1 + WORD[1]) + R
        box = np.s_[top - 2:top + 13, right - 34:]
        for word in ROMAN:
            error = float(abs(low[box] - seen[box]).mean()) if not word else 999.
            for dx in HALF if word else ():
                for dy in HALF:
                    t, mask = _ink(word, dx % 1, dy % 1)
                    draw, X, Y = low.copy(), right + int(np.floor(dx)) - t.shape[1] + 2, top + int(np.floor(dy)) - 1
                    part = draw[Y:Y + t.shape[0], X:X + t.shape[1]]
                    t, mask = t[:, :part.shape[1]], mask[:, :part.shape[1]]
                    part[mask] = t[mask]
                    error = min(error, float(abs(draw[box] - seen[box]).mean()))
            best.append((error, word))
        best.sort()
        return best[0][1] if best[0][0] < 25 and best[1][0] - best[0][0] > 3 else None

    # ---- 칸 ----

    def fixed(self, x, y, i) -> Seen:
        """놓이는 것이 정해진 칸"""
        if i not in self.of:                      # 게임 그림을 못 받았다
            return Seen('모름')
        score, gain, bare, at = self.fit(self.of[i], x, y, FULL)
        bare = np.minimum(bare * gain, 255)
        if score >= SAME and gain > .5:
            if len(icons.groups()[self.of[i]]) > 1 and self.word(x, y, bare) != _word(i):
                return Seen('모름', score=score)
            return Seen('있음', i, self.number(*at, bare, int(x), int(y)), score)
        score, gain, *_ = self.fit(self.of[i], x, y, GHOST)
        # 비치는 창에 가린 물건도 흐리게 보인다. 그때는 숫자도 흐리게 보이고 바탕이 푸르다
        corner = np.mean([self.window(x, y)[c].mean((0, 1)) for c in CORNERS], 0)
        number = max(self.digits(x + NUMBER[0] + dx, y + NUMBER[1] + dy, .03)[0][0] for dx in HALF for dy in HALF)
        return Seen('빔' if score >= GHOSTLY and .1 < gain < .3 and number < DIGIT - .1 and corner[2] - corner[0] < 2.5 else '모름', score=score)

    def free(self, x, y) -> Seen:
        """무엇이든 놓이는 칸"""
        v = self.window(x, y)
        score, gain = _like(pattern(v), _glyphs()['빈칸'])
        if score > EMPTY and .5 < gain < 2 and v.max() < 60:
            return Seen('빔', score=score)
        (score, gain, bare, at, path), *others = self.rivals(x, y, FULL)
        if score < SAME or gain < .5:
            return Seen('모름', None, self.number(x, y) if self.clear(x, y, np.full(v.shape, FULL), CORNERS) else None, score)
        bare = np.minimum(bare * gain, 255)
        n, ids, word = self.number(*at, bare, int(x), int(y)), icons.groups()[path], self.word(x, y, bare)
        for other, gain, t, *_ in others:         # 색만 다른 형제가 많다. 둘이 다른 자리만 놓고 본다
            t = np.minimum(t * gain, 255)
            apart = (abs(t - bare).mean(-1) > 30) & ICON
            if score - other < .2 and (apart.sum() < 20 or abs(v - bare)[apart].mean() > .5 * abs(v - t)[apart].mean()):
                return Seen('있음', None, n, score)
        if len(ids) > 1 and not word and ids[0] not in {i for tab in tabs() for *_, i in tab['cells'].values()}:
            return Seen('있음', None, n, score)   # 그림이 같은 것이 여럿인데 등급 글자가 없다
        hit = [i for i in ids if _word(i) == word or len(ids) == 1 and word == '']
        return Seen('있음', hit[0] if len(hit) == 1 else None, n, score)


def scan(path) -> tuple[str, dict[str, Seen]]:
    """-> (탭, {칸의 자리: 읽은 것})"""
    s = Screen(path)
    if not s.of:
        raise ToolError('outside', '견줄 게임 그림을 못 받았다', '인터넷이 되는지 보고 다시 한다')
    (good, (dx, dy)), tab = max(((s.place(t), t) for t in tabs()), key=lambda r: r[0][0])
    if good < .6:
        raise ToolError('bad_input', f'아는 창고 탭이 아니거나 가려졌다. 읽을 줄 아는 탭: {", ".join(t["tab"] for t in tabs())}')
    return tab['tab'], {**{at: s.fixed(x + dx, y + dy, i) for at, (x, y, i) in tab['cells'].items()}, **{at: s.free(x + dx, y + dy) for at, (x, y) in tab['free'].items()}}
