"""짧은 확인: 설정 JSON 기반 필터 렌더링 일치, 대표 1건 force hide/unhide, 시세 판정 규칙을 확인한다."""
import dataclasses, hashlib, os, tempfile
from unittest import mock

from app import base, gamedata, setting
from app.contracts import ToolStatus, UniquePrice, UniqueTable
from app.filter import blocks, core

BASE, OTHER = 'Aged Cuffs', 'Iron Ring'
GOOD = 'Siphoning Wand'


def _table(ex=1.0, at_base=BASE, drop=0, **row):
    rows = [UniquePrice(name=u.en, base=b, ex=1.0, listings=900, corrupted=False, options=0, rolls=(), skills=(), at='') for b in (BASE, OTHER) for u in gamedata.uniques(b)]
    first = next(i for i, r in enumerate(rows) if r.base == at_base)
    rows[first] = dataclasses.replace(rows[first], ex=ex, **row)
    return UniqueTable(v=1, at='', chaos_ex=10.0, rows=tuple(rows[:first] + rows[first + drop:]), errors={})


def _whys():
    cfg = core._cfg()
    bad, room_cfg = [], cfg if cfg['room'] > 1 else {**cfg, 'room': 2.0}
    edge = 50 / room_cfg['room']
    for b, t, want, below, c in ((BASE, _table(), None, 50, cfg), (BASE, _table(edge), '여유가 모자람', 50, room_cfg), (BASE, _table(50), '비쌈', 50, cfg),
                                 (OTHER, _table(at_base=OTHER, drop=1), '값을 모름', 50, cfg), (BASE, _table(listings=3), '매물이 적음', 50, cfg),
                                 (BASE, _table(options=2), '옵션마다 값이 다름', 50, cfg)):
        got = core._look(b, [r for r in t.rows if r.base == b], below, (), {BASE, OTHER}, {}, (), c).why
        if got != want:
            bad.append(f'숨길지 잘못 정함: {b} → {got}, 바란 것 {want}')
    cheap = core._look(BASE, [dataclasses.replace(_table(options=9).rows[0], name=next(iter(cfg['cheap_options'])))], 50, (), {BASE}, {}, (), cfg)
    bad += [] if cheap.why != '옵션마다 값이 다름' else ['cheap_options 예외가 안 먹음']
    good = core._look(GOOD, [dataclasses.replace(_table().rows[0], name=next(iter(cfg['good_rolls'])), base=GOOD)], 50, (), {GOOD}, {}, (), cfg)
    bad += [] if good.why == '굴림이 값을 가름' and good.swings else [f'good_rolls 예외가 안 먹음: {good.why}']
    forced = core._look(BASE, [dataclasses.replace(_table(500).rows[0], base=BASE)], 50, (), {BASE}, {}, (BASE,), cfg)
    bad += [] if forced.why is None else [f'force 숨기기가 안 먹음: {forced.why}']
    return bad


def _hiding(old, raw, version, strictness, stage):
    bad, rule = [], setting.get('내빌드')
    rule = dataclasses.replace(rule, pickup=dataclasses.replace(rule.pickup, hide_unique_below_chaos=5))
    words = core._same_version(version)
    with tempfile.TemporaryDirectory(dir=base.var('filter')) as d, mock.patch.dict(os.environ, POE_VAR=d), mock.patch.object(core.setting, 'get', return_value=rule), \
            mock.patch.object(core.pc, 'put_filter', return_value=True) as put, mock.patch.object(core.ninja, 'unique_prices', return_value=_table()):
        for name, text in ((strictness, raw.decode('utf-8')), ('words', words)):
            base.write(base.var('filter', 'ns', version, name + '.filter'), text)
        base.write(base.var('filter', core._name()), old)
        core._save(core.state(), have=version, installed_md5=hashlib.md5(old.encode('utf-8')).hexdigest())
        hid = core.hide(BASE, force=True)
        if BASE not in hid.hidden or BASE not in core._rule().force:
            bad.append('force hide 실패')
        un = core.unhide(BASE)
        if BASE in un.hidden or BASE in core._rule().force or BASE not in core._rule().keep:
            bad.append('unhide 실패')
        if put.call_count != 0:
            bad.append(f'빌드만 해야 하는데 pc.put_filter를 {put.call_count}번 호출함')
    return bad


def check() -> ToolStatus:
    mine = core._built() if core.state().hide_pending else core._on_pc()
    made = mine if os.path.exists(mine) else base.var('filter', core._name())
    if not os.path.exists(made):
        return ToolStatus('filter', True, '만든 필터가 없어 견줄 것이 없다', None)
    with open(made, 'rb') as f:
        old = f.read().decode('utf-8')
    at, version, strictness, stage = blocks.made_with(old)
    rule = setting.get('내빌드').pickup
    raw = core._raw(version, strictness)
    now, _ = blocks.render(raw, version, strictness, rule, stage, core.state().hidden, at, core._same_version(version))
    bad = [] if now == old.replace('(state.json hidden)', '') else ['기존 필터와 다름']
    if core.state().hidden and ('Sockets <= 2' not in now or 'Sockets <= 1' not in now):
        bad.append('양손·갑옷(Sockets <= 2)과 나머지(Sockets <= 1) 숨김 블록 분리 누락')
    bad += _whys() + _hiding(old, raw, version, strictness, stage)
    return ToolStatus('filter', not bad, ' / '.join(bad) or f'설정 JSON 기반 필터({version} {strictness} {stage}) 일치 + force hide/unhide 정상', None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
