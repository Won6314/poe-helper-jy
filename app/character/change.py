"""파츠를 바꿔 새 캐릭터 파일을 만든다. 장비, 젬, 노드, 바르기가 모두 이 길 하나다."""
import dataclasses, hashlib, re
from typing import Literal

from app import engine, gamedata, setting
from app.base import ToolError
from app.contracts import FITS, SLOT_KO, Change, CharacterFile, Item, PartSource

from . import files, pobfile
from .files import _engine

# 방패 손에 드는 무기. 되는 종류와 거인의 피 조건은 PoB의 IsItemValidForSlot과 같다
TWO_HAND = ('weapon.twomace', 'weapon.twoaxe', 'weapon.twosword')      # 거인의 피를 찍으면 한 손에 드는 것
WEAPONS = (*TWO_HAND, 'weapon.onemace', 'weapon.oneaxe', 'weapon.onesword', 'weapon.claw', 'weapon.dagger', 'weapon.flail')     # 쌍수가 되는 것. 창, 마법봉, 셉터는 안 된다
HANDS = (('weapon1', 'weapon2', 1), ('weapon1_swap', 'weapon2_swap', 2))      # (주 손, 방패 손, 무기 세트)

CLIP = re.compile(r'^\s*(아이템 종류|Item Class)\s*:', re.M)


def slot_ko(slot):
    return SLOT_KO.get(slot) or '주얼 ' + slot[6:]


def fits(item: Item):
    """이 아이템을 끼울 수 있는 칸. 못 끼우는 종류면 ()"""
    return FITS.get(item.category) or ()


def can(item, slot):
    ok = fits(item)
    if item.category in WEAPONS:      # 방패 손에 드는 조건은 _check_hands가 두 손을 함께 본다
        return slot == 'shield' or any(slot in h[:2] for h in HANDS)
    return slot in ok or slot.startswith('jewel:') and item.category == 'jewel' or 'shield' in ok and slot in ('weapon2', 'weapon2_swap')


def fetch(source: PartSource, slot=None):
    """파츠를 가져온다 -> (Item | None, 올린 값 | None)"""
    if source.kind == 'listing':
        from app import market
        found = market.listing(source.ref)
        return found.item, found.price
    if source.kind == 'text':
        if CLIP.search(source.ref):
            return gamedata.read_clip(source.ref), None
        what, sep, rest = source.ref.partition(':')
        lines = [x.strip() for x in re.split(r'[;\n]', rest) if x.strip()]
        if not sep or not lines:
            raise ToolError('bad_input', "직접 적는 글은 '베이스: 옵션; 옵션'이다. 게임에서 복사한 글은 통째로 준다")
        return gamedata.read_lines(what.strip(), lines), None
    if source.kind == 'unique':
        return gamedata.unique(source.ref), None
    if source.kind == 'character':
        if not slot:
            raise ToolError('bad_input', '다른 캐릭터의 것을 가져올 때는 칸을 적는다')
        item = files.worn(source.ref, slot)
        if not item:
            raise ToolError('bad_input', f"'{source.ref}'의 {slot_ko(slot)} 칸이 비어 있다. 비우려면 '비움'으로 적는다")
        return item, None
    return None, None


def _fill(c: Change):
    """가져온 것을 Change에 채운다. 이미 채워져 있으면(redo) 다시 가져오지 않는다"""
    if c.kind != 'item':
        return c
    if not c.source:
        raise ToolError('bad_input', '무엇으로 바꿀지가 없다')
    if c.source.kind == 'empty':
        if not c.slot:
            raise ToolError('bad_input', '어느 칸을 비울지 적는다')
        return c
    if not c.got:
        got, paid = fetch(c.source, c.slot)
        c = dataclasses.replace(c, got=got, paid=paid)
    if not c.slot:
        ok = fits(c.got)
        if len(ok) != 1:
            raise ToolError('bad_input', f"{c.got.name or c.got.base or c.source.ref}: " + (f"끼울 칸을 정한다({', '.join(map(slot_ko, ok))})" if ok else '끼울 수 있는 물건이 아니다'))
        c = dataclasses.replace(c, slot=ok[0])
    pobfile.pob_slots(c.slot)
    if c.source.kind != 'character' and not can(c.got, c.slot):
        raise ToolError('bad_input', f"{c.got.name or c.got.base or c.source.ref}: {slot_ko(c.slot)} 칸에 못 끼운다" + (f". 끼울 수 있는 칸: {', '.join(map(slot_ko, fits(c.got)))}" if fits(c.got) else ''))
    return c


