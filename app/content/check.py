"""짧은 확인: 사원 1장 + 대탐험 1회 + 룬형태 + 성 기록만 본다."""
import base64
import dataclasses
import importlib
import io
import json
import os
import tempfile
import time
from unittest import mock

import numpy as np
from PIL import Image

from app import base, gamedata, ninja
from app.contracts import LiveState, PanelPress, ToolStatus

SHOTS = os.path.join(base.ROOT, 'app', 'samples', 'e2e')
LIVE = LiveState(v=1, log_offset=0, connected=True, game_on=True, seen_at='', level=None, area_id='ExpeditionLogBook_Basin', area=None, area_level=None, area_seed=1, town=False, entered_at=None, deaths_today=0, other_character=False)


def _temple_one(old):
    from app.content.temple import temple, temple_view
    shot = 'shot-01.png'
    want = old[shot]
    got = temple(os.path.join(SHOTS, shot), None, None)
    new = {'goal': got.goal, 'moves': [list(m) for m in got.moves], 'second': [list(m) for m in got.second], 'medallions': list(got.medallions)}
    bad = [f'사원 {shot} {k}: {want[k]} → {new[k]}' for k in want if want[k] != new[k]]
    v = temple_view(os.path.join(SHOTS, shot))
    nums = sorted(m.n for m in v.marks if m.kind == 'num')
    if nums != [1, 1, 2, 2, 3, 3, 4, 4]:
        bad.append(f'사원 표시 번호 불일치: {nums}')
    return bad


def _broken(ask, plan):
    rules, bad = gamedata.expedition(), []
    with Image.open(io.BytesIO(base64.b64decode(ask.wall))) as im:
        wall = np.asarray(im.convert('1'))
    p, squash = np.array(plan.points) - ask.origin, np.array([1, .791])
    for k, (a, b) in enumerate(zip(p, p[1:]), 1):
        way = a + (b - a) * np.linspace(0, 1, 400)[:, None]
        x, y = np.rint(way).astype(int).T
        if wall[y, x].any():
            bad.append(f'{k}번 폭약이 벽을 넘음')
        if np.hypot(*((b - a) / squash)) > rules.reach * rules.reach_scale * (1 + ask.reach_pct / 100):
            bad.append(f'{k}번 폭약이 너무 멂')
    icons = np.array([i[1:] for i in ask.icons]) - ask.origin
    room = np.array([rules.radius * rules.radius_scale * (1 + ask.radius_pct / 100) + rules.margin.get(k, 0) for k, *_ in ask.icons])
    got = np.nonzero((np.hypot(*np.moveaxis((icons[:, None] - p[None, 1:]) / squash, -1, 0)) <= room[:, None]).any(1))[0].tolist()
    if got != list(plan.got):
        bad.append(f'터지는 아이콘 불일치: {plan.got} → {got}')
    if not set(ask.must) <= set(got) or plan.miss:
        bad.append(f'필수 누락: {plan.miss}')
    return bad


def _expedition_one():
    from app.content.expedition import scores_of
    from app.content.expedition_plan import improve
    from app.content.island import step
    ask = base.dto.sample('IsleAsk')
    plans = ()
    for _, plans in improve(ask, scores_of(ask.icons), gamedata.expedition(), rounds=1, seconds=0.2):
        pass
    if not plans:
        return ['대탐험 답 없음']
    bad = [f'대탐험 배치 오류: {t}' for p in plans for t in _broken(ask, p)]
    press = PanelPress(content='expedition', run='1', id='1', op='start', button=None, x=None, y=None, shift=None, cancel=False)
    panel = step(press, LIVE)
    if panel is None or step(dataclasses.replace(press, op='end'), LIVE) is not None:
        bad.append('대탐험 작은 창 시작/종료 오류')
    return bad


def _runes(old):
    from app.content.runes import priced
    table = ninja.prices(max_age_h=1e6)
    rows, bad = priced(table).rows, []
    if {r.text: list(r.qty) for r in rows} != {k: v[2] for k, v in old.items()}:
        bad.append('룬형태 보상/수량 불일치')
    return bad


def _castles():
    c = importlib.import_module('app.content.castles')
    start, clock, bad = c._sec('2026-12-31T12:00:00+09:00'), [0.0], []
    clock[0] = start
    ans = iter([{'0': {'x': 2, 'y': 12, 'faction': 'Karui', 'captured': '2026-12-31T09:00:00+09:00', 'near': [0], 'state': []}},
                {'0': {'x': 2, 'y': 12, 'faction': 'Maraketh', 'captured': '2026-12-31T12:20:00+09:00', 'near': [0], 'state': []}}])
    with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'POE_VAR': d}), mock.patch.object(c, '_download', lambda _: next(ans)), mock.patch.object(c.time, 'time', lambda: clock[0]), mock.patch.object(base, 'log', lambda *a, **k: None):
        c.castles_poll(False)
        clock[0] = start + 31 * 60
        c.castles_poll(False)
        r = c.report(c._load(), c.since_when('4h'))
        if not r.rows or r.rows[0].owners != ('카루이', '마라케스'):
            bad.append(f'성 주인 변경 기록 오류: {r.rows}')
    return bad


def check() -> ToolStatus:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'check-old.json'), encoding='utf-8') as f:
        old = json.load(f)
    if not os.path.isdir(SHOTS):
        return ToolStatus(module='content', ok=False, line='견줄 사원 화면이 없다: ' + SHOTS, fix=None)
    bad = _temple_one(old['temple']) + _expedition_one() + _runes(old['runes']) + _castles()
    return ToolStatus(module='content', ok=not bad, line=f'{len(bad)}곳 다름: ' + ' / '.join(bad[:4])[:600] if bad else '사원 1장 + 대탐험 1회 + 룬형태 + 성 기록 정상', fix=None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
