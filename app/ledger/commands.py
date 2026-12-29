"""poe ledger …"""
from __future__ import annotations

import collections
import re

from app.base import ToolError
from app.base.cmd import Cmd
from app.contracts import LedgerItem, LedgerMoney, LedgerSummary, Listing, Money, Sale

from . import core, count

SHORT = {"divine": "div", "exalted": "ex"}
SIDE = {"P": "접두", "S": "접미"}
KIND = {"fractured": "분열", "desecrated": "훼손", "crafted": "제작"}


# ---- 글 ----

def _amount(m: Money) -> str:
    return f"{m.amount:g} {SHORT.get(m.currency, m.currency)}"


def _m(e: LedgerMoney | None) -> str:
    return "모름" if not e else ("약 " if e.source == count.GUESS else "") + _amount(e.money)


def _t(at: str | None) -> str:
    return at[5:16].replace("T", " ") if at else "시각 모름"


def _by(e: LedgerMoney) -> str:
    return " · ".join(filter(None, [_t(e.at), e.source, e.ref]))


def _ex(ex: float | None, rate: float | None) -> str:
    return "모름" if ex is None else f"{ex / rate:.1f} div" if rate and abs(ex) >= rate / 2 else f"{ex:.0f} ex"


def _div(x: float | None) -> str:
    return "모름" if x is None else f"{x:.1f} div" if abs(x) >= 1 else f"{x:.2f} div"


def _put(d: LedgerItem) -> str:
    return _m(d.spent) if count.both(d) is None else _ex(count.both(d), count.rate(d))


def _net(d: LedgerItem) -> str:
    x = count.net(d)
    return ("약 " if x is not None and count.guessed(d) else "") + _div(x)


def _line(x) -> str:
    kind = f"({KIND[x.kind]})" if x.kind in KIND else None
    return " ".join(filter(None, [SIDE.get(x.side, "자리 모름"), x.tier and f"T{x.tier}", x.text.replace("\n", " / "), kind]))


def _changes(a, b) -> list[str]:
    old, new = (collections.Counter((x.side, x.text) for x in y) for y in (a, b))
    out = ["  - " + _line(x) for x in a if (x.side, x.text) in old - new] + ["  + " + _line(x) for x in b if (x.side, x.text) in new - old]
    return out or ["  바뀐 옵션 없음"]


def item_text(d: LedgerItem) -> str:
    made = {True: "만든 것", False: "만든 것 아님", None: "만든 것인지 모름"}[d.made]
    out = [f"{d.id}. {d.name} · {d.base} · 아이템 레벨 {d.ilvl or '모름'} · {made} · 방법 {d.way or '모름'}",
           f"산 값: {_m(d.buy)}" + (f" ({_by(d.buy)})" if d.buy else "")]
    out += ["처음 옵션", *("  " + _line(x) for x in d.start)] if d.start else ["처음 옵션: 모름"]
    for i, s in enumerate(d.steps, 1):
        out.append(f"단계 {i}: {' + '.join(s.used)} · {_ex(s.cost_ex, None)} ({_t(s.at)})")
        if s.offered:
            out.append("  선택지: " + " / ".join(s.offered))
        if s.offered or s.pick:
            out.append("  고른 것: " + (s.pick or "모름"))
        if not s.after:
            out.append("  바른 뒤 옵션: 모름(맞는 복사 글이 없음)")
        elif not s.before:
            out += ["  바르기 전 옵션은 모름. 바른 뒤", *("    " + _line(x) for x in s.after)]
        else:
            out += _changes(s.before, s.after)
        if s.note:
            out.append("  메모: " + s.note)
    both = count.both(d)
    out += [f"재료비: {_ex(count.cost(d), count.rate(d))}", f"들어간 돈: {_put(d)}" + (f" ({_by(d.spent)})" if d.spent and both is None else "")]
    if d.spent and both is not None and d.spent.money.ex is not None and abs(d.spent.money.ex - both) > 0.05 * both:
        out.append(f"  적어 둔 총액 {_m(d.spent)}과 5% 넘게 다름")
    for ko, es in (("권한 값", d.advised), ("올린 값", d.listed)):
        out.append(f"{ko}: " + (" → ".join(f"{_m(e)} ({_by(e)})" for e in es) or "모름"))
    out += [f"판 값: {_m(d.sold)}" + (f" ({_by(d.sold)})" if d.sold else ""), f"남은 돈: {_net(d)}"]
    return "\n".join(out + ([f"메모: {d.note}"] if d.note else []))


