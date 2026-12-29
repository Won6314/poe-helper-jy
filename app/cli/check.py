"""짧은 확인: 명령이 겹치지 않고, 담당표가 있는 명령을 가리키고, 값 시험이 어긋남을 잡는다. 다른 모듈의 명령은 돌리지 않는다."""
from app.base import ToolError
from app.contracts import ToolStatus


def health() -> ToolStatus:
    from .main import collect
    found, broken = collect()
    return ToolStatus('cli', not broken, f'명령 {len(found)}개' + (f' · 부르지 못한 모듈: {", ".join(f"{m}({why})" for m, why in broken.items())}' if broken else ''), None)


def check() -> ToolStatus:
    from . import gate, same
    from .main import collect, longest
    found, broken = collect()
    bad = []
    if longest(['craft', 'item', '-'], {'craft item', 'craft'}) != 'craft item' or longest(['judge', '-'], {'judge', 'judge last'}) != 'judge':
        bad.append('가장 긴 명령을 못 고른다')
    t = gate.table()
    if t:
        bad += _owners(t, found, broken)
    bad += same.selftest()
    return ToolStatus('cli', not bad, ' / '.join(bad) or f'명령 {len(found)}개, ' + (f'담당표 {len(t["tools"])}줄' if t else '담당표 없음') + (f' · 아직 못 부르는 모듈 {len(broken)}개' if broken else ''), None)


def _owners(t, found, broken):
    from . import gate
    bad = []
    if not broken:
        bad += [f'담당표의 명령이 없다: {x["cmd"]}' for x in t['tools'] if not any(c == x['cmd'] or c.startswith(x['cmd'] + ' ') for c in found)]
    for argv, owner in ((['find', 'goal', '장갑'], '장비'), (['craft', 'scan'], '장비'), (['craft', 'item', '-'], '제작'), (['ledger', 'buy'], '장비'), (['usage', 'top'], '시장')):
        x = gate.tool(argv, t)
        if not x or x['owner'] != owner:
            bad.append(f'담당이 다르다: {" ".join(argv)}')
    if any(gate.tool(a, t) for a in (['ledger'], ['find', '--base', '루비'], ['wiki', 'show', '서문'], ['craft', 'goal', '장갑', '--with', '1.1'], ['compare'])):
        bad.append('누구나 쓰는 명령을 막는다')
    if not gate.searches(['find', '--base', '루비']) or gate.searches(['find', '--list']) or gate.searches(['compare']):
        bad.append('찾는 명령을 잘못 가른다')
    def refused(argv, mine, direct=None):
        try:
            gate.check(argv, direct, t, mine)
        except ToolError:
            return True
        return False
    if not refused(['find', '--base', '루비'], gate.CRAFT, '찾아봐') or refused(['find', '--base', '루비'], '장비'):
        bad.append('제작 담당의 찾기 제한이 안 걸린다')
    if gate.address('바알사원', t) and (not refused(['temple', 'a.png'], '트리') or refused(['temple', 'a.png'], '트리', '봐 줘') or refused(['temple', 'a.png'], None)):
        bad.append('담당이 아닌 대화를 잘못 가른다')
    return bad


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
