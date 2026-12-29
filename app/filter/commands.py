"""poe filter …"""
from app import filter as flt
from app.base.cmd import Cmd


def _none(p):
    pass


def _build_args(p):
    p.add_argument('--stage', help='이번만 쓸 단계(S1~S4). 늘 바꾸려면 poe setting put pickup.stage')
    p.add_argument('--strictness', help='이번만 쓸 NeverSink 엄격함(4-VERY-STRICT)')


def _text(s):
    out = [f'NeverSink {s.have or "없음"}' + (f' (새 판 {s.latest})' if s.latest and s.latest != s.have else ''),
           f'단계 {s.stage or "없음"} · {s.strictness or "없음"} · ' + ' '.join(f'{t} {v}' for t, v in s.tiers.items()),
           '깔림: ' + ('만든 것이 없음' if not s.built_md5 else '만든 것과 같음' if s.built_md5 == s.installed_md5 else '만든 것과 다름 → poe filter install'),
           '게임이 읽은 필터: ' + {True: '우리 것', False: '다른 것. 게임 옵션에서 poe2-helper-ns를 고릅니다', None: '아직 모름 → poe filter loaded'}[s.loaded]]
    if s.hidden:
        out.append('숨긴 고유 베이스: ' + ', '.join(s.hidden.values()))
    return '\n'.join(out)


COMMANDS = {
    'filter build': Cmd(_build_args, lambda a: flt.build(a.stage, a.strictness), _text),
    'filter install': Cmd(_none, lambda a: flt.install(), _text),
    'filter loaded': Cmd(_none, lambda a: flt.check_loaded(), _text),
    'filter news': Cmd(_none, lambda a: flt.news(), _text),
    'filter fetch': Cmd(lambda p: p.add_argument('version', help='NeverSink 판(1.0.3)'), lambda a: flt.fetch(a.version), _text),
    'filter unhide': Cmd(lambda p: p.add_argument('base', help='숨긴 고유의 베이스(한국어나 영어)'), lambda a: flt.unhide(a.base), _text),
}
