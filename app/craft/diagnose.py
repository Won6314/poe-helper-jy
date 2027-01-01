"""진단 카드: 줄마다의 옵션 레벨, 절사의 징조가 지울 줄, 지금 이 아이템에 되는 제작과 안 되는 까닭.

값도 확률도 셈하지 않고 거래소에도 묻지 않는다. 되고 안 되고는 제작 규칙표(gamedata.craft_rules)의 when과 steps로 가른다.
"""
import re
from collections import Counter
from dataclasses import replace

from app import base, gamedata
from app.contracts import CardLine, CraftOption, CraftRule, Item

from .card import KIND, options
from .table import fits

SIDE = {'P': '접두', 'S': '접미'}
RARITY = {'Normal': '일반', 'Magic': '마법', 'Rare': '레어', 'Unique': '고유'}
CAP = {'Normal': 0, 'Magic': 1, 'Rare': 3}          # 한쪽에 붙는 줄의 수
GEAR = ('armour.', 'weapon.', 'accessory.')
NO = {'corrupted': '타락한 아이템이라', 'sanctified': '성화한 아이템이라', 'hidden': '안 드러낸 훼손 줄이 있어', 'desecrated': '훼손 줄이 이미 있어',
      'fractured': '분열된 줄이 이미 있어', 'crafted': '제작 줄이 이미 있어', 'mark': '심연 군주의 표식이 있어'}
MARK = re.compile('심연 군주의 표식|Mark of the Abyss')


def _row(text, kind='row'):
    return CardLine(kind, text, None, None, None, None)


def _family(r: CraftRule) -> str | None:
    """규칙의 단계로 본 제작의 종류"""
    do = [s['do'] for s in r.steps]
    if r.when.get('gone') or len(r.materials) != 1:
        return None
    if not do:          # 단계를 셈하지 않는 것 가운데 줄을 바꾸는 것
        return '표식 뼈' if 'mark' in r.when.get('needs', ()) else '에센스' if 'essence' in r.id else None
    erase, add = (next((s for s in r.steps if s['do'] == k), {}) for k in ('erase', 'add'))
    if len(do) == 1:
        return {'change': '유동체', 'mark': '분열', 'erase': '소멸', 'add': '추가'}.get(do[0])
    if erase.get('mode') == 'choose':
        return '징표' if add['pool'] == 'normal' else '피의 징표'
    if add.get('fixed'):
        return '올리는 에센스' if 'rarity' in do else '합금' if r.id.startswith('alloy') else '에센스'
    return '연금' if erase.get('n') == 'all' else '올리기' if 'rarity' in do else '뼈' if erase.get('when') == 'full' else '카오스'


def _range(o: CraftOption) -> str:
    """'화염 저항 #%' -> '화염 저항 41~45%'"""
    parts = iter(f'{lo:g}' if lo == hi else f'{lo:g}~{hi:g}' for _, lo, hi in o.ranges)
    return re.sub('#', lambda m: next(parts, '#'), o.ko.replace('#~#', '평균 #') if o.ko.count('#') > len(o.ranges) else o.ko)


def _names(rules) -> str:
    """'카오스 오브 · 상위(35+) · 완벽한(50+)'"""
    out, first = [], None
    for r in rules:
        ko = n.ko if (n := gamedata.name(r.materials[0][0])) else r.ko
        least = next((s.get('min_lv') for s in r.steps if s['do'] == 'add'), 0)
        first, short = first or ko, ko[:-len(first)].strip() if first and ko.endswith(' ' + first) else ko
        out.append(short + (f'({least}+)' if least else ''))
    return ' · '.join(dict.fromkeys(out))


