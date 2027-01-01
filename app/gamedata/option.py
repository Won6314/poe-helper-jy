"""옵션 글과 거래소 번호를 잇는다. 한국어 줄, 영어 줄, 번호 어느 쪽에서도 같은 모양(Hit)이 된다.

옵션이 무엇이 있는지는 PoB의 거래소 표가 정하고, 한국어는 거래소의 목록이다. 둘을 합친 것이 stats.json {번호: [한국어|null, 영어|null]}이다.
"""
import functools, re
from dataclasses import dataclass, replace

from . import store

KINDS = ('explicit', 'implicit', 'rune', 'enchant', 'desecrated', 'fractured', 'crafted', 'sanctum')
NUM = r'([+-]?\d+(?:\.\d+)?)'
FLIPS = (('증가', '감소'), ('감소', '증가'), ('증폭', '감폭'), ('감폭', '증폭'), ('increased', 'reduced'), ('reduced', 'increased'), ('more', 'less'), ('less', 'more'))
# 문구가 같고 (특정)만 다른 옵션: 그 아이템 자신의 속성에 붙는가
LOCAL = {'armour': ('Armour', 'Evasion', 'Energy Shield', 'Block'), 'weapon': ('Attack Speed', 'Accuracy')}
_KEY = re.compile(r'[+-]?(?:#|\d+(?:\.\d+)?)')
_RANGE = re.compile(r'\(([+-]?\d+(?:\.\d+)?)-([+-]?\d+(?:\.\d+)?)\)')
_MARK = re.compile(r'\[([^\]|]+)\|([^\]]+)\]|\[([^\]|]+)\]')


@dataclass(frozen=True)
class Hit:
    ids: tuple          # 맞는 번호들. 첫째를 쓴다
    kind: str           # 번호의 종류
    tokens: tuple       # 줄에 적힌 수의 글 ("+118",)
    neg: bool           # 표의 문구와 반대말로 적혔나(감소). 값은 음수다

    @property
    def id(self):
        return self.ids[0]

    @property
    def stat(self):
        return key(self.id)

    @property
    def value(self):
        """수가 둘이면 평균(거래소 관례), 없으면 None"""
        v = [float(t) * (-1 if self.neg else 1) for t in self.tokens]
        return round(sum(v) / len(v), 2) if v else None


def key(sid):
    """explicit.stat_1과 fractured.stat_1은 같은 옵션이다"""
    return sid.split('.', 1)[-1]


def table():
    return store.load('stats.json')


def ko(sid):
    """거래소의 한국어 문구. 세는 옵션은 수의 자리가 #이다"""
    return counted(sid)[0] if counted(sid) else (table().get(sid) or (None, None))[0]


def en(sid):
    return (table().get(sid) or (None, None))[1]


# ---------- 세는 옵션: "몇 개 더"의 수를 거래소가 #이 아니라 1로 적은 것("볼트 1개 추가 장전", "Loads an additional bolt")

_ONE = re.compile(r'(?<![\d.])1(?=(?:개|회|마리)(?!당))')
_MORE = re.compile(r'\b(?:an|1)(?= additional\b)|(?<=\bcontain )1\b|(?<=\bcontains )1\b', re.I)
_THINGS = re.compile(r'(# (?:additional )?(?:(?!(?:of|is|on|in|when|encased)\b)[\w\']+ )*?[\w\']+)(?= (?:of|is|on|in|when|encased)\b|,|$)( is\b)?', re.I)


@functools.lru_cache(None)
def counted(sid):
    """세는 옵션이면 (한국어 글, 영어 복수 글), 수의 자리는 #. 아니면 None"""
    k, e = table().get(sid) or (None, None)
    if not k or not e or '#' in k + e or re.findall(r'\d+(?:\.\d+)?', k) != ['1'] or not _ONE.search(k) or not _MORE.search(e):
        return None
    return _ONE.sub('#', k), _plurals().get((key(sid), e)) or _THINGS.sub(lambda m: _plural(m[1]) + (' are' if m[2] else ''), _MORE.sub('#', e, count=1), count=1)


def _plural(s):
    return s[:-1] + 'ies' if re.search('[^aeiou]y$', s) else s + 'es' if re.search('(?:s|x|ch|sh)$', s) else s + 's'


