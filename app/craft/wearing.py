"""만든 결과를 내가 끼면 지금 낀 것보다 얼마나 나은가. 옵션 점수의 합이 아니라 결과 아이템을 swap으로 끼워 잰다."""
import hashlib, os, re
from dataclasses import replace

from app import character, gamedata
from app.base import ToolError
from app.contracts import FITS, SLOT_KO, Change, Item, PartSource

ME = '지금'


def _middle(o) -> list[str]:
    """그 등급의 가운데 값으로 채운 글. 최소와 최대가 한 수치로 묶인 옵션(#~#)은 둘 다 평균으로 적는다"""
    nums = [(lo + hi) / 2 for _, lo, hi in o.ranges]
    ko = o.ko
    out = []
    for piece in ko.split('#'):
        out.append(piece)
    marks = len(out) - 1
    if marks == 2 * len(nums) and '#~#' in ko:
        nums = [x for x in nums for _ in range(2)]
    said = out[0] + ''.join(f'{round(x) if abs(x) >= 3 else round(x, 2):g}{t}' for x, t in zip(nums, out[1:]))
    return said.replace('\n', ' / ').split(' / ')


def result(item: Item, kept, new) -> Item:
    """item에서 kept 줄만 남기고 새 옵션들(CraftOption)을 붙인 아이템. PoB의 글까지 새로 쓴다"""
    raw = item.raw_en.split('\n')
    at = next(i for i, x in enumerate(raw) if x.startswith('Implicits: '))
    head = raw[:at + 1 + int(raw[at][11:])]
    made = [x for o in new for x in gamedata.read_lines(item.base, _middle(o)).lines]
    made = [replace(x, en=x.en and re.sub(r'^(?=\d[\d.]*%? to )', '+', x.en, flags=re.M)) for x in made]        # 옵션표의 글에는 앞의 +가 없는데 PoB는 있어야 읽는다
    lines = (*(x for x in item.lines if not x.side), *kept, *made)
    if any(x.en is None for x in lines):
        raise ToolError('bad_input', 'PoB의 글로 못 옮긴 줄이 있다')
    return replace(item, lines=lines, raw_en='\n'.join([*head, *(y for x in (*kept, *made) for y in x.en.split('\n'))]))


def _change(slot, item, ref):
    return Change(kind='item', slot=slot, source=PartSource('text', ref), got=item, paid=None, skill=None, gem_from=None, gem_to=None, gem_level=None, gem_quality=None,
                  node=None, node_set=0, node_pick=None, node_off=False, as_is=None)


def measure(items: list[Item | None]) -> list[tuple[str, float] | None]:
    """아이템마다 (끼울지의 판정, 지금 낀 것보다 오른 %). 끼울 수 있는 칸 가운데 나은 쪽. 못 재면 None"""
    names, best, known = {}, {}, {x.raw_en: x for x in items if x}
    try:
        for raw, item in known.items():
            for slot in FITS.get(item.category, ()):
                mark = f'{hashlib.sha256(raw.encode()).hexdigest()[:8]}{os.getpid()}'       # 나란히 도는 다른 풀이의 파일과 섞이지 않게
                try:
                    f = character.swap(ME, [_change(slot, item, mark)], name=f'제작 {mark} {SLOT_KO[slot]}', keep='judge')
                except ToolError:
                    continue
                names[f.name] = raw
        table = character.compare(list(names), base=ME) if names else None
        for c in table.columns if table else ():
            if not c.wear or c.wear_pct is None or set(c.now.unread) - set(table.base.unread):      # PoB가 못 읽은 줄이 있으면 잰 것이 아니다
                continue
            x, old = (c.wear, c.wear_pct), best.get(names[c.character])
            if old is None or (x[0] == 'wear', x[1]) > (old[0] == 'wear', old[1]):
                best[names[c.character]] = x
    finally:
        for name in names:
            character.remove(name)
    return [best.get(x.raw_en) if x else None for x in items]


def made(item: Item, kept, new) -> Item | None:
    """글로 못 만드는 결과는 안 잰다"""
    try:
        return result(item, kept, new)
    except (ToolError, StopIteration, ValueError):
        return None
