"""코드 사본(poe copy): 담당이 돌고 있는 툴을 건드리지 않고 자기 코드를 고치는 자리(사용자 12-27 "바깥에 두고, 합칠 때 지운다").

사본은 git worktree이고 가지 이름은 copy/<담당>이다. 원래 폴더의 자리를 .copy에 적어 둔다(base.home이 읽는다).
함께 쓰는 것: 거래소 한도, 맥 Chrome 탭, PoB 엔진과 로그인, 위키(읽기만). 나머지 자동 저장은 만들 때 베낀 것을 쓴다. 게임 PC와 데몬은 사본에서 못 건드린다.
"""
import contextlib, os, shutil, subprocess, sys

from app import base
from app.base import ToolError

from . import gate, place

WHERE = place.HOME + '-copies'
# 원래 것을 함께 쓰거나, 크거나, 다시 만들 수 있는 것. 베끼지 않는다. 뒤의 줄은 옛 자리(바꾸는 날까지)
SKIP = {'limit', 'ratelimit.json', 'web','chrome_site_tab.json', 'daemon.sock', 'backup', 'deathcap', 'events', 'log', 'screen', 'content',
        'tree-runs', 'builds', 'treeshots', 'treeshots-view', 'evidence', 'temple_icons', 'tree-miss'}
GOT = ('app/gamedata/tables/', 'app/pc/windows/dcomp_lib/', 'helper/helper-settings/', 'app/cli/owners.json')      # 코드만 올린 저장소에서는 깃에 없다. 사본에 없으면 원래 폴더의 것을 베낀다
OURS = ('.copy', 'helper/helper-autosave/', 'pob-measure/engine.sock')      # 깃이 모르는 파일 가운데 사본에 저절로 생기는 것
OUTSIDE = {('daemon',), ('copy',), ('pc', 'say'), ('pc', 'resend'), ('pc', 'demo'), ('pc', 'off'), ('pc', 'install'), ('pc', 'rollback'), ('filter', 'install'), ('account', 'logout')}
WIKI_READ = {'tree', 'show', 'find', 'check'}
VALUE_MODS = {'engine', 'character', 'judge', 'craft', 'value', 'setting', 'gamedata', 'contracts'}


def guard(argv):
    """사본에서 부른 명령. 바깥에 닿는 것은 막고, 나머지는 어디의 자료를 쓰는지 알린다"""
    if not place.COPY or {'-h', '--help'} & set(argv):
        return
    if tuple(argv[:1]) in OUTSIDE or tuple(argv[:2]) in OUTSIDE or '--daemon' in argv or (tuple(argv[:2]) in {('filter', 'hide'), ('filter', 'unhide')} and '--install' in argv):
        raise ToolError('bad_input', f'코드 사본에서는 poe {" ".join(argv[:2])}{" --daemon" if "--daemon" in argv else " --install" if "--install" in argv else ""}을(를) 하지 않는다', f'원래 폴더({place.HOME})에서 부른다')
    if argv[0] == 'wiki' and argv[1:2] and argv[1] not in WIKI_READ:
        raise ToolError('bad_input', '위키는 원래 폴더의 것 하나다', f'고치기는 원래 폴더({place.HOME})에서 한다')
    if not os.environ.get('POE_COPY_SAID'):      # 무거운 명령은 CPU 묶음 안에서 다시 시작하므로 두 번 온다
        os.environ['POE_COPY_SAID'] = '1'
        print('(코드 사본: 장부, 창고, 상태, 캐릭터 파일은 이 사본의 것이다. 여기서 적은 것은 사본과 함께 지워진다)', file=sys.stderr)


def git(*a, at=None, ok=True):
    r = subprocess.run(['git', '-C', at or place.HOME, '-c', 'core.quotepath=off', *a], capture_output=True, text=True)
    if ok and r.returncode:
        raise ToolError('outside', f"git {' '.join(a[:2])} 실패: {(r.stderr or r.stdout).strip()[-600:]}")
    return r.stdout.rstrip('\n') if ok else r


def stop(why):
    return ToolError('bad_input', '멈춤: ' + why)


def path(owner):
    return os.path.join(WHERE, owner.replace(' ', '-'))


def branch(owner):
    return 'copy/' + owner.replace(' ', '-')


@contextlib.contextmanager
def lock():
    """사본을 만들고 합치고 지우는 일은 한 번에 하나씩"""
    with base.locked(os.path.join(place.HOME, '.git', 'poe2-copy'), 0):
        yield