class Sheet:
    """아이템 하나의 지금 모습과, 그것으로 가른 제작"""

    def __init__(self, item: Item, table: dict[str, CraftOption]):
        self.item, self.table = item, table
        self.own = [x for x in item.lines if x.side]
        self.count = Counter(x.side for x in self.own)
        self.cap = dict.fromkeys('PS', CAP[item.rarity])
        import json as _json, os as _os
        with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
            _dc = _json.load(_f)['diagnose']
        self.cap['S'] += item.rarity == 'Rare' and _dc['extra_suffix_rune'] in item.runes
        self.open = [s for s in 'PS' if self.count[s] < self.cap[s]]
        self.taken = {(o.side, o.group): x for x in self.own if (o := table.get(x.mod_id))}
        made = sum(x.kind == 'crafted' for x in self.own)
        self.state = {x.kind for x in self.own if x.kind != 'crafted'} | {k for k, on in (
            ('crafted', made > (_dc['extra_crafted_rune'] in item.runes)), ('hidden', any(x.hidden for x in self.own)), ('mark', any(MARK.search(x.text) for x in self.own)),
            ('corrupted', item.corrupted), ('sanctified', item.sanctified)) if on}
        here = [r for r in gamedata.craft_rules() if not r.when.get('gone') and fits(r.when, item.category or '', item.ilvl or 100, (item.rarity,))]
        self.omens, self.families = [r for r in here if 'for' in r.when], {}
        for r in here:
            if 'for' not in r.when and (f := _family(r)):
                self.families.setdefault(f, []).append(r)
        self.loose = '무작위 한 줄' + ('(분열 빼고)' if 'fractured' in self.state else '')
        self.whittling = next((o for r in self.families.get('카오스', ()) if not self.why(r) for o in self.with_(r) if any(s.get('mode') == 'lowest' for s in o.steps)), None)
        self.targets, self.sure = self._lowest() if self.whittling else ([], True)

    def level(self, x):
        return 1 if x.hidden else self.table[x.mod_id].level if x.mod_id in self.table else None

    def with_(self, r):
        """이 제작에 얹을 수 있는 징조"""
        return [o for o in self.omens if {r.id, r.id.split(':')[0]} & {*o.when['for']} and {*o.when.get('needs', ())} <= self.state]

    def _lowest(self):
        """(절사가 지울 줄, 그것이 확인된 규칙만으로 정해졌나)"""
        free = [x for x in self.own if x.kind != 'fractured']
        known = [x for x in free if self.level(x) is not None]
        if not known:
            return [], False
        low = min(map(self.level, known))
        return [x for x in known if self.level(x) == low], len(known) == len(free) and all((self.level(x) or 0) > low for x in self.own if x.kind == 'fractured')

    def removable(self, step):
        """이 단계가 고를 수 있는 줄. 분열된 줄은 지워지지도 바뀌지도 않는다"""
        return [x for x in self.own if x.kind != 'fractured' and x.kind not in step.get('exclude', ()) and step.get('side', 'any') in ('any', None, x.side)]

    def why(self, r):
        """못 하는 까닭. 되면 None"""
        for k, text in NO.items():
            if k in self.state and k in r.when.get('no', ()):
                return f'{text} 못 함'
        if r.when.get('open') == 'any' and not self.open:
            return '빈 칸이 없어 못 함'
        for s in r.steps:
            if s['do'] == 'mark' and s['target'] == 'random' and (n := len(self.removable(s))) < s.get('minimum', 1):
                return f"분열할 수 있는 줄이 {n}개라 못 함({s['minimum']}개부터. 훼손 줄은 안 셈)"
            if s['do'] == 'erase' and s.get('n') != 'all' and not (s.get('when') == 'full' and self.open) and not self.removable(s):
                return f"{'바꿀' if s.get('mode') == 'choose' else '지울'} 수 있는 {SIDE.get(s.get('side'), '')} 줄이 없어 못 함".replace('  ', ' ')
        return '줄이 모자라 못 함' if len(self.own) < r.when.get('min_affixes', 0) else None

    def name(self, x):
        """'생명력 최대치 +144'. 두 줄로 보이는 옵션은 '/'로 잇는다"""
        return ' / '.join(' '.join(filter(None, (c.text, c.value))) for c in options(replace(self.item, lines=(x,))))

    def aim(self, r):
        """접두나 접미로 좁히는 징조 둘을 한마디로"""
        pair = {s: o.ko for o in self.with_(r) for s in {t.get('side') for t in o.steps} if s in SIDE}
        if len(pair) < 2:
            return ''
        (left, rest), (right, _) = pair['P'].split(' ', 1), pair['S'].split(' ', 1)
        return f'. {left}·{right} {rest}로 접두·접미를 고름'

    # ---- 줄 ----

    def lines(self):
        out = []
        for x in sorted(self.own, key=lambda x: x.side):
            (c, *more), lv = options(replace(self.item, lines=(x,))), self.level(x)
            parts = [SIDE[x.side], c.text, c.tier, c.value, *(t for m in more for t in ('/', m.text, m.value)), f"(lvl {'모름' if lv is None else lv})", None if x.hidden else c.tag]
            parts.append(None if x not in self.targets else '[절사 대상]' if self.sure else '[절사 대상: 확인 안 됨]')
            out.append(_row(' '.join(filter(None, parts))))
        return out

    # ---- 제작: 저마다 (되나, 글) ----

    def crafts(self):
        out = []
        for family, say in (('카오스', self._chaos), ('징표', self._forge), ('피의 징표', self._blood), ('분열', self._fracture), ('유동체', None), ('뼈', self._bone), ('표식 뼈', self._marked), ('추가', self._add),
                            ('올리기', self._raise), ('연금', self._alchemy), ('올리는 에센스', self._fixed), ('에센스', self._fixed), ('합금', self._fixed), ('소멸', self._annul)):
            rules = self.families.get(family)
            if not rules or family == '표식 뼈' and 'mark' not in self.state or family == '뼈' and 'mark' in self.state and not {'desecrated', 'hidden'} & self.state:
                continue
            if family == '유동체':
                out += self._flux(rules)
                continue
            title = '에센스' if family.endswith('에센스') else '합금' if family == '합금' else _names(rules)
            able = [r for r in rules if not self.why(r)]
            out.append(say(able, title) if able else (False, f'{title}: {self.why(rules[0])}'))
        return out

    def _chaos(self, rules, title):
        if not self.targets:
            return True, f'{title}: {self.loose}을 지우고 새 줄을 붙임' + ('. 절사의 징조가 지울 줄은 모름(옵션 레벨을 모름)' if self.whittling else '')
        room = [s for s in 'PS' if any(self.count[s] - (x.side == s) < self.cap[s] for x in self.targets)]
        what = ' · '.join(f'{SIDE[x.side]} {self.name(x)}' for x in self.targets)
        return True, (f"{self.whittling.ko} + {title}: {what} {'줄을' if len(self.targets) == 1 else '가운데 하나를'} 지우고 {'나 '.join(SIDE[s] for s in room)}에 새 줄"
                      + ('' if self.sure else '. 이 줄이 맞는지는 확인 안 됨(징조를 켜고 카오스를 든 채 아이템에 올리면 지워질 줄이 표시됨)'))

    def _forge(self, rules, title):
        every = len(self.removable(rules[0].steps[0])) == len(self.own)
        return True, f"{title}: {'아무 줄이나' if every else '훼손 줄만 빼고'} 골라 무작위 새 줄로 바꿈. 바뀐 줄은 분열로 잠겨 한 번뿐(여러 줄은 한꺼번에 표시)"

    def _blood(self, rules, title):
        return True, f'{title}: 접미 하나를 골라 피의 징표 전용 접미로 바꿈. 분열로 잠겨 한 번뿐'

    def _fracture(self, rules, title):
        n = len(self.removable(rules[0].steps[0]))
        return True, f"{title}: {'훼손을 뺀 ' if n < len(self.own) else ''}{n}줄 가운데 무작위 한 줄을 잠금(그 뒤로 지워지거나 바뀌지 않음)"

    def _flux(self, rules):
        out, none = [], []
        for r in rules:
            hits, stuck, to = [], [], {a: self.table[b] for a, b in r.steps[0]['pairs'] if b in self.table}
            for x in self.removable(r.steps[0]):
                if o := to.get(x.mod_id):           # 바뀔 저항이 다른 줄에 이미 있으면 두 줄이 되므로 안 된다
                    other = self.taken.get((o.side, o.group))
                    (stuck if other and other is not x else hits).append((x, o, other))
            if why := self.why(r):
                out.append((False, f'{r.ko}: {why}'))
            elif hits:
                tail = '확정' if len(hits) == 1 and not stuck else '다른 저항 줄은 바꾸면 같은 저항이 둘이라 빠질 것으로 보이나 확인 안 됨' if stuck else '무작위 한 줄'
                out.append((True, f'{r.ko}: ' + ' 또는 '.join(f'{self.name(x)} → {_range(o)}' for x, o, _ in hits) + f' ({tail})'))
            elif stuck:
                out.append((False, f'{r.ko}: {self.name(stuck[0][2])} 줄이 이미 있어 못 함'))
            elif same := next((x for x in self.own if x.mod_id in {b for _, b in r.steps[0]['pairs']}), None):
                out.append((False, f'{r.ko}: {self.name(same)} 줄은 이미 그 저항이라 바꿀 것이 없음'))
            else:
                none.append(r.ko)
        return out + ([(False, f"{' · '.join(none)}: 바꿀 저항 줄이 없어 못 함")] if none else [])

    def _bone(self, rules, title):
        where = f"빈 {'나 '.join(SIDE[s] for s in self.open)}에" if self.open else f'칸이 다 차서 {self.loose}이 밀려나고'
        lords = dict.fromkeys(o.ko for r in rules for o in self.with_(r) if any(isinstance(s.get('pool'), dict) for s in o.steps))
        return True, (f"{title}: {where} 훼손 줄이 붙음(셋 중 하나를 고름)" + (self.aim(rules[0]) if len(self.open) != 1 else '')
                      + (f". {' · '.join(lords)}로 군주를 정함" if lords else '. 군주를 정하는 징조는 안 됨(무기와 장신구만)'))

    def _marked(self, rules, title):
        return True, f'{title}: 심연 군주의 표식이 지워지고 훼손 줄이 붙음'

    def _add(self, rules, title):
        return True, f"{title}: 빈 {'나 '.join(SIDE[s] for s in self.open)}에 무작위 한 줄" + (self.aim(rules[0]) if len(self.open) > 1 else '')

    def _raise(self, rules, title):
        return True, f"{title}: {RARITY[next(s['to'] for s in rules[0].steps if s['do'] == 'rarity')]} 아이템으로 올리며 무작위 한 줄을 붙임"

    def _alchemy(self, rules, title):
        return True, f"{title}: {'있던 줄을 다 지우고 ' if self.own else ''}무작위 {next(s['n'] for s in rules[0].steps if s['do'] == 'add')}줄인 레어로 올림"

    def _annul(self, rules, title):
        light = next((o for o in self.with_(rules[0]) if any(s.get('only') == 'desecrated' for s in o.steps)), None)
        return True, f'{title}: {self.loose}을 지움' + self.aim(rules[0]) + (f'. {light.ko}로 훼손 줄만 지움' if light else '')

    def _fixed(self, rules, title):
        """정해진 줄을 붙이는 재료. 같은 종류가 이미 있거나 아이템 레벨이 모자란 것은 뺀다"""
        got, kinds = {}, {}
        for r in rules:
            add = next((s for s in r.steps if s['do'] == 'add'), None)
            if not add:
                got[r.ko] = '심연 군주의 표식(접두일지 접미일지 확인 안 됨)' if r.id == 'essence-of-the-abyss' else '붙는 줄 모름'
                continue
            to = [self.table[m] for m in add['pool'] if m in self.table]
            if not to or any(o.level > (self.item.ilvl or 100) or (o.side, o.group) in self.taken for o in to):
                continue
            side = to[0].side
            if r.steps[0]['do'] == 'erase' and side not in self.open and not self.removable({'side': side}):
                continue
            if r.steps[0]['do'] == 'rarity':        # 하위, 일반, 상위가 같은 종류를 붙인다. 규칙표의 차례대로라 뒤의 것이 높은 등급이다
                got = {k: v for k, v in got.items() if kinds[k] != (side, to[0].group)}
            kinds[r.ko] = side, to[0].group
            got[r.ko] = f'{SIDE[side]} {_range(to[0])}' + (f' 등 {len(to)}가지 중 하나' if len(to) > 1 else '')
        if not got:
            return False, f'{title}: 붙일 수 있는 것이 없음(같은 종류의 줄이 이미 있거나 아이템 레벨이 모자람)'
        if self.item.rarity == 'Magic':
            how = '레어로 올리며 정해진 줄을 붙임(종류마다 가장 높은 등급만 적음)'
        else:
            full = [SIDE[s] for s in 'PS' if s not in self.open]
            how = f'{self.loose}을 지우고 정해진 줄을 붙임' + ('(빈 칸이 있어도 지움)' if not full else '(지우는 것은 붙는 쪽의 줄)' if len(full) == 2 else f'({full[0]}에 붙는 것은 {full[0]} 줄을 지움)')
        return True, f'{title}: {how}. ' + ' | '.join(f'{k.removesuffix(" " + title)} → {v}' for k, v in got.items())


