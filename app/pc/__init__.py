"""게임 PC에서 무엇이 왔고, 화면에 무엇이 떠 있나. 서명과 정한 것은 설계 6.4, 주고받는 파일은 shapes.py"""
from __future__ import annotations
import glob
import os
import time

from app import base
from app.base import ToolError
from app.contracts import ToolStatus

from . import link, screen
from .device import fetch_deaths, fetch_stash, install, load, preview, put_filter, rollback, search_log, status
from .feed import stream
from .screen import close_panel, done, panel, plans, resend, show, temple
from .treelog import tree_log


def clean() -> int:
    """보내다 끊겨 남은 임시 파일과 셈하다 끊겨 남은 창고 화면 가운데 하루 지난 것을 지운다"""
    old = [p for p in glob.glob(base.var("screen", "*.tmp")) + glob.glob(base.var("screen", "stash", "*")) if time.time() - os.path.getmtime(p) > 86400]
    for p in old:
        os.remove(p)
    return len(old)


def health() -> ToolStatus:
    try:
        link.conf()
    except ToolError as e:
        return ToolStatus("pc", False, e.say, e.fix)
    s = screen.load()
    if s.down_at:
        return ToolStatus("pc", False, "게임 PC와 끊겨 있다. 다시 이어지면 마지막 것을 보낸다", "poe pc status")
    failed = [r for r in base.logs(60, "pc") if r["what"] == "send_failed"]
    if failed:
        return ToolStatus("pc", False, f"한 시간 안에 못 보낸 것 {len(failed)}번, 마지막: {failed[-1]['error']}", "poe pc resend")
    return ToolStatus("pc", True, f"화면에 뜬 칸 {sum(x.exp > time.time() for x in s.slots.values())}개, 작은 창 {'떠 있음' if s.panel and s.panel.panel else '없음'}", None)


def check() -> ToolStatus:
    from .check import check as run
    return run()
