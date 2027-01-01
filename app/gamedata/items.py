"""아이템 읽기. 게임의 복사 글, 거래소의 매물, 사람이 적은 옵션, PoB의 글이 모두 같은 Item이 된다.

읽는 쪽은 자리 하나(접두 하나, 접미 하나)를 Part로 모으고, 어느 옵션 행인지와 등급은 pool이, PoB에 넣는 글은 _raw가 만든다.
"""
import collections, functools, itertools, math, re
from dataclasses import dataclass, field, replace
from typing import Any

from app.base import ToolError
from app.contracts import Item, ItemLine, ModText

from . import naming, pool, option, store

RARITY = {'희귀': 'Rare', '고유': 'Unique', '마법': 'Magic', '일반': 'Normal', '화폐': 'Currency', '젬': 'Gem', **{x: x for x in ('Rare', 'Unique', 'Magic', 'Normal', 'Currency', 'Gem')}}
GEAR = ('Rare', 'Unique', 'Magic', 'Normal')
HIDDEN = re.compile(r'훼손된 (접두어|접미어)|Desecrated (Prefix|Suffix)')
# 옵션 머리말 '{ 분열된 접미어 속성 부여 … }'과 줄 끝의 '(rune)' -> 종류. 위에서부터 첫 일치
WORDS = (('고정', 'implicit'), ('implicit', 'implicit'), ('분열', 'fractured'), ('fractured', 'fractured'), ('훼손', 'desecrated'), ('desecrated', 'desecrated'), ('제작', 'crafted'), ('crafted', 'crafted'),
         ('룬', 'rune'), ('증강', 'rune'), ('rune', 'rune'), ('augment', 'rune'), ('인챈트', 'enchant'), ('향상', 'enchant'), ('enchant', 'enchant'))
CLASS = {'유물': 'sanctum.relic', 'Relics': 'sanctum.relic', '경로석': 'map.waystone', 'Waystones': 'map.waystone', '서판': 'map.tablet', 'Tablet': 'map.tablet', '호신부': 'charm', 'Charms': 'charm',
         '생명력 플라스크': 'flask.life', 'Life Flasks': 'flask.life', '마나 플라스크': 'flask.mana', 'Mana Flasks': 'flask.mana'}
NOTE = re.compile(r'(분열된 아이템|Fractured Item|미확인|Unidentified|타락|Corrupted|성화됨|성화|Sanctified|복제|복제됨|Mirrored)(\s*\([^()]*\))?')
TOP = ('implicit', 'rune', 'enchant')           # 접두·접미가 아닌 줄
# 화면의 총 방어 수치 -> props의 열쇠
DEFENCE = {'방어도': '방어도', 'Armour': '방어도', '회피': '회피', '회피 등급': '회피', 'Evasion Rating': '회피', 'Evasion': '회피', '에너지 보호막': '에너지 보호막', 'Energy Shield': '에너지 보호막'}
_NOTHING = Item(rarity='Other', name=None, base=None, base_en=None, category=None, ilvl=None, need_level=None, quality=None, sockets=None, runes=(), corrupted=False, sanctified=False,
                identified=True, lines=(), skills={}, count=1, props={}, unknown=(), raw_en=None)


@dataclass
class Part:
    """자리 하나. rows = [(Hit | None, 줄의 글, 값)]. 한 줄에 두 옵션이 더해져 보이면 값만 나눠 두 자리에 든다"""
    kind: str
    side: str | None = None
    tier: int | None = None
    level: int | None = None
    rows: list = field(default_factory=list)
    hidden: bool = False
    mod_id: str | None = None


# ---------- 자리 -> ItemLine

def _share(hit, value):
    """더해진 줄에서 이 옵션의 몫만 적은 Hit"""
    if hit is None or value is None or not hit.value or abs(value - hit.value) < 0.01:
        return hit
    k = value / hit.value
    whole = all('.' not in t for t in hit.tokens)
    return replace(hit, tokens=tuple(('+' if t[0] == '+' else '') + ('%d' % round(float(t) * k) if whole else '%g' % round(float(t) * k, 2)) for t in hit.tokens))


def _line(p, sets, ilvl, affix):
    """affix = 접두·접미가 있는 아이템인가(레어, 마법, 일반)"""
    values = [(h.stat, v) for h, _, v in p.rows if h]
    mid, side, tier = p.mod_id, p.side, p.tier
    if affix and p.kind not in TOP and values:
        mid = mid or pool.find(values, side, p.kind, sets, tier, p.level, ilvl)
        if mid:
            side, tier = side or pool.row(mid)[0], tier or pool.tier(mid, sets)
    ko, en = [], []
    for h, text, v in p.rows:
        h = _share(h, v)
        ko.append(text if h is None or re.search('[가-힣]', text) and v == h.value else option.write(h, 0) or text)
        en.append(text if not re.search('[가-힣]', text) and (h is None or v == h.value) else h and option.write(h, 1))
    return ItemLine(text='\n'.join(ko), en=None if None in en or not en else '\n'.join(en), stats=() if p.hidden else tuple(values), kind=p.kind, side=side, tier=tier, mod_id=mid, hidden=p.hidden)


