"""짧은 확인: 데몬 정상 기동 1회와 대표 판정·소켓 응답만 확인한다. 게임 PC에는 보내지 않는다."""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
import time

from app import base
from app import contracts as C

from .fakes import Fakes, blank, clip_text

LOG = pathlib.Path(__file__).parent.parent / "live/sample-log.txt"
UNIQUE = "고유/목걸이"
ENV = ("POE_VAR", "POE_MARKET", "POE_SETTINGS", "POE_PC_DIR")


def log_messages() -> list[C.PcMessage]:
    now, out, o = time.strftime("%Y/%m/%d %H:%M:%S", time.gmtime(time.time() + 9 * 3600 + 1)), [], 0
    for line in LOG.read_text().replace("sample_warrior", base.config().character).splitlines()[:30]:
        o += len(line.encode()) + 1
        out.append(blank(C.PcMessage, f="log", o=o, t=now + line[19:]))
    return out


def ask(cmd: str, args: dict) -> dict:
    with base.host.connect(base.var("daemon.sock"), 30) as s:
        s.sendall((base.dto.dump({"cmd": cmd, "args": args, "env": {}}) + "\n").encode())
        return json.loads(s.makefile(encoding="utf-8").readline())


def check() -> C.ToolStatus:
    talk = [blank(C.PcMessage, f="hello"), blank(C.PcMessage, f="beat", game=True), *log_messages(),
            blank(C.PcMessage, f="clip", ts=base.now(), t=clip_text(UNIQUE))]
    old = {k: os.environ.get(k) for k in ENV}
    bad = []
    with tempfile.TemporaryDirectory(prefix="poe-daemon-", ignore_cleanup_errors=base.host.WINDOWS) as var, Fakes(talk) as f:
        os.environ.update(POE_VAR=var, POE_MARKET="saved", POE_PC_DIR=os.path.join(var, "pc"))
        try:
            from . import chores, core, sock
            f._put(base, "is_copy", lambda: False)
            d = core.Daemon()
            f._put(chores, "NODE_QUIET_SEC", 0.1)
            server = sock.Server(d)
            server.start()
            d.start()
            d.read()
            end = time.time() + 5
            while time.time() < end and not any(isinstance(x, C.Verdict) for x in f.sent):
                time.sleep(0.05)
            if not any(isinstance(x, C.Verdict) for x in f.sent):
                bad.append("복사 글 판정이 안 나옴")
            clip = C.Clip("0" * 16, base.now(), clip_text("희귀/반지"), "llm")
            ans = ask("judge", {"clip": clip, "craft": False})
            if ans.get("ok", {}).get("clip_id") != clip.id:
                bad.append(f"소켓 판정 실패: {str(ans)[:160]}")
            if "lines" not in ask("health", {}).get("ok", {}):
                bad.append("소켓 상태 응답 실패")
            d.chores.stop()
            server.stop()
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return C.ToolStatus("daemon", not bad, "; ".join(bad) or "정상 기동 1회 · 복사 판정 · 소켓 응답 정상", None)


if __name__ == "__main__":
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
