"""로그인한 PoB 하나를 띄워 두는 프로세스. app/account가 엔진 폴더의 파이썬으로 띄운다. 직접 부르지 않는다.

  worker.py <login|logout|open|probe> <엔진 폴더> <luajit 폴더> <계정 폴더>

표준 출력은 한 줄에 하나: {"ok": 값} 또는 {"error": {code, say, fix, until}}. open은 준비되면 한 줄을 내고, 그 뒤 표준 입력의 물음 한 줄마다 답 한 줄이다.
GGG에 보내는 요청은 모두 PoB가 만든다. 출입증과 확인 코드는 화면, 명령줄, 기록에 내지 않는다.
계정 폴더의 lock을 쥔 동안만 PoB가 떠 있다. 부른 쪽이 죽으면 표준 입력이 닫혀 스스로 끝난다.
"""
import datetime, difflib, errno, json, os, re, subprocess, sys, threading, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from app.base import host  # noqa: E402

MODE, ENGINE, TOOLS, DIR = sys.argv[1:5]
SRC = ENGINE + '/run/src'
HOLD = 900          # 로그인 답을 기다리는 시간(초)
BUSY = 45           # 다른 쪽이 PoB를 쓰고 있을 때 줄을 서는 시간(초)
LOGIN = 'poe account login'
KST = datetime.timezone(datetime.timedelta(hours=9))
BOOT = r'''
package.path="../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua;"..package.path
arg={} _E=setmetatable({},{__newindex=function() end}) io.read=function() error("PoB prompt") end
package.preload["lua-utf8"]=function() local u={} for k,v in pairs(string) do u[k]=v end
 u.charpattern="[%z\1-\127\194-\244][\128-\191]*"; u.next=function(s,i,o) return (i or 0)+(o or 1) end; u.offset=function(s,n) return n end; return u end
package.preload["lzip"]=function() return {} end
os.exit=function(c) error("os.exit "..tostring(c)) end
print=function() end dofile("HeadlessWrapper.lua") ConPrintf=print
'''


class Stop(Exception):
    def __init__(self, code, say, fix=None, until=None):
        super().__init__(say)
        self.error = {'code': code, 'say': say, 'fix': fix, 'until': until}


def lua(s):         # 파이썬 글 → Lua가 보는 바이트
    return s.encode('utf-8').decode('latin-1')


def human(s):       # Lua의 바이트 → 파이썬 글. PoB의 색 표시는 뗀다
    return re.sub(r'\^(x[0-9A-Fa-f]{6}|\d)', '', (s or '').encode('latin-1').decode('utf-8', 'replace'))


# ---- 계정 폴더 ----
# status.json은 옛 pob-measure/account.py와 함께 쓴다. 옛 코드가 읽는 칸(state, why, said, characters, pid, port, until)의 뜻을 바꾸지 않는다

