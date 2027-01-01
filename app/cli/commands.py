"""두 모듈을 거치는 명령과 cli 자신의 명령. 하나의 모듈로 끝나는 명령은 그 모듈의 commands.py에 있다."""
import concurrent.futures, dataclasses, re, subprocess, sys

from app import base
from app.base import Cmd, ToolError
from app.contracts import FITS, ToolStatus

from . import copies, doc, gate, place, same
from .main import MODULES, load

SIDE = {'P': '접두', 'S': '접미'}


def need(name, part=None):
    m, why = load('app.' + name, part)
    if not m:
        raise ToolError('not_set', f'{name} 모듈을 부르지 못한다({why})', f'poe check {name}')
    return m


def none(_parser):
    pass


# ---- 두 모듈을 거치는 것 ----

def _goal_args(p):
    p.add_argument('name', help='목표 이름(poe setting show goals)')
    p.add_argument('--setting', default='내빌드', help='목표가 든 유저세팅')
    p.add_argument('--miss', type=int, default=0, help='이만큼 모자란 것까지')
    p.add_argument('--stock', nargs='?', const=24, type=int, metavar='시간', help='거래소에 묻지 않고 창고에서 이 시간 안에 본 매물만 거른다(안 적으면 24, 72까지)')
    p.add_argument('--each', action='store_true', help='합쳐 묻지 않고 빠진 칸마다 따로 --n개씩 찾는다. 칸이 여섯이면 검색이 --miss 1은 6번, --miss 2는 15번(--n이 50을 넘으면 50개마다 그만큼 더)')
    p.add_argument('--n', type=int, default=50, help='검색마다 모을 매물 수(200까지)')
    p.add_argument('--max', type=float, help='값의 위쪽(ex)')
    p.add_argument('--min', type=float, help='값의 아래쪽(ex)')
    p.add_argument('--fresh', action='store_true', help='앞의 답과 저장된 매물을 쓰지 않고 거래소에서 새로 받는다')
    p.add_argument('--wait', action='store_true', help='한도의 절반까지만 쓴다. 1분 안에 자리가 안 나면 멈추고 풀리는 시각을 알린다')


def _goal(a):
    goals = need('setting').get(a.setting).goals
    if a.name not in goals:
        raise ToolError('not_found', f'그런 목표가 없다: {a.name}. 있는 것: {", ".join(goals) or "없음"}')
    return need('market').find_goal(goals[a.name], a.miss, a.n, max_ex=a.max, patient=a.wait, fresh=a.fresh, min_ex=a.min, each=a.each, stock=a.stock)


def _goal_text(results):
    text = need('market', 'commands').COMMANDS['find'].text
    return '\n\n'.join(text(r) for r in results) or '찾은 것이 없다'


def _data_args(p):
    p.add_argument('table', help='전부, 또는 표 하나: ' + ', '.join(need('gamedata', 'store').TABLES))


def _data(a):
    """표 하나면 TableInfo, 전부면 {표: TableInfo나 못 받은 까닭}"""
    names, tables = need('market').trade_names, need('gamedata', 'store').TABLES
    if a.table == '전부':
        return need('gamedata', 'fetch').refresh_all(names, lambda t: print(f'받는 중: {t}', file=sys.stderr, flush=True))
    return need('gamedata').refresh(a.table, names() if a.table in tables and '카카오 거래소' in tables[a.table].sources else None)


def _data_text(t):
    if isinstance(t, dict):
        return need('gamedata', 'commands').all_text(t)
    return f'{t.name}: {t.rows}줄 · {t.fetched_at[:16].replace("T", " ")}에 받음 · 내용이 마지막으로 바뀐 때 {t.changed_at[:16].replace("T", " ")} · 출처 {t.source}' + (f' ({t.version})' if t.version else '')


def _prices_text(t):
    return f'시세 {len(t.ex)}개 · {t.at[:16].replace("T", " ")} · 1 div = {t.ex_per_div:g} ex' + ''.join(f'\n못 받은 종류 {k}: {why}' for k, why in t.errors.items())


def _junk(a):
    seen = need('judge').last(1)
    if not seen:
        raise ToolError('not_found', '판정한 것이 아직 없다')
    price = seen[0].price
    if not price or not price.class_key:
        raise ToolError('bad_input', f'{seen[0].title}: 일반과 마법만 분류째 쓰레기로 정한다. 레어와 고유는 하나마다 값을 본다')
    need('value').junk(price.class_key, True)
    return price.class_key


