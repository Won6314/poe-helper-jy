"""필터의 글을 만든다. 파일도 바깥도 모른다.

만든 글 = 머리말 + T0 가드(NeverSink 구역을 원본 그대로 한 번 더) + 숨긴 고유 + 줍기 등급 블록 + NeverSink 원본 그대로.
게임은 먼저 걸리는 블록을 쓴다. 그래서 순서가 곧 뜻이다.
"""
import hashlib, itertools, re

from app.base import ToolError
from app.contracts import PickupRule

GUARD = ('0200', '0300', '0700')      # Exotic Bases · Exceptional Items · Economy Crafting Bases
JUNK = '{junk_uniques}'               # PickupTier.match에서 이 줄은 NeverSink의 최하위 고유 목록으로 바뀐다
GEAR = ('Amulets', 'Belts', 'Body Armours', 'Boots', 'Bows', 'Bucklers', 'Crest Shields', 'Crossbows', 'Daggers', 'Foci', 'Gloves', 'Helmets',
        'One Hand Maces', 'One Hand Swords', 'Quarterstaves', 'Quivers', 'Rings', 'Sceptres', 'Spears', 'Staves', 'Talismans', 'Targes',
        'Tower Shields', 'Traps', 'Two Hand Maces', 'Two Hand Swords', 'Wands')
OFF = {'small': ('작게', 'Show', ('SetFontSize 26', 'SetBorderColor 0 0 0 0', 'SetBackgroundColor 20 20 0 140', 'DisableDropSound True')),
       'hide': ('숨김', 'Hide', ('SetFontSize 18', 'SetBorderColor 0 0 0 0', 'SetBackgroundColor 20 20 0 0', 'DisableDropSound True'))}
JUNK_KNOWN = {'Rarity', 'BaseType', 'Class', 'Corrupted', 'TwiceCorrupted', 'AnyEnchantment', 'HasVaalUniqueMod', 'IsVaalUnique', 'Quality', 'Sockets'}


def _names(line):
    return re.findall(r'"([^"]+)"', line)


def _line(key, names):
    return f'{key} == ' + ' '.join(f'"{n}"' for n in names)


def _guard(text):
    """-> (구역의 글들, 문제들). 구역의 머리는 같은 번호의 마지막 줄이다(앞의 것은 목차)."""
    lines = text.splitlines(keepends=True)
    heads = [i for i, l in enumerate(lines) if l.startswith('# [[')]
    out, bad = [], []
    for sec in GUARD:
        mine = [i for i in heads if lines[i].startswith(f'# [[{sec}]]')]
        end = [j for j in heads if mine and j > mine[-1]]
        if not end:
            bad.append(f'가드 구역 [[{sec}]]이 없거나 끝을 모름')
            continue
        body = lines[mine[-1]:end[0]]
        if not any(re.match(r'#?(Show|Hide)\b', l) for l in body):      # 모두 주석인 것은 그 판이 고르지 않은 것이라 괜찮다
            bad.append(f'가드 구역 [[{sec}]]에 블록이 없음')
        out.append(''.join(body))
    return out, bad


def _junk(text):
    """NeverSink의 최하위 고유 블록을 조건 줄로 -> (줄들, 문제들).
    우리 블록이 원본보다 먼저 걸리므로, 원본이 그 앞에서 보여 주는 베이스와 종류는 뺀다. 값으로 갈리는 앞 블록(타락, 품질 …)은 등급의 조건이 막는다."""
    bases, classes, odd = set(), set(), set()
    for blk in re.split(r'\n(?=#?(?:Show|Hide)\b)', text):
        head, *rest = blk.splitlines()
        if not re.match(r'(Show|Hide)\b', head) or '$type->uniques ' not in head:
            continue
        cond = {}
        for l in itertools.takewhile(lambda l: l.strip() and not l.startswith('#'), rest):
            if not re.match(r'(Set|Play|Minimap|Disable|Enable|Custom)', l.split()[0]):
                cond[l.split()[0]] = l
        mine = _names(cond.get('BaseType', ''))
        if '$tier->hideable' in head:
            keep = [b for b in mine if b not in bases]
            if not keep or set(cond) != {'Rarity', 'BaseType'}:
                break
            return [_line('BaseType', keep), _line('Class', [c for c in GEAR if c not in classes])], [f'고유 블록에 모르는 조건: {k}' for k in sorted(odd)]
        odd |= set(cond) - JUNK_KNOWN
        bases |= set(mine)
        if set(cond) == {'Rarity', 'Class'}:
            classes |= set(_names(cond['Class']))
    return [], ['고유 최하위 블록($tier->hideable)을 읽지 못함']


def _words(line):
    """필터 한 줄의 낱말들 [(갈래, 낱말)]"""
    key, *rest = line.split()
    out = [('첫 낱말', key)] + [('비교 기호', t) for t in rest if re.fullmatch(r'[<>=!]+', t)]
    if key in ('MinimapIcon', 'PlayEffect'):
        out += [('모양', t) for t in rest if not re.fullmatch(r'-?\d+', t)]
    if key in ('Class', 'BaseType'):
        out += [(key, n) for n in _names(line)]
    return out


def _vocab(text):
    """NeverSink 원본에 실제로 나오는 낱말. 우리 블록은 이 안의 것만 쓴다."""
    lines = (l.split('#', 1)[0] for l in text.splitlines())
    return {w for l in lines if l.strip() for w in _words(l)}


def bases(text):
    """그 글에서 BaseType에 쓰는 이름들"""
    return {w for kind, w in _vocab(text) if kind == 'BaseType'}


