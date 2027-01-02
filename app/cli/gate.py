"""대화마다 맡은 명령만 쓰게 한다.

1. 담당표(사용자 12-26): 담당이 아닌 대화가 부르면 돌리지 않고 보낼 곳과 채울 양식을 보인다. 표가 없으면 아무도 안 막는다.
   담당이 관리 TF에 없거나 부른 대화의 역할을 모르면(데몬, 예약 실행, 다른 일을 하는 대화) 그대로 돌린다.
   사용자가 그 대화에 직접 시킨 일은 명령 끝에 --direct "사용자 말"을 붙인다.
2. 제작 담당의 매물 찾기 제한(사용자 12-25): 제작 계획이 낸 검색문과 글자까지 같은 find만 통과한다. --direct로도 안 풀린다.

누구인지는 이 명령을 띄운 프로세스로 보고, 역할은 관리 TF 명단과 작업 브랜치로 정한다. /clear로 번호가 바뀌어도 따라간다.
"""
import fnmatch, json, os, re, shlex, sys

from app import base
from app.base import ToolError
from app.base.who import OWNERS, caller, conversation, head, latest

from . import place

CRAFT = '제작'


def _json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def table():
    return _json(OWNERS)


def _tf(t):
    return _json(os.path.join(head(), 'tf', t['tf'], 'tf.json')) if head() else {}


def plain(name):
    """같은 일을 여럿이 맡으면 '장비', '장비 2'처럼 번호를 붙인다. 번호를 뗀 담당 이름"""
    return re.sub(r'\s+\d+$', '', name or '') or None


def role(cid, t, seen=()):
    """대화 번호 -> 역할. 관리자는 표의 manager, 구성원은 명단의 역할, 명단에 없으면 작업 브랜치로. 모르면 None"""
    if not cid or cid in seen:
        return None
    tf = _tf(t)
    if (tf.get('manager') or {}).get('id') == cid:
        return next((r for r, x in t['roles'].items() if x.get('manager')), None)
    for m in tf.get('members', []):
        if m.get('id') == cid and not m.get('removed_at'):
            return plain(m.get('role'))
    c = conversation(cid)
    if c.get('branch'):
        return next((r for r, x in t['roles'].items() if c['branch'] in x.get('branches', [])), None)
    return role(c.get('cleared'), t, (*seen, cid))


def me():
    t = table()
    return role(caller(), t) if t else None


def _where(cid, host='claude'):
    """claude 대화는 떠 있으면 uds, 꺼져 있으면 claude:<번호>(보내면 깨어난다). 그 밖의 호스트(antigravity·codex)는 <host>:<번호>"""
    host = host or conversation(cid).get('host') or 'claude'
    if host != 'claude':
        return f'{host}:{cid}'
    pid = conversation(cid).get('pid')
    try:
        with open(f'/proc/{pid}/comm') as f:
            up = f.read().strip() == 'claude' and latest().get(pid) == cid
    except OSError:
        up = False
    sock = f'/run/user/{os.getuid()}/cc-socks/{pid}.sock'
    return 'uds:' + sock if up and os.path.exists(sock) else 'claude:' + cid


def address(name, t):
    """역할 -> 메시지를 받을 주소. 여럿이 맡으면 켜져 있는 대화부터 모두. 명단에 없으면 None"""
    tf = _tf(t)
    if t['roles'].get(name, {}).get('manager'):
        m = tf.get('manager') or {}
        who = [(m.get('id'), m.get('host'))]
    else:
        who = [(m.get('id'), m.get('host')) for m in tf.get('members', []) if plain(m.get('role')) == name and not m.get('removed_at')]
    return ' 또는 '.join(sorted((_where(i, h) for i, h in who if i), key=lambda a: not a.startswith('uds:'))) or None


def tool(argv, t):
    """부른 명령에 맞는 표의 줄. 없으면 None(누구나)"""
    for x in t['tools']:
        cmd = x['cmd'].split()
        if argv[:len(cmd)] == cmd and ('any' not in x or set(x['any']) & set(argv)) and ('has' not in x or x['has'] in argv):
            return None if x.get('free') and set(x['free']) <= set(argv) else x
    return None


def searches(argv):
    """거래소에서 새로 찾는 명령인가"""
    if argv[0] == 'watch':
        return '--flow' not in argv      # --json도 거래소에서 다시 받는다
    return argv[0] == 'find' and '--list' not in argv or argv[:2] == ['craft', 'scan'] or argv[0] == 'craft' and '--fill' in argv


def planned(argv):
    """저장된 제작 계획이 낸 검색문과 글자까지 같은가"""
    from .main import load
    craft, _ = load('app.craft')
    given = getattr(craft, 'searches', None)
    return bool(given) and any(shlex.split(c)[1:] == argv for c in given())


def _form(x, t):
    f = t['forms'][x.get('form', '기본')]
    return [f'{k}:\n' + '\n'.join(f'- {v}: ' if k == '맡길 때' else f'- {v}' for v in f[k]) for k in ('맡길 때', '돌려줄 때')]


