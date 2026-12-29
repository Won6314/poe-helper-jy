"""모은 목록(watch/<이름>.json)을 다시 보고, 모양마다 얼마나 빨리 사라지는지 센다. 언제 처음 보고 언제 사라졌는지는 창고가 안다."""
import collections, datetime, difflib, json, os, statistics
from dataclasses import replace
from app import base
from app.base import ToolError, dto
from app.contracts import FindResult, TextTable, WatchReport
from . import finds, site, store

BANDS = ((1, '1 이하'), (5, '1~5'), (10, '5~10'), (20, '10~20'), (float('inf'), '20 초과'))      # div
# 모양: 값을 크게 가르는 옵션이 무엇무엇 붙었나. (이름, 거래소 번호들, 값 | None = 아무 값)
SHAPES = (('근접+2', ('stat_9187492',), 2), ('원소적용', ('stat_3362812763',), None),
          ('원소저항', ('stat_3372524247', 'stat_4220027924', 'stat_1671376347', 'stat_2901986750'), None),
          ('카오스', ('stat_2923486259',), None), ('이중', ('stat_378817135', 'stat_3393628375', 'stat_3465022881'), None))
LEAST = 3


def _path(name):
    if not name or '/' in name or name.startswith('.'):
        raise ToolError('bad_input', f'목록 이름으로 쓸 수 없다: {name}')
    return base.var('watch', name + '.json')


def load(name) -> WatchReport:
    try:
        with open(_path(name), encoding='utf-8') as f:
            d = json.load(f)
    except FileNotFoundError:
        names = [f[:-5] for f in os.listdir(base.var('watch', '')) if f.endswith('.json')]
        raise ToolError('not_found', f'그런 목록이 없다: {name}. 비슷한 것: ' + (', '.join(difflib.get_close_matches(name, names, 3, 0.2)) or '없음'), 'poe find … --save <이름>') from None
    if 'v' not in d:
        from . import old
        return old.watch(d)
    return dto.build(WatchReport, d)


def _save(w):
    base.write(_path(w.name), dto.dump(w))
    return w


def save_watch(name: str, result: FindResult, add: bool) -> WatchReport:
    """add면 이미 있는 목록에 새 매물만 더한다. 아니면 새로 쓴다"""
    path, new = _path(name), [replace(x, no=None) for x in result.listings]
    with base.locked(path):
        rows = {}
        if add and os.path.exists(path):
            rows = {x.id: x for x in load(name).listings}
        rows.update({x.id: x for x in new})
        xs = tuple(rows.values())
        gone = sum(x.alive is False for x in xs)
        return _save(WatchReport(v=1, name=name, checked_at=result.at, same=len(xs) - gone, gone=gone, lower=0, higher=0, listings=xs))


def watch(name: str) -> WatchReport:
    """남아 있는 것을 다시 받아 앞서 본 값과 견준다. 이미 사라진 것은 다시 묻지 않는다. 한도로 못 물은 것은 alive=None으로 남고 다음에 먼저 묻는다"""
    w = load(name)
    now = {x.id: x for x in finds.refresh(sorted((x for x in w.listings if x.alive is not False), key=lambda x: (x.alive is not None, x.seen_at)), patient=True)}
    with base.locked(_path(name)):                  # 받는 동안 목록이 늘었을 수 있다
        w, n, out = load(name), collections.Counter(), []
        for x in w.listings:
            y = now.get(x.id, x)
            out.append(y)
            a, b = x.price, y.price
            if y.alive is False:
                n['gone'] += 1
            elif y.alive is None:
                pass
            elif a is None or b is None or (a.amount, a.currency) == (b.amount, b.currency):
                n['same'] += 1
            else:
                same_money = a.currency == b.currency
                n['lower' if (b.amount < a.amount if same_money else (b.ex or 0) < (a.ex or 0)) else 'higher'] += 1
        return _save(WatchReport(v=1, name=name, checked_at=site.now(), same=n['same'], gone=n['gone'], lower=n['lower'], higher=n['higher'], listings=tuple(out)))