def _raw(item, lines):
    """PoB에 넣는 글. lines = [(종류, 영어 글)]"""
    if not item.base_en or item.rarity not in GEAR or not item.category:
        return None
    en = naming.name(item.name) if item.rarity == 'Unique' and item.name else None
    top = [f'Grants Skill: Level {n} {s}' for s, n in item.skills.items()] + [_tag(k) + x for k, t in lines if k in TOP for x in t.split('\n')]
    out = ['Rarity: ' + item.rarity.upper(), en.en if en else 'Item', item.base_en, f'Item Level: {item.ilvl or 1}'] + ([f'Quality: {item.quality}'] if item.quality else [])
    if item.sockets:
        out += ['Sockets: ' + ' '.join('S' * item.sockets)] + ['Rune: ' + (item.runes[i] if i < len(item.runes) else 'None') for i in range(item.sockets)]
    out += [f'Implicits: {len(top)}', *top] + [_tag(k) + x for k, t in lines if k not in TOP for x in t.split('\n')]
    return '\n'.join(out + ['Sanctified'] * item.sanctified + ['Corrupted'] * item.corrupted)


def _tag(kind):
    return {'rune': '{enchant}{rune}', 'implicit': '', 'explicit': ''}.get(kind, '{%s}' % kind)


def _finish(item, parts, whole, exact=True):
    """whole = [(종류, Hit | None, 줄의 글)]: 줄마다 한 번씩. PoB의 글은 더해진 줄을 나누지 않은 이것으로 쓴다"""
    sets = pool.tag_sets(item.base_en, item.category)
    lines = [_line(p, sets, item.ilvl, item.rarity in ('Rare', 'Magic', 'Normal')) for p in parts]
    en = [(k, (h and option.write(h, 1)) if re.search('[가-힣]', t) else t) for k, h, t in whole]
    return replace(item, lines=tuple(lines), raw_en=_raw(item, [(k, t) for k, t in en if t]))


def _base(item, text, category=None):
    b = naming.base(text)
    if not b:
        return replace(item, category=category)
    en = b['en']
    if text and text.isascii():
        m = re.search(r'\b(Runeforged|Runemastered) ', text)
        en = m[0].strip() + ' ' + en if m and not en.startswith('Rune') else en
    return replace(item, base=b['ko'], base_en=en, category=b['category'] or category)


# ---------- 게임의 복사 글

def _after(line, *heads):
    return next((line[len(h):].strip() for h in heads if line.startswith(h)), None)


def _int(s):
    m = re.search(r'\d+', (s or '').replace(',', ''))
    return int(m[0]) if m else None


def _word(text):
    low = text.lower()
    return next((k for w, k in WORDS if w in low), None)


def _hit(line, category, kind):
    """줄 하나를 옵션으로. 고정·룬·인챈트는 그 종류의 문구부터 찾고, 나머지는 explicit부터"""
    first = ('sanctum',) if category == 'sanctum.relic' else (kind,) if kind in TOP else ()
    h = option.match(line, category, first + tuple(k for k in option.KINDS if k not in first))
    return option.as_kind(h, kind) if h and kind else h


