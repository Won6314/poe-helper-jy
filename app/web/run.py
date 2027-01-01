"""웹 화면을 켜고 끈다. 이 컴퓨터에서 돈다.

켜는 차례: 자료를 helper-autosave/web/에 베낀다 → 전용 네트워크와 도커를 띄운다 → 바깥에서 그 도커의 사설망 길을 막는다 → 안의 서버(server.py)가 막힌 것을 보고서야 연다.
도커와 주고받는 것은 web/talk/의 두 파일이다: password(이쪽이 쓰고 서버가 읽자마자 지운다), state.json(서버가 쓴다).
도중에 멈추면 도커, 네트워크, 베낀 자료를 모두 치운다. 저절로 꺼진 뒤 남은 것은 다음에 부른 start, stop, status가 치운다.
"""
import contextlib, hashlib, ipaddress, json, os, secrets, shutil, subprocess, time
from dataclasses import replace

from app import base, market, setting
from app.base import ToolError, dto
from app.contracts import ToolStatus, WebState
from app.web.server import PORT, WALLS

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, 'config.json'), encoding='utf-8') as _f:
    _WC = json.load(_f)

NAME = _WC['name']
FIRST_NET, NETS = ipaddress.ip_network(_WC['first_net']), _WC['nets']
LETTERS = 'abcdefghjkmnpqrstuvwxyz23456789'      # 헷갈리는 l, i, o, 0, 1은 뺀다
MAX_HOURS = _WC['max_hours']
OPEN_SEC = _WC['open_sec']
OFF = WebState(v=1, on=False, already=False, tunnel=False, url=None, until=None, entered_at=None, password=None)
# 자동 저장에서 안 베끼는 것: 화면이 안 쓰는 것, 큰 것, 따로 붙이는 것(limit). 뒤의 줄은 옛 자리
SKIP = {'craft', 'revcraft', 'craftgoal', 'content*', 'expedition', 'evidence', 'backup', 'events', 'log', 'deathcap', 'screen', 'share', 'web', 'advisor.json', 'chrome_site_tab.json',
        'ratelimit.*', 'limit', 'arch-*', 'marketwin*', 'pc-check', 'gear', 'ledger', 'ledger_sales.json',
        'tree-runs', 'builds', 'treeshots', 'treeshots-view', 'temple_icons', 'tree-miss'}


# ---- 도커 ----