# ---- 사라지는 빠르기 ----

def _shape(item):
    v = [s for x in item.lines if x.kind not in ('implicit', 'rune', 'enchant') for s in x.stats]
    return '+'.join(n for n, ids, want in SHAPES if any(s in ids and want in (None, x) for s, x in v)) or '저항 없음'


def _hours(a, b):
    return (datetime.datetime.fromisoformat(b) - datetime.datetime.fromisoformat(a)).total_seconds() / 3600


def flow(names: tuple[str, ...], by_base: bool = False) -> TextTable:
    """이름은 모은 목록이나 부위("armour.gloves" = 그 부위에 쌓인 것 전부). 거래소에 묻지 않는다"""
    rs = {}
    for name in names:
        got = store.rows("category=? AND rarity='Rare'", (name,))
        if not got:
            ids = [x.id for x in load(name).listings]
            got = [r for i in range(0, len(ids), 500) for r in store.rows(f"id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500])]
        rs.update({r['id']: r for r in got})
    if not rs:
        raise ToolError('not_found', f"창고에 그 매물이 없다: {', '.join(names)}")
    xs = store.get(rs)
    end = max(r['gone_at'] or r['seen_at'] for r in rs.values())
    start = min(r['first_seen'] for r in rs.values())
    days, table = _hours(start, end) / 24, store.money(1, 'divine')
    late = {r['id'] for r in store.newest(rs.values())}
    G = collections.defaultdict(list)
    for i, r in rs.items():
        G[(f"{r['base']} · " if by_base else '') + _shape(xs[i].item)].append(r)
    out, few = [], 0
    for shape, group in sorted(G.items(), key=lambda g: -len(g[1])):
        if len(group) < LEAST:
            few += len(group)
            continue
        first = [r for r in group if not (r['gone_at'] and r['id'] not in late)]         # 사라졌는데 같은 물건이 더 늦게 올라온 것은 다시 올린 것이다
        gone = [r for r in first if r['gone_at']]
        seen = sum(_hours(r['first_seen'], r['gone_at'] or r['seen_at']) for r in first) / 24
        lasted = [_hours(r['listed_at'], r['gone_at']) for r in gone if r['listed_at']]
        bands, lo = [], 0
        for hi, label in BANDS:
            at = [r for r in first if xs[r['id']].price and xs[r['id']].price.ex and table and table.ex and lo < xs[r['id']].price.ex / table.ex <= hi]
            lo = hi
            bands += [f"{label}: {sum(bool(r['gone_at']) for r in at)}/{len(at)}"] if at else []
        out.append((shape, str(len(group)), str(sum(bool(r['listed_at']) and _hours(r['listed_at'], end) < 24 for r in group)), str(len(group) - len(first)), str(len(gone)), f'{len(gone) / days:.1f}' if days else '-',
                    f'{len(gone) / seen:.2f}' if seen else '-', ' · '.join(bands), f'{statistics.median(lasted):.0f}시간 이하' if lasted else '-'))
    notes = [f'{len(rs)}개, 본 시간 {days * 24:.1f}시간({start[5:16]}~{end[5:16]})', '사라짐에는 주인이 내린 것이 섞여 많아야 이만큼이고, 올라와서 다음 검색 전에 팔린 것은 못 센다']
    return TextTable('모양마다 사라지는 빠르기: ' + ', '.join(names), ('모양', '본 매물', '하루 안에 올라온 것', '다시 올림', '사라짐', '하루에 사라진 수', '하나가 하루에 사라질 비율', '값대(div)마다 사라짐/본 것', '올린 뒤 사라질 때까지(중앙값)'),
                     tuple(out), tuple(notes + ([f'본 매물이 {LEAST}개보다 적은 모양의 {few}개는 뺐다'] if few else [])))