def _plan(rule, stage):
    """등급마다 (상태, 저절로 꺼지기 바로 앞 지역 | None)"""
    off, later = rule.off[stage], [s for s in sorted(rule.off) if s > stage]
    out = {}
    for t in dict.fromkeys(x.tier for x in rule.tiers):
        if t in off:
            out[t] = ('끔', None)
        elif f'{t}-low' in off:
            out[t] = ('일부', None)
        else:
            out[t] = ('켬', next((rule.area_from[s] - 1 for s in later if t in rule.off[s] and rule.area_from.get(s)), None))
    return out


def _tier_blocks(rule, plan, junk, hidden):
    """[(제목, 'Show'|'Hide', 줄들)]. 등급마다 켬 블록 다음에 같은 조건의 끔 블록."""
    word, action, look = OFF[rule.off_look]

    def full(t, unique=junk):
        return [l for m in t.match for l in (unique if m == JUNK else [m])]
    out = []
    if hidden:      # 단계와 off_look에 상관없이 숨긴다. 최하위 고유와 같은 조건이라 타락, 바알, 품질 초과, 홈을 더한 것은 남는다
        src = next((t for t in rule.tiers if JUNK in t.match), None)
        if src is None:
            raise ToolError('bad_input', f'줍기 등급에 {JUNK} 블록이 없어 고유를 숨길 조건을 모릅니다', 'poe setting show pickup.tiers')
        out.append(('숨긴 고유 · 복사해 보니 싼 베이스', 'Hide', full(src, [_line('BaseType', sorted(hidden))]) + list(OFF['hide'][2])))
    for tier, group in itertools.groupby(rule.tiers, key=lambda t: t.tier):
        group = list(group)
        state, cap = plan[tier]
        for t in group if state != '끔' else ():
            only = [t.high_only] if state == '일부' else []
            title = f'{tier} · 켬 · {t.label}' + (f' · {t.high_only}만' if only else '') + (f' · 지역 ≤{cap}' if cap else '')
            out.append((title, 'Show', full(t) + only + ([f'AreaLevel <= {cap}'] if cap else []) + list(t.style)))
        out += [(f'{tier} · 끔({word}) · {t.label}', action, full(t) + list(look)) for t in group]
    return out


def _stage_line(rule, stage, plan):
    word, only, out = OFF[rule.off_look][0], {t.tier: t.high_only for t in rule.tiers}, ['T0 항상']
    for t, (state, cap) in plan.items():
        if state == '끔':
            out.append(f'{t} 끔({word})')
        elif state == '일부':
            out.append(f'{t} {only[t]}만 켬(나머지 {word})')
        else:
            out.append(f'{t} 켬' + (f'(지역 ≤{cap}, {cap + 1}+ 자동 끔)' if cap else ''))
    return f'단계 {stage} — ' + ' | '.join(out)


def render(raw: bytes, version: str, strictness: str, rule: PickupRule, stage: str, hidden, at: str, same_version: str = ""):
    """-> (필터의 글, {등급: 켬|일부|끔}). 모르는 것이 하나라도 있으면 만들지 않는다. hidden은 영어 베이스들이고, 게임에 있는 이름인지는 숨길 것을 고를 때(core._list) 이미 봤다.
    same_version은 같은 판의 모든 단계의 글. 단계마다 쓰는 낱말이 달라(5단계 파일에는 BaseArmour가 없다) 아는 낱말은 여기서도 모은다."""
    if stage not in rule.off:
        raise ToolError('bad_input', f'모르는 단계: {stage}. 쓸 수 있는 것: {", ".join(sorted(rule.off))}')
    text = raw.decode('utf-8')
    guard, bad = _guard(text)
    junk, odd = _junk(text)
    bad += odd
    vocab, plan, body = _vocab(text) | _vocab(same_version) | {('BaseType', b) for b in hidden}, _plan(rule, stage), []
    for title, action, lines in _tier_blocks(rule, plan, junk, hidden):
        bad += [f'NeverSink에 없는 {kind}: {w}' for l in [action] + lines for kind, w in _words(l) if (kind, w) not in vocab]
        body += [f'# [{title}]', action] + ['\t' + l for l in lines] + ['']
    if bad:
        raise ToolError('bad_input', '필터를 만들지 않았습니다. ' + ' / '.join(dict.fromkeys(bad)))
    head = [f'# poe2-helper 줍기 등급 묶음 ({at}, NeverSink {version} {strictness} md5 {hashlib.md5(raw).hexdigest()}) — 이 머리 블록만 우리 것, 아래는 원본 그대로',
            f'# {_stage_line(rule, stage, plan)}',
            '# === poe2-helper 시작 ===',
            '# --- T0 가드: NeverSink ' + ' · '.join(f'[[{s}]]' for s in GUARD) + ' 구역을 원본 그대로 한 번 더(우리 등급보다 먼저 걸리게) ---']
    out = '\n'.join(head) + '\n' + ''.join(guard) + '\n'.join(body + ['# === poe2-helper 끝 ===']) + '\n\n' + text
    return out, {'T0': '켬'} | {t: s for t, (s, _) in plan.items()}


def made_with(text: str) -> tuple[str, str, str, str]:
    """우리가 만든 필터의 머리말에서 (시각, 판, 엄격함, 단계)"""
    return re.match(r'# poe2-helper 줍기 등급 묶음 \((\S+), NeverSink (\S+) (\S+) md5 .*\n# 단계 (\S+)', text).groups()