def _docker(*args, text=None, timeout=60, ok=True):
    try:
        r = subprocess.run(['docker', *args], input=text, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise ToolError('not_set', '도커가 없다', 'poe doc 구축의 프로그램 표를 보고 도커를 깐다') from None
    except subprocess.TimeoutExpired:
        raise ToolError('outside', f'도커가 {timeout}초 안에 답하지 않는다(docker {args[0]})') from None
    if ok and r.returncode:
        raise ToolError('outside', f'docker {args[0]} 실패: {r.stderr.strip()[-400:]}', '도커가 켜져 있고 이 사용자가 쓸 수 있는지 본다: docker ps')
    return r.stdout.strip() if ok else r


def _folder():
    return os.path.abspath(base.var('web'))


def _owner():
    """돌고 있는 웹 화면이 쓰는 베낀 자료의 폴더 | None"""
    return _docker('ps', '--filter', f'name=^{NAME}$', '--filter', f'label={NAME}', '--format', f'{{{{.Label "{NAME}"}}}}') or None


@contextlib.contextmanager
def _turn():
    """켜고 끄는 일은 한 번에 하나씩. 다른 폴더(코드 사본)에서 켠 것은 건드리지 않는다 -> 켜져 있나"""
    try:
        lock = base.locked(_folder(), 0)
        lock.__enter__()
    except ToolError:
        raise ToolError('busy', '웹 화면을 켜거나 끄는 중이다', '잠시 뒤 poe web status') from None
    try:
        at = _owner()
        if at and at != _folder():
            raise ToolError('busy', f'다른 폴더에서 켠 웹 화면이 돌고 있다: {at}', '그것을 켠 폴더에서 poe web stop')
        yield bool(at)
    finally:
        lock.__exit__(None, None, None)


def _clean():
    for x in _docker('ps', '-aq', '--filter', f'label={NAME}').split():
        _docker('rm', '-f', x, ok=False)
    for x in _docker('network', 'ls', '-q', '--filter', f'label={NAME}').split():
        _docker('network', 'rm', x)
    shutil.rmtree(_folder(), ignore_errors=True)
    if os.path.exists(_folder()):
        raise ToolError('outside', f'베낀 자료를 다 못 지웠다: {_folder()}')


def _image():
    with open(os.path.join(HERE, 'Dockerfile'), encoding='utf-8') as f:
        text = f.read()
    name = f'{NAME}:{hashlib.sha256(text.encode()).hexdigest()[:12]}'
    if _docker('image', 'inspect', name, ok=False).returncode:
        _docker('build', '-q', '-t', name, '-', text=text, timeout=900)
        for old in _docker('image', 'ls', NAME, '--format', '{{.Repository}}:{{.Tag}}').split():
            if old != name:
                _docker('image', 'rm', old, ok=False)
    return name


def _network():
    """전용 네트워크를 만든다 -> 게이트웨이"""
    for i in range(NETS):
        net = ipaddress.ip_network((int(FIRST_NET.network_address) + i * FIRST_NET.num_addresses, FIRST_NET.prefixlen))
        r = _docker('network', 'create', '--label', NAME, '--subnet', str(net), '--gateway', str(net[1]), NAME, ok=False)
        if not r.returncode:
            return str(net[1])
        if 'overlap' not in r.stderr.lower() and 'conflict' not in r.stderr.lower():
            raise ToolError('outside', f'도커 네트워크를 못 만들었다: {r.stderr.strip()[-300:]}')
    raise ToolError('outside', f'도커 네트워크에 쓸 빈 대역이 없다({FIRST_NET}부터 {NETS}개를 봤다)')


def _mine():
    """이 컴퓨터가 직접 가진 공인 주소. 사설망만 막으면 이 길로 이 컴퓨터에 닿을 수 있다"""
    r = subprocess.run(['hostname', '-I'], capture_output=True, text=True)
    return [f'{x}/32' for x in r.stdout.split() if '.' in x and ipaddress.ip_address(x).is_global]


def _wall(image, gateway, mine, local):
    """도커의 네트워크 안에 들어가 사설망으로 가는 길을 막는다. 안의 서버에는 길을 바꿀 권한이 없다.
    게이트웨이(이 컴퓨터)는 길이 아니라 규칙으로 막는다. 길로 막으면 이 컴퓨터가 도커의 자리를 묻는 말(ARP)에도 답하지 못해 몇십 초 뒤부터 터널이 끊겼다 붙었다 한다(12-29에 견줌). 132와 136은 SCTP와 UDP-Lite.
    local(--no-tunnel)이면 이 컴퓨터의 물음이 게이트웨이 주소로 들어오므로, 서버의 포트에서 나가는 답만 그리로 보낸다. 터널로 켤 때는 넣지 않는다"""
    do = 'set -e; g=$1; p=$2; shift 2; for x in tcp udp icmp 132 136; do ip rule add pref 200 to "$g/32" ipproto "$x" unreachable; done; '
    if local:
        do += 'ip route add "$g/32" dev eth0 table 100; ip rule add pref 100 to "$g/32" ipproto tcp sport "$p" table 100; '
    do += 'for n in "$@"; do ip route add unreachable "$n"; done'
    _docker('run', '--rm', '--label', NAME, '--network', f'container:{NAME}', '--read-only', '--cap-drop', 'ALL', '--cap-add', 'NET_ADMIN', '--user', '0', image,
            'sh', '-c', do, 'sh', gateway, str(PORT), *WALLS, *mine)


# ---- 베끼기 ----

def _copy(top):
    """도커에 붙일 것을 한 자리에 베낀다: 코드, 자동 저장, 설정"""
    os.makedirs(top, mode=0o700)
    code = os.path.join(base.ROOT, 'app')

    def left(d, names):
        where = os.path.relpath(d, code)
        return [n for n in names if n in ('samples', 'saved', '__pycache__') or where == 'cli' and n == 'owners.json' or where == 'setting' and n.startswith('setting-')]
    shutil.copytree(code, os.path.join(top, 'app'), ignore=left)
    base.bring(base.var(), os.path.join(top, 'data'), SKIP)
    with open(os.path.join(code, 'base', 'config-blank.json'), encoding='utf-8') as f:
        blank = json.load(f)
    blank.pop('_뜻', None)
    mine = base.config()
    base.write(os.path.join(top, 'settings', 'config.json'), json.dumps({**blank, 'league': mine.league, 'character': mine.character, 'account': mine.account}, ensure_ascii=False, indent=1))
    default_setting = base.config().default_setting
    base.write(os.path.join(top, 'settings', f'setting-{default_setting}.json'), dto.dump(setting.get(default_setting)))
    os.makedirs(os.path.join(top, 'talk'), mode=0o700)


def _limit():
    """거래소 한도 기록의 폴더. 원래 폴더가 아직 옛 자리를 쓰는 사본에서는 그 순간의 것을 사본에 베껴 쓴다(원래 폴더의 자동 저장을 통째로 붙이지 않는다)"""
    at = market.limit_folder()
    if os.path.basename(at) == 'limit':
        return at
    mine = base.var('limit', 'ratelimit.json')
    with contextlib.suppress(FileNotFoundError):
        shutil.copy(os.path.join(at, 'ratelimit.json'), mine)
    return os.path.dirname(mine)


def _give_password(top):
    """비밀번호를 내어 파일로 넘긴다. 명령줄과 기록에는 남기지 않는다"""
    word, path = ''.join(secrets.choice(LETTERS) for _ in range(8)), os.path.join(top, 'talk', 'password')
    with open(os.open(path + '.new', os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), 'w') as f:
        f.write(word)
    os.replace(path + '.new', path)
    return word


# ---- 띄우기 ----

def _mounts(top, local):
    """[(이 컴퓨터의 자리, 도커 안의 자리, 읽기만)]. 쓰기로 붙이는 것은 베낀 자료, talk, 한도 기록뿐이다"""
    pob, tools = base.pob(), os.environ.get('POE_LUA_TOOLS') or base.home('pob-engine', 'lua-tools')
    if not os.path.exists(os.path.join(pob, 'v', 'bin', 'python')):
        raise ToolError('not_set', f'PoB 엔진이 없다: {pob}', f'{base.home(base.host.SETUP)}를 한 번 실행한다')
    rows = [(os.path.join(top, 'app'), '/app/app', True), (os.path.join(top, 'settings'), '/app/helper/helper-settings', True),
            *((os.path.join(pob, x), f'/app/pob/{x}', True) for x in ('run', 'v', 'repo/.git/HEAD', 'tree_ids.json')),
            (os.path.join(top, 'data'), '/app/data', False), (os.path.join(top, 'talk'), '/app/talk', False), (_limit(), '/app/helper/helper-autosave/limit', False)]
    if os.path.isdir(tools):
        rows.append((tools, '/app/lua-tools', True))
    if not local:
        tunnel = shutil.which('cloudflared')
        if not tunnel:
            raise ToolError('not_set', 'cloudflared가 없다', 'poe doc 구축의 프로그램 표를 보고 깐다')
        rows.append((tunnel, '/usr/local/bin/cloudflared', True))
    return rows


def _run(image, top, hours, port, mine, mounts):
    uid, gid = os.getuid(), os.getgid()
    own = f'rw,nosuid,nodev,noexec,size=16m,uid={uid},gid={gid},mode=700'
    env = {'POE_VAR': '/app/data', 'POE_SETTINGS': '/app/helper/helper-settings', 'POB_DIR': '/app/pob', 'POE_ACCOUNT': '/app/login', 'POE_LUA_TOOLS': '/app/lua-tools', 'POE_SESSION': '웹', 'POE_MARKET': 'kakao',      # 로그인하기 전의 매물 찾기. 화면의 로그인이 끝까지 되는 것을 확인하면 뺀다(12-30)
           'HOME': '/tmp', 'PYTHONPYCACHEPREFIX': '/tmp/pyc', 'POE_WEB_HOURS': f'{hours:g}', 'POE_WEB_WALLS': ' '.join(mine), 'POE_WEB_LOCAL': f'http://127.0.0.1:{port}' if port else ''}
    _docker('run', '-d', '--rm', '--init', '--name', NAME, '--label', f'{NAME}={top}', '--network', NAME, '--dns', '1.1.1.1', '--dns', '8.8.8.8',
            '--sysctl', 'net.ipv6.conf.all.disable_ipv6=1', *(('--sysctl', 'net.ipv4.conf.all.rp_filter=0', '--sysctl', 'net.ipv4.conf.default.rp_filter=0') if port else ()),
            '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--pids-limit', '1024', '--cpus', str(min(8, os.cpu_count() or 1)), '--memory', '8g', '--memory-swap', '8g',
            '--log-driver', 'json-file', '--log-opt', 'max-size=1m', '-u', f'{uid}:{gid}',
            '--tmpfs', '/tmp:rw,nosuid,nodev,noexec,size=1g,mode=1777', '--tmpfs', f'/run/user/{uid}:{own}', '--tmpfs', f'/app/login:{own}',      # 엔진의 소켓, 로그인. 끄면 사라진다
            *(('-p', f'127.0.0.1:{port}:{PORT}') if port else ()), *(x for k, v in env.items() for x in ('-e', f'{k}={v}')),
            *(x for src, dst, ro in mounts for x in ('--mount', f'type=bind,src={os.path.realpath(src)},dst={dst}' + (',readonly' if ro else ''))),
            image, 'python3', '-W', 'ignore::RuntimeWarning:runpy', '-m', 'app.web.server')      # app.web이 server를 먼저 부른다는 경고. 해가 없다


def _said(top):
    try:
        with open(os.path.join(top, 'talk', 'state.json'), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def _state(top):
    s = _said(top)
    return replace(OFF, on=True, tunnel=bool(s.get('tunnel')), url=s.get('url'), until=s.get('until'), entered_at=s.get('entered_at'))


def _opened(top):
    """서버가 열었다고 할 때까지 기다린다"""
    end = time.time() + OPEN_SEC
    while time.time() < end:
        s = _said(top)
        if s.get('stage') == '켜짐':
            return
        if s.get('stage') == '끝남' or not _owner():
            raise ToolError('outside', '웹 화면이 켜지다 꺼졌다: ' + (_said(top).get('why') or '까닭을 못 남겼다'))
        time.sleep(0.2)
    raise ToolError('outside', f'웹 화면이 {OPEN_SEC}초 안에 안 켜졌다')


# ---- 밖에서 부르는 것 ----

def start(hours: float = 4, port: int | None = None) -> WebState:
    """port를 주면 밖에 열지 않고 127.0.0.1의 그 포트에만 연다(시험)"""
    if base.host.WINDOWS:
        raise ToolError('not_set', '피시방용 웹 화면은 윈도우에 깐 도우미에서는 못 켠다. 우분투에 깐 도우미에서만 된다')
    if not 0 < hours <= MAX_HOURS:
        raise ToolError('bad_input', f'켜 둘 시간은 0보다 크고 {MAX_HOURS}시간까지다: {hours:g}')
    if port is not None and not 1024 <= port <= 65535:
        raise ToolError('bad_input', f'포트는 1024~65535다: {port}')
    with _turn() as on:
        top = _folder()
        if on:
            return replace(_state(top), already=True)
        _clean()
        try:
            mounts, image, mine = _mounts(top, bool(port)), _image(), _mine()
            _copy(top)
            word, gateway = _give_password(top), _network()
            _run(image, top, hours, port, mine, mounts)
            _wall(image, gateway, mine, bool(port))
            _opened(top)
        except BaseException:
            _clean()
            raise
        base.log('web', 'start', hours=hours, tunnel=not port)
        return replace(_state(top), password=word)


def stop() -> WebState:
    with _turn():
        _clean()
    return OFF


def status() -> WebState:
    with _turn() as on:
        if on:
            return _state(_folder())
        _clean()
    return OFF


def password() -> WebState:
    """새 비밀번호. 앞의 비밀번호와 앞서 들어온 브라우저는 못 쓰게 된다"""
    with _turn() as on:
        if not on:
            raise ToolError('not_set', '웹 화면이 꺼져 있다', 'poe web start')
        top = _folder()
        word, end = _give_password(top), time.time() + 10
        while os.path.exists(os.path.join(top, 'talk', 'password')):      # 서버가 읽으면 지운다
            if time.time() > end:
                raise ToolError('outside', '웹 화면이 새 비밀번호를 받지 않는다', 'poe web stop 뒤 다시 켠다')
            time.sleep(0.1)
        return replace(_state(top), password=word, entered_at=None)


def health() -> ToolStatus:
    if not shutil.which('docker'):
        return ToolStatus('web', True, '도커가 없어 못 켠다. 피시방용 화면을 안 쓰면 괜찮다', None)
    on = _docker('ps', '-q', '--filter', f'name=^{NAME}$', '--filter', f'label={NAME}', timeout=10, ok=False).stdout.strip()
    return ToolStatus('web', True, '피시방용 화면이 켜져 있다' if on else '피시방용 화면은 꺼져 있다', None)
