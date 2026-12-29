"""컨텐츠의 작은 창(A12): 누른 것과 2초마다의 틈을 content.step에 넘기고 답을 창에 보낸다."""
from __future__ import annotations

import threading

from app import live, pc
from app.contracts import Panel, PanelLine, PanelPress

from .lines import Line

TICK_SEC = 2


class Sender:
    """창에 보내는 스레드. 1~2초가 걸리므로 그 사이 새것이 오면 앞의 것은 건너뛴다."""

    def __init__(self, report):
        self.report, self.cond, self.next = report, threading.Condition(), None

    def start(self) -> None:
        threading.Thread(target=self._work, name="창 보내기", daemon=True).start()

    def panel(self, run: str, panel: Panel | None, ack: str | None) -> None:
        with self.cond:
            if self.next and self.next[0] == run and self.next[1] != "close":
                panel, ack = panel or self.next[1], ack or self.next[2]
            self.next = (run, panel, ack)
            self.cond.notify()

    def close(self, run: str) -> None:
        with self.cond:
            self.next = (run, "close", None)
            self.cond.notify()

    def _work(self) -> None:
        while True:
            with self.cond:
                while self.next is None:
                    self.cond.wait()
                (run, panel, ack), self.next = self.next, None
            try:
                pc.close_panel(run) if panel == "close" else pc.panel(run, panel, ack)
            except Exception as e:
                self.report("창 보내기", e)


class Open:
    """켜진 창 하나."""

    def __init__(self, press: PanelPress, seed: int | None):
        self.content, self.run, self.seed = press.content, press.run, seed
        self.panel: Panel | None = None      # 마지막으로 보낸 것


class Window:
    def __init__(self, sender: Sender, report):
        self.report, self.sender = report, sender
        self.line = Line("컨텐츠", report, idle=self._tick, every=TICK_SEC)
        self.open: Open | None = None

    # ---- 읽기 줄이 부르는 것 ----
    def pressed(self, p: PanelPress) -> None:
        self.line.put("창의 버튼", self._press, p)

    def moved(self, seed: int | None) -> None:
        self.line.put("지역 바뀜", self._move, seed)

    # ---- 컨텐츠 줄 ----
    def _press(self, p: PanelPress) -> None:
        w = self.open
        known = w is not None and w.run == p.run
        if p.op == "end":
            self._end(w, p) if known else self.sender.close(p.run)
            return
        if p.op == "start" or not known:       # 모르는 창의 버튼은 데몬을 다시 켜기 전의 창이다. 이어받아야 지역을 나갈 때 닫힌다
            if w:
                self._end(w, None)
            self.open = Open(p, live.state().area_seed)
        self._step(p)

    def _move(self, seed: int | None) -> None:
        w = self.open
        if w is None or seed is None or seed == w.seed:
            return
        if not self._step(None):               # 섬 밖에서 켜 두고 기다리거나 들어온 것이면 content가 창을 준다. 그러면 이어 간다
            self._end(w, None)

    def _tick(self) -> None:
        if self.open:
            self._step(None)

    def _end(self, w: Open, p: PanelPress | None) -> None:
        self.open = None
        self.sender.close(w.run)
        from app import content
        content.step(p or PanelPress(content=w.content, run=w.run, id="", op="end", button=None, x=None, y=None, shift=None, cancel=False), live.state())

    def _step(self, press: PanelPress | None) -> bool:
        """content가 창을 주었으면 참. 그 창은 그때 있던 지역의 것이 된다: 2초마다의 틈이 지역 바뀜보다 먼저 새 지역을 볼 수도 있다."""
        w, stuck = self.open, False
        try:
            from app import content            # 여기서 읽는다: 이 모듈이 깨져도 데몬의 다른 일은 돈다
            st = live.state()
            panel = content.step(press, st)
            if panel is not None:
                w.seed = st.area_seed
        except Exception as e:
            self.report("컨텐츠", e)
            stuck = True
            line = PanelLine(f"막혔습니다: {getattr(e, 'say', None) or e or type(e).__name__}"[:120], "bad")
            panel = Panel(title=w.panel.title if w.panel else "컨텐츠", lines=(line,), progress=None, busy=False, buttons=(), choices=(), marks=(), anchors=(), pick=None)
        new = panel is not None and panel != w.panel      # 기다리는 동안에는 2초마다 같은 창이 온다
        if new:
            w.panel = panel
        if new or press is not None:
            self.sender.panel(w.run, panel if new else None, press.id if press else None)
        return panel is not None and not stuck
