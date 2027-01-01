"""짧은 확인. 옛 명령이 만들어 둔 필터를 같은 판, 단계, 시각으로 다시 만들어 글자까지 견주고, 베이스 하나를 숨기면 그 블록만 더해지는지 본다.
안 깐 build가 있을 때 숨기면 깔린 단계로 만드는지, 한꺼번에 숨기기가 켜야만 돌고 되살린 것과 비싸진 것을 푸는지도 본다(임시 자리에서 지은 시세로 하고, 게임 PC에 보내는 함수는 바꿔 둔다)."""
import dataclasses, hashlib, os, tempfile
from unittest import mock

from app import base, gamedata, setting
from app.contracts import ToolStatus, UniquePrice, UniqueTable
from app.filter import blocks, core

BASE, OTHER = 'Aged Cuffs', 'Iron Ring'      # OTHER에는 유니크가 여럿이다
GOOD = 'Siphoning Wand'                      # core.GOOD_ROLLS의 첫째가 나오는 베이스


def _table(ex=1.0, at_base=BASE, drop=0, **row):
    """두 베이스의 유니크가 모두 싼 표. at_base의 첫째 유니크만 ex와 row대로, drop이면 뺀다. 1 카오스 = 10 ex"""
    rows = [UniquePrice(name=u.en, base=b, ex=1.0, listings=900, corrupted=False, options=0, rolls=(), skills=(), at='') for b in (BASE, OTHER) for u in gamedata.uniques(b)]
    first = next(i for i, r in enumerate(rows) if r.base == at_base)
    rows[first] = dataclasses.replace(rows[first], ex=ex, **row)
    return UniqueTable(v=1, at='', chaos_ex=10.0, rows=tuple(rows[:first] + rows[first + drop:]), errors={})


def _whys():
    """기준이 50 ex일 때 까닭이 맞나 -> 틀린 것들"""
    bad, edge = [], 50 / core.ROOM
    unknown = _table()
    unknown = dataclasses.replace(unknown, rows=unknown.rows + (dataclasses.replace(unknown.rows[0], name='우리가 모르는 이름', ex=60.0),))
    for b, t, want, below in ((BASE, _table(), None, 50), (OTHER, _table(), None, 50), (BASE, _table(edge - 0.1), None, 50), (BASE, _table(edge), '여유가 모자람', 50), (BASE, _table(50), '비쌈', 50),
                              (OTHER, _table(at_base=OTHER, drop=1), '값을 모름', 50), (BASE, unknown, '비쌈', 50), (BASE, _table(listings=3), '매물이 적음', 50),
                              (BASE, _table(options=2), '옵션마다 값이 다름', 50), (BASE, _table(), '비쌈', 0), (BASE, _table(), '값을 모름', None),
                              (BASE, _table(skills=('Level (11-19) Anchor Drop',), rolls=('+(2-3) to Level of all Melee Skills', '(1-50)% less Life Regeneration Rate')), None, 50)):
        got = core._look(b, [r for r in t.rows if r.base == b], below, (), {BASE, OTHER}, {}).why
        if got != want:
            bad.append(f'숨길지 잘못 정함: {b}, 기준 {below} → {got}, 바란 것 {want}')
    cheap = core._look(BASE, [dataclasses.replace(_table(options=9).rows[0], name=next(iter(core.CHEAP_OPTIONS)))], 50, (), {BASE}, {})
    bad += [] if cheap.why != '옵션마다 값이 다름' else ['옵션이 달라도 싸다고 확인한 것을 남김']
    good = core._look(GOOD, [dataclasses.replace(_table().rows[0], name=next(iter(core.GOOD_ROLLS)), base=GOOD)], 50, (), {GOOD}, {})
    bad += [] if good.why == '굴림이 값을 가름' and good.swings else [f'굴림이 좋으면 비싼 것을 안 남김: {good.why}']
    return bad + [f'게임에 있는 베이스인지 잘못 봄: {b}' for b, want in ((BASE, True), ('Marching Mace', True), ('Marching Mac', False), ('marching mace', False)) if core._real(b) != want]


