"""짧은 확인. 도커와 터널 없이 서버를 이 컴퓨터의 빈 포트에 띄워 물어본다. 셈은 하지 않고(답은 가짜다) 문, 크기, 값, 막힌 길만 본다."""
import http.client, io, json, os, struct, tempfile, time, zlib
from unittest import mock

from PIL import Image

from app.base import ToolError
from app.contracts import ToolStatus

from . import run, server

GATE = 'eth0\t00000000\t014FE70A\t0003\t0\t0\t0\t00000000\t0\t0\t0'
# 2026-12-29에 도커 안에서 본 /proc/net/route. 거절하는 길은 이름이 *이고 표시에 0200이 있다
ROUTE = '\n'.join(['Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT', GATE, '*\t0000000A\t00000000\t0201\t0\t0\t0\t000000FF\t0\t0\t0', 'eth0\t004FE70A\t00000000\t0001\t0\t0\t0\tF0FFFFFF\t0\t0\t0',
                   '*\t00004064\t00000000\t0201\t0\t0\t0\t0000C0FF\t0\t0\t0', '*\t0000FEA9\t00000000\t0201\t0\t0\t0\t0000FFFF\t0\t0\t0',
                   '*\t000010AC\t00000000\t0201\t0\t0\t0\t0000F0FF\t0\t0\t0', '*\t0000A8C0\t00000000\t0201\t0\t0\t0\t0000FFFF\t0\t0\t0'])


def _png(wide, high):
    part = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', wide, high, 8, 2, 0, 0, 0)) + part(b'IEND', b'')


def _error(f, *a):
    try:
        f(*a)
    except ToolError as e:
        return e.say
    return None


class _Site:
    """임시 폴더로 띄운 화면 하나"""

    def __init__(self, talk):
        self.web = server.Web(talk, 1, 'http://127.0.0.1')
        self.http = server.serve(self.web, '127.0.0.1', 0)
        self.cookie = None

    def ask(self, path, body=None, head=True, cookie=True, method='POST', size=None):
        """-> (상태 번호, 답의 글, 머리말)"""
        c = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=10)
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode() if method == 'POST' else None
        heads = {**({server.HEAD: '1'} if head else {}), **({'Cookie': f'{server.COOKIE}={self.cookie}'} if cookie and self.cookie else {}), **({'Content-Length': str(size)} if size else {})}
        try:
            c.request(method, path, data, heads)
            r = c.getresponse()
            return r.status, r.read().decode(), r.headers
        finally:
            c.close()

    def enter(self, word):
        code, _, heads = self.ask('/in', {'password': word})
        if code == 200:
            self.cookie = heads['Set-Cookie'].split(';')[0].split('=', 1)[1]
        return code


def doors(site, talk) -> list[str]:
    """비밀번호, 쿠키, 머리말"""
    bad, put = [], lambda: (run._give_password(os.path.dirname(talk)), site.web.new_word())[0]
    word = put()
    _, page, heads = site.ask('/', method='GET')
    if 'id="door"' not in page or '/paste' in page or '매물' in page:
        bad.append('들어오기 전에 비밀번호 칸 말고 다른 것이 보인다')
    if not {'Content-Security-Policy', 'X-Content-Type-Options', 'Referrer-Policy', 'Cache-Control', 'X-Frame-Options'} <= set(heads) or 'nonce-' not in heads['Content-Security-Policy']:
        bad.append(f'머리말이 모자라다: {list(heads)}')
    if os.path.exists(os.path.join(talk, 'password')):
        bad.append('비밀번호 파일을 안 지운다')
    if site.ask('/paste', {'text': 'x'})[0] != 401 or site.ask('/off')[0] != 401 or site.web.over.is_set():
        bad.append('쿠키 없는 물음을 받는다')
    if site.ask('/in', {'password': word}, head=False)[0] != 403:
        bad.append('머리말 없이 들어온다')
    if site.enter('틀린것') != 403 or site.enter(word) != 200:
        bad.append('맞는 비밀번호로 못 들어온다')
    if site.enter(word) != 403:
        bad.append('한 번 쓴 비밀번호로 또 들어온다')
    if site.ask('/paste', {'text': 'x'}, head=False)[0] != 403:
        bad.append('머리말 없는 물음을 받는다')
    _, page, _ = site.ask('/', method='GET')
    if 'id="door"' in page or 'id="find"' not in page:
        bad.append('들어온 뒤의 화면이 다르다')
    with open(os.path.join(talk, 'state.json'), encoding='utf-8') as f:
        said = f.read()
    if word in said or site.cookie in said or not json.loads(said)['entered_at']:
        bad.append('상태에 비밀번호나 쿠키가 있거나 들어온 때가 없다')
    old, new = site.cookie, put()
    if site.ask('/paste', {'text': 'x'})[0] != 401 or site.enter(new) != 200 or site.cookie == old:
        bad.append('새 비밀번호를 내도 앞의 브라우저가 남는다')
    return bad


