"""도커 안에서 도는 웹 서버. run.py가 띄운다. 직접 부르지 않는다.

지키는 것: 사설망으로 가는 길이 막힌 것을 스스로 본 뒤에만 연다(walled). 비밀번호 한 번에 브라우저 하나만 들어온다(Gate).
밖에서 온 글과 그림은 함수의 값으로만 넘긴다. 셸 명령이나 파일 이름에 잇지 않는다. 셈은 한 번에 하나씩 한다(Line).
답은 모두 {"title", "lines", "more", "links", …}이고 화면(page.html)은 글로만 넣는다. 오류는 {"error": 짧은 글}이다.
"""
import argparse, base64, errno, hmac, http.client, http.cookies, http.server, io, ipaddress, json, os, re, secrets, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time, traceback, urllib.request
from dataclasses import replace

from app import base
from app.base import ToolError

PORT = 8080
WALLS = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10', '169.254.0.0/16')      # 막혀 있어야 여는 길. 게이트웨이는 규칙으로 막아 길 표에 안 보이므로 이어 보아 안다(refused)
WALL_SEC = 75                              # 막기를 기다리는 초. 컴퓨터가 바쁘면 도커가 20초를 넘긴다(12-29). 도커를 부르는 제한 60초보다 길어야 그쪽의 까닭이 먼저 나온다
TUNNEL_SEC, TUNNELS, NAMED_SEC = 30, 4, 100      # 임시 주소를 기다리는 초, 늦으면 새로 띄우는 횟수, 받은 주소가 퍼지기를 기다리는 초
NAMES = ('kevin.ns.cloudflare.com', 'marjory.ns.cloudflare.com')      # trycloudflare.com의 정본 이름 서버
WRONG = 5                                  # 이만큼 틀리면 꺼진다
WAITING = 3                                # 셈 하나가 도는 동안 기다릴 수 있는 물음
COOKIE, HEAD = 'poe2web', 'X-Poe2-Web'     # 쿠키의 이름, 모든 POST에 있어야 하는 머리말(다른 사이트의 글은 못 붙인다)
TEXT_MAX, ASK_MAX, SHOT_MAX = 20 * 1024, 64 * 1024, 15 * 1024 * 1024
WIDE, HIGH = 3840, 2160
LOGIN_FIRST = '값은 아직 모름: 이 아이템의 값은 로그인해야 찾습니다. [게임 로그인]을 하고 다시 붙여 주세요'
TALK, HERE ='/app/talk', os.path.dirname(os.path.abspath(__file__))
LINK = re.compile(r'https://(?:poe\.kakaogames\.com|www\.pathofexile\.com)/\S+')
PARTS = {'투구': 'armour.helmet', '갑옷': 'armour.chest', '장갑': 'armour.gloves', '장화': 'armour.boots', '방패': 'armour.shield', '허리띠': 'accessory.belt', '목걸이': 'accessory.amulet',
         '반지': 'accessory.ring', '주얼': 'jewel', '양손 철퇴': 'weapon.twomace', '양손 검': 'weapon.twosword', '한손 철퇴': 'weapon.onemace', '활': 'weapon.bow', '쇠뇌': 'weapon.crossbow', '창': 'weapon.spear',
         '육척봉': 'weapon.warstaff', '지팡이': 'weapon.staff', '마법봉': 'weapon.wand', '셉터': 'weapon.sceptre'}


# ---- 막힌 길 ----

def walled(route: str, inet6: str, more=()) -> str | None:
    """/proc/net/route의 글에서 사설망으로 가는 길이 모두 거절(RTF_REJECT)인가 -> 이어 보아야 할 게이트웨이 | None"""
    shut, open_ = set(), []
    for line in route.splitlines()[1:]:
        f = line.split()
        number = lambda x: ipaddress.ip_address(int(x, 16).to_bytes(4, 'little'))
        net = ipaddress.ip_network(f'{number(f[1])}/{number(f[7])}')
        shut.add(net) if int(f[3], 16) & 0x200 else open_.append((net, number(f[2])))
    gates = {gate for net, gate in open_ if net.prefixlen == 0}
    near = [net for net, _ in open_ if 0 < net.prefixlen < 28]      # 전용 네트워크(/28)보다 넓게 열린 길이 있으면 막은 것보다 앞설 수 있다
    want = {ipaddress.ip_network(x) for x in (*WALLS, *more)}
    return str(min(gates)) if len(gates) == 1 and want <= shut and not near and not inet6.strip() else None