def _check_hands(base, changes):
    """바꾼 뒤의 두 손을 본다. 양손 무기가 든 쌍수는 거인의 피를 찍어야 한다"""
    new = {p: c.got for c in changes if c.kind == 'item' for p in pobfile.pob_slots(c.slot)}
    worn, (nodes, _) = pobfile.gear(base.xml), pobfile.nodes(base.xml)
    for c in changes:
        if c.kind == 'node':
            nodes.pop(c.node, None) if c.node_off else nodes.setdefault(c.node, c.node_set)
    blood = nodes.get(gamedata.node("Giant's Blood").id)

    def held(slot):
        p, = pobfile.pob_slots(slot)
        return new[p] if p in new else gamedata.read_pob(worn[p]) if p in worn else None
    for main, off, which in HANDS:
        if blood in (0, which) or not {*pobfile.pob_slots(main), *pobfile.pob_slots(off)} & set(new):
            continue
        a, b = held(main), held(off)
        two = next((x for x in (b, a) if x and x.category in TWO_HAND), None)
        if b and b.category in WEAPONS and two:
            raise ToolError('bad_input', f"{slot_ko(off)} 칸에 {b.name or b.base}: 못 끼운다. 양손 무기({two.name or two.base})를 한 손에 들려면 거인의 피가 있어야 하는데 '{base.name}'은 무기 세트 {which}에 안 찍었다")


def _other_kind(item, slots, base):
    """방패가 있던 손에 무기를 들거나 그 반대인가. 그때는 룬을 옮길 수 없다"""
    if not slots[0].startswith('Weapon'):
        return False
    gear, weapon = pobfile.gear(base.xml), lambda it: (it.category or '').startswith('weapon.')
    return any(weapon(gamedata.read_pob(gear[s])) != weapon(item) for s in slots if s in gear)


def _asking(changes):
    """매물마다 값과 그 값을 언제 봤는지. 거래소에 묻지 않는다"""
    out = []
    for c in changes:
        if c.kind != 'item' or c.source.kind != 'listing':
            continue
        from app import market
        try:
            x = market.listing(c.source.ref)
        except ToolError:                       # 다시 하기: 12-30 전에 지워진 검색 번호일 수 있다
            x = None
        paid = f'{c.paid.amount:g} {c.paid.currency}'.replace(' divine', ' div').replace(' exalted', ' ex') if c.paid else '값 없음'
        same = x and (x.price and (x.price.amount, x.price.currency)) == (c.paid and (c.paid.amount, c.paid.currency))
        when = f"{x.seen_at[5:16].replace('T', ' ')} 호가" if same else '언제 본 호가인지 모름'
        out.append(f"{slot_ko(c.slot)}: {c.source.ref} {paid} ({when})" + (' · 팔렸거나 내린 매물' if x and x.alive is False else ''))
    return out


def lost_lines(item: Item):
    """값에 안 들어가는 줄. 영어로 못 옮겼거나 못 읽은 것"""
    return [x.text for x in item.lines if x.en is None and not x.hidden] + list(item.unknown)


def _to_engine(c: Change, base, fit, notes):
    if c.kind == 'gem':
        return [_engine('gem', slots=pobfile.pob_slots(c.slot) if c.slot else (), skill=gem_en(c.skill), gem_from=gem_en(c.gem_from), gem_to=gem_en(c.gem_to), gem_level=c.gem_level, gem_quality=c.gem_quality)]
    if c.kind == 'node':
        return [_engine('node', node=c.node, node_set=c.node_set, node_pick=c.node_pick, node_off=c.node_off)]
    if c.kind == 'anoint':
        return [_engine('anoint', node=c.node)]
    slots = pobfile.pob_slots(c.slot)
    if not c.got:
        notes += _emptied(c.slot, base)
        return [_engine('empty', slots=slots)]
    it = c.got
    if not it.raw_en:
        raise ToolError('bad_input', f'{it.name or it.base}: PoB에 넣을 글을 못 만들었다')
    if it.category == 'jewel':
        if it.base_en == 'Timeless Jewel':
            notes.append(f'{slot_ko(c.slot)}: 무궁한 주얼이 바꾸는 반경 안의 큰 노드를 PoB가 아직 못 바꾼다. 잰 값은 실제와 다르다')
        return [_engine('item', slots=slots, raw=it.raw_en, corrupted=it.corrupted)]
    holes = None
    if fit and not c.as_is and _other_kind(it, slots, base):
        notes.append(f'{slot_ko(c.slot)}: 끼고 있던 것이 다른 종류라 룬과 품질을 안 옮김(아이템 그대로)')
    elif fit and not c.as_is and (it.category or '').startswith(('armour.', 'weapon.')):
        holes = it.sockets
        if holes is None:
            now = pobfile.gear(base.xml).get(slots[0])
            holes = (gamedata.read_pob(now).sockets if now else 0) or 0
            notes.append(f'{slot_ko(c.slot)}: 홈 수 모름, 지금과 같게 {holes}칸')
    return [_engine('item', slots=slots, raw=it.raw_en, carry=True, fit_sockets=holes, fit_runes=it.runes, corrupted=it.corrupted)]


