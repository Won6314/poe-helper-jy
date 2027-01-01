"""poe judge, poe judge last."""
from __future__ import annotations

import argparse
import hashlib
import os
from dataclasses import asdict, replace

from app import base
from app.base import ToolError
from app.base.cmd import Cmd
from app.contracts import SLOT_KO, CardLine, Clip, Slot, Verdict

from . import core


def clip_of(text: str) -> Clip:
    return Clip(id=hashlib.sha256(text.encode()).hexdigest()[:16], at=base.now(), text=text, by="llm")


def _slot(word: str | None) -> Slot | None:
    if word is None or word in SLOT_KO or word.startswith("jewel:"):
        return word
    found = [s for s, ko in SLOT_KO.items() if ko == word]
    if not found:
        raise ToolError("bad_input", f"'{word}' 칸은 없습니다. 쓸 수 있는 것: {', '.join(SLOT_KO.values())}")
    return found[0]


def _text(source: str) -> str:
    if source == "-":
        return base.stdin()
    try:
        with open(source, encoding="utf-8") as f:
            return f.read()
    except OSError:
        raise ToolError("bad_input", f"{source}을(를) 못 읽었습니다. 복사 글이 든 파일이나 -를 적으세요") from None


def _run(a: argparse.Namespace) -> Verdict:
    clip, slot = clip_of(_text(a.source)), _slot(a.slot)
    if a.daemon:
        env = {k: os.environ[k] for k in ("POE_VAR", "POE_SETTINGS", "POE_MARKET") if k in os.environ}
        return base.ask("judge", {"clip": asdict(clip), "on": a.on, "slot": slot, "craft": a.craft, "wait_sec": a.wait}, env,
                        timeout_s=60 + (2 * a.wait if a.craft else 0))
    verdict = core.judge(clip, a.on, slot)
    if not a.craft:
        return verdict
    verdict = core.craft(clip, a.wait)
    try:
        return core.worn(clip, a.wait)
    except ToolError as e:        # 팔 때의 길은 이미 풀었다
        return replace(verdict, missing={**verdict.missing, "craft_worn": e.say})


def _args(p: argparse.ArgumentParser) -> None:
    p.add_argument("source", help="복사한 아이템 글이 든 파일. -면 표준 입력")
    p.add_argument("--on", default=core.NOW, help="끼워 볼 캐릭터")
    p.add_argument("--slot", help="이 칸에만 끼워 본다(반지1, 방패 …)")
    p.add_argument("--craft", action="store_true", help="더 올릴 제작 길까지")
    p.add_argument("--wait", type=float, default=20, help="제작 길을 기다릴 초. 내가 낄 때를 재는 것도 이만큼")
    p.add_argument("--daemon", action="store_true", help="떠 있는 데몬에 묻는다")


def _args_last(p: argparse.ArgumentParser) -> None:
    p.add_argument("n", nargs="?", type=int, default=1, help="몇 개")
    p.add_argument("--card", action="store_true", help="옵션 표와 제작 길까지")


def _last(a: argparse.Namespace) -> list[Verdict]:
    found = core.last(a.n)
    return found if a.card else [replace(v, card=()) for v in found]


def _card_line(c: CardLine) -> str:
    side = {"P": "접두", "S": "접미", None: ""}[c.side]
    return ("" if c.kind == "head" else "  ") + " ".join(x for x in (side, c.text, c.tier, c.value, c.tag) if x)


def text(v: Verdict) -> str:
    out = [f"{v.title}  {v.at[:16].replace('T', ' ')}", *v.lines, *v.extra]
    if v.label:
        out.append(f"조건: {v.label}")
    if v.wear:
        out += [f"- {n}" for n in v.wear.notes]
    if "craft_worn" in v.missing:
        out.append(f"내가 낄 제작 못 잼: {v.missing['craft_worn']}")
    if v.price and (found := next((e.search for e in (v.price.best, *v.price.tried) if e.search), None)):
        out.append(f"{'매물' if found.expect is not None else found.label}: {found.url}")
    out += [_card_line(c) for c in v.card]
    return "\n".join(out)


COMMANDS = {
    "judge": Cmd(args=_args, run=_run, text=text),
    "judge last": Cmd(args=_args_last, run=_last, text=lambda vs: "\n\n".join(text(v) for v in vs) or "판정한 것이 아직 없습니다"),
}
