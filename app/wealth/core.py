"""읽은 것을 남기고 시세를 붙여 더한다. 남기는 것: wealth/tabs/<탭>.json(탭마다 마지막 것), wealth/days.json(날마다의 합계)."""
import glob, os, time
from dataclasses import replace

from app import base, gamedata, market, ninja
from app.base import ToolError, dto
from app.contracts import OverlayCard, StashCell, StashRead, ToolStatus, Wealth, WealthDay, WealthLine, WealthTab

from . import icons, screen


def _ko(i):
    row = gamedata.name(i)
    return row.ko if row else None


def _load(tp, path, none):
    try:
        with open(path, encoding='utf-8') as f:
            return dto.load(tp, f.read())
    except FileNotFoundError:
        return none


def _tabs() -> list[StashRead]:
    return [_load(StashRead, p, None) for p in sorted(glob.glob(base.var('wealth', 'tabs', '*.json')))]


def _days() -> list[WealthDay]:
    return _load(list[WealthDay], base.var('wealth', 'days.json'), [])


def read(path: str, at: str | None = None) -> StashRead:
    """그림을 읽기만 한다. at = 찍은 때, 없으면 지금"""
    if not os.path.isfile(path):
        raise ToolError('bad_input', f'파일이 없다: {path}')
    icons.fetch()
    tab, seen = screen.scan(path)
    cells = tuple(StashCell(at=k, id=s.id, ko=s.id and _ko(s.id), n=s.n, old=None) for k, s in seen.items() if s.state != '빔')
    return StashRead(v=1, tab=tab, at=at or base.now(), cells=cells)


def take(path: str, at: str | None = None) -> Wealth:
    """읽어서 그 탭의 마지막 것으로 남기고, 합친 재산을 준다. 더 새로 찍은 것이 있으면 남기지 않고, 이번에 가려진 칸은 앞서 읽은 값을 이어 쓴다"""
    return keep(read(path, at))


def _joined(new: StashRead, old: StashRead) -> StashRead:
    """가려져 모르는 칸은 앞서 읽은 값을 그때와 함께 이어 쓴다. 바뀐 것이 보이면(다른 것이거나, 개수가 다르거나, 그 물건이 다른 칸으로 옮겨 갔으면) 모름 그대로 둔다"""
    was, moved = {c.at: c for c in old.cells}, {(c.at, c.id) for c in new.cells} - {(c.at, c.id) for c in old.cells}

    def one(c):
        o = was.get(c.at)
        if c.id and c.n is not None or not o or not o.id or o.n is None or c.id not in (None, o.id) or c.n not in (None, o.n) or any(i == o.id for _, i in moved):
            return c
        return replace(o, old=o.old or old.at)
    return replace(new, cells=tuple(map(one, new.cells)))


def keep(new: StashRead) -> Wealth:
    path = base.var('wealth', 'tabs', new.tab + '.json')
    with base.locked(base.var('wealth', 'keep')):
        old = _load(StashRead, path, None)
        if old and old.at > new.at:
            return total()
        base.write(path, dto.dump(_joined(new, old) if old else new))
        w = total()
        day = WealthDay(day=max(t.at for t in w.tabs)[:10], div=w.div, tabs=tuple(t.tab for t in w.tabs), unknown=sum(t.unknown + t.kept for t in w.tabs))
        days = [*(d for d in w.days if d.day < day.day), day]
        base.write(base.var('wealth', 'days.json'), dto.dump(days))
    return total()


def _asking(table):
    """마지막으로 찾아 둔 내 매물의 호가 -> (div | None, 매물 수, 본 때). 새로 찾지 않는다"""
    me = base.config().account
    found = next((r for r in market.history(1000) if me and (q := r.query) and q.seller == me and not (q.base or q.category or q.unique or q.name or q.need or q.some)), None)
    if not found:
        return None, 0, None
    worth = [x.price.amount * table.ex[x.price.currency] for x in found.listings if x.price and x.price.currency in table.ex]
    return sum(worth) / table.ex_per_div, len(worth), found.at


