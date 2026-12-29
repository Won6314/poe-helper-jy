"""poe web …"""
from app import web
from app.base.cmd import Cmd


def _none(p):
    pass


def _start_args(p):
    p.add_argument('--hours', type=float, default=4, help='이만큼 지나면 저절로 꺼진다(12까지)')
    p.add_argument('--no-tunnel', dest='port', nargs='?', type=int, const=8788, metavar='포트', help='시험: 밖에 열지 않고 이 컴퓨터의 127.0.0.1에만 연다')


def _when(at):
    return at[5:16].replace('T', ' ')


def _text(s):
    if not s.on:
        return '꺼져 있다. 켜기: poe web start'
    out = [('이미 켜져 있다' if s.already else '켜져 있다') + f'. {_when(s.until)}에 저절로 꺼진다' + ('' if s.tunnel else ' (시험: 이 컴퓨터에서만 열린다)'), f'주소: {s.url}']
    if s.password:
        return '\n'.join(out + [f'비밀번호: {s.password}', '- 브라우저에서 주소를 열고 비밀번호를 친다. 비밀번호는 한 번 쓰면 끝이고, 다섯 번 틀리면 화면이 꺼진다.',
                                '- 브라우저를 닫았거나 다른 PC로 옮기면 poe web password로 새로 낸다. 다 쓰면 poe web stop.'])
    out.append(f'들어온 때: {_when(s.entered_at)}' if s.entered_at else '아직 아무도 안 들어왔다')
    return '\n'.join(out + ['비밀번호를 모르면 poe web password로 새로 낸다. 앞서 들어온 브라우저는 끊긴다'] * s.already)


COMMANDS = {
    'web start': Cmd(_start_args, lambda a: web.start(a.hours, a.port), _text),
    'web stop': Cmd(_none, lambda a: web.stop(), lambda s: '껐다. 주소는 닫혔고 베낀 자료는 지웠다'),
    'web status': Cmd(_none, lambda a: web.status(), _text),
    'web password': Cmd(_none, lambda a: web.password(), _text),
}