def new(owner):
    at = path(owner)
    with lock():
        if os.path.exists(at):
            raise stop(f'이미 있다: {at}. 이어서 고치거나, 다 합쳤으면 도우미 구조가 지운다')
        os.makedirs(WHERE, exist_ok=True)
        git('worktree', 'add', '-q', '-b', branch(owner), at, 'HEAD')
        base.write(os.path.join(at, '.copy'), place.HOME + '\n')
        base.bring(os.path.join(place.HOME, 'helper', 'helper-autosave'), os.path.join(at, 'helper', 'helper-autosave'), SKIP)
        for g in GOT:
            src, dst = os.path.join(place.HOME, g), os.path.join(at, g)
            if os.path.exists(src) and not os.path.exists(dst):
                (shutil.copytree if g.endswith('/') else shutil.copy)(src, dst)
    dirty = [x for x in git('status', '--porcelain').splitlines() if not x.endswith(('wiki/wiki.json', 'wiki/my-build.json'))]
    return f'만들었다: {at}\n명령은 그 폴더에서 부른다. 고친 것은 거기서 커밋한다' + ('\n주의: 원래 폴더에 아직 커밋 안 한 변경이 있어 사본에는 안 들어갔다:\n' + '\n'.join(dirty) if dirty else '')


def left(at):
    """합치면 사라질 것: 커밋 안 한 변경과, 깃이 아예 무시하는 파일(폴더 맨 위에 둔 메모 따위)"""
    out = []
    for x in git('status', '--porcelain', '--ignored', at=at).splitlines():
        f = x[3:].strip('"')
        if not (x[:2] == '!!' and (f.startswith(OURS) or f in GOT or '__pycache__' in f or f.endswith(('.pyc', '.log', '.lock', '.prev')))):
            out.append(f)
    return out


def changed(at):
    return [f for f in git('diff', '--name-only', git('merge-base', 'HEAD', git('rev-parse', 'HEAD'), at=at), 'HEAD', at=at).splitlines() if f]


def strangers(files, owner):
    """담당이 고치는 모듈에 들지 않는 파일 -> [(파일, 그 담당)]"""
    from . import doccheck
    t = gate.table()
    if not t:
        return []
    out = []
    for f in files:
        h = doccheck.homes(f)
        r = gate.fixer(h[0], f, t) if h else '어느 모듈에도 없음'
        if r != gate.plain(owner):
            out.append((f, r))
    return out


def owners():
    return sorted(n for n in os.listdir(WHERE) if os.path.exists(os.path.join(WHERE, n, '.git'))) if os.path.isdir(WHERE) else []      # 깃 사본만. 보관해 둔 자료의 폴더는 뺀다


def state():
    L = []
    for s in owners():
        at = os.path.join(WHERE, s)
        n, behind, d = git('rev-list', '--count', f'HEAD..copy/{s}'), git('rev-list', '--count', f'copy/{s}..HEAD'), left(at)
        L.append(f'{s.replace("-", " ")}: 합칠 커밋 {n}개 · 원래 폴더보다 뒤진 커밋 {behind}개 · 커밋 안 한 파일 {len(d)}개 · {at}' + ''.join('\n  - ' + x for x in d[:10]))
        L += [f'  담당 밖의 파일: {f}({r})' for f, r in strangers(changed(at), s.replace('-', ' '))]
    return '\n'.join(L) or '사본 없음'


def _need(owner):
    at = path(owner)
    if not os.path.isdir(at):
        raise ToolError('not_found', f"그런 사본이 없다: {owner}. 있는 것: {', '.join(owners()) or '없음'}")
    d = left(at)
    if d:
        raise stop(f'{owner} 사본에 커밋하지 않은 것이 있다. 커밋하거나 옮기기 전에는 합치지도 지우지도 않는다.\n' + '\n'.join('- ' + x for x in d))
    return at


def _remove(owner, at):
    git('worktree', 'remove', '--force', at)      # 남은 변경이 없다고 본 뒤다. --force는 베껴 둔 자동 저장 때문에 준다
    git('branch', '-d', branch(owner))            # 안 합친 커밋이 있으면 깃이 거절한다


