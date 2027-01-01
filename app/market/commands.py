"""poe find, share, watch, stock, limit"""
import re
from app import base, gamedata
from app.base import ToolError
from app.base.cmd import Cmd
from app.contracts import FindResult, LimitState, Listing, ReadySearch, TextTable, WatchReport
from . import cards, query, store
from .finds import COLLECT, SHELF_H, STORED_H, browse, find_tiers, history, off, saved, shelf
from .limit import LANES, NAMES, limits, line, span, urgent
from .watch import flow, save_watch, watch

BRIEF = (1, 5, 10, 20, 40)


# ---- 글 ----

def _listing(x, when='', odd=()):
    """when = 검색한 때. 그보다 앞서 본 값이면 언제 본 것인지 적는다"""
    i = x.item
    head = ' '.join(filter(None, [x.no or x.id[:12], cards.price(x), f'(~{x.price.ex:.1f} ex)' if x.price and x.price.ex is not None else '', i.name, i.base, f'i{i.ilvl}' if i.ilvl else '', *cards.extra(i)]))
    tail = ' · '.join(filter(None, [(x.listed_at or '')[:10], {False: '사라짐', True: '있음', None: ''}[x.alive], f'{x.seen_at[5:16].replace("T", " ")}에 본 값' + ('. 차례가 안 맞아 값이 바뀐 듯하다' if x.id in odd else '') if x.seen_at < when else '']))
    line = lambda y: (f'{y.side}{y.tier or "?"}:' if y.side else '') + y.text.replace('\n', ' / ') + {'fractured': '(분열)', 'desecrated': '(훼손)', 'crafted': '(제작)'}.get(y.kind, '')
    return f'{head} · {tail}\n     ' + ' | '.join([line(y) for y in i.lines if y.text and y.kind != 'enchant'] + list(i.unknown))


def _one(x):
    """매물 하나만 볼 때(stock 1395.1). 언제 본 호가인지를 붙인다"""
    return f'{_listing(x)}\n     {x.seen_at[5:16].replace("T", " ")}에 본 호가. 지금 있는지는 poe share {x.no or x.id[:12]} --print'


def _cut(r):
    if not r.cut:
        return []
    return ['매물이 너무 많아 거래소가 일부만 보여 상한을 낮춰 다시 찾았다. 첫째가 최저가다. 그 뒤는 사이에 빠진 것이 있을 수 있다'] if r.first_is_cheapest else \
        ['주의: 매물이 너무 많아 거래소가 일부만 보였다. 더 싼 것이 있을 수 있으니 이 값을 시세로 쓰지 않는다. --max-ex를 첫째 값보다 조금 낮게 걸어 다시 찾는다']


def _result(r):
    note, *more = (r.note or '').split('\n')
    if r.via == '창고':
        return '\n'.join([f'번호 {r.no} · {r.at[5:16]} · {note}' if r.no else note, *more, *(_listing(x, r.at) for x in r.listings)])
    head = f'검색 {r.no} · {r.total}건 중 싼 순 {len(r.listings)}개 · {r.at[5:16]} (호가) · {r.via}' + (f'({r.via_why})' if r.via_why else '') + ''.join(f' · {t}' for t in (r.query and r.query.note, note) if t)
    odd = off(list(r.listings))
    return '\n'.join([head, *_cut(r), *more, *(_listing(x, r.at, odd) for x in r.listings)])


class _Brief(list):
    """--brief: 싼 순 몇 번째의 값만"""


class _History(list):
    """--list: 검색마다 한 줄"""


def _past(r):
    first = r.listings[0] if r.listings else None
    return f"{r.no} · {r.at[5:16]} · {(r.query.note if r.query else r.note) or ''} · {len(r.listings)}개" + (f' · 첫째 {first.item.name or first.item.base} {cards.price(first)}' if first else '')


def _brief(r):
    note = (r.note or '').split('\n')[0]
    return '\n'.join([f'검색 {r.no} · {r.total}건 · ' + ' · '.join(f'{k}번째 {cards.price(r.listings[k - 1])}' for k in BRIEF if k <= len(r.listings)) + f' · {r.at[11:16]} (호가)' + (f' · {note}' if note else ''), *_cut(r)])


def _table(t):
    return '\n'.join([f'[{t.title}]', '| ' + ' | '.join(t.columns) + ' |', '|---' * len(t.columns) + '|', *('| ' + ' | '.join(r) + ' |' for r in t.rows), *t.notes])


