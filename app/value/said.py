"""값을 본 검색을 사람이 읽는 글로. FindQuery를 글로 바꾸는 곳은 여기 하나다. 거래소에 묻지 않는다.

글은 ReadySearch.query.note에 줄로 넣어 보낸다. poe price와 창의 [최근 판정]은 그 줄을 그대로 보인다."""
import dataclasses, re

from app import gamedata
from app.base import ToolError
from app.contracts import PriceReport
from app.value.fit import affixes
from app.value.rare import DEFENCES, LOCAL_DEF, RES_SUM

RARITY = {'rare': '레어', 'magic': '마법', 'normal': '일반', 'unique': '고유', 'nonunique': '고유 아닌 것'}
PARTS = {'armour.helmet': '투구', 'armour.chest': '갑옷', 'armour.gloves': '장갑', 'armour.boots': '장화', 'armour.shield': '방패', 'armour.focus': '집중구', 'armour.quiver': '화살통', 'armour.buckler': '버클러',
         'accessory.belt': '허리띠', 'accessory.amulet': '목걸이', 'accessory.ring': '반지', 'jewel': '주얼', 'sanctum.relic': '유물', 'weapon.twomace': '양손 철퇴', 'weapon.twosword': '양손 검', 'weapon.twoaxe': '양손 도끼',
         'weapon.onemace': '한손 철퇴', 'weapon.onesword': '한손 검', 'weapon.oneaxe': '한손 도끼', 'weapon.bow': '활', 'weapon.crossbow': '쇠뇌', 'weapon.spear': '창', 'weapon.flail': '도리깨', 'weapon.claw': '클로',
         'weapon.dagger': '단검', 'weapon.warstaff': '육척봉', 'weapon.staff': '지팡이', 'weapon.wand': '마법봉', 'weapon.sceptre': '셉터', 'weapon.talisman': '부적', 'weapon.trap': '덫'}
WITHIN = {'1hour': '1시간', '3hours': '3시간', '12hours': '12시간', '1day': '하루', '3days': '3일', '1week': '1주', '2weeks': '2주', '1month': '한 달', '2months': '두 달'}
FLIP = {'증가': '감소', '감소': '증가', '증폭': '감폭', '감폭': '증폭'}


def _range(lo, hi, unit=''):
    if lo is None or hi is None:
        return f'{lo:g}{unit} 이상' if hi is None else f'{hi:g}{unit} 이하'
    return f'{lo:g}{unit}' if lo == hi else f'{lo:g}~{hi:g}{unit}'


def _stat(stat):
    """거래소의 문구 "생명력 최대치 +#" | None"""
    try:
        return ' '.join(gamedata.stats(stat)[0].ko.replace('(특정)', '').split())
    except (ToolError, AttributeError):
        return None


def _need(n):
    """StatNeed 하나. label은 복사한 줄이라 굴린 수치가 들어 있어, 거래소의 문구에 거는 수치를 넣는다"""
    text = None if '|' in n.stat else _stat(n.stat)
    lo, hi = n.min, n.max
    if lo is None and hi is None:
        return text or n.label
    if not text:
        return f'{n.label}(수치 {_range(lo, hi)})'
    if lo is None and hi <= 0 and (m := re.search(r'#% (증가|감소|증폭|감폭)', text)):      # 표의 문구와 반대말로 적힌 옵션은 값이 음수다
        text, lo, hi = text.replace(m[0], f'#% {FLIP[m[1]]}'), -hi, None
    if '#' not in text:             # '추가 1회 허용'처럼 표의 문구에 수가 1로 박힌 옵션
        text = re.sub(r'(?<![\d.])1(?=(개|회|번|마리|명))', '#', text, count=1)
    once = re.fullmatch(r'([^#]*#)(%|개|회|번|마리|명|초|미터|레벨)?((?:\s[^#]*)?)', text)
    if once:
        return f'{once[1][:-1]}{_range(lo, hi, once[2] or "")}{once[3]}'
    return f"{text}({'평균' if text.count('#') > 1 else '수치'} {_range(lo, hi)})"


