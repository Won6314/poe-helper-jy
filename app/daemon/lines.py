"""줄: 일을 하나씩 차례로 하는 스레드. 한 일이 실패하면 기록하고 다음 일로 간다."""
from __future__ import annotations

import queue
import threading
import time
import traceback

from app import base

QUIET_SEC = 600      # 같은 까닭의 실패는 이만큼 지나야 다시 적는다


class Report:
    """실패를 도구 기록에 적는다. 매초 도는 일이 같은 줄로 기록을 채우지 않게 한다."""

    def __init__(self):
        self.last: dict[str, tuple[str, float]] = {}

    def __call__(self, what: str, e: BaseException) -> None:
        text = f"{getattr(e, 'code', type(e).__name__)}: {getattr(e, 'say', None) or e}"[:300]
        said, at = self.last.get(what, ("", 0.0))
        if said == text and time.time() - at < QUIET_SEC:
            return
        self.last[what] = (text, time.time())
        known = hasattr(e, "say")
        base.log("daemon", "실패", job=what, error=text, tb=None if known else "".join(traceback.format_exception(e))[-800:])


class Line:
    def __init__(self, name: str, report: Report, idle=None, every: float | None = None):
        """idle: every초 동안 일이 없으면 부른다."""
        self.name, self.report, self.idle, self.every = name, report, idle, every
        self.doing: str | None = None
        self.q: queue.Queue = queue.Queue()

    def start(self) -> None:
        threading.Thread(target=self._work, name=self.name, daemon=True).start()

    def put(self, what: str, fn, *args) -> None:
        self.q.put((what, fn, args))

    def waiting(self) -> int:
        return self.q.qsize()

    def busy(self) -> bool:
        return self.q.unfinished_tasks > 0

    def _work(self) -> None:
        while True:
            try:
                what, fn, args = self.q.get(timeout=self.every)
            except queue.Empty:
                self.run("쉬는 동안", self.idle)
                continue
            self.run(what, fn, *args)
            self.q.task_done()

    def run(self, what: str, fn, *args) -> None:
        self.doing = what
        try:
            fn(*args)
        except Exception as e:
            self.report(what, e)
        finally:
            self.doing = None
