"""바알 사원과 대탐험의 규칙과 견본 그림. 방과 메달리온은 받은 표, 화면에서 잰 것은 hand의 것이다."""
import os

from app.contracts import ExpeditionRules, TempleRoom, TempleRules

from . import store, web


def temple() -> TempleRules:
    d, hand, page = store.load('temple.json'), store.hand('temple.json'), web.address('Atziris Temple', 'kr')
    rooms = tuple(TempleRoom(r['ko'], {int(k): v for k, v in r['names'].items()}, r['kind'], store.path('temple/' + r['icon']), r['first_tier'], tuple((tuple(g), n) for g, n in r['raised_by']), r['becomes'], r['power']) for r in d['rows'])
    return TempleRules(1, rooms, tuple(hand['power_reach']), hand['follows'], {k: tuple(v) for k, v in hand['apart'].items()}, tuple(hand['single']), d['medallions'], {'rooms': page, 'medallions': page, **hand['sources']})


def expedition() -> ExpeditionRules:
    d = store.hand('expedition.json')
    icons = {k: os.path.join(store.HAND, f'expedition-{k}.png') for k in d['icons']}
    return ExpeditionRules(1, icons, d['margin'], d['explosives'], d['radius'], d['reach'], d['radius_scale'], d['reach_scale'], {**d['sources'], 'names': web.address('Expedition')})