def sizes(site) -> list[str]:
    """글과 그림의 한도, 그림이 아닌 것. 앞의 doors가 들어온 채다"""
    bad = []
    big = '아이템 종류: 반지\n' + 'x' * server.TEXT_MAX
    for what, path, body, size, code, say in (
            ('긴 글', '/paste', {'text': big}, None, 400, '너무 깁니다'), ('아주 긴 글', '/paste', {'text': 'x' * server.ASK_MAX}, None, 413, '너무 큽니다'),
            ('큰 그림', '/shot', b'x' * (server.SHOT_MAX + 1), None, 413, '너무 큽니다'), ('그림이 아닌 것', '/shot', b'<svg onload=alert(1)>', None, 400, '읽을 수 있는 그림이 아닙니다'),
            ('4K보다 큰 그림', '/shot', _png(7680, 4320), None, 400, '너무 큽니다'), ('아주 큰 수를 적은 그림', '/shot', _png(2**31 - 1, 2**31 - 1), None, 400, '너무 큽니다'),
            ('잘린 화면', '/shot', _png(1920, 800), None, 400, '화면 전체를'), ('머리만 있는 그림', '/shot', _png(1920, 1080), None, 400, '깨졌습니다'),
            ('아이템이 아닌 글', '/paste', {'text': '안녕'}, None, 400, 'Ctrl+C'), ('목록으로 온 물음', '/find', b'[1]', None, 400, '읽지 못했습니다')):
        got, text, _ = site.ask(path, body, size=size)
        if got != code or say not in text or '/tmp' in text or 'Traceback' in text:
            bad.append(f'{what}: {got} {text[:120]}')
    if site.ask('/../page.html', method='GET')[0] != 404 or site.ask('/etc/passwd', {})[0] != 404:
        bad.append('없는 자리에 답한다')
    return bad


def shots() -> list[str]:
    """붙인 화면이 창고면 재산, 사원이면 사원, 둘 다 아니면 까닭"""
    bad, no = [], ToolError('bad_input', '아니다')
    for stash, temple, want in (({'title': '재산'}, no, '재산'), (no, {'title': '사원'}, '사원'), (ToolError('outside', '그림을 못 받음'), {'title': '사원'}, '사원'), (no, no, '다시 찍어'), (ToolError('outside', '그림을 못 받음'), no, '그림을 못 받음')):
        out = io.BytesIO()
        Image.new('RGB', (1920, 1080)).save(out, 'JPEG')
        with mock.patch.object(server, 'stash', side_effect=[stash]), mock.patch.object(server, 'temple', side_effect=[temple]):
            code, x = server.answer(mock.Mock(line=server.Line()), server.shot, out.getvalue())
        if want not in str(x):
            bad.append(f'붙인 화면을 잘못 가른다: {want}이 아니라 {code} {x}')
    return bad