def _watch(w):
    left = sum(x.alive is None for x in w.listings)
    return f'{w.name}: {len(w.listings)}개 가운데 그대로 {w.same} · 사라짐 {w.gone} · 값 내림 {w.lower} · 값 올림 {w.higher}' + (f' · 이번에 못 물음 {left}(다음에 이것부터 묻는다)' if left else '') + f' · {w.checked_at[5:16]}'


def _limits(xs):
    out = {}
    for x in xs:
        out.setdefault(x.policy, []).append(x)
    x = max(out['search_pob'], key=lambda x: x.window_sec)
    wait, common, user = (line(x.limit, x.window_sec, x.policy, k) for k in LANES)
    left = lambda n: f'{max(0, n - x.used)}번 남음({n}까지)'
    head = f'{span(x.window_sec)} 검색 {x.used}/{x.limit} · 공용 {left(common)} · 급하지 않은 것 {left(wait)} · 사용자 몫 {max(0, user - max(common, x.used))}번'
    return head + '\n' + '\n'.join(f"{NAMES[k]}: "+ ' · '.join(f'{span(x.window_sec)} {x.used}/{x.limit}' for x in v) + (f' · 막힘, {v[0].blocked_until[11:19]}에 풀림' if v[0].blocked_until else '') for k, v in out.items())


def text(x) -> str:
    if isinstance(x, _Brief):
        return '\n'.join(map(_brief, x))
    if isinstance(x, _History):
        return '\n'.join(map(_past, x)) or '검색 기록이 없다'
    if isinstance(x, list):
        return _limits(x) if x and isinstance(x[0], LimitState) else ('\n' if x and isinstance(x[0], WatchReport) else '\n\n').join(map(text, x)) or '없다'
    if isinstance(x, str):
        return x
    return {FindResult: _result, Listing: _one, TextTable: _table, WatchReport: _watch, ReadySearch: lambda r: f'{r.label}\n{r.command}\n{r.url}'}[type(x)](x)


# ---- find ----

def _span(s, name):
    if s is None:
        return None, None
    m = re.fullmatch(r'(\d+(?:\.\d+)?)?(~)?(\d+(?:\.\d+)?)?', s)
    if not m or not (m[1] or m[3]):
        raise ToolError('bad_input', f'{name}은 60, 60~70, ~70처럼 적는다: {s}')
    n = lambda x: None if x is None else float(x) if '.' in x else int(x)
    return n(m[1]), n(m[3])


def _sum(s):
    """"60: 화저*1 냉저*1 모든원소저항*3" -> (60, ((옵션 번호, 무게), …))"""
    low, _, rest = s.partition(':')
    try:
        pairs = [w.rpartition('*') for w in rest.split()]
        return float(low), tuple((gamedata.needs(word)[0].stat, float(k)) for word, _, k in pairs)
    except ValueError:
        raise ToolError('bad_input', f'--sum은 "60: 화저*1 모든원소저항*3"처럼 적는다: {s}') from None


def to_query(a):
    """인자 -> FindQuery. 문법은 gamedata.needs 하나다"""
    bases = (a.base,) if a.base else ()

    def needs(t):
        return gamedata.needs(t, bases or tuple(gamedata.bases(a.cat)) if '@' in t and (bases or a.cat) else ()) if t.strip() else ()
    some = []
    for s in a.any:
        n, colon, rest = s.partition(':')
        if not colon or not n.strip().isdigit():
            raise ToolError('bad_input', f'--any는 "2: 물리9 화염9"처럼 적는다(이 가운데 2개 이상): {s}')
        some.append((int(n), needs(rest)))
    kinds = [k for k in ('rare', 'magic', 'normal') if getattr(a, k)] + ([a.rarity] if a.rarity else []) + (['unique'] if a.unique else [])
    if len(set(kinds)) > 1:
        raise ToolError('bad_input', f'등급을 둘 이상 줬다: {", ".join(kinds)}')
    without = needs(a.nots)
    yes = lambda k: True if getattr(a, k) else False if getattr(a, 'un' + k) else None
    flags = {k: yes(k) for k in ('corrupted', 'desecrated', 'fractured', 'crafted')}
    if a.clean or a.craft:
        flags.update(corrupted=False, desecrated=False)
    if a.clean:
        flags['fractured'] = False
    if a.craft:                                     # 반제품: 접두 셋이 다 차 있어 훼손과 엑잘티드가 접미로만 간다. 심연 뼈 옵션은 65부터
        without += gamedata.needs('빈접두1')
    top = [x for x in (a.max_ex, a.max) if x is not None]
    return query.new(base=a.base, category=a.cat, unique=a.unique, name=a.name, seller=a.seller, rarity=kinds[0] if kinds else 'any' if a.seller else 'nonunique', need=needs(a.need), some=tuple(some), without=without,
                     ilvl=_span(a.ilvl or ('65~' if a.craft else None), '--ilvl'), sockets_min=a.sockets, quality_min=a.quality, armour_only=a.pure_ar, listed_within=a.recent, price_ex=(a.min_ex, min(top, default=None)),
                     price_div=_span(a.div, '--div') if a.div else None, count=a.n if a.collect is None else a.collect, patient=a.wait, sums=tuple(map(_sum, a.sum)),
                     props_min={k: v for f, k in query.FLAGS.items() if (v := getattr(a, f.replace('-', '_'))) is not None},
                     note=' '.join(x for x in (a.base or a.cat or a.seller or a.name, a.unique, a.need, *a.any) if x), **flags)


