"""짧은 확인. 견본 한 장을 사람이 읽은 것과 맞대고, 흐리게, 어긋나게, 밝게, 가려 보며 틀린 것을 하나도 안 내는지 본다. 모름은 괜찮다.

python -m app.wealth.check 표      견본의 칸마다 읽은 것과 둘째 후보
python -m app.wealth.check 글자    견본에서 글자의 본(glyphs.json)을 다시 뽑는다
"""
import dataclasses, io, json, os, sys, tempfile
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_dilation

from app import base
from app.base import ToolError
from app.contracts import StashCell, StashRead, ToolStatus

from . import core, icons, screen

SHOT = os.path.join(base.ROOT, 'app', 'samples', 'stash', '오브-1920.png')
# 사람이 읽은 것(2026-12-29). 빈 칸은 -
FIXED = dict(zip(('a1', 'a2', 'a3', 'b1', 'b2', 'b3', 'c1', 'c2', 'c3', 'd1', 'd2', 'd3', 'e1', 'e2', 'e3', 'f1', 'f2', 'f3', 'g1', 'g2', 'g3', 'h1', 'h2', 'i1', 'i2', 'i3', 'j1', 'k1', 'k2', 'k3', 'l1', 'l2', 'm1', 'n1', 'n2', 'n3', 'n4'),
                 '37 60 2 40 82 1 6 12 1 391 46 - 244 7 - 103 28 2 3 - 450 - - 51 7 4 30 30 84 52 19 39 91 - 5 1 3'.split()))
FREE = [('scarlet-hide', 1), ('incurable-hide', 4), ('thaumaturgic-flux-17', 3), ('crimson-silver', 1), ('crimson-leather', 4), ('crimson-copper', 4), ('thaumaturgic-flux-13', 1),
        ('bloodvial-of-rithva', 2), ('auric-gold', 2), ('sanguine-iron', 2), ('crimson-iron', 3), ('vaal-arcanists-infuser', 1), ('bloodvial-of-sevira', 1), None]


SHARP = ('JPEG 90', 'JPEG 75', '1, 0픽셀 어긋남', '0, 1픽셀 어긋남', '-2, 1픽셀 어긋남', '2, -2픽셀 어긋남', '1440p', '1440p JPEG 80', '4K', '어둡게', '밝게')      # 거의 다 읽어야 하는 것


def _truth():
    tab = next(t for t in screen.tabs() if t['tab'] == '오브')
    return {**{at: None if n == '-' else (tab['cells'][at][2], int(n)) for at, n in FIXED.items()}, **{f'free{k}': x for k, x in enumerate(FREE, 1)}}


def _wrong(seen, truth, covered=()):
    """틀리게 읽은 칸. 모름은 틀린 것이 아니다. covered = 가린 칸이라 '빔'이라고 해도 안 되는 것"""
    bad = []
    for at, want in truth.items():
        s = seen[at]
        if s.state == '빔' and (want or at in covered) or s.state == '있음' and (not want or s.id not in (None, want[0]) or s.n not in (None, want[1])) or s.state == '모름' and s.n not in (None, want and want[1]):
            bad.append(f'{at}: {want} → {s.state} {s.id} {s.n}')
    return bad


def _unknown(seen):
    return [at for at, s in seen.items() if s.state != '빔' and (s.id is None or s.n is None)]


def _jpeg(im, quality):
    out = io.BytesIO()
    im.save(out, 'JPEG', quality=quality)
    return Image.open(out).convert('RGB')


def _moved(im, x, y):
    return im.transform(im.size, Image.AFFINE, (1, 0, -x, 0, 1, -y), Image.BILINEAR)


def _bright(im, k, gamma=1.):
    return Image.fromarray((np.clip((np.asarray(im) / 255.) ** gamma * k, 0, 1) * 255).astype(np.uint8))


def changes(im):
    """견본을 바꾼 것들"""
    big = lambda w, h, how: im.resize((w, h), how)
    yield 'JPEG 90', _jpeg(im, 90)
    yield 'JPEG 75', _jpeg(im, 75)
    yield 'JPEG 50', _jpeg(im, 50)
    for x, y in ((1, 0), (0, 1), (-2, 1), (2, -2), (.5, 0), (0, .5), (.5, .5), (1.3, -.7)):
        yield f'{x}, {y}픽셀 어긋남', _moved(im, x, y)
    yield '1440p', big(2560, 1440, Image.BICUBIC)
    yield '1440p JPEG 80', _jpeg(big(2560, 1440, Image.BICUBIC), 80)
    yield '4K', big(3840, 2160, Image.LANCZOS)
    yield '1440p로 키웠다 줄임', big(2560, 1440, Image.BILINEAR).resize(im.size, Image.BILINEAR)
    yield '어둡게', _bright(im, .8)
    yield '밝게', _bright(im, 1.2)
    yield '감마 0.8', _bright(im, 1, .8)
    yield '감마 1.25', _bright(im, 1, 1.25)
    yield '밝게, 반 픽셀, JPEG 75', _jpeg(_moved(_bright(im, 1.15), .5, .5), 75)


