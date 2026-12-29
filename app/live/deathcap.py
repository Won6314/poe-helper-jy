"""사망 화면. 찍는 것은 게임 PC가 로그를 보고 스스로 하고, 여기서는 받아서 적는다: deathcap/deaths.jsonl, deathcap/<날짜>/<키>-before-<ms>.jpg와 -after-<ms>.jpg"""
from __future__ import annotations

import datetime
import glob
import json
import os
import re
import shutil
import time
from dataclasses import replace

from app import base, pc
from app.base import dto
from app.contracts import Death, DeathcapConfig, GameEvent, Measurement

from . import core, log

KEEP_DAYS = 30
MAX_WAIT_SEC = 15        # 게임 PC가 저장을 마치기를 기다리는 시간. 넘으면 다음에 받는다
TAIL_SEC = 60            # 단계표가 끝나고 이만큼 지났으면 마쳤다는 줄이 없어도(도우미가 꺼졌다) 더 찍히지 않는다
DEFAULT = {"before_ms": 5000, "before_every_ms": 250, "after": [[30000, 500], [180000, 2000], [600000, 5000]], "revive_pattern": log.revive_pattern()}      # 기계 설정에 없을 때


def config() -> DeathcapConfig:
    c = base.config()
    d = {**DEFAULT, **c.deathcap}
    path = d.get("log") or c.pc.get("log")
    if not c.character or not path:
        raise base.ToolError("not_set", "캐릭터 이름이나 게임 로그의 자리가 비어 있다", "helper-settings/config.json의 character와 게임 로그 자리를 적는다")
    return DeathcapConfig(v=2, pattern=log.death_pattern(c.character), revive_pattern=d["revive_pattern"], before_ms=d["before_ms"], before_every_ms=d["before_every_ms"],
                          after=tuple((until, every) for until, every in d["after"]), keep_deaths=d["keep_deaths"], foreground_only=d["foreground_only"], format="jpg", log=path)


def _file() -> str:
    return base.var("deathcap", "deaths.jsonl")


def row(line: str) -> Death:
    d = json.loads(line)
    if d["v"] == 1:
        d = {**{k: v for k, v in d.items() if k != "files"}, "v": 2, "before": [], "after": d["files"], "done": True}
    return dto.build(Death, d)


def _rows() -> dict[str, Death]:
    """키마다 마지막에 적은 것. 그림을 받으면 한 줄을 더 적는다."""
    try:
        with open(_file(), encoding="utf-8") as f:
            return {d.key: d for d in (row(line) for line in f if line.strip())}
    except FileNotFoundError:
        return {}


def deaths(n: int = 5) -> list[Death]:
    return sorted(_rows().values(), key=lambda d: d.key, reverse=True)[:n]


def _death(e: GameEvent, now: Measurement | None, at_least: int | None) -> Death:
    digits = re.sub(r"\D", "", e.ts[:19])
    return Death(v=2, key=digits[:8] + "-" + digits[8:], at=e.ts, area=e.data["area"] or e.data["area_id"] or "모르는 곳", area_level=e.data["area_level"] or 0,
                 level=core.higher(e.data["level"], at_least) or 0, before=(), after=(), done=False, why="찍는 중", now=now)


def note_death(event: GameEvent, now: Measurement | None, at_least: int | None = None) -> Death:
    """바로 적는다. 그림은 부활한 뒤 pull_deaths가 받는다."""
    d = _death(event, now, at_least)
    base.append(_file(), d)
    return d


def pull_deaths() -> list[Death]:
    """그림을 아직 안 받은 사망과 적지 못한 사망을 받는다. 돌려주는 것은 이번에 다 받은 것"""
    have = _rows()
    missed = (_death(e, None, None) for e in core.events(core.EVENT_DAYS * 1440, ("death",)))
    left = {d.key: d for d in (*(d for d in missed if d.key not in have), *have.values()) if not d.done}
    if not left:
        return []
    end = max((until for until, _ in config().after), default=0) / 1000 + TAIL_SEC
    over = tuple(d.key for d in left.values() if time.time() - datetime.datetime.fromisoformat(d.at).timestamp() > end)
    out = []
    for key, (done, files, why) in pc.fetch_deaths(list(left), MAX_WAIT_SEC, over).items():
        if not done:
            continue
        folder = base.var("deathcap", left[key].at[:10])
        os.makedirs(folder, exist_ok=True)
        got = [shutil.move(p, os.path.join(folder, os.path.basename(p))) for p in files]
        before = [p for p in got if "-before-" in p]
        d = replace(left[key], before=tuple(sorted(before, key=ms, reverse=True)), after=tuple(sorted((p for p in got if p not in before), key=ms)), done=True, why=why)
        base.append(_file(), d)
        out.append(d)
    return out


def ms(path: str) -> int:
    """그림의 이름 끝의 수. 옛 그림(<키>-1.png)은 차례 번호다"""
    return int(os.path.splitext(path)[0].rpartition("-")[2])


def clean() -> int:
    cut = core.ago(days=KEEP_DAYS)[:10]
    n = core.clean_events()
    for folder in glob.glob(base.var("deathcap", "????-??-??")):
        if os.path.basename(folder) < cut:
            shutil.rmtree(folder)
            n += 1
    with base.locked(_file()):
        rows = _rows()
        keep = [d for d in rows.values() if d.at >= cut]
        if len(keep) < len(rows):
            base.write(_file(), "".join(dto.dump(d) + "\n" for d in keep))
    return n + len(rows) - len(keep)
