"""바알 사원 배치 추천: 읽은 판에 방 카드를 놓아 보고 가장 나은 배치를 고른다.

칸은 (f, s): f = 앞으로, s = 좌우(오른쪽이 +). 입구 (0,0), 앗지리의 석실 (10,0). 방의 관계는 gamedata, 방 값은 유저세팅에서 온다.
"""
import heapq
import os
import re
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from app import base, gamedata, setting
from app.base import ToolError
from app.content.temple_screen import scan
from app.contracts import TemplePlan

DIRS = {'f+1': (1, 0), 'f-1': (-1, 0), 's+1': (0, 1), 's-1': (0, -1)}
BACK = {'f+1': 'f-1', 'f-1': 'f+1', 's+1': 's-1', 's-1': 's+1'}
ENTRY, CHAMBER, DOOR = (0, 0), (10, 0), (9, 0)
CELLS = [(f, s) for f in range(1, 10) for s in range(-4, 5)]
NEAR = {c: [(d, (c[0] + a, c[1] + b)) for d, (a, b) in DIRS.items() if (c[0] + a, c[1] + b) in CELLS or (c[0] + a, c[1] + b) in (ENTRY, CHAMBER)]
        for c in CELLS + [ENTRY, CHAMBER]}
ROMAN = ('', 'I', 'II', 'III', 'IV')
FAR = 10 ** 6
STEP = 100                        # 길 한 칸의 비용. 건축가의 방에 닿는 칸은 앗지리 목표에서 1을 더해 같은 길이면 피한다
BEAM = 300


def picture(path):
    """gamedata가 준 그림의 자리. 상대 경로는 helper/ 아래다."""
    return os.path.join(base.ROOT, 'helper', path)


class Rule:
    """gamedata의 방 규칙과 유저세팅의 방 값. receive에 있는 것이 카드로 놓는 방이다."""

    def __init__(self, rules, content):
        rooms = [r for r in rules.rooms if r.kind == 'room']
        self.pictures = {r.ko: picture(r.icon) for r in rules.rooms}
        self.names = {r.ko: r.names for r in rules.rooms}
        self.kinds = {n: r.ko for r in rooms for n in (r.ko, *r.names.values())}
        self.receive = {r.ko: [(frozenset(group), limit) for group, limit in r.raised_by] for r in rooms}
        self.becomes = {r.ko: r.becomes for r in rooms}
        self.makers = list(dict.fromkeys(other for r in rooms for other in r.becomes))
        # 옆에 있어서 이 방으로 바뀌게 한 방은 등급을 더 올리지 않는다
        self.raises = {ko: [(g, n) for g, n in groups if not any(self.becomes[r].get(other) == ko for r in self.becomes for other in g)] for ko, groups in self.receive.items()}
        self.first = {r.ko: r.first_tier for r in rooms}
        self.power = {r.ko: r.power for r in rooms}
        self.reach, self.follows, self.medallions = rules.power_reach, rules.follows, rules.medallions
        self.apart, self.single = {ko: frozenset(others) for ko, others in rules.apart.items()}, rules.single
        self.worth, self.smithy3 = content.temple, content.temple_smithy3

    def called(self, ko, tier=None):
        """게임 화면에 뜨는 이름. 같은 방도 등급마다 다르다. tier를 안 주면 놓는 카드의 이름."""
        names = self.names.get(ko) or {}
        return names.get(tier or min(names, default=1), ko)