def _draft_args(p):
    p.add_argument('name', help='캐릭터 이름(poe list). 새 세팅의 이름도 이것이다')
    p.add_argument('skills', nargs='+', help='"Eviscerate@2"처럼 스킬@무기 세트. 이름은 poe skills')
    p.add_argument('--as', dest='new', help='새 세팅의 이름을 다르게')


def _draft(a):
    return need('setting').draft(a.new or a.name, a.skills, need('character').sheet(a.name))


def _live():
    """게임 로그에 레벨업 줄이 빠질 때가 있어, 받은 캐릭터의 레벨을 아래쪽으로 넘긴다"""
    try:
        level = need('character').get('지금').level
    except ToolError:      # 아직 안 받았다
        level = None
    return need('live').state(at_least=level)


# ---- 통계의 옵션 줄에 접두·접미와 옵션 레벨을 채운다 ----

import json as _json, os as _os
with open(_os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), 'base', 'categories.json'), encoding='utf-8') as _f:
    CATEGORIES = tuple(_json.load(_f)['cli_categories'])
OPTION = re.compile(r'((?:^|.* · )옵션 )(\S+)(.*)', re.S)


def _options(wanted):
    """{통계의 옵션 이름: CraftOption}. 단계 번호가 없는 이름(usage all)은 아무 단계나"""
    data, found, left = need('gamedata'), {}, set(wanted)
    for category in CATEGORIES:
        try:
            names = data.bases(category)
        except ToolError:
            continue
        for b in names if left else ():
            try:
                options = data.craft_options(b)
            except ToolError:
                continue
            for o in options:
                for key in {o.mod_id, re.sub(r'\d*_*$', '', o.mod_id)} & left:
                    found[key] = o
                    left.discard(key)
    return found


def fill_usage(report):
    hits = [OPTION.fullmatch(what) for what, *_ in report.rows]
    known = _options({m[2] for m in hits if m})

    def row(what, m):
        o = known.get(m[2]) if m else None
        if not o:
            return what
        level = f', 옵션 레벨 {o.level}' if o.mod_id == m[2] else ''
        return f'{m[1]}{SIDE[o.side]} {m[2]}({" / ".join(o.ko.splitlines())}{level}){m[3]}'
    return dataclasses.replace(report, rows=tuple((row(r[0], m), *r[1:]) for r, m in zip(report.rows, hits)))


FILL = {'usage slot': lambda cmd, a: fill_usage(cmd.run(a)), 'usage all': lambda cmd, a: fill_usage(cmd.run(a)), 'live': lambda cmd, a: _live()}


def filled(name, cmd):
    return dataclasses.replace(cmd, run=lambda a: FILL[name](cmd, a))


# ---- 상태와 확인 ----

def _status_args(p):
    p.add_argument('module', nargs='?', help='모듈 하나만')
    p.add_argument('--log', type=int, metavar='분', help='이만큼 안의 도구 기록(오류, 보내기 실패, 걸린 시간)')


def _health(module):
    m, why = load('app.' + module)
    if not m:
        return ToolStatus(module, False, f'부르지 못한다: {why}', None)
    try:
        return m.health()
    except Exception as e:      # 한 모듈의 고장이 나머지 상태를 가리지 않게
        return ToolStatus(module, False, f'{type(e).__name__}: {e}', getattr(e, 'fix', None))


def _known(names):
    known = [*(m[4:] for m in MODULES), 'cli']
    for n in names:
        if n not in known:
            raise ToolError('not_found', f'그런 모듈이 없다: {n}. 있는 것: {", ".join(known)}')
    return names or known


def _status(a):
    return base.logs(a.log, a.module) if a.log else [_health(m) for m in _known([a.module] if a.module else [])]


def _lines(rows):
    if rows and isinstance(rows[0], dict):
        return '\n'.join(f"{r['at'][5:19].replace('T', ' ')} {r['module']} {r['what']} " + ' '.join(f'{k}={" ".join(str(v).split())[:200]}' for k, v in r.items() if k not in ('at', 'module', 'what', 'trace')) for r in rows)
    return '\n'.join(f"{'괜찮음' if s.ok else '볼 것 '}  {s.module}: {s.line}" + (f'  → {s.fix}' if s.fix else '') for s in rows) or '기록 없음'


def _install(_a):
    if '대탐험' not in {t.name for t in need('gamedata').tables()}:
        raise ToolError('not_set', '받은 대탐험 자료가 없다', 'poe data refresh 대탐험')
    return need('pc').install(need('gamedata').expedition().icons)


