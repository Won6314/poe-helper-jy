"""룬형태 조합의 보상마다 시세를 붙인다. 화면을 읽고 순위를 매기는 일은 게임 PC가 한다."""
from app import gamedata, ninja
from app.contracts import RunePrices, RuneReward

SAME = 1.15                                 # 이름이 같은 것끼리 값이 이 배 안이면 한 값으로 본다
# 닌자가 값을 모르는 보상의 꼬리말
TAGS = {
    '아주 희귀한 고유 아이템': '초희귀 고유(대박)', '희귀한 고유 아이템': '희귀 고유(5룬)',
    '고유 허리띠': '도박(최대 404d)', '고유 마법봉': '도박(최대 194d)', '고유 갑옷': '도박(최대 53d+)', '고유 반지': '도박(최대 34d)', '고유 장신구': '도박(최대 34d)', '고유 장갑': '도박(최대 14d)',
    '고유 투구': '랜덤 고유(최대 7d)', '고유 검': '랜덤 고유(최대 5d)', '고유 활': '랜덤 고유(최대 4d)',
    **{f'고유 {k}': '랜덤 고유(대부분 1ex)' for k in ('목걸이', '장화', '방패', '양손 철퇴', '한손 철퇴', '석궁', '창', '지팡이', '육척봉', '셉터', '집중구', '화살통', '부적')},
    **{f'{k}의 은혜': '보스 은혜(10룬)' for k in ('메드베드', '우트레드', '보라나', '올로스')},
    '크릴슨의 만 열쇠': '크릴슨 열쇠(10룬)', '알두르의 영웅담': '알두르 영웅담(7룬)', '무작위 화폐 5개': '무작위 화폐×5', '베리시움 더미': '베리시움 더미',
    '스킬 레벨 20: 원통한 망자': 'L20젬 ~14 ex', '스킬 레벨 20: 칼날의 비': 'L20젬 ~4 ex', '스킬 레벨 20: 트리스켈리온의 폭포': 'L20젬 ~3 ex',
}
GEMS = {'스킬 레벨 20: ': 'L20젬 ~1~2 ex', '스킬: ': '젬 ~1 ex', '보조: ': '보조젬 ~1 ex'}


def _num(x):
    return f'{x:.0f}' if x >= 10 else f'{x:.2g}'


def _worth(text, ids, ex, gems):
    """(1개의 ex, 꼬리말). 값이 하나로 정해지지 않으면 None"""
    known = sorted(ex[i] for i in ids if i in ex)
    levels = [ex[r.id] for r in gems if r.ko.startswith(text + ' (') and r.id in ex]
    if not known and levels:
        return None, f'{_num(min(levels))}~{_num(max(levels))} ex · 레벨 모름'
    if not known:
        return None, TAGS.get(text) or next((t for head, t in GEMS.items() if text.startswith(head)), None)
    low, high = known[0], known[-1]
    if len(known) < len(ids):
        return None, f"{'~'.join(dict.fromkeys((_num(low), _num(high))))} ex, 일부는 값 모름(동명{len(ids)}종)"
    return (high, None) if high <= low * SAME else (None, f'{_num(low)}~{_num(high)} ex(동명{len(ids)}종)')


def priced(table) -> RunePrices:
    rewards, gems = {}, gamedata.names('UncutGems')
    for row in gamedata.names('Runeshape'):
        ids, qty = rewards.setdefault(row.ko, (set(), set()))
        ids.add(row.id)
        if row.count is not None:
            qty.add(row.count)
    rows = []
    for text, (ids, qty) in rewards.items():
        each, tag = _worth(text, ids, table.ex, gems)
        rows.append(RuneReward(text=text, qty=tuple(sorted(qty)), each_ex=each, tag=tag))
    return RunePrices(at=table.at, chaos_ex=table.ex.get('chaos'), divine_ex=table.ex_per_div, rows=tuple(rows))


def rune_prices() -> RunePrices:
    return priced(ninja.prices())
