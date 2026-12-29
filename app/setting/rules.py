"""세팅이 앞뒤가 맞는지. 적의 종류와 수치는 boss와 mob에서만 정한다(설계 5.3)."""
import collections, re

from app.base import ToolError
from app.contracts import SLOT_KO

# PoB의 enemy… 설정은 모두 적의 종류나 수치다. 아래 것만 적의 상태나 거리라서 된다
STATE = ('enemyDistance', 'enemyCondition', 'enemyInRFOrScorchingRay', 'enemyCriticalWeaknessStacks', 'enemyMultiplierEnemyPresenceSeconds')
ELSEWHERE = {'resistancePenalty': 'rules.res_penalty', 'customMods': 'rules.lines'}
WHO = re.compile(r'\b(enem(y|ies)|monsters?)\b', re.I)
NUMBER = re.compile(r"\b(have|has|deals?|lose)\b.*\b(resistances?|armour|life|damage|curses?|exposure|level)\b|\benem(y|ies)('s)? (level|armour|life|\w+ resistances?)\b", re.I)
BROKEN = re.compile(r'\b(fully )?broken armour\b', re.I)
TREE = ('ps', 'bossEHP', 'physMax', 'eleMax', 'stampede', 'slam', 'slamCry', 'slamAfter', 'slamCryAfter', 'hammer', 'mobEHP', 'stun', 'rareAnchor', 'parts.blastBroken.hit')     # 노드 표에 짝이 있는 값(설계 5.4)
TARGET = '적은 poe setting target으로만 정합니다'


def _bad(say):
    raise ToolError('bad_input', say)


def _known(names, have, what):
    if lost := [n for n in names if n not in have]:
        _bad(f'{what}: 모르는 이름 {", ".join(lost)}. 쓸 수 있는 것: {", ".join(have)}')


def _once(names, what):
    if twice := [n for n, c in collections.Counter(names).items() if c > 1]:
        _bad(f'{what}이 둘입니다: {", ".join(twice)}')


def _target(who, t):
    if not 1 <= t.level <= 100:
        _bad(f'{who}.level은 1~100입니다: {t.level}')
    if t.damage_inc <= -100 or t.stun_inc <= -100:
        _bad(f'{who}: 피해와 기절 한계는 -100%보다 커야 합니다')


def _enemy(r):
    for where, d in [('rules.always', r.always), *((f'rules.groups.{n}', g) for n, g in r.groups.items())]:
        for k in d:
            if k in ELSEWHERE:
                _bad(f'{where}.{k}: 여기가 아니라 {ELSEWHERE[k]}에 적습니다')
            if k.startswith('enemy') and not k.startswith(STATE):
                _bad(f'{where}.{k}: 적의 종류나 수치입니다. {TARGET}')
    lines = [('rules.lines', x) for x in r.lines] + [(f'rules.scenes.{s.name}.lines', x.line) for s in r.scenes for x in s.lines] + [('rules.swaps', x) for s in r.swaps for x in s.put]
    for where, x in lines:
        if WHO.search(x) and NUMBER.search(BROKEN.sub('', x)):
            _bad(f'{where}: "{x}"는 적의 수치를 바꿉니다. {TARGET}')
    for x in r.results:
        if 'enemy' in x.value.lower():
            _bad(f'rules.results.{x.key}: 식에 적의 값을 넣을 수 없습니다. {TARGET}')


def _measure(r):
    scenes = [s.name for s in r.scenes]
    _once(scenes, '장면의 이름')
    for s in r.scenes:
        _known(s.groups, r.groups, f'rules.scenes.{s.name}.groups')
        _known(s.toggles, r.toggles, f'rules.scenes.{s.name}.toggles')
    for s in r.swaps:
        _known(s.scenes or (), scenes, 'rules.swaps.scenes')
    _once([x.key for x in r.results], '값의 key')
    _once([x.label for x in r.results], '값의 label')
    _known([x.scene for x in r.results], scenes, 'rules.results.scene')


def verify(s):
    """맞지 않으면 bad_input"""
    _target('boss', s.boss)
    _target('mob', s.mob)
    _enemy(s.rules)
    _measure(s.rules)
    keys = [x.key for x in s.rules.results if not x.only_detail]
    _known(s.score.rows, keys, 'score.rows(늘 재는 값만)')
    _known(s.score.wear, keys, 'score.wear(늘 재는 값만)')
    pairs = [k for k in TREE if k in keys]
    for f in ('raise_keys', 'floor', 'floor_abs'):
        _known(getattr(s.tree, f), pairs, f'tree.{f}')
    _known(s.tree.enough, s.tree.raise_keys, 'tree.enough(올릴 값만)')
    if low := [k for k, v in s.tree.enough.items() if v <= 0]:
        _bad(f'tree.enough: 충분한 선은 0보다 커야 합니다: {", ".join(low)}')
    _known(s.tree.weight, s.tree.raise_keys, 'tree.weight(올릴 값만)')
    if low := [k for k, v in s.tree.weight.items() if v <= 0]:
        _bad(f'tree.weight: 비중은 0보다 커야 합니다: {", ".join(low)}')
    if own := [k for k in s.tree.put if k.split('.')[0] == 'tree']:
        _bad(f'tree.put: 트리의 기준은 여기서 못 바꿉니다: {", ".join(own)}')
    if both := set(s.tree.keep) & set(s.tree.ban):
        _bad(f'tree: 빼지 않을 노드이면서 안 찍을 노드입니다: {sorted(both)}')
    for n, g in s.goals.items():
        if n != g.name:
            _bad(f'goals.{n}: 안의 이름이 다릅니다({g.name})')
        _known([g.slot], SLOT_KO, f'goals.{n}.slot')
        if not g.bases:
            _bad(f'goals.{n}.bases가 비었습니다')
    p = s.pickup
    _known([p.stage, *p.area_from], p.off, 'pickup의 단계')
    have = [x for t in p.tiers for x in ([t.tier, f'{t.tier}-low'] if t.high_only else [t.tier])]
    for stage, off in p.off.items():
        _known(off, list(dict.fromkeys(have)), f'pickup.off.{stage}')
