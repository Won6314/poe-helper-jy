"""매물 창고 helper-autosave/listings.db. 받은 매물은 어느 길로 왔든 모두 여기에 한 줄씩 쌓인다(표 stock).

값은 올린 그대로 두고, ex는 꺼낼 때의 시세로 셈한다. 시각은 모두 한국 시각 글이라 글자 차례가 시간 차례다.
"""
import datetime, functools, json, sqlite3
from app import base, gamedata, ninja
from app.base import ToolError, dto
from app.contracts import Item, Listing, Money, TextTable
from . import query, site

COLS = ('id', 'category', 'base', 'rarity', 'ilvl', 'item', 'same', 'amount', 'currency', 'seller', 'listed_at', 'gold', 'capped', 'first_seen', 'seen_at', 'gone_at', 'search')
FIRST = ('id', 'first_seen', 'search')          # 다시 봐도 안 바뀌는 칸
KST = datetime.timezone(datetime.timedelta(hours=9))


def korean(t):
    """거래소의 UTC 시각 -> 한국 시각"""
    return datetime.datetime.fromisoformat(t).astimezone(KST).isoformat(timespec='seconds') if t else None


def ago(hours):
    return (datetime.datetime.fromisoformat(site.now()) - datetime.timedelta(hours=hours)).isoformat(timespec='seconds')


def con():
    c = sqlite3.connect(base.var('listings.db'), timeout=60)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    if c.execute('PRAGMA user_version').fetchone()[0] == 0:
        with c:
            c.execute('BEGIN IMMEDIATE')            # 두 프로세스가 함께 처음 열어도 한쪽만 옮긴다
            if c.execute('PRAGMA user_version').fetchone()[0] == 0:
                c.execute(f"CREATE TABLE stock({', '.join(x + (' TEXT PRIMARY KEY' if x == 'id' else '') for x in COLS)}) WITHOUT ROWID")
                c.execute('CREATE INDEX stock_when ON stock(category, listed_at)')
                if c.execute("SELECT 1 FROM sqlite_master WHERE name='listings'").fetchone():
                    from . import old           # 옛 창고가 있을 때만. 새로 만든 저장소에는 이 파일이 없다
                    old.stock(c)
                c.execute('PRAGMA user_version=1')
    if (v := c.execute('PRAGMA user_version').fetchone()[0]) != 1:
        raise ToolError('bad_input', f'listings.db의 판이 다르다: {v}')
    return c


def insert(c, rows, again=''):
    c.executemany(f"INSERT INTO stock({','.join(COLS)}) VALUES({','.join('?' * len(COLS))}) ON CONFLICT(id) DO {again or 'NOTHING'}", [[r.get(x) for x in COLS] for r in rows])


AGAIN = 'UPDATE SET ' + ', '.join(f'{x}=excluded.{x}' for x in COLS if x not in (*FIRST, 'capped')) + ', capped=CASE WHEN excluded.capped=0 THEN 0 ELSE stock.capped END'      # 값 한도 없는 검색에서도 나왔으면 0


def same(item, id):
    """같은 물건을 다시 올렸는지 가르는 열쇠: 베이스, 아이템 레벨, 옵션 값이 모두 같다. 옵션을 못 읽은 것은 저마다 다르다"""
    lines = sorted(json.dumps(x.stats) for x in item.lines if x.kind not in ('implicit', 'rune', 'enchant'))
    return json.dumps([item.base, item.ilvl, lines]) if lines else id


# ---- 원문 -> Listing ----

def money(amount, currency):
    return None if amount is None or not currency else Money(amount, currency, None if (u := _unit(currency)) is None else amount * u)


def _unit(currency):
    t = _table()
    return t.ex.get(currency) if t else None


def _table():
    try:
        return ninja.prices()
    except ToolError:
        return None


def read(raw: dict, at: str, whole: str = '', capped: bool | None = None) -> Listing:
    """거래소의 매물 원문 하나 -> Listing. at = 받은 때, whole = 이 물건만의 주소를 못 만들 때 쓸 검색의 주소"""
    item, l = gamedata.read_listing(raw), raw.get('listing') or {}
    pr, seller = l.get('price') or {}, (l.get('account') or {}).get('name')
    return Listing(no=None, id=raw['id'], item=item, price=money(pr.get('amount'), pr.get('currency')), seller=seller, listed_at=korean(l.get('indexed')), seen_at=at, alive=not raw.get('gone'),
                   gold=l.get('fee'), capped=capped, search='', url=query.item_url(item, seller, whole))


def read_all(raws: dict, at: str, whole: str = '', capped: bool | None = None) -> list[Listing]:
    """받은 답 -> 살아 있는 매물들. 하나를 못 읽었다고 나머지를 버리지 않는다"""
    out = []
    for i, raw in raws.items():
        if not raw or raw.get('gone') or not raw.get('item'):
            continue
        try:
            out.append(read(raw, at, whole, capped))
        except ToolError as e:
            base.log('market', 'read_fail', id=i, error=e.say[:300])
    return out