def _hiding(old, raw, version, strictness, stage):
    """깔린 것은 old. 다른 단계와 엄격함으로 만들기만 한 뒤 숨기고, 깐다 -> 틀린 것들"""
    bad, rule = [], setting.get('내빌드')
    rule = dataclasses.replace(rule, pickup=dataclasses.replace(rule.pickup, hide_unique_below_chaos=5))
    other = next(s for s in sorted(rule.pickup.off) if s != stage)
    words = core._same_version(version)
    with tempfile.TemporaryDirectory(dir=base.var('filter')) as d, mock.patch.dict(os.environ, POE_VAR=d), mock.patch.object(core.setting, 'get', return_value=rule), \
            mock.patch.object(core.pc, 'put_filter', return_value=True) as put, mock.patch.object(core.ninja, 'unique_prices', return_value=_table()) as prices:
        for name, text in ((strictness, raw.decode('utf-8')), ('x', raw.decode('utf-8')), ('words', words)):
            base.write(base.var('filter', 'ns', version, name + '.filter'), text)
        base.write(base.var('filter', core.NAME), old)
        core._save(core.state(), have=version, installed_md5=hashlib.md5(old.encode('utf-8')).hexdigest())

        def see(what, s, *want):
            if set(s.hidden) != set(want):
                bad.append(f'{what}: 숨긴 것이 {sorted(s.hidden)}, 바란 것 {sorted(want)}')
            return s
        built = see('켜기 전의 새 시세', core.hide_all())
        built = core.build(other, 'x')
        hid = see('복사한 베이스', core.hide(BASE), BASE)
        done = core.install()
        sent = blocks.made_with(put.call_args.args[1])[1:]
        see('켜기 전에는 하나만', core.hide_all(), BASE)
        see('켬', core.hide_all(on=True), BASE, OTHER)
        prices.return_value = _table(60)
        if not see('값이 오름', core.hide_all(), OTHER).hide_pending:
            bad.append('풀었는데 깔 것이 안 남음')
        prices.return_value = _table()
        see('되살림', core.unhide(OTHER))
        see('되살린 것을 복사', core.hide(OTHER))
        see('되살린 뒤의 새 시세', core.hide_all(), BASE)
        core.unhide(BASE)
        if [r.why for r in core.hides().rows] != ['되살림', '되살림']:
            bad.append('되살린 까닭을 말하지 않음')
        calls = put.call_count
    if (built.hide_pending, hid.hide_pending, done.hide_pending) != (False, True, False):
        bad.append('hide_pending이 틀림')
    if calls != 1:
        bad.append(f'숨길 목록을 바꾸다가 게임 PC에 {calls - 1}번 깖')
    return bad if sent == (version, strictness, stage) else bad + [f'숨길 때 깔린 단계로 만들지 않음: {sent}']


def check() -> ToolStatus:
    mine = core._built() if core.state().hide_pending else core._on_pc()      # 지금 깔린 것. 숨길 베이스를 정하고 아직 안 깔았으면, 상태의 숨긴 목록과 맞는 것은 만든 것이다
    made = mine if os.path.exists(mine) else base.var('filter', core.NAME)      # 새 툴이 만든 적이 없으면 옛 툴의 것
    if not os.path.exists(made):
        return ToolStatus('filter', True, '만든 필터가 없어 견줄 것이 없다', None)
    with open(made, 'rb') as f:
        old = f.read().decode('utf-8')
    at, version, strictness, stage = blocks.made_with(old)
    rule = setting.get('내빌드').pickup
    raw = core._raw(version, strictness)
    new, _ = blocks.render(raw, version, strictness, rule, stage, {}, at, core._same_version(version))
    now, _ = blocks.render(raw, version, strictness, rule, stage, core.state().hidden, at, core._same_version(version))      # 지금 숨긴 것까지. 옛 툴은 숨긴 고유의 제목에 (state.json hidden)을 붙였다
    bad = [] if now == old.replace('(state.json hidden)', '') else ['옛 필터와 다름']
    one, _ = blocks.render(raw, version, strictness, rule, stage, {BASE: ''}, at, core._same_version(version))
    head = one.index('# [숨긴 고유')
    end = one.index('\n\n', head) + 2
    block = one[head:end]
    if one[:head] + one[end:] != new or f'BaseType == "{BASE}"\n' not in block or block.count('\nHide\n') != 1:
        bad.append('하나를 숨겼는데 그 블록만 더해지지 않음')
    bad += _whys() + _hiding(old, raw, version, strictness, stage)
    return ToolStatus('filter', not bad, ' / '.join(bad) or
                      f'옛 필터({version} {strictness} {stage})와 글자까지 같음, 숨기면 블록 하나만 더해짐, 안 깐 build가 있어도 깔린 단계로 숨김, 한꺼번에 숨기기는 켜야 돌고 되살린 것과 비싸진 것은 풀림', None)


if __name__ == '__main__':
    print(check())
