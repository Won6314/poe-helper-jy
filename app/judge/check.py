"""저장된 복사 글 20개와 시험 자료의 아이템으로 판정이 만들어지고, 끼운 값은 따로 부른 swap과, 팔지는 따로 부른 value와 같고, 하나가 실패해도 나머지가 나오는지.

20개는 저장된 거래소 답이 없어 값이 대개 '모름'이다. 팔기와 버리기는 답이 저장된 시험 자료의 아이템이 본다.
진짜 저장은 안 건드린다: 시험 자료(app/samples/e2e)를 임시 폴더에 옮겨 돌고 거래소에는 묻지 않는다. 판정을 하나씩 보려면 python -m app.judge.check"""
from __future__ import annotations

import collections
import glob
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from typing import Iterator
from unittest import mock

from app import base, character, gamedata, value
from app.base import ToolError, dto
from app.contracts import Clip, ToolStatus, Verdict

from . import commands, core, store

CLIPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clips.jsonl")
E2E = os.path.join(base.ROOT, "app", "samples", "e2e")
WHO = "시험-92"
SAID = {"sell": "팔기", "junk": "버리기", "unknown": "값 모름"}


@contextmanager
def _stage() -> Iterator[None]:
    config = base.settings("config.json")
    with tempfile.TemporaryDirectory(prefix="judge-") as top:
        for d in ("var", "settings"):
            shutil.copytree(os.path.join(E2E, d), os.path.join(top, d))
        shutil.copy(config, os.path.join(top, "settings", "config.json"))
        with mock.patch.dict(os.environ, POE_VAR=os.path.join(top, "var"), POE_SETTINGS=os.path.join(top, "settings"), POE_MARKET="saved"):
            yield


def _texts() -> list[tuple[str, str]]:
    with open(CLIPS, encoding="utf-8") as f:
        out = [(r["k"], r["text"]) for r in map(json.loads, f)]
    for path in sorted(glob.glob(os.path.join(E2E, "items", "*.txt"))):
        with open(path, encoding="utf-8") as f:
            out.append((os.path.basename(path), f.read()))
    return out


def _same_as_swap(v: Verdict, text: str) -> bool:
    made = character.swap(WHO, [core._change(v.slot, text)], name=f"확인 {v.clip_id[:6]}", keep="judge")
    c, w = character.compare([made.name], base=WHO).columns[0], v.wear
    return ((c.now.values, c.now.cond, c.diff_pct, c.wear, c.wear_pct, c.filled and c.filled.values)
            == (w.now.values, w.now.cond, w.diff_pct, w.wear, w.wear_pct, w.filled and w.filled.values))


def _same_as_value(v: Verdict, text: str) -> bool:
    p = value.price(gamedata.read_clip(text))
    return v.price is not None and v.lines[0].startswith(SAID[p.verdict]) and (
        (p.verdict, p.best.kind, p.best.ex, p.best.lo, p.best.hi) == (v.price.verdict, v.price.best.kind, v.price.best.ex, v.price.best.lo, v.price.best.hi))


def _worn_later() -> list[str]:
    """팔 때의 길 뒤에 내가 낄 때의 길이 붙나. 낄 만한 길이 늘 있지는 않아 craft.worn의 답은 견본으로 바꿔 넣는다."""
    with open(os.path.join(E2E, "items", "ruby-ring.txt"), encoding="utf-8") as f:
        clip = Clip(id="worncheck", at="2026-12-27T00:00:00+09:00", text=f.read(), by="game")
    bad = []
    first = core.judge(clip, WHO)
    late = core.craft_note(first, "시간 안에 못 풂")
    for v, say in ((first, "푸는 중"), (late, "시간 안에 못 풂")):
        if [(t.v, t.tone) for t in v.tiles if t.k == "제작"] != [(say, "dim")] or [x for x in v.lines if x.startswith("제작")] != [f"제작: {say}"]:
            bad.append(f"제작 타일이나 줄이 '{say}'가 아님")
    try:
        core.worn(clip)
        bad.append("제작 길을 안 풀었는데 worn이 답함")
    except ToolError as e:
        if e.code != "not_found":
            bad.append(f"worn: {e.say}")
    sold = core.craft(clip, 90)
    if sold.craft is None or sold.craft.state != "다 풂":
        return [*bad, f"제작 길을 못 풂: {sold.lines[-1]}"]
    with mock.patch.object(core.crafting, "worn", side_effect=ToolError("busy", "재는 중")):
        try:
            core.worn(clip)
            bad.append("못 쟀는데 worn이 답함")
        except ToolError:
            pass
    if store.find(clip.id, clip.by) != sold:
        bad.append("못 재면 앞의 판정이 바뀜")
    path = replace(dto.sample("CraftPath"), wear_pct=2.6)
    with mock.patch.object(core.crafting, "worn", return_value=replace(sold.craft, wear=(path,))):
        after = core.worn(clip)
    if after.lines != sold.lines or sold.extra or len(after.extra) != 1 or "+2.6%" not in after.extra[0] or commands.text(after).count(after.extra[0]) != 1 or len(after.card) <= len(sold.card) or store.find(clip.id, clip.by) != after:
        bad.append("내가 낄 때의 길이 줄과 카드에 안 붙음")
    return bad