def put(listings: list[Listing], gone: list[str] = ()):
    """본 매물을 쌓고 사라진 번호를 적는다"""
    rows = [{'id': x.id, 'category': x.item.category, 'base': x.item.base, 'rarity': x.item.rarity, 'ilvl': x.item.ilvl, 'item': dto.dump(x.item), 'same': same(x.item, x.id),
             'amount': x.price and x.price.amount, 'currency': x.price and x.price.currency, 'seller': x.seller, 'listed_at': x.listed_at, 'gold': x.gold,
             'capped': None if x.capped is None else int(x.capped), 'first_seen': x.seen_at, 'seen_at': x.seen_at, 'search': x.search} for x in listings]
    c = con()
    with c:
        insert(c, rows, AGAIN)
        c.executemany('UPDATE stock SET gone_at=? WHERE id=? AND gone_at IS NULL', [(site.now(), i) for i in gone])
    c.close()


def gone_of(raws: dict) -> list[str]:
    return [i for i, raw in raws.items() if not raw or raw.get('gone')]


# ---- 꺼내기 ----

@functools.lru_cache(20000)
def _item(text):
    return dto.load(Item, text)


def _listing(r, table):
    u = table and table.ex.get(r['currency'])
    item = _item(r['item'])
    return Listing(no=None, id=r['id'], item=item, price=None if r['amount'] is None or not r['currency'] else Money(r['amount'], r['currency'], u and r['amount'] * u), seller=r['seller'],
                   listed_at=r['listed_at'], seen_at=r['seen_at'], alive=False if r['gone_at'] else None, gold=r['gold'], capped=None if r['capped'] is None else bool(r['capped']), search=r['search'] or '',
                   url=query.item_url(item, r['seller'], ''))


def rows(where='1', args=()):
    c = con()
    out = c.execute(f'SELECT * FROM stock WHERE {where}', args).fetchall()
    c.close()
    return out


def get(ids) -> dict[str, Listing]:
    ids, table, out = list(ids), _table(), {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        out.update({r['id']: _listing(r, table) for r in rows(f"id IN ({','.join('?' * len(part))})", part)})
    return out


def recent(ids, hours) -> dict[str, Listing]:
    """그 가운데 hours 안에 보았고 사라진 것을 본 적이 없는 것"""
    since = ago(hours)
    return {i: x for i, x in get(ids).items() if x.alive is None and x.seen_at >= since}


def seen(hours, category=None) -> list[Listing]:
    """hours 안에 본, 사라진 것을 본 적이 없는 매물. 다시 올린 것은 늦은 것 하나만"""
    table = _table()
    return [_listing(r, table) for r in newest(rows('seen_at>=? AND gone_at IS NULL' + ' AND category=?' * bool(category), [ago(hours), *([category] if category else [])]))]


def newest(rs):
    """다시 올린 것은 늦은 것 하나만"""
    best = {}
    for r in rs:
        when = (r['listed_at'] or '', r['first_seen'])
        if r['same'] not in best or best[r['same']][0] < when:
            best[r['same']] = when, r
    return [r for _, r in best.values()]


def stock(category: str | None, base: str | None = None, hours: int = 48, alive_only: bool = True) -> list[Listing]:
    """올린 지 hours 안의 레어 매물. 다시 올린 것은 늦은 것 하나만, 값이 없거나 시세를 모르는 것은 뺀다. 거래소에 묻지 않는다"""
    on = [(k, v) for k, v in (('category', category), ('base', base)) if v]
    rs = newest(rows(' AND '.join(["rarity='Rare'", 'listed_at>=?'] + [k + '=?' for k, _ in on]), [ago(hours)] + [v for _, v in on]))
    table = _table()
    return [_listing(r, table) for r in rs if not (alive_only and r['gone_at']) and r['amount'] and table and r['currency'] in table.ex]


def stock_count(category: str, since: str) -> int:
    return rows_count("category=? AND rarity='Rare' AND first_seen>?", (category, since))


def rows_count(where='1', args=()):
    c = con()
    n = c.execute(f'SELECT COUNT(*) FROM stock WHERE {where}', args).fetchone()[0]
    c.close()
    return n


def stock_table(category: str | None = None) -> TextTable:
    """부위마다(부위를 주면 베이스마다) 얼마나 쌓였나"""
    key, where, args = ('base', 'category=?', [category]) if category else ('category', '1', [])
    c = con()
    got = c.execute(f"SELECT COALESCE({key}, '그 밖') k, COUNT(*) n, SUM(listed_at>=?) f, SUM(gone_at IS NOT NULL) g, COUNT(DISTINCT search) q, COALESCE(SUM(capped), 0) v FROM stock WHERE {where} GROUP BY 1 ORDER BY 2 DESC", [ago(48), *args]).fetchall()
    c.close()
    if category and not got:
        raise ToolError('not_found', f'쌓인 매물이 없는 부위: {category}')
    return TextTable('쌓인 매물' + (f' · {category}' if category else ''), ('베이스' if category else '부위', '모두', '올린 지 이틀 안', '사라짐', '서로 다른 검색', '값 한도 검색에서 온 것'),
                     tuple(tuple(str(r[k] or 0) for k in 'knfgqv') for r in got), (f"모두 {sum(r['n'] for r in got)}개",))