def targets(files):
    """바뀐 파일에 맞는 check 대상: 바뀐 모듈 + doc, 값 계산 관련 코드가 바뀌었으면 값 1회"""
    from . import doccheck
    from .main import MODULES
    valid = {m[4:] for m in MODULES} | {'cli', 'base'}
    mods, need_value = set(), False
    for f in files:
        hs = doccheck.homes(f)
        for h in hs:
            if h in valid:
                mods.add(h)
            if h in VALUE_MODS:
                need_value = True
            if h == 'contracts':
                mods.add('base')
    return ['doc', *sorted(mods), *(['값'] if need_value else [])]


def test(at, names):
    """합치는 기준: 사본의 코드로 바뀐 모듈의 check + doc (+ 값 계산 변경 시 값)"""
    env = {k: v for k, v in os.environ.items() if k not in ('POE_VAR', 'POE_SETTINGS', 'POE_MARKET')}
    r = subprocess.run([sys.executable, '-m', 'app.cli', 'check', *names], cwd=at, env=env, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr)[-6000:]


def merge(owner, allow=False):
    with lock():
        at, b, was = _need(owner), branch(owner), git('rev-parse', 'HEAD')
        if git('rev-list', '--count', f'HEAD..{b}') == '0':
            raise stop(f'{owner} 사본에 합칠 커밋이 없다. 지우려면 poe copy drop {owner}')
        if git('merge', '--no-edit', '-q', was, at=at, ok=False).returncode:      # 먼저 합친 다른 담당의 변경을 사본에 넣는다
            both = git('diff', '--name-only', '--diff-filter=U', at=at)
            git('merge', '--abort', at=at)
            raise stop(f'원래 폴더의 새 변경과 같은 곳을 고쳤다. 사본은 그대로 두었다. 담당이 사본에서 `git merge master`로 맞춘 뒤 다시 넘긴다.\n{both}')
        files = changed(at)
        odd = [x for x in strangers(files, owner) if not (x[0].startswith('docs/') and x[0].endswith('.md'))]      # 설명서는 그 일의 담당이 함께 고친다
        if odd and not allow:
            raise stop('담당 밖의 파일을 고쳤다. 내용을 보고 괜찮으면 --allow를 붙인다.\n' + '\n'.join(f'- {f} (고치는 담당 {r})' for f, r in odd))
        tip = git('rev-parse', b)
        checks = targets(files)
        code, tail = test(at, checks)
        if code:
            raise stop(f'poe check {" ".join(checks)}가 지나가지 않았다. 원래 폴더와 사본은 그대로다.\n' + tail)
        _need(owner)                                                   # 시험하는 사이에 사본이나 원래 폴더가 바뀌지 않았나
        if (git('rev-parse', 'HEAD'), git('rev-parse', b)) != (was, tip):
            raise stop('시험하는 사이에 원래 폴더나 사본에 새 커밋이 생겼다. 다시 부른다')
        git('merge', '--ff-only', '-q', b)
        _remove(owner, at)
    return f'합치고 사본을 지웠다: {owner} · 파일 {len(files)}개 · 확인: {" ".join(checks)}\n' + '\n'.join('- ' + f for f in files) + \
        '\n데몬이 쓰는 코드가 바뀌었으면 poe daemon restart(게임 중에도 된다). 그 뒤 poe check 값 --only 데몬 으로 대표 1건 데몬 일치를 본다'


def drop(owner):
    with lock():
        at = _need(owner)
        n = git('log', '--oneline', f'HEAD..{branch(owner)}')
        if n:
            raise stop(f'{owner} 사본에 안 합친 커밋이 있어 지우지 않는다.\n{n}')
        _remove(owner, at)
    return f'지웠다: {at}'


def args(p):
    p.add_argument('action', choices=['new', 'list', 'merge', 'drop'], help='만들기, 보기, 합치고 지우기, 합치지 않고 지우기')
    p.add_argument('owner', nargs='*', help='담당. 안 적으면 이 대화의 담당')
    p.add_argument('--allow', action='store_true', help='담당 밖의 파일을 고친 것도 합친다')


def run(a):
    if a.action == 'list':
        return state()
    owner = ' '.join(a.owner) or gate.me()
    if not owner:
        raise ToolError('bad_input', '담당 이름을 적는다. 예: poe copy new 장비')
    if a.action == 'new':
        return new(owner)
    t = gate.table()
    if t and (t['roles'].get(gate.me()) or {}).get('all') is not True:
        raise ToolError('bad_input', f"합치기와 지우기는 도우미 구조가 한다. 받는 곳: {gate.address('도우미 구조', t)}")
    return merge(owner, a.allow) if a.action == 'merge' else drop(owner)
