"""poe advice. 묻는 것(advice run)은 live를 함께 부르므로 cli에 있다."""
from __future__ import annotations

from app.base.cmd import Cmd
from app.contracts import SLOT_KO, Diagnosis

from .core import last

STATUS_KO = {"good": "목표 수준", "upgrade": "바꾸면 좋아짐", "fix": "꼭 고칠 것"}


def text(d: Diagnosis | None) -> str:
    if d is None:
        return "아직 받은 조언이 없습니다. poe advice run --force"
    out = [f"조언 {d.at or '아직 없음'}"]
    if d.error:
        out.append(f"마지막 물음 실패 {d.tried_at}: {d.error}")
    if d.overall:
        out.append(d.overall)
    if d.priorities:
        out.append("먼저 바꿀 칸: " + " → ".join(SLOT_KO.get(s, s) for s in d.priorities))
    for s, a in d.slots.items():
        goal = f" (목표: {', '.join(a.target)})" if a.target else ""
        out.append(f"- {SLOT_KO.get(s, s)} [{STATUS_KO[a.status]}] {a.gap} → {a.recommend}{goal}")
    return "\n".join(out)


COMMANDS = {"advice": Cmd(args=lambda p: None, run=lambda a: last(), text=text)}
