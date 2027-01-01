"""거래소 한도를 세는 하나뿐인 곳. 보내기 전에 자리를 잡고(reserve), 답의 머리말로 맞춘다(after).

기록은 원래 폴더의 helper-autosave/limit/ratelimit.json 하나이고 사본, 데몬, 웹 화면(app/web)이 모두 함께 쓴다. 파일의 모양과 잠금(ratelimit.lock)은 옛 helper/kakao.py의 것 그대로다.
폴더가 따로인 까닭: 웹 화면은 도커 안에서 돌고 이 폴더만 쓰기로 붙인다. 적을 때마다 파일을 갈아 끼우므로 파일 하나만 붙이면 바깥과 이어지지 않는다.
POE_VAR로 폴더를 옮겨도 이것은 안 옮긴다. 실제로 나가는 요청의 수이기 때문이다.
규칙은 [횟수, 구간 초, 넘으면 막히는 초]이고 답의 머리말(x-rate-limit-*)이 오면 그것으로 바뀐다.
긴 구간(LONG 이상)은 셋이 같은 기록을 세고 저마다의 선에서 멈춘다(사용자 01-01): 급하지 않은 것, 공용, 사용자 몫. 선은 SHARE다.
"""
import contextlib, contextvars, datetime, json, os, time
from app import base
from app.base import ToolError
from app.contracts import LimitState

HOME = base.home('helper', 'helper-autosave')
KST = datetime.timezone(datetime.timedelta(hours=9))
RULES = {
    # 로그인한 PoB로 글로벌 거래소에 보낸 것. 매물 찾기는 이것만 센다
    'search_pob': [[3, 5, 60], [8, 10, 60], [15, 60, 120], [60, 300, 1800], [600, 21600, 3600]],
    'fetch_pob': [[6, 4, 10], [12, 4, 10], [16, 12, 300], [100, 300, 300], [1000, 10800, 1800]],
    # 카카오에 보낸 것. 웹 화면만 쓴다
    'search': [[5, 10, 60], [15, 60, 300], [30, 300, 1800], [600, 21600, 3600]],
    'fetch': [[12, 4, 10], [16, 12, 300], [50, 300, 300], [1000, 21600, 1800]],
    'history': [[5, 60, 60], [10, 600, 120], [15, 10800, 3600]],
}
OWN = ('history', 'search_pob', 'fetch_pob')      # 로그인 계정의 한도라 막힌 때를 저마다 갖는 것. 나머지 둘은 함께 막힌다
KEEP = 21600
PATIENT_SEC = 60            # 급하지 않은 것도 이보다 오래는 기다리지 않는다(사용자 12-29)
LONG = 10800                # 이 이상의 구간은 몫으로 나누고, 짧은 구간은 몰아치기만 막는다
NAMES = {'search_pob': '검색', 'fetch_pob': '받기', 'search': '카카오 검색(웹 화면만)', 'fetch': '카카오 받기(웹 화면만)', 'history': '상인 이력'}
LANES = {'batch': '급하지 않은', 'realtime': '공용', 'user': '사용자'}
SHARE = {'batch': 0.5, 'realtime': 0.75, 'user': 1.0}      # 긴 구간에서 멈추는 선. 6시간 600번이면 300, 450, 600
_urgent = contextvars.ContextVar('urgent', default=False)


@contextlib.contextmanager
def urgent(on: bool = True):
    """이 안에서 보내는 것은 사용자 몫까지 쓴다: 인게임 복사의 값과 --urgent만. 스레드로 넘어가지 않으므로 찾는 스레드 안에서 연다"""
    was = _urgent.set(on)
    try:
        yield
    finally:
        _urgent.reset(was)


def _lane(patient):
    return 'batch' if patient else 'user' if _urgent.get() else 'realtime'


def iso(t):
    return datetime.datetime.fromtimestamp(t, KST).isoformat(timespec='seconds')


# ---- 셈 ----

def parse(header):
    """'5:10:60,15:60:300' -> [[5, 10, 60], [15, 60, 300]]"""
    return [[int(x) for x in p.split(':')] for p in (header or '').split(',') if p.count(':') == 2]


def cap(count, ratio):
    return max(1, int(count * ratio))


