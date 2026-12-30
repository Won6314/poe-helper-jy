"""setting의 함수. 세팅 하나가 setting-<이름>.json 하나다."""
import dataclasses, hashlib, json, os, re
from typing import Any

from app import base, gamedata
from app.base import ToolError, dto
from app.contracts import BuildSheet, MeasureRules, MeasureSetup, ResultRule, Scene, ScoreRule, ToolStatus, TreeRule, UserSetting
from app.setting import path as at
from app.setting.rules import verify

HERE = os.path.dirname(os.path.abspath(__file__))
MINE = '내빌드'
ELE = {'fire': '화염', 'cold': '냉기', 'lightning': '번개', 'chaos': '카오스'}
HITS = {'normal': 'PoB 보통 몹', 'boss': 'PoB 보스', 'pinnacle': 'PoB 최상위 보스'}


def _dir():
    d = base.settings()
    if os.environ.get('POE_SETTINGS'):
        return d
    return d if os.path.exists(os.path.join(d, f'setting-{MINE}.json')) else HERE       # 바꾸는 날 파일을 옮기면 이 줄은 return d


def _file(name):
    if not re.fullmatch(r'[^\s./\\][^/\\]*', name):
        raise ToolError('bad_input', f'세팅의 이름으로 쓸 수 없습니다: {name!r}')
    return os.path.join(_dir(), f'setting-{name}.json')


def names() -> list[str]:
    return sorted(m[1] for f in os.listdir(_dir()) if (m := re.fullmatch(r'setting-(.+)\.json', f)))


def get(name: str = MINE, put: dict | None = None) -> UserSetting:
    """put은 {자리: 값}. 이번만 얹어서 주고 저장하지 않는다"""
    f = _file(name)
    if not os.path.exists(f):
        raise ToolError('not_set', f'유저세팅이 없습니다: {name}. 있는 것: {", ".join(names()) or "없음"}',
                        f'{base.home(base.host.SETUP)}를 돌리면 빈 세팅이 생긴다' if name == MINE else f'poe setting draft {name} "<스킬@세트>"')
    with open(f, encoding='utf-8') as h:
        d = dto.load(dict[str, Any], h.read())
    d.pop('purpose', None)      # 없앤 칸(12-29). 옛 파일에 남아 있으면 버리고, 다음에 저장할 때 빠진다
    s = dto.build(UserSetting, d)
    for where, value in (put or {}).items():
        s = _change(s, where, value)
    if put:
        verify(s)
    return s


def _change(s, where, value):
    if where in ('v', 'name'):
        raise ToolError('bad_input', f'{where}은 바꿀 수 없습니다. 다른 이름으로는 poe setting copy')
    d = at.change(UserSetting, dto.plain(s), where.split('.'), value)
    s = dto.build(UserSetting, d)
    if where.split('.')[0] == 'goals':          # 목표의 글은 gamedata가 풀 수 있어야 한다
        for g in s.goals.values():
            if where == 'goals' or where.split('.')[1] == g.name:
                for x in (*([g.implicit] if g.implicit else []), *(t for t in (*g.prefix, *g.suffix) if t != '*')):      # '*'은 아무 줄
                    gamedata.needs(x, g.bases)
    return s


def _plain(x):
    """30과 30.0이 같은 글이 되게"""
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_plain(v) for v in x]
    return int(x) if isinstance(x, float) and x.is_integer() else x


