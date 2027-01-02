"""부른 대화의 이름과 표준 입력. 대화들의 상태를 읽는 곳은 여기뿐이다."""
from __future__ import annotations
import functools, glob, json, os, re, sys

from . import host
from .errors import ToolError
from .files import ROOT

OWNERS = os.path.join(ROOT, "app", "cli", "owners.json")      # 담당표(app/cli/gate.py). 대화 여럿이 일을 나눌 때만 둔다


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


@functools.cache
def head() -> str | None:
    """대화들의 상태가 적힌 폴더(담당표의 "대화 상태"). 안 적었으면 None이고, 부른 대화는 환경 변수로만 안다"""
    at = _read(OWNERS).get("대화 상태")
    return os.path.expanduser(at) if at else None


def conversation(cid: str) -> dict:
    if not head():
        return {}
    folder = os.path.join(head(), "state", "conversations")
    for name in ("claude", "antigravity", "codex"):
        d = _read(os.path.join(folder, f"{name}-{cid}.json"))
        if d:
            return d
    return {}


def latest() -> dict[int, str]:
    """프로그램 번호 → 가장 늦게 연결된 대화. /clear를 하면 한 프로그램에 대화가 여럿 적힌다"""
    owner: dict[int, tuple[str, str]] = {}
    for path in glob.glob(os.path.join(head(), "state", "conversations", "claude-*.json")) if head() else ():
        c = _read(path)
        if c.get("pid") and c.get("bound_at", "") >= owner.get(c["pid"], ("",))[0]:
            owner[c["pid"]] = (c.get("bound_at", ""), c.get("conversation_id"))
    return {pid: cid for pid, (_, cid) in owner.items()}


def caller() -> str | None:
    """이 명령을 띄운 대화의 번호. 프로세스를 거슬러 올라가 찾고(환경 변수는 명령에서 바꿀 수 있다), 못 찾으면 환경 변수"""
    owner, pid = latest(), os.getppid()
    while pid > 1:
        if pid in owner:
            return owner[pid]
        pid = host.parent(pid) or 0
    return os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID")


@functools.cache
def session() -> str:
    """POE_SESSION이 있으면 그것(데몬은 '게임'으로 두고 띄운다). 없으면 부른 대화의 번호이고 /clear로 바뀌어도 맨 처음 번호를 준다. 모르면 '기본'"""
    name = os.environ.get("POE_SESSION")
    if name:
        return re.sub(r"[^\w가-힣 -]", "_", name)[:60]
    cid, seen = caller(), []
    while cid and cid not in seen:
        seen.append(cid)
        cid = conversation(cid).get("cleared")
    return seen[-1] if seen else "기본"


def stdin() -> str:
    text = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read().removeprefix("\ufeff")      # PowerShell이 앞에 붙이는 표시(BOM)
    if not text.strip():
        raise ToolError("bad_input", "표준 입력이 비었다")
    return text