def wait_for(hits, lines, now):
    """모든 구간에서 '쓴 수 < 선'이 될 때까지 기다릴 초. lines = [(선, 구간 초)]"""
    wait = 0.0
    for n, period in lines:
        win = sorted(t for t in hits if t > now - period)
        if len(win) >= n:
            wait = max(wait, win[len(win) - n] + period - now)
    return wait


def merge(hits, state, now):
    """서버가 센 것이 우리 기록보다 많으면 모자란 만큼 채운다. 채우는 때는 바로 짧은 구간의 밖이다. 긴 구간에서 센 요청이 짧은 구간을 막지 않는다"""
    hits, periods = list(hits), sorted(p for _, p, _ in state)
    for n, period, _ in sorted(state, key=lambda x: x[1]):
        mine = sum(t > now - period for t in hits)
        shorter = [p for p in periods if p < period]
        hits += [now - shorter[-1] - 0.001 if shorter else now] * (n - mine)
    return hits


# ---- 기록 ----

def limit_folder() -> str:
    """기록이 든 폴더. 12-29까지는 helper-autosave 바로 아래였고, 거기만 있으면 옛 잠금을 쥔 채 한 번 옮긴다.
    사본에서는 옮기지 않고 있는 자리를 쓴다. 원래 폴더의 데몬이 아직 옛 코드일 수 있다"""
    new, name = os.path.join(HOME, 'limit'), 'ratelimit.json'
    if os.path.exists(os.path.join(new, name)):
        return new
    if base.is_copy():
        return HOME
    os.makedirs(new, exist_ok=True)
    if os.path.exists(os.path.join(HOME, name)):
        with open(os.path.join(HOME, 'ratelimit.lock'), 'a') as lock:
            base.host.lock(lock)
            if not os.path.exists(os.path.join(new, name)) and os.path.exists(os.path.join(HOME, name)):
                base.host.replace(os.path.join(HOME, name), os.path.join(new, name))
    return new


@contextlib.contextmanager
def _locked():
    """기록의 폴더를 쥔다. 기다리는 사이에 옮겨졌으면 새 자리를 다시 쥔다"""
    while True:
        at = limit_folder()
        with open(os.path.join(at, 'ratelimit.lock'), 'a') as lock:
            base.host.lock(lock)
            if limit_folder() == at:
                yield at
                return


@contextlib.contextmanager
def _state(save=True):
    with _locked() as at:
        path = os.path.join(at, 'ratelimit.json')
        try:
            with open(path, encoding='utf-8') as f:
                st = json.load(f)
        except FileNotFoundError:
            st = {}
        for k, r in RULES.items():
            st.setdefault('policies', {}).setdefault(k, {'rules': r, 'hits': []})
        yield st
        if save:
            for p in st['policies'].values():
                p['hits'] = [t for t in p['hits'] if t > time.time() - KEEP]
            base.write(path, json.dumps(st, ensure_ascii=False, indent=1))


def _block(st, policy):
    return st['policies'][policy] if policy in OWN else st


def _full(why, until, fix=None):
    raise ToolError('blocked', f'거래소 한도: {why}. {iso(until)[11:19]}에 풀린다', fix, until=iso(until))


def span(s):
    return f'{s // 3600}시간' if s >= 3600 else f'{s // 60}분' if s >= 60 else f'{s}초'


def line(count, period, policy, lane):
    """거래소가 count번 허락한 구간에서 이 몫이 멈추는 선"""
    r = base.config().kakao['ratio']
    if period < LONG:
        return cap(count, r['pob' if policy.endswith('_pob') else 'batch' if lane == 'batch' else 'realtime'])
    return cap(count, SHARE[lane])


def _lines(ps, policy, lane):
    return [(line(n, s, policy, lane), s) for n, s, _ in ps[policy]['rules']]


def _spent(ps, policies, lane, now):
    """가장 오래 기다리게 하는 구간 -> (무엇을 몇 번 다 썼나, 다음 몫으로는 몇 번 더 되나 | None)"""
    used = lambda k, s: sum(t > now - s for t in ps[k]['hits'])
    k, (n, period) = max(((k, x) for k in policies for x in _lines(ps, k, lane)), key=lambda x: wait_for(ps[x[0]]['hits'], [x[1]], now))
    why = f"{LANES[lane] + ' ' if period >= LONG else ''}{NAMES[k]}의 몫 {n}번을 다 씀({span(period)}에 {used(k, period)}번)"
    up = 'realtime' if lane == 'batch' else 'user' if lane == 'realtime' and k.endswith('_pob') and os.environ.get('POE_MARKET') != 'kakao' else None      # 웹 화면과 상인 이력에는 --urgent가 없다
    if not up or max(wait_for(ps[p]['hits'], _lines(ps, p, up), now) for p in policies) > base.config().kakao['realtime_max_wait_sec']:
        return why, None
    left = min(m - used(p, s) for p in policies for m, s in _lines(ps, p, up) if s >= min(period, LONG))
    say = '급한 것(--wait 없이)은' if up == 'realtime' else '사용자가 직접 시킨 한 건이면 poe find나 poe price에 --urgent를 붙여'
    return why, f'{say} {left}번 더 된다' if left > 0 else None


