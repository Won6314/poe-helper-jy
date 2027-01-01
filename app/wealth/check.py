"""짧은 확인: 견본 1장(오브-1920.png) 인식과 재산 합산만 확인한다."""
import dataclasses, os, tempfile
from unittest import mock

from app import base
from app.base import ToolError
from app.contracts import StashCell, StashRead, ToolStatus

from . import core, icons, screen

SHOT = os.path.join(base.ROOT, 'app', 'samples', 'stash', '오브-1920.png')
FIXED = dict(zip(('a1', 'a2', 'a3', 'b1', 'b2', 'b3', 'c1', 'c2', 'c3', 'd1', 'd2', 'd3', 'e1', 'e2', 'e3', 'f1', 'f2', 'f3', 'g1', 'g2', 'g3', 'h1', 'h2', 'i1', 'i2', 'i3', 'j1', 'k1', 'k2', 'k3', 'l1', 'l2', 'm1', 'n1', 'n2', 'n3', 'n4'),
                 '37 60 2 40 82 1 6 12 1 391 46 - 244 7 - 103 28 2 3 - 450 - - 51 7 4 30 30 84 52 19 39 91 - 5 1 3'.split()))
FREE = [('scarlet-hide', 1), ('incurable-hide', 4), ('thaumaturgic-flux-17', 3), ('crimson-silver', 1), ('crimson-leather', 4), ('crimson-copper', 4), ('thaumaturgic-flux-13', 1),
        ('bloodvial-of-rithva', 2), ('auric-gold', 2), ('sanguine-iron', 2), ('crimson-iron', 3), ('vaal-arcanists-infuser', 1), ('bloodvial-of-sevira', 1), None]


def _truth():
    tab = next(t for t in screen.tabs() if t['tab'] == '오브')
    return {**{at: None if n == '-' else (tab['cells'][at][2], int(n)) for at, n in FIXED.items()}, **{f'free{k}': x for k, x in enumerate(FREE, 1)}}


def _wrong(seen, truth):
    bad = []
    for at, want in truth.items():
        s = seen[at]
        if s.state == '빔' and want or s.state == '있음' and (not want or s.id not in (None, want[0]) or s.n not in (None, want[1])) or s.state == '모름' and s.n not in (None, want and want[1]):
            bad.append(f'{at}: {want} → {s.state} {s.id} {s.n}')
    return bad


def reading() -> list[str]:
    truth = _truth()
    seen = screen.scan(SHOT)[1]
    bad = _wrong(seen, truth)
    unknown = [at for at, s in seen.items() if s.state != '빔' and (s.id is None or s.n is None)]
    if unknown:
        bad.append(f'모름 {len(unknown)}칸: {unknown[:5]}')
    return bad


def counting() -> list[str]:
    bad = []
    with open(base.var('ninja', 'prices.json'), encoding='utf-8') as f:
        prices = f.read()
    cell = lambda at, i, n: StashCell(at=at, id=i, ko=i and core._ko(i), n=n, old=None)
    shot = lambda at, *cells: StashRead(v=1, tab='오브', at=f'2026-12-{at}:00+09:00', cells=cells)
    with tempfile.TemporaryDirectory(prefix='wealth-check-') as d, mock.patch.dict(os.environ, {'POE_VAR': d, 'POE_MARKET': 'saved'}):
        base.write(base.var('ninja', 'prices.json'), prices)
        try:
            core.total()
            bad.append('읽은 것이 없는데 재산을 말한다')
        except ToolError as e:
            bad += [] if e.code == 'not_set' else [f'읽은 것이 없을 때: {e.code}']
        first = core.keep(shot('27T10:00', cell('g3', 'divine', 10), cell('free1', 'scarlet-hide', 2), cell('free2', '없는-것', 5), cell('free3', None, 3)))
        each = {x.id: x.div for x in first.lines}
        if abs(each['divine'] - 10) > 1e-9 or each['없는-것'] is not None or abs(first.div - sum(x or 0 for x in each.values())) > 1e-9:
            bad.append(f'셈: {first}')
        hidden = core.keep(shot('28T10:00', cell('g3', None, None), cell('free1', None, None)))
        if {x.id: x.n for x in hidden.lines} != {'divine': 10, 'scarlet-hide': 2}:
            bad.append(f'가려진 칸 이어 쓰기 오류: {hidden.lines}')
        last = core.keep(shot('28T11:00', cell('g3', 'divine', 7)))
        if abs(last.div - 7) > 1e-9 or len(core.card(last, '오브').lines) > 4:
            bad.append('카드 요약 오류')
    return bad


def check() -> ToolStatus:
    if not os.path.exists(SHOT):
        return ToolStatus('wealth', True, '견본이 없어 건너뜀', None)
    if not icons.fetch()[0]:
        return ToolStatus('wealth', True, '게임 그림을 못 받아 건너뜀', None)
    bad = counting() + reading()
    return ToolStatus('wealth', not bad, f'{len(bad)}곳 틀림: ' + ' / '.join(bad[:6]) if bad else '견본 1장(51칸) 인식 및 재산 합산 정상', None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