def _resend(_a):
    """적어 둔 것을 먼저 다 보낸다. 위키를 못 읽어도 나머지는 가 있다"""
    ok = need('pc').resend()
    return need('pc').show(need('daemon').stash_searches()) or ok


OWN = ('base', 'doc', '값')
SAMPLED = {'engine', 'gamedata', 'pc', 'live', 'ninja', 'market', 'character', 'value', 'content', 'craft', 'judge', 'daemon'}      # 견본과 견주는 확인


def _check_args(p):
    p.add_argument('names', nargs='*', help='모듈 이름, base, doc(모듈 목록과 코드가 맞나), 값(어디서 재든 같은 값). 없으면 전부')
    p.add_argument('--only', action='append', default=[], metavar='묶음', help='값 시험에서 이 묶음만(재기, 끼울지 …). 합치는 기준으로는 못 쓴다')
    p.add_argument('--character', action='append', default=[], metavar='캐릭터', help='값 시험에서 이 캐릭터만')


def _check_one(name):
    if name == 'base':
        r = [subprocess.run([sys.executable, '-m', *m], cwd=place.ROOT, capture_output=True, text=True) for m in (('app.base.check',), ('app.base.dto', 'check'))]
        bad = [x for x in r if x.returncode]
        return ToolStatus('base', not bad, ' / '.join((x.stdout + x.stderr).strip()[-600:] for x in bad) or '함수와 DTO의 표기, 견본이 맞다', None)
    if name == 'doc':
        from . import doccheck
        try:
            bad = doccheck.problems()
        except ToolError as e:
            return ToolStatus('doc', False, e.say, e.fix)
        return ToolStatus('doc', not bad, f'모듈 목록과 다른 곳 {len(bad)}개. 보기: poe doc check' if bad else '모듈 목록과 코드가 맞다', None)
    m, why = load('app.' + name)
    if not m:
        return ToolStatus(name, False, f'부르지 못한다: {why}', None)
    if name in SAMPLED and not place.SAMPLES:
        return ToolStatus(name, True, '견본이 없어 건너뜀', None)
    try:
        return base.fresh(name, 'check', timeout_s=600)
    except ToolError as e:
        return ToolStatus(name, False, e.say, e.fix)


def _check(a):
    every = [*(m[4:] for m in MODULES), 'cli']
    names = a.names or [*OWN[:2], *every, '값']
    for n in names:
        if n not in (*OWN, *every):
            raise ToolError('not_found', f'확인할 것이 없다: {n}. 있는 것: {", ".join((*OWN, *every))}')
    mods = [n for n in names if n != '값']
    want_same = '값' in names
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        same_fut = pool.submit(same.run, a.only, a.character) if (want_same and place.SAMPLES) else None
        out = list(pool.map(_check_one, mods))
        if same_fut is not None:
            out += same_fut.result()
        elif want_same:
            out += [ToolStatus('값', True, '견본이 없어 건너뜀', None)]
    return out


def _who_args(p):
    p.add_argument('file', nargs='?', help='이 파일을 고치는 담당')


COMMANDS = {
    'find goal': Cmd(_goal_args, _goal, _goal_text),
    'data refresh': Cmd(_data_args, _data, _data_text),
    'price refresh': Cmd(none, lambda a: need('ninja').prices(0), _prices_text),
    'price junk': Cmd(none, _junk, lambda k: f'쓰레기로 정함: {k}\n되돌리기: poe price unjunk "{k}"'),
    'setting draft': Cmd(_draft_args, _draft, lambda s: f'세팅 {s.name}을 만들었다. 상대 {s.boss.name} {s.boss.level}레벨\n이 캐릭터에 붙이기: poe use <캐릭터> {s.name}'),
    'pc install': Cmd(none, _install, lambda s: need('pc', 'commands').status_text(s)),
    'pc resend': Cmd(none, _resend, lambda ok: need('pc', 'commands').sent(ok)),
    'status':Cmd(_status_args, _status, _lines),
    'check': Cmd(_check_args, _check, _lines),
    'doc': Cmd(doc.args, doc.run, str),
    'who': Cmd(_who_args, lambda a: gate.who_fixes(a.file) if a.file else gate.who(), str),
    'copy': Cmd(copies.args, copies.run, str),
}
FAILED = {'check': lambda rows: not all(r.ok for r in rows), 'data refresh': lambda t: isinstance(t, dict) and any(isinstance(x, str) for x in t.values())}      # 답을 보인 뒤 종료 코드 1