def read_clip(text: str) -> Item:
    secs = [[x.strip() for x in s.splitlines() if x.strip()] for s in re.split(r'\r?\n?-{8,}\r?\n?', text.strip())]
    head = secs[0] if secs else []
    cls = next((v for x in head for v in [_after(x, '아이템 종류: ', 'Item Class: ')] if v), None)
    rarity = next((v for x in head for v in [_after(x, '아이템 희귀도: ', 'Rarity: ')] if v), None)
    title = [x for x in head if ': ' not in x or not re.match(r'아이템 (종류|희귀도): |Item Class: |Rarity: ', x)]
    if not rarity or not title:
        raise ToolError('bad_input', '게임에서 복사한 아이템 글이 아니다(희귀도와 이름이 있어야 한다)')
    item = replace(_NOTHING, rarity=RARITY.get(rarity, 'Other'))
    if item.rarity not in GEAR:
        n = re.search(r'(?:중첩 개수|Stack Size): *([\d,]+)', text)
        lv = re.search(r'^(?:레벨|Level): *(\d+)', text, re.M) if item.rarity == 'Gem' else None
        return replace(item, name=title[-1], count=_int(n[1]) if n else 1, props={'젬 레벨': float(lv[1])} if lv else {}, corrupted=bool(re.search(r'^(타락|Corrupted)\s*$', text, re.M)), quality=_int((re.search(r'^(?:퀄리티|품질|Quality): *(.*)$', text, re.M) or ['', ''])[1]))
    item = _base(item, title[-1], CLASS.get(cls))
    named = item.rarity in ('Rare', 'Unique') and len(title) >= 2
    if not item.base and item.rarity in ('Magic', 'Normal'):
        item = replace(item, base=naming.trade_type(title[-1]))
    if not item.base and item.rarity != 'Magic':
        item = replace(item, base=title[-1])
    item = replace(item, name=title[0] if named else None if item.base else title[-1], quality=0, sockets=0, skills=_skills(text), identified=not re.search(r'^(미확인|Unidentified)\b', text, re.M),
                   corrupted=bool(re.search(r'^(타락|Corrupted)\s*$', text, re.M)), sanctified=bool(re.search(r'^(성화됨|성화|Sanctified)\s*$', text, re.M)))
    headed, parts, whole, unknown, props = '\n{' in text, [], [], [], {}
    seen_level = False
    for si, sec in enumerate(secs[1:], 1):
        part, i, got, level_here = None, 0, [], False
        while i < len(sec):
            raw = sec[i]; i += 1
            if raw.startswith('{'):
                h = raw.strip('{} ').split('—')[0]
                t = re.search(r'(?:등급|Tier)\s*:?\s*(\d+)', raw)
                kind = _word(re.sub('".*?"', '', h)) or 'explicit'
                part = Part(kind, 'P' if '접두' in h or 'Prefix' in h else 'S' if '접미' in h or 'Suffix' in h else None, int(t[1]) if t else None)
                parts.append(part)
                continue
            if raw.startswith('(') or NOTE.fullmatch(raw):
                continue
            v = _after(raw, '아이템 레벨: ', 'Item Level: ')
            if v is not None:
                item, level_here = replace(item, ilvl=_int(v)), True
                continue
            spec = _spec(raw)
            if spec and not part:
                if spec[0] == 'props':
                    props.update(spec[1])
                elif spec[0]:
                    item = replace(item, **spec[1])
                    props.update(_sorted_quality(*raw.partition(':')[::2]))
                continue
            line = option.plain(raw)
            m = re.match(r'^(.*?)\s*\(([^()]*)\)$', line)
            tail = _word(m[2]) if m else None
            kind = part.kind if part else tail
            hit = _hit(m[1] if tail else line, item.category, kind)
            if not hit and i < len(sec) and not sec[i].startswith('{'):          # 두 줄이 한 옵션
                hit = _hit(line + '\n' + option.plain(sec[i]), item.category, kind)
                if hit:
                    line += '\n' + option.plain(sec[i]); i += 1
            if not hit and HIDDEN.search(line) and part and not part.rows:
                part.kind, part.hidden, part.rows = 'desecrated', True, [(None, line, None)]
                continue
            if not hit and HIDDEN.search(line):
                got.append((Part('desecrated', 'P' if HIDDEN.search(line)[0].endswith(('접두어', 'Prefix')) else 'S', hidden=True), None, line))
                continue
            if tail:
                line = m[1]
            if part:
                if hit or not part.hidden:
                    part.rows.append((hit, line, hit.value if hit else None))
                    whole.append((part.kind, hit, line))
                    if not hit:
                        unknown.append(line)
            elif hit:
                got.append((Part(kind or 'explicit', rows=[(hit, line, hit.value)]), hit, line))
            elif seen_level and not headed and item.identified and ': ' not in line and line[-1] not in '."”':
                unknown.append(line)
        seen_level = seen_level or level_here
        for p, h, t in got:
            if p.hidden:
                holder = next((x for x in parts if x.kind == 'desecrated' and not x.rows and not x.hidden), None)
                if holder:                                                     # 머리말이 있는 것은 그 자리에
                    holder.hidden, holder.rows = True, [(None, t, None)]
                    continue
                p.rows = [(None, t, None)]
            elif headed and p.kind == 'explicit':
                continue                                                       # 머리말이 있는 글에서 머리말 밖의 줄은 설명이다
            p.sec = si
            parts.append(p)
            if not p.hidden:
                whole.append((p.kind, h, t))
    parts = [p for p in parts if p.rows or p.side]
    if not headed:
        parts, whole = _plain_implicits(item, parts, whole)
        if item.rarity == 'Unique' and unknown and secs[-1]:                    # 고유의 이야기 글은 옵션이 아니다
            story = {option.plain(x) for s in secs[1:] if not any(_known_line(x, item.category) for x in s) for x in s}
            unknown = [u for u in unknown if u not in story]
    item = replace(item, props=props, unknown=tuple(unknown), quality=item.quality or 0)
    return _finish(item, parts, whole)


def _known_line(raw, category):
    line = option.plain(raw)
    return option.match(line, category) or option.match(re.sub(r'\s*\([^()]*\)$', '', line), category)


# 기폭제가 키우는 이름표. 차례와 영어 말은 PoB Classes/Item.lua의 catalystList와 catalystDescriptorList, 한국어 말은 https://poe2db.tw/kr/Catalysts
CATALYSTS = (("Flesh", "life", "Life", "생명력"), ("Neural", "mana", "Mana", "마나"), ("Carapace", "defences", "Defence", "방어"), ("Uul-Netol's", "physical", "Physical", "물리"), ("Xoph's", "fire", "Fire", "화염"),
             ("Tul's", "cold", "Cold", "냉기"), ("Esh's", "lightning", "Lightning", "번개"), ("Chayula's", "chaos", "Chaos", "카오스"), ("Reaver", "attack", "Attack", "공격"), ("Sibilant", "caster", "Caster", "시전"),
             ("Skittering", "speed", "Speed", "속도"), ("Adaptive", "attribute", "Attribute", "능력치"), ("Necrotic", "minion", "Minion", "소환수"))


def catalyst_tag(word):
    """기폭제의 이름이나 품질 줄의 속성 말 -> 그것이 키우는 이름표. 모르면 None. 방어도, 회피, 에너지 보호막은 defences 하나다"""
    w = re.sub(r"^refined-|-catalyst$|'", "", word.lower())
    return next((tag for name, tag, en, ko in CATALYSTS if w in (name.lower().replace("'", ""), en.lower()) or w == ko or tag == "defences" and re.match("방어|defen[cs]e", w)), None)