def made(im, rng):
    """다른 개수와 다른 물건을 그려 넣은 창고 -> (그림, 답). 견본에 없는 수에서도 맞나 본다"""
    a, truth, tab = np.asarray(im).copy(), {}, screen.tabs()[0]
    files, R = screen._bank(screen.FULL)[0], screen.R
    for at, (x, y, *i) in {**tab['cells'], **tab['free']}.items():
        path = next(f for f, ids in icons.groups().items() if i[0] in ids) if i else files[rng.integers(len(files))]
        i = i[0] if i else icons.groups()[path][rng.integers(len(icons.groups()[path]))]
        n, word, v = int(rng.integers(1, 10 ** rng.integers(1, 5))), screen._word(i) if len(icons.groups()[path]) > 1 else '', screen._render(path, x % 1, y % 1, screen.FULL).copy()
        for text, l, t in ((str(n), int(x % 1 + screen.NUMBER[0]), int(y % 1 + screen.NUMBER[1])), (word, int(x % 1 + screen.WORD[0]) - sum(screen.WIDE[c] for c in word), int(y % 1 + screen.WORD[1]))):
            if text:
                ink, mask = screen._ink(text, 0, 0)
                part = v[max(0, t + R - 1):t + R - 1 + ink.shape[0], l + R - 1:l + R - 1 + ink.shape[1]]
                ink, mask = ink[-part.shape[0]:, :part.shape[1]], mask[-part.shape[0]:, :part.shape[1]]
                part[mask] = ink[mask][:, None]
        a[int(y) - R:int(y) + R, int(x) - R:int(x) + R] = v.round()
        truth[at] = i, n
    return Image.fromarray(a), truth