def words(q) -> str:
    """넣은 조건. 값 보기가 쓰는 칸만 안다"""
    out = [q.unique, q.base, PARTS.get(q.category, q.category), RARITY.get(q.rarity)]
    out += [f'아이템 레벨 {_range(*q.ilvl)}'] if q.ilvl != (None, None) else []
    out += map(_need, q.need)
    out += [f"({' / '.join(map(_need, xs))}) 가운데 {n}개 이상" for n, xs in q.some]
    for low, xs in q.sums:
        res = {s.split('.', 1)[-1] for s, _ in xs} <= set(RES_SUM)
        out.append(f"{'원소 저항' if res else ' + '.join(_stat(s) or s for s, _ in xs)} 합 {low:g} 이상")
    out += [f'{k} {v:g} 이상' for k, v in q.props_min.items()]
    out += [f'홈 {q.sockets_min}개 이상'] if q.sockets_min else []
    out += [f'품질 {q.quality_min}% 이상'] if q.quality_min else []
    out += [] if q.corrupted is None else ['타락한 것' if q.corrupted else '타락 안 한 것']
    out += [f'{WITHIN[q.listed_within]} 안에 올린 것'] if q.listed_within else []
    return ' · '.join(filter(None, out))


def left(item, q) -> list[str]:
    """아이템에는 있는데 조건에 없는 옵션. 고정 옵션과 룬은 본디 조건에 안 넣으므로 세지 않는다"""
    used = {n.stat.split('.', 1)[-1] for n in (*q.need, *(x for _, xs in q.some for x in xs))} | {s.split('.', 1)[-1] for _, xs in q.sums for s, _ in xs}
    used |= LOCAL_DEF if set(q.props_min) & set(DEFENCES) else set()
    out = []
    for l in affixes(item):
        gone = [s for s, _ in l.stats if s not in used]
        if gone or not l.stats:
            text = ' '.join(l.text.split())
            out.append(text if len(gone) == len(l.stats) else f"{text}에서 {', '.join(_stat('explicit.' + s) or s for s in gone)}")
    return out


def told(rep: PriceReport, item, asked: bool) -> PriceReport:
    """검색마다 조건의 글과 단추의 이름을 넣는다. asked = 검색이 값을 보려던 것인가(거짓이면 검색 없이 정한 판정에 붙인 것)"""
    found = {e.search.url: e for e in reversed((rep.best, *rep.tried)) if e.search}
    spare = [u for u in found if not rep.best.search or u != rep.best.search.url][::-1]
    new = {}
    for u, e in found.items():
        s, count = e.search, ''
        if not asked or e.kind == 'table':          # 시세표로 본 값에 붙인 주소
            tag = '값을 본 검색 아님'
        elif e.kind == 'none' and s.expect is None:         # 물었으면 나온 수가 있다
            tag = '못 찾음'
        elif u not in spare:
            tag = '값의 근거' if spare and e.ex is not None else ''
        else:
            tag = '값에 안 쓴 검색' + (f' {spare.index(u) + 1}' if len(spare) > 1 else '')
            count = f', 이틀 안 매물 {e.n}개' if s.expect is not None else ''
        lines = [f"넣은 조건{f'({tag}{count})' if tag else ''}: {words(s.query)}"]
        lines += [f"뺀 옵션: {' · '.join(gone)}"] if (gone := left(item, s.query)) else []
        new[u] = dataclasses.replace(s, label=s.label + (f' · {tag}' if tag else ''), query=dataclasses.replace(s.query, note='\n'.join(lines)))
    put = lambda e: dataclasses.replace(e, search=new[e.search.url]) if e.search else e
    return dataclasses.replace(rep, best=put(rep.best), tried=tuple(map(put, rep.tried)))