def gem_en(name):
    if not name or name.isascii():
        return name
    row = gamedata.name(name)
    if not row:
        raise ToolError('not_found', f"'{name}'의 영어 이름을 모른다. 젬 이름을 영어로 적는다")
    return row.en


# ---- 이름 ----

def _short(c: Change):
    if c.kind == 'item':
        s, src = slot_ko(c.slot), c.source
        if src.kind == 'text':      # 글이 다르면 파일도 다르게: 글의 해시를 붙인다
            return f"{s} {c.got.name or c.got.base or '글'} {hashlib.sha1(src.ref.encode()).hexdigest()[:4]}"
        return f"{s} {'비움' if src.kind == 'empty' else src.ref}"
    if c.kind == 'gem':
        how = f'{c.gem_from}>{c.gem_to}' if c.gem_from and c.gem_to and c.gem_from != c.gem_to else f'+{c.gem_to}' if c.gem_to and not c.gem_from else f'-{c.gem_from}' if not c.gem_to else c.gem_to
        return f"젬 {c.skill}{'@' + slot_ko(c.slot) if c.slot else ''} {how}" + (f' {c.gem_level}레벨' if c.gem_level else '') + (f' {c.gem_quality}%' if c.gem_quality is not None else '')
    if c.kind == 'anoint':
        return f'바르기 {gamedata.node(c.node).ko}'
    return f"노드{c.node_set or ''} {'-' if c.node_off else ''}{c.node}"


def _name(base, changes):
    n = re.sub(r"[^\w가-힣 .,:%@>'()+\-]", '', '+'.join([base, *map(_short, changes)]))
    if len(n) <= 60:
        return n
    return f"{n[:52].rstrip('+ ')} {hashlib.sha1(n.encode()).hexdigest()[:6]}"


# ---- 옮긴 것을 한국어로 ----

CARRIED = {'anoint': '바르기 {} 옮김', 'rune': '룬 {} 옮김', 'quality': '품질 {}%로 맞춤', 'sockets': '홈 {}칸으로 맞춤', 'jewel': '장갑의 주얼 칸과 주얼 {} 옮김',
           'lost_anoint': '잃는 것: 바르기 {}(타락한 목걸이에 바를 수 있는지 몰라 안 바른 값)', 'lost_jewel': '잃는 것: 장갑주얼 {}(타락한 장갑이라 주얼 칸을 못 만듦)', 'lost_rune': '못 옮긴 룬 {}', 'lost_line': '값에 안 들어간 줄: 어느 룬인지 모름: {}'}


def _jewel_ko(base):
    """장갑에 끼고 있던 주얼의 한국어 이름"""
    raw = pobfile.gear(base.xml).get('Gloves Jewel Socket 1')
    if not raw:
        return ''
    it = gamedata.read_pob(raw)
    return it.name or it.base or raw.split('\n')[1]


def _emptied(slot, base):
    """칸을 비워 함께 잃는 것"""
    if slot == 'gloves' and (name := _jewel_ko(base)):
        return [f'잃는 것: 장갑주얼 {name}(장갑을 비움)']
    oil = re.search(r'^(?:\{[^}]*\})*Allocates (.+)$', pobfile.gear(base.xml).get('Amulet', ''), re.M) if slot == 'amulet' else None
    return [f"잃는 것: 바르기 {_ko('anoint', oil[1])}(목걸이를 비움)"] if oil else []


def _ko(what, en):
    if what in ('anoint', 'lost_anoint'):
        try:
            return gamedata.node(en).ko
        except ToolError:
            return en
    if 'rune' in what:
        row = gamedata.name(en)
        return row.ko if row else en
    return en.replace('>', ' → ')