def check(argv, direct, t, mine):
    if mine == CRAFT and searches(argv) and not (argv[0] == 'find' and planned(argv)):
        base.log('cli', 'search_gate', argv=shlex.join(argv))
        raise ToolError('bad_input', '거절: 제작 담당 대화는 매물을 직접 찾을 수 없다(사용자 12-25). poe craft goal <목표>가 낸 검색문만 글자 그대로 돌리고 '
                        'poe craft next로 판정한다. 계획에 없는 것은 손으로 찾지 말고 사용자에게 한 줄로 말한다.')
    x = tool(argv, t)
    if not x or mine is None or mine in (x['owner'], *x.get('also', [])) or t['roles'].get(mine, {}).get('all'):
        return
    to = address(x['owner'], t)
    if not to:
        print(f"('{x['owner']}' 담당이 아직 없어 그대로 실행한다)", file=sys.stderr)
        return
    base.log('cli', 'owner_gate', role=mine, owner=x['owner'], tool=x['name'], argv=shlex.join(argv), direct=direct)
    if not direct:
        ask, back = _form(x, t)
        raise ToolError('bad_input', f"실행하지 않음: {x['name']}는 '{x['owner']}' 담당의 일이다(이 대화는 '{mine}').\n"
                        f'아래를 채워 SendMessage로 보낸다. 받는 곳: {to}\n\n{ask}\n{back}\n\n'
                        '사용자가 이 대화에 직접 시킨 일이면 같은 명령 끝에 --direct "사용자 말"을 붙인다.')


def enter(argv):
    """--direct "사용자 말"을 떼어 내고 담당을 본다. -> 남은 인자. 이 검사가 고장 나도 명령은 돈다"""
    direct = None
    if '--direct' in argv:
        i = argv.index('--direct')
        direct = ' '.join(argv[i + 1:i + 2]).strip()
        if not direct or direct.startswith('--'):
            raise ToolError('bad_input', '--direct 뒤에 사용자가 한 말을 적는다. 예: --direct "반지 찾아봐"')
        argv = argv[:i] + argv[i + 2:]
    t = table()
    if t and argv:
        try:
            check(argv, direct, t, role(caller(), t))
        except ToolError:
            raise
        except Exception as e:
            print(f'(담당 확인을 못 해 그대로 실행한다: {type(e).__name__} {e})', file=sys.stderr)
    return argv


def fixer(module, file, t):
    """모듈(과 파일) -> 그 코드를 고치는 담당. 한 모듈을 둘이 나누면 표에 파일 이름으로 적는다"""
    f = t['고치는 곳']
    rows = [(len(p), r) for r, ps in f.items() if r != '나머지' for p in ps if p == module or fnmatch.fnmatchcase(file, p)]
    return max(rows)[1] if rows else f['나머지']


def who_fixes(file):
    from . import doccheck
    if os.path.isabs(os.path.expanduser(file)) or not os.path.exists(os.path.join(place.ROOT, file)):
        file = os.path.relpath(os.path.abspath(os.path.expanduser(file)), place.ROOT)
    h = doccheck.homes(file)
    if not h:
        raise ToolError('not_found', f'{file}: 어느 모듈에도 없다. 저장소 자리부터 적었는지 본다(예: app/market/__init__.py)')
    t = table()
    if not t:
        return f"{file}: '{h[0]}' · 담당을 나누지 않았다"
    r = fixer(h[0], file, t)
    to = address(r, t)
    return f"{file}: '{h[0]}' · 고치는 담당 {r}" + (f' · {to}' if to else '')


def who():
    """이 대화의 담당, 읽을 설명서, 명령마다의 담당"""
    t = table()
    if not t:
        return '담당을 나누지 않았다. 첫 장(poe doc)을 읽고 할 일의 장을 골라 읽는다.'
    mine = me()
    x = t['roles'].get(mine)
    L = [f"이 대화의 담당: {mine or '없음'}" + ('' if x or not mine else ' (맡은 명령 없음)'), '읽을 설명서(처음부터 끝까지):']
    L += ['- ' + os.path.join(place.ROOT, p) for p in (x or {'read': [place.FIRST]})['read']]
    if not mine:
        L.append('- 할 일에 맞는 담당의 설명서: ' + ' '.join(sorted({p for r in t['roles'].values() for p in r['read']} - {place.FIRST})))
    if mine:
        f = t['고치는 곳']
        fixes = '다른 담당이 없는 모든 모듈과 함께 쓰는 바탕' if mine == f['나머지'] else ', '.join(f.get(mine, [])) or '없음'
        L += ['', f'코드를 고치는 모듈: {fixes} (파일마다의 담당은 poe who <파일>)']
    L += ['', '명령마다의 담당:']
    for y in t['tools']:
        ok = mine is None or mine in (y['owner'], *y.get('also', [])) or (x or {}).get('all')
        to = address(y['owner'], t)
        L.append(f"- {y['name']}: {y['owner']}" + (f" (함께 씀: {', '.join(y['also'])})" if y.get('also') else '')
                 + (' → 내가 씀' if ok else f' → 맡긴다: {to}' if to else ' → 담당이 아직 없어 누구나'))
    return '\n'.join(L + ['표에 없는 명령(find, share, swap, compare, judge, price, 위키 읽기, 장부 보기 등)은 누구나 쓴다.'])
