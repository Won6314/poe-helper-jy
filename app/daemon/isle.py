"""게임 PC의 지도 엔진이 청한 폭약 자리(A12): content에 찾게 하고, 나오는 답을 되돌려 보낸다."""
from __future__ import annotations

import threading
import time

from app import pc
from app.contracts import IsleAsk, IslePlans

from .lines import Line

LOOK_SEC = 0.5
TRIES = 3                # 못 보낸 답은 이만큼까지 다시 보낸다. 마지막 답이 안 가면 엔진이 계속 기다린다
RETRY_SEC = 3


class Isle:
    def __init__(self, line: Line, report):
        """line: 컨텐츠 줄. content는 상태를 들고 있어 작은 창과 같은 줄에서 하나씩 부른다."""
        self.line, self.report = line, report
        self.turn = 0                # 새 청이 오면 앞 청의 답을 그만 본다
        self.cond, self.next = threading.Condition(), None

    def start(self) -> None:
        threading.Thread(target=self._send, name="폭약 자리 보내기", daemon=True).start()

    def asked(self, ask: IsleAsk) -> None:
        """읽기 줄이 부른다."""
        self.turn += 1
        self.line.put("폭약 자리 청", self._ask, ask, self.turn)

    # ---- 컨텐츠 줄 ----
    def _ask(self, ask: IsleAsk, turn: int) -> None:
        if turn != self.turn:
            return
        try:
            from app import content
            content.isle_ask(ask)
        except Exception as e:
            self._stuck(ask, e)
            return
        self._again(ask, turn)

    def _again(self, ask: IsleAsk, turn: int) -> None:
        t = threading.Timer(LOOK_SEC, self.line.put, ("폭약 자리 답", self._look, ask, turn))
        t.daemon = True
        t.start()

    def _look(self, ask: IsleAsk, turn: int) -> None:
        if turn != self.turn:
            return
        try:
            from app import content
            plans = content.isle_plans()
        except Exception as e:
            self._stuck(ask, e)
            return
        if plans is not None:
            self._put(plans)
        if plans is None or plans.done < 100 and not plans.error:
            self._again(ask, turn)

    def _stuck(self, ask: IsleAsk, e: Exception) -> None:
        self.report("폭약 자리", e)
        self._put(IslePlans(id=ask.id, done=100, plans=(), error=f"막혔습니다: {getattr(e, 'say', None) or e or type(e).__name__}"[:120]))

    # ---- 보내기 ----
    def _put(self, plans: IslePlans) -> None:
        with self.cond:
            self.next = plans            # 아직 못 보낸 앞의 것은 새것이 대신한다
            self.cond.notify()

    def _send(self) -> None:
        while True:
            with self.cond:
                while self.next is None:
                    self.cond.wait()
                plans, self.next = self.next, None
            for _ in range(TRIES):
                try:
                    if pc.plans(plans):
                        break
                except Exception as e:
                    self.report("폭약 자리 보내기", e)
                time.sleep(RETRY_SEC)
                if self.next is not None:
                    break