def _find_args(p):
    p.add_argument('--base', help='한국어 베이스 "토파즈 반지"')
    p.add_argument('--cat', help='종류 armour.gloves, accessory.ring …')
    p.add_argument('--unique', help='고유 이름')
    p.add_argument('--name', help='레어 이름의 글자')
    p.add_argument('--seller', help='판매자 "계정#번호"가 올린 것 전부')
    p.add_argument('--need', default='', help='모두 있어야 하는 옵션 "생명100 카저15~20 화염@60"')
    p.add_argument('--any', action='append', default=[], help='"2: 물리9 화염9 번개9" = 이 가운데 2개 이상. 여러 번 줄 수 있다')
    p.add_argument('--not', dest='nots', default='', help='있으면 빼는 옵션')
    for k in ('rare', 'magic', 'normal'):
        p.add_argument('--' + k, action='store_true')
    p.add_argument('--rarity', choices=query.RARITY, help='안 적으면 고유만 뺀다')
    for k, ko in (('corrupted', '타락'), ('desecrated', '훼손'), ('fractured', '분열'), ('crafted', '제작 옵션')):
        p.add_argument('--' + k, action='store_true', help=f'{ko}된 것만')
        p.add_argument('--un' + k, action='store_true', help=f'{ko}된 것은 빼고')
    p.add_argument('--clean', action='store_true', help='타락, 훼손, 분열이 없는 것')
    p.add_argument('--craft', action='store_true', help='반제품: 타락과 훼손이 없고 접두가 다 찬 것')
    p.add_argument('--pure-ar', action='store_true', help='방어도만 있는 장비')
    p.add_argument('--ilvl', help='79나 79~82')
    p.add_argument('--sockets', type=int, help='홈이 이만큼 이상')
    p.add_argument('--quality', type=int, help='품질이 이만큼 이상')
    p.add_argument('--gem-level', type=int, help='젬 레벨이 이만큼 이상')
    p.add_argument('--area-level', type=int, help='지역 레벨이 이만큼 이상')
    for k, ko in (('ar', '방어도'), ('ev', '회피'), ('es', '에너지 보호막')):
        p.add_argument('--' + k, type=float, help=f'아이템의 {ko}가 이만큼 이상')
    p.add_argument('--sum', action='append', default=[], help='"60: 화저*1 냉저*1 모든원소저항*3" = 무게를 곱해 더한 합이 60 이상. 여러 번 줄 수 있다')
    p.add_argument('--recent', choices=query.WITHIN, help='이 안에 올라온 것')
    p.add_argument('--min-ex', type=float)
    p.add_argument('--max-ex', type=float)
    p.add_argument('--max', type=float, help='--max-ex와 같다')
    p.add_argument('--div', help='디바인으로 올린 것만 이 값대로 "5~20"')
    p.add_argument('--n', type=int, default=10, help=f'받을 매물 수({query.MOST}까지)')
    p.add_argument('--collect', nargs='?', const=COLLECT, type=int, metavar='수', help=f'비교하려고 이만큼 모아 받는다(안 적으면 {COLLECT}, {query.MOST}까지). 처음 {query.PAGE}개는 검색 한 번, 그 뒤는 앞의 값과 겹치게 물어 100개에 2~3번')
    p.add_argument('--wait', action='store_true', help='급하지 않은 검색: 한도의 절반까지만 쓴다. 1분 안에 자리가 안 나면 멈추고 풀리는 시각을 알린다')
    p.add_argument('--urgent', action='store_true', help='사용자가 직접 시킨 한 건에만. 공용 한도가 다 찼을 때 사용자 몫으로 찾는다. --wait, --tiers와 함께 못 쓴다')
    p.add_argument('--tiers', nargs='?', const='~4.9 5~19.9 20~', help='디바인 값대마다 따로 찾는다')
    p.add_argument('--save', help='찾은 것을 이 이름의 목록으로 저장')
    p.add_argument('--pool', help='이 이름의 목록에 새 매물만 더하기')
    p.add_argument('--brief', action='store_true', help='몇 번째로 싼 값만 한 줄로')
    p.add_argument('--fresh', action='store_true', help='앞의 답과 저장된 매물을 쓰지 않고 거래소에서 새로 받는다')
    p.add_argument('--stock', nargs='?', const=STORED_H, type=int, metavar='시간', help=f'거래소에 묻지 않고 창고에서 이 시간 안에 본 매물만 거른다(안 적으면 {STORED_H}, {SHELF_H}까지)')
    p.add_argument('--list', nargs='?', const=20, type=int, help='지난 검색 목록')


