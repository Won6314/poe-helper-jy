"""이름의 짝. 한국어, 영어, 닌자 이름 어느 것으로도 같은 것을 찾는다."""
import functools, re

from app.base import ToolError
from app.contracts import NameRow

from . import store


def flat(s):
    return re.sub(r'[^0-9a-z가-힣]', '', s.lower())


@functools.lru_cache(None)
def _bases():
    rows = store.load('bases.json')
    return {b['ko']: b for b in rows}, {b['en']: b for b in rows}, sorted((b['ko'] for b in rows), key=len, reverse=True), sorted((b['en'] for b in rows), key=len, reverse=True)


def base_en(en):
    """영어 베이스 -> 표의 줄 | None. 룬벼림, 룬숙련은 표에 없으면 떼고 찾는다"""
    t = _bases()[1]
    return t.get(en) or t.get(re.sub(r'^(Runeforged|Runemastered) ', '', en or ''))


def base(text):
    """한국어나 영어 글 -> 베이스의 줄 | None. 마법 아이템의 이름처럼 섞여 있어도 찾는다(긴 이름 먼저)"""
    if not text:
        return None
    by_ko, by_en, ko, en = _bases()
    if text in by_ko or text in by_en:
        return by_ko.get(text) or by_en[text]
    return next((by_ko[k] for k in ko if k in text), None) if re.search('[가-힣]', text) else next((by_en[k] for k in en if re.search(rf'\b{re.escape(k)}\b', text)), None)


@functools.lru_cache(None)
def _trade_types():
    return sorted(store.load('trade_types.json'), key=len, reverse=True)


def trade_type(text):
    """글에 든 가장 긴 거래소 품목 이름 | None. 베이스 표에 없는 경로석, 서판, 유물에 쓴다"""
    return next((t for t in _trade_types() if t in (text or '')), None)


@functools.lru_cache(None)
def _trade_ko():
    out = {}
    for ko, (_, ens) in store.load('trade_types.json').items():
        for en in ens:
            out.setdefault(en, []).append(ko)
    return out


def trade_ko(en):
    """거래소 품목의 영어 이름 -> 한국어. 글자가 똑같고 짝이 하나일 때만. 아니면 None"""
    kos = _trade_ko().get(en, ())
    return kos[0] if len(kos) == 1 else None


def bases(category: str) -> list[str]:
    """그 부위의 한국어 베이스"""
    out = [b['ko'] for b in store.load('bases.json') if b['category'] == category]
    if not out:
        raise ToolError('not_found', f"그런 부위가 없다: {category}. 있는 것: {', '.join(sorted({b['category'] for b in store.load('bases.json') if b['category']}))}")
    return out


@functools.lru_cache(None)
def rows():
    """화폐와 재료, 혈통 젬, 고유의 이름"""
    out = [NameRow(i, r['ko'], r['en'] or i, r['group'], None) for f in ('static.json', 'lineage.json') for i, r in store.load(f).items() if r.get('ko')]
    out += [NameRow(en, ko, en, 'Class', None) for en, ko in store.load('classes.json').items()]
    return tuple(dict.fromkeys(out)) + tuple(NameRow(en, ko, en, 'Unique', None) for ko, en in store.load('unique_names.json').items())


@functools.lru_cache(None)
def _index():
    out = {}
    for r in rows():
        for t in (r.id, r.ko, r.en):
            out.setdefault(flat(t), r)
    return out


def name(text: str) -> NameRow | None:
    return _index().get(flat(text))


@functools.lru_cache(None)
def runeshape():
    """룬형태 보상을 화면에 보이는 글 그대로, 수량마다 한 줄"""
    return tuple(NameRow(r['id'], r['ko'], r['en'], 'Runeshape', r['count']) for r in store.load('runeshape.json').get('rows', ()))


def names(group: str) -> list[NameRow]:
    out = [r for r in rows() if r.group == group] if group != 'Runeshape' else list(runeshape())
    if not out:
        raise ToolError('not_found', f"그런 묶음이 없다: {group}. 있는 것: {', '.join(sorted({r.group for r in rows()} | {'Runeshape'}))}")
    return out


def _rare_words():
    t = store.load('rare_names.json') if store.have('rare_names.json') else {}
    return t.get('first', {}), t.get('last', {})


def rare(en):
    """레어의 영어 이름 -> 한국어. 모르는 낱말이거나 표가 없으면 영어 그대로. 뒷말은 앞 칸까지 든 글이다('시신의' + ' 손가락', '휴거' + '불꽃'). 장부가 이 이름으로 매물을 잇는다"""
    first, _, last = (en or '').partition(' ')
    a, b = (t.get(w) for t, w in zip(_rare_words(), (first, last)))
    return a + b if a and b else en


def english(ko: str) -> tuple[str, ...]:
    """거래소의 품목(베이스, 서판, 젬, 재료), 고유, 레어의 한국어 이름 -> 영어 이름들. 모르면 빈 묶음. 한국어 하나에 영어가 여럿이면 모두 준다(유물 = Remains, Remnant, Relic)"""
    if ens := (store.load('trade_types.json').get(ko) or (None, ()))[1]:
        return tuple(ens)
    if b := _bases()[0].get(ko):
        return (b['en'],)
    if ens := dict.fromkeys(r.en for r in rows() if r.ko == ko and r.group != 'Class'):
        return tuple(ens)
    first, last = _rare_words()
    return tuple(f'{a} {b}' for a, x in first.items() if ko.startswith(x) for b, y in last.items() if x + y == ko)


def unique_ko(en):
    r = name(en)
    return r.ko if r and r.group == 'Unique' else en


def near(text, among, n=3):
    import difflib
    keys = {flat(x): x for x in among}
    return [keys[k] for k in difflib.get_close_matches(flat(text), keys, n, 0.5)]
