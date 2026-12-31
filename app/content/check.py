"""짧은 확인. 사원과 룬형태는 옛 툴의 답(check-old.json)과 견주고, 대탐험은 계약의 견본 IsleAsk로 배치를 찾아 지킬 것을 다시 잰다.

python -m app.content.check [all]      all은 카드를 많이 쥔 사원 열 장까지 본다(1분 넘게)
사원의 화면은 app/samples/e2e/shot-*.png다.
"""
import base64
import dataclasses
import importlib
import io
import json
import os
import sys
import tempfile
import time
from unittest import mock

import numpy as np
from PIL import Image

from app import base, gamedata, ninja
from app.contracts import LiveState, PanelPress, ToolStatus

SHOTS = os.path.join(base.ROOT, 'app', 'samples', 'e2e')
LIVE = LiveState(v=1, log_offset=0, connected=True, game_on=True, seen_at='', level=None, area_id='ExpeditionLogBook_Basin', area=None, area_level=None, area_seed=1, town=False, entered_at=None, deaths_today=0, other_character=False)


def _temple(old, full):
    from app.content.temple import temple
    bad = []
    for i, (name, want) in enumerate(old.items()):
        shot, _, cards = name.partition('|')
        if cards and i > 1 and not full:
            continue
        got = temple(os.path.join(SHOTS, shot), None, cards or None)
        new = {'goal': got.goal, 'moves': [list(m) for m in got.moves], 'second': [list(m) for m in got.second], 'medallions': list(got.medallions)}
        bad += [f'사원 {shot}{"(카드 많이)" if cards else ""} {k}: {want[k]} → {new[k]}' for k in want if want[k] != new[k]]
    return bad


def _temple_view():
    """콘솔 위의 표시: 카드와 칸에 같은 번호가 짝으로 뜨고, 카드를 집은 채거나 판이 가려지면 표시를 안 낸다."""
    import tempfile
    from PIL import ImageDraw
    from app.base import ToolError
    from app.content.temple import temple_view
    bad, first = [], os.path.join(SHOTS, 'shot-01.png')

    def code(path):
        try:
            temple_view(path)
        except ToolError as e:
            return e.code
    v = temple_view(first)
    nums = sorted(m.n for m in v.marks if m.kind == 'num')
    if nums != [1, 1, 2, 2, 3, 3, 4, 4] or sum(m.kind == 'text' for m in v.marks) != 2:
        bad.append(f'사원 표시: 번호가 짝이 안 맞는다 {nums}')
    if len(v.lines) > 8 or max(map(len, v.lines)) > 40:
        bad.append('사원 표시: 글이 길다')
    if code(os.path.join(SHOTS, 'shot-02.png')) != 'busy':
        bad.append('사원 표시: 카드를 집은 화면을 가려내지 못한다')
    with tempfile.TemporaryDirectory() as d, Image.open(first) as im:
        im = im.convert('RGB')
        ImageDraw.Draw(im).rectangle((700, 560, 1080, 760), fill=(8, 8, 10))
        im.save(os.path.join(d, 'covered.png'))
        if code(os.path.join(d, 'covered.png')) != 'bad_input':
            bad.append('사원 표시: 가려진 판에 표시를 낸다')
    return bad


def _answers(ask):
    """청 하나를 끝까지: 나온 IslePlans들."""
    from app.content import isle_ask, isle_plans
    out, end = [], time.time() + 90
    isle_ask(ask)
    while time.time() < end:
        new = isle_plans()
        if new:
            out.append(new)
            if new.done >= 100 or new.error:
                return out
        time.sleep(.2)
    return out


def _walled(wall, x, y, size, inside):
    """벽 그림의 (x, y) 둘레에 네모난 벽을 더한 것. inside면 속까지 벽, 아니면 테두리만."""
    with Image.open(io.BytesIO(base64.b64decode(wall))) as im:
        a = np.array(im.convert('1'))
    hole = a[y - size + 1:y + size, x - size + 1:x + size].copy()
    a[y - size:y + size + 1, x - size:x + size + 1] = True
    if not inside:
        a[y - size + 1:y + size, x - size + 1:x + size] = hole
    out = io.BytesIO()
    Image.fromarray(a).save(out, 'PNG')
    return base64.b64encode(out.getvalue()).decode()