def total() -> Wealth:
    reads = _tabs()
    if not reads:
        raise ToolError('not_set', '읽어 둔 창고 화면이 없다', '창고의 오브 탭을 열고 찍은 그림으로 poe wealth read <그림> --save')
    table = ninja.prices()
    div = lambda i, n: table.ex[i] * n / table.ex_per_div if i in table.ex else None
    tabs, counts, names = [], {}, {}
    for r in reads:
        known = [c for c in r.cells if c.id and c.n is not None]
        tabs.append(WealthTab(tab=r.tab, at=r.at, div=sum(div(c.id, c.n) or 0. for c in known), unknown=len(r.cells) - len(known), unpriced=len({c.id for c in known if c.id not in table.ex}), kept=sum(c.old is not None for c in r.cells)))
        for c in known:
            counts[c.id], names[c.id] = counts.get(c.id, 0) + c.n, c.ko or c.id
    lines = [WealthLine(id=i, ko=names[i], n=n, div=div(i, n)) for i, n in counts.items()]
    asking, asking_n, asking_at = _asking(table)
    return Wealth(v=1, at=base.now(), prices_at=table.at, ex_per_div=table.ex_per_div, div=sum(t.div for t in tabs), tabs=tuple(tabs), lines=tuple(sorted(lines, key=lambda x: (x.div is None, -(x.div or 0)))),
                  asking_div=asking, asking_n=asking_n, asking_at=asking_at, days=tuple(_days()))


def changed(old: WealthDay, new: WealthDay) -> str:
    """앞날보다 늘거나 준 것. 견줄 수 없으면 그 까닭"""
    if set(old.tabs) != set(new.tabs):
        return '읽은 탭이 달라 앞날과 못 견줌'
    return f'{new.div - old.div:+,.1f} div' + (' (못 읽은 칸이 있어 정확하지 않음)' if old.unknown or new.unknown else '')


def money(x: float) -> str:
    return f'{x:,.1f}' if x >= 1 else f'{x:.2g}'


def card(w: Wealth, tab: str | None) -> OverlayCard:
    """게임 화면에 띄울 넉 줄까지의 카드. tab = 방금 읽은 탭"""
    lines = [f'재산 {w.div:,.1f} div (1 div = {w.ex_per_div:g} ex)', ' · '.join(f'{x.ko} {x.n:,}개 {money(x.div)}' for x in w.lines[:3] if x.div)]
    t = next((t for t in w.tabs if t.tab == tab), None)
    if t:
        lines.append(f'{t.tab} 탭: 모름 {t.unknown}칸 · 시세 없음 {t.unpriced}종' + (f' · 가려져 앞서 읽은 값을 쓴 칸 {t.kept}개' if t.kept else ''))
    if len(w.days) > 1 and set(w.days[-1].tabs) == set(w.days[-2].tabs):
        lines.append(f'{w.days[-2].day[5:]}보다 {changed(*w.days[-2:])}')
    return OverlayCard(slot='rare', title=None, lines=tuple(x[:90] for x in lines if x), tiles=(), ttl_sec=base.config().overlay_ttl.get('rare', 20))


def clean() -> int:
    """받다 끊겨 남은 그림 가운데 하루 지난 것을 지운다. 읽은 것과 날마다의 합계는 남긴다"""
    old = [p for p in glob.glob(base.var('wealth', 'icons', '*.new')) if time.time() - os.path.getmtime(p) > 86400]
    for p in old:
        os.remove(p)
    return len(old)


def health() -> ToolStatus:
    reads = _tabs()
    return ToolStatus('wealth', True, ' · '.join(f'{r.tab} 탭 {r.at[5:16].replace("T", " ")}' for r in reads) if reads else '읽어 둔 창고 화면이 없다', None)
