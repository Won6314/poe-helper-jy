"""cli: 명령 한 줄을 모듈의 함수로 잇고, DTO를 사람이 읽는 글로 바꾼다. 셈하지 않는다. 저장소 맨 위에서 python3 -m app.cli <명령>."""
from .check import check, health
from .main import main

__all__ = ['main', 'health', 'check']
