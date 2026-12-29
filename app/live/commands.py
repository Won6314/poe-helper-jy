"""poe live, live events, live deaths, live log"""
from __future__ import annotations

import argparse
import os

from app.base.cmd import Cmd
from app.contracts import Death, GameEvent, LiveState

from . import core, deathcap

KIND_KO = {"game_on": "게임 켜짐", "game_off": "게임 꺼짐", "level": "레벨업", "area": "지역", "death": "사망", "node": "노드", "points": "포인트", "clip": "복사", "system": "알림"}


def minutes(s: str) -> int:
    unit = {"m": 1, "h": 60, "d": 1440}.get(s[-1:])
    if not unit or not s[:-1].isdigit():
        raise argparse.ArgumentTypeError("30m, 2h, 1d처럼 적는다")
    return int(s[:-1]) * unit


def state_text(s: LiveState) -> str:
    if not s.seen_at:
        return "게임 PC에서 온 신호가 아직 없습니다."
    game = "게임 켜짐" if s.game_on else "게임 꺼짐" if s.connected else "게임 PC와 끊김"
    out = [f"{game} · 마지막 신호 {s.seen_at[:19].replace('T', ' ')}",
           f"{s.area or s.area_id} · {'마을' if s.town else f'지역 레벨 {s.area_level}'} · {s.entered_at[5:16].replace('T', ' ')}에 들어옴" if s.area_id else "위치 모름",
           f"레벨 {s.level if s.level is not None else '모름'} · 오늘 사망 {s.deaths_today}번"]
    if s.other_character:
        out.append("다른 캐릭터로 하는 중이라 내 캐릭터에 적지 않습니다.")
    return "\n".join(out)


def _what(e: GameEvent) -> str:
    d = e.data
    if e.kind == "level":
        return f"{d['level']}레벨"
    if e.kind == "area":
        return f"{d['name'] or d['id']}" + ("" if d["town"] else f" ({d['level']})")
    if e.kind == "death":
        return f"{d['area'] or d['area_id']} ({d['area_level']})"
    if e.kind == "node":
        return f"{'찍음' if d['op'] == 'alloc' else '뺌'} {d['name']}" + ("" if d["character"] else " (아틀라스나 기원의 나무)")
    if e.kind == "points":
        return f"{'무기 세트' if d['weapon_set'] else '패시브'} {d['n']}"
    return d.get("text", "").replace("\n", " / ")[:80]


def events_text(rows: list[GameEvent]) -> str:
    return "\n".join(f"{e.ts[5:19].replace('T', ' ')} {KIND_KO[e.kind]} {_what(e)}".rstrip() for e in rows) or "그동안 일어난 일이 없습니다."


def _shots(what: str, files: tuple[str, ...]) -> str:
    """그림 묶음 하나: 시각 범위, 폴더, 첫 파일과 마지막 파일"""
    folder, names = os.path.dirname(files[0]), [os.path.basename(p) for p in files]
    span = "" if files[0].endswith(".png") else f" (사망 {deathcap.ms(files[0]) / 1000:.1f}~{deathcap.ms(files[-1]) / 1000:.1f}초 {what})"
    return f"  {what} {len(files)}장{span}: {folder}/ {names[0]}" + (f" … {names[-1]}" if len(names) > 1 else "")


def deaths_text(rows: list[Death]) -> str:
    out = []
    for d in rows:
        out.append(f"{d.at[:19].replace('T', ' ')} {d.area}({d.area_level}) 레벨 {d.level} · 그림 전 {len(d.before)}장, 후 {len(d.after)}장" + (f" · {d.why}" if d.why else ""))
        out += [_shots(what, files) for what, files in (("전", d.before), ("후", d.after)) if files]
        if d.now and d.now.values:
            out.append(f"  그때 값({d.now.at[:16]}): " + ", ".join(f"{k} {v:,.0f}" for k, v in d.now.values.items()))
    return "\n".join(out) or "적힌 사망이 없습니다."


def _events_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--since", type=minutes, default=30, help="30m, 2h, 1d. 기본 30m")
    p.add_argument("--kind", nargs="*", choices=list(KIND_KO), default=[], help="이 종류만")


def _deaths_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("-n", type=int, default=5, help="최근 몇 번. 그림의 자리 전부는 --json")
    p.add_argument("--pull", action="store_true", help="아직 안 받은 그림을 게임 PC에서 받는다")


def _deaths_run(a: argparse.Namespace) -> list[Death]:
    if a.pull:
        deathcap.pull_deaths()
    return deathcap.deaths(a.n)


def _log_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("pattern", help="정규식")
    p.add_argument("--context", type=int, default=5, help="앞뒤로 함께 볼 줄 수")
    p.add_argument("--since", type=minutes, default=None, help="30m, 2h, 1d")


COMMANDS = {
    "live": Cmd(args=lambda p: None, run=lambda a: core.state(), text=state_text),
    "live events": Cmd(args=_events_args, run=lambda a: core.events(a.since, tuple(a.kind)), text=events_text),
    "live deaths": Cmd(args=_deaths_args, run=_deaths_run, text=deaths_text),
    "live log": Cmd(args=_log_args, run=lambda a: core.game_log(a.pattern, a.context, a.since), text=lambda rows: "\n".join(rows) or "맞는 줄이 없습니다."),
}