def _broken(ask, plan):
    """배치 하나가 어긴 것. 찾는 코드를 쓰지 않고 벽 그림에서 다시 잰다."""
    rules, bad = gamedata.expedition(), []
    with Image.open(io.BytesIO(base64.b64decode(ask.wall))) as im:
        wall = np.asarray(im.convert('1'))
    p, squash = np.array(plan.points) - ask.origin, np.array([1, .791])
    for k, (a, b) in enumerate(zip(p, p[1:]), 1):
        way = a + (b - a) * np.linspace(0, 1, 400)[:, None]
        x, y = np.rint(way).astype(int).T
        if wall[y, x].any():
            bad.append(f'{k}번 폭약으로 가는 길이 벽을 넘는다')
        if np.hypot(*((b - a) / squash)) > rules.reach * rules.reach_scale * (1 + ask.reach_pct / 100):
            bad.append(f'{k}번 폭약이 너무 멀다')
    icons = np.array([i[1:] for i in ask.icons]) - ask.origin
    room = np.array([rules.radius * rules.radius_scale * (1 + ask.radius_pct / 100) + rules.margin.get(k, 0) for k, *_ in ask.icons])
    got = np.nonzero((np.hypot(*np.moveaxis((icons[:, None] - p[None, 1:]) / squash, -1, 0)) <= room[:, None]).any(1))[0].tolist()
    if got != list(plan.got):
        bad.append(f'터지는 아이콘이 다르다: {plan.got} → {got}')
    if not set(ask.must) <= set(got) or plan.miss:
        bad.append(f'꼭 넣을 것 {ask.must} 가운데 못 넣은 것 {plan.miss}')
    if tuple(plan.points[0]) != tuple(ask.bomb) or len(plan.points) - 1 != ask.n:
        bad.append(f'첫 점 {plan.points[0]}, 폭약 {len(plan.points) - 1}개')
    return bad


def _expedition(say):
    from app.content.island import step
    ask = base.dto.sample('IsleAsk')
    first = _answers(ask)
    if not first or first[-1].error or not first[-1].plans:
        return [f'대탐험: 답이 안 나온다: {first[-1:]}']
    # 견본의 must는 하나뿐이다. 가장 좋은 배치가 지나치는 둘(2, 21)도 꼭 넣게 해 본다
    more = dataclasses.replace(ask, id=ask.id + 1, must=(*ask.must, 2, 21), radius_pct=20, reach_pct=10)
    second = _answers(more)
    if not second or second[-1].error or not second[-1].plans:
        return [f'대탐험: 꼭 넣을 것을 더하니 답이 안 나온다: {second[-1:]}']
    say(f'대탐험: {[a.done for a in first]} {[p.value for p in first[-1].plans]}점, 꼭 {more.must}, 반경 +20%, 거리 +10%면 {[p.value for p in second[-1].plans]}점')
    bad = [f'대탐험 {q.id}번 청의 {i}번 배치: {t}' for q, a in ((ask, first), (more, second)) for i, p in enumerate(a[-1].plans, 1) for t in _broken(q, p)]
    if any(a.id != q.id for q, rows in ((ask, first), (more, second)) for a in rows) or len(first) < 3:
        bad.append(f'대탐험: 도중의 답이 이상하다: {[(a.id, a.done) for a in first + second]}')
    if not _answers(dataclasses.replace(ask, bomb=(-999., -999.)))[-1].error:
        bad.append('대탐험: 지도 밖의 기폭 장치에 까닭을 안 준다')
    x, y = (int(b - o) for b, o in zip(ask.bomb, ask.origin))
    for what, size, inside, free in (('벽으로 읽힌 그림 위', 9, True, True), ('좁은 고리 안', 4, False, True), ('큰 벽 속', 45, True, False)):      # 폭탄 자리에 벽을 그려 넣는다. 그림만 한 것은 비우고 찾는다(사용자 12-31)
        got = _answers(dataclasses.replace(ask, wall=_walled(ask.wall, x, y, size, inside)))[-1]
        say(f'대탐험: 폭탄이 {what}이면 {got.error}')
        if bool(got.plans) != free or got.error != (None if free else '폭탄 둘레가 벽으로 막혀 있습니다'):
            bad.append(f'대탐험: 폭탄이 {what}인데 {got.error}, 배치 {len(got.plans)}개')
    press = PanelPress(content='expedition', run='1', id='1', op='start', button=None, x=None, y=None, shift=None, cancel=False)
    panel = step(press, LIVE)
    if panel is None or panel.pick or panel.buttons or step(dataclasses.replace(press, op='end'), LIVE) is not None:
        bad.append(f'대탐험: 작은 창이 시작과 끝내기만 하지 않는다: {panel}')
    town = dataclasses.replace(LIVE, area_id='G1_town')
    out = [step(press, town), step(None, town), step(None, LIVE), step(None, town)]      # 섬 밖에서 켜고, 다른 섬 밖으로, 섬으로, 섬에서 나감
    if out[0] is None or out[1] != out[0] or out[2] != panel or out[3] is not None:
        bad.append(f'대탐험: 섬 밖에서 켠 창이 섬까지 이어지지 않는다: {[p and p.lines[0].text for p in out]}')
    return bad


