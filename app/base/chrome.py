"""맥 Chrome의 탭 하나를 빌린다. 맥 Chrome에 닿는 곳은 여기뿐이다.

표지를 단 빈 탭을 백그라운드로 열고, 그 표지를 가진 새 탭이 정확히 하나일 때만 내 것으로 본다. 끝나면 그 탭만 닫는다.
사용자의 탭과 다른 일의 탭은 건드리지 않고, Chrome을 켜거나 끄지 않는다. 쿠키와 로그인 정보는 탭 밖으로 꺼내지 않는다.
"""
from __future__ import annotations
import contextlib, json, os, re, subprocess, sys, uuid
from typing import Any

from .errors import ToolError
from .files import config, log


def _call(tool: str, args: dict[str, Any], timeout_s: float = 60) -> str:
    c = config().chrome
    if not (c.get("mcp_caller") and c.get("mcp_url")):
        raise ToolError("not_set", "맥 Chrome을 부르는 길이 설정에 없다", fix="helper-settings/config.json의 chrome에 mcp_caller와 mcp_url을 적는다")
    argv = [sys.executable, os.path.expanduser(c["mcp_caller"]), "--url", c["mcp_url"], "--tool", tool, "--args", json.dumps(args, ensure_ascii=False)]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise ToolError("outside", f"맥 Chrome이 {timeout_s:g}초 안에 답하지 않았다({tool})") from None
    if p.returncode:
        raise ToolError("outside", f"맥 Chrome이 거절했다({tool}): {(p.stderr or p.stdout).strip()[-300:]}")
    return p.stdout


def _pages() -> dict[int, str]:
    out = {}
    for line in _call("list_pages", {}).splitlines():
        m = re.match(r"^(\d+): (.*?)(?: \[selected\])?\s*$", line)
        if m:
            url = re.search(r"\((\S+)\)$", m[2])
            out[int(m[1])] = url[1] if url else m[2].strip()      # 제목 없는 탭은 "N: 주소"
    return out


class Tab:
    def __init__(self, page: int):
        self.page = page

    def navigate(self, url: str, timeout_s: float = 60) -> None:
        _call("navigate_page", {"pageId": self.page, "type": "url", "url": url}, timeout_s)

    def script(self, fn: str, timeout_s: float = 60) -> Any:
        """탭 안에서 JS 함수 하나("async () => {…}")를 돌리고 돌려준 값을 준다"""
        out = _call("evaluate_script", {"pageId": self.page, "function": fn}, timeout_s)
        m = re.search(r"```json\s*(.*?)```", out, re.S)
        return json.loads(m[1]) if m else out

    def network(self) -> str:
        """탭이 부른 주소의 목록"""
        return _call("list_network_requests", {"pageId": self.page})


@contextlib.contextmanager
def tab(tag: str):
    mark = f"about:blank#capture-{tag}-{uuid.uuid4().hex[:12]}"
    before = _pages()
    _call("new_page", {"url": mark, "background": True})
    mine = [n for n, url in _pages().items() if url == mark and n not in before]
    if len(mine) != 1:
        raise ToolError("outside", f"연 탭이 내 것인지 확인하지 못했다(표지 {mark}, 찾은 탭 {mine})")
    log("base", "tab_open", tag=tag, page=mine[0])
    try:
        yield Tab(mine[0])
    finally:
        try:
            _call("close_page", {"pageId": mine[0]})
        except ToolError as e:
            log("base", "tab_close_fail", tag=tag, page=mine[0], error=e.say)