def reserve(policies, patient=False):
    """이 정책들로 하나씩 보낼 자리를 한꺼번에 잡는다. 못 잡으면 하나도 세지 않는다. patient면 급하지 않은 것의 선까지만 쓴다.
    곧(patient는 1분, 아니면 realtime_max_wait_sec) 풀릴 것만 기다리고, 더 걸리면 바로 blocked로 멈춘다"""
    lane, end = _lane(patient), time.time() + (PATIENT_SEC if patient else base.config().kakao['realtime_max_wait_sec'])
    while True:
        with _state() as st:
            now, ps = time.time(), st['policies']
            until = max(_block(st, k).get('blocked_until', 0) for k in policies)
            wait = max(wait_for(ps[k]['hits'], _lines(ps, k, lane), now) for k in policies)
            if until <= now and wait <= 0:
                for k in policies:
                    ps[k]['hits'].append(now)
                return
            why, fix = _spent(ps, policies, lane, now)
        if until > now:
            _full('막혀 있다', until)
        if now + wait > end:
            _full(why, now + wait, fix)
        time.sleep(min(wait, 30) + 0.05)


def back(policy):
    """잡은 자리 하나를 돌려준다. 받을 매물이 모두 창고에 있어 보내지 않은 것이다"""
    with _state() as st:
        if hits := st['policies'][policy]['hits']:
            hits.remove(max(hits))


def after(policy, status, headers):
    """답 하나를 기록에 맞춘다. 429면 blocked로 멈춘다"""
    h, until = {k.lower(): v for k, v in headers.items()}, 0
    with _state() as st:
        now, p = time.time(), st['policies'][policy]
        both = lambda end: parse(h.get('x-rate-limit-ip' + end)) + parse(h.get('x-rate-limit-account' + end))
        p['rules'] = both('') or p['rules']
        if state := both('-state'):
            p['server'] = {'at': now, 'state': state}
            p['hits'] = merge(p['hits'], state, now)
            until = now + max(s[2] for s in state)
        if status == 429:
            ra = h.get('retry-after') or ''
            until = max(until, now + (int(ra) if ra.isdigit() else max(r[2] for r in p['rules'])))
            st['count_429'] = st.get('count_429', 0) + 1
        if until > now:
            b = _block(st, policy)
            b['blocked_until'] = max(b.get('blocked_until', 0), until)
            until = b['blocked_until']
            if status == 429:
                b['blocked_reason'] = f'429 {policy}'
    if status == 429:
        base.log('market', '429', policy=policy, until=iso(until))
        _full('거래소가 막았다', until)


def room(policy, patient=False):
    """이 정책의 5분 이상 구간에 지금 몫의 자리가 남았나. 한 물음에 여러 번 찾는 일은 자리가 남을 때만 한다"""
    with _state(save=False) as st:
        ps = st['policies']
        return not wait_for(ps[policy]['hits'], [x for x in _lines(ps, policy, _lane(patient)) if x[1] >= 300], time.time())


def last(policy):
    """마지막으로 보낸 때(6시간 안의 것만 안다) | 0"""
    with _state(save=False) as st:
        return max(st['policies'][policy]['hits'], default=0)


def limits() -> list[LimitState]:
    """정책과 구간마다 하나. limit은 거래소가 정한 수이고 우리는 그 일부만 쓴다"""
    with _state(save=False) as st:
        now, out = time.time(), []
        for k in RULES:
            p, until = st['policies'][k], _block(st, k).get('blocked_until', 0)
            out += [LimitState(k, sum(t > now - s for t in p['hits']), n, s, iso(until) if until > now else None) for n, s, _ in sorted(p['rules'], key=lambda r: r[1])]
        return out
