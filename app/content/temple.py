"""바알 사원 배치 추천: Temple Solver의 답을 게임의 한국어 이름으로 옮긴다.

화면 읽기와 배치 계산은 temple_solver/의 원본이 한다. 전략은 앗지리 직행(Atziri Rush)이다.
칸은 (f, s): f = 앞으로, s = 좌우(오른쪽이 +). 계산기의 칸 번호 i는 왼쪽 위(앗지리 쪽 왼편)부터 줄마다 9칸이다.
"""
import os
import re
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from app import base, gamedata
from app.base import ToolError
from app.content.temple_ask import ask
from app.contracts import TemplePlan

DIRS = {'f+1': 1, 's+1': 2, 'f-1': 4, 's-1': 8}          # 계산기의 길 방향 비트
WAY = {'f+1': '앞', 'f-1': '뒤', 's-1': '왼', 's+1': '오'}
ROMAN = ('', 'I', 'II', 'III', 'IV')
ICONS = {'garrison': 'IconGarrison', 'armoury': 'IconArmoury', 'commander': 'IconCommander', 'spymaster': 'IconViperSpymaster', 'smithy': 'IconSmithy',
         'alchemy': 'IconAlchemyLab', 'legion': 'IconViperLegionBarracks', 'transcendent': 'IconTranscendentBarracks', 'synth': 'IconSynthflesh', 'surgeon': 'IconFleshSurgeon',
         'golem': 'IconGolemWorks', 'thaumaturge': 'IconThaumaturge', 'corruption': 'IconCorruption', 'sacrifice': 'IconSacrificialChamber', 'generator': 'IconGenerator',
         'vault': 'IconVault', 'architect': 'IconArchitect', 'access': 'IconAccessChamber', 'reward': 'IconRewardCurrency', 'gems': 'IconRewardGem', 'augments': 'IconRewardSocketable',
         'tablets': 'IconRewardTablet', 'uniques': 'IconRewardUnique', 'extraction': 'IconRewardExtract', 'sacrificial': 'SacrificeRoom',
         **{b: 'IconBiome' + b for b in ('Water', 'Mountain', 'Grass', 'Forest', 'Swamp', 'Desert')}}
MEDALS = {'lock': ('PreventDeletionOfRoom', '무너짐 1회 방지'), 'upgrade': ('LevelUpRoom', '방 등급 올림'), 'reroll': ('RerollRemainingRewardRoom', '방 카드 바꿈'),
          'extra': ('ExtraRewardRoom', '제한된 방 하나 더'), 'reward': ('RerollRewardRoom', '제한된 방 바꿈'), 'waystone': ('RandomWaystoneModifier', '경로석 속성 추가')}
PLACED = tuple(k for k in ICONS if k not in ('architect', 'access', 'reward', 'gems', 'augments', 'tablets', 'uniques', 'extraction', 'sacrificial') and not k[0].isupper())


def picture(path):
    """gamedata가 준 그림의 자리. 상대 경로는 helper/ 아래다."""
    return os.path.join(base.ROOT, 'helper', path)


class Names:
    """계산기의 방 이름 → 게임 화면에 뜨는 이름. 그림 이름이 같은 것끼리 잇는다."""

    def __init__(self):
        rooms = {os.path.splitext(os.path.basename(r.icon))[0]: r for r in gamedata.temple().rooms}
        self.rooms = {key: rooms[icon] for key, icon in ICONS.items() if icon in rooms}
        self.keys = {n: key for key, r in self.rooms.items() for n in (r.ko, *r.names.values())}

    def room(self, key, tier=None):
        """같은 방도 등급마다 이름이 다르다. tier를 안 주면 놓는 카드의 이름."""
        if key == 'path':
            return '길'
        r = self.rooms.get(key)
        return key if not r else r.names.get(tier or min(r.names, default=1), r.ko)

    def card(self, c):
        if c['id'] != 'path':
            return self.room(c['id'])
        arms = [d for d, bit in DIRS.items() if c['mask'] & bit]
        shape = {4: '네거리', 3: '세갈래'}.get(len(arms)) or ('직선' if set(arms) in ({'f+1', 'f-1'}, {'s+1', 's-1'}) else '꺾임')
        return f'{shape} 길' + ('' if len(arms) == 4 else '(' + ''.join(w for d, w in WAY.items() if d in arms) + ')')

    def medal(self, item):
        kind, _, room = item.partition(':')
        return f'방 추가: {self.rooms[room].ko if room in self.rooms else room}' if kind == 'add' else MEDALS[kind][1]


def _cell(i):
    return 9 - i // 9, i % 9 - 4


