"""클립보드에 들어온 사원 콘솔 화면: 가져와 content에 놓을 자리를 묻고, 콘솔 위의 표시로 보낸다. 줄이 따로라 판정과 읽기를 막지 않는다."""
from __future__ import annotations

import os

from app import base, pc
from app.base import ToolError

from .lines import Line

VIEW_SEC = 50      # 창은 60초까지 기다린다(temple.ps1)


def is_mine(name: str) -> bool:
    return name.endswith("-temple.png")


class Temple:
    def __init__(self, report):
        self.line = Line("사원 배치", report)

    def copied(self, name: str) -> None:
        """읽기 줄이 부른다."""
        self.line.put("사원 콘솔", self._view, name)

    def _view(self, name: str) -> None:
        path = view = say = None
        try:
            path = pc.fetch_stash(name)
            view = base.fresh("content", "temple_view", path, timeout_s=VIEW_SEC)
        except Exception as e:
            if not isinstance(e, ToolError) or e.code != "busy" or path is None:
                say = (getattr(e, "say", None) or f"사원: 못 셈({type(e).__name__})").split("\n")[0]
                if not isinstance(e, ToolError) or e.code != "bad_input":
                    raise
        finally:
            if path and os.path.exists(path):
                os.remove(path)
            pc.temple(name, view, say)
