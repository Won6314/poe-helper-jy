import os
import re

from app import base
from app.base import ToolError
from app.base.cmd import Cmd
from app.content.castles import castles, castles_list, castles_mark
from app.content.expedition import expedition, tally_text
from app.content.temple import temple
from app.contracts import IsleAsk


def _expedition_args(p):
    p.add_argument('ask', help='지도 엔진의 /ask를 저장한 JSON 파일(IsleAsk). - 이면 표준 입력')
    p.add_argument('--icon', action='append', default=[], metavar='번호=점수', help='이번만 쓸 아이콘 점수. 번호는 icons의 차례(0부터)이고 결과 그림에 있다')


def _expedition(a):
    if a.ask != '-' and not os.path.isfile(a.ask):
        raise ToolError('bad_input', f'파일이 없다: {a.ask}')
    if a.ask == '-':
        text = base.stdin()
    else:
        with open(a.ask, encoding='utf-8') as f:
            text = f.read()
    scores = {}
    for one in a.icon:
        i, _, v = one.partition('=')
        try:
            scores[int(i)] = float(v)
        except ValueError:
            raise ToolError('bad_input', f'--icon 12=-5 꼴로 적는다: {one}') from None
    return expedition(base.dto.load(IsleAsk, text), scores)


def _expedition_text(r):
    return '\n'.join([f'총점 {r.score:g} · 폭약 {r.explosives}개 · {tally_text(r.tally)}', *(f'주의: {n}' for n in r.notes),
                      '놓는 차례(지도 좌표, 첫 점은 기폭 장치): ' + ' '.join(f'{x:.0f},{y:.0f}' for x, y in r.points), f'그림: {r.picture} (다른 안은 같은 폴더의 plan2.png부터)'])


def _temple_args(p):
    p.add_argument('shot', help='사원 콘솔 화면(16:9)')
    p.add_argument('--goal', choices=['atziri', 'architect'], help='안 주면 왕실 전실이 있을 때 앗지리')
    p.add_argument('--cards', help='읽은 카드 대신 쓸 것: 네거리,꺾임:f-1+s+1,청동세공실')


def _where(cell):
    f, s = map(int, re.fullmatch(r'f(-?\d+)s(-?\d+)', cell).groups())
    return f'앞으로 {f}칸, ' + ('가운데' if not s else f"{'오른쪽' if s > 0 else '왼쪽'} {abs(s)}")


def _temple_text(r):
    out = [f"목표: {'앗지리' if r.goal == 'atziri' else '건축가'}", *r.notes]
    for title, moves in (('1안', r.moves), ('2안', r.second)):
        out += [f'-- {title}'] * bool(moves) + [f'{i}. {card} → {_where(at)} → {why}' for i, (card, at, why) in enumerate(moves, 1)]
    return '\n'.join(out + ['-- 메달리온(1안을 놓은 뒤)'] * bool(r.medallions) + list(r.medallions) + [f'그림(1안): {r.picture}'])


def hour(iso):
    return iso[5:16].replace('T', ' ')




def _castles_text(r):
    out = [f"성 {sum(r.factions.values())}곳: {', '.join(f'{k} {n}' for k, n in r.factions.items())} · {hour(r.at)}에 받음 · 다시 받을 수 있는 때 {hour(r.again)}"]
    out += [f'이번에는 새로 못 받아 받아 둔 것으로 답한다. {r.error}'] * bool(r.error)
    out.append((f'{hour(r.since)} 뒤로 주인이 바뀐 성 ' if r.since else '지금 주인 · 성 ') + f'{len(r.rows)}곳' + (' (시각은 차지한 때, 방향은 지도 가운데에서 본 것, ★는 표시해 둔 성)' if r.rows else ''))
    for c in r.rows:
        who = ' → '.join(o or '이전 주인 모름' for o in c.owners) if len(set(c.owners)) > 1 or not r.since else f'{c.owners[-1]}(뺏겼다가 되찾음)'
        out.append(f"{'★ ' if c.mine else ''}{hour(c.captured)}  {who}  {c.side}({'오른쪽' if c.right >= 0 else '왼쪽'} {abs(c.right)}, {'위' if c.up >= 0 else '아래'} {abs(c.up)}) · 성 {c.index}번"
                   + (f' {c.name}' if c.name else '') + ''.join(f' · {s}' for s in c.state))
    if any(None in c.owners for c in r.rows):
        out.append(f'이전 주인은 모으기 시작한 {hour(r.began)} 뒤로 바뀐 것만 안다')
    return '\n'.join(out)


def _mine(p):
    p.add_argument('--mine', action='store_true', help='표시해 둔 성만')


def _since(p):
    p.add_argument('--since', default='6h', metavar='때', help="이 뒤로 바뀐 것: 3h, 90m, 2d, 14:00, '12-31 09:00'. 안 적으면 6시간")
    _mine(p)


def _mark(p):
    p.add_argument('index', nargs='+', type=int, help='성의 번호')
    p.add_argument('--name', help='게임에서 보이는 이름을 붙인다. 성 하나에만')


COMMANDS = {
    'castles': Cmd(_since, lambda a: castles(a.since, a.mine), _castles_text),
    'castles list': Cmd(_mine, lambda a: castles_list(a.mine), _castles_text),
    'castles mark': Cmd(_mark, lambda a: castles_mark(tuple(a.index), True, a.name), _castles_text),
    'castles unmark': Cmd(lambda p: p.add_argument('index', nargs='+', type=int, help='성의 번호'), lambda a: castles_mark(tuple(a.index), False), _castles_text),
    'expedition': Cmd(_expedition_args, _expedition, _expedition_text),
    'temple': Cmd(_temple_args, lambda a: temple(a.shot, a.goal, a.cards), _temple_text),
}