@functools.lru_cache(None)
def _plurals():
    """{(옵션, 하나일 때의 글): 여럿일 때의 글}. PoB가 읽는 문구 자료에서. 거기 없는 것은 counted가 짓는다"""
    one, many = [], {}
    for rows in store.load('phrases.json').values() if store.have('phrases.json') else ():
        for f, h, _ in rows:
            if h and '{' not in f:
                one.append((f'stat_{h}', f))
            elif h and f.count('{') == 1 and '{0} ' in f:
                many.setdefault(f'stat_{h}', f.replace('{0}', '#'))
    return {(s, f): many[s] for s, f in one if s in many}


@functools.lru_cache(None)
def _same_ko():
    """{(종류, 한국어 글): 번호들}. 수의 자리를 #으로 본 글이 같으면 복사한 글로는 못 가른다. 표에서 앞선 것을 쓴다"""
    out = {}
    for sid in table():
        if ko(sid):
            out.setdefault((sid.split('.')[0], _bare(ko(sid))), []).append(sid)
    return out


def _texts(sid, lang):
    """그 말로 적히는 글들. 세는 옵션은 수가 든 글이 먼저고, 영어는 하나일 때의 글도 있다"""
    row, c = table().get(sid) or (None, None), counted(sid)
    return [_bare(t) for t in ((c[0],) if c and not lang else (c[1], row[1]) if c else (row[lang],)) if t]


def plain(line):
    """게임 글의 표시([Key|보이는 글], 굴림 범위, 변경 불가)를 걷는다"""
    line = _MARK.sub(lambda m: m[2] or m[3], line)
    return _RANGE.sub('', line).replace(' — 변경이 불가능한 값', '').replace(' — Unscalable Value', '').strip()


def _bare(text):
    """거래소가 가르려고 덧붙인 말을 뗀다. 게임의 글에는 없다"""
    return re.sub(r' ?\((?:특정|Local|골드 더미)\)', '', text).strip()


@functools.lru_cache(None)
def _rx(text):
    return re.compile('^' + NUM.join(re.escape(p) for p in text.split('#')) + '$')


@functools.lru_cache(None)
def _index(lang):
    """{(종류, 수를 지운 문구): [(문구, 번호들, 반대말인가)]}. 문구가 같은 번호는 한 묶음이다"""
    groups = {}
    for sid, row in table().items():
        kind = sid.split('.')[0]
        for t in _texts(sid, lang) if kind in KINDS else ():
            groups.setdefault((kind, t), {}).update(dict.fromkeys(_same_ko()[kind, _bare(ko(sid))] if counted(sid) else [sid]))
    out = {}
    for (kind, text), ids in groups.items():
        out.setdefault((kind, _KEY.sub('#', text)), []).append((text, tuple(ids), False))
    for (kind, text), ids in groups.items():
        for a, b in FLIPS:
            if a in text:
                t = text.replace(a, b)
                out.setdefault((kind, _KEY.sub('#', t)), []).append((t, tuple(ids), True))
                break
    return out


def choose(ids, category):
    """문구가 같은 번호 가운데 그 부위의 것을 앞으로"""
    if len(ids) == 1:
        return ids
    fam = (category or '').split('.')[0]
    loc = [i for i in ids if '(Local)' in (en(i) or '')]
    if loc:
        words = (en(loc[0]) or '').replace(' (Local)', '')
        own = category != 'armour.quiver' and any(w in words for w in LOCAL.get(fam, ()))
        ids = tuple(loc if own else [i for i in ids if i not in loc]) or ids
    first = store.hand('stat_twins.json').get('|'.join(sorted(ids)), {}).get(fam)
    return (first, *(i for i in ids if i != first)) if first in ids else tuple(ids)


def _read(m, ids):
    """줄에 적힌 수. 세는 옵션의 하나일 때의 글("an additional bolt")은 1이다"""
    return m.groups() or (('1',) if any(map(counted, ids)) else ())