def _sorted_quality(name, value):
    """"퀄리티 (화염 속성 부여)", "+20%" -> {"품질:fire": 20.0}. 종류가 없는 품질이면 {}"""
    m = re.match(r"(?:퀄리티|품질|Quality)\s*\((.+?) (?:속성 부여|Modifiers)\)", name)
    tag, n = m and catalyst_tag(m[1]), _int(str(value))
    return {f"품질:{tag}": float(n)} if tag and n else {}


def _spec(raw):
    """옵션이 아닌 줄(품질, 홈, 요구 레벨, 지역 레벨) -> (어디, 값) | None. 우리가 안 쓰는 줄은 (None, None)"""
    v = re.match(r'(?:퀄리티|품질|Quality)[^:]*: *(.*)', raw)
    if v is not None:
        return 'item', {'quality': _int(v[1]) or 0}
    v = _after(raw, '홈: ', 'Sockets: ')
    if v is not None:
        return 'item', {'sockets': len(v.split())}
    m = re.match(r'(?:요구\s*사항|Requires|Requirements): *(?:레벨|Level):? *(\d+)|(?:레벨|Level): *(\d+)$', raw)
    if m:
        return 'item', {'need_level': int(m[1] or m[2])}
    m = re.match(r'(지역 레벨|몬스터 레벨|Area Level|Monster Level): *(\d+)', raw)
    if m:
        return 'props', {'지역 레벨' if m[1] in ('지역 레벨', 'Area Level') else '몬스터 레벨': float(m[2])}
    m = re.match(r'([^:]+): *(\d[\d,]*)', raw)
    if m and m[1] in DEFENCE:
        return 'props', {DEFENCE[m[1]]: float(_int(m[2]))}
    if re.match(r'(스킬 부여|주는 스킬|Grants Skill): ', raw) or re.match(r'[^:]{1,30}: *[+\d].*|요구\s*사항|Requirements', raw):
        return None, None
    return None


def _plain_implicits(item, parts, whole):
    """머리말 없는 복사 글: 고정 옵션은 첫 옵션 구역에 따로 묶인다. 옵션 구역이 하나뿐이면 고정이 없는 것이고, 일반 아이템의 옵션은 모두 고정이다"""
    free = [p for p in parts if p.kind == 'explicit']
    secs = sorted({p.sec for p in free})
    pick = free if item.rarity == 'Normal' else [p for p in free if p.sec == secs[0]] if len(secs) > 1 else []
    for p in pick:
        h, t, v = p.rows[0]
        new = option.as_kind(h, 'implicit')
        whole[whole.index(('explicit', h, t))] = ('implicit', new, t)
        p.kind, p.rows = 'implicit', [(new, t, v)]
    return parts, whole


# ---------- 아이템이 주는 스킬

@functools.lru_cache(None)
def _skill_names():
    out = {}
    for sid, (ko, en) in option.table().items():
        if sid.startswith('skill.') and '#' in (en or ''):
            s = re.sub(r'^.*?Level #\s*', '', en).strip()
            out[sid] = s
            out[naming.flat(s)] = s
            if ko:
                out[naming.flat(re.sub(r'^.*?#레벨\s*', '', ko))] = s
    return out


def _skills(text):
    got = re.findall(r'^스킬 부여: *(\d+)레벨 ([^\n—\r]+)', text, re.M) + re.findall(r'Grants Skill: Level (\d+) ([^\n\r]+)', text)
    return {_skill_names().get(naming.flat(k)) or k.strip(): int(n) for n, k in got}


# ---------- 거래소의 매물

def _paired(mods):
    """글을 제 번호의 줄로 되돌린 줄들. 분열 줄에 '최대 퀄리티'가 섞이면 거래소는 글만 다른 차례로 준다(2027-01-01, 글 "+45 to Spirit"에 마나의 번호와 등급).
    번호, 등급, 굴림 범위는 서로 맞으므로 글만 옮긴다. 모두 제자리를 찾을 때만 옮긴다"""
    mods = [m if isinstance(m, dict) else {'description': m} for m in mods or []]
    said = lambda m: option.plain(m.get('description') or '')
    fits = lambda m, text: option.fits((m.get('hash') or '').replace('stat.', '', 1), text)
    off = [i for i, m in enumerate(mods) if m.get('hash') and not HIDDEN.search(said(m)) and not fits(m, said(m))]
    if 2 <= len(off) <= 6:
        for to in itertools.permutations(off):
            if all(fits(mods[i], said(mods[j])) for i, j in zip(off, to)):
                return [{**m, 'description': mods[to[off.index(i)]]['description']} if i in off else m for i, m in enumerate(mods)]
    return mods