def refused(host: str) -> bool:
    """실제로 이어 보아 길이 없다고 바로 거절되나. TCP 둘과 UDP 하나가 모두 그래야 한다"""
    for kind, port in ((socket.SOCK_STREAM, 22), (socket.SOCK_STREAM, 80), (socket.SOCK_DGRAM, 53)):
        with socket.socket(socket.AF_INET, kind) as s:
            s.settimeout(1)
            if s.connect_ex((host, port)) not in (errno.EHOSTUNREACH, errno.ENETUNREACH):
                return False
    return True


def _read(path):
    try:
        with open(path, encoding='ascii') as f:
            return f.read()
    except FileNotFoundError:
        return ''


def wait_walls(wait_s: float, more=(), route='/proc/net/route', inet6='/proc/net/if_inet6', probe=refused) -> bool:
    end = time.monotonic() + wait_s
    while True:
        gate = walled(_read(route), _read(inet6), more)
        if gate and probe(gate):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)


# ---- 비밀번호와 쿠키 ----

class Gate:
    def __init__(self):
        self._lock, self.word, self.token, self.wrong, self.entered_at = threading.Lock(), None, None, 0, None

    def fresh(self, word: str):
        """새 비밀번호. 앞서 들어온 브라우저는 끊긴다"""
        with self._lock:
            self.word, self.token, self.wrong, self.entered_at = word, None, 0, None

    def enter(self, said: str) -> str | None:
        """맞으면 쿠키에 넣을 글. 비밀번호는 그때 없어진다"""
        with self._lock:
            if self.word and self.wrong < WRONG and hmac.compare_digest(said.encode('utf-8', 'replace'), self.word.encode()):
                self.word, self.token, self.entered_at = None, secrets.token_urlsafe(32), base.now()
                return self.token
            self.wrong += 1
            return None

    def inside(self, cookies: str | None) -> bool:
        try:
            got = http.cookies.SimpleCookie(cookies or '').get(COOKIE)
        except http.cookies.CookieError:
            return False
        with self._lock:
            return bool(self.token and got and hmac.compare_digest(got.value.encode(), self.token.encode()))


class Line:
    """셈은 한 번에 하나씩. 기다리는 물음이 많으면 받지 않는다"""

    def __init__(self):
        self._turn, self._room = threading.Lock(), threading.Semaphore(1 + WAITING)

    def __enter__(self):
        if not self._room.acquire(blocking=False):
            raise ToolError('busy', '앞에 부탁한 것이 아직 많이 남았습니다. 끝난 뒤 다시 해 주세요')
        self._turn.acquire()

    def __exit__(self, *_):
        self._turn.release()
        self._room.release()


# ---- 그림 ----

def _jpeg_size(b):
    at = 2
    while at + 9 <= len(b) and b[at] == 0xFF:
        kind = b[at + 1]
        if kind == 0xFF:                   # 채움
            at += 1
        elif 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            high, wide = struct.unpack('>HH', b[at + 5:at + 9])
            return wide, high
        else:
            at += 2 + struct.unpack('>H', b[at + 2:at + 4])[0]
    return None


def shot_kind(b: bytes) -> str:
    """그림을 풀기 전에 머리만 보고 거른다 -> PNG나 JPEG"""
    kind, size = None, None
    if b[:8] == b'\x89PNG\r\n\x1a\n' and b[12:16] == b'IHDR' and len(b) > 24:
        kind, size = 'PNG', struct.unpack('>II', b[16:24])
    elif b[:3] == b'\xff\xd8\xff':
        kind, size = 'JPEG', _jpeg_size(b)
    if not size or not all(size):
        raise ToolError('bad_input', '읽을 수 있는 그림이 아닙니다. 게임 화면을 다시 찍어 붙여 주세요')
    if size[0] > WIDE or size[1] > HIGH:
        raise ToolError('bad_input', f'그림이 너무 큽니다({size[0]}×{size[1]}). {WIDE}×{HIGH}까지 됩니다')
    if abs(size[0] / size[1] - 16 / 9) > .01:
        raise ToolError('bad_input', '게임 화면 전체를 찍어 주세요. 일부만 잘린 그림은 읽지 못합니다')
    return kind