def _where(i):
    f, s = _cell(i)
    return f'앞으로 {f}칸, ' + ('가운데' if not s else f"{'오른쪽' if s > 0 else '왼쪽'} {abs(s)}")


def _at(i):
    return 'f{}s{}'.format(*_cell(i))


def parse_cards(text, names):
    """'네거리,꺾임:f-1+s+1,대장간' -> 계산기의 카드 목록."""
    out = []
    for word in filter(None, (w.strip() for w in text.split(','))):
        arms = word.partition(':')[2]
        if word == '네거리':
            out.append({'id': 'path', 't': 1, 'mask': 15})
        elif re.fullmatch(r'[fs][+-]1(\+[fs][+-]1)+', arms):
            out.append({'id': 'path', 't': 1, 'mask': sum(DIRS[d] for d in set(re.findall(r'[fs][+-]1', arms)))})
        elif names.keys.get(word) in PLACED:
            out.append({'id': names.keys[word], 't': 2 if names.keys[word] in ('legion', 'transcendent') else 1, 'mask': 15})
        else:
            raise ToolError('bad_input', f"모르는 카드 '{word}'. 길은 네거리 또는 꺾임:f-1+s+1 꼴, 방은 {', '.join(names.room(k) for k in PLACED)}")
    return out


def _goal(step):
    return '왕실 전실과 석실' if step['route']['stage'] == 'atziri' else '건축가의 방'


def _why(names, a, b, i, move):
    """한 수의 까닭: 놓기 전 판 a와 놓은 뒤 판 b의 차이."""
    out, x, y = [], len(a['route']['gaps']), len(b['route']['gaps'])
    if a['route']['stage'] == b['route']['stage'] and x != y:
        out.append(f'{_goal(b)}까지 남은 칸 {x} → {y}' if y else f'{_goal(b)}까지 모두 이어짐')
    for j, (c, d) in enumerate(zip(a['board'], b['board'])):
        if c and d and c != d and d['id'] != 'path':
            out.append(f"{names.room(c['id'], c['t'])}({','.join(map(str, _cell(j)))}) {ROMAN[c['t']]} → {names.room(d['id'], d['t'])} {ROMAN[d['t']]}")
    if b['board'][i]['id'] != 'path':
        c = b['board'][i]
        out.append(f"{ROMAN[c['t']]}등급 {names.room(c['id'], c['t'])}")
    if move.get('side') or move.get('spare'):
        out.append('무너질 때 길 대신 사라질 곁방. 안 놓아도 된다')
    return ', '.join(out) or '길을 잇는 데 쓴다'


def _draw(shot, marks):
    im = Image.open(shot).convert('RGB')
    k = im.width / 1920
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', round(24 * k))
    d = ImageDraw.Draw(im)
    for text, i, kind in marks:
        f, s = _cell(i)
        x, y = (700 + 52 * (f + s)) * k, (742 - 44.5 * (f - s)) * k
        color = (255, 210, 60) if kind == 'path' else (90, 220, 255)
        d.polygon([(x - 44 * k, y), (x, y - 38 * k), (x + 44 * k, y), (x, y + 38 * k)], outline=color, width=max(2, round(3 * k)))
        d.ellipse([x - 18 * k, y - 18 * k, x + 18 * k, y + 18 * k], fill=(0, 0, 0), outline=color, width=max(2, round(2 * k)))
        d.text((x, y), text, font=font, fill=color, anchor='mm')
    out = base.var('content', 'temple', 'plan.png')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    im.save(out)
    return out


def _rewards(names, got, path, goal, notes):
    """건축가를 잡은 뒤 제한된 방을 놓는 화면."""
    event = got.get('encounter')
    if not event:
        raise ToolError('bad_input', '제한된 방 카드 화면인데 계산기가 받지 않았다. 건축가의 방까지 이어졌는지 본다')
    name = lambda m: names.room(event['cards'][m['index']]['id'])
    if not event['tiles']:
        notes.append('제한된 방 카드를 하나 골라 놓을 칸이 초록으로 켜진 화면을 다시 올린다. 초록 칸이 있어야 자리를 정한다')
    notes += [f"더 놓아도 되는 것: {name(m)} → {_where(m['i'])}" for m in event['optional']]
    return TemplePlan(goal=goal, moves=tuple((name(m), _at(m['i']), '제한된 방') for m in event['moves']), second=(), medallions=(),
                      picture=_draw(path, [(str(n), m['i'], 'room') for n, m in enumerate(event['moves'], 1)]), notes=tuple(notes))


