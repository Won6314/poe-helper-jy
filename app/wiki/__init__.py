"""이것에 대해 알아 둔 것이 무엇인가. 게임 지식과 정한 까닭을 찾고 적는다. 스펙의 출처가 아니다. 다른 모듈은 부르지 않고, daemon만 창에 올릴 창고 검색식 한 주제를 show로 읽는다."""
from app.wiki.core import add, find, health, move, problems, put_fact, remove, rename, set_text, show, tree
from app.wiki.check import check

__all__ = ['tree', 'show', 'find', 'add', 'set_text', 'put_fact', 'move', 'rename', 'remove', 'problems', 'health', 'check']
