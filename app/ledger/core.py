"""ledger의 함수. 시각 인자는 '2026-12-25 05:33', '12-25 05:33', '05:33'(오늘)도 받고, 비우면 지금, '없음'이면 모름이다."""
from __future__ import annotations

import collections
import dataclasses
import datetime
import difflib
import json
import os
import re
from typing import Literal

from app import base, gamedata, live, market, ninja
from app.base import ToolError
from app.contracts import FindQuery, Item, ItemLine, LedgerItem, LedgerMoney, LedgerStep, LedgerSummary, Listing, Money, Sale, ToolStatus

from . import count, store

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    _LC = json.load(_f)

SAID, SEARCHED, HISTORY, ADVISED = "사용자 말", "거래소 조회", "상인 이력", "권함"
SOURCES = ("복사 글", SAID, "판매 화면", HISTORY, SEARCHED, count.GUESS)
ALLOWED = {"advised": (*SOURCES, ADVISED), "listed": SOURCES, "spent": SOURCES, "buy": SOURCES, "sold": (HISTORY, SAID, "판매 화면")}
CURRENCY = {"div": "divine", "디바인": "divine", "ex": "exalted", "엑잘": "exalted", "카오스": "chaos"}
MONEY_KO = {"산값": "buy", "총액": "spent", "권한값": "advised", "올린값": "listed", "판값": "sold"}
ITEM_KO = {"이름": "name", "베이스": "base", "종류": "category", "레벨": "ilvl", "만듦": "made", "방법": "way", "메모": "note", "처음": "start"}
STEP_KO = {"재료": "used", "재료비": "cost_ex", "선택지": "offered", "고른것": "pick", "옵션": "after", "시각": "at", "메모": "note"}
PART_KO = ("시각", "출처", "근거", "ex")       # '판값.시각'처럼 돈 칸 뒤에 붙인다
NONE = "없음"
FRESH_H = _LC["fresh_h"]
KST = datetime.timezone(datetime.timedelta(hours=9))
CLIP_MIN = _LC["clip_min"]
NOT_MOD = ("implicit", "rune", "enchant")


def bad(say: str, fix: str | None = None) -> ToolError:
    return ToolError("bad_input", say, fix)


# ---- 시각과 돈 ----

def _time(at: str) -> datetime.datetime:
    d = datetime.datetime.fromisoformat(at)
    return d.astimezone(KST) if d.tzinfo else d.replace(tzinfo=KST)


def when(at: str | None) -> str | None:
    if at is None:
        return store.now()
    if at == NONE:
        return None
    s = at.strip().replace("T", " ")
    today = store.now()
    if re.fullmatch(r"\d\d:\d\d(:\d\d)?", s):
        s = f"{today[:10]} {s}"
    elif re.match(r"\d\d-\d\d( |$)", s):
        s = f"{today[:4]}-{s}"
    try:
        return _time(s).isoformat(timespec="seconds")
    except ValueError:
        raise bad(f'시각을 읽을 수 없다: {at} (예: "12-25 05:33")')


def _until(at: str) -> datetime.datetime:
    """분까지만 적은 시각은 그 분의 끝까지로 본다."""
    d = _time(at)
    return d + datetime.timedelta(seconds=59) if d.second == 0 else d


def _hours(a: str, b: str) -> float:
    return abs((_time(a) - _time(b)).total_seconds()) / 3600


def _prices(at: str | None):
    """그 일의 때와 6시간 안의 시세표 | None. 옛일에 지금 시세를 넣지 않는다."""
    if not at or _hours(at, store.now()) > FRESH_H:
        return None
    try:
        table = ninja.prices()
    except ToolError:
        return None
    return table if _hours(at, table.at) <= FRESH_H else None


def entry(m: Money, at: str | None, source: str, ref: str | None) -> LedgerMoney:
    table = _prices(at)
    ex = m.ex
    if ex is None and m.currency == "exalted":
        ex = m.amount
    if ex is None and table:
        ex = ninja.to_ex(m.amount, m.currency).ex
    own = ex / m.amount if m.currency == "divine" and m.amount and ex is not None else None
    return LedgerMoney(money=dataclasses.replace(m, ex=ex), at=at, source=source, ref=ref, ex_per_div=own or (table.ex_per_div if table else None))


def then(m: Money, at: str | None) -> Money:
    """market은 지금 시세로 ex를 매겨 준다. 6시간보다 앞의 일이면 그 ex를 버린다."""
    return entry(dataclasses.replace(m, ex=None), at, "", None).money