def covered(im, rng):
    """설명 창이나 마우스가 몇 칸을 가린 것 -> (그림, 반 넘게 가려진 칸)"""
    im, tab = im.copy(), screen.tabs()[0]
    draw, x, y = ImageDraw.Draw(im, 'RGBA'), int(rng.integers(20, 560)), int(rng.integers(140, 700))
    w, h = (int(rng.integers(60, 260)), int(rng.integers(40, 200))) if rng.random() < .6 else (18, 26)
    if w > 18:
        draw.rectangle((x, y, x + w, y + h), fill=(8, 8, 10, 255 if rng.random() < .5 else 225), outline=(120, 100, 60))
        for k in range(y + 8, y + h - 12, 16):
            draw.text((x + 8, k), '37 Orb 250 1'[:w // 9], fill=(230, 230, 230))
    else:
        draw.polygon(((x, y), (x + w, y + h * .6), (x + 4, y + h)), fill=(214, 190, 130), outline=(20, 15, 10))
    over = lambda cx, cy: max(0, min(cx + 23, x + w) - max(cx - 23, x)) * max(0, min(cy + 23, y + h) - max(cy - 23, y)) / 46 ** 2
    return im, [at for at, (cx, cy, *_) in {**tab['cells'], **tab['free']}.items() if over(cx, cy) > .5]


def card_over(im, alpha):
    """도우미 카드가 왼쪽 아래에 떠 있는 채로 찍힌 것 -> (그림, 반 넘게 가려진 칸)"""
    im, tab = im.copy(), screen.tabs()[0]
    draw = ImageDraw.Draw(im, 'RGBA')
    draw.rectangle((18, 600, 560, 760), fill=(16, 17, 22, alpha))
    for k in range(4):
        draw.text((30, 612 + 34 * k), '재산 502.8 div 450 37 1'[3:], fill=(235, 230, 220), font_size=22)
    return im, [at for at, (_, y, *_) in {**tab['cells'], **tab['free']}.items() if y > 600]


def reading() -> list[str]:
    truth, im, rng, bad = _truth(), Image.open(SHOT).convert('RGB'), np.random.default_rng(29), []
    with tempfile.TemporaryDirectory(prefix='wealth-check-') as d:
        path = os.path.join(d, 'shot.png')

        def see(name, x, truth, over=(), most=None):
            x.save(path, compress_level=1)
            seen = screen.scan(path)[1]
            bad.extend(f'{name}: {w}' for w in _wrong(seen, truth, over))
            if most is not None and len(_unknown(seen)) > most:
                bad.append(f'{name}: 모름이 {len(_unknown(seen))}칸 {_unknown(seen)}')
            return seen
        see('견본', im, truth, most=0)
        other, answer = made(im, rng)
        see('그려 넣은 창고', other, answer, most=2)
        for name, x in changes(im):
            see(name, x, truth, most=2 if name in SHARP else None)
        for name, x in list(changes(other))[1::2]:
            see('그려 넣은 창고 ' + name, x, answer)
        for k in range(24):
            x, over = covered(im if k % 2 else other, rng)
            see(f'가림 {k}', x, truth if k % 2 else answer, over)
        for alpha in (110, 150, 190, 215, 235, 255):
            for x, t in ((im, truth), (other, answer)):
                shown, over = card_over(x, alpha)
                seen = see(f'카드에 가림({alpha})', shown, t, over if alpha > 180 else ())
                if alpha > 180 and any(seen[at].state != '모름' for at in over):
                    bad.append(f'카드({alpha})에 가린 칸을 읽었다: {[at for at in over if seen[at].state != "모름"]}')
        tab = screen.tabs()[0]
        mixed, spots, R = im.copy(), list(tab['cells'].values()), screen.R
        for (x, y, _), (u, v, _) in zip(spots, spots[5:] + spots[:5]):       # 자리는 같고 놓인 것이 다른 탭
            mixed.paste(im.crop((int(u) - R, int(v) - R, int(u) + R, int(v) + R)), (int(x) - R, int(y) - R))
        half = im.copy()
        half.paste((8, 8, 10), (0, 120, 640, 420))
        for name, x in {'놓인 것이 다른 탭': mixed, '반 넘게 가린 창고': half, '빈 화면': Image.new('RGB', im.size), '잘린 그림': im.crop((0, 0, 660, 760)), '16:9로 잘린 그림': im.crop((0, 100, 1280, 820)), '창고 자리를 옮긴 그림': _moved(im, 30, 0),
                        **{'사원 화면': Image.open(os.path.join(base.ROOT, 'app', 'samples', 'e2e', 'shot-01.png'))}}.items():
            x.save(path, compress_level=1)
            try:
                bad.append(f'{name}: 거절하지 않았다({screen.scan(path)[0]})')
            except ToolError as e:
                if e.code != 'bad_input':
                    bad.append(f'{name}: {e.code} {e.say}')
    return bad


def counting() -> list[str]:
    """셈과 남기기. 임시 자리에 저장된 시세만으로"""
    bad = []
    with open(base.var('ninja', 'prices.json'), encoding='utf-8') as f:
        prices = f.read()
    cell = lambda at, i, n: StashCell(at=at, id=i, ko=i and core._ko(i), n=n, old=None)
    shot = lambda at, *cells: StashRead(v=1, tab='오브', at=f'2026-12-{at}:00+09:00', cells=cells)
    with tempfile.TemporaryDirectory(prefix='wealth-check-') as d, mock.patch.dict(os.environ, {'POE_VAR': d, 'POE_MARKET': 'saved'}):
        base.write(base.var('ninja', 'prices.json'), prices)
        try:
            core.total()
            bad.append('읽은 것이 없는데 재산을 말한다')
        except ToolError as e:
            bad += [] if e.code == 'not_set' else [f'읽은 것이 없을 때: {e.code}']
        first = core.keep(shot('27T10:00', cell('g3', 'divine', 10), cell('free1', 'scarlet-hide', 2), cell('free2', '없는-것', 5), cell('free3', None, 3), cell('free4', 'auric-gold', 1)))
        each = {x.id: x.div for x in first.lines}
        if abs(each['divine'] - 10) > 1e-9 or each['없는-것'] is not None or first.lines[-1].id != '없는-것' or (first.tabs[0].unknown, first.tabs[0].unpriced) != (1, 1) or abs(first.div - sum(x or 0 for x in each.values())) > 1e-9:
            bad.append(f'셈: {first}')
        old = core.keep(shot('26T10:00', cell('g3', 'divine', 999)))
        if old.div != first.div or old.days != first.days:
            bad.append('옛 그림이 새것을 덮는다')
        hidden = core.keep(shot('28T10:00', cell('g3', None, None), cell('free1', None, None), cell('free2', 'scarlet-hide', 2), cell('free4', 'auric-gold', None), cell('free5', None, None)))
        got = {x.id: x.n for x in hidden.lines}
        if got != {'divine': 10, 'scarlet-hide': 2, 'auric-gold': 1} or hidden.tabs[0].unknown != 2 or hidden.tabs[0].kept != 2 or [x.day[-2:] for x in hidden.days] != ['27', '28']:
            bad.append(f'가려진 칸: {got}, {hidden.tabs}, 이어 쓴 칸 {hidden.tabs[0].kept}')
        last = core.keep(shot('28T11:00', cell('g3', 'divine', 7)))
        text = core.card(last, '오브').lines
        if abs(last.div - 7) > 1e-9 or len(last.days) != 2 or len(text) > 4 or any(len(x) > 90 for x in text) or not any(x.startswith('12-27보다 -') for x in text):
            bad.append(f'카드: {text}')
        apart = dataclasses.replace(last, days=(dataclasses.replace(last.days[0], tabs=('룬',)), last.days[1]))
        if any('보다' in x for x in core.card(apart, '오브').lines):
            bad.append('읽은 탭이 다른 날과 견준다')
    return bad


def check() -> ToolStatus:
    if not os.path.exists(SHOT):
        return ToolStatus('wealth', True, '견본이 없어 건너뜀', None)
    if not icons.fetch()[0]:
        return ToolStatus('wealth', True, '게임 그림을 못 받아 건너뜀', None)
    bad = counting() + reading()
    return ToolStatus('wealth', not bad, f'{len(bad)}곳 틀림: ' + ' / '.join(bad[:6]) if bad else '견본의 51칸이 사람이 읽은 것과 같고, 흐리게, 어긋나게, 밝게, 가려 봐도 틀린 수를 안 낸다', None)


def make():
    """견본에서 글자의 본을 뽑는다. 글자는 어디서나 같은 밝기로 찍히므로, 나온 자리마다 겹쳐 값이 똑같은 밝은 픽셀만 글자로 본다"""
    im = np.asarray(Image.open(SHOT).convert('RGB'))
    low, tab, places = im.min(-1).astype(int), screen.tabs()[0], {'I': [(290, 661, 4), (286, 661, 4)], 'X': [(270, 661, 8), (517, 661, 8)], 'V': [(278, 661, 8)]}
    for at in ('a1', 'g3', 'd1', 'e1', 'b2', 'c1', 'a2', 'b1', 'c2', 'd2', 'e2', 'i1', 'f2', 'k2', 'l2', 'l1', 'k3', 'f1', 'k1'):
        x, y, _ = tab['cells'][at]
        for k, c in enumerate(FIXED[at]):
            places.setdefault(c, []).append((int(x + screen.NUMBER[0]) + 8 * k, int(np.ceil(y + screen.NUMBER[1])), 8))
    out = {}
    for c, rows in sorted(places.items()):
        got = [low[y - 1:y + (11 if c in 'IVX' else 12), x - 1:x + w + 1] for x, y, w in rows]
        ink = (got[0] > 100) & (np.max(got, 0) - np.min(got, 0) < 4)
        ink[:, 0] = False
        out[c] = np.where(binary_dilation(ink, np.ones((3, 3))), np.where(ink, got[0], 0), -1).tolist()
    x, y = map(int, tab['free']['free14'])
    out['빈칸'] = screen.pattern(im[y - screen.R:y + screen.R, x - screen.R:x + screen.R].astype(np.float32)).round().astype(int).tolist()
    base.write(os.path.join(screen.HERE, 'glyphs.json'), '{\n' + ',\n'.join(f'"{c}": {json.dumps(v, separators=(",", ":"))}' for c, v in out.items()) + '\n}\n')


def table():
    tab, seen = screen.tabs()[0], screen.scan(SHOT)[1]
    s = screen.Screen(SHOT)
    print('| 자리 | id | 한국어 | 개수 | 닮음 | 둘째 후보 | 차이 |\n|---|---|---|---|---|---|---|')
    for at, (x, y, *i) in {**tab['cells'], **tab['free']}.items():
        got = seen[at]
        rows = s.rivals(x, y, screen.GHOST if got.state == '빔' else screen.FULL)
        mine, i = (screen.icons.groups()[rows[0][4]]), got.id or (i[0] if i else None)
        first = f'{rows[0][0]:.3f}' + ('' if not i or i in mine else f'(가장 닮은 것이 다름: {mine[0]})')
        empty = i is None
        print(f'| {at} | {i or "-"}{" (빈 칸)" if got.state == "빔" and i else ""} | {core._ko(i) if i else "빈 칸"} | {"빔" if got.state == "빔" else got.n} | '
              + (f'{got.score:.3f}(빈 무늬) | - | - |' if empty else f'{first} | {screen.icons.groups()[rows[1][4]][0]} | {rows[0][0] - rows[1][0]:.3f} |'))


if __name__ == '__main__':
    if sys.argv[1:] == ['글자']:
        make()
    elif sys.argv[1:] == ['표']:
        table()
    else:
        r = check()
        print(r.line)
        raise SystemExit(not r.ok)