def match(line, category=None, kinds=KINDS):
    """옵션 한 줄 -> Hit | None. 종류는 kinds의 차례로 찾는다"""
    lang = 0 if re.search('[가-힣]', line) else 1
    k = _KEY.sub('#', line)
    for kind in kinds:
        for text, ids, neg in _index(lang).get((kind, k), ()):
            m = _rx(text).match(line)
            if m:
                return Hit(choose(ids, category), kind, _read(m, ids), neg)
    if lang:                    # PoB는 수에 맞춰 복수로 적기도 한다("2 Charm Slots")
        for kind in kinds:
            for text, ids, neg in _loose().get((kind, _PLURAL.sub('', k)), ()):
                m = _rx(_PLURAL.sub('', text)).match(_PLURAL.sub('', line))
                if m:
                    return Hit(choose(ids, category), kind, _read(m, ids), neg)
    return None


def fits(sid, line):
    """줄이 그 번호의 문구와 맞으면 Hit, 아니면 None"""
    texts = _texts(sid, 0 if re.search('[가-힣]', line) else 1) or ['']
    for t, neg in [(t, False) for t in texts] + [(texts[0].replace(a, b), True) for a, b in FLIPS if a in texts[0]][:1]:
        m = _rx(t).match(line)
        if m:
            return Hit((sid,), sid.split('.')[0], _read(m, (sid,)), neg)
    return None


def known(sid, line):
    """번호를 아는 줄(거래소 매물) -> Hit. 문구의 어느 수가 값인지는 표의 문구로 안다"""
    if hit := fits(sid, line):
        return hit
    text = (_texts(sid, 0 if re.search('[가-힣]', line) else 1) or [''])[0]
    a ={w for p in FLIPS for w in p if w in line} - {w for p in FLIPS for w in p if w in text}
    return Hit((sid,), sid.split('.')[0], tuple(re.findall(NUM, line)), bool(a & {'감소', '감폭', 'reduced', 'less'}))


def as_kind(hit, kind):
    """고정 옵션은 번호도 implicit으로 바꾼다. 분열·훼손·제작은 explicit 번호 그대로다"""
    ids = tuple(i for i in ('implicit.' + key(x) for x in hit.ids) if i in table()) if kind == 'implicit' else ()
    return replace(hit, ids=ids or hit.ids, kind=kind)


def write(hit, lang):
    """Hit -> 그 말의 줄(0 한국어, 1 영어) | None. 줄에 적힌 부호와 자릿수를 지킨다"""
    text = (table().get(hit.id) or (None, None))[lang]
    if not text:
        return None
    toks = hit.tokens
    if counted(hit.id) and toks and float(toks[0]) != 1:
        text = counted(hit.id)[lang]
    text = _bare(text)
    if hit.neg:
        toks = [t.lstrip('+-') for t in toks]
        text = next((text.replace(a, b) for a, b in FLIPS if a in text), text)
    parts, out = text.split('#'), ''
    for i, p in enumerate(parts[:-1]):
        t = toks[i] if i < len(toks) else '0'
        if p[-1:] in ('+', '-'):
            p, t = p[:-1], t if t[:1] in '+-' else '+' + t
        out += p + t
    return out + parts[-1]


_PLURAL = re.compile(r'(?<=[a-z])s\b')


@functools.lru_cache(None)
def _loose():
    out = {}
    for (kind, k), rows in _index(1).items():
        out.setdefault((kind, _PLURAL.sub('', k)), []).extend(rows)
    return out


# ---------- 문구의 틀(phrases.json). 거래소에 없는 옵션까지 PoB의 문구 자료로 읽는다. {0}은 수, <>는 이름이 들어가는 빈칸이다

_HOLE = re.compile(r'\{(\d*)(?::([+-]?)d?(%?))?\}')
_SPOT = re.compile(r'(\+?\{\d+\}|<>)')
_SHAPE = re.compile(r'[+-]?(?:\{\d+\}|\d+(?:\.\d+)?)')
# 앞에 붙는 말은 문구 자료에 따로 없다. 붙은 채로 별개의 문구이고, 주얼의 것은 그 주얼에만 듣는다
_LEADS = (('Bonded: ', None), ('Notable Passive Skills in Radius also grant ', 'local_jewel_mod_stats_added_to_notable_passives'), ('Small Passive Skills in Radius also grant ', 'local_jewel_mod_stats_added_to_small_passives'))