def _fresh(a):
    """묵은 값을 쓰면 안 되는 찾기: 값을 보려는 것(--brief, --tiers), 지켜볼 목록에 넣을 것(--save, --pool), 한 사람이 올린 것(--seller)"""
    return bool(a.fresh or a.brief or a.tiers or a.save or a.pool or a.seller)


def _find(a):
    if a.urgent and (a.wait or a.tiers or a.list):
        raise ToolError('bad_input', '--urgent는 사용자가 직접 시킨 검색 한 건에만 쓴다. --wait, --tiers, --list와 함께 못 쓴다')
    if a.list:
        return _History(history(a.list))
    q = to_query(a)
    if a.stock is not None:
        if a.urgent or a.wait or a.fresh or a.brief or a.tiers or a.save or a.pool:
            raise ToolError('bad_input', '창고에서 고를 때(--stock)는 거래소에 묻지 않는다. --urgent, --wait, --fresh, --brief, --tiers, --save, --pool과 함께 못 쓴다')
        return shelf([q], a.stock)
    if a.urgent:
        base.log('market', 'urgent', query=q.note)
        with urgent():
            got = [browse(q, _fresh(a))]
    elif a.tiers:
        got = find_tiers(q, tuple(_span(b, '--tiers') if '~' in b else _span(b + '~', '--tiers') for b in a.tiers.split()))
    else:
        got = [browse(q, _fresh(a))]
    for name, add in ((a.save, False), (a.pool, True)):
        for i, r in enumerate(got if name else ()):
            save_watch(name, r, add or i > 0)
    return _Brief(got) if a.brief else got if a.tiers else got[0]


def _share_args(p):
    p.add_argument('picks', nargs='+', help='1328.1 = 검색 1328의 첫째, 1328 = 그 검색 전부')
    p.add_argument('--title', default='매물 링크')
    p.add_argument('--print', dest='only_print', action='store_true', help='띄우지 않고 글만 본다')


def _share(a):
    if a.only_print:
        return cards.card(tuple(a.picks), {})
    ok, said = cards.share(tuple(a.picks), a.title, {})
    return '채팅에 띄웠다' if ok else '채팅에 못 띄웠다. 아래를 답에 붙인다\n\n' + said


def _watch_args(p):
    p.add_argument('names', nargs='+')
    p.add_argument('--flow', action='store_true', help='모양마다 하루에 얼마나 사라지나. 이름 자리에 부위(armour.gloves)를 주면 쌓인 것 전부')
    p.add_argument('--by-base', action='store_true')


def _watch_all(a):
    """한도에 걸리면 앞에서 본 목록은 보여 주고, 못 본 목록과 풀리는 시각을 적는다"""
    if a.flow:
        return flow(tuple(a.names), a.by_base)
    out = []
    for i, name in enumerate(a.names):
        try:
            out.append(watch(name))
        except ToolError as e:
            if e.code != 'blocked' or not out:
                raise
            return [*out, f"못 본 목록: {' '.join(a.names[i:])} · {e.say}"]
    return out


def _stock_args(p):
    p.add_argument('what', nargs='?', help='부위(armour.gloves)나 매물 번호')


def _stock(a):
    return saved(a.what) if a.what and re.fullmatch(r'\d+\.\d+|[0-9a-f]{8,64}', a.what) else store.stock_table(a.what)


COMMANDS = {
    'find': Cmd(_find_args, _find, text),
    'share': Cmd(_share_args, _share, text),
    'watch': Cmd(_watch_args, _watch_all, text),
    'stock': Cmd(_stock_args, _stock, text),
    'limit': Cmd(lambda p: None, lambda a: limits(), text),
}
