"""저장한 계획과 목표의 요약표. 계획은 craft/<id>.json이 하나씩이고 last.json이 {대화: 목표로 푼 마지막 id}다."""
import glob, hashlib, json, os, re, time

from app import base, ninja
from app.contracts import CraftAsk, CraftPlan

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    _STC = json.load(_f)['store']

DAYS = _STC['days']
FRESH = _STC['fresh']
NAME = re.compile(r'[0-9a-f]{16}')


def name(ask: CraftAsk, inputs: dict[str, str], more: str = '') -> str:
    """답을 바꾸는 것 전부의 해시"""
    return hashlib.sha256(json.dumps([base.dto.plain(ask), inputs, more], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def path(plan_id: str) -> str:
    return base.var('craft', plan_id + '.json')


def save(plan: CraftPlan) -> CraftPlan:
    base.write(path(plan.id), base.dto.dump(plan))
    return plan


def load(plan_id: str) -> CraftPlan | None:
    """읽으면 쓴 것으로 쳐서 지우는 때를 미룬다"""
    try:
        with open(path(plan_id), encoding='utf-8') as f:
            d = json.load(f)
        d['ask'].setdefault('setting', '내빌드')      # 이 칸이 생기기 전(12-29)에 저장한 것은 모두 내빌드의 목표다
        plan = base.dto.load(CraftPlan, json.dumps(d, ensure_ascii=False))
    except (FileNotFoundError, base.ToolError):     # CraftPlan의 칸이 바뀌기 전에 저장한 것은 없는 것으로 친다
        return None
    os.utime(path(plan_id))
    return plan


def get(plan_id: str) -> CraftPlan:
    plan = load(plan_id) if NAME.fullmatch(plan_id) else None
    if not plan:
        raise base.ToolError('not_found', f'그런 제작 계획이 없다: {plan_id}')
    return plan


def _last() -> dict[str, str]:
    try:
        with open(base.var('craft', 'last.json'), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def remember(session: str, plan_id: str) -> None:
    where = base.var('craft', 'last.json')
    with base.locked(where):
        base.write(where, json.dumps({**_last(), session: plan_id}, ensure_ascii=False))


def last(session: str) -> CraftPlan:
    """그 대화가 마지막으로 푼 목표의 계획"""
    plan = load(_last().get(session, ''))
    if not plan:
        raise base.ToolError('not_found', '이 대화에서 푼 목표가 없다', fix='poe craft goal <목표>')
    return plan


def about(session: str, ask: CraftAsk) -> bool:
    """그 대화의 마지막 계획이 다 풀렸고 같은 목표의 것인가"""
    plan = load(_last().get(session, ''))
    return bool(plan) and (plan.ask.goal, plan.ask.setting) == (ask.goal, ask.setting)


def saved(goal: str, setting: str, item) -> CraftPlan | None:
    """이 목표(아이템을 주면 그 아이템에서 시작한 것)를 가장 최근에 다 푼 계획. 시세나 매물이 바뀌어도 그대로다"""
    found = [x for x in (load(os.path.basename(p)[:-5]) for p in _plans()) if x and x.state == '다 풂' and x.ask.goal == goal and x.ask.setting == setting and x.ask.item == item and not x.used]
    return max(found, key=lambda x: x.at, default=None)


def _plans() -> list[str]:
    return [p for p in glob.glob(base.var('craft', '*.json')) if NAME.fullmatch(os.path.basename(p)[:-5])]


def searches() -> list[str]:
    """저장된 계획들이 내준 검색 명령 전부. cli가 제작 담당의 검색을 이것만 통과시킨다"""
    out = {}
    for p in _plans():
        try:
            with open(p, encoding='utf-8') as f:
                plan = json.load(f)
        except FileNotFoundError:       # 그사이 지워짐
            continue
        out.update(dict.fromkeys(s['command'] for s in (*plan['searches'], plan['finished']) if s))
    return list(out)


# ---- 목표의 요약표: craft/<rules>.need.json ----
# {made: 만든 때(초), at·ex·ex_per_div: 그때 굳힌 시세, words: 목표의 칸들의 낱말, tables: 푼 표마다의 shopping.digest | null(아직 안 풂)}

def need_path(rules: str) -> str:
    return base.var('craft', f'{rules}.need.json')


def need(rules: str) -> dict | None:
    try:
        with open(need_path(rules), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def solved(rules: str) -> dict | None:
    """마지막으로 다 푼 요약표. 하루가 넘은 것도, 새로 푸는 동안의 앞의 것도 준다"""
    got = need(rules)
    return got if not got or got['tables'] else got.get('before')


def fixed(rules: str, keep: bool = False) -> dict:
    """이 목표를 풀 시세. 하루에 한 번만 새로 굳힌다. 풀기 전에 적어 두어, 동시에 물어도 모두 같은 시세로 같은 표를 쓴다.
    앞의 요약표는 새로 다 풀 때까지 before에 둔다. keep이면 목표 전체를 풀 것이 아니라서, 하루가 넘은 요약표를 그대로 두고 지금 시세만 준다"""
    with base.locked(need_path(rules)):
        got = need(rules)
        if not got or time.time() - got['made'] > FRESH:
            t, before = ninja.prices(), solved(rules)
            got = {'made': time.time(), 'at': t.at, 'ex': t.ex, 'ex_per_div': t.ex_per_div, 'words': [], 'tables': None, 'before': before}
            if not (keep and before):
                base.write(need_path(rules), json.dumps(got, ensure_ascii=False))
    return got


def summed(rules: str, got: dict) -> None:
    """요약을 다 만들었다. 그사이 하루가 지나 시세를 다시 굳혔으면 안 적는다"""
    got.pop('before', None)
    with base.locked(need_path(rules)):
        if (now := need(rules)) and now['made'] == got['made']:
            base.write(need_path(rules), json.dumps(got, ensure_ascii=False))


# ---- 물어본 재료의 길: craft/<rules>.<이름>.way.zst (goals.Goal.way) ----

def way_path(rules: str, data: bytes) -> str:
    return base.var('craft', f'{rules}.{hashlib.sha256(data).hexdigest()[:16]}.way.zst')


def ways(rules: str) -> list[str]:
    """새것부터"""
    return sorted(glob.glob(base.var('craft', f'{rules}.*.way.zst')), key=os.path.getmtime, reverse=True)


# ---- 지우기 ----

def clean() -> int:
    """14일 동안 안 쓴 풀이와 그 중간 자료, 하루 안 쓴 큰 표. 대화의 마지막 계획은 남긴다"""
    keep, now, n = {path(i) for i in _last().values()}, time.time(), 0
    some = lambda *ends: (p for end in ends for p in glob.glob(base.var('craft', '*' + end)))
    for days, paths in ((DAYS, (*_plans(), *some('.worn', '.bin', '.so', '.need.json', '.way.zst'))), (FRESH / 86400, some('.bin.zst', '.tmp'))):
        for p in paths:
            if p not in keep and os.path.getmtime(p) < now - days * 86400:
                os.unlink(p)
                n += 1
    return n
