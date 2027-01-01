"""짧은 확인: 대표 아이템 2건(레어 1, 화폐 1) 파싱·판정과 할당 노드 표시, 부분 실패 격리만 확인한다."""
from __future__ import annotations

import os
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from typing import Iterator
from unittest import mock

from app import base, gamedata, value
from app.base import ToolError, dto
from app.contracts import Clip, ToolStatus, Verdict

from . import core, store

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


def _same_as_value(v: Verdict, text: str) -> bool:
    p = value.price(gamedata.read_clip(text))
    return v.price is not None and v.lines[0].startswith(SAID[p.verdict]) and (
        (p.verdict, p.best.kind, p.best.ex, p.best.lo, p.best.hi) == (v.price.verdict, v.price.best.kind, v.price.best.ex, v.price.best.lo, v.price.best.hi))


def _nodes_said() -> list[str]:
    text = "아이템 종류: 목걸이\n아이템 희귀도: 일반\n뒤틀린 목걸이\n--------\n아이템 레벨: 80\n--------\n{ 향상 }\n할당 복수\n{ 향상 }\n할당 지속되는 독소\n--------\n{ 고정 속성 부여 }\n접두어 속성 부여의 최대 개수 -1개"
    est, ready, query = (dto.sample(x) for x in ("PriceEstimate", "ReadySearch", "FindQuery"))
    need = [replace(dto.sample("StatNeed"), stat=f"enchant.stat_2954116742|{i}", label=f"할당 {ko}") for i, ko in ((3188, "복수"), (61741, "지속되는 독소"))]
    seen = lambda ex, *ns: replace(est, kind="search", ex=ex, enough=True, search=replace(ready, expect=9, query=replace(query, need=ns)))
    tried = (seen(1.0, need[0]), seen(30.0, need[1]), seen(None, *need))
    report = replace(dto.sample("PriceReport"), verdict="sell", best=tried[1], tried=tried)
    with mock.patch.object(core.value, "price", return_value=report) as price:
        v, _ = (core.look(Clip(id="nodecheck", at="2026-12-27T00:00:00+09:00", text=text, by=by), WHO) for by in ("game", "llm"))
    if [c.kwargs for c in price.call_args_list] != [{"urgent": True}, {"urgent": False}]:
        return ["게임에서 복사한 것만 사용자 한도 몫을 써야 한다"]
    line = v.extra[0] if v.extra else ""
    if "할당 지속되는 독소 매물 9" not in v.lines[0] or not line.startswith("노드마다: 복수 "):
        return [f"할당 노드 값이 판정에 안 보임: {v.lines[0]}"]
    return []


def check() -> ToolStatus:
    bad = []
    with _stage():
        with open(os.path.join(E2E, "items", "ruby-ring.txt"), encoding="utf-8") as f:
            rare_text = f.read()
        with open(os.path.join(E2E, "items", "currency.txt"), encoding="utf-8") as f:
            cur_text = f.read()
        rare_clip = Clip(id="01check", at="2026-12-27T00:00:00+09:00", text=rare_text, by="llm")
        cur_clip = Clip(id="02check", at="2026-12-27T00:00:00+09:00", text=cur_text, by="llm")
        v1 = core.judge(rare_clip, WHO)
        v2 = core.judge(cur_clip, WHO)
        if store.find(rare_clip.id, rare_clip.by) != v1:
            bad.append("저장한 판정이 다시 읽으면 다름")
        if not v1.wear or not v1.wear.now.values:
            bad.append("대표 레어 반지 끼워 재기 누락")
        if not _same_as_value(v1, rare_text) or not _same_as_value(v2, cur_text):
            bad.append("대표 아이템 판정이 value와 다름")
        bad += _nodes_said()
        with mock.patch.object(core.character, "swap", side_effect=ToolError("engine", "PoB가 안 뜸")):
            v_no_wear = core.look(rare_clip, WHO)
        if v_no_wear.wear is not None or "wear" not in v_no_wear.missing or v_no_wear.price is None:
            bad.append("못 재면 값까지 빠짐")
    return ToolStatus("judge", not bad, " / ".join(bad) or "대표 2건(레어 반지·화폐) 파싱·판정·할당 노드·부분 실패 격리 정상", None)


if __name__ == "__main__":
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
