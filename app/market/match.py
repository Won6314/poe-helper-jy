"""저장된 매물이 조건에 맞는지 거래소처럼 본다. 창고에서 고르기(finds.shelf)와 제작의 검색 묶기(craft/shopping.py)가 함께 쓴다. 거래소에 묻지 않는다."""
import collections, datetime, functools
from app import gamedata
from app.base import ToolError
from app.contracts import FindQuery, Listing
from . import query, site

AFFIX = ('explicit', *query.AFFIX[1:])          # 접두나 접미인 줄. 거래소의 explicit은 이 넷을 더해 본다
FIXED = ('implicit', 'rune', 'enchant')
RARITY = {'rare': 'Rare', 'magic': 'Magic', 'normal': 'Normal', 'unique': 'Unique'}
HOURS = {'1hour': 1, '3hours': 3, '12hours': 12, '1day': 24, '3days': 72, '1week': 168, '2weeks': 336, '1month': 720, '2months': 1440}
TOP_QUALITY = 20                                # 거래소의 방어 수치는 품질 20%를 바른 것으로 친다(12-30과 01-01의 답 13개로 확인: 하한 850에 화면 수치 715인 것이 나온다)


@functools.cache
def pseudo() -> tuple[str, str, str]:
    """분열된 줄의 수, 빈 접두, 빈 접미의 거래소 번호"""
    return tuple(gamedata.needs(w)[0].stat for w in ('분열수1', '빈접두1', '빈접미1'))


def room(item) -> int:
    """접두와 접미가 저마다 몇 자리인가"""
    return 1 if item.rarity == 'Magic' else 0 if item.rarity != 'Rare' else 2 if (item.category or '').startswith('jewel') else 3


def fields(item) -> dict[str, float]:
    """아이템의 값들 {거래소 번호: 값}. 같은 옵션이 두 줄이면 더한다. 수가 없는 옵션은 줄의 수를 센다(마법사의 피의 겹친 유산)"""
    out, own, count = {}, [x for x in item.lines if x.side], collections.Counter(x.kind for x in item.lines)
    for x in item.lines:
        for stat, v in x.stats:
            for kind in (x.kind,) if x.kind in FIXED else {'explicit', x.kind or 'explicit'}:
                out[f'{kind}.{stat}'] = out.get(f'{kind}.{stat}', 0.0) + (1.0 if v is None else v)
    locks, prefix, suffix = pseudo()
    out[locks], out[query.CRAFTED] = count['fractured'], count['crafted']
    out[prefix], out[suffix] = (max(0, room(item) - sum(x.side == s for x in own)) if item.identified else 0 for s in 'PS')      # 미확인은 옵션이 안 보일 뿐 빈 칸이 아니다
    return out


def meets(n, values) -> bool:
    v = values.get(n.stat)
    return v is not None and (n.min is None or v >= n.min) and (n.max is None or v <= n.max)


def cannot(q: FindQuery) -> ToolError | None:
    """저장된 매물로는 알 수 없는 조건이면 그 까닭"""
    known = (*AFFIX, *FIXED)
    stats = [(n.stat, n.label) for n in (*q.need, *q.without, *(n for _, xs in q.some for n in xs))] + [(s, s) for _, xs in q.sums for s, _ in xs]
    bad = list(dict.fromkeys(label for stat, label in stats if stat.split('.')[0] not in known and stat not in (*pseudo(), query.CRAFTED)))
    return ToolError('bad_input', f"창고에서는 못 거르는 조건이다: {', '.join(bad)}. 거래소가 셈해 주는 합계나 주는 스킬이라 저장된 매물에 없다", '그 조건을 빼거나 --stock 없이 찾는다. 저항의 합은 --sum "60: 화저*1 냉저*1 번저*1 모든원소저항*3"처럼 적는다') if bad else None


@functools.lru_cache(4096)
def _named(want, have) -> bool:
    """이름이 같나. 조건은 영어로 적을 수 있고 저장된 이름은 한국어다"""
    return not want or want == have or bool(have) and want.isascii() and want in gamedata.english(have)


def _defence(item, name):
    """품질을 20%까지 바른 것으로 친 수치. 그 수치가 없는 장비는 0. 화면의 수치는 반올림한 것이라 0.5까지 더 클 수 있다(01-01: 에너지 보호막 83인 장화가 하한 100에 나온다)"""
    return (v + 0.5 if (v := item.props.get(name)) else 0.0) * (100 + TOP_QUALITY) / (100 + min(item.quality or 0, TOP_QUALITY))


def matches(q: FindQuery, x: Listing, values: dict[str, float] | None = None) -> bool:
    """저장된 매물이 조건에 맞나. values = 이미 셈해 둔 fields(x.item). 못 거르는 조건(cannot)은 맞지 않는 것으로 본다"""
    i, p = x.item, x.price
    within = lambda v, span: span == (None, None) or v is not None and (span[0] is None or v >= span[0]) and (span[1] is None or v <= span[1])
    if not (_named(q.base, i.base or i.name) and q.category in (None, i.category) and _named(q.unique, i.name) and _named(q.name, i.name) and q.seller in (None, x.seller)
            and (i.rarity == RARITY[q.rarity] if q.rarity in RARITY else q.rarity == 'any' or i.rarity != 'Unique') and q.corrupted in (None, i.corrupted) and within(i.ilvl, q.ilvl)
            and within(p and p.ex, q.price_ex) and (q.price_div is None or p is not None and p.currency == 'divine' and within(p.amount, q.price_div))
            and (q.sockets_min or 0) <= (i.sockets or 0) and (q.quality_min or 0) <= (i.quality or 0)):
        return False
    if q.listed_within and not (x.listed_at and datetime.datetime.fromisoformat(site.now()) - datetime.datetime.fromisoformat(x.listed_at) <= datetime.timedelta(hours=HOURS[q.listed_within])):
        return False
    if any(want is not None and want != any(y.kind == kind for y in i.lines) for kind, want in (('desecrated', q.desecrated), ('fractured', q.fractured), ('crafted', q.crafted))):
        return False
    if q.armour_only and not (i.props.get('방어도') and not i.props.get('회피') and not i.props.get('에너지 보호막')):
        return False
    if any((_defence(i, k) if k in query.DEFENCE else i.props.get(k, 0.0)) < v for k, v in q.props_min.items()):
        return False
    have = fields(i) if values is None else values
    return (all(meets(n, have) for n in q.need) and not any(meets(n, have) for n in q.without) and all(sum(meets(n, have) for n in xs) >= k for k, xs in q.some)
            and all(sum(have[s] * w for s, w in xs if s in have) >= low for low, xs in q.sums))
