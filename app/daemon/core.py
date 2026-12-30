"""데몬: 게임 PC에서 온 것을 읽어 알맞은 줄에 넘긴다. 셈하지 않고 부르고 넘기기만 한다(설계 1.2, 4.2)."""
from __future__ import annotations

import os
import signal
import sys
import time

from app import base, live, pc
from app.contracts import Clip, GameEvent, PanelPress, PcMessage

from . import service, sock
from .chores import Chores
from .isle import Isle
from .judging import Judging
from .lines import Report
from .stash import Stash
from .temple import Temple, is_mine
from .window import Sender, Window

RECONNECT_SEC = 30


class Daemon:
    def __init__(self, send: bool = True):
        """send=False면 옛 데몬 옆에서 읽고 판정만 한다. 게임 PC에 아무것도 보내지 않고, 때마다 바깥에서 받는 것(캐릭터, 판 것, 필터)도 하지 않는다. 코드 사본에서는 늘 그렇다."""
        self.send = send and not base.is_copy()
        if not self.send:                   # pc가 스스로 보내는 것(게임이 켜짐 → 창의 제목)까지 이 폴더에 쓰인다. 띄우는 프로세스도 물려받는다
            os.environ["POE_PC_DIR"] = base.var("screen", "no-send")
        self.report = Report()
        self.sender = Sender(self.report)
        self.window = Window(self.sender, self.report)
        self.isle = Isle(self.window.line, self.report)
        self.judging = Judging(self.show, self.install_filter, self.report, beside=not self.send)
        self.stash = Stash(self.show, self.report)
        self.temple = Temple(self.report)
        self.chores = Chores(self.show, pc.resend, self.report, self.send)
        self.reading = "시작"
        self.code = service.code_hash()

    # ---- 게임 PC로 ----
    def show(self, what) -> bool:
        if self.send:
            try:
                return pc.show(what)
            except Exception as e:          # 못 보내도 그 뒤의 일은 이어진다
                self.report("보내기", e)
                return False
        base.log("daemon", "보내지 않음", kind=type(what).__name__)
        return False

    def install_filter(self) -> bool:
        if not self.send:
            base.log("daemon", "보내지 않음", kind="필터")
            return False
        try:
            base.fresh("filter", "install")
            return True
        except Exception as e:
            self.report("필터 깔기", e)
            return False

    # ---- 읽기 줄 ----
    def start(self) -> None:
        for line in (*self.judging.lines(), self.window.line, self.stash.line, self.temple.line, self.chores):
            line.start()
        if self.send:                # 보내기를 끄면 창이 뜨지 않으니 작은 창의 일도 없다
            self.judging.resume()
            self.sender.start()
            self.isle.start()

    def read(self) -> None:
        """한 번 이어서 끊길 때까지."""
        self.reading = "잇는 중"
        for m in pc.stream(live.state().log_offset, live.prefilter()):
            self.reading = "이어짐"
            try:
                self.take(m)
            except Exception as e:
                self.report("읽기", e)

    def take(self, m: PcMessage | PanelPress) -> None:
        if isinstance(m, PanelPress):
            if self.send:
                self.window.pressed(m)
            return
        if m.f == "isle":
            if self.send:
                self.isle.asked(m.isle)
            return
        if m.f == "stash":
            if self.send:            # 가져오면 게임 PC의 그림이 지워진다
                if is_mine(m.t):
                    self.temple.copied(m.t)
                else:
                    self.stash.copied(m.t, m.ts)
            return
        for x in live.feed(m):
            if isinstance(x, Clip):
                self.judging.copied(x)
            else:
                self.happened(x)
        if m.f == "hello":
            self.chores.connected()

    def happened(self, e: GameEvent) -> None:
        st = live.state()
        if e.kind == "area":
            self.window.moved(st.area_seed)
        if e.kind == "death" or not st.other_character:
            self.chores.event(e, st.town)

    def forever(self) -> None:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        self.server = sock.Server(self)
        self.server.start()
        base.log("daemon", "켜짐", send=self.send, code=self.code)
        self.start()
        try:
            while True:
                try:
                    self.read()
                except Exception as e:
                    self.report("잇기", e)
                self.reading = "끊김"
                time.sleep(RECONNECT_SEC)
        finally:
            self.close()

    def close(self) -> None:
        self.judging.stop_craft()
        self.chores.stop()
        self.server.stop()
        base.log("daemon", "꺼짐")

    def leave(self) -> None:
        """읽기 줄은 게임 PC의 다음 줄을 기다리며 멈춰 있어 스스로 못 끝난다. 정리하고 프로세스를 끝낸다"""
        try:
            self.close()
        finally:
            os._exit(0)

    def doing(self) -> dict[str, str]:
        out = {"읽기": self.reading}
        for line in (*self.judging.lines(), self.window.line, self.stash.line, self.temple.line, self.chores.line):
            out[line.name] = (line.doing or "쉼") + (f" (대기 {line.waiting()})" if line.waiting() else "")
        if self.chores.jobs:
            out["뒤에서"] = ", ".join(j[0] for j in self.chores.jobs)
        if not self.send:
            out["보내기"] = "꺼짐"
        return out


def run(send: bool = True) -> None:
    os.environ["POE_SESSION"] = "게임"        # 띄우는 모듈이 물려받는다
    Daemon(send).forever()