def read_money(text: str, ex: float | None = None) -> tuple[Money, bool]:
    """'약 1.2 div' -> (Money, 약인가). ex는 적은 때를 아는 entry가 채운다."""
    m = re.fullmatch(r"\s*(약\s*)?(\d+(?:\.\d+)?)\s*(\S+)\s*", text or "")
    if not m:
        raise bad(f'값을 읽을 수 없다: {text} (예: "70 div", "1 chaos", "15 ex")')
    cur = CURRENCY.get(m[3], m[3])
    if cur not in ("divine", "exalted", "chaos"):
        row = gamedata.name(cur)
        if row is None:
            raise bad(f"모르는 화폐다: {m[3]}")
        cur = row.id
    return Money(amount=float(m[2]), currency=cur, ex=ex), bool(m[1])


def _source(kind: str, source: str) -> str:
    if source not in ALLOWED[kind]:
        raise bad(f'출처 "{source}"는 여기서 받지 않는다. 쓸 수 있는 것: {", ".join(ALLOWED[kind])}')
    return source


def _cost(used: tuple[str, ...], at: str | None) -> tuple[tuple[str, ...], float | None]:
    """바른 것 -> (한국어 이름, ex). 하나라도 값을 모르면 None."""
    table, names, total = _prices(at), [], 0.0
    for word in used:
        name, n = re.fullmatch(r"(.+?)(?: x(\d+))?", word.strip()).groups()
        row = gamedata.name(name)
        names.append((row.ko if row else name) + (f" x{n}" if n else ""))
        one = table.ex.get(row.id) if table and row else None
        total = None if total is None or one is None else total + one * int(n or 1)
    return tuple(names), round(total, 1) if used and total is not None else None


# ---- 옵션 ----

def mods(it: Item) -> tuple[ItemLine, ...]:
    return tuple(x for x in it.lines if x.kind not in NOT_MOD)


def _bag(lines) -> collections.Counter:
    return collections.Counter(x.text for x in lines)


def _sums(lines) -> dict[str, list[float]]:
    """{수를 뺀 글: 수의 합}. 상인 이력은 같은 옵션 둘을 한 줄로 더해 보인다."""
    out: dict[str, list[float]] = {}
    for text in (t for x in lines if x.kind not in NOT_MOD for t in x.text.split("\n")):
        v = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]
        k = re.sub(r"\d+(?:\.\d+)?", "#", text)
        out[k] = [round(a + b, 2) for a, b in zip(out[k], v)] if k in out else v
    return out


def _last(d: LedgerItem) -> tuple[ItemLine, ...]:
    return d.steps[-1].after if d.steps else d.start


def _clips(word: str):
    """그 글자가 든 복사 글을 새것부터 (Clip, Item)."""
    for c in sorted(live.clips(CLIP_MIN), key=lambda c: _time(c.at), reverse=True):
        if word in c.text:
            try:
                yield c, gamedata.read_clip(c.text)
            except ToolError:
                continue


def own_clips(d: LedgerItem):
    """이 아이템의 복사 글. 마법 아이템은 레어가 되면 이름이 바뀌므로 이름은 견주지 않는다."""
    magic = d.base in d.name
    for c, it in _clips(d.base):
        if (it.base, it.ilvl) == (d.base, d.ilvl) and (magic or it.name == d.name):
            yield c, it


# ---- 적기 ----

def _get(no: int) -> LedgerItem:
    path = store.paths().get(no)
    if not path:
        raise ToolError("not_found", f"장부에 {no}번이 없다", "poe ledger")
    return store.read(path)


