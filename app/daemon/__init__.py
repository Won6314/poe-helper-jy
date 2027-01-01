"""daemon: 게임이 켜진 동안 때가 되면 모듈을 부르고 답을 다음 모듈에 넘긴다. 셈, 저장, 글 만들기는 하지 않는다."""
from .searches import stash_searches
from .service import health, install, restart, start, stop

__all__ = ["run", "start", "stop", "restart", "install", "stash_searches", "health", "check"]


def run() -> None:
    from .core import run as go        # 켤 때만 읽는다: 상태만 볼 때 pc와 live까지 부르지 않게
    go()


def check():
    from .check import check as go
    return go()