def _runes(old):
    from app.content.runes import priced
    table = ninja.prices(max_age_h=1e6)
    ids, rows, bad = {}, priced(table).rows, []
    for r in gamedata.names('Runeshape'):
        ids.setdefault(r.ko, set()).add(r.id)
    bad += [f'룬형태 {r.text}: 닌자에 없는데 {r.each_ex}' for r in rows if r.each_ex is not None and not ids[r.text] & table.ex.keys()]
    if all(r.each_ex is not None for r in rows):
        bad.append('룬형태: 값을 모르는 보상이 하나도 없다')
    bad += [f'룬형태 {r.text}: 레벨별 값의 범위가 없다({r.tag})' for r in rows if r.text in ('미가공 스킬 젬', '미가공 정신력 젬', '미가공 보조 젬') and '레벨 모름' not in (r.tag or '')]
    if {r.text: list(r.qty) for r in rows} != {k: v[2] for k, v in old.items()}:
        bad.append(f'룬형태: 보상이나 수량이 옛것과 다르다: {sorted({r.text for r in rows} ^ old.keys())[:4]}')
    return bad


def _castles():
    """바깥에 묻지 않고: 바뀐 것만 남기나, 이전 주인을 아나, 5분과 30분을 지키나, 막히면 간격을 늘리나"""
    from app.base import ToolError
    c = importlib.import_module('app.content.castles')      # 같은 이름의 함수가 모듈을 가린다
    start, asked, bad = c._sec('2026-12-31T12:00:00+09:00'), [], []
    clock = [start]

    def castle(faction, hour, i=0):
        return {'x': 2, 'y': 12, 'faction': faction, 'captured': f'2026-12-31T{hour}:00+09:00', 'near': [i], 'state': []}
    answers = [{'0': castle('Karui', '09:00'), '1': castle('Karui', '10:00')}, {'0': castle('Maraketh', '12:20'), '1': castle('Karui', '10:00')}, ToolError('outside', '막힘'), ToolError('outside', '막힘'),
               {'0': castle('Ezomyte', '14:00'), '1': castle('Karui', '14:10')}]

    def answer(_league):
        asked.append((clock[0] - start) / 60)
        a = answers[len(asked) - 1]
        if isinstance(a, ToolError):
            raise a
        return a
    with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'POE_VAR': d}), mock.patch.object(c, '_download', answer), mock.patch.object(c.time, 'time', lambda: clock[0]), mock.patch.object(base, 'log', lambda *a, **k: None):
        for minute, by_hand in ((0, False), (4, True), (20, False), (31, False), (62, False), (80, True), (93, False), (120, True), (154, False)):
            clock[0] = start + minute * 60
            c.castles_poll(by_hand)
        r = c.report(c._load(), c.since_when('4h'))
        rows = {x.index: x for x in r.rows}
        if asked != [0, 31, 62, 93, 154]:
            bad.append(f'성: 받은 때가 다르다(분): {asked}')
        if len(rows) != 2 or rows[0].owners != ('카루이', '마라케스', '에조미어') or rows[1].owners != ('카루이', '카루이') or (rows[0].right, rows[0].up, rows[0].side) != (-10, 14, '북서쪽'):
            bad.append(f'성: 바뀐 것이 다르다: {r.rows}')
        c.castles_mark((0,), name=' 북쪽  성 ')
        c.castles_mark((1,))
        c.castles_mark((1,), on=False)
        if [(x.index, x.mine, x.name) for x in c.report(c._load(), None, mine=True).rows] != [(0, True, '북쪽 성')]:
            bad.append('성: 표시한 성만 고르지 못한다')
        if [x.index for x in c.report(c._load(), c.since_when('14:05')).rows] != [1]:
            bad.append('성: 때를 못 가른다')
    return bad


def check(full: bool = False, say=lambda t: None) -> ToolStatus:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'check-old.json'), encoding='utf-8') as f:
        old = json.load(f)
    if not os.path.isdir(SHOTS):
        return ToolStatus(module='content', ok=False, line='견줄 사원 화면이 없다: ' + SHOTS, fix=None)
    bad = _temple(old['temple'], full) + _temple_view() + _expedition(say) + _runes(old['runes']) + _castles()
    return ToolStatus(module='content', ok=not bad, line=f'{len(bad)}곳 다름: ' + ' / '.join(bad[:4])[:1500] if bad else '사원이 옛 답과 같고, 대탐험 배치가 벽을 안 넘고 꼭 넣을 것을 다 넣고, 시세 없는 보상은 None이다', fix=None)


if __name__ == '__main__':
    r = check('all' in sys.argv, print)
    print(r.line)
    raise SystemExit(not r.ok)
