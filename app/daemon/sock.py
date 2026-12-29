"""데몬의 소켓. 연결 하나에 한 줄 묻고 한 줄 답한다. 받는 것은 judge와 health 둘뿐이다(설계 6.0)."""
from __future__ import annotations

import json
import os
import socket
import threading

from app import base
from app.base import ToolError, dto
from app.contracts import Clip

ENV = {"POE_VAR", "POE_SETTINGS", "POE_MARKET"}
JUDGE = {"clip", "on", "slot", "craft", "wait_sec"}


class Server:
    def __init__(self, daemon):
        self.daemon, self.path, self.s = daemon, base.var("daemon.sock"), None

    def start(self) -> None:
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(self.path)
            except OSError:
                pass
            else:
                raise ToolError("busy", "데몬이 이미 돌고 있다")
        if os.path.exists(self.path):
            os.unlink(self.path)
        self.s = socket.socket(socket.AF_UNIX)
        self.s.bind(self.path)
        os.chmod(self.path, 0o600)
        self.s.listen()
        threading.Thread(target=self._accept, name="소켓", daemon=True).start()

    def stop(self) -> None:
        if self.s:
            self.s.close()
            os.unlink(self.path)

    def _accept(self) -> None:
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c: socket.socket) -> None:
        with c, c.makefile("rw", encoding="utf-8") as f:
            try:
                c.settimeout(10)
                line = f.readline()
                c.settimeout(None)
                answer = base.pack(self.answer(json.loads(line)))
            except Exception as e:
                if not isinstance(e, ToolError):
                    self.daemon.report("소켓", e)
                answer = base.pack_error(e, "daemon")
            try:
                f.write(answer + "\n")
                f.flush()
            except OSError:
                pass                     # 물은 쪽이 기다리다 떠났다

    def answer(self, q: dict):
        cmd, a, env = q.get("cmd"), q.get("args") or {}, q.get("env") or {}
        if set(env) - ENV:
            raise ToolError("bad_input", "넘길 수 있는 환경은 " + ", ".join(sorted(ENV)))
        if cmd == "health":
            return {"code": self.daemon.code, "lines": self.daemon.doing()}
        if cmd != "judge" or set(a) - JUDGE or "clip" not in a:
            raise ToolError("bad_input", "데몬이 받는 것은 judge(clip, on, slot, craft, wait_sec)와 health")
        return self.daemon.judging.asked(dto.build(Clip, a["clip"], "clip"), a.get("on") or "지금", a.get("slot"), bool(a.get("craft")), float(a.get("wait_sec") or 30), env)