# ---- 답 만들기. 글은 모듈마다의 commands.py가 만든 것을 쓴다 ----

def _hide(text):
    """도커 안의 파일 자리는 화면에 내지 않는다"""
    return re.sub(r':?\s*(?<![\w./:-])/(?:app|tmp|usr|home|run|proc|etc|var|root|dev|sys)(?:/[^\s\'",)]*)?', '', text)


def _answer(title, text='', lines=(), **more):
    """글 속의 거래소 주소는 떼어 단추로 준다"""
    links = [{'label': '거래소에서 보기', 'url': u} for u in dict.fromkeys(LINK.findall(text))]
    left = '\n'.join(x for x in text.split('\n') if not LINK.search(x))
    return {'title': _hide(title), 'lines': [{'text': _hide(t), 'tone': tone} for t, tone in lines], 'more': _hide(left).strip(), 'links': links, **more}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ToolError('bad_input', '적은 것을 읽지 못했습니다')


def _command(commands, name, argv):
    """명령 하나를 그 명령의 인자 풀이로 부른다 -> (값, 글). 값은 --need=…처럼 붙여 넘겨 다른 선택이 되지 못한다"""
    cmd, p = commands.COMMANDS[name], _Parser(prog=name, add_help=False, allow_abbrev=False)
    cmd.args(p)
    value = cmd.run(p.parse_args(argv))
    return value, cmd.text(value)


def _word(ask, key, most):
    """물음의 칸 하나. 한 줄 글만"""
    x = ask.get(key, '')
    if not isinstance(x, str) or len(x) > most:
        raise ToolError('bad_input', f'너무 길게 적었습니다({most}자까지)')
    return ' '.join(x.split())


def item(text):
    from app import account
    from app.judge import commands, judge
    v = judge(commands.clip_of(text))
    if any('Chrome' in x for x in v.lines) and account.status().state != '됨':      # 레어의 값은 무게를 곱해 찾는데, 그 길은 로그인한 PoB나 집의 Chrome뿐이다
        v = replace(v, lines=tuple(LOGIN_FIRST if 'Chrome' in x else x for x in v.lines))
    whole = commands.text(v).split('\n')
    tones = [t.tone for t in v.tiles] + [None] * len(v.lines)
    return _answer(v.title, '\n'.join(whole[1 + len('\n'.join(v.lines).split('\n')):]), list(zip(v.lines, tones)))


def paste(ask):
    """붙여 넣은 글을 가린다: 로그인 마무리의 주소이거나 아이템이다"""
    text = ask.get('text')
    if not isinstance(text, str) or not text.strip():
        raise ToolError('bad_input', '붙여 넣은 글이 비었습니다')
    if len(text.encode('utf-8', 'replace')) > TEXT_MAX:
        raise ToolError('bad_input', '글이 너무 깁니다. 아이템 하나만 복사해 주세요')
    if text.strip().startswith('http://localhost'):
        from app import account
        s = account.give(text.strip())
        return _answer('로그인했습니다', '\n'.join(s.characters), [('이제 내 캐릭터를 새로 받습니다.', 'good')], then='/refresh')
    if not re.search(r'(아이템 종류|아이템 희귀도|Item Class|Rarity)\s*:', text):
        raise ToolError('bad_input', '게임에서 복사한 아이템 글이 아닙니다. 게임에서 아이템에 마우스를 올리고 Ctrl+C를 누른 뒤 다시 붙여 주세요')
    return item(text)


def find_args(ask) -> list[str]:
    what, need, most = _word(ask, 'what', 60), _word(ask, 'need', 200), _word(ask, 'max', 12)
    if not what:
        raise ToolError('bad_input', '무엇을 찾을지 적어 주세요. 예: 반지, 자수정 반지')
    if most and not re.fullmatch(r'\d{1,7}(\.\d{1,3})?', most):
        raise ToolError('bad_input', '최대 값은 숫자로 적어 주세요. 예: 50')
    return [f'--cat={PARTS[what]}' if what in PARTS else f'--base={what}', f'--need={need}', *([f'--max-ex={most}'] if most else [])]