class Board:
    """paths: 칸 -> 뚫린 쪽, rooms: 일반 방, special: 건축가의 방·제한된 방·석실·못 읽은 칸, links: 서로 통하는 칸."""

    def __init__(self, cells, rule):
        self.rule = rule
        self.paths, self.rooms, self.special, self.links = {ENTRY: frozenset({'f+1'})}, {}, {}, {ENTRY: frozenset()}
        self.screen, self.boosted, opens = {}, set(), {ENTRY: {'f+1'}}
        for c in cells:
            at = (c['f'], c['s'])
            if c['kind'] == 'path':
                self.paths[at] = frozenset(c['open'])
            elif c['kind'] == 'room' and c['name'] in rule.receive:
                self.rooms[at], self.screen[at] = c['name'], c['tier']
                if c['boosted']:
                    self.boosted.add(at)
            elif c['kind'] != 'empty':
                self.special[at] = c.get('name') or '모름'
            opens[at] = set(c.get('open', ()))
        for at in [*self.paths, *self.rooms]:
            self.links[at] = frozenset(n for d, n in NEAR[at] if d in opens[at] and BACK[d] in opens.get(n, ()) and n not in self.special)
        self.first, self.offset = dict(self.rooms), {}
        self.offset = {at: self.screen[at] - t for at, t in self.tiers().items()}        # 메달리온처럼 규칙으로 안 보이는 몫

    def copy(self):
        b = object.__new__(Board)
        b.rule = self.rule
        b.paths, b.rooms, b.special, b.links = dict(self.paths), dict(self.rooms), self.special, dict(self.links)
        b.screen, b.boosted, b.first, b.offset = self.screen, self.boosted, self.first, self.offset
        return b

    def free(self, at):
        return at in NEAR and at not in self.paths and at not in self.rooms and at not in self.special and at != CHAMBER

    def connected(self):
        seen, todo = {ENTRY}, [ENTRY]
        while todo:
            for n in self.links[todo.pop()]:
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
        return seen

    def _join(self, a, b):
        self.links[a] = self.links.get(a, frozenset()) | {b}
        self.links[b] = self.links.get(b, frozenset()) | {a}

    def _room(self, takes, at, gives):
        """takes 종류인 at이 gives 종류를 더 받을 수 있나."""
        for group, limit in self.rule.receive[takes]:
            if gives in group:
                return sum(self.rooms.get(n) in group for n in self.links.get(at, ())) < limit
        return False

    def related(self, at, kind, n):
        other = self.rooms[n]
        return kind != other and (self._room(kind, at, other) or self._room(other, n, kind))

    def spots(self, card):
        """카드를 놓을 수 있는 칸."""
        live = self.connected()
        if card['kind'] == 'path':
            return [c for c in CELLS if self.free(c) and any(d in card['open'] and n in self.paths for d, n in NEAR[c])]
        kind = card['name']
        if kind in self.rule.single and kind in self.rooms.values():
            return []
        out = []
        for c in CELLS:
            if not self.free(c):
                continue
            near = [(d, n) for d, n in NEAR[c] if n in live]
            kinds = {self.rooms.get(n) for _, n in near}
            if kind in self.rule.apart and self.rule.apart[kind] <= kinds:
                continue
            if any(kind in (apart := self.rule.apart.get(self.rooms.get(n), ())) and apart - {kind} <= {self.rooms.get(m) for m in self.links[n]} for _, n in near):
                continue
            if any(n in self.paths and (kind != '발전기' or BACK[d] in self.paths[n]) for d, n in near) or kind != '발전기' and any(
                    n in self.rooms and (self.rooms[n] in self.rule.becomes[kind] or kind in self.rule.becomes[self.rooms[n]] or self.related(c, kind, n)) for _, n in near):
                out.append(c)
        return out

    def place(self, card, at):
        b = self.copy()
        if card['kind'] == 'path':
            b.links[at] = frozenset()
            for d, n in NEAR[at]:
                if n in b.paths:
                    if d in card['open'] or BACK[d] in b.paths[n]:
                        b._join(at, n)
                        b.paths[n] |= {BACK[d]}
                elif n in b.rooms and (b.rooms[n] != '발전기' or d in card['open']):
                    b._join(at, n)
            b.paths[at] = frozenset(card['open']) | {d for d, n in NEAR[at] if n in b.links[at]}
            return b
        kind = card['name']
        near = [(d, n) for d, n in NEAR[at] if n in b.rooms]
        for other in self.rule.makers:
            if other in self.rule.becomes[kind] and any(b.rooms[n] == other for _, n in near):
                kind = self.rule.becomes[kind][other]
        for _, n in near:
            b.rooms[n] = self.rule.becomes[b.rooms[n]].get(kind, b.rooms[n])
        b.rooms[at], b.links[at] = kind, frozenset()
        for d, n in NEAR[at]:
            if n in b.paths and (kind != '발전기' or BACK[d] in b.paths[n]):
                b._join(at, n)
                b.paths[n] |= {BACK[d]}
        for _, n in near:
            if b.related(at, kind, n):
                b._join(at, n)
        return b

    def tiers(self):
        """방마다 등급. 화면에 있던 방은 화면 등급에 이번 배치가 더한 변화만 얹는다."""
        out, power, rule = {}, {}, self.rule

        def settle(at, natural):
            same = at in self.offset and self.rooms[at] == self.first[at]
            out[at] = max(1, min(max(3, self.screen[at]) if same else 3, natural + (self.offset[at] if same else 0)))
        by = lambda at, *kinds: sum(self.rooms.get(n) in kinds for n in self.links[at])
        grow = lambda at, kind: sum(max(0, min(limit, by(at, *group)) - max(0, limit - 2)) for group, limit in rule.raises[kind])
        for at, kind in self.rooms.items():
            if kind == '발전기':
                settle(at, 1 + grow(at, kind))
                seen, edge = {at}, [n for n in self.links[at] if n in self.paths]
                for _ in range(rule.reach[out[at] - 1]):
                    seen.update(edge)
                    edge = {m for n in edge if n in self.paths for m in self.links[n]} - seen
                for n in seen - {at}:
                    power[n] = power.get(n, 0) + 1
        for at, kind in self.rooms.items():
            if kind != '발전기' and kind not in rule.follows:
                settle(at, rule.first[kind] + grow(at, kind) + min(rule.power[kind], power.get(at, 0)))
        for at, kind in self.rooms.items():
            if kind in rule.follows:
                settle(at, max([out[n] for n in self.links[at] if self.rooms.get(n) == rule.follows[kind]], default=1))
        self.power = power
        return out

    def raised(self, at, now):
        """등급 올림 메달리온을 쓴 판."""
        b, same = self.copy(), at in self.offset and self.rooms[at] == self.first[at]
        b.first, b.screen = {**self.first, at: self.rooms[at]}, {**self.screen, at: now}
        b.offset = {**self.offset, at: (self.offset[at] if same else 0) + 1}
        return b

    def opened(self, live):
        """이어진 길 칸이 옆에 있어 열리는 건축가의 방·제한된 방·석실."""
        return {c for c in self.special if (DOOR in live and DOOR in self.paths if c == CHAMBER else any(n in live and n in self.paths for _, n in NEAR[c]))}

    def value(self, live):
        total = sum(self.rule.worth.get(self.special[c], 0) for c in self.opened(live))
        for at, t in self.tiers().items():
            if at in live:
                kind = self.rooms[at]
                total += self.rule.worth.get(kind, 0) * (1 + (t - self.rule.first[kind]) / 2) + (self.rule.smithy3 if kind == '대장간' and t >= 3 else 0)
        return total

    def find(self, name):
        return next((c for c, n in self.special.items() if n == name), None)

    def route(self, live, targets, shy=None):
        """이어진 길에서 targets(칸 묶음마다 하나씩)를 모두 잇는 최소 비용과 새로 깔 길 칸. 새 길은 네거리로 친다."""
        shy = {n for _, n in NEAR[shy]} if shy else ()

        def cost(c):
            return 0 if c in self.paths else STEP + (c in shy) if self.free(c) else FAR

        def spread(starts):
            dist, prev, heap = {}, {}, [(cost(c), c, ()) for c in starts if cost(c) < FAR]
            heapq.heapify(heap)
            while heap:
                d, c, p = heapq.heappop(heap)
                if c in dist:
                    continue
                dist[c], prev[c] = d, p
                for _, n in NEAR[c]:
                    if n not in dist and cost(n) < FAR and not (c in self.paths and n in self.paths and n not in self.links[c]):
                        heapq.heappush(heap, (d + cost(n), n, c))
            return dist, prev
        maps = [spread([c for c in live if c in self.paths])] + [spread(t) for t in targets]
        best = min(((sum(m[0][c] for m in maps) - (len(maps) - 1) * cost(c), c) for c in maps[0][0] if all(c in m[0] for m in maps)), default=(FAR, None))
        way = set()
        for _, prev in maps if best[1] else ():
            c = best[1]
            while c:
                way.add(c)
                c = prev[c]
        return best[0], sorted(c for c in way if c not in self.paths)


