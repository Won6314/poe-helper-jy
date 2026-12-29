"""PoB 계정 로그인을 갖고, 로그인한 PoB를 빌려준다. 재지 않고, 거래소에 무엇을 물을지는 빌린 쪽이 정한다.

PoB는 worker.py가 따로 띄운다(엔진 폴더의 파이썬이 있어야 하고, PoB가 작업 폴더를 바꾸기 때문이다). 여기서는 띄우고, 묻고, 상태를 읽는다.
"""
import contextlib, datetime, json, os, re, signal, socket, subprocess, time, urllib.parse
from app import base
from app.base import ToolError
from app.contracts import LoginState, ReceivedBuild, ToolStatus

DIR = os.environ.get("POE_ACCOUNT") or base.home("pob-engine", "account")      # 원래 폴더의 옛 툴과 같은 로그인, 같은 잠금을 쓴다. 웹 화면(app/web)의 도커 안에서는 끄면 사라지는 자리다
TOOLS = os.path.join(os.environ.get("POE_LUA_TOOLS") or base.home("pob-engine", "lua-tools"), "usr")
ENGINE = base.pob()

LOGIN = 'poe account login'
KST = datetime.timezone(datetime.timedelta(hours=9))


def _iso(t):
    return datetime.datetime.fromtimestamp(t, KST).isoformat(timespec='seconds')


class _Worker:
    def __init__(self, mode):
        try:
            self.p = subprocess.Popen([ENGINE + '/v/bin/python', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'worker.py'), mode, ENGINE, TOOLS, DIR],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8', start_new_session=True)
        except OSError as e:
            raise ToolError('engine', f'PoB 엔진의 파이썬이 없다: {e.filename}', 'setup.sh') from None

    def answer(self):
        r = json.loads(self.p.stdout.readline() or '{"error": {"code": "engine", "say": "PoB가 도중에 꺼졌다"}}')
        if 'error' in r:
            raise ToolError(**r['error'])
        return r['ok']

    def ask(self, do, *args):
        try:
            self.p.stdin.write(json.dumps({'do': do, 'args': args}, ensure_ascii=False) + '\n')
            self.p.stdin.flush()
        except (OSError, ValueError):
            raise ToolError('engine', '빌린 PoB가 이미 꺼졌다') from None
        return self.answer()

    def close(self):
        """죽이지 않는다. 새로 받은 출입증을 저장하는 도중이면 로그인을 잃는다"""
        with contextlib.suppress(OSError):
            self.p.stdin.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.p.wait(5)
        self.p.stdout.close()


class LoggedPob:
    """빌린 PoB. with 안에서만 산다. search와 fetch는 요청 하나를 한 번 보내고 {'status', 'headers', 'body'}를 준다. 429와 400도 그대로 준다"""
    def __init__(self, worker):
        self._worker = worker

    def search(self, body: dict) -> dict:
        return self._worker.ask('search', base.config().league, body)

    def fetch(self, ids: list[str], query_id: str) -> dict:
        if not 1 <= len(ids) <= 10:
            raise ToolError('bad_input', f'매물 번호는 한 번에 1~10개다(준 것 {len(ids)}개)')
        return self._worker.ask('fetch', list(ids), query_id)

    def save(self, name: str) -> str:
        return self._worker.ask('save', name)['xml']


@contextlib.contextmanager
def open_pob():
    w = _Worker('open')
    try:
        w.answer()
        yield LoggedPob(w)
    finally:
        w.close()


def character(name: str) -> ReceivedBuild:
    with open_pob() as p:
        return ReceivedBuild(account=None, affinity_items=None, taken_at=_iso(time.time()), **p._worker.ask('save', name))


# ---- 로그인 ----

def _saved():
    try:
        with open(DIR + '/status.json', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def _waiting(s):
    """기다리는 로그인 프로세스가 살아 있나"""
    if s.get('state') != '기다림' or s['until'] < time.time():
        return False
    try:
        os.kill(s['pid'], 0)
        return True
    except ProcessLookupError:
        return False


def status() -> LoginState:
    s = _saved()
    try:
        with open(DIR + '/Settings.xml', encoding='utf-8') as f:
            x = f.read()
        changed = os.path.getmtime(DIR + '/Settings.xml')
    except FileNotFoundError:
        x, changed = '', 0
    on = re.search(r'\blastRefreshToken="[^"]+"', x)
    t = re.search(r'\btokenExpiry="(\d+)"', x)
    names = tuple(c['name'] for c in s.get('characters', []))
    if _waiting(s):
        return LoginState(1, '기다림', _iso(s['until']), s.get('url'), names)
    if on and not (s.get('refused') and s['at'] > changed):
        return LoginState(1, '됨', _iso(int(t[1])) if t else None, None, names)
    return LoginState(1, '풀림' if on or s.get('why') == '로그인이 풀렸다' else '없음', None, None, names)


def login() -> LoginState:
    s = _saved()
    if _waiting(s):                                  # 앞서 만든 주소를 버리고 새로 만든다
        with contextlib.suppress(ProcessLookupError):
            os.killpg(s['pid'], signal.SIGTERM)
    _Worker('login').answer()                        # 주소가 나오면 돌아온다. 프로세스는 남아 답을 기다린다
    return status()


def give(url: str) -> LoginState:
    s = _saved()
    if not _waiting(s):
        raise ToolError('bad_input', '기다리는 로그인이 없다(시간이 지났거나 이미 끝났다)', LOGIN)
    m = re.search(r'(?:http://)?localhost:(\d+)(/?\?\S+)', url.strip())
    if not m or not re.search(r'[?&](code|error)=', m[2]):
        raise ToolError('bad_input', 'http://localhost:… 로 시작하고 code=가 든 주소가 아니다. 주소창의 주소를 끝까지 복사한다')
    if int(m[1]) != s['port']:
        raise ToolError('bad_input', '지금 기다리는 로그인의 주소가 아니다. 가장 최근에 만든 주소로 다시 허락한다')
    try:
        with socket.create_connection(('127.0.0.1', s['port']), 10) as c:
            c.sendall(b'GET /' + m[2].lstrip('/').encode('ascii', 'ignore') + b' HTTP/1.1\r\n')
            c.shutdown(socket.SHUT_WR)               # 먼저 닫아야 PoB의 포트가 1분 동안 막히지 않는다
            c.recv(4096)
    except OSError:
        raise ToolError('outside', '기다리는 PoB가 주소를 받지 못했다', LOGIN) from None
    end = time.time() + 100
    while time.time() < end:
        s = _saved()
        if s.get('state') == '됨':
            return status()
        if not _waiting(s):
            raise ToolError('outside', '로그인하지 못했다: ' + s.get('why', '기다리던 PoB가 꺼졌다'), LOGIN)
        time.sleep(0.2)
    raise ToolError('outside', '답이 늦다', 'poe account status')


def logout() -> LoginState:
    w = _Worker('logout')
    try:
        w.answer()
    finally:
        w.close()
    return status()


def health() -> ToolStatus:
    s = status()
    line = {'없음': '로그인 안 됨', '기다림': '로그인 허락을 기다리는 중', '됨': '로그인 됨', '풀림': '로그인이 풀렸다'}[s.state]
    return ToolStatus('account', s.state == '됨', line, None if s.state == '됨' else 'poe account return' if s.state == '기다림' else LOGIN)


from .check import check  # noqa: E402  check.py가 위의 함수를 쓰므로 맨 끝에서 부른다