def read():
    try:
        with open(DIR + '/status.json', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def write(x):
    tmp = f'{DIR}/status.json.{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(x, f, ensure_ascii=False)
    host.replace(tmp, DIR + '/status.json')


def refused():
    """GGG가 출입증을 거절했다고 적는다. 저장한 로그인은 지우지 않는다"""
    write({'state': '안 됨', 'why': 'GGG가 출입증을 거절했다', 'refused': True, 'at': time.time(), 'characters': read().get('characters', [])})
    return Stop('not_set', '로그인이 풀렸다(GGG가 출입증을 거절했다)', LOGIN)


def lock(wait):
    f = open(DIR + '/lock', 'a')
    end = time.time() + wait
    while True:
        try:
            host.lock(f, wait=False)
            return f
        except BlockingIOError:
            s = read()
            if MODE != 'login' and s.get('state') == '기다림' and s['until'] > time.time():
                raise Stop('busy', '로그인 허락을 기다리는 중이다', 'poe account return', datetime.datetime.fromtimestamp(s['until'], KST).isoformat(timespec='seconds'))
            if time.time() >= end:
                raise Stop('busy', '다른 쪽이 로그인한 PoB를 쓰고 있다')
            time.sleep(0.2)


# ---- PoB가 맡기는 Lua 글 돌리기(subscript.lua와 주고받기) ----

def pack(v):
    if v is None:
        return b'n'
    if isinstance(v, bool):
        return b't' if v else b'f'
    if isinstance(v, (int, float)):
        return b'd%r\n' % v
    b = v if isinstance(v, bytes) else v.encode('latin-1')
    return b's%d\n' % len(b) + b


def unpack(f):
    t = f.read(1)
    if t in (b't', b'f'):
        return t == b't'
    if t == b'd':
        x = float(f.readline())
        return int(x) if x == int(x) else x
    if t == b's':
        return f.read(int(f.readline())).decode('latin-1')
    return None


def subscript(script, args, hold=None, on_open=None):
    """-> ('R', 돌려준 값들) | ('E', [오류])"""
    if host.WINDOWS:
        lib = os.path.join(ENGINE, 'repo', 'runtime')      # PoB가 함께 주는 DLL
        env = {**os.environ, 'LUA_CPATH': lib + '\\?.dll', 'LUA_PATH': ENGINE + '/run/runtime/lua/?.lua', 'POE_CURL': os.path.join(lib, 'libcurl.dll')}
        tool = [sys.executable, os.path.join(HERE, 'luajit.py'), lib]
    else:
        lib = TOOLS + '/lib/x86_64-linux-gnu'
        env = {'PATH': '/usr/bin:/bin', 'HOME': DIR, 'LD_LIBRARY_PATH': lib, 'LUA_CPATH': lib + '/lua/5.1/?.so', 'LUA_PATH': ENGINE + '/run/runtime/lua/?.lua'}
        tool = [TOOLS + '/bin/luajit']
    p = subprocess.Popen([*tool, os.path.join(HERE, 'subscript.lua')],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=SRC, **host.quiet())
    late = threading.Timer((hold or 0) + 90, p.kill)
    late.daemon = True
    late.start()
    try:
        p.stdin.write(b''.join(map(pack, (hold, script, len(args), *args))))
        p.stdin.close()
        while True:
            kind = p.stdout.read(1).decode()
            if not kind:
                return 'E', [lua('끝나기 전에 멈췄다')]
            xs = [unpack(p.stdout) for _ in range(int(p.stdout.readline()))]
            if kind == 'O' and on_open:
                on_open(xs[0])
            elif kind in 'RE':
                return kind, xs
    finally:
        late.cancel()
        p.kill()
        p.wait()


class Pob:
    def __init__(self, on_open=None):
        import lupa.luajit21 as lj
        self.jobs, self.last, self.on_open = [], 0, on_open
        self.code, self.trade = 0, None      # 마지막 HTTP 상태 번호, 마지막 거래소 답
        os.chdir(SRC)
        self.L = lj.LuaRuntime(unpack_returned_tuples=True, encoding='latin-1')
        self.L.execute(BOOT)
        self.L.globals().LaunchSubScript = self.launch
        self.L.execute('''main:ChangeUserPath(..., true)
            main.api = new("PoEAPI"):PoEAPI(main.lastToken, main.lastRefreshToken, main.tokenExpiry)''', lua(DIR + '/'))
        self.finish = self.L.eval('function(kind, id, ...) if kind == "R" then launch:OnSubFinished(id, ...) else launch:OnSubError(id, (...)) end end')

    def launch(self, script, _funcs, subs, *args):
        self.last += 1
        self.jobs.append((self.last, script, 'OpenURL' in (subs or ''), args))
        return self.last

    def run(self):
        """PoB가 맡긴 글을 차례로 돌리고 답을 돌려준다. 답을 받은 PoB가 더 맡기면 그것도 돌린다"""
        try:
            while self.jobs:
                i, script, login, args = self.jobs.pop(0)
                kind, xs = subscript(script, args, HOLD if login else None, self.on_open)
                head = xs[2] if kind == 'R' and len(xs) > 2 and isinstance(xs[2], str) else ''      # PoB의 받기는 (본문, 오류, 머리말)을 준다
                codes = re.findall(r'HTTP/[\d.]+ (\d+)', head)
                self.code = int(codes[-1]) if codes else 0
                if args and '/api/trade2/' in str(args[0]) and self.code:
                    text = (xs[0] or '').encode('latin-1').decode('utf-8', 'replace')
                    try:
                        body = json.loads(text)
                    except ValueError:
                        body = text
                    self.trade = {'status': self.code, 'body': body,
                                  'headers': {k.lower(): v.strip() for k, v in re.findall(r'(?im)^(x-rate-limit[\w-]*|retry-after): (.*)$', head)}}
                self.finish(kind, i, *xs)
        finally:
            try:
                os.unlink(SRC + '/poe_api_response.json')      # PoB가 남기는 마지막 답(캐릭터 정보)
            except FileNotFoundError:
                pass
            except OSError as e:
                if e.errno != errno.EROFS:      # 엔진을 읽기 전용으로 붙인 곳(app/web의 도커)에서는 남지도 않는다
                    raise

    def said(self):
        """PoB의 '가져오기' 칸에 뜨는 상태 글"""
        return human(self.L.eval('(function(s) return type(s) == "function" and s() or s end)(build.importTab.charImportStatus)'))

    def characters(self):
        cs = self.L.eval('build.importTab.lastCharList')
        return [{k: human(c[k]) if isinstance(c[k], str) else c[k] for k in ('name', 'class', 'level', 'league')} for _, c in sorted(cs.items())] if cs else []


# ---- 로그인한 PoB가 하는 일 셋 ----

def trade(p, put, *args):
    """거래소 요청 하나를 PoB의 줄에 넣고 한 번 보낸다. 줄을 새로 만들어 PoB가 스스로 기다리거나 되풀이하지 않는다. 한도는 market이 센다"""
    p.trade = None
    p.L.execute('REQ = new("TradeQueryRequests"):TradeQueryRequests()')
    p.L.eval(put)(*args)
    p.L.execute('REQ:ProcessQueue()')
    p.run()
    r = p.trade
    if not r:
        raise Stop('outside', '거래소가 답하지 않는다')
    s = read()
    if r['status'] == 401:
        refused()
    elif r['status'] == 200 and s.get('refused'):
        write({'state': '됨', 'at': time.time(), 'characters': s.get('characters', [])})
    return r


def search(p, league, body):
    return trade(p, 'function(league, body) REQ:PerformSearch("poe2", league, body, function() end) end', lua(league), lua(json.dumps(body, ensure_ascii=False)))


def fetch(p, ids, query_id):
    return trade(p, 'function(ids, q) REQ:FetchResultBlock(REQ.hostName .. "api/trade2/fetch/" .. ids .. "?query=" .. q, function() end) end', ','.join(ids), query_id)


def save(p, name):
    L = p.L

    def failed(what):
        wait = re.search(r'again in (\d+) seconds', p.said())      # 캐릭터 받기의 한도. 1분쯤이다
        until = datetime.datetime.fromtimestamp(time.time() + int(wait[1]), KST).isoformat(timespec='seconds') if wait else None
        return refused() if p.code == 401 else Stop('outside', f'{what}: {p.said()}', None, until)
    L.execute('build.importTab.lastCharList = nil; build.importTab:DownloadCharacterList()')
    p.run()
    cs = p.characters()
    if not cs:
        raise failed('캐릭터 목록을 못 받았다')
    c = next((c for c in cs if c['name'] == name), None)
    if not c:
        names = [c['name'] for c in cs]
        raise Stop('not_found', f'계정에 {name or "(빈 이름)"} 캐릭터가 없다. 있는 것: ' + ', '.join((difflib.get_close_matches(name, names, 3) or names)[:3]))
    # PoB의 화면은 트리와 장비를 따로 받는다. 같은 답이라 한 번 받아 둘 다 넣는다
    L.eval('''function(name)
        local tab = build.importTab; tab:BuildCharacterList(nil)
        for i, c in ipairs(tab.controls.charSelect.list) do if c.char.name == name then tab.controls.charSelect.selIndex = i end end
        DONE, launch.promptMsg = nil, nil
        tab:DownloadCharacter(function(d) tab:ImportPassiveTreeAndJewels(d) tab:ImportItemsAndSkills(d) DONE = true end)
    end''')(lua(name))
    p.run()
    if L.eval('launch.promptMsg ~= nil'):
        raise Stop('outside', 'PoB가 받은 캐릭터를 읽지 못했다: ' + human(L.eval('launch.promptMsg'))[:300])
    if not L.eval('DONE == true'):
        raise failed('캐릭터를 못 받았다')
    xml = L.eval('(function() runCallback("OnFrame") return build:SaveDB("t") end)()')
    if not xml:
        raise Stop('engine', 'PoB가 빌드 글을 만들지 못했다')
    write({'state': '됨', 'at': time.time(), 'characters': cs})
    return {'name': name, 'char_class': c['class'], 'level': int(c['level']), 'xml': xml.encode('latin-1').decode('utf-8', 'replace')}


# ---- 띄우는 방식 셋 ----

def login(tell):
    def opened(url):
        port = urllib.parse.urlsplit(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['redirect_uri'][0]).port
        write({'state': '기다림', 'pid': os.getpid(), 'port': port, 'until': time.time() + HOLD, 'url': url, 'characters': read().get('characters', [])})
        tell({'ok': None})
    with lock(10):
        try:
            p = Pob(opened)
            # PoB는 로그인에 실패하면 저장한 앞의 로그인까지 지운다. 여기서는 메모리의 것만 비운다. 저장한 것을 지우는 것은 logout뿐이다
            p.L.execute('''main.api.ResetDetails = function(a) a.authToken, a.refreshToken, a.tokenExpiry = nil, nil, nil end
                main.api:ResetDetails() build.importTab.controls.authenticateButton.onClick()''')
            p.run()
            said = p.said()
            if p.L.eval('main.api.authToken ~= nil'):
                x = {'state': '됨', 'said': said, 'characters': p.characters()}
            else:
                why = ('확인 코드가 만료됐거나 이미 쓴 것일 수 있다. ' if '400' in said else 'PoB가 답을 받을 포트(49082~49084)가 모두 쓰이는 중이다. ' if said.endswith(': nil')
                       else '지금 기다리는 로그인에서 나온 주소가 아니다. ' if 'state mismatch' in said else '')
                x = {'state': '안 됨', 'why': why + said}
        except Exception as e:
            x = {'state': '안 됨', 'why': f'{type(e).__name__}: {str(e)[:200]}'}
        write({'characters': read().get('characters', []), **x, 'at': time.time()})
        if x['state'] == '안 됨':
            tell({'error': {'code': 'outside', 'say': '로그인하지 못했다: ' + x['why'], 'fix': LOGIN, 'until': None}})


def logout(tell):
    with lock(BUSY):
        Pob().L.execute('build.importTab.controls.logoutApiButton.onClick()')
        write({})
        tell({'ok': None})


def serve(tell):
    with lock(BUSY):
        p = Pob()
        if not p.L.eval('(main.lastToken or "") ~= ""'):
            raise Stop('not_set', 'PoB 계정에 로그인돼 있지 않다', LOGIN)
        # 출입증(10시간)이 지났으면 먼저 새로 받는다. PoB의 매물 요청은 지난 출입증을 그대로 보내고, 거절되면 저장한 로그인을 지운다. 지우지 않게 막는다
        p.L.execute('''local a = main.api; a.ResetDetails = function() end; if (a.tokenExpiry or 0) < os.time() + 60 then a.tokenExpiry = 0 end
            a:ValidateAuth(function(ok, new) VALID = ok; if new then a:UpdateMain() end end)''')
        p.run()
        if not p.L.eval('VALID'):
            raise refused() if p.code in (400, 401) else Stop('outside', '출입증을 새로 받지 못했다. 저장한 로그인은 그대로 있다')
        tell({'ok': None})
        for line in sys.stdin:
            q = json.loads(line)
            try:
                r = {'ok': {'search': search, 'fetch': fetch, 'save': save}[q['do']](p, *q['args'])}
            except Stop as e:
                r = {'error': e.error}
            except Exception as e:
                r = {'error': {'code': 'engine', 'say': f'{type(e).__name__}: {str(e)[:300]}', 'fix': None, 'until': None}}
            tell(r)


def probe(tell):
    """로그인하지 않고 PoB의 Lua 글이 돌고, 로그인 답을 받을 포트가 열리고, 바깥에 닿는지만 본다"""
    kind, xs = subscript('''local socket, curl = require("socket"), require("lcurl.safe"); local s = assert(socket.bind("127.0.0.1", 0)); local ip, port = s:getsockname(); s:close()
        local n, h = 0, curl.easy(); h:setopt_url("https://www.pathofexile.com/"); h:setopt(curl.OPT_USERAGENT, "poe-helper-jy setup check"); h:setopt_writefunction(function(x) n = n + #x; return true end)
        local ok, e = h:perform(); local code = ok and h:getinfo(curl.INFO_RESPONSE_CODE); h:close(); return jit.version, tostring(port), code, n, e and e:msg()''', [])
    tell({'ok' if kind == 'R' else 'error': [human(x) if isinstance(x, str) else x for x in xs]})


def main():
    os.umask(0o077)
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    out = os.fdopen(os.dup(1), 'w', encoding='utf-8')
    null = os.open(os.devnull, os.O_WRONLY)      # PoB가 찍는 글이 답에 섞이지 않게
    os.dup2(null, 1)
    os.dup2(null, 2)

    def tell(x):
        try:
            out.write(json.dumps(x, ensure_ascii=False) + '\n')
            out.flush()
        except OSError:
            pass                                 # 부른 쪽이 먼저 끝났다. 하던 일(출입증 저장)은 마친다
    try:
        {'login': login, 'logout': logout, 'open': serve, 'probe': probe}[MODE](tell)
    except Stop as e:
        tell({'error': e.error})
    except Exception as e:
        tell({'error': {'code': 'engine', 'say': f'PoB가 뜨지 않는다. {type(e).__name__}: {str(e)[:300]}', 'fix': None, 'until': None}})
    os._exit(0)


main()
