"""짧은 확인. 옛 명령이 만들어 둔 필터를 같은 판, 단계, 시각으로 다시 만들어 글자까지 견주고, 베이스 하나를 숨기면 그 블록만 더해지는지 본다.
안 깐 build가 있을 때 숨기면 깔린 단계로 만드는지도 본다(임시 자리에서 하고, 게임 PC에 보내는 함수는 바꿔 둔다)."""
import hashlib, os, tempfile
from unittest import mock

from app import base, setting
from app.contracts import BaseUniques, ToolStatus
from app.filter import blocks, core

BASE = 'Aged Cuffs'


def _found(chaos_ex, *prices):
    return BaseUniques(base='낡은 소맷동', base_en=BASE, at='', chaos_ex=chaos_ex, rows=tuple((str(i), p, None) for i, p in enumerate(prices)))


def _hide_over_build(old, raw, version, strictness, stage):
    """깔린 것은 old. 다른 단계와 엄격함으로 만들기만 한 뒤 숨기고, 깐다 -> 틀린 것들"""
    other = next(s for s in sorted(setting.get('내빌드').pickup.off) if s != stage)
    words = core._same_version(version)
    with tempfile.TemporaryDirectory(dir=base.var('filter')) as d, mock.patch.dict(os.environ, POE_VAR=d), \
            mock.patch.object(core.pc, 'put_filter', return_value=True) as put:
        for name, text in ((strictness, raw.decode('utf-8')), ('x', raw.decode('utf-8')), ('words', words)):
            base.write(base.var('filter', 'ns', version, name + '.filter'), text)
        base.write(base.var('filter', core.NAME), old)
        core._save(core.state(), have=version, installed_md5=hashlib.md5(old.encode('utf-8')).hexdigest())
        built = core.build(other, 'x')
        hid = core.hide(_found(10, 1))
        done = core.install()
        sent = blocks.made_with(put.call_args.args[1])[1:]
    bad = [] if (built.hide_pending, hid.hide_pending, done.hide_pending) == (False, True, False) else ['hide_pending이 틀림']
    return bad if sent == (version, strictness, stage) and BASE in hid.hidden else bad + [f'숨길 때 깔린 단계로 만들지 않음: {sent}']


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
    limit = 5
    for found, want in ((_found(10, 1, 49), True), (_found(10, 1, 50), False), (_found(10, 1, None), False), (_found(None, 1), False), (_found(10), False)):
        if core._all_cheap(found, limit) != want:
            bad.append(f'숨길지 잘못 정함: {found}')
    bad += _hide_over_build(old, raw, version, strictness, stage)
    return ToolStatus('filter', not bad, ' / '.join(bad) or
                      f'옛 필터({version} {strictness} {stage})와 글자까지 같음, 숨기면 블록 하나만 더해짐, 안 깐 build가 있어도 깔린 단계로 숨김', None)


if __name__ == '__main__':
    print(check())
