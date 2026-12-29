"""poe doc check: 모듈 목록(docs/tools.json)과 실제 코드가 맞나. 번호는 설계 3.21의 일곱 가지이고, 8은 설명서의 명령이 진짜로 있나다."""
import ast, collections, dataclasses, fnmatch, glob, inspect, os, re, subprocess, typing

from app import contracts
from app.base import ToolError, dto

from . import place

COMMON = {'health', 'check'}      # 모두에게 있어 목록에 안 적는 함수
LUPA = {'engine', 'account'}      # PoB를 띄워도 되는 모듈(설계 6.10의 1)
SCREEN = '게임 PC'


def say(no, module, what, found):
    return [f"{no}. {module}: {what}: {chr(44).join(sorted(found))}"] if found else []


def _best(file, rows):
    """rows = [(이름, 글)]. 가장 길게 맞는 줄의 이름들"""
    hits = [(len(p), n) for n, p in rows if fnmatch.fnmatchcase(file, p) or p.endswith('/') and file.startswith(p)]
    top = max((k for k, _ in hits), default=0)
    return sorted({n for k, n in hits if k == top})


def _places(t):
    return [(x['이름'], p) for k in ('공용', '모듈', '장') for x in t.get(k, []) for p in x.get('파일', [])]


def homes(file):
    """파일 -> 그것을 가진 모듈(이나 공용, 옛 장)"""
    return _best(file, _places(place.tools()))


def _dtos():
    return {c.__name__: c for c in dto.classes(contracts)}


def files(t):
    if not os.path.exists(os.path.join(place.ROOT, '.git')):
        return []      # 압축으로 받은 것. 어느 파일이 코드인지 깃이 말해 주지 않는다
    r =subprocess.run(['git', '-C', place.ROOT, '-c', 'core.quotepath=off', 'ls-files', '-co', '--exclude-standard'], capture_output=True, text=True)
    if r.returncode:
        raise ToolError('outside', f'git을 못 읽었다: {r.stderr.strip()[:200]}')
    rows, bad = _places(t), []
    for f in r.stdout.splitlines():
        if f.endswith('.md') or '/fixtures/' in f or not os.path.exists(os.path.join(place.ROOT, f)):
            continue
        h = _best(f, rows)
        if len(h) != 1:
            bad.append(f'1. {f}: ' + (f'{", ".join(h)}에 겹쳐 든다' if h else '어느 모듈에도 없다'))
    return bad


def names(t):
    have, bad = _dtos(), []
    for m in t['모듈']:
        bad += [f'2. {m["이름"]}의 {k}에 적힌 {n}이 contracts.py에 없다' for k in ('입력', '출력') for n in m[k] if n != '*' and n not in have]
    for v in t['값']:
        for c in v['칸']:
            cls, _, field = c.split('[')[0].partition('.')
            if cls not in have or field not in dto.fields(have[cls]):
                bad.append(f'2. 값 "{v["값"]}"의 칸 {c}이 contracts.py에 없다')
    bad += [f'2. {x}' for x in dto.problems(contracts)]
    try:
        old = place.read('app', 'generated', 'dto.json')
    except FileNotFoundError:
        old = None
    if old != dto.json_text(contracts):
        bad.append('2. app/generated/dto.json이 contracts.py와 다르다: poe doc dto --write')
    return bad


def _own(v, module):
    """그 모듈이 만든 함수인가. functools.cache로 감싼 것은 함수 타입이 아니라서 부를 수 있는지로 본다"""
    return callable(v) and not isinstance(v, type) and (getattr(v, '__module__', None) or '').startswith(f'app.{module}')


def functions(t):
    from .main import load
    have, bad = _dtos(), []
    for m in t['모듈']:
        n = m['이름']
        mod, why = load('app.' + n)
        if not mod:
            bad.append(f'3. {n}: 부르지 못한다({why})')
            continue
        shown = set(getattr(mod, '__all__', None) or [k for k, v in vars(mod).items() if _own(v, n) and not k.startswith('_')])
        want = set(m['함수'])
        bad += say("3", n, "목록의 함수가 코드에 없다", want - shown) + say("3", n, "코드의 함수가 목록에 없다", shown - want - COMMON)
        known = {*m['입력'], *m['출력']}
        for f in sorted(want & shown):
            try:
                hints = inspect.signature(getattr(mod, f))
            except (TypeError, ValueError):
                continue
            text = ' '.join(a if isinstance(a, str) else inspect.formatannotation(a) for a in [hints.return_annotation, *(p.annotation for p in hints.parameters.values())] if a is not inspect.Signature.empty)
            extra = {w for w in re.findall(r'\w+', text) if w in have} - known
            if extra and '*' not in known:
                bad.append(f'3. {n}.{f}: {", ".join(sorted(extra))}이 입력이나 출력에 없다')
    return bad