def _carried(rows, base):
    """잃는 것을 앞에 둔다. 방패처럼 두 칸이면 같은 말이 두 번 와서 하나로 줄인다"""
    ko = lambda w, en: (_jewel_ko(base) or en) if w in ('jewel', 'lost_jewel') else _ko(w, en)
    said = [CARRIED[w].format(ko(w, en)) if w in CARRIED else f'{w} {en}' for w, en in sorted(rows, key=lambda r: not r[0].startswith('lost'))]
    return list(dict.fromkeys(said))


def swap(base: str, changes: list[Change], name: str | None = None, keep: Literal['compare', 'judge'] = 'compare', anyway: bool = False) -> CharacterFile:
    if not changes:
        raise ToolError('bad_input', '바꿀 것이 없다')
    b = files.get(base)
    done = [_fill(c) for c in changes]
    used = [p for c in done if c.kind == 'item' for p in pobfile.pob_slots(c.slot)]
    if len(set(used)) < len(used):
        raise ToolError('bad_input', '같은 칸을 두 번 바꿀 수 없다. 따로 견주려면 /로 나눈다')
    _check_hands(b, done)
    notes, lost = _asking(done), [(slot_ko(c.slot), x) for c in done if c.got for x in lost_lines(c.got)]
    if lost and not anyway:
        raise ToolError('bad_input', 'PoB가 읽는 영어로 못 옮긴 줄이 있어 파일을 만들지 않았다: ' + ' / '.join(f'{s}: {x}' for s, x in lost), fix='빠져도 되면 같은 명령에 --anyway')
    notes += [f'값에 안 들어간 줄: {s}: {x}' for s, x in lost]
    notes += [f'{slot_ko(c.slot)}: 아직 안 드러난 훼손 옵션이 있다' for c in done if c.got and any(x.hidden for x in c.got.lines)]
    fit = setting.get(b.setting).score.carry == 'fit'
    todo = [e for c in done for e in _to_engine(c, b, fit, notes)]
    title = files.free_name(name or _name(b.name, done))
    if title == b.name:
        raise ToolError('bad_input', '바탕과 다른 이름을 준다')
    return _write(title, b, done, todo, notes, 'named' if name and keep == 'compare' else keep)


def _write(title, b, done, todo, notes, keep):
    late = [e for e in todo if e.kind == 'gem' and e.slots]      # 칸을 적은 젬은 그 무기를 끼운 뒤에야 스킬이 생긴다
    got = engine.edit(b, [e for e in todo if e not in late] or late)
    if 0 < len(late) < len(todo):
        end = engine.edit(dataclasses.replace(b, xml=got.xml), late)
        got = dataclasses.replace(end, carried=got.carried + end.carried, buy=got.buy + end.buy, points=got.points + end.points)
    buy = {}
    for en, n in got.buy:
        row = gamedata.name(en)
        key = row.id if row else en
        buy[key] = buy.get(key, 0) + n
    points = [f"패시브 포인트 {got.points:+d}"] if got.points else []
    files.used(b.name)
    return files.write(files.new_file(title, 'swap', got.xml, parent=b, changes=done, carried=[*notes, *_carried(got.carried, b),*points], buy=buy.items(), keep=keep, use=b.setting))


def redo(name: str, on: str | None = None) -> CharacterFile:
    """같은 변경을 새 바탕에 다시 한다. 가져온 아이템은 파일에 있어 거래소에 묻지 않는다"""
    f = files.get(name)
    if not f.changes:
        raise ToolError('bad_input', f"'{name}'에는 다시 할 변경이 없다(받았거나 트리로 만든 파일)")
    on = on or f.parent
    if on == name:
        raise ToolError('bad_input', '자기 자신을 바탕으로 할 수 없다')
    if not files.exists(on):
        raise ToolError('bad_input', f"바탕이던 '{on}'이 지워졌다", fix=f'poe redo "{name}" --on 지금')
    b, notes = files.get(on), _asking(f.changes)
    notes += [f'값에 안 들어간 줄: {slot_ko(c.slot)}: {x}' for c in f.changes if c.got for x in lost_lines(c.got)]
    _check_hands(b, f.changes)
    todo = [e for c in f.changes for e in _to_engine(c, b, setting.get(b.setting).score.carry == 'fit', notes)]
    return _write(name, b, f.changes, todo, notes, f.keep)