def read_listing(raw: dict[str, Any]) -> Item:
    """거래소 매물 하나 {"id", "item", "listing"}. 한국어(카카오)와 영어(글로벌)를 다 읽는다"""
    it = raw.get('item') if isinstance(raw, dict) else None
    if not isinstance(it, dict):
        raise ToolError('bad_input', '거래소의 매물이 아니다(item 칸이 없다)')
    rarity = it.get('rarity') or it.get('frameTypeId') or ''
    item = replace(_NOTHING, rarity=RARITY.get(rarity, 'Other'), identified=it.get('identified', True), corrupted=bool(it.get('corrupted')), sanctified=bool(it.get('sanctified')), count=it.get('stackSize') or 1)
    props = {option.plain(p.get('name') or ''): (p.get('values') or [['']])[0][0] for p in it.get('properties') or []}
    level = lambda *ks: next((_int(props[k]) for k in ks if k in props), None)
    item = replace(item, quality=next((_int(v) for k, v in props.items() if re.match('퀄리티|품질|Quality', k)), None), props={k: float(v) for k, v in (('지역 레벨', level('지역 레벨', 'Area Level')), ('젬 레벨', level('레벨', 'Level') if item.rarity == 'Gem' else None)) if v is not None})
    item.props.update({DEFENCE[k]: float(_int(str(v))) for k, v in props.items() if k in DEFENCE and _int(str(v)) is not None})
    for k, v in props.items():
        item.props.update(_sorted_quality(k, v))
    item.props.update(_support_holes(it))
    line, title = it.get('baseType') or it.get('typeLine') or '', option.plain(it.get('name') or '')
    if item.rarity not in GEAR:
        r = naming.name(line)
        return replace(item, name=r.ko if r else naming.trade_ko(line) or line)
    item = _base(item, it.get('typeLine') if 'Rune' in (it.get('typeLine') or '') else line, next((CLASS[p] for p in props if p in CLASS), None))
    if not item.base:
        item = replace(item, base=naming.trade_ko(line) or line)
    if title and item.rarity in ('Rare', 'Unique'):
        item = replace(item, name=title if re.search('[가-힣]', title) else naming.unique_ko(title) if item.rarity == 'Unique' else naming.rare(title))
    need = next((q for q in it.get('requirements') or [] if q.get('type') == 62 or option.plain(q.get('name', '')) in ('레벨', 'Level')), None)
    holes = [s for s in it.get('sockets') or [] if s.get('type') != 'gem']
    runes = [option.plain(x.get('typeLine') or x.get('baseType') or '') for x in it.get('socketedItems') or [] if holes and 'support' not in x]
    item = replace(item, ilvl=it.get('ilvl') or None, need_level=_int(str(need['values'][0][0])) if need and need.get('values') else None, quality=item.quality or 0, sockets=len(holes),
                   runes=tuple(r.en if r else x for x in runes if x for r in [naming.name(x)]), skills=_granted(it))
    parts, whole, unknown, seen = {}, [], [], collections.Counter()
    for kind in ('rune', 'enchant', 'implicit', 'explicit', 'fractured', 'desecrated', 'crafted'):
        mods = _paired(it.get(kind + 'Mods'))
        for i, m in enumerate(mods):
            text, sid, flags = option.plain(m.get('description') or ''), (m.get('hash') or '').replace('stat.', '', 1), m.get('flags') or {}
            k = next((x for x in ('fractured', 'desecrated', 'crafted') if flags.get(x)), kind)
            hid = HIDDEN.search(text)
            hit = None if hid else option.known(sid, text) if sid else _hit(text, item.category, k if k in TOP else None)
            subs = [] if k in TOP else m.get('mods') or []
            seen[k, sid, text] += 1
            if len(subs) > 1 and len(subs) == sum(x.get('hash') == m.get('hash') and x.get('description') == m.get('description') for x in mods):      # 같은 줄이 여럿이면 거래소는 줄마다 그 옵션을 모두 단다(겹친 마법사의 유산). 줄마다 하나씩만 갖는다
                subs = subs[seen[k, sid, text] - 1:][:1]
            if not hid:
                whole.append((k, hit, text))
                if not hit:
                    unknown.append(text)
            if hid or not subs:
                side = next((s['tier'][0] for s in subs if (s.get('tier') or ' ')[0] in 'PS'), None) or ('P' if hid and hid[0].endswith(('접두어', 'Prefix')) else 'S' if hid else None)
                parts[k, i, text] = Part(k, side, rows=[(hit, text, hit.value if hit else None)], hidden=bool(hid))
                continue
            total = hit.value if hit else None
            ranges = [[sum(float(g[e]) for g in s.get('magnitudes') or []) / max(1, len(s.get('magnitudes') or [])) for e in ('min', 'max')] for s in subs]
            for s, v in zip(subs, [total] if len(subs) == 1 else [None] * len(subs) if total is None else pool.split(total, ranges)):
                t = re.match(r'([PS])(\d+)', s.get('tier') or '')
                p = parts.setdefault((k, s.get('tier'), s.get('name')), Part(k, t[1] if t else None, int(t[2]) if t else None, s.get('level', 1)))
                p.rows.append((hit, text, v if v is None else round(v, 2)))
    return _finish(replace(item, unknown=tuple(unknown)), list(parts.values()), whole)


def _granted(it):
    out = {}
    for g in it.get('grantedSkills') or []:
        text = str(((g.get('values') or [['']])[0] or [''])[0])
        sid, n = (g.get('hash') or '').replace('stat.', '', 1), _int(text)
        s = _skill_names().get(sid) or _skill_names().get(naming.flat(re.sub(r'^\d+레벨 |^Level \d+ ', '', option.plain(text))))
        if s and n:
            out[s] = n
    return out