def calls(module, known):
    """-> ({코드가 부르는 모듈: 부르는 파일 하나}, lupa를 부르는 파일들)"""
    got, lupa = {}, []
    for path in glob.glob(os.path.join(place.ROOT, 'app', module, '**', '*.py'), recursive=True):
        if os.path.basename(path) == 'check.py':
            continue      # 확인은 위의 모듈까지 불러 견줘 볼 수 있다. 명령과 데몬이 도는 길이 아니다
        rel = os.path.relpath(path, place.ROOT)
        if re.search(r'/tmp[^/]*/', rel) or rel.endswith('.tmp.py'):      # 만드는 중에 들여다보는 조각
            continue
        depth = len(rel.split(os.sep)) - 2      # app/<모듈>/x.py = 1. from .. 이 app이다
        try:
            with open(path, encoding='utf-8') as f:
                tree = ast.parse(f.read())
        except SyntaxError:
            continue      # 부르지 못하는 것은 3에서 말한다
        for x in ast.walk(tree):
            said = []
            if isinstance(x, ast.Import):
                said = [a.name for a in x.names]
            elif isinstance(x, ast.ImportFrom):
                up = {0: x.module or '', depth + 1: 'app' + ('.' + x.module if x.module else '')}.get(x.level, '')
                said = [up] + [f'{up}.{a.name}' for a in x.names]
            elif isinstance(x, ast.Call) and getattr(x.func, 'attr', getattr(x.func, 'id', '')) in ('fresh', 'spawn') and x.args and isinstance(x.args[0], ast.Constant):
                said = [f'app.{x.args[0].value}']
            elif isinstance(x, ast.Constant) and isinstance(x.value, str) and re.fullmatch(r'app(\.\w+)+', x.value):      # importlib와 -m에 넘기는 이름
                said = [x.value]
            for s in said:
                if s.startswith('app.'):
                    got.setdefault(s.split('.')[1], rel)
            if any(s.split('.')[0] == 'lupa' for s in said):
                lupa.append(rel)
    return {m: f for m, f in got.items() if m in known and m != module}, sorted(set(lupa))


def links(t):
    known, bad, graph = {m['이름'] for m in t['모듈']}, [], {}
    for m in t['모듈']:
        n, want = m['이름'], set(m['부르는모듈'])
        got, lupa = calls(n, known)
        graph[n] = got.keys() | want
        if os.path.isdir(os.path.join(place.ROOT, 'app', n)):      # 없는 모듈은 3에서 말한다
            bad += say("4", n, "목록에 없는 모듈을 코드가 부른다", {f"{x}({got[x]})" for x in got.keys() - want}) + say("4", n, "목록에 있는 모듈을 코드가 안 부른다", want - got.keys())
        if n not in LUPA:
            bad += [f'4. {f}: PoB(lupa)는 engine과 account만 띄운다' for f in lupa]
    done, path = set(), []

    def walk(n):
        if n in path:
            bad.append('4. 돌고 도는 부르기: ' + ' → '.join(path[path.index(n):] + [n]))
        elif n not in done:
            path.append(n)
            for x in sorted(graph[n] & graph.keys()):
                walk(x)
            done.add(path.pop())
    for n in graph:
        walk(n)
    return bad


def owners(t):
    from .main import load
    from . import commands
    bad = []
    who = {k: collections.defaultdict(list) for k in ('저장소', '바깥', '명령')}
    for m in t['공용'] + t['모듈']:
        for s in m.get('저장소', []):
            read_only = isinstance(s, dict) and s.get('읽기만')
            for p in s['자리'] if isinstance(s, dict) else [s]:
                if not read_only:
                    who['저장소'][p].append(m['이름'])
        for k in ('바깥', '명령'):
            for x in m.get(k, []):
                who[k][x].append(m['이름'])
    for k, rows in who.items():
        bad += [f'5. {k} {x}의 주인이 둘 이상이다: {", ".join(ms)}' for x, ms in rows.items() if len(ms) > 1]
    guarded = [p for m in t['모듈'] for s in m['저장소'] if s.get('읽기만') for p in s['자리']]
    bad += [f'5. 읽기만 하는 {g}에 주인이 있다: {p}({", ".join(ms)})' for g in guarded for p, ms in who['저장소'].items() if g == p]
    for m in t['모듈']:
        c = commands if m['이름'] == 'cli' else load('app.' + m['이름'], 'commands')[0]
        if c:
            have, want = set(c.COMMANDS), set(m['명령'])
            bad += say("5", m["이름"], "목록의 명령이 commands.py에 없다", want - have) + say("5", m["이름"], "commands.py의 명령이 목록에 없다", have - want)
    return bad