def _row(d: LedgerItem) -> str:
    return (f"  {d.id}. {d.name} · {d.base} · 산 값 {_m(d.buy)} · 재료비 {_ex(count.cost(d), count.rate(d))} · 들어간 돈 {_put(d)} · 권한 값 {_m(d.advised[-1] if d.advised else None)}"
            f" · 올린 값 {_m(d.listed[-1] if d.listed else None)} · 판 값 {_m(d.sold)} · 남은 돈 {_net(d)}")


def _way(way: str, made: int, sold: int, left: float | None) -> str:
    return f"  {way}: 만든 것 {made} · 팔린 것 {sold} · 남은 돈 평균 {_div(left)}" + (" · 표본이 3개보다 적음" if sold < 3 else "")


def summary_text(s: LedgerSummary) -> str:
    out = [f"제작·판매 장부: {s.total}개 가운데 최근 {len(s.items)}개", *map(_row, s.items),
           f"합계: 팔린 것 {s.sold}개 · 남은 돈 {"약 " if s.approx else ""}{_div(s.net_div)}(셀 수 있는 {s.counted}개만, 그 가운데 총액이 '약'인 것 {s.approx}개. 팔렸지만 들어간 돈이나 그때 환율을 몰라 뺀 것 {s.skipped}개)",
           f"판 값 평균 {_div(s.sold_avg_div)} · 판 값÷권한 값 {'모름' if s.sold_vs_asked is None else f'{s.sold_vs_asked:.1f}배'} · 장부에 없는 판매 {s.unlinked}건"]
    if s.ways:
        out += ["방법별(만든 것만)", *(_way(*w) for w in s.ways[:8])]
        if s.ways[8:]:
            out.append(f"  나머지 {len(s.ways) - 8}가지: 만든 것 {sum(w[1] for w in s.ways[8:])} · 팔린 것 {sum(w[2] for w in s.ways[8:])}")
    return "\n".join(out)


def sales_text(x: list[Sale]) -> str:
    ids = core.linked()
    none = sum(s.key not in ids for s in x)
    return "\n".join([f"장부에 없는 판매 {none}건" if none == len(x) else f"판매 {len(x)}건 · 장부에 없는 것 {none}건",
                      *(f"  {s.key[:10]} · {_t(s.at)} · {' '.join(filter(None, [s.item.name, s.item.base]))} · {_amount(s.price)} · {f'장부 {ids[s.key]}' if s.key in ids else '장부에 없음'}" for s in x[:20]),
                      *([f"  … 옛것 {len(x) - 20}건"] if len(x) > 20 else [])])


def mine_text(rows: list[Listing]) -> str:
    return "\n".join([f"올려 둔 것 {len(rows)}개", *(f"  {x.no or x.id[:10]} · {' '.join(filter(None, [x.item.name, x.item.base]))} · {_amount(x.price) if x.price else '값 없음'}" for x in rows)])


# ---- 인자 ----

def _common(p, source=core.SAID, ref=True):
    p.add_argument("--at", help='"12-25 05:33", 없으면 지금, "없음"이면 모름')
    p.add_argument("--note")
    if source:
        p.add_argument("--src", default=source, help="출처")
    if ref:
        p.add_argument("--ref", help="근거의 자리")


def _show_args(p):
    p.add_argument("item", nargs="*", help="번호나 이름. 없으면 요약")
    p.add_argument("--n", type=int, default=8)
    p.add_argument("--month", help="2026-12")


def _buy_args(p):
    p.add_argument("name", nargs="*", help="없으면 가장 최근의 복사 글")
    p.add_argument("--listing", help="매물 번호 1329.4. 이름 자리에 적어도 된다")
    p.add_argument("--price", help='"1 chaos"')
    p.add_argument("--ex", type=float, help="그때의 ex를 알 때")
    p.add_argument("--base", help="복사 글이 없을 때의 베이스")
    p.add_argument("--lines", help='"생명력 최대치 +98 / 번개 저항 +32%%"')
    p.add_argument("--how", help="방법의 이름")
    _common(p, ref=False)


def _step_args(p):
    p.add_argument("item", type=int)
    p.add_argument("--use", required=True, help='"군주의 징조, 보존된 빗장뼈 x2"')
    p.add_argument("--options", help='뼈의 후보 "a / b / c"')
    p.add_argument("--pick", help="고른 것")
    p.add_argument("--lines", help="바른 뒤 옵션. 없으면 복사 글에서")
    p.add_argument("--ex", type=float, help="재료비")
    _common(p, source=None, ref=False)


def _money_args(kind):
    def args(p):
        p.add_argument("item", type=int)
        p.add_argument("price", nargs="*", help='"70 div"')
        p.add_argument("--ex", type=float, help="그때의 ex를 알 때")
        if kind == "sold":
            p.add_argument("--sale", help="이력 번호의 앞부분. ledger sales --unlinked에 나온다")
        if kind == "listed":
            p.add_argument("--clip", action="store_true", help="복사 글의 값 메모에서 읽는다")
        _common(p, source=core.ADVISED if kind == "advised" else core.SAID)
    return args