def _support_holes(it):
    """부여 스킬에 뚫린 보조 젬 칸. 거래소는 부여 스킬을 박힌 젬으로도 주고, 그 젬의 홈이 보조 젬 칸이다(12-31, 타락한 물결 분쇄기 40개가 3, 4, 5칸). 칸이 없는 스킬(방패 들기)은 뺀다"""
    got = {option.plain(x.get('typeLine') or ''): n for x in it.get('socketedItems') or [] if x.get('support') is False and (n := sum(s.get('type') == 'gem' for s in x.get('sockets') or []))}
    return {'보조 젬 칸' if len(got) == 1 else f'{k} 보조 젬 칸': float(n) for k, n in got.items()}


# ---------- 사람이 적은 옵션

def read_lines(base: str, lines: list[str]) -> Item:
    """베이스와 옵션 줄(한국어나 영어). 레어이고 아이템 레벨, 품질, 홈은 모른다. 줄 앞의 '고정 ', '분열 ', '훼손 ', '제작 '은 종류다"""
    item = _base(replace(_NOTHING, rarity='Rare'), base.strip())
    if not item.base:
        near = naming.near(base, [b['ko'] for b in store.load('bases.json')])
        raise ToolError('bad_input', f"모르는 베이스: {base}" + (f". 비슷한 것: {', '.join(near)}" if near else ''))
    parts, whole, bad, skills = [], [], [], {}
    for raw in lines:
        text = option.plain(raw)
        if not text:
            continue
        got = _skills(text)
        if got:
            skills.update(got)
            continue
        hit = _hit(text, item.category, None)
        kind = None
        if not hit:
            m = re.match(r'\(?(고정|분열|훼손|제작|룬|인챈트)\)?:?\s*(.+)$', text) or re.match(r'(.+?)\s*\((고정|분열|훼손|제작|룬|인챈트|implicit|fractured|desecrated|crafted|rune|enchant)\)$', text)
            if m:
                word, rest = (m[1], m[2]) if _word(m[1]) and len(m[1]) < 4 else (m[2], m[1])
                kind, hit, text = _word(word), _hit(rest, item.category, _word(word)), rest
        if not hit:
            bad.append(raw)
            continue
        kind = kind or (hit.kind if hit.kind in TOP else 'explicit')
        parts.append(Part(kind, rows=[(hit, text, hit.value)]))
        whole.append((kind, hit, text))
    if bad:
        raise ToolError('bad_input', '못 읽은 줄: ' + ' / '.join(bad) + '. 게임의 문구 그대로 적는다("생명력 최대치 +120")')
    return _finish(replace(item, skills=skills), parts, whole)


# ---------- PoB의 글

_TAGS = re.compile(r'^((?:\{[^}]*\})+)')
_SPEC = re.compile(r'^(Rarity|Unique ID|Item Level|Quality|Sockets|Rune|LevelReq|Implicits|Prefix|Suffix|Crafted|Catalyst|CatalystQuality|Radius|Limited to|Armour|Evasion|Evasion Rating|Energy Shield|Ward|Runic Ward|Spirit'
                   r'|Charm Slots|Requires Class|Source|League|Version|Variant|Selected [\w ]+|Has Alt [\w ]+|Base Variant|Base Type Id|Upgrade|Requires Level|Implicit|Unreleased|Allow Duplicate Variants): ?(.*)$')


def _rolled(line, tags):
    """'(최소-최대)' + {range:r} -> 굴린 수. 수가 여럿이면 {range:a,b}가 차례로 듣는다. 자릿수는 적힌 만큼이고 PoB처럼 0.5를 올린다"""
    m = re.search(r'\{range:([\d.,]+)\}', tags)
    rs = [float(x) for x in m[1].split(',')] if m else [0.5]

    def one(m, n=[0]):
        r = rs[min(n[0], len(rs) - 1)]; n[0] += 1
        k = 10 ** max(len(x.partition('.')[2]) for x in m.groups())
        return '%g' % (math.floor((float(m[1]) + r * (float(m[2]) - float(m[1]))) * k + 0.5) / k)
    count = [0]
    return option._RANGE.sub(lambda m: one(m, count), line)


FLAGS = ('Corrupted', 'Twice Corrupted', 'Mirrored', 'Sanctified')


def _pob_split(raw_en):
    """-> (희귀도, 이름과 베이스 줄, 나머지 줄)"""
    rows = [x.strip() for x in raw_en.strip().splitlines() if x.strip()]
    if not rows or not rows[0].startswith('Rarity: '):
        raise ToolError('bad_input', 'PoB의 아이템 글이 아니다(Rarity 줄이 없다)')
    head, body = [], []
    for x in rows[1:]:
        (head if not body and not _SPEC.match(x) and not x.startswith('{') and len(head) < 2 else body).append(x)
    return RARITY.get(rows[0][8:].strip().capitalize(), 'Other'), head, body


