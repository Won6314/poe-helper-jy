"""보스의 수치와, 고른 타겟을 엔진이 받는 적으로 풀기."""
from typing import Literal

from app.base import ToolError
from app.contracts import BossSpec, EnemySpec, TargetPick

from . import naming, store

ELEMENTS = ('fire', 'cold', 'lightning', 'chaos')
# PoB의 최상위 보스 기본값: 기절 한계 MORE 838%(ConfigOptions.lua의 Pinnacle). 방어도와 체력은 PoB가 스스로 정한다
POB = {'PoB 최상위 보스': 9.38}
CURSE = 30          # 희귀 등급에게 저주가 30% 덜 듣는다


def _rows():
    return store.load('boss.json').get('rows', {})


def boss(name: str) -> BossSpec:
    rows = _rows()
    r = next((r for r in rows.values() if naming.flat(name) in (naming.flat(r['ko']), naming.flat(r['en']))), None)
    if r is None:
        near = naming.near(name, [x for r in rows.values() for x in (r['ko'], r['en'])])
        raise ToolError('not_found', f'모르는 보스: {name}' + (f". 비슷한 것: {', '.join(near)}" if near else ''), 'poe data boss "<poe2db의 영어 이름>"으로 새로 받는다')
    return BossSpec(**r)


def level_table(what, level):
    """PoB의 레벨마다의 몬스터 값(life, armour)"""
    t = store.load('levels.json').get(what)
    if not t:
        raise ToolError('not_set', '몬스터 레벨표가 없다', 'poe data refresh 보스')
    if not 1 <= level <= len(t):
        raise ToolError('bad_input', f'레벨은 1~{len(t)}이다: {level}')
    return t[level - 1]


def at_level(who: Literal['boss', 'mob'], pick: TargetPick) -> EnemySpec:
    known = who == 'boss' and pick.name not in POB
    b = boss(pick.name) if known else None
    res = {e: (b.res.get(e, 0) if b else 0) for e in ELEMENTS}
    src = {'res': b.source['res'] if b else '정한 값이 없으면 0', 'damage': f"PoB {dict(normal='보통 몹', boss='보스', pinnacle='최상위 보스')[pick.hits_as]} 기본값"}
    res.update(pick.res)
    if pick.res:
        src['res'] = '유저세팅' if len(pick.res) == 4 else src['res'] + ', 유저세팅(' + ', '.join(pick.res) + ')'
    if pick.res_add:
        res.update({e: res[e] + pick.res_add for e in ELEMENTS[:3]})
        src['res'] += f' +{pick.res_add:g}(지도)'
    armour = life = None
    stun = b.stun if b else POB[pick.name] if who == 'boss' else 1.0
    src['stun'] = b.source['stun'] if b else 'PoB ConfigOptions 최상위 보스' if who == 'boss' else '보통 몹'
    if b:
        by = lambda k, v: v * level_table(k, pick.level) / level_table(k, b.page_level)
        armour, life = round(by('armour', b.armour)), round(by('life', b.life))
        move = '' if pick.level == b.page_level else f' {b.page_level}레벨 × PoB 레벨표'
        src.update(armour=b.source['armour'] + move, life=b.source['life'] + move)
    else:
        src['armour'] = 'PoB의 레벨표'
    if pick.stun_inc:
        src['stun'] += f' +{pick.stun_inc:g}%(지도)'
    if pick.damage_inc:
        src['damage'] += f' +{pick.damage_inc:g}%(지도)'
    src['curse_less'] = '유저세팅' if pick.curse_less is not None else "게임 데이터 1.0.0.5.3 keywords.json 'Curses'(저주만. 노출은 출처를 모름)"
    return EnemySpec(who=who, name=pick.name, level=pick.level, res=res, armour=armour, stun=stun * (1 + pick.stun_inc / 100), hits_as=pick.hits_as, damage=1 + pick.damage_inc / 100,
                     curse_less=CURSE if pick.curse_less is None else pick.curse_less, life=life, sources=src)
