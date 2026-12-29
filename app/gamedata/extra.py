"""PoB에 비어 있어 손으로 적은 제작 자료: 합금이 붙이는 옵션, 에센스의 빈 부위. 바뀌면 여기를 고치고 'data refresh 제작'을 돌린다."""
MELEE1 = ['OneHandSword', 'OneHandAxe', 'OneHandMace', 'Spear', 'Dagger', 'Flail']          # Claw는 poe2db 합금 13쪽 어디에도 없다
MELEE2 = ['TwoHandSword', 'TwoHandAxe', 'TwoHandMace', 'Warstaff', 'Talisman']
MARTIAL = MELEE1 + MELEE2 + ['Bow', 'Crossbow', 'TrapTool']
CASTER = ['Staff', 'Wand', 'Sceptre']
SHIELD = ['TowerShield', 'Buckler', 'Targe', 'CrestShield']
ARMOUR = ['Helmet', 'BodyArmour', 'Gloves', 'Boots'] + SHIELD + ['Focus']

# poe2db Essence_of_the_Abyss의 29종(2026-12-25 확인, 덫과 클로는 없음)
ABYSS = MARTIAL[:-1] + CASTER + ARMOUR + ['Ring', 'Amulet', 'Belt', 'Quiver']
# 섬망의 에센스: 가리키는 행이 PoB에 없다(poe2db: 접두, 무작위 주요 패시브 하나. 거래소 번호는 노드마다 다르다)
NO_ROW = {'side': 'P', 'group': 'EssenceGrantedPassive', 'level': 1, 'weights': [['default', 0]], 'stats': [], 'range': [0.0, 0.0], 'spans': [], 'lord': None}
# 강화·무한: PoB는 설명용 행만 가리킨다. 결과는 게임 데이터 1.0.0.5.3 EssenceMods.json의 OutcomeMods, 등급은 poe2db의 값 범위와 같다
DEFENCE = ['LocalIncreasedPhysicalDamageReductionRatingPercent', 'LocalIncreasedEvasionRatingPercent', 'LocalIncreasedEnergyShieldPercent',
           'LocalIncreasedArmourAndEvasion', 'LocalIncreasedArmourAndEnergyShield', 'LocalIncreasedEvasionAndEnergyShield']
ATTR = ['Strength', 'Dexterity', 'Intelligence']
OUTCOMES = {'lesser-essence-of-enhancement': (DEFENCE, 2, 1), 'essence-of-enhancement': (DEFENCE, 4, 1), 'greater-essence-of-enhancement': (DEFENCE, 5, 1),
            'lesser-essence-of-the-infinite': (ATTR, 2, 1), 'essence-of-the-infinite': (ATTR, 4, 1), 'greater-essence-of-the-infinite': (ATTR, 6, 1),
            'perfect-essence-of-the-infinite': (['EssencePercent' + a for a in ATTR], 1, 50)}      # (행 이름, 끝 번호, 비중). 게임 데이터의 비중 칸이 비었으면 1


def fix_essences(ess, mods):
    """ess {닌자 이름: {name, tier, m: {종류: mod_id}}}와 mods를 그 자리에서 채운다"""
    ess['essence-of-the-abyss'].update(m={c: 'EssenceAbyssPrefix' for c in ABYSS}, m2={c: 'EssenceAbyssSuffix' for c in ABYSS}, odds=[50, 50])
    mods.setdefault('EssenceGrantedPassive', NO_ROW)
    ess['perfect-essence-of-haste']['m'].setdefault('TrapTool', 'EssenceOnslaughtonKill1')
    for nid, (names, n, w) in OUTCOMES.items():
        ess[nid]['alts'] = {c: [[f'{a}{n}' if f'{a}{n}' in mods else f'{a}{n}_', w] for a in names] for c in ess[nid]['m']}


def _all(classes, mod_id):
    return {c: mod_id for c in classes}