def diagnose(item: Item, named: bool = True) -> list[CardLine]:
    """named = 첫 줄에 아이템의 이름도 적나"""
    try:
        table = {o.mod_id: o for o in gamedata.craft_options(item.base)} if item.base else {}
    except base.ToolError:
        table = {}
    head = [item.name if named else None, item.base, RARITY.get(item.rarity), f"아이템 레벨 {item.ilvl or '모름'}"]
    if item.rarity not in CAP or not (item.category or '').startswith(GEAR) or not item.identified:
        why = '감정하지 않은 아이템이라 모름' if not item.identified else '고유 아이템이라 줄을 바꾸는 제작이 없음' if item.rarity == 'Unique' else '방어구, 무기, 장신구만 알려 줌'
        return [_row(' · '.join(filter(None, head)), 'head'), *options(item), _row('제작', 'head'), _row(why)]
    sheet = Sheet(item, table)
    head += [f'{SIDE[s]} {sheet.count[s]}/{sheet.cap[s]}' for s in 'PS' if sheet.cap[s]]
    out = [_row(' · '.join(filter(None, head)), 'head'), *sheet.lines()]
    shut = next((NO[k] for k in ('corrupted', 'sanctified') if k in sheet.state), None)
    if shut or not table:
        return [*out, _row('제작', 'head'), _row(f'{shut} 줄을 바꾸는 제작을 바를 수 없음' if shut else '이 베이스의 옵션표가 없어 모름')]
    crafts = sheet.crafts()
    for title, want in (('지금 되는 제작', True), ('안 되는 제작', False)):
        rows = [_row(t) for ok, t in crafts if ok == want]
        out += [_row(title, 'head'), *rows] if rows else []
    notes = ['(35+)처럼 적은 수는 새 줄의 최소 옵션 레벨. 그 레벨이 되는 등급이 없는 옵션은 가장 높은 등급이 붙음'] if any('+)' in t for ok, t in crafts if ok) else []
    resist = {s for r in sheet.families.get('유동체', ()) for a, _ in r.steps[0]['pairs'] if a in table for s, *_ in table[a].ranges}
    notes += ['베이스 고정 저항은 유동체로 바뀐 적이 없음'] if any(x.kind == 'implicit' and s in resist for x in item.lines for s, _ in x.stats) else []
    lost = [x.text for x in item.lines if not x.side and (x.kind is None or x.kind in ('explicit', *KIND))] + list(item.unknown)
    notes += [f"못 읽거나 접두·접미를 모르는 줄이 있어 위가 틀릴 수 있음: {' · '.join(lost)}"] if lost else []
    notes += ['분열, 훼손, 제작 가운데 무엇인지 모르는 줄이 있어 위가 틀릴 수 있음'] if None in sheet.state else []
    return [*out, *(_row(f'※ {t}', 'note') for t in notes)]
