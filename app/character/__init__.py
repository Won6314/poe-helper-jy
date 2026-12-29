"""내 캐릭터와 바꿔 본 빌드. 캐릭터 파일 하나가 빌드 하나다: 파츠를 바꾸면 새 파일이 생기고, 견주기는 파일끼리 잰다."""
from app.contracts import ToolStatus

from .table import compare, mods, numbers, summary
from .files import clean, code, get, keep, names, open_ as open, quests, refresh, remove, save_tree, sheet, use_setting, worn
from .change import redo, swap
from .scores import weights

__all__ = ['names', 'get', 'refresh', 'swap', 'redo', 'compare', 'numbers', 'mods', 'summary', 'worn', 'weights', 'open', 'quests', 'sheet', 'save_tree', 'use_setting', 'keep', 'remove',
           'clean', 'code', 'health', 'check']


def health() -> ToolStatus:
    if '지금' not in names():
        return ToolStatus('character', False, '지금 캐릭터를 아직 안 받았다', 'poe refresh')
    f = get()
    return ToolStatus('character', True, f"지금 {f.char_class} {f.level}레벨, {f.made_at[5:16].replace('T', ' ')}에 받음 · 파일 {len(names())}개", None)


from .check import check