def _pob_lines(body):
    """옵션 줄마다 (종류, 표시, 굴림을 넣은 글)"""
    at = next((i for i, x in enumerate(body) if x.startswith('Implicits: ')), None)
    top, out = _int(next((x for x in body if x.startswith('Implicits: ')), '')) or 0, []
    for n, x in enumerate((x for x in (body[at + 1:] if at is not None else body) if x not in FLAGS and not _SPEC.match(x)), 1):
        tags = (_TAGS.match(x) or [''])[0]
        out.append((next((k for k in ('rune', 'enchant', 'fractured', 'desecrated', 'crafted') if '{%s}' % k in tags), 'implicit' if n <= top else 'explicit'), tags, _rolled(x[len(tags):], tags)))
    return out


def read_pob(raw_en: str) -> Item:
    """PoB의 아이템 글. PoB가 적어 둔 옵션 이름(Prefix: …)을 먼저 믿고, 없는 줄은 값으로 찾는다"""
    rarity, head, body = _pob_split(raw_en)
    spec =[(m[1], m[2]) for x in body for m in [_SPEC.match(x)] if m]
    one = dict(spec)
    named = rarity in ('Rare', 'Unique') and len(head) > 1
    item = _base(replace(_NOTHING, rarity=rarity), head[1] if named else head[0] if head else '')
    if not item.base:
        item = replace(item, base=head[-1] if head else None, base_en=head[-1] if head else None)
    title = head[0] if named else None
    holes = [v for k, v in spec if k == 'Sockets' and 'S' in v]
    item = replace(item, name=title and (naming.unique_ko(title) if rarity == 'Unique' else naming.rare(title)), ilvl=_int(one.get('Item Level')), quality=_int(one.get('Quality') or one.get('CatalystQuality')) or 0, need_level=_int(one.get('LevelReq')) or None,
                   sockets=len(holes[0].split()) if holes else 0, runes=tuple(v for k, v in spec if k == 'Rune' and v != 'None'), corrupted='Corrupted' in body or 'Twice Corrupted' in body, sanctified='Sanctified' in body, skills=_skills(raw_en))
    if (tag := catalyst_tag(one.get('Catalyst') or '')) and _int(one.get('CatalystQuality')):
        item = replace(item, props={**item.props, f'품질:{tag}': float(_int(one['CatalystQuality']))})
    mods = [(k[0], re.sub(r'^(\{[^}]*\})+', '', v), v) for k, v in spec if k in ('Prefix', 'Suffix') and v != 'None']
    parts, loose, todo = [], [], _pob_lines(body)
    while todo:
        kind, tags, line = todo.pop(0)
        if line.startswith('Grants Skill') and _skills(line):
            continue
        hit = _hit(line, item.category, kind)
        for more in (2, 1) if not hit else ():                      # 두세 줄이 한 옵션
            rest = todo[:more]
            if len(rest) == more:
                both = '\n'.join([line, *(y[2] for y in rest)])
                hit = _hit(both, item.category, kind)
                if hit:
                    line = both
                    del todo[:more]
                    break
        side = 'P' if '{prefix}' in tags else 'S' if '{suffix}' in tags else None
        loose.append((kind, side, hit, line))
    sets = pool.tag_sets(item.base_en, item.category)
    owners = {}                                                     # 줄마다: 그 줄을 이루는 옵션들
    for stat in {s for _, mid, _ in mods for s in (pool.row(mid) or [0] * 5)[4] or ()}:
        have = [i for i, x in enumerate(loose) if x[2] and x[0] not in TOP and x[2].stat == stat]
        want = [j for j, x in enumerate(mods) if stat in ((pool.row(x[1]) or [0] * 5)[4] or ())]
        if len(have) >= len(want):                                  # 옵션마다 제 줄이 있다: 값과 쪽이 가장 잘 맞는 짝으로
            best = min(itertools.permutations(have, len(want)), key=lambda p: sum(_misfit(mods[j], loose[i], stat) for i, j in zip(p, want)))
            for i, j in zip(best, want):
                owners.setdefault(i, []).append(j)
        elif have:                                                  # 한 줄에 더해져 있다
            owners.setdefault(have[0], []).extend(want)
    made = {}
    for i, (kind, side, hit, line) in enumerate(loose):
        own = owners.get(i, [])
        if not own:
            parts.append(Part(kind, side, rows=[(hit, line, hit.value if hit else None)]))
            continue
        vs = [hit.value] if len(own) == 1 or hit.value is None else [v * (-1 if hit.value < 0 else 1) for v in pool.split(abs(hit.value), [pool.span(mods[j][1], hit.stat) for j in own])]
        for j, v in zip(own, vs + [None] * len(own)):
            s, mid, tags = mods[j]
            if j not in made:
                k = next((k for k in ('fractured', 'desecrated', 'crafted') if '{%s}' % k in tags), 'explicit' if len(own) > 1 else kind)
                made[j] = Part(k, s, mod_id=mid)
                parts.append(made[j])
            made[j].rows.append((hit, line, v if v is None else round(v, 2)))
    lines = tuple(_line(p, sets, item.ilvl, rarity in ('Rare', 'Magic', 'Normal')) for p in parts)
    return replace(item, lines=lines, raw_en=raw_en)


def _misfit(mod, line, stat):
    """PoB가 적은 옵션과 줄이 어긋난 정도"""
    (side, mid, _), (_, s, hit, _) = mod, line
    lo, hi = pool.span(mid, stat)
    v = abs(hit.value or 0)
    return (1000 if s and s != side else 0) + max(0, lo - v, v - hi)


