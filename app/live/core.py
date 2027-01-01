"""게임 상태와 사건을 디스크에 둔다: live.json, events/<날짜>.jsonl. 쓰는 것은 데몬이 부르는 feed 하나다."""
from __future__ import annotations

import datetime
import glob
import hashlib
import json
import os
from dataclasses import replace

from app import base, pc
from app.base import dto
from app.contracts import Clip, GameEvent, LiveState, PcMessage, ToolStatus

from . import log

KST = datetime.timezone(datetime.timedelta(hours=9))
FROM_LOG = ("level", "area", "death", "node", "points", "system")


def _live_cfg():
    return base.config().live


def event_days() -> int:
    return _live_cfg()["event_days"]
EMPTY = LiveState(v=1, log_offset=0, connected=False, game_on=False, seen_at="", level=None, area_id=None, area=None, area_level=None, area_seed=None,
                  town=False, entered_at=None, deaths_today=0, other_character=False)

# 이미 적은 줄을 다시 읽을 때 쓰는 표시. feed를 부르는 프로세스(데몬) 안에만 있다
_quiet_until = ""        # live.json이 없어 처음부터 읽는 동안: 이때보다 앞선 일은 적기만 하고 돌려주지 않는다
_written_until = ""      # 여기까지는 events/에 이미 있다
_reread = False          # 로그가 앞으로 돌아갔다: _written_until까지의 줄은 상태에도 다시 넣지 않는다
_unread = 0


def _now() -> datetime.datetime:
    return datetime.datetime.now(KST)


def iso(t: datetime.datetime) -> str:
    return t.astimezone(KST).isoformat(timespec="seconds")


def ago(**kw: float) -> str:
    return iso(_now() - datetime.timedelta(**kw))


def _path() -> str:
    return base.var("live.json")


def _saved() -> LiveState | None:
    try:
        with open(_path(), encoding="utf-8") as f:
            return dto.load(LiveState, f.read())
    except FileNotFoundError:
        return None


def higher(level: int | None, at_least: int | None) -> int | None:
    """레벨은 내려가지 않는다. 로그에 레벨업 줄이 없는 때가 있어(92레벨이 그랬다) 캐릭터 파일의 레벨과 견줘 큰 것을 쓴다."""
    return max((x for x in (level, at_least) if x is not None), default=None)


def state(at_least: int | None = None) -> LiveState:
    s = _saved() or EMPTY
    fresh = s.connected and s.seen_at >= ago(seconds=_live_cfg()["signal_sec"])
    return replace(s, level=higher(s.level, at_least), connected=fresh, game_on=fresh and s.game_on,
                   deaths_today=s.deaths_today if s.seen_at[:10] == iso(_now())[:10] else 0)


def feed(m: PcMessage) -> list[GameEvent | Clip]:
    global _quiet_until, _written_until, _reread, _unread
    at = iso(_now())
    s = _saved()
    if s is None:
        s, _quiet_until, _written_until, _reread = EMPTY, at, _last_written(), False
    if s.seen_at[:10] != at[:10]:
        s = replace(s, deaths_today=0)
    out: list[GameEvent | Clip] = []

    if m.f == "lost":
        if s.game_on:
            out.append(GameEvent(at, "game_off", {}))
        s = replace(s, connected=False, game_on=False)
    else:
        if s.game_on and s.seen_at < ago(seconds=_live_cfg()["signal_sec"]):        # 데몬이 죽어 있었다. 마지막 신호까지만 켜져 있던 것으로 친다
            out.append(GameEvent(s.seen_at, "game_off", {}))
            s = replace(s, game_on=False)
        s = replace(s, connected=True, seen_at=at)

    if m.f == "beat":
        if m.game is not None and m.game != s.game_on:
            out.append(GameEvent(at, "game_on" if m.game else "game_off", {}))
            s = replace(s, game_on=m.game)
        if _unread:
            base.log("live", "못 읽은 로그 줄", n=_unread)
            _unread = 0
    elif m.f == "clip" and m.t and m.t.strip():
        clip = Clip(id=hashlib.sha256(m.t.encode()).hexdigest()[:16], at=iso(datetime.datetime.fromisoformat(m.ts)) if m.ts else at, text=m.t, by="game")
        _write([GameEvent(clip.at, "clip", {"id": clip.id, "text": clip.text})])
        out.append(clip)
    elif m.f == "log":
        if m.o is not None and m.o < s.log_offset:
            _written_until, _reread = _last_written(), True
        s, events = _log_line(s, m.t, at)
        out += events
        if m.o is not None:
            s = replace(s, log_offset=m.o)

    _write([e for e in out if isinstance(e, GameEvent) and e.kind not in FROM_LOG])
    base.write(_path(), dto.dump(s))
    return out


def _log_line(s: LiveState, line: str | None, at: str) -> tuple[LiveState, list[GameEvent]]:
    global _unread
    if not line:
        return s, []
    if _reread and (m := log.LINE.match(line)) and log._iso(m[1]) <= _written_until:
        return s, []
    got = log.step(s, line, base.config().character)
    if got is None:
        _unread += 1
        return s, []
    s, events = got
    died = sum(e.kind == "death" and e.ts[:10] == at[:10] for e in events)
    if died:
        s = replace(s, deaths_today=s.deaths_today + died)
    _write([e for e in events if e.ts > _written_until and e.ts >= ago(days=event_days())])
    return s, [e for e in events if e.ts >= _quiet_until]


def _write(events: list[GameEvent]) -> None:
    for e in events:
        base.append(base.var("events", e.ts[:10] + ".jsonl"), {"v": 1, "row": e})


def _read(since: str) -> list[GameEvent]:
    out = []
    for path in sorted(glob.glob(base.var("events", "*.jsonl"))):
        if os.path.basename(path)[:10] < since[:10]:
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if "v" not in r:          # 옛 도우미가 같은 폴더에 쓴 줄. 14일이면 지워진다
                    continue
                if r["v"] != 1:
                    raise base.ToolError("bad_input", f"{path}의 판이 {r['v']}이다. 이 코드는 1만 읽는다")
                if r["row"]["ts"] >= since:
                    out.append(GameEvent(**r["row"]))
    return sorted(out, key=lambda e: e.ts)


def _last_written() -> str:
    return max((e.ts for e in _read("") if e.kind in FROM_LOG), default="")


def events(since_min: int, kinds: tuple[str, ...] = ()) -> list[GameEvent]:
    return [e for e in _read(ago(minutes=since_min)) if not kinds or e.kind in kinds]


def clips(since_min: int) -> list[Clip]:
    return [Clip(id=e.data["id"], at=e.ts, text=e.data["text"], by="game") for e in events(since_min, ("clip",))]


def prefilter() -> str:
    return log.PREFILTER


def game_log(pattern: str, context: int = 5, since_min: int | None = None) -> list[str]:
    return pc.search_log(pattern, context, since_min)


def clean_events() -> int:
    old = [p for p in glob.glob(base.var("events", "*.jsonl")) if os.path.basename(p)[:10] < ago(days=event_days())[:10]]
    for p in old:
        os.remove(p)
    return len(old)


def health() -> ToolStatus:
    s = state()
    where = (f"{s.area or s.area_id}({s.area_level})" if s.area_id else "위치 모름") + f" · 레벨 {'모름' if s.level is None else s.level}"
    if not s.connected:
        return ToolStatus("live", False, f"게임 PC와 끊김. 마지막 신호 {s.seen_at or '없음'}: {where}", "poe pc status")
    return ToolStatus("live", True, f"게임 {'켜짐' if s.game_on else '꺼짐'} · {where} · 신호 {s.seen_at[11:19]}", None)
