"""창고 화면 그림 한 장에서 화폐 수를 읽고 지금 시세로 재산을 셈한다."""
import os

# numpy를 읽기 전에 정해야 듣는다. 그림 한 장에 코어를 다 쓰지 않게 한다
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

from .check import check  # noqa: E402
from .core import card, clean, health, read, take, total  # noqa: E402

__all__ = ['read', 'take', 'total', 'card', 'clean', 'health', 'check']
