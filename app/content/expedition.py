"""대탐험의 명령: 저장된 IsleAsk 하나에서 배치를 찾아 그림과 함께 낸다."""
import collections
import glob
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app import base, gamedata, setting
from app.base import ToolError
from app.content.expedition_plan import SQUASH, improve, land
from app.contracts import ExpeditionPlan, IsleAsk

COLOR = {'희귀화폐': '#ffe000', '화폐': '#ffa040', '고유': '#ff5040', '동굴': '#ff70ff', '무작위': '#ffffff', '지도': '#c8c8ff', '갑옷': '#b0b0b0', '무기': '#b0b0b0', '장신구': '#b070ff',
         '보석': '#40d0a0', '룬': '#4060ff', '조각': '#c04040', '탐험': '#d0d0ff', '정수': '#d0d0ff', '잔존물': '#5aa0ff', '특수': '#00e5ff'}


def scores_of(icons):
    rule = setting.get('내빌드').content.expedition
    return [rule.get(k, 0) for k, *_ in icons]


def tally(ask, got):
    c = collections.Counter(ask.icons[i][0] for i in got)
    return dict(sorted(c.items(), key=lambda t: list(COLOR).index(t[0]) if t[0] in COLOR else len(COLOR)))


def tally_text(count):
    return ' · '.join(f'{k} {n}' for k, n in count.items())


def _font(size):
    for p in ('/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc', '/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf'):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


def draw(ask, path, title, plan, radius):
    m, z, top = land(ask), 2, 40
    back = np.full((*m.line.shape, 3), 18, np.uint8)
    back[m.area] = (30, 52, 30)
    back[m.line] = (200, 110, 200)
    im = Image.new('RGB', (ask.w * z, ask.h * z + top))
    im.paste(Image.fromarray(back).resize((ask.w * z, ask.h * z), Image.NEAREST), (0, top))
    g = ImageDraw.Draw(im, 'RGBA')
    at = lambda p: ((p[0] - ask.origin[0]) * z, (p[1] - ask.origin[1]) * z + top)
    spots = [at(p) for p in plan.points]
    for x, y in spots[1:]:
        g.ellipse((x - radius * z, y - radius * SQUASH * z, x + radius * z, y + radius * SQUASH * z), fill=(60, 255, 60, 38), outline=(60, 255, 60, 190), width=2)
    g.line(spots, fill=(255, 255, 120, 230), width=3)
    for i, (k, *p) in enumerate(ask.icons):
        x, y = at(p)
        color = COLOR.get(k, '#ffffff')
        g.ellipse((x - 8, y - 8, x + 8, y + 8), fill=color if i in plan.got else None, outline=color, width=3)
        g.text((x + 10, y - 9), str(i), font=_font(15), fill=color, stroke_width=2, stroke_fill='black')
    for i, (x, y) in enumerate(spots):
        g.ellipse((x - 13, y - 13, x + 13, y + 13), fill=(20, 20, 20, 235), outline=(255, 255, 120), width=2)
        g.text((x, y), str(i) if i else '폭', font=_font(15), fill='white', anchor='mm')
    g.text((12, top // 2), title, font=_font(21), fill='white', anchor='lm')
    im.save(path)


def expedition(ask: IsleAsk, scores: dict[int, float]) -> ExpeditionPlan:
    """scores는 ask.icons의 차례(0부터) → 이번만 쓸 점수."""
    points = scores_of(ask.icons)
    for i, v in scores.items():
        if not 0 <= i < len(points):
            raise ToolError('bad_input', f'아이콘 번호는 0~{len(points) - 1}이다: {i}')
        points[i] = v
    rules, plans = gamedata.expedition(), ()
    for _, plans in improve(ask, points, rules):
        pass
    for old in glob.glob(base.var('content', 'expedition', 'plan*.png')):
        os.remove(old)
    pictures = [base.var('content', 'expedition', f'plan{i}.png') for i in range(1, len(plans) + 1)]
    for i, (p, path) in enumerate(zip(plans, pictures), 1):
        draw(ask, path, f'{i}번  총점 {p.value:g}   {tally_text(tally(ask, p.got))}', p, rules.radius * rules.radius_scale * (1 + ask.radius_pct / 100))
    best = plans[0]
    notes = (f"꼭 넣을 것 가운데 못 넣은 아이콘: {', '.join(map(str, best.miss))}번",) if best.miss else ()
    return ExpeditionPlan(explosives=len(best.points) - 1, points=best.points, score=best.value, tally=tally(ask, best.got), picture=pictures[0], notes=notes)