# 원천 poe2db의 합금 13쪽(2026-12-25 확인)과 PoB의 Alloy 행
ALLOYS = {
    'prismatic-alloy': ('Prismatic Alloy', {'Gloves': 'AlloyElementalPenetration1', **_all(MARTIAL, 'AlloyAilmentMagnitude1'), **_all(['Staff', 'Wand', 'Focus'], 'AlloyExposureEffect1'), 'Sceptre': 'AlloyMinionDamagingAilmentMagnitude1'}),
    'swift-alloy': ('Swift Alloy', {'Gloves': 'AlloyCastSpeedGloves1', 'Ring': 'AlloyAttackSpeedRing1', **_all(SHIELD + ['Focus'], 'AlloyTotemPlacementSpeed1')}),
    'mystic-alloy': ('Mystic Alloy', {'Helmet': 'AlloySpellAreaOfEffect1', 'Gloves': 'AlloyAttackAreaOfEffect1', 'Boots': 'AlloySpiritOnBoots1', 'Quiver': 'AlloyChanceToChain1', **_all(CASTER, 'AlloyMaximumElementalInfusions1')}),
    'expansive-alloy': ('Expansive Alloy', {'Gloves': 'AlloyRemnantPickupRange1', 'BodyArmour': 'AlloyPresenceAreaOfEffect1', 'Helmet': 'AlloyManaCostEfficiency1', 'Boots': 'AlloyTemporaryMinionSkillLimit1'}),
    'cyclonic-alloy': ('Cyclonic Alloy', {'BodyArmour': 'AlloyReducedSlowPotency1', 'Boots': 'AlloySkillEffectDuration1', 'Gloves': 'AlloyDamagingAilmentDuration1', 'Helmet': 'AlloyArchonDuration1'}),
    'adaptive-alloy': ('Adaptive Alloy', {'Staff': 'AlloyDamageAsExtraFireTwoHandWhileMissingRunicWard1', 'Wand': 'AlloyDamageAsExtraFireWhileMissingRunicWard1', 'Gloves': 'AlloyAttackSpeedIfMissingWardRecently1'}),
    'protective-alloy': ('Protective Alloy', {'Belt': 'AlloyRecoverRunicWardOnCharmUse1', **_all(MARTIAL + CASTER, 'AlloyMaximumRunicWardWeapon1'), **_all(SHIELD, 'AlloyRunicWardOnBlock1')}),
    'runic-alloy': ('Runic Alloy', {'Ring': 'AlloyMaximumRunicWard1', 'Amulet': 'AlloyMaximumRunicWardPercent1', 'Belt': 'AlloyRunicWardRechargeRate1'}),
    'sovereign-alloy': ('Sovereign Alloy', {**_all(MARTIAL + CASTER, 'AlloyEffectOfSocketedAugments1'), **_all(ARMOUR, 'AlloyLocalWardIncreasePercent1'), **_all(['Ring', 'Amulet', 'Belt'], 'AlloyEffectOfResistanceMods1')}),
    'transcendent-alloy': ('Transcendent Alloy', {**_all(MARTIAL, 'AlloyAttributeIncreasedLocalPhysicalDamageHybrid1'), 'Staff': 'AlloyCastSpeedDamageAsExtraColdHybrid1', **_all(['Focus', 'Wand'], 'AlloyCastSpeedDamageAsExtraColdHybridOneHand1')}),
    'celestial-alloy': ('Celestial Alloy', {**_all(['Staff', 'Wand'], 'AlloySpellLevelManaHybrid1'), **_all(MARTIAL, 'AlloyAccuracyCritChanceHybrid1')}),
    'the-runebinders-alloy': ("The Runebinder's Alloy", {'Staff': 'AlloyNaturesArchon1', 'Wand': 'AlloyElementalSkillLimit1', 'Sceptre': 'AlloyPuppeteerStacks1', 'Crossbow': 'AlloyBallistaLimit1', 'Bow': 'AlloyMarkEffect'}),
    'the-runefathers-alloy': ("The Runefather's Alloy", {**_all(['OneHandMace', 'TwoHandMace'], 'AlloyRetainGlory1'), 'Warstaff': 'AlloyBellLimit1', 'Spear': 'AlloyMeleeStrikeRange1', 'Talisman': 'AlloyLightningDamageIgnites1'}),
}