def _fix_args(p):
    p.add_argument("item", type=int)
    p.add_argument("field", nargs="?", help=", ".join([*core.ITEM_KO, *core.MONEY_KO]) + f". 돈 칸은 판값.시각처럼 {', '.join(core.PART_KO)}도. --step이면 {', '.join(core.STEP_KO)}")
    p.add_argument("value", nargs="*", help='"없음"이면 비운다')
    p.add_argument("--step", type=int, help="단계 번호")
    p.add_argument("--drop", action="store_true", help="그 단계를 지운다")


def _sales_args(p):
    p.add_argument("--unlinked", action="store_true", help="받지 않고 장부에 없는 판매만 본다")


# ---- 부르기 ----

def _show(a):
    return core.show(" ".join(a.item)) if a.item else core.summary(a.n, a.month)


def _buy(a):
    name = " ".join(a.name) or None
    listing = a.listing or (name if name and re.fullmatch(r"\d+\.\d+", name) else None)
    m, about = core.read_money(a.price, a.ex) if a.price else (None, False)
    return core.enter(None if listing else name, listing, m, a.how, a.at, count.GUESS if about else a.src, a.note, a.base, tuple(core._split(a.lines or "")))


def _step(a):
    offered = tuple(core._split(a.options or ""))
    if a.pick and offered and a.pick not in offered:
        raise core.bad(f"고른 것이 선택지에 없다: {a.pick}")
    d = core.step(a.item, tuple(x.strip() for x in a.use.split(",") if x.strip()), tuple(core._split(a.lines or "")), offered, a.ex, a.at)
    for field, value in (("고른것", a.pick), ("메모", a.note)):
        if value:
            d = core.fix(a.item, field, value, len(d.steps))
    return d


def _money(kind):
    def run(a):
        at, source, ref = a.at, a.src, a.ref
        if getattr(a, "sale", None):
            hit = [s for s in core.unlinked() if s.key.startswith(a.sale)]
            if len(hit) != 1:
                raise core.bad(f"그 번호로 시작하는, 장부에 없는 판매가 {len(hit)}건이다")
            m, at, source, ref = hit[0].price, hit[0].at, core.HISTORY, hit[0].key
        elif getattr(a, "clip", False):
            got = next(((c, w) for c, _ in core.own_clips(core.show(a.item)) if (w := re.search(r"~(?:b/o|price) +(\S+ +\S+)", c.text))), None)
            if not got:
                raise ToolError("not_found", "값 메모가 든 복사 글이 없다")
            (m, _), at, source = core.read_money(got[1][1], a.ex), got[0].at, "복사 글"
        else:
            m, about = core.read_money(" ".join(a.price), a.ex)
            source = count.GUESS if about else source
        d = core.money(a.item, kind, m, source, ref, at)
        return core.fix(a.item, "메모", " / ".join(filter(None, [d.note, a.note]))) if a.note else d
    return run


def _sales(a):
    if a.unlinked:
        return core.unlinked()
    core.sync_sales(force=True)
    return core.sold()


def _fix(a):
    if a.drop:
        if a.step is None:
            raise core.bad("--drop에는 --step이 있어야 한다")
        return core.drop_step(a.item, a.step)
    value = " ".join(a.value)
    if not a.field or not value:
        raise core.bad("칸과 값을 적는다", 'poe ledger fix 12 산값 "3 chaos"')
    return core.fix(a.item, a.field, None if value == core.NONE else value, a.step)


COMMANDS = {
    "ledger": Cmd(_show_args, _show, lambda x: summary_text(x) if isinstance(x, LedgerSummary) else item_text(x)),
    "ledger buy": Cmd(_buy_args, _buy, item_text),
    "ledger step": Cmd(_step_args, _step, item_text),
    "ledger advise": Cmd(_money_args("advised"), _money("advised"), item_text),
    "ledger list": Cmd(_money_args("listed"), _money("listed"), item_text),
    "ledger sold": Cmd(_money_args("sold"), _money("sold"), item_text),
    "ledger spent": Cmd(_money_args("spent"), _money("spent"), item_text),
    "ledger fix": Cmd(_fix_args, _fix, item_text),
    "ledger mine": Cmd(lambda p: None, lambda a: core.my_listings(), mine_text),
    "ledger sales": Cmd(_sales_args, _sales, sales_text),
    "ledger backup": Cmd(lambda p: None, lambda a: core.backup(), str),
}
