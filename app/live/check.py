"""저장된 게임 로그(sample-log.txt)를 넣어 사건의 수와 마지막 자리가 옛 도우미가 낸 것과 같은지. 앞 판의 사망 줄도 읽는지. 게임 PC에 묻지 않고 진짜 저장도 건드리지 않는다."""
from __future__ import annotations

import json
import os
import re
from collections import Counter

from app.base import dto
from app.contracts import ToolStatus

from . import core, deathcap, log

SAMPLE = os.path.join(os.path.dirname(__file__), "sample-log.txt")
CHAR = "sample_warrior"
EVENTS = {"area": 31, "death": 5, "level": 5, "node": 12, "points": 2, "system": 14}
LAST = ("HideoutCanal", "운하 은신처", 65, 46, True)


def check() -> ToolStatus:
    s, n = core.EMPTY, Counter()
    with open(SAMPLE, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            got = log.step(s, line, CHAR)
            if got is None or not re.search(log.PREFILTER, line):
                return ToolStatus("live", False, f"견본 로그의 {i}째 줄을 못 읽는다", "app/live/log.py")
            s = got[0]
            n.update(e.kind for e in got[1])
    last = (s.area_id, s.area, s.area_level, s.level, s.town)
    if n != EVENTS or last != LAST:
        return ToolStatus("live", False, f"옛것과 다르다: 사건 {dict(n)}, 마지막 {last}", "app/live/log.py")
    old = deathcap.row(json.dumps({**{k: v for k, v in dto.plain(dto.sample("Death")).items() if k not in ("before", "after", "done")}, "v": 1, "files": ["/x/20261227-145209-1.png"]}))
    if (old.before, old.after, old.done) != ((), ("/x/20261227-145209-1.png",), True):
        return ToolStatus("live", False, f"앞 판(v 1)의 사망 줄을 잘못 읽는다: {old}", "app/live/deathcap.py")
    return ToolStatus("live", True, f"견본 로그 {i}줄에서 사건 {n.total()}개와 마지막 자리가 옛것과 같다", None)


if __name__ == "__main__":
    print(check())
