"""줄임말과 목표의 글을 거래소 조건으로 푼다. 문법은 설계 5.3 끝: 낱말은 '줄임말[수][~수]'이거나 '줄임말@옵션레벨'이고, 띄어쓰기가 든 말은 따옴표로 묶는다."""
import functools, json, re, shlex

from app import base
from app.base import ToolError
from app.contracts import StatName, StatNeed

from . import naming, pool, option, store

WORDS = 'my_words.json'      # 함께 쓰는 줄임말은 hand에, poe data word로 더한 것은 설정 폴더에 있다
KIND = {'분열': 'fractured', '훼손': 'desecrated', '제작': 'crafted', '고정': 'implicit', '타락': 'enchant', '인챈트': 'enchant', '룬': 'rune'}
KIND_KO = {'explicit': '', 'pseudo': '합계', 'skill': '주는 스킬', 'sanctum': '성역', 'fractured': '분열', 'desecrated': '훼손', 'crafted': '제작', 'implicit': '고정', 'enchant': '인챈트', 'rune': '룬'}
_ID = r'(?:[a-z]+\.stat_\d+(?:\|\d+)?|skill\.\w+|pseudo\.\w+)'
_SHOW = 15


def _mine():
    try:
        with open(base.settings(WORDS), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


@functools.lru_cache(None)
def _words():
    return {**store.hand(WORDS), **_mine()}


class _Many(Exception):
    """맞는 옵션이 여럿. args[0] = {번호: 부호}"""


@functools.lru_cache(None)
def _index():
    """{띄어쓰기와 기호를 뺀 문구: [번호…]}. PoB의 거래소 표에 있는 옵션만"""
    out = {}
    for sid, (ko, en) in option.table().items():
        for t in {naming.flat(en or ''), naming.flat(ko or '')} - {''} if en else ():
            out.setdefault(t, []).append(sid)
    more = {}
    for sid in filter(option.counted, option.table()):      # 세는 옵션은 수를 뺀 문구로도 찾는다("볼트2개추가장전"). 본디 #으로 적힌 같은 문구의 옵션이 있으면 그것의 말이다
        for t in {*map(naming.flat, option.counted(sid))} - set(out):
            more.setdefault(t, []).append(sid)
    return {**out, **more}


def _flips(k):
    return [k.replace(a, b, 1) for a, b in option.FLIPS if a in k]


def _lookup(phrase):
    """문구 -> (번호, 부호) | None. 부호 -1은 거래소에 반대말로만 있어 음수로 찾는다는 뜻이다"""
    index, k = _index(), naming.flat(phrase)
    if not k:
        return None

    def exact(k, kind=None):
        for sign, ks in ((1, [k]), (-1, _flips(k))):
            ids = list(dict.fromkeys(i for x in ks for i in index.get(x, ()) if not kind or i.split('.')[0] == kind))
            if len(ids) > 1:
                raise _Many({i: sign for i in ids})
            if ids:
                return ids[0], sign
    hit = exact(k, 'explicit')                              # 분열·훼손·제작 옵션도 explicit 번호로 찾아진다
    for w, kind in KIND.items():                            # '고정화염저항'처럼 앞에 종류를 붙인 것
        hit = hit or k.startswith(w) and exact(k[len(w):], kind)
    hit = hit or exact(k)
    if hit:
        return hit
    back, texts = _flips(k), sorted(index, key=len)         # 문구의 한 부분만 적은 것
    part = {**{i: -1 for t in texts if any(b in t for b in back) for i in index[t]}, **{i: 1 for t in texts if k in t for i in index[t]}}
    part = {i: s for i, s in part.items() if i.startswith('explicit.')} or part
    if len(part) > 1:
        raise _Many(dict(sorted(part.items(), key=lambda x: (-x[1], len(say(x[0]))))))
    return next(iter(part.items()), None)


def say(sid):
    kind = KIND_KO.get(sid.split('.')[0], sid.split('.')[0])
    return ' '.join(((f'[{kind}] ' if kind else '') + (option.ko(sid) or option.en(sid) or sid)).split())


def _resolve(word):
    mine = _words()
    if re.fullmatch(_ID, word):
        return (word, 1) if option.en(word) else None
    if word in mine:
        return (mine[word], 1) if re.fullmatch(_ID, mine[word]) else _lookup(mine[word])
    kind = {'분열': 'fractured', '훼손': 'desecrated', '제작': 'crafted'}.get(word[:2])
    if kind and str(mine.get(word[2:], '')).startswith('explicit.'):
        sid = mine[word[2:]].replace('explicit', kind)
        if option.en(sid):
            return sid, 1
    if word.startswith('부여'):                             # 아이템이 주는 스킬: 부여닻낙하20
        for t, ids in _index().items():
            if re.sub('^(?:스킬부여레벨|grantsskilllevel)', '', t) == naming.flat(word[2:]):
                for i in ids:
                    if i.startswith('skill.'):
                        return i, 1
    if word.startswith('할당'):                             # 바른 노드는 인챈트 자리에 적힌다
        ids = [i.replace('explicit.', 'enchant.') for i in _index().get(naming.flat(word), ()) if i.startswith('explicit.stat_2954116742|')]
        if len(ids) > 1:
            raise _Many({i: 1 for i in ids})
        if ids:
            return ids[0], 1
    return _lookup(word)


@functools.lru_cache(None)
def _my_word():
    out = {}
    for w, sid in _words().items():
        out.setdefault(sid, w)
    return out


def _name(sid):
    return StatName(sid, option.ko(sid) or option.en(sid), option.en(sid) or '', _my_word().get(sid))


def stats(word: str) -> list[StatName]:
    """줄임말이나 문구 -> 맞는 옵션들. 하나면 정해진 것"""
    try:
        r = _resolve(word.strip())
    except _Many as e:
        return [_name(i) for i in e.args[0]]
    if not r:
        raise ToolError('not_found', _unknown(word))
    return [_name(r[0])]


def _unknown(word):
    late = next((s for s, (ko, en) in option.table().items() if not en and ko and naming.flat(ko) == naming.flat(word)), None)
    if late:
        return f'{word}: PoB의 거래소 표에 아직 없는 옵션이다. PoB를 올리면 찾을 수 있다'
    close = naming.near(word, list(_words()) + [option.ko(i) for i in option.table() if option.ko(i) and option.en(i)])
    return f"모르는 줄임말: {word}" + (f". 비슷한 것: {' / '.join(' '.join(c.split()) for c in close)}" if close else '')


def _reads(w):
    """낱말을 읽는 방법들 [(이름, 최소, 최대)]. 수는 끝에 붙이고, 게임 문구를 그대로 적은 것은 가운데의 수가 값이다"""
    m = re.fullmatch(rf'({_ID})(?::(\d+(?:\.\d+)?)?(?:~(\d+(?:\.\d+)?))?)?', w)
    if m:
        return [m.groups()]
    m = re.fullmatch(r'(.*?[^\d.~\s+-])\s*[+-]?(\d+(?:\.\d+)?)?%?(?:~(\d+(?:\.\d+)?)%?)?', w)
    if not m or not re.search('[a-zA-Z가-힣]', m[1]):
        return []
    return [m.groups()] + ([(w[:x.start()] + w[x.end():], x[1], None) for x in re.finditer(r'[+-]?(\d+(?:\.\d+)?)', w)] if not m[2] else [])


def _lowest(stat, level, bases):
    """옵션 레벨이 level 이상인 등급의 가장 낮은 값. 베이스가 여럿이면 가장 작은 쪽"""
    low = []
    for b in bases:
        info = naming.base(b)
        if not info:
            raise ToolError('bad_input', f'모르는 베이스: {b}')
        for mid in pool.on_base(pool.tag_sets(info['en'], info['category']))[0]['mods']:
            r = pool.row(mid)
            if stat in r[4] and r[2] >= level:
                low.append(pool.span(mid, stat)[0])
    return min(low, default=None)


def _need(w, bases):
    word, at, level = w.partition('@')
    if at and (not level.isdigit() or re.search(r'\d$', word)):
        raise ToolError('bad_input', f'{w}: @ 뒤에는 옵션 레벨만 적고 값과 함께 적지 않는다(예: 화염@60)')
    if at and not bases:
        raise ToolError('bad_input', f'{w}: 옵션 레벨로 적으면 베이스가 있어야 한다')
    many = None
    for name, lo, hi in _reads(word):
        try:
            r = _resolve(name)
        except _Many as e:
            many = many or e.args[0]
            continue
        if not r:
            continue
        sid, sign = r
        lo, hi = float(lo) if lo else None, float(hi) if hi else None
        if at:
            lo = _lowest(option.key(sid), int(level), bases)
            if lo is None:
                raise ToolError('not_found', f"{w}: {', '.join(bases)}에는 옵션 레벨 {level} 이상인 '{say(sid)}'이 없다")
        elif sign < 0:                                      # 20은 20% 이상 감소다
            lo, hi = -hi if hi is not None else None, -(lo if lo is not None else 1)
        return StatNeed(sid, lo, hi, w)
    if many:
        ids = list(many)
        raise ToolError('bad_input', f"'{w}'에 맞는 옵션이 {len(ids)}개다. 문구를 다 적거나 번호로 적는다: " + ' / '.join(f'{say(i)} ({i})' for i in ids[:_SHOW]) + (f' / 그 밖에 {len(ids) - _SHOW}개' if len(ids) > _SHOW else ''))
    raise ToolError('not_found', _unknown((_reads(word) or [(word,)])[0][0]))


def needs(text: str, bases: tuple[str, ...] = ()) -> tuple[StatNeed, ...]:
    try:
        words = shlex.split(text)
    except ValueError:
        raise ToolError('bad_input', f'따옴표가 안 닫혔다: {text}') from None
    return tuple(_need(w, bases) for w in words)


def add_word(word: str, stat: str) -> StatName:
    if re.search(r'[\d\s@~"\']', word) or not word:
        raise ToolError('bad_input', '줄임말에는 수, 빈칸, @, ~를 쓰지 않는다')
    if not re.fullmatch(_ID, stat) or not option.en(stat):
        raise ToolError('bad_input', f'거래소 옵션 번호가 아니다: {stat}')
    old = _words().get(word)
    if old and old != stat:
        raise ToolError('bad_input', f'{word}는 이미 {say(old) if re.fullmatch(_ID, old) else old}의 줄임말이다')
    if not old:
        base.write(base.settings(WORDS), json.dumps({**_mine(), word: stat}, ensure_ascii=False, indent=1))
        _words.cache_clear()
    _my_word.cache_clear()
    return StatName(stat, option.ko(stat) or option.en(stat), option.en(stat), word)