def form(text, named=()):
    """PoB의 문구 -> 틀. 빈칸의 번호는 글에 나오는 차례로 다시 매긴다"""
    seen = {}

    def one(m):
        n = m[1] or '0'
        return '<>' if int(n) in named else ('+' if m[2] == '+' else '') + '{%d}' % seen.setdefault(n, len(seen)) + (m[3] or '')
    return _HOLE.sub(one, text.replace('\\n', '\n').replace('%%', '%')).strip()


def shape(text):
    """수를 지운 글. 틀과 줄이 같은 열쇠가 된다. 이름이 들어가는 틀은 따로 모은다"""
    return '<>' if '<>' in text else _SHAPE.sub('#', text).lower()


@functools.lru_cache(None)
def _form_rx(f, exact):
    """exact = 대소문자와 +까지 같아야 한다"""
    out, seen = '', set()
    for p in _SPOT.split(f):
        num = r'[+-]\d+(?:\.\d+)?' if exact and p[:1] == '+' else r'[+-]?\d+(?:\.\d+)?'
        out += '(?P<name>.+)' if p == '<>' else re.escape(p) if not _SPOT.fullmatch(p) else num if p[-2] in seen else f'(?P<n{p[-2]}>{num})'
        seen |= {p[-2]} if _SPOT.fullmatch(p) and p != '<>' else set()
    return re.compile(out, 0 if exact else re.I)


def fit(line, f, exact=False):
    """줄이 이 틀이면 (이름을 채운 틀, 수들, 수마다 줄에서 끝나는 자리). 아니면 None"""
    m = _form_rx(f, exact).fullmatch(line)
    if not m:
        return None
    ns = sorted(k for k in m.groupdict() if k != 'name')
    return f.replace('<>', m['name']) if '<>' in f else f, tuple(float(m[k]) for k in ns), tuple(m.end(k) for k in ns)


def phrases(line):
    """영어 줄에 맞는 틀들 [(틀, 수들, 자리들, 해시 | None, 내부 이름들)]. 대소문자까지 같은 틀이 있으면 그것만, 글에 박힌 수가 많은 것부터"""
    lead, own = next((x for x in _LEADS if line.startswith(x[0])), ('', None))
    rest, rows = line[len(lead):], store.load('phrases.json')
    got = [(lead + g[0], g[1], tuple(e + len(lead) for e in g[2]), None if lead else h, (*stats, *([own] if own else [])), bool(fit(rest, f, True))) for k in (shape(rest), '<>') for f, h, stats in rows.get(k, ()) for g in [fit(rest, f)] if g]
    got = [g[:5] for g in got if g[5] or not any(x[5] for x in got)]
    return sorted(got, key=lambda g: ('<>' in g[0], len(g[1])))


def korean(line, found):
    """phrases가 찾은 틀 하나의 한국어 틀. 거래소에 없거나 수의 자리를 못 맞추면 None"""
    f, values, ends, h, _ = found
    ids = [f'{k}.stat_{h}' for k in KINDS] if h else []
    if not any(ko(i) for i in ids):
        ids = [i for hit in [match(line)] if hit for i in hit.ids]
    for sid in ids:
        if counted(sid) and len(values) < 2 and any(re.fullmatch(_rx(t).pattern, line, re.I) for t in _texts(sid, 1)):
            return _bare(ko(sid)).replace('#', '{0}' if values else '1')
        text, said = ko(sid), _bare(en(sid) or '')
        for a, b in (('', ''), *(x for x in FLIPS if x[0] in said)) if text else ():
            m = re.fullmatch(NUM.join(map(re.escape, said.replace(a, b, 1).split('#') if a else said.split('#'))), line, re.I)
            if not m:
                continue
            text = _bare(text)
            if a:
                x, y = next(((x, y) for x, y in FLIPS if x in text), ('', ''))
                text = text.replace(x, y, 1) if x else ''
            spots = [('+' if m[i][:1] == '+' else '') + '{%d}' % ends.index(m.end(i)) if m.end(i) in ends else m[i] for i in range(1, m.re.groups + 1)]
            if not text or text.count('#') != len(spots) or len({s.lstrip('+') for s in spots if '{' in s}) < len(values):
                break
            parts = text.split('#')
            return ''.join(p + s for p, s in zip(parts, [*spots, '']))
    return None