def find(ask):
    from app.market import commands
    r, whole = _command(commands, 'find', find_args(ask))
    head = whole.split('\n')[0]
    items = [{'text': _hide(commands.text(x)), 'url': x.url if LINK.fullmatch(x.url or '') else None} for x in r.listings]
    a = _answer(f'매물 찾기: {_word(ask, "what", 60)} {_word(ask, "need", 200)}', r.url, [(head, None)] if r.total else [('맞는 매물이 없습니다. 조건을 줄여 보세요.', 'dim')], items=items)
    if r.cut:
        a['more'] = whole.split('\n')[1]
    return a


def price(ask):
    from app.value import commands
    name = _word(ask, 'name', 60)
    if not name or name == '-':
        raise ToolError('bad_input', '재료 이름을 적어 주세요. 예: 신성한 오브')
    first, *rest = _command(commands, 'price', ['--', name])[1].split('\n')
    return _answer(f'시세: {name}', '\n'.join(rest), [(first, None)])


def next_steps(_ask):
    from app.tree import commands
    first, *rest = _command(commands, 'tree next', [])[1].split('\n')
    return _answer('다음에 찍을 특성', '\n'.join(rest), [(first, None)])


def refresh(_ask):
    from app import account, character
    from app.character import commands
    if account.status().state != '됨':
        raise ToolError('not_set', '로그인해야 받을 수 있습니다. 먼저 [게임 로그인]을 눌러 주세요')
    f = character.refresh('web', force=True)
    rows = [x for x in commands.COMMANDS['refresh'].text(f).split('\n') if not x.startswith('견주기:')]
    return _answer('내 캐릭터를 새로 받았습니다', '\n'.join(rows[1:]), [(rows[0], 'good')])


def login(_ask):
    from app import account
    s = account.login()
    if not s.login_url:
        raise ToolError('outside', '로그인 주소를 만들지 못했습니다. 잠시 뒤 다시 눌러 주세요')
    return {'title': '게임 로그인', 'lines': [{'text': '1. 아래 단추로 새 창을 열어 게임 계정으로 로그인하고 허락을 누르세요.', 'tone': None},
                                          {'text': '2. 그러면 페이지가 안 열린다고 나옵니다. 정상입니다.', 'tone': None},
                                          {'text': '3. 그 창의 주소창에 있는 http://localhost… 주소를 처음부터 끝까지 복사해, 이 화면에서 Ctrl+V를 누르세요.', 'tone': None}],
            'more': f'{s.until[11:16]}까지 마쳐야 합니다. PC를 떠나기 전에 그 새 창에서 로그아웃하세요.', 'links': [{'label': '로그인 창 열기', 'url': s.login_url}] if LINK.fullmatch(s.login_url) else []}


def shot(data: bytes):
    """붙인 게임 화면: 창고면 재산, 아니면 바알 사원"""
    from PIL import Image
    kind, folder = shot_kind(data), tempfile.mkdtemp(prefix='shot-')
    try:
        path = os.path.join(folder, 'shot')
        with open(path, 'wb') as f:
            f.write(data)
        try:
            with Image.open(path, formats=[kind]) as im:      # 머리의 크기를 다시 본다. JPEG은 머리가 둘일 수 있다
                if im.width > WIDE or im.height > HIGH:
                    raise ToolError('bad_input', '그림이 너무 큽니다')
                im.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise ToolError('bad_input', '그림이 깨졌습니다. 게임 화면을 다시 찍어 붙여 주세요') from None
        try:
            return stash(path)
        except ToolError as e:             # 창고가 아니거나, 견줄 그림을 못 받았거나
            no = e
        try:
            return temple(path)
        except ToolError as e:
            if e.code != 'bad_input':
                raise
            raise no if no.code != 'bad_input' else ToolError('bad_input', '바알 사원 콘솔도, 읽을 줄 아는 창고 탭(오브)도 아니거나 많이 가려졌습니다. 창을 치우고 화면 전체를 다시 찍어 붙여 주세요') from None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def stash(path):
    from app import wealth
    from app.wealth import commands
    first, *rest = commands.text(wealth.take(path)).split('\n')
    return _answer('재산', '\n'.join(rest), [(first, None), ('여기서 읽은 것은 화면을 끄면 사라집니다. 집의 도우미에는 안 남습니다.', 'dim')])