class Goal:
    def __init__(self, name, board):
        self.name, self.arch, self.access = name, board.find('건축가의 방'), board.find('왕실 전실')

    def roads(self, b, live):
        """목표까지 남은 길 [(이름, 비용, 칸들)]. 앞의 것이 먼저다."""
        sides = lambda c: [n for _, n in NEAR[c]]
        if self.name == 'atziri':
            both = [[DOOR]] + ([sides(self.access)] if self.access else [])
            return [('석실과 왕실 전실' if self.access else '석실', *b.route(live, both, self.arch))]
        out = [('건축가의 방', *b.route(live, [sides(self.arch)]))] if self.arch else []
        return out + [('석실', *b.route(live, [[DOOR]]))]

    def rank(self, b, used, known=None):
        """작을수록 좋다. known: 방을 하나 놓기 전의 길. 그 길 위에 놓지 않았으면 남은 길은 그대로다."""
        live = b.connected()
        roads = known if known and all(b.free(c) for r in known for c in r[2]) else self.roads(b, live)
        opened = b.opened(live)
        early = self.name == 'atziri' and self.access in opened and CHAMBER not in opened
        waste = self.name == 'atziri' and self.arch in opened
        return (early, *(r[1] for r in roads), waste, -b.value(live), -used), roads


def _key(card):
    return card.get('name') or '길 ' + '+'.join(sorted(card['open']))