def enter(name: str | None, listing: str | None, money: Money | None, way: str | None, at: str | None, source: str, note: str | None,
          base_ko: str | None = None, lines: tuple[str, ...] = ()) -> LedgerItem:
    """buy의 속. 복사 글이 없을 때 명령이 베이스와 옵션을 글로 준다."""
    _source("buy", source)
    ref, t, it, start = None, when(at), None, ()
    if listing:
        got = market.listing(listing)
        it, ref = got.item, listing
        if money is None:
            money, source = got.price and then(got.price, t), SEARCHED
            note = " · ".join(filter(None, [note, f"산 값은 {got.seen_at[5:16].replace(chr(84), chr(32))}에 본 호가"])) if money else note
    elif base_ko:
        it = gamedata.read_lines(base_ko, list(lines)) if lines else None
    else:
        for c, x in _clips(name or ""):
            if x.base and (at is None or t and _time(c.at) <= _until(t)) and (not name or name in (x.name or x.base)):
                it, t = x, t if at else c.at
                break
        if it is None and name:
            try:
                u = gamedata.unique(name)
                it = dataclasses.replace(u, ilvl=None, lines=())        # 굴림을 모르므로 옵션은 비운다
            except ToolError:
                pass
        if it is None:
            raise ToolError("not_found", "맞는 복사 글이 없다. 게임에서 복사하거나, 매물 번호나 베이스를 적는다", 'poe ledger buy "이름" --base "베이스"')
    if it is not None:
        start = mods(it)
    base_ko = (it and it.base) or base_ko
    if not base_ko:
        raise bad("베이스를 모른다", 'poe ledger buy "이름" --base "베이스"')
    with store.lock():
        return store.save(LedgerItem(
            v=store.V, id=max(store.paths(), default=0) + 1, name=(it and it.name) or name or base_ko, base=base_ko, category=it.category if it else None,
            ilvl=it.ilvl if it else None, made=None, way=way, note=note or "", buy=entry(money, t, source, ref) if money else None, spent=None,
            start=start, steps=(), advised=(), listed=(), sold=None))


def buy(name: str | None, listing: str | None, money: Money | None, way: str | None, at: str | None, source: str, note: str | None) -> LedgerItem:
    return enter(name, listing, money, way, at, source, note)


def step(item: int, used: tuple[str, ...], lines: tuple[str, ...], offered: tuple[str, ...], cost_ex: float | None, at: str | None) -> LedgerItem:
    if not used:
        raise bad("바른 것을 적는다")
    d, t, name, after = _get(item), when(at), None, ()
    if lines:
        after = mods(gamedata.read_lines(d.base, list(lines)))
    elif t:
        known = [x.at for x in (d.buy, *d.steps) if x and x.at]
        since = max(map(_time, known), default=None)
        for c, it in own_clips(d):
            if _time(c.at) > _until(t):
                continue
            # 바르기 전에 복사한 글이면 바른 뒤로 적지 않는다
            if (since is None or _time(c.at) > since) and _bag(mods(it)) != _bag(_last(d)):
                after, name, t = mods(it), it.name, c.at
            break
    names, ex = _cost(used, t)
    with store.lock():
        d = _get(item)
        s = LedgerStep(at=t, used=names, cost_ex=ex if cost_ex is None else cost_ex, before=(), after=after, offered=offered, pick=None, note=None)
        return store.save(dataclasses.replace(d, name=name or d.name, made=True if d.made is None else d.made, steps=(*d.steps, s)))


def _linked(items: list[LedgerItem]) -> set[str]:
    return {d.sold.ref for d in items if d.sold and d.sold.source == HISTORY and d.sold.ref}


def money(item: int, kind: Literal["advised", "listed", "sold", "spent"], money: Money, source: str, ref: str | None, at: str | None) -> LedgerItem:
    if kind not in ("advised", "listed", "sold", "spent"):
        raise bad(f"모르는 돈 칸: {kind}")
    e = entry(money, when(at), _source(kind, source), ref)
    with store.lock():
        d = _get(item)
        if kind in ("advised", "listed"):
            return store.save(dataclasses.replace(d, **{kind: (*getattr(d, kind), e)}))
        if getattr(d, kind):
            ko = "판값" if kind == "sold" else "총액"
            raise bad(f"{item}번에는 이미 {ko}이 적혀 있다", f"poe ledger fix {item} {ko} …")
        if kind == "sold" and source == HISTORY and ref in _linked(store.items()):
            raise bad("이미 다른 장부 아이템에 이어진 판매다")
        return store.save(dataclasses.replace(d, **{kind: e}))


def _split(value: str) -> list[str]:
    return [x.strip() for x in value.split(" / ") if x.strip()]


def _number(value: str, kind: type):
    try:
        return kind(value)
    except ValueError:
        raise bad(f"수를 적는다: {value}")