def _key(enemies, rules):
    what = [dto.plain(x) for x in (*enemies, rules)]
    for e in what[:2]:
        del e['sources']
    return hashlib.sha1(json.dumps(_plain(what), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]


def _enemy_text(e, pick):
    res = ', '.join(f'{ELE[k]} {e.res[k]:g}' for k in ELE if e.res.get(k)) or '저항 0'
    more = [f'{ko} {v:+g}%' for ko, v in (('기절 한계', pick.stun_inc), ('피해', pick.damage_inc)) if v]
    return f'{e.name} {e.level}({", ".join([res, *more])})'


def _setup(s):
    boss, mob = gamedata.at_level('boss', s.boss), gamedata.at_level('mob', s.mob)
    rage = s.rules.always.get('multiplierRage')
    label = [_enemy_text(boss, s.boss), f'피해는 {HITS[boss.hits_as]} 기본값', _enemy_text(mob, s.mob)]
    label += [f'잡몹 피해는 {HITS[mob.hits_as]} 기본값'] if mob.hits_as != 'normal' else []
    label += [f'격노 {rage}'] if rage else []
    return MeasureSetup(setting=s.name, key=_key((boss, mob), s.rules), label=' · '.join(label + [f'저항 {s.rules.res_penalty}']), enemies=(boss, mob), rules=s.rules)


def resolve(name: str = MINE, put: dict | None = None) -> MeasureSetup:
    return _setup(get(name, put))


def _save(s):
    """잠근 채로 부른다. 풀리지 않는 것은 저장하지 않는다. 앞 판은 .prev로 하나 남긴다"""
    verify(s)
    _setup(s)
    if s.tree.put:      # 트리를 찾을 때 얹을 조건도 지금 풀려야 한다
        once = s
        for where, value in s.tree.put.items():
            once = _change(once, where, value)
        verify(once)
        _setup(once)
    f = _file(s.name)
    if os.path.exists(f):
        with open(f, encoding='utf-8') as h:
            base.write(f + '.prev', h.read())
    base.write(f, dto.dump(s, 1) + '\n')
    return s


def put(name: str, path: str, value) -> UserSetting:
    with base.locked(_file(name)):
        return _save(_change(get(name), path, value))


def copy(name: str, new: str) -> UserSetting:
    try:
        s = get(name)
    except ToolError as e:
        raise ToolError('not_found', e.say) if e.code == 'not_set' else e
    with base.locked(_file(new)):
        if os.path.exists(_file(new)):
            raise ToolError('bad_input', f'이미 있는 이름입니다: {new}')
        return _save(dataclasses.replace(s, name=new))


# ── 남의 빌드의 첫 세팅 ──
LIFE = (('ehp', 'TotalEHP', '버티는 양(EHP)'), ('physMax', 'PhysicalMaximumHitTaken', '한 방 한계 물리'), ('fireMax', 'FireMaximumHitTaken', '한 방 한계 화염'), ('coldMax', 'ColdMaximumHitTaken', '한 방 한계 냉기'),
        ('lightningMax', 'LightningMaximumHitTaken', '한 방 한계 번개'), ('chaosMax', 'ChaosMaximumHitTaken', '한 방 한계 카오스'), ('life', 'Life', '생명력'), ('es', 'EnergyShield', '에너지 보호막'),
        ('armour', 'Armour', '방어도'), ('evasion', 'Evasion', '회피'))
SHEET = (*((f'res.{k}', f'{k.title()}Resist', f'{ko} 저항') for k, ko in ELE.items()),
         *((f'{k.lower()}.{a}', p + k, ko + b) for k, ko in (('Str', '힘'), ('Dex', '민첩'), ('Int', '지능')) for a, p, b in (('have', '', ''), ('need', 'Req', ' 요구'))),
         ('spirit.free', 'SpiritUnreserved or Spirit or 0', '남은 정신력'))
ASSUME = ('강력 기절, 포위, 방어구 파괴는 없음', '늘 켜 두는 버프와 오라만 들어감. 충전, 격노, 함성, 최근에 했을 때 붙는 효과는 꺼짐', '호신부와 플라스크 효과는 뺌',
          '피해는 명중률을 넣은 한 타의 평균. 한 번 쓸 때 여러 번 때리는 스킬은 그 수를 곱하지 않음')


def _skills(words, sheet):
    """"스킬@세트.파트" -> (SkillInfo, 세트, 파트). 세트와 파트는 안 적으면 처음 것"""
    if not words:
        raise ToolError('bad_input', '잴 스킬이 없습니다. 이 빌드의 스킬: ' + ', '.join(x.name for x in sheet.skills))
    for w in dict.fromkeys(words):
        m = re.fullmatch(r'(.+?)(?:@(\d)(?:\.(\d+))?)?', w.strip())
        k = next((x for x in sheet.skills if m and x.name.lower() == m[1].strip().lower()), None)
        if not k:
            raise ToolError('bad_input', f'그런 스킬이 없습니다: {w}. 이 빌드의 스킬: ' + ', '.join(x.name for x in sheet.skills))
        sets = [i for i, on in enumerate(k.weapon_sets, 1) if on]
        set_, part = int(m[2] or (sets or [1])[0]), int(m[3] or 1)
        if set_ not in sets or not 1 <= part <= max(1, len(k.parts)):
            raise ToolError('bad_input', f'{k.name}: 쓸 수 있는 무기 세트 {sets}, 파트 1~{max(1, len(k.parts))}')
        yield k, set_, part


def draft(name: str, skills: list[str], sheet: BuildSheet) -> UserSetting:
    if name == MINE:
        raise ToolError('bad_input', f'{MINE}은 초안으로 덮지 않습니다')
    mine, scenes, results = get(MINE), [], []
    for i, (k, set_, part) in enumerate(_skills(skills, sheet), 1):
        label = f'{k.name}' + (f' {k.parts[part - 1]}' if len(k.parts) > 1 else '') + f' 세트{set_}'
        scenes.append(Scene(name=f's{i}', about=label, against='boss', weapon_set=set_, skill=k.name, part={k.id: part} if len(k.parts) > 1 else {}, groups=(), toggles=(), lines=(), trigger=None, no_crit=False))
        for key, out, ko in (('hit', 'AverageDamage', '한 타 피해'), ('speed', 'Speed', '초당 횟수'), ('dps', 'TotalDPS', '초당 피해')):
            results.append(ResultRule(f'{key}{i}', f's{i}', ('Minion.' if k.kind == 'minion' else '') + out, f'{label} {ko}', False))
    rows = tuple(x.key for x in results) + tuple(k for k, _, _ in LIFE)
    results += [ResultRule(k, 's1', v, ko, False) for k, v, ko in (*LIFE, *SHEET)]
    rules = MeasureRules(always={'misc_buffMode': 'EFFECTIVE', 'DisableEHPGainOnBlock': True}, groups={}, off_slots=('Flask', 'Charm'), toggles={}, res_penalty=mine.rules.res_penalty,
                         scenes=tuple(scenes), results=tuple(results), lines=(), swaps=(), fixes=(), assume=ASSUME)
    s = dataclasses.replace(mine, name=name, rules=rules, goals={},
                            score=ScoreRule(rows=rows, wear=(), wear_min_pct=mine.score.wear_min_pct, keep_res=mine.score.keep_res, belt_charms=0, carry=mine.score.carry),
                            tree=TreeRule(raise_keys=(), floor={}, floor_abs={}, enough={}, weight={}, put={}, keep={}, ban=(), new_jewel='', passive_points=mine.tree.passive_points, set_points=mine.tree.set_points))
    with base.locked(_file(name)):
        return _save(s)


def health() -> ToolStatus:
    try:
        verify(get())
        return ToolStatus('setting', True, f'세팅 {len(names())}개 · {resolve().label}', None)
    except ToolError as e:
        return ToolStatus('setting', False, e.say, e.fix or 'poe setting show')