def _nodes_said() -> list[str]:
    """할당 노드가 붙은 일반 목걸이의 판정에 어느 노드로 쟀는지와 노드마다의 값이 나오나(사용자 01-01)"""
    text = "아이템 종류: 목걸이\n아이템 희귀도: 일반\n뒤틀린 목걸이\n--------\n아이템 레벨: 80\n--------\n{ 향상 }\n할당 복수\n{ 향상 }\n할당 지속되는 독소\n--------\n{ 고정 속성 부여 }\n접두어 속성 부여의 최대 개수 -1개"
    est, ready, query = (dto.sample(x) for x in ("PriceEstimate", "ReadySearch", "FindQuery"))
    need = [replace(dto.sample("StatNeed"), stat=f"enchant.stat_2954116742|{i}", label=f"할당 {ko}") for i, ko in ((3188, "복수"), (61741, "지속되는 독소"))]
    seen = lambda ex, *ns: replace(est, kind="search", ex=ex, enough=True, search=replace(ready, expect=9, query=replace(query, need=ns)))
    tried = (seen(1.0, need[0]), seen(30.0, need[1]), seen(None, *need))
    report = replace(dto.sample("PriceReport"), verdict="sell", best=tried[1], tried=tried)
    with mock.patch.object(core.value, "price", return_value=report) as price:
        v, _ = (core.look(Clip(id="nodecheck", at="2026-12-27T00:00:00+09:00", text=text, by=by), WHO) for by in ("game", "llm"))
    if (asked := [c.kwargs for c in price.call_args_list]) != [{"urgent": True}, {"urgent": False}]:
        return [f"게임에서 복사한 것만 거래소 한도의 사용자 몫을 써야 한다: {asked}"]
    line = v.extra[0] if v.extra else ""
    if "할당 지속되는 독소 매물 9" not in v.lines[0] or not line.startswith("노드마다: 복수 ") or "복수 + 지속되는 독소 시세 모름" not in line:
        return [f"할당 노드의 값이 판정에 안 보임: {v.lines[0]} · {v.extra}"]
    return []


def check(show: bool = False) -> ToolStatus:
    texts = _texts()
    bad, worn, gaps, fitted, said = [], 0, 0, None, collections.Counter()
    with _stage():
        for i, (what, text) in enumerate(texts):
            clip = Clip(id=f"{i:02d}check", at="2026-12-27T00:00:00+09:00", text=text, by="llm")
            try:
                v = core.judge(clip, WHO)
                if store.find(clip.id, clip.by) != v:
                    bad.append(f"{what}: 저장한 것을 다시 읽으면 다름")
                if v.wear:
                    worn, fitted = worn + 1, clip
                    if not _same_as_swap(v, text):
                        bad.append(f"{what}: swap의 값과 다름")
                if not _same_as_value(v, text):
                    bad.append(f"{what}: value의 판정과 다름")
            except ToolError as e:
                bad.append(f"{what}: {e.say}")
                continue
            said[v.price.verdict if v.price else "none"] += 1
            gaps += bool(v.missing)
            if show:
                print(f"[{what}] {v.title}", *v.lines, *(f"빠짐 {k}: {why}" for k, why in v.missing.items()), sep="\n  ", flush=True)
        bad += _worn_later()
        bad += _nodes_said()
        if fitted:
            with mock.patch.object(core.value, "price", side_effect=ToolError("blocked", "한도", until="2026-12-27T17:20:00+09:00")):
                v = core.look(fitted, WHO)
            if v.price is not None or v.missing.get("price") != "한도 (17:20까지)" or v.wear is None:
                bad.append("값을 못 구하면 끼울지까지 빠짐")
            with mock.patch.object(core.character, "swap", side_effect=ToolError("engine", "PoB가 안 뜸")):
                v = core.look(fitted, WHO)
            if v.wear is not None or "wear" not in v.missing or v.price is None:
                bad.append("못 재면 값까지 빠짐")
    if not worn:
        bad.append("끼워 잰 것이 하나도 없음")
    if not (said["sell"] and said["junk"]):
        bad.append("팔기나 버리기가 하나도 안 나와 value와 견주지 못함")
    line = (f"글 {len(texts)}개, 끼워 잰 것 {worn}개, 팔기 {said['sell']} 버리기 {said['junk']} 모름 {said['unknown']}, 빠진 칸이 있는 것 {gaps}개")
    return ToolStatus("judge", not bad, line + "".join(f" · {b}" for b in bad), None)


if __name__ == "__main__":
    print(check(show=True))