def values(t):
    from .main import longest
    funcs, cmds, bad = {m['이름']: m['함수'] for m in t['모듈']}, {c for m in t['모듈'] for c in m['명령']}, []
    seen = collections.Counter(v['값'] for v in t['값'])
    fields = collections.Counter(c for v in t['값'] for c in v['칸'])
    bad += [f'6. 값 "{n}"이 두 번 적혔다' for n, k in seen.items() if k > 1] + [f'6. 칸 {c}이 두 값에 적혔다' for c, k in fields.items() if k > 1]
    for v in t['값']:
        n = v['값']
        if not isinstance(v['모듈'], str) or v['함수'] not in funcs.get(v['모듈'], []):
            bad.append(f'6. {n}: {v["모듈"]}.{v["함수"]}이 목록의 함수가 아니다')
        shown = [c for c in v['보이는곳'] if c != SCREEN]
        bad += [f'6. {n}: 보이는 곳 {c}이 어느 모듈의 명령도 아니다' for c in shown if c not in cmds]
        bad += [f'6. {n}: 시험 {s}이 시험묶음에 없다' for s in v['시험'] if s not in t['시험묶음']]
        if len(shown) > 1 and not v['시험'] and not v.get('까닭'):
            bad.append(f'6. {n}: {len(shown)}곳에 보이는데 시험도 까닭도 없다')
        bad += [f'6. {n}: 예외에 사용자의 말이 없다' for x in v['예외'] if not x.get('사용자말')]
    for name, rows in t['시험묶음'].items():
        for r in rows:
            words = r['명령'].split()
            if words[0] != 'poe' or not longest(words[1:], cmds):
                bad.append(f'6. 시험묶음 {name}: {r["명령"]}이 어느 모듈의 명령도 아니다')
    return bad


def _step(tp, name):
    """타입에서 칸 하나 안으로. 못 가면 None"""
    tp = next((a for a in typing.get_args(tp) if a is not type(None)), tp) if type(None) in typing.get_args(tp) else tp
    if dataclasses.is_dataclass(tp):
        return dto.fields(tp).get(name, (None, None))[1]
    return typing.get_args(tp)[1] if typing.get_origin(tp) is dict else None


def conditions(t):
    have, used, bad = _dtos(), set(), []
    for c in t['조건']:
        if c['자리'].startswith('인자'):
            continue
        cls, *steps = c['자리'].split('.')
        tp = have.get(cls)
        for s in steps:
            tp = tp and _step(tp, s)
        if tp is None:
            bad.append(f'7. 조건 "{c["조건"]}"의 자리 {c["자리"]}이 contracts.py에 없다')
        if cls == 'UserSetting' and steps:
            used.add(steps[0])
    left = set(dto.fields(contracts.UserSetting)) - used - {'v', 'name', 'purpose'}
    return bad + [f'7. UserSetting.{x}을 바꾸는 조건이 목록에 없다' for x in sorted(left)]


def guides(t):
    """모든 명령이 어느 장에 적혀 있고, 설명서에 적힌 명령과 선택(--…)이 모두 진짜인가"""
    from . import doc
    from .main import Parser, collect, longest
    cmds, broken = collect()
    said, bad = set(), []
    for page in ['README.md', *doc.pages().values()]:      # 있는 장만 본다. 올린 저장소에는 우리끼리 읽는 장이 없다(.gitattributes)
        for s in doc.spoken(place.read(page)):
            words = s.replace('"', ' ').replace(',', ' ').split()      # `poe usage top, slot`처럼 묶어 적은 것은 첫째만 본다
            if words[0].startswith('<'):
                continue
            name = longest(words, cmds)
            if not name:
                if not any(c.startswith(words[0] + ' ') for c in cmds) or len(words) > 1 and words[1] not in ('…', '<명령>'):
                    bad.append(f'8. {page}: poe {s}: 그런 명령이 없다')
                continue
            said.add(name)
            p = Parser(prog='poe', add_help=True)
            cmds[name].args(p)
            known = {*p._option_string_actions, '--json', '--direct'}
            bad += [f'8. {page}: poe {name}에 {o}가 없다' for o in re.findall(r'(?<!\S)--?[a-z][a-z-]*', s) if o not in known]
    return bad + ([] if broken else [f'8. 어느 장에도 없는 명령: poe {c}' for c in sorted(cmds.keys() - said)])


def problems():
    t = place.tools()
    for k in ('공용', '모듈', '시험묶음', '값', '조건'):
        place.part(k)
    return [b for look in (files, names, functions, links, owners, values, conditions, guides) for b in look(t)]
