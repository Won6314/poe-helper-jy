from __future__ import annotations

from app.base.cmd import Cmd

from . import install, restart, start, stop


def _run(a):
    from .core import run
    run(send=not a.no_send)


def _none(p):
    return None


def _run_args(p):
    p.add_argument("--no-send", action="store_true", help="옛 데몬 옆에서 읽고 판정만 한다. 게임 PC에 아무것도 보내지 않고, 캐릭터·조언·판 것·필터를 저절로 받지 않는다")


def _text(s) -> str:
    return "" if s is None else s.line + (f"\n→ {s.fix}" if s.fix else "")


COMMANDS = {"daemon run": Cmd(args=_run_args, run=_run, text=_text),
            "daemon start": Cmd(args=_none, run=lambda a: start(), text=_text),
            "daemon stop": Cmd(args=_none, run=lambda a: stop(), text=_text),
            "daemon restart": Cmd(args=_none, run=lambda a: restart(), text=_text),
            "daemon install": Cmd(args=_none, run=lambda a: install(), text=_text)}