def fill(f, values):
    """틀의 빈칸에 글을 넣는다. 음수면 앞의 +를 뗀다"""
    return re.sub(r'(\+?)\{(\d+)\}', lambda m: (m[1] if values[int(m[2])][:1] != '-' else '') + values[int(m[2])].lstrip('+'), f)


# ---------- 분류(사용자 12-28). 나누는 기준은 아래 표들뿐이다. 어디에도 안 걸린 줄은 '분류 안 됨'이고, 뜻이 애매한 것은 거기에 둔다

SORTS = ('공격', '방어', '회복', '생명력·자원', '상태 이상', '그 밖')
UNSORTED = '분류 안 됨'
# 이름표(PoB의 modTags) -> 분류. 혼자서 하나로 정해지는 것만. life, fire, attack, speed, defences처럼 여러 분류에 걸치는 것은 낱말로 넘긴다
TAG_SORT = {'resistance': '방어', 'block': '방어', 'critical': '공격', 'attribute': '그 밖', 'minion': '그 밖', 'drop': '그 밖', 'flask': '회복'}
# 이름표에는 조건과 상대도 섞여 있다("막을 때 생명력 획득"이 block). 이런 말이 있는 글은 이름표를 안 믿고 낱말로 본다
TAG_DOUBT = re.compile(r'\b(?:when|while|if|on|with|against|per (?!use)|during|take|instead|transformed|for each|enem(?:y|ies)|allies|nearby|passives|penetrates?)\b', re.I)
# 낱말을 찾기 전에 차례로 고치는 말. (이런 말, 바꿀 말). 조건과 견주는 값과 낱말만 같은 다른 것은 떼고, 방어도나 저항이 들었어도 방어가 아닌 것은 〈이름〉으로 바꾼다
ASIDE = tuple((re.compile(x, re.I), f' {y} ') for x, y in (
    (r'\bwhen hit(?= recouped)|^(?:when|while|after|if) [^,]*,|\bwithin radius of .*?(?=\bhave\b)|\bagainst targets [^,]*?(?=\bbreak\b)', ''),
    (r'\b(?:when|while|after|during|against (?!you have)|within|equal to|based on|instead of|modified by|for each|if (?!possible|you would)|per (?!second)|on (?!you\b|enemies to\b))\b.*', ''),
    (r'\bwith (?:hits|attacks|maces|critical hits|two[- ]handed)\b.*', ''),
    (r'\bcooldown recovery(?: rate)?|\bcooldown does not recover|\bspirit of the \w+|\b(?:surrounded|presence) area of effect|\bof maximum life as\b|\bnon-ailment\b', ''),
    (r'\b(?:normal |equipped )?body armour(?: grants)?\b|\bfrom armour\b|\bconsumes? fully broken armour\b|^wall segments have .*', ''),
    (r'\bbreak(?:s|ing)?\b.*\barmour\b|\barmour (?:break|broken)\b|\bsundered armour\b|\bfully broken armour(?: you inflict also increases .*)?', '〈방어구 파괴〉'),
    (r'^(?:\w+ )?enemies\b.*\bhave\b.*\bresistances?\b.*|^enemies in your \w+ resist .*|\benemy monster .*\bresistances?\b|\bresistances? of enemies\b', '〈적 저항〉'),
    (r'.*\bdamage (?:from hits )?(?:is )?taken (?:as|from)\b.*', '〈피해 전환〉'),
    (r'\benergy shield recharge(?: rate)?', '〈보호막 재충전〉'),
    (r'\bdamage prevented\b|\btake [\d.]+%? .*\bdamage\b', '')))