def values() -> list[str]:
    """밖에서 온 값이 선택이나 명령이 되지 못한다"""
    from app.market import commands
    bad, seen = [], []
    trap = f'web-trap-{os.getpid()}'      # 지금 폴더의 짧은 이름. 임시 폴더의 경로는 윈도우에서 길어 60자를 넘는다
    for word in ('--daemon', '--seller=x', f'$(touch {trap})', f'`touch {trap}`; touch {trap}', '-', '--'):
        with mock.patch.dict(commands.COMMANDS, {'find': commands.Cmd(commands._find_args, lambda a: seen.append(a), str)}):
            server._command(commands, 'find', server.find_args({'what': word, 'need': word, 'max': '5'}))
        a = seen[-1]
        if (a.base, a.need, a.max_ex, a.seller, a.wait) != (word, word, 5.0, None, False) or os.path.exists(trap):
            bad.append(f'값이 선택이 된다: {word} → {a}')
    for ask in ({'what': '반지', 'max': '--n=50'}, {'what': '반지', 'max': 'nan'}, {'what': '반지', 'max': '1e9'}, {'what': ['반지']}, {'what': '반' * 61}, {'what': ' '}):
        if not _error(server.find_args, ask):
            bad.append(f'잘못 적은 것을 받는다: {ask}')
    hidden = server._hide("없다: /app/data/x.json 과 '/tmp/shot-1/shot'")
    if '/app' in hidden or '/tmp' in hidden or server._hide('화염 / 냉기 https://poe.kakaogames.com/a') != '화염 / 냉기 https://poe.kakaogames.com/a':
        bad.append(f'파일 자리를 가리지 못한다: {hidden}')

    def broken(_ask):
        raise RuntimeError('/app/secret')
    with mock.patch.object(server.base, 'log', lambda *a, **k: None):
        code, x = server.answer(mock.Mock(line=server.Line()), broken, {})
    if code != 500 or 'secret' in json.dumps(x, ensure_ascii=False):
        bad.append('오류의 까닭이 화면에 나간다')
    return bad


def walls() -> list[str]:
    """막힌 길이 하나라도 없으면 열지 않는다"""
    bad, lines = [], ROUTE.split('\n')
    if server.walled(ROUTE, '') != '10.231.79.1':
        bad.append('막힌 길을 못 알아본다')
    for i, line in enumerate(lines):
        if line.startswith('*') and server.walled('\n'.join(lines[:i] + lines[i + 1:]), ''):
            bad.append(f'막히지 않은 길이 있는데 연다: {line}')
        if line.startswith('*') and server.walled(ROUTE.replace(line, line.replace('\t020', '\t000')), ''):
            bad.append(f'거절하지 않는 길을 막힌 것으로 본다: {line}')
    if server.walled(ROUTE, 'fe80 02 40 20 80 eth0') or server.walled(ROUTE, '', ['8.8.8.8/32']) or server.walled('', ''):
        bad.append('IPv6나 이 컴퓨터의 공인 주소가 열려 있는데 연다')
    with tempfile.TemporaryDirectory() as d:
        route = os.path.join(d, 'route')
        with open(route, 'w', encoding='ascii') as f:
            f.write(ROUTE)
        none = os.path.join(d, 'none')
        if server.wait_walls(0.2, route=route, inet6=none, probe=lambda _: False) or not server.wait_walls(0.2, route=route, inet6=none, probe=lambda _: True):
            bad.append('게이트웨이에 실제로 닿는지를 안 본다')
        if server.refused('127.0.0.1'):
            bad.append('닿는 곳을 막혔다고 본다')
        env = {'POE_WEB_HOURS': '1', 'POE_WEB_LOCAL': 'http://127.0.0.1:1', 'POE_WEB_WALLS': ''}      # 길이 안 막힌 이 컴퓨터에서 통째로 돌려 본다
        with mock.patch.dict(os.environ, env), mock.patch.object(server, 'WALL_SEC', 0.2), mock.patch.object(server, 'TALK', d), mock.patch.object(server, 'serve') as opened, \
                mock.patch.object(server, '_tunnel') as tunnel, mock.patch.object(server.signal, 'alarm'):
            if server.main() != 1 or opened.called or tunnel.called:
                bad.append('길이 안 막혔는데 연다')
    return bad


