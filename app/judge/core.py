"""판정의 차례: 글 읽기 → 값, 끼울지, 옵션 표를 나란히 → 줄 만들기 → 저장. 하나가 실패하면 그 까닭만 missing에 남는다."""
from __future__ import annotations

import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any, Callable

from app import base, character, gamedata, value
from app import craft as crafting
from app.base import ToolError
from app.contracts import (FITS, SLOT_KO, Change, Clip, CompareColumn, CompareTable, CraftPlan, Item, PartSource, Slot,
                           ToolStatus, Verdict)

from . import store, view

NOW = "지금"
CRAFTABLE = ("armour", "accessory", "weapon", "jewel")


@dataclass(frozen=True)
class Fitted:
    slot: Slot
    column: CompareColumn
    table: CompareTable
    carried: bool                 # 끼고 있던 것의 룬이나 품질을 옮긴 값인가


def judge(clip: Clip, on: str = NOW, slot: Slot | None = None) -> Verdict:
    verdict = look(clip, on, slot)
    store.save(verdict)
    return verdict


def look(clip: Clip, on: str = NOW, slot: Slot | None = None) -> Verdict:
    """저장하지 않는 판정. 확인(check.py)이 마지막 판정을 덮지 않게 따로 둔다."""
    item = gamedata.read_clip(clip.text)
    slots = _slots(item, slot)
    if on != NOW:
        character.get(on)         # 잘못 적은 이름은 여기서 not_found. '지금'이 없는 것은 끼울지만 못 구한 것이다
    missing: dict[str, str] = {}
    with ThreadPoolExecutor(3) as pool:
        price = pool.submit(_try, missing, "price", lambda: value.price(item, urgent=clip.by == "game"))      # 사용자가 게임에서 복사한 것만 사용자 몫을 쓴다
        fitted = pool.submit(_try, missing, "wear", lambda: _fit(item, clip, on, slots, missing)) if slots else None
        card = pool.submit(_try, missing, "card", lambda: crafting.card(item, None)) if _craftable(item) else None
    fit = fitted.result() if fitted else None
    verdict = Verdict(
        v=1, clip_id=clip.id, at=clip.at, by=clip.by, title=view.title(item) + (f" ({extra}" + (f" · 레벨 {item.ilvl}" if item.ilvl else "") + ")" if (extra := value.special(item)) else ""), label=fit.table.setup.label if fit else None,
        lines=(), tiles=(), price=price.result(), slot=fit.slot if fit else None, wear=fit.column if fit else None,
        craft=None, card=(card.result() if card else None) or (), missing=missing, extra=())
    # 게임에서 복사한 것만 데몬이 이어서 제작 길을 푼다
    waiting = clip.by == "game" and _craftable(item)
    verdict = replace(verdict, lines=view.lines(verdict, fit), tiles=view.tiles(verdict, fit), extra=view.nodes(verdict))
    return view.say_craft(verdict, "푸는 중") if waiting else verdict


def craft(clip: Clip, wait_sec: float) -> Verdict:
    before = store.find(clip.id, clip.by)
    if before is None:
        raise ToolError("not_found", "이 글의 판정이 없습니다", fix="poe judge -")
    item = gamedata.read_clip(clip.text)
    if not _craftable(item):
        return before
    missing = {k: v for k, v in before.missing.items() if k != "craft"}
    worth = before.price.best if before.price else None
    plan = _try(missing, "craft", lambda: crafting.solve(crafting.item_ask(item, worth), wait_sec, fill=False))
    if plan and plan.tries:
        plan = _try(missing, "craft_prove", lambda: crafting.prove(plan)) or plan
    return _with_plan(before, item, plan, missing)


def worn(clip: Clip, wait_sec: float = 30) -> Verdict:
    """craft가 채운 판정에 내가 낄 때의 길을 더한다. 못 재면 오류를 그대로 내고 앞의 판정은 남는다."""
    before = store.find(clip.id, clip.by)
    if before is None or before.craft is None and "craft" not in before.missing and _craftable(gamedata.read_clip(clip.text)):
        raise ToolError("not_found", "이 글의 제작 길을 아직 안 풀었습니다", fix="poe judge - --craft")
    if before.craft is None or before.craft.state != "다 풂":
        return before
    plan = replace(crafting.worn(before.craft.id, wait_sec), tries=before.craft.tries)        # 거래소에서 확인한 것은 앞의 판정에만 있다
    return _with_plan(before, gamedata.read_clip(clip.text), plan, before.missing)


