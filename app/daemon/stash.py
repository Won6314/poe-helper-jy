"""클립보드에 들어온 창고 화면: 가져와 wealth에 읽히고, 카드와 창의 재산을 띄운다. 줄이 따로라 판정과 읽기를 막지 않는다."""
from __future__ import annotations

import os

from app import base, pc
from app.base import ToolError

from .judging import say
from .lines import Line

TAKE_SEC = 90


class Stash:
    def __init__(self, show, report):
        self.show = show
        self.line = Line("창고 재산", report)

    def copied(self, name: str, at: str) -> None:
        """읽기 줄이 부른다."""
        self.line.put("창고 화면", self._take, name, at)

    def _take(self, name: str, at: str) -> None:
        path = None
        try:
            path = pc.fetch_stash(name)
            w = base.fresh("wealth", "take", path, at, timeout_s=TAKE_SEC)
            card = base.fresh("wealth", "card", w, max(w.tabs, key=lambda t: t.at).tab)      # 방금 읽은 탭
        except Exception as e:
            if path and isinstance(e, ToolError) and e.code == "bad_input":
                self.show(say("rare", "창고: 아직 모르는 탭이거나 많이 가려졌음"))
                return
            self.show(say("rare", f"재산 못 셈: {getattr(e, 'say', None) or type(e).__name__}"[:60]))
            raise
        finally:
            if path and os.path.exists(path):
                os.remove(path)
        self.show(card)
        self.show(w)