def temple(path):
    from PIL import Image
    from app import content
    from app.content import commands
    r = content.temple(path, None, None)
    first, *rest = [x for x in commands.COMMANDS['temple'].text(r).split('\n') if not x.startswith('그림(')]
    out = io.BytesIO()
    with Image.open(r.picture) as im:
        im.convert('RGB').save(out, 'JPEG', quality=88)      # 사원 그림은 PNG로 3MB쯤이라 줄여 보낸다
    os.remove(r.picture)
    return _answer('바알 사원', '\n'.join(rest), [(first, None)], image='data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode())


WORKS = {'/paste': paste, '/find': find, '/price': price, '/next': next_steps, '/refresh': refresh, '/login': login}


# ---- 서버 ----

class Web:
    """켜져 있는 화면 하나의 상태"""

    def __init__(self, talk: str, hours: float, local: str = ''):
        self.talk, self.local, self.until = talk, local, time.time() + hours * 3600
        self.gate, self.line, self.over, self.url, self.stage, self.why = Gate(), Line(), threading.Event(), local or None, '켜는 중', None
        with open(os.path.join(HERE, 'page.html'), encoding='utf-8') as f:
            self._page = f.read()

    def note(self):
        """바깥(poe web status)이 읽는 것. 비밀번호와 쿠키는 적지 않는다"""
        base.write(os.path.join(self.talk, 'state.json'), json.dumps({'stage': self.stage, 'tunnel': not self.local, 'url': self.url, 'until': _iso(self.until), 'entered_at': self.gate.entered_at, 'why': self.why}, ensure_ascii=False))

    def end(self, why: str):
        if not self.over.is_set():
            self.stage, self.why = '끝남', why
            self.over.set()

    def new_word(self) -> bool:
        """바깥이 새 비밀번호를 놓아 두었으면 읽고 지운다"""
        path = os.path.join(self.talk, 'password')
        try:
            with open(path, encoding='ascii') as f:
                word = f.read().strip()
        except FileNotFoundError:
            return False
        self.gate.fresh(word)
        self.note()
        os.remove(path)
        return True

    def page(self, inside: bool, nonce: str) -> bytes:
        """들어오기 전에는 비밀번호 칸만 보낸다"""
        gone = '문' if inside else '안'
        text = re.sub(rf'<!--\[{gone}\]-->.*?<!--\[/{gone}\]-->', '', self._page, flags=re.S)
        return text.replace('{{nonce}}', nonce).replace('{{parts}}', ''.join(f'<option value="{p}">' for p in PARTS)).encode()

    def state(self):
        from app import account, character
        try:
            f = character.get()
            who = f'{f.char_class} {f.level}레벨 · {f.made_at[5:16].replace("T", " ")}에 받은 것'
        except ToolError:
            who = '없음. 로그인하고 [내 캐릭터 새로 받기]를 눌러 주세요'
        return {'left': max(0, int(self.until - time.time())), 'who': who, 'login': account.status().state == '됨'}


def _iso(t):
    import datetime
    return datetime.datetime.fromtimestamp(t, datetime.timezone(datetime.timedelta(hours=9))).isoformat(timespec='seconds')


def handler(web: Web):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version, server_version, sys_version, timeout = 'HTTP/1.1', 'web', '', 30

        def log_message(self, *_):         # 주소와 물음을 도커 기록에 남기지 않는다
            pass

        def send_error(self, code, message=None, explain=None):
            self.close_connection = True
            self._send(code, 'text/plain; charset=utf-8', b'')

        def _send(self, code, kind, body, nonce=None, cookie=None):
            self.send_response(code)
            for k, v in {'Content-Type': kind, 'Content-Length': str(len(body)), 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
                         'Content-Security-Policy': "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
                                                    + (f"; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src data:; connect-src 'self'" if nonce else '')}.items():
                self.send_header(k, v)
            if cookie:
                self.send_header('Set-Cookie', f'{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Strict' + ('' if web.local else '; Secure'))
            if self.close_connection:
                self.send_header('Connection', 'close')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _json(self, code, x, cookie=None):
            self._send(code, 'application/json; charset=utf-8', json.dumps(x, ensure_ascii=False).encode('utf-8', 'replace'), cookie=cookie)

        def _no(self, code, say):
            self._json(code, {'error': say})

        def _body(self, most):
            """본문 | None(이미 거절했다). 너무 크면 읽지 않는다"""
            size = self.headers.get('Content-Length') or ''
            if self.headers.get('Transfer-Encoding') or not re.fullmatch(r'\d{1,12}', size):
                self.close_connection = True
                self._no(411, '보낸 것을 읽지 못했습니다')
            elif int(size) > most:
                self.close_connection = True
                left = min(int(size), 2 * SHOT_MAX) if web.gate.inside(self.headers.get('Cookie')) else 0
                while left > 0 and (got := self.rfile.read(min(left, 1 << 16))):      # 들어온 사람에게는 까닭이 보이게 흘려 버린 뒤 답한다
                    left -= len(got)
                self._no(413, '너무 큽니다. 그림은 15MB, 글은 20KB까지 됩니다')
            else:
                return self.rfile.read(int(size))

        def do_GET(self):
            if self.path != '/':
                return self.send_error(404)
            nonce = secrets.token_urlsafe(16)
            self._send(200, 'text/html; charset=utf-8', web.page(web.gate.inside(self.headers.get('Cookie')), nonce), nonce)

        do_HEAD = do_GET

        def do_POST(self):
            inside = web.gate.inside(self.headers.get('Cookie'))
            if self.headers.get(HEAD) != '1' or not inside and self.path != '/in':
                self.close_connection = True
                return self._no(403, '이 화면에서 보낸 것이 아닙니다') if inside or self.path == '/in' else self._no(401, '들어온 시간이 끝났습니다. 비밀번호를 새로 받아 주세요')
            picture = self.path == '/shot'
            body = self._body(SHOT_MAX if picture else 1024 if self.path == '/in' else ASK_MAX)
            if body is None:
                return
            try:
                ask = None if picture else json.loads(body or b'{}')
            except ValueError:
                ask = None
            if not picture and not isinstance(ask, dict):
                return self._no(400, '보낸 것을 읽지 못했습니다')
            if self.path == '/in':
                return self._in(ask)
            if self.path == '/state':
                return self._json(200, web.state())
            if self.path == '/off':
                self._json(200, {'title': '껐습니다'})
                return web.end('화면에서 껐다')
            work = shot if picture else WORKS.get(self.path)
            if not work:
                return self._no(404, '없는 것입니다')
            code, x = answer(web, work, body if picture else ask)
            self._json(code, x)

        def _in(self, ask):
            said = ask.get('password')
            token = web.gate.enter(said.strip().lower() if isinstance(said, str) else '')
            if token:
                web.note()
                return self._json(200, {'title': '들어왔습니다'}, token)
            left = WRONG - web.gate.wrong
            self._no(403, f'비밀번호가 다릅니다. {left}번 더 틀리면 화면이 꺼집니다' if left > 0 else '비밀번호를 여러 번 틀려 화면을 껐습니다')
            if left <= 0:
                web.end(f'비밀번호를 {WRONG}번 틀렸다')
    return Handler


def answer(web, work, ask):
    """일 하나를 차례를 기다려 하고 (상태 번호, 답). 모르는 오류의 까닭은 도커 안의 기록에만 남는다"""
    try:
        with web.line:
            return 200, work(ask)
    except ToolError as e:
        until = f' ({e.until[11:16]}까지)' if e.until and e.until[11:16] not in e.say else ''
        return 429 if e.code == 'busy' else 400, {'error': _hide(e.say.split('\n')[0][:400]) + until}
    except Exception:
        base.log('web', 'error', work=getattr(work, '__name__', '?'), trace=traceback.format_exc()[-3000:])
        return 500, {'error': '안에서 오류가 났습니다. 한 번 더 해 보고, 또 그러면 다른 것부터 쓰세요'}


def serve(web: Web, host: str, port: int) -> http.server.ThreadingHTTPServer:
    s = http.server.ThreadingHTTPServer((host, port), handler(web))
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def tunnel_url(line: str) -> str | None:
    """cloudflared가 알리는 임시 주소"""
    m = re.search(r'https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com(?![\w.-])', line)
    return m and m[0]


def _tunnel(web):
    p = subprocess.Popen(['/usr/local/bin/cloudflared', 'tunnel', '--no-autoupdate', '--url', f'http://127.0.0.1:{PORT}'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors='replace')

    def listen():                          # 끝까지 읽어야 cloudflared가 멈추지 않는다
        for line in p.stderr:
            if not web.url and (url := tunnel_url(line)):
                web.url = url
                threading.Thread(target=_spread, args=(web,), daemon=True).start()
            elif not web.url and '429 Too Many' in line:      # 더 청하면 더 오래 막힌다
                web.end('Cloudflare가 임시 주소를 잠시 안 준다. 짧은 사이에 너무 자주 받았다(이 인터넷 주소의 다른 임시 터널도 함께 센다). 언제 풀리는지는 알려 주지 않으니 한참 뒤 다시 켠다')
    p.heard = threading.Thread(target=listen, daemon=True)
    p.heard.start()
    return p


def named(host: str, servers=NAMES) -> bool:
    """정본 이름 서버에 이 주소가 올라왔나. 퍼지기 전에 다른 이름 서버에 물으면 '없음'을 기억해 한동안 안 열리므로, 기억하지 않는 정본에만 묻는다"""
    ask = secrets.token_bytes(2) + b'\0\0\0\1\0\0\0\0\0\0' + b''.join(bytes([len(x)]) + x.encode() for x in host.split('.')) + b'\0\0\1\0\1'
    for name in servers:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2)
                s.connect((name, 53))
                s.send(ask)
                got = s.recv(2048)
        except OSError:
            continue
        if got[:2] == ask[:2] and len(got) >= 12 and struct.unpack('>H', got[6:8])[0]:
            return True
    return False


def answers(url: str) -> bool:
    """그 주소로 실제로 비밀번호 칸이 열리나. 이름이 퍼져도 터널이 아직 안 이어졌으면 Cloudflare의 오류 화면이 온다"""
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            return b'id="door"' in r.read(1 << 16)
    except (OSError, http.client.HTTPException):
        return False


def _spread(web):
    """주소가 퍼지고 두 번 이어서 열린 뒤에 켜졌다고 알린다. 너무 오래 걸리면 그냥 알린다"""
    end, good = time.monotonic() + NAMED_SEC, 0
    while time.monotonic() < end and not named(web.url.removeprefix('https://')):
        time.sleep(2)
    while time.monotonic() < end and good < 2:
        good = good + 1 if answers(web.url) else 0
        time.sleep(1.5)
    _opened(web)


def _opened(web):
    web.stage = '켜짐'
    web.note()


def _warm(web):
    """첫 판정이 늦지 않게 모듈을 부르고 PoB를 미리 띄운다"""
    try:
        with web.line:
            from app import character, content, judge, market, tree, value      # noqa: F401
            character.compare([])
    except Exception:                      # 캐릭터가 없어도 화면은 쓴다
        pass


def main() -> int:
    hours, local, more = float(os.environ['POE_WEB_HOURS']), os.environ.get('POE_WEB_LOCAL') or '', os.environ.get('POE_WEB_WALLS', '').split()
    signal.alarm(int(hours * 3600) + 60)   # 아래의 셈이 멈춰도 이때는 꼭 끝난다
    web = Web(TALK, hours, local)
    if not wait_walls(WALL_SEC, more):
        web.end('사설망으로 가는 길이 막히지 않아 열지 않았다')
        web.note()
        return 1
    if not web.new_word():
        web.end('비밀번호를 못 받았다')
        web.note()
        return 1
    serve(web, '0.0.0.0' if local else '127.0.0.1', PORT)
    tunnel, late, tries = None if local else _tunnel(web), time.time() + TUNNEL_SEC, 1
    if local:
        _opened(web)
    threading.Thread(target=_warm, args=(web,), daemon=True).start()
    while not web.over.wait(0.3):
        web.new_word()
        if time.time() >= web.until:
            web.end('시간이 다 됐다')
        elif tunnel and web.url and tunnel.poll() is not None:
            web.end('터널이 끊겼다')
        elif tunnel and not web.url and (tunnel.poll() is not None or time.time() > late):      # 임시 주소를 주는 곳이 가끔 답하지 않는다
            if tries == TUNNELS and not web.over.wait(1):
                web.end(f'임시 주소를 {TUNNELS}번 청해도 못 받았다')
                continue
            tunnel.kill()
            tunnel.wait()
            tunnel.heard.join(5)           # 끝난 까닭을 다 읽은 뒤에 다시 청할지 본다
            if web.over.wait(5):
                continue
            tunnel, late, tries = _tunnel(web), time.time() + TUNNEL_SEC, tries + 1
    web.note()
    time.sleep(0.5)                        # 마지막 답이 나갈 때까지
    return 0


if __name__ == '__main__':
    code = main()
    sys.stdout.flush()
    os._exit(code)                         # 도는 셈을 기다리지 않는다. 이것이 끝나면 도커도 끝난다