def _grow(goal, states, pool):
    """states에 카드를 하나씩 더 놓아 가며 나온 상태를 모두 pool에 모은다. 남은 카드가 같은 것끼리 나은 것만 남긴다."""
    while states:
        groups, seen = {}, set()
        for _, roads, b, moves, hand in states:
            for i, card in enumerate(hand):
                if any(_key(card) == _key(h) for h in hand[:i]):
                    continue
                rest = hand[:i] + hand[i + 1:]
                for at in b.spots(card):
                    new = moves + ((card, at),)
                    mark = frozenset((_key(c), a) for c, a in new)
                    if mark in seen:
                        continue
                    seen.add(mark)
                    nb = b.place(card, at)
                    rank, nr = goal.rank(nb, len(new), roads if card['kind'] == 'room' else None)
                    groups.setdefault(tuple(map(_key, rest)), []).append((rank, nr, nb, new, rest))
        states = []
        for g in groups.values():
            g.sort(key=lambda s: s[0])
            states += g[:max(8, BEAM // len(groups))]
        pool += states


def solve(board, cards, goal):
    """가장 나은 배치와, 뚜렷이 다른 다음 배치. 길을 먼저 다 놓고 방을 놓는다(방은 길의 발판이 못 되므로 잃는 것이 없다)."""
    rank, roads = goal.rank(board, 0)
    paths, rooms = tuple(c for c in cards if c['kind'] == 'path'), tuple(c for c in cards if c['kind'] == 'room')
    pool = [(rank, roads, board, (), paths)]
    _grow(goal, list(pool), pool)
    pool.sort(key=lambda s: s[0])
    pool = [(r, w, b, m, rooms) for r, w, b, m, _ in pool[:BEAM]]
    _grow(goal, list(pool), pool)
    pool.sort(key=lambda s: s[0])
    best, n = pool[0], len(pool[0][0]) - 2

    track = lambda p: {a for c, a in p[3] if c['kind'] == 'path'}
    # 2안: 남은 길과 쓴 카드 수가 같고 값이 많이 처지지 않으면서, 길을 놓은 칸이 절반 넘게 다른 것
    second = next((p for p in pool if p[0][:n] == best[0][:n] and p[0][-1] == best[0][-1] and p[0][n] <= best[0][n] + 4
                   and len(track(best) - track(p)) > len(track(best)) / 2), None)
    return best, second


def _where(at):
    return f'앞으로 {at[0]}칸, ' + ('가운데' if not at[1] else f"{'오른쪽' if at[1] > 0 else '왼쪽'} {abs(at[1])}")


def _card(card, rule):
    if card['kind'] == 'room':
        return rule.called(card['name'])
    arms = set(card['open'])
    way = {'f+1': '앞', 'f-1': '뒤', 's-1': '왼', 's+1': '오'}
    shape = {4: '네거리', 3: '세갈래'}.get(len(arms)) or ('직선' if arms in ({'f+1', 'f-1'}, {'s+1', 's-1'}) else '꺾임')
    return f'{shape} 길' + ('' if len(arms) == 4 else '(' + ''.join(way[d] for d in DIRS if d in arms) + ')')


def _count(cost):
    return '닿을 수 없음' if cost >= FAR else f'{cost // STEP}칸'


def _why(goal, a, b, card, at):
    """한 수의 까닭: 놓기 전 판 a와 놓은 뒤 판 b의 차이."""
    la, lb, out = a.connected(), b.connected(), []
    for (name, x, _), (_, y, _) in zip(goal.roads(a, la), goal.roads(b, lb)):
        if y // STEP != x // STEP:
            out.append(f'{name}에 닿음' if y == 0 else f'{name}까지 남은 길 {_count(x)} → {_count(y)}')
    out += [f'{b.rule.called(b.special[c])} 열림' for c in sorted(b.opened(lb) - a.opened(la)) if not any(b.special[c] in o or c == CHAMBER and '석실' in o for o in out)]
    ta, tb = a.tiers(), b.tiers()
    called = b.rule.called
    if at in b.rooms:
        kind = b.rooms[at]
        cause = [called(b.rooms[n], tb[n]) for n in b.links[at] if n in b.rooms and any(b.rooms[n] in g for g, _ in b.rule.receive[kind])]
        cause += ['동력'] if b.power.get(at) and b.rule.power[kind] else []
        same = kind == card['name'] and tb[at] == b.rule.first[kind]
        out.append(f'{ROMAN[tb[at]]}등급' + ('' if same else f' {called(kind, tb[at])}') + (f" ({'·'.join(cause)})" if cause and tb[at] > b.rule.first[kind] else ''))
    for c, t in ta.items():
        if b.rooms[c] != a.rooms[c]:
            out.append(f'{called(a.rooms[c], t)}({c[0]},{c[1]}) {ROMAN[t]} → {called(b.rooms[c], tb[c])} {ROMAN[tb[c]]}')
        elif tb[c] != t:
            out.append(f'{called(a.rooms[c], t)}({c[0]},{c[1]}) {ROMAN[t]} → {called(b.rooms[c], tb[c])} {ROMAN[tb[c]]}')
    if card['kind'] == 'path' and not out:
        out.append('목표에는 보탬이 없는 남는 길')
    return ', '.join(out)


def _left(goal, b):
    return ', '.join(f'{name}까지 남은 길 {_count(cost)}' if cost else f'{name}에 닿음' for name, cost, _ in goal.roads(b, b.connected()))


def _medallions(goal, b, medals, cards, start):
    out = []
    need, have = goal.roads(start, start.connected())[0][1], sum(c['kind'] == 'path' for c in cards)
    boosted = set(b.boosted)
    for m in sorted(medals, key=lambda m: m['key'] != 'BonusRoom'):          # 방을 다 놓은 뒤에 올릴 방을 고른다
        name = m['key']
        if name == 'BonusRoom':
            card = {'kind': 'room', 'name': m['room']}
            now, roads = goal.rank(b, 0)
            tries = sorted(((*goal.rank(b.place(card, at), 0, roads), at) for at in b.spots(card)), key=lambda t: t[0]) if m['room'] in b.rule.receive else []
            if tries and tries[0][0] <= now and b.rule.worth.get(m['room'], 0) >= 0:
                at = tries[0][2]
                nb = b.place(card, at)
                out.append(f"방 추가 {b.rule.called(m['room'])} → {_where(at)} → {_why(goal, b, nb, card, at)}")
                b = nb
            else:
                out.append(f"방 추가 {b.rule.called(m['room'])} → 아껴 둠" + ('' if tries else ' (놓을 자리 없음)') + (' (값이 음수인 방)' if b.rule.worth.get(m['room'], 0) < 0 else ''))
        elif name == 'LevelUpRoom':
            live, t = b.connected(), b.tiers()
            base, best = b.value(live), None
            for at in live & set(b.rooms):
                if t[at] < 3 and at not in boosted and b.rooms[at] != '봉인된 금고실':
                    nb = b.raised(at, t[at])
                    gain = nb.value(live) - base
                    if best is None or (gain, at) > best[:2]:
                        best = (gain, at, nb)
            if best and best[0] > 0:
                at = best[1]
                out.append(f'방 등급 올림 → {b.rule.called(b.rooms[at], t[at])}, {_where(at)} → {ROMAN[t[at]]} → {b.rule.called(b.rooms[at], t[at] + 1)} {ROMAN[t[at] + 1]}')
                b = best[2]
                boosted.add(at)
            else:
                out.append('방 등급 올림 → 아껴 둠 (올릴 만한 방 없음)')
        elif name == 'PreventDeletionOfRoom':
            live = b.connected()
            way = goal.roads(b, live)[-1][2]             # 석실까지 새로 깔 칸. 그 길이 갈라져 나오는 이미 놓인 칸이 끝쪽이다
            tips = {n for c in way for _, n in NEAR[c] if n in live and n in b.paths and n != ENTRY} or ({DOOR} & live)
            end = min(tips, key=lambda c: abs(c[0] - DOOR[0]) + abs(c[1] - DOOR[1]), default=None)
            out.append('무너짐 1회 방지 → ' + (f'석실로 가는 길의 끝쪽 칸, {_where(end)}' if end else '쓸 자리 없음'))
        elif name == 'RerollRemainingRewardRoom':
            out.append('방 카드 바꿈 → ' + (f'카드를 놓기 전에 먼저 쓰기 (길 카드 {have}장, 남은 길 {_count(need)})' if have * STEP < need else '아껴 둠 (길 카드가 모자라지 않음)'))
        else:
            out.append((b.rule.medallions[name] if name else f"모름({m['guess']}?)") + ' → 제안 규칙 없음')
    return out


def _draw(shot, marks):
    im = Image.open(shot).convert('RGB')
    k = im.width / 1920
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', round(24 * k))
    d = ImageDraw.Draw(im)
    for text, (f, s), kind in marks:
        x, y = (700 + 52 * (f + s)) * k, (742 - 44.5 * (f - s)) * k
        color = (255, 210, 60) if kind == 'path' else (90, 220, 255)
        d.polygon([(x - 44 * k, y), (x, y - 38 * k), (x + 44 * k, y), (x, y + 38 * k)], outline=color, width=max(2, round(3 * k)))
        d.ellipse([x - 18 * k, y - 18 * k, x + 18 * k, y + 18 * k], fill=(0, 0, 0), outline=color, width=max(2, round(2 * k)))
        d.text((x, y), text, font=font, fill=color, anchor='mm')
    out = base.var('content', 'temple', 'plan.png')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    im.save(out)
    return out


def parse_cards(text, rule):
    """'네거리,꺾임:f-1+s+1,대장간' -> 카드 목록."""
    out = []
    for word in filter(None, (w.strip() for w in text.split(','))):
        shape, _, arms = word.partition(':')
        if word == '네거리':
            out.append({'kind': 'path', 'open': list(DIRS)})
        elif arms and re.fullmatch(r'[fs][+-]1(\+[fs][+-]1)*', arms):
            out.append({'kind': 'path', 'open': re.findall(r'[fs][+-]1', arms)})
        elif word in rule.kinds:
            out.append({'kind': 'room', 'name': rule.kinds[word]})
        else:
            raise ToolError('bad_input', f"모르는 카드 '{word}'. 길은 네거리 또는 꺾임:f-1+s+1 꼴, 방은 {', '.join(map(rule.called, rule.receive))}")
    return out


def _plan(goal, board, moves):
    out = []
    for card, at in moves:
        after = board.place(card, at)
        out.append((_card(card, board.rule), f'f{at[0]}s{at[1]}', _why(goal, board, after, card, at)))
        board = after
    return tuple(out)


def temple(path: str, goal: Literal['atziri', 'architect'] | None, cards: str | None) -> TemplePlan:
    if not os.path.isfile(path):
        raise ToolError('bad_input', f'그림이 없다: {path}')
    rule = Rule(gamedata.temple(), setting.get('내빌드').content)
    seen = scan(path, rule.pictures, rule.medallions)
    board, notes = Board(seen['cells'], rule), []
    aim = Goal(goal or ('atziri' if board.find('왕실 전실') else 'architect'), board)
    blind = [c for c, n in board.special.items() if n == '모름']
    if blind:
        notes.append('못 읽은 칸은 막힌 것으로 보았다: ' + ' '.join(f'f{f}s{s}' for f, s in blind))
    use = []
    for c in parse_cards(cards, rule) if cards else seen['cards']:
        if c['kind'] == 'path' or c.get('name') in rule.receive:
            use.append(c)
        elif c.get('name') == '희생실':
            notes.append(f"희생실은 놓인 방 하나를 없애고 {rule.called('희생의 방')}의 등급을 올리는 카드다. 없앨 방은 추천하지 않는다")
        else:
            notes.append(f"{rule.called(c['name']) if c.get('name') else '못 읽은'} 카드는 추천에서 뺐다" + (' (제한된 방은 게임이 초록으로 보이는 칸에만 놓인다)' if c.get('name') else '. --cards로 고쳐 넣으면 된다'))
    if not use:
        roads = aim.roads(board, board.connected())
        notes += [f'{name}까지 남은 길 {_count(cost)}: ' + ' '.join(f'f{f}s{s}' for f, s in way) if cost else f'{name}에 닿음' for name, cost, way in roads]
        way = roads[0][2] or roads[-1][2]
        return TemplePlan(goal=aim.name, moves=(), second=(), medallions=(), picture=_draw(path, [(str(i), c, 'path') for i, c in enumerate(way, 1)]), notes=tuple(notes))
    best, second = solve(board, use, aim)
    for title, plan in (('1안', best), ('2안', second)):
        if plan:
            left = list(use)
            for c, _ in plan[3]:
                left.remove(c)
            notes.append(f'{title}: {_left(aim, plan[2])}, 방 값 {-plan[0][-2] - board.value(board.connected()):+g}' + (', 안 놓음: ' + ', '.join(_card(c, rule) for c in left) if left else ''))
    return TemplePlan(goal=aim.name, moves=_plan(aim, board, best[3]), second=_plan(aim, board, second[3]) if second else (),
                      medallions=tuple(_medallions(aim, best[2], seen['medallions'], use, board)), picture=_draw(path, [(str(i), at, c['kind']) for i, (c, at) in enumerate(best[3], 1)]), notes=tuple(notes))
