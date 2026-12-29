"""게임 PC에서 오는 것: 로그 줄, 복사 글, 창고 화면, 창의 단추, 지도 엔진의 청."""
from __future__ import annotations
import threading
import time
from collections import deque
from collections.abc import Iterator
from datetime import datetime

from app import base
from app.base import ToolError, dto
from app.contracts import PanelPress, PcMessage
from app.pc import demo, link, screen
from app.pc.shapes import ClipLine, PcRequest, StashLine

REQ_MAX_AGE = 120


def _request(line: str, seen: deque) -> PcMessage | PanelPress | None:
    r = dto.load(PcRequest, line)
    if r.id in seen or time.time() - datetime.fromisoformat(r.ts).timestamp() > REQ_MAX_AGE:
        base.log("pc", "request_dropped", id=r.id, kind=r.kind)
        return None
    seen.append(r.id)
    if r.kind == "isle":
        return PcMessage("isle", None, r.ts, None, None, r.ask)
    if r.press and r.press.run.startswith("demo-"):
        threading.Thread(target=demo.pressed, args=(r.press,), name="pc-demo", daemon=True).start()
        return None
    return r.press


def _message(d: dict, seen: deque) -> PcMessage | PanelPress | None:
    if "hello" in d:
        screen.set_link(True)
        return PcMessage("hello", None, None, None, None, None)
    if "hb" in d:
        screen.set_game(bool(d["g"]))
        return PcMessage("beat", None, None, None, bool(d["g"]), None)
    if d["f"] == "log":
        return PcMessage("log", d["o"], None, d.get("t"), None, None)
    if not (d.get("t") or "").strip():
        return None
    try:
        if d["f"] == "req":
            return _request(d["t"], seen)
        if d["f"] == "stash":
            x = dto.load(StashLine, d["t"])
            return PcMessage("stash", None, x.ts, x.name, None, None)
        c = dto.load(ClipLine, d["t"])
        return PcMessage("clip", None, c.ts, c.text, None, None)
    except (ToolError, ValueError) as e:
        base.log("pc", "line_unreadable", file=d["f"], error=str(e)[:200], line=d["t"][:200])
        return None


def stream(log_offset: int, prefilter: str) -> Iterator[PcMessage | PanelPress]:
    link.conf()
    seen, met = deque(maxlen=200), False
    try:
        for d in link.follow(log_offset, prefilter):
            m = _message(d, seen)
            met = met or "hello" in d
            if m:
                yield m
    finally:
        screen.set_link(False)
    if not met:
        raise ToolError("outside", "게임 PC에 이어지지 않는다")
    yield PcMessage("lost", None, None, None, None, None)
