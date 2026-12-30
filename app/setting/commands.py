"""poe setting …"""
import json

from app import gamedata, setting
from app.base import ToolError, dto, stdin
from app.base.cmd import Cmd
from app.contracts import SLOT_KO, GearGoal, UserSetting
from app.setting import path as at
from app.setting.core import ELE, MINE


def _name(p):
    p.add_argument('--setting', default=MINE, help=f'유저세팅의 이름(안 적으면 {MINE})')


def _show_args(p):
    p.add_argument('path', nargs='?', help='볼 자리: goals, goals.장갑, boss, rules.always, tree …')
    _name(p)


def _show(a):
    s = setting.get(a.setting)
    return at.find(UserSetting, dto.plain(s), s, a.path.split('.')) if a.path else s


def _goal(g):
    out = [f'{g.name}({SLOT_KO[g.slot]}) · 완성품 {g.worth_div:g} div · {", ".join(g.bases)} · 아이템 레벨 {", ".join(map(str, g.ilvls))}']
    out += [f'  고정: {g.implicit}'] if g.implicit else []
    out += ['  접두: ' + ' / '.join(g.prefix), '  접미: ' + ' / '.join(g.suffix)]
    return '\n'.join(out + [f'  {ko}: {", ".join(v)}' for ko, v in (('켠 재료', g.allow), ('끈 재료', g.ban)) if v])


def _show_text(x):
    goals = list(x.values()) if isinstance(x, dict) else [x]
    if goals and all(isinstance(g, GearGoal) for g in goals):
        return '\n'.join(map(_goal, goals))
    if not isinstance(x, UserSetting):
        d = x if isinstance(x, (str, int, float, bool, type(None))) else dto.plain(x)
        return d if isinstance(d, str) else json.dumps(d, ensure_ascii=False, indent=1)
    ko = {r.key: r.label for r in x.rules.results}
    t = x.tree
    return '\n'.join([f'유저세팅 {x.name}', setting.resolve(x.name).label,
                      '끼울지: ' + (f'{" + ".join(ko[k] for k in x.score.wear)} 합이 {x.score.wear_min_pct:g}% 이상' if x.score.wear else '말하지 않음') + f' · 룬과 품질 {"옮김" if x.score.carry == "fit" else "그대로"}',
                      f'트리: 올릴 것 {", ".join(ko[k] for k in t.raise_keys) or "없음"} · 하한 ' + (', '.join([f'{ko[k]} 출발의 {v:g}배' for k, v in t.floor.items()] + [f'{ko[k]} {v:,.0f}' for k, v in t.floor_abs.items()]) or '없음')
                      + (' · 충분한 선 ' + ', '.join(f'{ko[k]} {v:,.0f}' for k, v in t.enough.items()) if t.enough else '') + (' · 비중 ' + ', '.join(f'{ko[k]} {v:g}' for k, v in t.weight.items()) if t.weight else '') + (' · 찾을 때만 ' + ', '.join(f'{k}={v}' for k, v in t.put.items()) if t.put else ''),
                      *map(_goal, x.goals.values()), f'줍기: 단계 {x.pickup.stage} · {x.pickup.strictness} · 팔기 {x.sell_min_ex:g} ex 이상',
                      '자세히: poe setting show <자리>. 자리: ' + ', '.join(UserSetting.__dataclass_fields__)])


def _target_args(p):
    p.add_argument('name', nargs='?', help='보스 이름("재의 중재자")이나, --mob이면 "지도 15등급". 안 적으면 지금 타겟을 고친다')
    p.add_argument('--mob', action='store_true', help='보스가 아니라 잡몹 타겟')
    p.add_argument('--level', type=int)
    p.add_argument('--res', action='append', help='0(네 원소 모두), 화염=0(그 원소만), 자료(덮은 것을 지움)')
    p.add_argument('--res-add', type=float, help='지도 모드: 원소 저항 +%%')
    p.add_argument('--stun', type=float, help='지도 모드: 기절 한계 +%%')
    p.add_argument('--damage', type=float, help='지도 모드: 몬스터 피해 +%%')
    p.add_argument('--hits', choices=('normal', 'boss', 'pinnacle'), help='적이 주는 피해의 등급(PoB 기본값)')
    p.add_argument('--curse-less', type=float, help='희귀 적에게 저주와 노출이 덜 듣는 정도 %%')
    _name(p)


def _res(now, words):
    en = {ko: k for k, ko in ELE.items()} | {k: k for k in ELE}
    for w in words:
        k, _, v = w.rpartition('=')
        try:
            if w == '자료':
                now = {}
            elif k:
                now = {**now, en[k.strip()]: float(v)}
            else:
                now = dict.fromkeys(ELE, float(v))
        except (KeyError, ValueError):
            raise ToolError('bad_input', f'--res {w}: 0, 화염=0, 자료처럼 적습니다. 원소: {", ".join(ELE.values())}')
    return now


def _target(a):
    who = 'mob' if a.mob else 'boss'
    now = getattr(setting.get(a.setting), who)
    new = {k: getattr(now, k) for k in now.__dataclass_fields__}
    if a.name and a.name != now.name:           # 다른 적이면 앞의 적에게 정한 것은 잇지 않는다
        new = {'name': a.name, 'level': now.level, 'res': {}, 'res_add': 0, 'stun_inc': 0, 'damage_inc': 0, 'hits_as': 'normal' if a.mob else 'pinnacle', 'curse_less': None}
        if not a.mob and a.level is None:
            new['level'] = gamedata.boss(a.name).page_level
    given = {'level': a.level, 'res_add': a.res_add, 'stun_inc': a.stun, 'damage_inc': a.damage, 'hits_as': a.hits, 'curse_less': a.curse_less}
    new |= {k: v for k, v in given.items() if v is not None} | {'res': _res(new['res'], a.res or [])}
    if new != {k: getattr(now, k) for k in new}:
        setting.put(a.setting, who, new)
    return setting.resolve(a.setting)


def _target_text(s):
    return '\n'.join([s.label] + [f'{e.name} {e.level}: ' + ' · '.join(f'{k} {v}' for k, v in e.sources.items()) for e in s.enemies])


def _put_args(p):
    p.add_argument('path', help='자리: score.wear_min_pct, goals.장갑.worth_div, rules.always.multiplierRage …')
    p.add_argument('value', help='값. 목록은 쉼표로, 복잡한 것은 JSON으로. -면 표준 입력에서 읽는다(PowerShell은 인자의 쌍따옴표를 지운다). 사전의 한 줄은 null로 지운다')
    _name(p)


def _copy_args(p):
    p.add_argument('name')
    p.add_argument('new')


COMMANDS = {
    'setting show': Cmd(_show_args, _show, _show_text),
    'setting target': Cmd(_target_args, _target, _target_text),
    'setting put': Cmd(_put_args, lambda a: setting.put(a.setting, a.path, stdin().strip() if a.value == '-' else a.value), lambda s: '저장했습니다. ' + setting.resolve(s.name).label),
    'setting copy': Cmd(_copy_args, lambda a: setting.copy(a.name, a.new), lambda s: f'만들었습니다: {s.name}'),
}