def _fix_money(e: LedgerMoney | None, key: str, part: str, value: str | None) -> LedgerMoney:
    if not part:
        m, about = read_money(value)
        source = count.GUESS if about else ADVISED if key == "advised" else SAID
        return entry(m, e.at if e else store.now(), _source(key, source), None)
    if e is None:
        raise bad("값이 아직 없다. 값부터 적는다")
    if part == "시각":
        t = when(value or NONE)
        if t and e.at and _hours(t, e.at) <= FRESH_H:
            return dataclasses.replace(e, at=t)
        return entry(dataclasses.replace(e.money, ex=None), t, e.source, e.ref)       # 다른 때의 시세로 매긴 ex는 버린다
    if part == "출처":
        return dataclasses.replace(e, source=_source(key, value or ""))
    if part == "근거":
        return dataclasses.replace(e, ref=value)
    ex = None if value is None else _number(value, float)
    own = ex / e.money.amount if ex is not None and e.money.currency == "divine" and e.money.amount else e.ex_per_div
    return dataclasses.replace(e, money=dataclasses.replace(e.money, ex=ex), ex_per_div=own)


def _fix_step(d: LedgerItem, n: int, field: str, value: str | None) -> LedgerItem:
    s, key = _step(d, n), STEP_KO.get(field, field)
    if key not in STEP_KO.values():
        raise bad(f"모르는 칸: {field}. 단계에 쓸 수 있는 칸: {', '.join(STEP_KO)}")
    if key == "used":
        if not value:
            raise bad("바른 것은 비울 수 없다")
        names, ex = _cost(tuple(x.strip() for x in value.split(",")), s.at)
        new = {"used": names, "cost_ex": ex}
    elif value is None:
        new = {key: () if key in ("offered", "after") else None}
    elif key == "cost_ex":
        new = {key: _number(value, float)}
    elif key == "offered":
        new = {key: tuple(_split(value))}
    elif key == "after":
        new = {key: mods(gamedata.read_lines(d.base, _split(value)))}
    elif key == "at":
        new = {key: when(value)}
    else:
        if key == "pick" and s.offered and value not in s.offered:
            raise bad(f"고른 것이 선택지에 없다: {value}. 선택지: {' / '.join(s.offered)}")
        new = {key: value}
    steps = list(d.steps)
    steps[n - 1] = dataclasses.replace(s, **new)
    return dataclasses.replace(d, steps=tuple(steps))


def _fix_item(d: LedgerItem, field: str, value: str | None) -> LedgerItem:
    word, _, part = field.partition(".")
    if word in MONEY_KO or word in MONEY_KO.values():
        key = MONEY_KO.get(word, word)
        if part and part not in PART_KO:
            raise bad(f"모르는 칸: {field}. 돈 칸 뒤에는 {', '.join(PART_KO)}")
        old = getattr(d, key)
        many = key in ("advised", "listed")                  # 이력은 마지막 것을 고치거나 지운다
        e = (old[-1] if old else None) if many else old
        new = None if value is None and not part else _fix_money(e, key, part, value)
        return dataclasses.replace(d, **{key: (*old[:-1], *((new,) if new else ())) if many else new})
    key = ITEM_KO.get(field, field)
    if key not in ITEM_KO.values():
        raise bad(f"모르는 칸: {field}. 쓸 수 있는 칸: {', '.join([*ITEM_KO, *MONEY_KO])}")
    if value is None:
        if key in ("name", "base"):
            raise bad("이름과 베이스는 비울 수 없다")
        new = {"note": "", "start": ()}.get(key)
    elif key == "ilvl":
        new = _number(value, int)
    elif key == "made":
        if value not in ("예", "아니오"):
            raise bad("만듦은 예나 아니오로 적는다")
        new = value == "예"
    elif key == "start":
        new = mods(gamedata.read_lines(d.base, _split(value)))
    else:
        new = value
    return dataclasses.replace(d, **{key: new})


def _step(d: LedgerItem, n: int) -> LedgerStep:
    if not 1 <= n <= len(d.steps):
        raise bad(f"{d.id}번의 단계는 {len(d.steps)}개다: {n}")
    return d.steps[n - 1]


def fix(item: int, field: str, value: str | None, step: int | None = None) -> LedgerItem:
    with store.lock():
        d = _get(item)
        return store.save(_fix_item(d, field, value) if step is None else _fix_step(d, step, field, value))


def drop_step(item: int, step: int) -> LedgerItem:
    with store.lock():
        d = _get(item)
        _step(d, step)
        return store.save(dataclasses.replace(d, steps=d.steps[:step - 1] + d.steps[step:]))


# ---- 보기 ----

def show(item: int | str) -> LedgerItem:
    if isinstance(item, int) or item.isdigit():
        return _get(int(item))
    items = store.items()
    hit = [d for d in items if item in d.name]
    if len(hit) == 1:
        return hit[0]
    if hit:
        raise bad("여럿이 맞는다. 번호로 본다: " + ", ".join(f"{d.id} {d.name}({d.base})" for d in hit[-20:]))
    near = difflib.get_close_matches(item, [d.name for d in items], 3, 0.3)
    raise ToolError("not_found", f'장부에 "{item}"이 없다' + (f". 비슷한 이름: {', '.join(near)}" if near else ""), "poe ledger")


