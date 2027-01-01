"""판정의 글: 첫 줄은 값, 둘째 줄은 끼울지, 셋째 줄은 제작. 값의 이름은 CompareTable.rows의 것을 쓴다."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from app import base as _base, craft as crafting
from app.base import ToolError
from app.contracts import SLOT_KO, CraftPath, CraftPlan, CraftTry, Item, PriceEstimate, Tile, Verdict

if TYPE_CHECKING:
    from .core import Fitted

SELL_KO = {"sell": "팔기", "junk": "버리기"}
WEAR_KO = {"wear": "끼우세요", "loss": "끼면 손해", "same": "비슷함", "broken_res": "저항 깨짐", "few_charms": "호신부 칸이 모자람", None: "끼웠을 때"}
RES_KO = {"res.fire": "화염", "res.cold": "냉기", "res.lightning": "번개"}
CRAFT = "제작: "
NODE = "stat_2954116742|"         # 할당 <큰 노드>
FAILED = "예상은 이랬는데 실패"


def title(item: Item) -> str:
    if item.rarity == "Unique" and item.name and item.base:
        return f"{item.name} ({item.base})"
    return item.name or item.base or "이름을 못 읽은 아이템"


def lines(v: Verdict, fit: Fitted | None) -> tuple[str, ...]:
    out = [_price(v)]
    if fit:
        out.append(_wear(fit))
    elif "wear" in v.missing:
        out.append(f"끼울지 못 잼: {v.missing['wear']}")
    return tuple(out)


def say_craft(v: Verdict, say: str, tile: Tile | None = None) -> Verdict:
    """제작 줄과 제작 타일을 함께 바꾼다. 길이 없어 말만 있으면 흐린 타일이다."""
    head, _, rest = say.partition(": ")
    return replace(v, lines=(*(x for x in v.lines if not x.startswith(CRAFT)), CRAFT + say),
                   tiles=(*(t for t in v.tiles if t.k != "제작"), tile or Tile("제작", head, rest or None, "dim")))


def worn(plan: CraftPlan | None) -> tuple[str, ...]:
    """타일에 자리가 없는 줄(Verdict.extra). lines에는 넣지 않는다."""
    return tuple(f"내가 낄 제작: {_materials(p)} · 잘 풀리면 지금 낀 것보다 {p.wear_pct:+.1f}% · 재료 {_money(p.cost_ex)}" for p in (plan.wear[:1] if plan else ()))


def tiles(v: Verdict, fit: Fitted | None) -> tuple[Tile, ...]:
    out = [_price_tile(v)]
    if fit:
        kind = fit.column.wear
        out.append(Tile("착용", f"{WEAR_KO[kind]}({SLOT_KO.get(fit.slot, fit.slot)})", _changed(fit, 1 if kind == "loss" else 2) or None,      # 게임 화면은 짧게, 모두는 lines에
                        "good" if kind == "wear" else "bad" if kind in ("loss", "broken_res") else "dim"))
    elif "wear" in v.missing:
        out.append(Tile("착용", "못 잼", v.missing["wear"], "dim"))
    return tuple(out)


def with_craft(v: Verdict) -> Verdict:
    """v.craft의 답을 줄, 타일, 타일 아래의 줄에."""
    tries, tile = v.craft.tries if v.craft and v.craft.state == "다 풂" else (), None
    if tries:
        good, first = crafting.won(v.craft), tries[0]
        tile = (Tile("제작", _materials(good.path), f"{', '.join(good.gain)} 붙으면({good.chance:.0%}) {_money(good.seen.ex)}", "accent") if good
                else Tile("제작", FAILED if first.seen else "예상만 있음", _missed(first), "dim"))
    return replace(say_craft(v, _craft(v), tile), extra=nodes(v) + worn(v.craft))


def _node_names(b: PriceEstimate) -> str:
    """할당 노드로 찾은 값이면 그 노드들. 뒤틀린 목걸이와 고유 주얼이 그렇다. 거래소가 답하지 않은 검색(expect가 None)은 값을 본 것이 아니다"""
    need = b.search.query.need if b.search and b.search.expect is not None else ()
    return " + ".join(n.label.removeprefix("할당 ") for n in need) if need and all(NODE in n.stat for n in need) else ""


def nodes(v: Verdict) -> tuple[str, ...]:
    """할당 노드가 붙은 것은 노드마다의 값을 한 줄로. 무엇으로 쟀는지 안 보이면 베이스만 잰 것 같다(사용자 01-01)"""
    rows = [f"{name} {'시세 모름' if t.ex is None else _money(t.ex)}" for t in (v.price.tried if v.price else ()) if (name := _node_names(t))]
    return ("노드마다: " + " / ".join(rows),) if rows else ()


def _money(ex: float) -> str:
    try:
        return crafting.money(ex)
    except ToolError:             # 시세표가 없어 환율을 몰라도 판정은 나온다
        return f"{ex:.4g} ex"


def _basis(b: PriceEstimate) -> str:
    total = b.search.expect if b.search and b.search.expect is not None else b.n
    text = {"table": "닌자 기준 시세", "model": "어림", "search": f"매물 {total:,}", "salvage": "부수면 나오는 값", "known_junk": "쓰레기로 정한 분류", "none": ""}[b.kind]
    text = f"할당 {name} {text}" if (name := _node_names(b)) else text
    return text + (" · 근거가 적음" if b.ex is not None and not b.enough else "")


def _price(v: Verdict) -> str:
    if v.price is None:
        return f"값 못 구함: {v.missing.get('price', '까닭을 모름')}"
    b = v.price.best
    if v.price.verdict == "unknown" or b.ex is None and b.kind != "known_junk":
        return f"값 모름: {b.why}"
    amount = "" if b.ex is None else " " + _money(b.ex)
    seen = f" · {b.at[5:10]} 확인" if len(b.at) >= 10 else ""
    return f"{SELL_KO[v.price.verdict]}{amount} · {_basis(b)}{seen}"


def _price_tile(v: Verdict) -> Tile:
    if v.price is None:
        return Tile("시세", "못 구함", v.missing.get("price"), "dim")
    b = v.price.best
    if v.price.verdict == "unknown":
        return Tile("시세", "값 모름", b.why, "dim")
    amount = "" if b.ex is None else " " + _money(b.ex)
    return Tile("시세", SELL_KO[v.price.verdict] + amount, _basis(b) or None, "good" if v.price.verdict == "sell" else "dim")


def _pct(x: float) -> str:
    return f"{x:+.0f}%".replace("-", "−")


def _changed(fit: Fitted, most: int = 4) -> str:
    """세팅이 정한 차례에서 1% 넘게 바뀐 앞의 most개."""
    diff = fit.column.diff_pct
    return ", ".join([f"{name} {_pct(d)}" for key, name in fit.table.rows if (d := diff.get(key)) is not None and abs(d) >= 1][:most])


def _wear(fit: Fitted) -> str:
    c = fit.column
    why = ""
    if c.wear == "broken_res":
        cap = float(_base.config().build["res_cap"])
        base, now = fit.table.base.values, c.now.values
        broken = [f"{ko} {now[k]:.0f}%" for k, ko in RES_KO.items() if k in now and now[k] < cap <= base.get(k, 0)]
        why = f" {', '.join(broken)}" if broken else ""
    return (f"{WEAR_KO[c.wear]}({SLOT_KO.get(fit.slot, fit.slot)}){why}: {_changed(fit) or '바뀐 값 1% 미만'}"
            + (" · 룬과 품질을 옮긴 값" if fit.carried else ""))


def _materials(p: CraftPath) -> str:
    return " → ".join(" + ".join(ko if n == 1 else f"{ko} {n}개" for _, ko, n in s.materials) for s in p.steps)


def _craft(v: Verdict) -> str:
    plan = v.craft
    if plan is None:
        return f"못 풂: {v.missing.get('craft', '까닭을 모름')}"
    if plan.state == "더 푸는 중":
        return "시간 안에 못 풂"
    if plan.state == "못 풂" or not plan.tries:
        return plan.why or "해 볼 만한 제작 없음"
    good = crafting.won(plan)
    if good:
        return (f"{_materials(good.path)} · {', '.join(good.gain)} 붙으면({good.chance:.0%}) {_money(good.seen.ex)}"
                f" · 평균 +{_money(good.net_ex)} · 재료 {_money(good.path.cost_ex)}")
    return (FAILED if plan.tries[0].seen else "예상만 있음") + ": " + " / ".join(map(_missed, plan.tries))


def _missed(t: CraftTry) -> str:
    return f"{_materials(t.path)} 예상 {_money(t.ex)}, {crafting.found(t)}"
