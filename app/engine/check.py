"""짧은 확인: 대표 캐릭터 1명으로 PoB 1회 계산 + weights 1부위만 확인한다.
python3 -m app.engine.check [빈빌드]"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sys
import time

from app import base, contracts as C
from app import engine
from app.engine import place

NOW = '지금'
SAMPLE = os.path.join(base.ROOT, 'app', 'samples', 'e2e', 'var', 'characters', '시험-92.json')
RUBY = 'Rarity: RARE\nCheck Ruby\nRuby\nImplicits: 0\n12% increased Armour'


def mine() -> C.CharacterFile | None:
    """재 볼 대표 캐릭터 파일. 아직 받지 않았거나 스킬이 없으면 견본 캐릭터"""
    try:
        with open(base.var('characters', NOW + '.json'), encoding='utf-8') as f:
            me = base.dto.load(C.CharacterFile, f.read())
    except FileNotFoundError:
        return None
    if not os.path.exists(SAMPLE) or all(s.skill in me.xml for s in base.dto.sample('MeasureSetup').rules.scenes):
        return me
    with open(SAMPLE, encoding='utf-8') as f:
        return base.dto.load(C.CharacterFile, f.read())


def plain_setup() -> C.MeasureSetup:
    s = base.dto.sample('MeasureSetup')
    have = {r.key for r in s.rules.results}
    more = (('ps', 'boss', 'MainHand.AverageHit'), ('bossEHP', 'boss', 'TotalEHP'), ('life', 'boss', 'Life'))
    return dataclasses.replace(s, rules=dataclasses.replace(s.rules, results=s.rules.results + tuple(C.ResultRule(k, scene, v, k, False) for k, scene, v in more if k not in have)))


def change(kind: str, **kw) -> C.EngineChange:
    d = dict(kind=kind, slots=(), raw=None, carry=False, fit_sockets=None, fit_runes=(), corrupted=False, skill=None, gem_from=None, gem_to=None, gem_level=None, gem_quality=None,
             node=None, node_set=0, node_pick=None, node_off=False, quest=None, tree=None)
    return C.EngineChange(**{**d, **kw})


def character(name: str, xml: str) -> C.CharacterFile:
    return C.CharacterFile(1, name, base.now(), 'code', None, None, (), (), (), 'compare', '확인', 0, '', xml)


def bare() -> int:
    """캐릭터 파일이 없는 곳(설치 직후)에서도 되는 확인: 지어낸 전사 하나를 1회 잰다"""
    from app import setting
    xml = ('<PathOfBuilding2><Build level="90" className="Warrior" ascendClassName="Titan" targetVersion="0_1" mainSocketGroup="1"/><Tree activeSpec="1"></Tree><Items></Items>'
           '<Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1" label=""><Gem nameSpec="Boneshatter" level="20" quality="0" enabled="true" count="1"/></Skill></SkillSet></Skills><Config/></PathOfBuilding2>')
    me = character('확인', xml)
    me = dataclasses.replace(me, xml=engine.edit(me, [change('item', slots=('Weapon 1',), raw='Rarity: RARE\nCheck Mace\nFelled Greatclub\nQuality: 20\nImplicits: 0\n150% increased Physical Damage\nAdds 20 to 40 Physical Damage\n+5 to Level of all Melee Skills'),
                                                      change('item', slots=('Body Armour',), raw='Rarity: RARE\nCheck Plate\nFull Plate\nQuality: 20\nImplicits: 0\n+120 to maximum Life\n80% increased Armour\n+30% to Fire Resistance'), change('item', slots=('Ring 1',), raw=RUBY.replace('Ruby', 'Iron Ring'))]).xml)
    s = setting.resolve('내빌드')
    t0 = time.time()
    m = engine.measure([me], s, detail=True)
    took = time.time() - t0
    sheet = engine.sheet(me)
    text = json.dumps([sorted(m[0].values.items()), sorted(m[0].missing.items()), [list(vars(d).values()) for d in m[0].detail or ()], sorted(sheet.stats.items())], ensure_ascii=False)
    print(f'{m[0].err or ""} 값 {len(m[0].values)}개 {dict(sorted(m[0].values.items()))}\n항목 {len(m[0].detail or ())}개, 글의 해시 {hashlib.sha1(text.encode()).hexdigest()[:12]}, {took:.1f}초')
    return int(bool(m[0].err) or not m[0].values)


def health() -> C.ToolStatus:
    try:
        line = f'PoB {place.commit()[:9]}, 재는 코드 {place.stamp("*.lua", "build.py")}'
    except base.ToolError as e:
        return C.ToolStatus('engine', False, e.say, e.fix)
    ok = os.path.exists(place.PYTHON) and os.path.exists(place.SRC + '/Launch.lua')
    return C.ToolStatus('engine', ok, line if ok else f'PoB 엔진이 덜 만들어졌다: {place.DIR}', None if ok else f'{base.home(base.host.SETUP)}를 한 번 실행한다')


def check() -> C.ToolStatus:
    if not (h := health()).ok:
        return h
    me = mine()
    if not me or not os.path.exists(SAMPLE):
        return C.ToolStatus('engine', True, f'{h.line}. 재 볼 캐릭터 파일이나 견줄 견본이 없어 값은 안 봤다', 'poe refresh로 내 캐릭터를 받는다')
    setup = plain_setup()
    m = engine.measure([me], setup)[0]
    bad = []
    if m.err or not all(m.values.get(k, 0) > 0 for k in ('ps', 'bossEHP', 'life')):
        bad.append(f'PoB 계산 실패: {m.err or m.values}')
    ws = engine.weights(me, 'ring1', setup, ('ps', 'bossEHP'), ('mod',))
    if not any(abs(w.gain_pct) > 0.01 for w in ws):
        bad.append(f'ring1 weights 비어 있음({len(ws)}개)')
    return C.ToolStatus('engine', not bad, ' / '.join(bad) or f'PoB 1회(보스 {m.values["ps"]:,.0f}, EHP {m.values["bossEHP"]:,.0f}) + ring1 weights {len(ws)}개 정상', None)


def main(what: str = '') -> int:
    if what == '빈빌드':
        return bare()
    r = check()
    print(r.line + (f'\n→ {r.fix}' if r.fix else ''))
    return int(not r.ok)


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:2]))
