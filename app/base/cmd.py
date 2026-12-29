"""명령의 모양. 모듈마다 commands.py 하나가 COMMANDS: dict[str, Cmd]를 내놓는다. 열쇠는 docs/tools.json의 '명령'과 같다."""
from __future__ import annotations
import argparse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Cmd:
    args: Callable[[argparse.ArgumentParser], None]     # 인자. --help의 글이 여기서 나온다
    run: Callable[[argparse.Namespace], Any]            # 모듈의 함수를 부르고 DTO(또는 DTO 목록, None)를 돌려준다. 찍지 않는다
    text: Callable[[Any], str]                          # 그것을 사람이 읽는 글로