def craft_note(verdict: Verdict, say: str) -> Verdict:
    """제작 길 대신 보일 말("시간 안에 못 풂")을 줄과 타일에 넣어 저장하고 돌려준다. 다른 칸은 그대로다."""
    after = view.say_craft(verdict, say)
    store.save(after)
    return after


def _with_plan(before: Verdict, item: Item, plan: CraftPlan | None, missing: dict[str, str]) -> Verdict:
    missing = {k: v for k, v in missing.items() if k != "card"}
    card = _try(missing, "card", lambda: crafting.card(item, plan))
    after = view.with_craft(replace(before, craft=plan, card=before.card if card is None else card, missing=missing))
    store.save(after)
    return after


def last(n: int = 1) -> list[Verdict]:
    return store.last(n)


def clean() -> int:
    return store.clean()


def health() -> ToolStatus:
    seen = store.last(1)
    return ToolStatus("judge", True, f"마지막 판정 {seen[0].at} {seen[0].title}" if seen else "판정한 것이 아직 없음", None)


def _craftable(item: Item) -> bool:
    return (item.rarity in ("Normal", "Magic", "Rare") and item.identified
            and (item.category or "").split(".")[0] in CRAFTABLE)


def _slots(item: Item, asked: Slot | None) -> tuple[Slot, ...]:
    can = FITS.get(item.category or "", ())
    if asked is None:
        return can if item.identified else ()
    one_side = can == ("shield",) and asked in ("weapon2", "weapon2_swap")
    tree_socket = item.category == "jewel" and asked.startswith("jewel:")
    if asked not in can and not one_side and not tree_socket:
        able = ", ".join(SLOT_KO[s] for s in can) or "없음"
        raise ToolError("bad_input", f"{SLOT_KO.get(asked, asked)}에는 끼울 수 없습니다. 끼울 수 있는 칸: {able}")
    if not item.identified:
        raise ToolError("bad_input", "미확인이라 끼워 볼 수 없습니다. 감정하고 다시 복사하세요")
    return (asked,)


def _fit(item: Item, clip: Clip, on: str, slots: tuple[Slot, ...], missing: dict[str, str]) -> Fitted | None:
    files, failed = {}, {}
    for s in slots:
        name = f"판정 {clip.id[:6]} {SLOT_KO.get(s, s.replace(':', ' '))}" + ("" if on == NOW else f" {on}")
        made = _try(failed, s, lambda: character.swap(on, [_change(s, clip.text)], name=name, keep="judge"))
        if made:
            files[s] = made
    fits = []
    if files:
        table = character.compare([f.name for f in files.values()], base=on)
        columns = {c.character: c for c in table.columns}
        for s, f in files.items():
            column = columns[f.name]
            if column.now.err:
                failed[s] = column.now.err
            else:
                fits.append(Fitted(s, column, table, bool(f.buy)))
    if failed:
        why = list(dict.fromkeys(failed.values()))
        missing["wear"] = why[0] if len(why) == 1 and not fits else " · ".join(f"{SLOT_KO.get(s, s)}: {w}" for s, w in failed.items())
    return max(fits, key=_better, default=None)


def _better(f: Fitted) -> tuple[bool, float]:
    """권할 수 없는 칸은 점수가 높아도 뒤로. 같으면 앞 칸."""
    pct = f.column.wear_pct
    return f.column.wear not in ("broken_res", "few_charms"), float("-inf") if pct is None else pct


def _change(slot: Slot, text: str) -> Change:
    return Change(kind="item", slot=slot, source=PartSource("text", text), got=None, paid=None, skill=None, gem_from=None,
                  gem_to=None, gem_level=None, gem_quality=None, node=None, node_set=0, node_pick=None, node_off=False, as_is=None)


def _try(missing: dict[str, str], what: str, do: Callable[[], Any]) -> Any:
    try:
        return do()
    except ToolError as e:
        missing[what] = e.say + (f" ({e.until[11:16] or e.until}까지)" if e.until else "")
    except Exception as e:        # 남의 모듈의 버그 하나가 판정 전체를 막지 않게. 자취는 도구 기록에 남는다
        missing[what] = f"도구 오류 {type(e).__name__}: {e}"
        base.log("judge", "error", part=what, trace=traceback.format_exc())
    return None
