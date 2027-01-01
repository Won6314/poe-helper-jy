"""verdicts/<날짜>.jsonl. 제작 길이 채워지면 같은 판정을 한 줄 더 적고, 읽을 때 뒤의 것이 이긴다."""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from typing import Iterator

from app import base
from app.base import ToolError, dto
from app.contracts import Verdict

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    KEEP_DAYS = json.load(_f)["keep_days"]


def _days() -> list[str]:
    """새 날부터."""
    folder = base.var("verdicts")
    return sorted((f[:-6] for f in os.listdir(folder) if f.endswith(".jsonl")), reverse=True) if os.path.isdir(folder) else []


def save(v: Verdict) -> None:
    base.append(base.var("verdicts", f"{base.now()[:10]}.jsonl"), v)


def _newest() -> Iterator[Verdict]:
    seen = set()
    for day in _days():
        with open(base.var("verdicts", f"{day}.jsonl"), encoding="utf-8") as f:
            rows = f.read().splitlines()
        for row in reversed(rows):
            try:
                v = dto.load(Verdict, row)
            except ToolError:     # Verdict의 칸이 바뀌기 전에 적은 줄. 14일이면 지워지므로 옮기지 않는다
                continue
            if (v.clip_id, v.by) not in seen:
                seen.add((v.clip_id, v.by))
                yield v


def find(clip_id: str, by: str) -> Verdict | None:
    return next((v for v in _newest() if (v.clip_id, v.by) == (clip_id, by)), None)


def last(n: int) -> list[Verdict]:
    out = []
    for v in _newest():
        if len(out) >= n:
            break
        out.append(v)
    return out


def clean() -> int:
    old = (date.fromisoformat(base.now()[:10]) - timedelta(days=KEEP_DAYS)).isoformat()
    gone = [d for d in _days() if d < old]
    for d in gone:
        os.remove(base.var("verdicts", f"{d}.jsonl"))
    return len(gone)