def _moves(names, plan, steps):
    """[(카드, 칸, 까닭, 길인가)]. 희생실 카드는 다른 카드를 다 놓은 뒤, after가 붙은 카드 앞이다."""
    out, n = [], 0
    for m in plan['moves']:
        if not m.get('after'):
            card, n = plan['cards'][m['index']], n + 1
            out.append(((f"메달리온 '{names.medal('add:' + card['id'])}'" if card.get('source') else names.card(card)), m['i'], _why(names, steps[n - 1], steps[n], m['i'], m), card['id']))
    if plan.get('sacrifice'):
        i, card = plan['sacrifice']['i'], plan['sacrifice']['card']
        out.append(('희생실', i, f"{names.room(card['id'], card['t'])}을(를) 없애고 희생의 방을 한 등급 올림", 'sacrificial'))
    return out + [(names.card(c), m['i'], '희생실로 비운 칸에 놓음', c['id']) for m in plan['moves'] if m.get('after') for c in [plan['cards'][m['index']]]]


def temple(path: str, goal: Literal['atziri', 'architect'] | None, cards: str | None) -> TemplePlan:
    if not os.path.isfile(path):
        raise ToolError('bad_input', f'그림이 없다: {path}')
    names, notes = Names(), []
    got = ask(path, {'rush': True}, parse_cards(cards, names) if cards else None)
    seen = got['read']
    if not seen['board'] or not got.get('steps') or not got['accepted']:
        raise ToolError('bad_input', f'사원 콘솔 화면이 아니거나 판이 가려졌다: {path}')
    aim = got['steps'][0]['route']['stage']
    if goal and goal != aim:
        notes.append('목표는 판을 보고 정해진다: 왕실 전실이 있으면 앗지리, 없으면 건축가')
    if seen['uncertain']:
        notes.append('확실히 못 읽은 칸: ' + ' / '.join(map(_where, seen['uncertain'])))
    if not cards and None in (seen['hand'] or {}).get('items', ()):
        notes.append('못 읽은 카드가 있다. --cards로 고쳐 넣으면 된다')
    if seen['rewards']:
        return _rewards(names, got, path, aim, notes)
    if 'plan' not in got:
        raise ToolError('bad_input', '판에서 입구의 길이나 건축가의 방, 왕실 전실을 못 찾았다. 판 전체가 보이는 화면이어야 한다')
    plan, end = got['plan'], got['end']
    gaps = end['route']['gaps']
    if plan['reroll']:
        notes.append("아래 카드를 놓고 메달리온 '방 카드 바꿈'을 쓴 뒤 새 화면을 올린다")
    notes.append(f'다 놓으면: {_goal(end)}까지 ' + (f'남은 칸 {len(gaps)}: ' + ' / '.join(map(_where, gaps)) if gaps else '모두 이어짐'))
    if end['doors']:
        notes.append(f"문이 안 열린다: 문 앞에 방 {end['doors']}개를 더 이어야 한다")
    if plan['skipped']:
        notes.append('안 놓는 카드: ' + ', '.join(names.card(plan['cards'][n]) for n in plan['skipped']))
    visits = got['visits'] or {}
    if visits.get('rooms'):
        name = lambda v: names.room(end['board'][v['i']]['id'], end['board'][v['i']]['t']) + '({},{})'.format(*_cell(v['i']))
        last = {'atziri': ' → 왕실 전실의 의식 → 앗지리', 'architect': ' → 건축가'}.get(visits.get('boss'), '')
        notes.append(('들어가서 문을 열려면 깰 방: ' if last else '들어가서 돌 방: ') + ' → '.join(map(name, visits['rooms'])) + last)
    moves = _moves(names, plan, got['steps'])
    added = {s['i'] for s in plan['spend'] if got['inventory'][s['n']].startswith('add:')}
    medals = [f"{names.medal(got['inventory'][s['n']])} → {_where(s['i'])}" for s in plan['spend'] if s['i'] not in added]
    medals += [f"{names.medal(u['item'])} → {_where(u['i'])}" for u in plan['use']]
    left = list(plan['left'])
    for u in plan['use']:
        left.remove(u['item'])
    medals += ['아껴 둠: ' + ', '.join(map(names.medal, left))] if left else []
    marks = [(str(n), i, kind) for n, (_, i, _, kind) in enumerate(moves, 1)] or [(str(n), i, 'path') for n, i in enumerate(gaps, 1)]
    return TemplePlan(goal=aim, moves=tuple((c, _at(i), why) for c, i, why, _ in moves), second=(), medallions=tuple(medals), picture=_draw(path, marks), notes=tuple(notes))
