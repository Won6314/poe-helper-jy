"""언제 물을지 정하고 advisor.json을 읽고 쓴다."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from datetime import datetime
from typing import Any

from app import base
from app.base import ToolError, dto
from app.contracts import SLOT_KO, CharacterSummary, Diagnosis, LiveState, ToolStatus

from . import sonnet

DEFAULTS = {"interval_min": 25, "manual_cooldown_sec": 60, "timeout_sec": 90, "model": "sonnet", "claude_bin": "", "config_dir": ""}


def _path() -> str:
    return base.var("advisor.json")


def _since(at: str) -> float:
    return (datetime.fromisoformat(base.now()) - datetime.fromisoformat(at)).total_seconds()


def config() -> dict[str, Any]:
    cfg = {**DEFAULTS, **base.config().advisor}
    if not cfg["claude_bin"]:
        raise ToolError("not_set", "Claude 실행 파일의 자리가 없습니다", fix="config.json의 advisor.claude_bin을 적는다")
    return cfg


def last() -> Diagnosis | None:
    if not os.path.exists(_path()):
        return None
    with open(_path(), encoding="utf-8") as f:
        text = f.read()
    raw = json.loads(text)
    return dto.load(Diagnosis, text) if "v" in raw else _from_old(raw)


def _from_old(raw: dict[str, Any]) -> Diagnosis:
    """판 번호가 없던 옛 도우미의 파일. 다음에 물으면 새 모양으로 덮인다."""
    slots = {s: sonnet.advice(s, x, "target_mods") for s, x in (raw.get("slots") or {}).items() if x.get("status")}
    return Diagnosis(v=1, at=raw.get("at"), tried_at=raw["last_attempt_at"], basis=raw.get("input_hash") or "",
                     overall=raw.get("overall") or "", priorities=tuple(raw.get("priorities") or ()), slots=slots,
                     error=raw.get("last_error"))


def run(live: LiveState, force: bool = False) -> Diagnosis | None:
    cfg = config()
    with base.locked(_path(), wait_s=0):
        prev = last()
        if not _time_to_ask(prev, live, force, cfg):
            return prev
        from app import character, setting   # 물을 때만 읽는다

        summary = character.summary()
        return ask(prev, summary, setting.get(summary.setting).purpose, force, cfg)


def _time_to_ask(prev: Diagnosis | None, live: LiveState, force: bool, cfg: dict[str, Any]) -> bool:
    passed = _since(prev.tried_at) if prev else float("inf")
    if force:
        left = cfg["manual_cooldown_sec"] - passed
        if left > 0:
            raise ToolError("busy", f"방금 물었습니다. {int(left) + 1}초 뒤에 다시 물을 수 있습니다")
        return True
    return bool(live.game_on and cfg["interval_min"] and passed >= cfg["interval_min"] * 60)


def ask(prev: Diagnosis | None, summary: CharacterSummary, purpose: str, force: bool, cfg: dict[str, Any]) -> Diagnosis:
    """한 번 묻고 저장한다. 실패하면 앞의 조언을 두고 error와 tried_at만 바꾼다."""
    text = sonnet.prompt(summary, purpose)
    basis = hashlib.sha256(text.encode()).hexdigest()[:16]
    if prev and prev.basis == basis and not force:
        return prev
    began = base.now()
    try:
        if summary.now.err:
            raise sonnet.AskFailed(f"캐릭터를 재지 못함: {summary.now.err}")
        overall, priorities, slots = sonnet.parse(sonnet.call(text, cfg), sonnet.slots_to_ask(summary))
        new = Diagnosis(v=1, at=base.now(), tried_at=began, basis=basis, overall=overall, priorities=priorities,
                        slots=slots, error=None)
    except sonnet.AskFailed as e:
        empty = Diagnosis(v=1, at=None, tried_at="", basis="", overall="", priorities=(), slots={}, error=None)
        new = replace(prev or empty, tried_at=began, error=str(e))
    base.write(_path(), dto.dump(new))
    base.log("advisor", "fail" if new.error else "run", sec=_since(began), error=new.error)
    return new


def health() -> ToolStatus:
    try:
        config()
        d = last()
    except ToolError as e:
        return ToolStatus("advisor", False, e.say, e.fix)
    if d is None:
        return ToolStatus("advisor", True, "아직 받은 조언이 없음", None)
    if d.error:
        return ToolStatus("advisor", False, f"마지막 물음 실패 {d.tried_at}: {d.error}", "poe advice run --force")
    return ToolStatus("advisor", True, f"조언 {d.at}, 먼저 바꿀 칸 {', '.join(SLOT_KO.get(s, s) for s in d.priorities)}", None)
