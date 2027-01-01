"""PoB에 비어 있어 손으로 적은 제작 자료: 합금이 붙이는 옵션, 에센스의 빈 부위. 데이터는 app/gamedata/hand/extra.json에 있다."""
from . import store


def _load():
    d = store.hand('extra.json')
    c = d['classes']
    melee1, melee2, caster, shield = c['melee1'], c['melee2'], c['caster'], c['shield']
    martial = melee1 + melee2 + c['ranged_extra']
    armour = c['armour_base'] + shield + ['Focus']
    abyss = martial[:-1] + caster + armour + c['jewellery_extra']
    groups = {
        '@martial': martial, '@caster': caster, '@shield': shield,
        '@shield_focus': shield + ['Focus'], '@weapon_all': martial + caster, '@armour': armour,
    }
    mod_lists = {
        'defence_mods': d['defence_mods'],
        'attr_mods': d['attr_mods'],
        'attr_percent': ['EssencePercent' + a for a in d['attr_mods']],
    }
    outcomes = {k: (mod_lists[v[0]], v[1], v[2]) for k, v in d['outcomes'].items()}
    alloys = {}
    for k, (name, pairs) in d['alloys'].items():
        m = {}
        for target, mod_id in pairs:
            if isinstance(target, list):
                for cls in target:
                    m[cls] = mod_id
            elif target in groups:
                for cls in groups[target]:
                    m[cls] = mod_id
            else:
                m[target] = mod_id
        alloys[k] = (name, m)
    return abyss, d['no_row'], outcomes, alloys


ABYSS, NO_ROW, OUTCOMES, ALLOYS = _load()


def fix_essences(ess, mods):
    """ess {닌자 이름: {name, tier, m: {종류: mod_id}}}와 mods를 그 자리에서 채운다"""
    abyss, no_row, outcomes, _ = _load()
    ess['essence-of-the-abyss'].update(m={c: 'EssenceAbyssPrefix' for c in abyss}, m2={c: 'EssenceAbyssSuffix' for c in abyss}, odds=[50, 50])
    mods.setdefault('EssenceGrantedPassive', no_row)
    ess['perfect-essence-of-haste']['m'].setdefault('TrapTool', 'EssenceOnslaughtonKill1')
    for nid, (names, n, w) in outcomes.items():
        ess[nid]['alts'] = {c: [[f'{a}{n}' if f'{a}{n}' in mods else f'{a}{n}_', w] for a in names] for c in ess[nid]['m']}