# ---------- 옵션 줄을 문구의 틀로

_AFFIX = {'implicit': '고정', 'rune': '룬', 'enchant': '인챈트', 'fractured': '분열', 'desecrated': '훼손', 'crafted': '제작'}


@functools.lru_cache(None)
def _homes():
    """{옵션의 해시: [붙는 베이스의 비중 묶음]}"""
    p, out = pool.pools(), {}
    for sec in (*pool.SECTIONS, 'corrupted'):
        for r in p.get(sec, {}).values():
            for s in r[4]:
                out.setdefault(s.removeprefix('stat_'), set()).add(r[3])
    return {k: [p['w'][i] for i in v] for k, v in out.items()}


def _is_local(mine, whole, kind, base, runes):
    """문구가 같은 두 옵션(장비 한정의 해시들, 전체의 해시들) 가운데 이 아이템의 것이 장비 한정인가. 못 가르면 None"""
    typ, own = store.load('base_kinds.json').get(base) or (None, '?')
    if own is None:                 # 반지나 주얼처럼 제 속성(피해, 방어도)이 없는 베이스
        return False
    if kind == 'rune':
        t = store.load('rune_mods.json')
        have = {h for r in runes for s in (own, typ) for h in t.get(r, {}).get(s, ())}
    else:
        tags = pool.tag_sets(base, None)
        have = {h for h in mine | whole if any(pool.spawn(w, t) > 0 for w in _homes().get(h, ()) for t in tags)}
    a, b = bool(have & mine), bool(have & whole)
    return a if a != b else None


def _mod(line, affix, found, decide, tags=None):
    if not found:
        return ModText(line, line, None, (), (), None, affix, None, option.sorts(line))
    is_mine = lambda g: any(s.startswith('local_') for s in g[4])
    mine, whole = [g for g in found if is_mine(g)], [g for g in found if not is_mine(g)]
    local = decide({g[3] for g in mine}, {g[3] for g in whole}) if mine and whole else bool(mine)
    rows = mine if local else whole or mine
    said = [(g, option.korean(line, g)) for g in rows if len(g[1]) == len(rows[0][1])]
    g, ko = next((x for x in said if x[1]), said[0])
    effect = option.legacy(line)
    return ModText(line, g[0], ko, g[1], g[4], local, affix, effect, option.sorts(effect) if effect else option.sorts(line, tags(g[3]) if tags else ()))


def _mods(rows, decide, tags=None):
    """rows = [(종류, 접두·접미 글, 줄)]. 두세 줄이 한 옵션이면 묶는다. 긴 것부터 찾는다"""
    out, i = [], 0
    while i < len(rows):
        kind, affix, _ = rows[i]
        for n in (3, 2, 1):
            part = rows[i:i + n]
            text = '\n'.join(x[2] for x in part)
            found = option.phrases(text) if len(part) == n and all(x[0] == kind for x in part) else []
            if found or n == 1:
                out.append(_mod(text, affix, found, functools.partial(decide, kind), tags))
                i += n
                break
    return tuple(out)


def pob_mods(raw_en: str) -> tuple[ModText, ...]:
    """PoB의 아이템 글에 있는 옵션 줄 전부. 빠지는 줄이 없다"""
    _, head, body = _pob_split(raw_en)
    base = re.sub(r'^(Runeforged|Runemastered) ', '', head[-1]) if head else ''
    kinds = store.load('base_kinds.json')
    base = base if base in kinds else max((b for b in kinds if b in base), key=len, default=base)      # 마법 아이템은 베이스가 이름 속에 있다
    runes = [m[2] for x in body for m in [_SPEC.match(x)] if m and m[1] == 'Rune']
    said = lambda kind, tags: ' '.join(w for w in (_AFFIX.get(kind), '접두' if '{prefix}' in tags else '접미' if '{suffix}' in tags else None) if w) or None
    charm = (kinds.get(base) or (None, None))[1] == 'charm'      # PoB는 호신부의 충전에도 flask를 붙인다
    tags = lambda h: [t for t in store.load('mod_tags.json').get(h, ()) if not (charm and t == 'flask')]
    return _mods([(k, said(k, t), x) for k, t, x in _pob_lines(body)], lambda kind, mine, whole: _is_local(mine, whole, kind, base, runes), tags)


def node_mods(lines: tuple[str, ...]) -> tuple[ModText, ...]:
    """노드의 줄. 노드에는 장비 한정이 없다"""
    return tuple(replace(m, local=False) for m in _mods([(None, None, x) for x in lines], lambda *_: False))


def gem_mod(line: str, stats: tuple[str, ...], forms: tuple[tuple[str, tuple[int, ...]], ...]) -> ModText:
    """젬의 줄. 틀은 그 젬의 문구 자료(engine.gems)에서 온다. 여러 줄짜리 문구면 그 가운데 한 줄이다"""
    line = line.strip()
    known = [option.form(x, named) for text, named in forms for x in text.split('\\n')]
    got = sorted(((*g, None, stats) for f in known for g in [option.fit(line, f)] if g), key=lambda g: len(g[1]))
    return replace(_mod(line, None, got, None), local=False)
