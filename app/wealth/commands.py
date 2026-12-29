"""poe wealth …"""
from app.base.cmd import Cmd
from app.contracts import StashRead, Wealth

from . import core


def _t(at):
    return at[5:16].replace('T', ' ')


def text(w: Wealth) -> str:
    out = [f'재산 {w.div:,.1f} div · 시세 {_t(w.prices_at)} poe.ninja, 1 div = {w.ex_per_div:g} ex']
    out += [f'{t.tab} 탭: {t.div:,.1f} div · {_t(t.at)}에 읽음 · 모름 {t.unknown}칸 · 시세 없음 {t.unpriced}종' + (f' · 가려져 앞서 읽은 값을 쓴 칸 {t.kept}개' if t.kept else '') for t in w.tabs]
    out += [f'  {x.ko} {x.n:,}개 · ' + ('시세 없음(합계에 안 넣음)' if x.div is None else f'{core.money(x.div)} div') for x in w.lines]
    if w.asking_div is not None:
        out.append(f'올려 둔 매물의 호가(팔린 돈이 아니라 합계에 안 넣음): {w.asking_div:,.1f} div · {w.asking_n}개 · {_t(w.asking_at)}에 봄')
    else:
        out.append('올려 둔 매물의 호가: 모름. poe ledger mine을 부르면 다음부터 나온다')
    if w.days:
        out.append('날마다')
        out += [f'  {d.day} {d.div:,.1f} div' + (f' · {core.changed(w.days[i - 1], d)}' if i else '') for i, d in list(enumerate(w.days))[-14:]]
    return '\n'.join(out)


def read_text(r: StashRead) -> str:
    unknown = sum(not c.id or c.n is None for c in r.cells)
    return '\n'.join([f'{r.tab} 탭 · {_t(r.at)} · 물건이 있거나 가려진 칸 {len(r.cells)}개, 그 가운데 모름 {unknown}개',
                      *(f'  {c.at}: {c.ko or c.id or "무엇인지 모름"} · ' + ('개수 모름' if c.n is None else f'{c.n:,}개') for c in r.cells)])


def _read_args(p):
    p.add_argument('shot', help='창고 화면 전체를 찍은 그림(16:9)')
    p.add_argument('--save', action='store_true', help='그 탭의 마지막 것으로 남긴다. 없으면 보기만 한다')


def _read(a):
    r = core.read(a.shot)
    if a.save:
        core.keep(r)
    return r


COMMANDS = {'wealth': Cmd(lambda p: None, lambda a: core.total(), text), 'wealth read': Cmd(_read_args, _read, read_text)}