def summary(n: int = 8, month: str | None = None) -> LedgerSummary:
    return count.total(store.items(month), n, len(unlinked()))


# ---- 거래소 ----

def match(items, s: Sale) -> list[LedgerItem]:
    """이름, 베이스, 레벨, 마지막 옵션이 모두 맞는 장부 아이템."""
    key, bag = (s.item.name or s.item.base, s.item.base, s.item.ilvl), _sums(s.item.lines)
    return [d for d in items if (d.name, d.base, d.ilvl) == key and _last(d) and _sums(_last(d)) == bag]


def _link() -> None:
    """잠금을 쥔 채로 부른다. 이름, 베이스, 레벨, 옵션이 모두 맞는 장부가 하나일 때만 판 값을 채운다."""
    items = {d.id: d for d in store.items()}
    done = _linked(list(items.values()))
    for s in store.sales():
        if s.key in done:
            continue
        hit = match(items.values(), s)
        if len(hit) != 1:
            continue
        d = hit[0]
        same = d.sold and d.sold.source != HISTORY and (d.sold.money.amount, d.sold.money.currency) == (s.price.amount, s.price.currency)
        if d.sold is None or same:
            items[d.id] = store.save(dataclasses.replace(d, sold=entry(s.price, s.at, HISTORY, s.key)))
            done.add(s.key)


def sync_sales(force: bool = False) -> LedgerSummary:
    """force면 6시간을 기다리지 않고 받는다. 사람이 부를 때만 쓴다."""
    got = [dataclasses.replace(s, price=then(s.price, s.at)) for s in market.sales(0 if force else FRESH_H)]
    with store.lock():
        store.add_sales(got)
        _link()
    return summary()


def unlinked() -> list[Sale]:
    done = _linked(store.items())
    return sorted((s for s in store.sales() if s.key not in done), key=lambda s: s.at, reverse=True)


def sold() -> list[Sale]:
    """받아 둔 판매 전부. 새것부터"""
    return sorted(store.sales(), key=lambda s: s.at, reverse=True)


def linked() -> dict[str, int]:
    """판매 이력의 번호 -> 그것을 판 값으로 적은 장부의 번호"""
    return {d.sold.ref: d.id for d in store.items() if d.sold and d.sold.ref}


def my_listings() -> list[Listing]:
    """올려 둔 것을 받고, 장부의 것 하나에만 맞으면 바뀐 올린 값을 더한다."""
    me = base.config().account
    if not me:
        raise ToolError("not_set", "내 계정 이름이 설정에 없다", f"{base.settings('config.json')}의 account에 이름#번호를 적는다")
    q = FindQuery(base=None, category=None, unique=None, name=None, seller=me, rarity="any", need=(), some=(), without=(), ilvl=(None, None),
                  corrupted=None, desecrated=None, fractured=None, crafted=None, sockets_min=None, quality_min=None, armour_only=False, listed_within=None,
                  price_ex=(None, None), price_div=None, count=50, patient=False, note="내 매물(장부)", props_min={}, sums=())
    rows = list(market.find(q).listings)
    many = collections.Counter((x.item.name or x.item.base, x.item.base, x.item.ilvl) for x in rows)
    with store.lock():
        open_ = collections.defaultdict(list)
        for d in store.items():
            if not d.sold:
                open_[d.name, d.base, d.ilvl].append(d)
        for x in rows:
            key = (x.item.name or x.item.base, x.item.base, x.item.ilvl)
            if not x.price or many[key] > 1 or len(open_[key]) != 1:
                continue
            d = open_[key][0]
            if d.listed and (d.listed[-1].money.amount, d.listed[-1].money.currency) == (x.price.amount, x.price.currency):
                continue
            store.save(dataclasses.replace(d, listed=(*d.listed, entry(then(x.price, x.listed_at), x.listed_at, SEARCHED, x.no or x.id))))
    return rows


def backup() -> str:
    with store.lock():
        return store.backup()


def health() -> ToolStatus:
    try:
        n = len(store.items())
        return ToolStatus("ledger", True, f"장부 {n}개, 받은 판매 {len(store.sales())}건", None)
    except ToolError as e:
        return ToolStatus("ledger", False, e.say, e.fix)