def rest(site) -> list[str]:
    """다섯 번 틀리면 꺼진다. 물음이 밀리면 받지 않는다. 임시 주소를 알아본다"""
    bad, line = [], server.Line()
    line._room = mock.Mock(acquire=lambda blocking: False)
    if 'busy' != _code(line.__enter__):
        bad.append('기다리는 물음에 한도가 없다')
    site.cookie = None
    got = [site.enter(f'wrong{i}') for i in range(server.WRONG)]
    if got != [403] * server.WRONG or not site.web.over.wait(2):
        bad.append(f'{server.WRONG}번 틀려도 안 꺼진다: {got}')
    said = '2026-12-29T05:00:00Z INF |  https://some-words-here.trycloudflare.com                 |'
    if server.tunnel_url(said) != 'https://some-words-here.trycloudflare.com' or server.tunnel_url('https://api.trycloudflare.com/tunnel') or server.tunnel_url('https://a.trycloudflare.com.evil.kr'):
        bad.append('임시 주소를 잘못 알아본다')
    web = mock.Mock(url=None)
    with mock.patch.object(server.subprocess, 'Popen', return_value=mock.Mock(stderr=['ERR status_code="429 Too Many Requests"\n'])):
        server._tunnel(web).heard.join(2)
    if not web.end.called:
        bad.append('임시 주소를 너무 자주 받아 막힌 것을 모른다')
    for local in (False, True):            # 게이트웨이로 답을 보내는 길은 시험(--no-tunnel)에만 연다
        with mock.patch.object(run, '_docker') as docker:
            run._wall('x', '10.231.79.1', [], local)
            run._run('x', '/x', 1, 8788 if local else None, [], [])
        wall, up = (' '.join(c.args) for c in docker.call_args_list)
        if ('sport' in wall, ' -p ' in up) != (local, local) or 'ipproto "$x" unreachable' not in wall or not all(n in wall for n in server.WALLS) or '--cap-drop ALL' not in up or 'NET_ADMIN' in up:
            bad.append(f'도커를 띄우는 선택이 다르다(시험 {local})')
    ends = {dst: ro for _, dst, ro in run._mounts('/x', True)} if os.path.exists(os.path.join(run.base.pob(), 'v', 'bin', 'python')) else {}
    if ends and {d for d, ro in ends.items() if not ro} != {'/app/data', '/app/talk', '/app/helper/helper-autosave/limit'}:
        bad.append(f'쓰기로 붙이는 자리가 다르다: {ends}')
    return bad


def _code(f):
    try:
        f()
    except ToolError as e:
        return e.code


def check() -> ToolStatus:
    if run.base.host.WINDOWS:
        return ToolStatus('web', True, '윈도우에서는 못 켜는 것이라 건너뜀', None)
    at = time.time()
    with tempfile.TemporaryDirectory(prefix='web-check-') as d, mock.patch.object(run, '_limit', lambda: d):
        talk = os.path.join(d, 'talk')
        os.makedirs(talk)
        site = _Site(talk)
        try:
            bad = doors(site, talk) + sizes(site) + shots() + values() + walls() + rest(site)
        finally:
            site.http.shutdown()
            site.http.server_close()
    return ToolStatus('web', not bad, ' / '.join(bad) or f'비밀번호, 쿠키, 머리말, 크기, 값, 막힌 길을 봄(도커와 터널은 안 띄움), {time.time() - at:.0f}초', None if not bad else 'app/web을 고친다')


if __name__ == '__main__':
    print(check())
