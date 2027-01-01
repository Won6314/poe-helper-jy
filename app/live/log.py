"""게임 로그 한 줄 → 게임 상태와 사건. 파일도 시계도 보지 않는다.

줄 모양:
  2026/12/15 23:15:19 16795171 2caa05ff [DEBUG Client 20900] Generating level 40 area "G3_8" with seed 3479506496
  2026/12/15 23:15:19 16795531 775ae813 [INFO Client 20900] [SCENE] Set Source [물에 잠긴 도시]
  … [INFO Client 20900] : 내캐릭터(타이탄) 님이 40레벨이 되었습니다.

지역은 두 줄이 짝이다. Generating에서 자리를 옮기고 이름은 비워 둔다. 이름 줄이 오면 채우고 사건을 낸다.
이름이 비어 있는 것이 곧 '짝을 기다리는 중'이라, 그 사이에 데몬이 꺼져도 live.json만으로 이어진다.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import replace

from app.contracts import GameEvent, LiveState

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    _CFG = json.load(_f)

HEAD = r"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d"
REST = r" \d+ \S+ \[(\w+) Client (\d+)\] "
DEATH = _CFG["death_template"]
REVIVE = _CFG["revive_text"]

LINE = re.compile(rf"^({HEAD}){REST}(.*)$")
AREA = re.compile(r'^Generating level (\d+) area "([^"]+)"(?: with seed (\d+))?')
SCENE = re.compile(r"^\[SCENE\] Set Source \[(.*)\]$")
NOT_A_NAME = re.compile(r"^(\(null\)|\d+장)$")
LEVEL = re.compile(r"^: (\S+)\([^)]*\) 님이 (\d+)레벨이 되었습니다")
DIED = re.compile(r"^: (\S+) 님이 사망했습니다")
NODE = re.compile(r"^Successfully (allocated|unallocated) passive skill id: ([^,]+), name: (.*)$")
OTHER_TREE = re.compile("^(" + "|".join(re.escape(p) for p in _CFG["other_tree_prefixes"]) + ")")
POINTS = re.compile(r"^: 패시브 스킬 포인트 (\d+)포인트를 획득했습니다")
SET_POINTS = re.compile(r"^: 무기 세트 패시브 스킬 포인트를 (\d+) 획득했습니다")
SYSTEM = {what: re.compile(rx) for what, rx in _CFG["system_patterns"].items()}

PREFILTER = _CFG["prefilter"]


def death_pattern(char: str) -> str:
    """게임 PC가 사망을 알아채는 정규식. .NET 문법이고 로그 시각은 이름 붙은 묶음 ts다."""
    return f"^(?<ts>{HEAD}){REST}{DEATH.format(char=re.escape(char))}"


def revive_pattern() -> str:
    """게임 PC가 부활을 알아채는 정규식."""
    return f"^{HEAD}{REST}{REVIVE}"


def is_town(area_id: str) -> bool:
    """마을과 은신처. MapHideout…은 은신처를 얻는 지도라 마을이 아니다."""
    return area_id.lower().endswith("_town") or area_id.startswith("Hideout")


def _iso(log_ts: str) -> str:
    return log_ts.replace("/", "-").replace(" ", "T") + "+09:00"


def _area(s: LiveState) -> GameEvent:
    return GameEvent(s.entered_at, "area", {"id": s.area_id, "name": s.area, "level": s.area_level, "seed": s.area_seed, "town": s.town})


def step(s: LiveState, line: str, char: str) -> tuple[LiveState, list[GameEvent]] | None:
    """줄 하나를 넣은 뒤의 상태와 사건. 로그 줄의 모양이 아니면 None.

    다른 캐릭터로 하는 동안에는 자리만 따라가고 사건은 내지 않는다. 내 캐릭터의 레벨업이나 사망이 나오면 돌아온다.
    """
    m = LINE.match(line.rstrip("\r\n"))
    if not m:
        return None
    ts, body = _iso(m[1]), m[4]
    out: list[GameEvent] = []

    if x := AREA.match(body):
        if s.area_id and s.area is None:        # 앞 지역의 이름 줄이 끝내 안 왔다
            out.append(_area(s))
        s = replace(s, area_id=x[2], area=None, area_level=int(x[1]), area_seed=int(x[3]) if x[3] else None, town=is_town(x[2]), entered_at=ts)
    elif x := SCENE.match(body):
        if s.area_id and s.area is None and not NOT_A_NAME.match(x[1]):
            s = replace(s, area=x[1])
            out.append(_area(s))
    elif x := LEVEL.match(body):
        s = replace(s, other_character=x[1] != char)
        if x[1] == char:
            s = replace(s, level=int(x[2]))
            out.append(GameEvent(ts, "level", {"level": s.level}))
    elif x := DIED.match(body):
        s = replace(s, other_character=x[1] != char)
        if x[1] == char:
            out.append(GameEvent(ts, "death", {"area_id": s.area_id, "area": s.area, "area_level": s.area_level, "level": s.level}))
    elif x := NODE.match(body):
        sid = x[2].strip()
        out.append(GameEvent(ts, "node", {"op": "alloc" if x[1] == "allocated" else "unalloc", "sid": sid, "name": x[3].strip(), "character": not OTHER_TREE.match(sid)}))
    elif x := POINTS.match(body):
        out.append(GameEvent(ts, "points", {"n": int(x[1]), "weapon_set": False}))
    elif x := SET_POINTS.match(body):
        out.append(GameEvent(ts, "points", {"n": int(x[1]), "weapon_set": True}))
    else:
        for what, rx in SYSTEM.items():
            if rx.match(body):
                out.append(GameEvent(ts, "system", {"what": what, "text": body[2:][:80]}))
                break
    return s, [] if s.other_character else out
