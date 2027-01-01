"""poe filter …"""
import collections

from app import filter as flt
from app.base.cmd import Cmd
from app.contracts import HideList


def _none(p):
    pass


def _build_args(p):
    p.add_argument('--stage', help='이번만 쓸 단계(S1~S4). 늘 바꾸려면 poe setting put pickup.stage')
    p.add_argument('--strictness', help='이번만 쓸 NeverSink 엄격함(4-VERY-STRICT)')


def _hide_args(p):
    p.add_argument('base', nargs='?', help='바로 숨길 고유 베이스(한국어나 영어). 안 적으면 목록만 보인다')
    p.add_argument('--on', action='store_true', help='한꺼번에 숨기기를 켠다. 없으면 숨길 목록만 보인다')
    p.add_argument('--install', action='store_true', help='바꾼 필터를 바로 게임 PC에 깐다')
    p.add_argument('--n', type=int, default=20, help='기준에 가까운 것부터 보일 베이스 수')


def _unhide_args(p):
    p.add_argument('base', help='숨긴 고유의 베이스(한국어나 영어)')
    p.add_argument('--install', action='store_true', help='바꾼 필터를 바로 게임 PC에 깐다')


def _run_hide(a):
    if a.base:
        s = flt.hide(a.base, force=True)
        return flt.install() if a.install else s
    if a.on:
        s = flt.hide_all(on=True)
        return flt.install() if a.install else s
    return flt.hides()


def _run_unhide(a):
    s = flt.unhide(a.base)
    return flt.install() if a.install else s


def _text(s):
    out = [f'NeverSink {s.have or "없음"}' + (f' (새 판 {s.latest})' if s.latest and s.latest != s.have else ''),
           f'단계 {s.stage or "없음"} · {s.strictness or "없음"} · ' + ' '.join(f'{t} {v}' for t, v in s.tiers.items()),
           '깔림: ' + ('만든 것이 없음' if not s.built_md5 else '만든 것과 같음' if s.built_md5 == s.installed_md5 else '만든 것과 다름 → poe filter install'),
           '게임이 읽은 필터: ' + {True: '우리 것', False: '다른 것. 게임 옵션에서 poe2-helper-ns를 고릅니다', None: '아직 모름 → poe filter loaded'}[s.loaded]]
    if s.hidden:
        out.append('숨긴 고유 베이스: ' + ', '.join(s.hidden.values()))
    return '\n'.join(out)


def _row(r):
    return f'{r.base}: ' + ', '.join(f'{ko} ' + (f'{p.ex:,.2f} ex(매물 {p.listings:,})' if p else '모름') for ko, p in r.uniques)


def _hide_text(x, n=20):
    if not isinstance(x, HideList):
        return _text(x)
    hidden, top = flt.state().hidden, lambda r: max((p.ex for _, p in r.uniques if p), default=0)
    cheap = sorted((r for r in x.rows if r.why is None), key=top, reverse=True)
    back = [r for r in x.rows if r.why and r.base_en in hidden]
    rolls = sorted((r for r in x.rows if r.why == '굴림이 값을 가름'), key=top, reverse=True)
    out = [f'닌자 기준({x.at[5:16].replace("T", " ")}) · 숨기는 선 {"모름" if x.below_ex is None else f"{x.below_ex:,.1f} ex"}, 굴림 여유 ×{x.room:g} · 한꺼번에 숨기기 ' + ('켬' if x.on else '꺼짐 → 켜기: poe filter hide --on'),
           f'숨길 베이스 {len(cheap)}개(지금 안 숨긴 것 {sum(r.base_en not in hidden for r in cheap)}개): ' + ', '.join(r.base for r in cheap),
           '남긴 까닭: ' + ', '.join(f'{w} {k}' for w, k in collections.Counter(r.why for r in x.rows if r.why).most_common()),
           f'숨길 것 가운데 비싼 것부터 {min(n, len(cheap))}개:', *('  ' + _row(r) for r in cheap[:n])]
    if rolls:
        out += [f'싸지만 좋은 굴림이 비싸다고 확인돼 남긴 것 {len(rolls)}개:', *(f'  {_row(r)} ← ' + ' / '.join(dict.fromkeys(s for _, s in r.swings)) for r in rolls)]
    if back:
        out += [f'지금 숨겼지만 다시 보일 것 {len(back)}개:', *(f'  [{r.why}] ' + _row(r) for r in back)]
    return '\n'.join(out)


COMMANDS = {
    'filter build': Cmd(_build_args, lambda a: flt.build(a.stage, a.strictness), _text),
    'filter install': Cmd(_none, lambda a: flt.install(), _text),
    'filter loaded': Cmd(_none, lambda a: flt.check_loaded(), _text),
    'filter news': Cmd(_none, lambda a: flt.news(), _text),
    'filter fetch': Cmd(lambda p: p.add_argument('version', help='NeverSink 판(1.0.3)'), lambda a: flt.fetch(a.version), _text),
    'filter hide': Cmd(_hide_args, _run_hide, _hide_text),
    'filter unhide': Cmd(_unhide_args, _run_unhide, _text),
}
