"""저장된 답이 Diagnosis로 읽히고, 다시 써도 같은지. 바깥에 묻지 않는다."""
from __future__ import annotations

from app.base import dto
from app.contracts import Diagnosis, ToolStatus

from .core import last


def check() -> ToolStatus:
    d = last()
    if d is None:
        return ToolStatus("advisor", False, "저장된 답이 없음", "poe advice run --force")
    same = dto.load(Diagnosis, dto.dump(d)) == d
    return ToolStatus("advisor", same, f"저장된 답 {d.at}: 칸 {len(d.slots)}개" + ("" if same else ", 다시 쓰면 달라짐"), None)


if __name__ == "__main__":
    print(check())