# 낱말 -> 분류(자리는 전략 담당이 12-28에 정함). 영어 원문에서 본다. 뒤의 것은 이 말이 있으면 그 분류가 아니라는 뜻
WORD_SORT = (
    ('공격', r'damage|\bthorns\b|\bcritical\b|\bpenetrat|\battack speed|\bskill speed|\barea of effect|\bradius (?:is|are)\b|\bbase radius|\bstrike range|\bexplosion length',
     r'damage taken|damage reduction|appl(?:y|ies) to|contributes? to|\bextra damage from critical|damage of enemies hitting you|\bagainst you\b|\bleech|\brecoup'),
    ('공격', r'〈방어구 파괴〉|〈적 저항〉|\bexposure\b|\baccuracy\b|\bevaded\b|\bcast speed|\bcrush|\baftershock', None),
    ('방어', r'\barmour\b|\bblock chance|\bchance to block|\bresistances?\b|damage reduction|(?:less|reduced) [\w ]*damage taken|\brunic ward|\bextra damage from critical|damage of enemies hitting you|\bhits against you have\b', r'\bpenetrat|\bcosts?\b'),
    ('방어', r'〈피해 전환〉|\bevasion\b|\bevade\b|\bdeflect|\benergy shield\b', None),
    ('회복', r'〈보호막 재충전〉|\brecover|\bregenerat|\bleech|\brecoup|\bflasks?\b|\b(?:gain|grants?) [\d.]+ (?:life|mana)\b|\blife gained\b', None),
    ('생명력·자원', r'(?:\bto|increased|reduced|more|less|[\d.]+) maximum (?:life|mana)\b|\bspirit\b|\brage\b|\bglory\b|\bcosts?\b|\breserv|\byou have no mana', r'\bevery (?:[\d.]+ )?rage\b|^consuming |^enemies '),
    ('상태 이상', r'\bstun|\bdaze|\bignit|\bflammability|\bbleed|\bpoison|\bfreez|\bfrozen|\bchill|\bshock(?!wave)|\belectrocut|\bailment|\bimmun|\bunaffected|\bslow(?:s|ed|ing)?\b', None),
    ('그 밖', r'\bmovement (?:speed|penalt)|\bto (?:strength|dexterity|intelligence|all attributes|any attribute)\b|(?:increased|reduced) (?:strength|dexterity|intelligence|attributes)\b|\blevel of\b|\brarity of items|\bminions?\b', None))
_WORD_SORT = tuple((k, re.compile(a, re.I), re.compile(b, re.I) if b else None) for k, a, b in WORD_SORT)


def sorts(line, tags=()):
    """영어 줄(과 그 옵션의 이름표) -> 분류들. ()이면 분류 안 됨. 소환수의 것은 무엇이든 '그 밖'이다"""
    if re.match(r'Allocates |Grants Skill: |Legacy of ', line):      # 이름뿐인 줄. 유산은 legacy의 효과 문구로 나눈다
        return ()
    line = re.sub(r'^Bonded: ', '', line)
    got = {TAG_SORT[t] for t in tags if t in TAG_SORT} if not TAG_DOUBT.search(line) else set()
    if 'minion' in tags and got or re.search(r'\bminions?\b', line, re.I):
        return ('그 밖',)
    for part in re.split(r'\n\s*(?=[A-Z])', line) if not got else ():      # 줄이 바뀌고 대문자로 시작하면 새 문장이다
        part = part.replace('\n', ' ')
        for x, y in ASIDE:
            part = x.sub(y, part).strip()
        got |= {k for k, yes, no in _WORD_SORT if yes.search(part) and not (no and no.search(part))}
    return tuple(k for k in SORTS if k in got)


def legacy(line):
    """마법사의 유산의 효과 문구. 유산이 아니거나 PoB에 없으면 None"""
    return store.load('legacies.json').get(line)


def affinity(line):
    """친화를 주는 줄 -> (세는 이름표, 효과들). i번째 효과는 그 이름표의 장비가 i개면 켜진다. 빈 글은 효과가 없는 차례다. 아니면 None"""
    m = re.fullmatch(r'grants (.+ affinity)', line.lower())
    return store.load('affinities.json').get(m[1]) if m else None


def twins(stat):
    """한국어 글이 같은 옵션들 [(옵션, 영어 글)]. 자기도 들어 있다. '할당 복수'는 Revenge와 Vengeance 둘이고, 게임에서 복사한 글로는 어느 것인지 모른다"""
    kind = next((k for k in KINDS if f'{k}.{stat}' in table()), None)
    mine = ko(f'{kind}.{stat}') if kind else None
    return tuple((key(sid), row[1]) for sid, row in table().items() if mine and row[0] == mine and sid.startswith(kind + '.')) or ((stat, None),)
