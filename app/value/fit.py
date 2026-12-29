"""부위마다의 값 모델. 쌓인 레어 매물에서 기준값과 옵션별 배수를 배워 아이템 값을 어림한다. 거래소에 묻지 않는다.

  log(값) = 기준 + 베이스 차이 + Σ 옵션 기여 + 꺾임·짝 기여     (릿지 회귀, 튀는 호가는 Huber로 덜 센다)
- 근거는 올린 지 48시간 안의 레어 매물이다. 같은 물건을 다시 올린 것은 늦은 것 하나만 센다. 값은 모두 호가다.
- 옵션 크기는 그 부위 최고 굴림을 1로 둔다. 원소 저항은 더해서 100이 1, 카오스 저항은 30이 1, 공격 추가 피해는 좋은 줄부터 flat1~3.
- 정해진 값만 있는 옵션(스킬 레벨 +1, +2)은 단계마다 따로 둔다('스탯@값').
- 꺾임('k^' = 0.6을 넘은 만큼)과 짝('a*b')은 교차 검증 오차가 줄 때만 하나씩 넣는다.
- 오차는 검색을 통째로 빼고 배운 모델로 그 검색의 매물을 맞혀 잰다. 한 검색의 매물은 값이 비슷해 섞으면 오차가 작게 나온다.
  값 한도를 건 검색의 매물은 배우는 데만 쓴다.
- 폭(lo, hi)과 enough는 예상치가 같은 값대(1 div 미만, 1~10, 10 이상)의 오차로 정한다. 배운 적 없는 옵션이나 크기면 enough는 거짓이다.
까닭과 견준 결과는 helper/design-value.md(12-27)에 있다. 옛 상대값 v5를 그대로 옮긴 것이다.
"""
import datetime, json, math, os
os.environ.setdefault('OPENBLAS_NUM_THREADS', '4')      # 여러 작업이 한 기계를 함께 쓴다
import numpy as np

from app import base, gamedata, market, ninja
from app.base import ToolError
from app.contracts import FindQuery, Item, ModelInfo, PriceEstimate, TextTable

V = 1
HOURS = 48
MIN_ROWS, MIN_SRCS = 40, 5      # 값 한도 없는 매물과 서로 다른 검색이 이보다 적으면 재지 않는다
MIN_HAS = 8                     # 매물이 이만큼 있는 특성만 따로 둔다. 모자라면 '그 밖의 옵션 한 줄'
MIN_PAIR = 15                   # 짝·꺾임을 넣어 볼 최소 매물 수
MIN_RES = 30                    # 값대의 매물이 이보다 적으면 폭은 부위 전체의 것이고 enough는 거짓
LIMIT_W = 0.3                   # 값 한도를 건 검색의 매물을 배울 때 세는 무게
NEAR = 1.0                      # '비슷한 매물': 옵션 차이를 로그 배수로 더한 합이 이 안
GOOD = 2.5                      # 값대의 절반이 드는 폭이 이 배수 안일 때만 enough
EDGES = (1, 10)                 # 값대를 나누는 자리(div)
SEEDS = range(7, 12)            # 검색을 다섯 조각으로 나누는 법 다섯 가지
NEW, OLD_S, EVERY_S, KEEP_S = 30, 3 * 3600, 600, 12 * 3600      # 새 레어 30개나 3시간이면 다시 잰다. 10분에 한 번까지. 12시간 넘은 것은 price가 그 자리에서

ELE = {'stat_3372524247': 1, 'stat_4220027924': 1, 'stat_1671376347': 1, 'stat_2901986750': 3, 'stat_378817135': 1, 'stat_3393628375': 1, 'stat_3465022881': 1}
CHAOS = {'stat_2923486259': 1, 'stat_378817135': 1, 'stat_3393628375': 1, 'stat_3465022881': 1}
FLAT = ('stat_3032590688', 'stat_1573130764', 'stat_4067062424', 'stat_1754445556')
ATTR = {'stat_4080418644': 1, 'stat_3261801346': 1, 'stat_328541901': 1, 'stat_1379411836': 3, 'stat_538848803': 2, 'stat_1535626285': 2, 'stat_2300185227': 2, 'stat_2897413282': 3}
KO = {'ele': '원소 저항 합 100', 'chaos': '카오스 저항 30', 'flat1': '공격 추가 피해 첫 줄', 'flat2': '공격 추가 피해 둘째 줄', 'flat3': '공격 추가 피해 셋째 줄',
      'attr': '능력치 합 40', 'corrupted': '타락', 'etc': '그 밖의 옵션 한 줄'}
CATS = ('armour.gloves', 'armour.boots', 'armour.helmet', 'armour.chest', 'armour.shield', 'armour.buckler', 'armour.focus', 'armour.quiver',
        'accessory.ring', 'accessory.amulet', 'accessory.belt', 'jewel',
        'weapon.twomace', 'weapon.onemace', 'weapon.twosword', 'weapon.onesword', 'weapon.crossbow', 'weapon.bow', 'weapon.dagger', 'weapon.spear',
        'weapon.warstaff', 'weapon.staff', 'weapon.wand', 'weapon.sceptre', 'weapon.talisman')
_LV = '근접레벨3 투사체레벨3 공격레벨3 주문레벨3 소환수레벨3'
_HIT = '무기물리증가100 무기물리25 무기공속15 치피25 주문피해80 시전속도15'
PROBES = {      # 근거를 채울 때 차례로 하는 검색: (모두 있어야, (몇 개 이상, 이 가운데))
    'armour': (('생명80 총원소60', None), ('생명100 총카저15', None), ('생명120', None), ('총원소100', None), ('생명100 총원소80', None)),
    'accessory': (('생명60 총원소60', None), ('희귀도15', None), ('생명80 총원소80', None), ('생명80 총카저20', None), ('총원소100', None)),
    'weapon': (('', (2, _HIT)), ('', (1, _LV)), ('', (1, '무기물리증가150 주문피해110')), ('', (3, _HIT)), ('', (1, _LV + ' ' + _HIT)))}
_loaded = {}


def now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))



def age_s(at):
    """그 시각이 몇 초 전인가"""
    return (now() - datetime.datetime.fromisoformat(at)).total_seconds()


# ---- 특성 ----

def affixes(item):
    """접두·접미 줄(고정, 룬, 인챈트가 아닌 것)"""
    return [l for l in item.lines if l.kind not in ('implicit', 'rune', 'enchant')]


def tops(cat):
    """{스탯: [최고 굴림, 정해진 값만 있나]}. 그 부위의 베이스마다 붙을 수 있는 옵션을 모은다."""
    span = {}
    for b in gamedata.bases(cat):
        try:
            options = gamedata.craft_options(b)
        except ToolError:       # 옵션 표에 없는 베이스
            continue
        for o in options:
            for stat, lo, hi in o.ranges:
                span.setdefault(stat, set()).add(tuple(sorted((abs(lo), abs(hi)))))
    return {s: [max(b for _, b in r), any(b for _, b in r) and all(a == b for a, b in r)] for s, r in span.items()}


def feats(item, top):
    """{특성: 크기}"""
    f, flat = {}, []

    def add(k, x):
        f[k] = f.get(k, 0) + x
    for stat, v in [x for l in item.lines if l.kind not in ('rune', 'enchant') for x in l.stats]:
        v = 1.0 if v is None else v
        most, stepped = top.get(stat) or (0, False)
        x, group = v / (most or abs(v) or 1), False
        for k, table, whole in (('ele', ELE, 100), ('chaos', CHAOS, 30), ('attr', ATTR, 40)):
            if stat in table:
                add(k, v * table[stat] / whole)
                group = True
        if stat in FLAT:
            flat.append(min(1.3, x))
        elif not group:
            add(f'{stat}@{v:g}' if stepped else stat, min(1.5, x))
    for i, x in enumerate(sorted(flat, reverse=True)[:3], 1):
        f[f'flat{i}'] = x
    if item.corrupted:
        f['corrupted'] = 1.0
    return {k: v for k, v in f.items() if v}


# ---- 근거 매물 ----

def stock(cat, hours=HOURS):
    """쌓인 레어 매물. 사라진 것도 배운다. 다시 올린 것은 market이 늦은 것 하나로 줄여 준다."""
    return [x for x in market.stock(cat, hours=hours, alive_only=False) if x.price and x.price.ex and affixes(x.item)]


def _rows(found, top):
    """[(특성, 베이스, log 값, 매물)]"""
    return [(feats(x.item, top), x.item.base, math.log(x.price.ex), x) for x in found]


def _lack(found):
    """재기에 모자란 만큼 (값 한도 없는 매물, 서로 다른 검색)"""
    return max(0, MIN_ROWS - sum(x.capped is False for x in found)), max(0, MIN_SRCS - len({x.search for x in found}))


# ---- 배우기 ----

def _design(cols, rows):
    """특성 이름 목록 -> 행렬. 'k^'는 꺾임, 'a*b'는 짝, 'b:베이스'는 베이스."""
    X = np.zeros((len(rows), len(cols)))
    ix = {c: i for i, c in enumerate(cols) if not (c.endswith('^') or '*' in c)}
    etc = ix.get('etc')
    for n, (f, b, *_) in enumerate(rows):
        for k, v in f.items():
            if k in ix:
                X[n, ix[k]] = v
            elif etc is not None:
                X[n, etc] += 1
        if f'b:{b}' in ix:
            X[n, ix[f'b:{b}']] = 1
    for i, c in enumerate(cols):
        if c.endswith('^'):
            X[:, i] = np.maximum(0, X[:, ix[c[:-1]]] - 0.6) / 0.4
        elif '*' in c:
            a, b = c.split('*')
            X[:, i] = X[:, ix[a]] * X[:, ix[b]]
    return X


def _solve(X, y, lam, w0):
    """절편은 벌주지 않는 릿지 + Huber(δ=0.5) 다시 세기 -> (계수, (A'WA+벌점)의 역행렬)"""
    w, A = w0, np.c_[np.ones(len(y)), X]
    P = np.diag([1e-6, *np.broadcast_to(lam, X.shape[1])])
    for _ in range(8):
        G = A.T @ (A * w[:, None]) + P
        b = np.linalg.solve(G, A.T @ (w * y))
        w = w0 * np.minimum(1, 0.5 / np.maximum(np.abs(y - A @ b), 1e-9))
    return b, np.linalg.inv(G)


def _folds(rows, seed=7, k=5):
    """한 검색에서 온 매물은 한 조각에 둔다."""
    g = np.unique([r[3].search for r in rows], return_inverse=True)[1]
    return (np.random.default_rng(seed).permutation(g.max() + 1) % k)[g]


def _free(rows):
    return np.array([r[3].capped is False for r in rows])


def _cv(X, y, lam, F, w0):
    e = np.zeros(len(y))
    for k in np.unique(F):
        t = F == k
        b = _solve(X[~t], y[~t], lam, w0[~t])[0]
        e[t] = b[0] + X[t] @ b[1:] - y[t]
    return e


def _loss(e):
    a = np.abs(e)
    return float(np.mean(np.where(a < 0.5, a * a, a - 0.25)))


def _learn(rows):
    """특성과 벌점은 이 매물들 안의 교차 검증으로만 고른다."""
    y, F, ok = np.array([r[2] for r in rows]), _folds(rows), _free(rows)
    w0 = np.where([r[3].capped is True for r in rows], LIMIT_W, 1.0)
    where = {}
    for i, (f, b, *_) in enumerate(rows):
        for k in [*f, f'b:{b}']:
            where.setdefault(k, []).append(i)
    cols = ['etc'] + sorted(k for k, ix in where.items() if len(ix) >= MIN_HAS)
    main = sorted((c for c in cols if not c.startswith('b:') and c != 'etc'), key=lambda c: -len(where[c]))[:16]
    more = [c + '^' for c in main if '@' not in c] + [a + '*' + b for i, a in enumerate(main) for b in main[i + 1:]]
    X, on = _design(cols + more, rows), list(range(len(cols)))
    cand = {c: j for j, c in enumerate(more, len(cols)) if MIN_PAIR <= np.count_nonzero(X[:, j]) <= len(rows) - MIN_PAIR}
    err = lambda ix, l: _cv(X[:, ix], y, l, F, w0)
    lam = min((0.3, 1, 3, 10), key=lambda l: _loss(err(on, l)[ok]))
    e = err(on, lam)
    best = _loss(e[ok])
    while cand and len(on) < 90:        # 남은 오차와 가장 닿아 있는 후보 여섯을 넣어 보고, 오차가 0.5% 넘게 줄면 가장 나은 하나를 남긴다
        c = np.clip(e, -1, 1)
        near = sorted(cand, key=lambda k: -abs(np.corrcoef(X[ok, cand[k]], c[ok])[0, 1]) if np.ptp(X[ok, cand[k]]) else 0)[:6]
        got, k = min((_loss(err(on + [cand[k]], lam)[ok]), k) for k in near)
        if got > best * 0.995:
            break
        best = got
        on.append(cand.pop(k))
        cols.append(k)
        e = err(on, lam)
    X = X[:, on]
    b, inv = _solve(X, y, lam, w0)
    low, high = X.min(0), X.max(0)
    low[0] = high[0] = 0                # '그 밖의 옵션 한 줄'이 있으면 본 적 있는 것이 아니다
    for i, k in enumerate(cols):        # 매물이 적은 옵션도 같다. 값은 매기되 근거는 부족하다
        if k in where and not k.startswith('b:') and len(where[k]) < MIN_PAIR:
            low[i] = high[i] = 0
    return {'cols': cols, 'beta': [round(float(x), 4) for x in b], 'inv': [[float(f'{v:.5g}') for v in r] for r in inv],
            'floor': round(float(np.quantile(y, 0.02)), 3), 'cap': round(float(np.quantile(y, 0.98)), 3), 'seen': [low.tolist(), high.tolist()]}


def _raw(m, X):
    return m['beta'][0] + X @ np.array(m['beta'][1:])


def _cut(m, y):
    """본 적 있는 값의 범위 밖: 위로는 위 끝, 아래로는 매긴 값 그대로(1 ex 아래로는 안 낸다)."""
    return np.where(y < m['floor'], np.maximum(y, min(0, m['floor'])), np.minimum(y, m['cap']))


def _inside(m, X, y):
    """옵션도 값도 본 적 있는 범위 안인가"""
    low, high = m['seen']
    return ((X >= np.array(low) - 1e-9) & (X <= np.array(high) + 1e-9)).all(1) & (y >= m['floor']) & (y <= m['cap'])


def _lev(m, X):
    """지렛값: 옵션 조합이 배운 자료에서 벗어난 정도"""
    A = np.c_[np.ones(len(X)), X]
    return ((A @ np.array(m['inv'])) * A).sum(1)


def _half(e):
    """절반이 드는 폭(배수)"""
    return float(np.exp(np.median(np.abs(e))))


def _outer(rows):
    """조각마다 그 조각을 빼고 배워 맞힌 것. 다섯 나누기를 이어 붙인다."""
    y, ok, out = np.array([r[2] for r in rows]), _free(rows), []
    for s in SEEDS:
        F = _folds(rows, s)
        o = {k: np.zeros(len(rows)) for k in ('ex', 'lev', 'inside', 'mid')}
        for k in np.unique(F):
            t = np.flatnonzero(F == k)
            m = _learn([rows[i] for i in np.flatnonzero(F != k)])
            X = _design(m['cols'], [rows[i] for i in t])
            p = _raw(m, X)
            o['ex'][t], o['lev'][t], o['inside'][t], o['mid'][t] = _cut(m, p), _lev(m, X), _inside(m, X, p), np.median(y[F != k])
        out.append({**o, 'y': y, 'ok': ok})
    return {k: np.concatenate([o[k] for o in out]) for k in out[0]}


def _bands(o, edges):
    """값대마다 [시작(로그), 매물 수, 아래, 위(로그 오차의 10%·90%), 절반이 드는 폭]과, 더 틀리는 먼 지렛값의 시작(없으면 None)."""
    ok = o['ok']
    ex, lev, e = o['ex'][ok], o['lev'][ok], (o['ex'] - o['y'])[ok]
    at, band = np.searchsorted(edges, ex, 'right'), []
    for z, a in enumerate((-99, *edges)):
        n = int((at == z).sum() // len(SEEDS))
        use = e[at == z] if n >= MIN_RES else e
        band.append([a, n, round(min(0, -float(np.quantile(use, 0.9))), 3), round(max(0, -float(np.quantile(use, 0.1))), 3), round(_half(use), 3)])
    cut = float(np.quantile(lev, 2 / 3))
    return {'band': band, 'far': float(f'{cut:.5g}') if _half(e[lev >= cut]) > _half(e[lev < cut]) else None}


def _measure(cat, found, div):
    """근거 매물 -> 모델. 잴 수 없으면 배수 대신 까닭(why)이 있다."""
    top = tops(cat)
    for x in found:         # 옵션 표에 없는 스탯은 매물에서 본 가장 큰 값을 1로 둔다
        for stat, v in [s for l in x.item.lines for s in l.stats]:
            if stat not in top or top[stat][1] is None:
                top[stat] = [max(abs(v or 0), top.get(stat, [0])[0]), None]
    rows = _rows(found, top)
    m = {'v': V, 'category': cat, 'at': base.now(), 'n': len(rows), 'srcs': len({x.search for x in found}), 'free': sum(x.capped is False for x in found)}
    if any(_lack(found)):
        return {**m, 'why': f"근거 부족: 이틀 안 매물 {m['n']}개(값 한도 없는 검색에서 온 것 {m['free']}개, {MIN_ROWS}개부터), 서로 다른 검색 {m['srcs']}번({MIN_SRCS}번부터)"}
    o = _outer(rows)
    e, mid = (o['ex'] - o['y'])[o['ok']], (o['mid'] - o['y'])[o['ok']]
    if _loss(e) >= _loss(mid):
        return {**m, 'why': f'근거 부족: 옵션을 보고 매긴 값의 손실({_loss(e):.3f})이 가운데 값만 답한 것({_loss(mid):.3f})보다 작지 않다'}
    m.update(_learn(rows), **_bands(o, [round(math.log(k * div), 4) for k in EDGES]), half=round(_half(e), 2), div=div)
    used = {k.split('@')[0] for r in rows for k in r[0]} | {*ELE, *CHAOS, *ATTR, *FLAT}
    m['top'] = {s: t for s, t in top.items() if s in used}
    m['rows'] = [[r[0], r[1]] for r in rows]
    return m


# ---- 저장과 다시 재기 ----

def _path(cat):
    return base.var('relval', f'{cat}.json')


def load(cat):
    """저장된 모델(까닭만 있는 것도) | None. 옛 판의 파일은 없는 것으로 본다."""
    p = _path(cat)
    try:
        s = os.stat(p)
    except FileNotFoundError:
        return None
    key = s.st_mtime_ns, s.st_ino
    if cat not in _loaded or _loaded[cat][0] != key:
        with open(p, encoding='utf-8') as f:
            m = json.load(f)
        _loaded[cat] = key, m if m.get('v') == V else None
    return _loaded[cat][1]


def _known(cat):
    if cat not in CATS:
        raise ToolError('not_found', f'값 모델이 없는 부위: {cat}. 쓸 수 있는 것: {", ".join(CATS)}')


def tried(m):
    """마지막으로 재 본 때. 앞의 모델을 남겨 쓰는 중이면 잰 때(at)보다 늦다."""
    return m.get('tried', m['at'])


def _hold(old, new):
    """새로 잴 수 없으면 앞의 모델을 남기고, 재 본 때(tried)와 못 잰 까닭(lack)만 적는다."""
    if 'why' not in new or not old or 'why' in old:
        return new
    return {**{k: v for k, v in old.items() if not k.startswith('_')}, 'tried': new['at'], 'lack': new['why']}


def _fit(cat, wait_s=None):
    before = load(cat)
    with base.locked(_path(cat), wait_s):
        m = load(cat)
        if m is None or m is before:            # 기다리는 사이 다른 프로세스가 새로 쟀으면 그것을 쓴다
            base.write(_path(cat), json.dumps(_hold(m, _measure(cat, stock(cat), ninja.prices().ex_per_div)), ensure_ascii=False))
    return load(cat)


def fresh(cat):
    """값을 말할 때 쓰는 모델 | None. 없거나 12시간 넘었으면 그 자리에서 다시 잰다. 다른 프로세스가 재는 중이면 앞의 것."""
    if cat not in CATS:
        return None
    m = load(cat)
    if not m or age_s(tried(m)) > KEEP_S and os.environ.get('POE_MARKET') != 'saved':     # 저장된 답으로 시험할 때는 함께 저장된 모델을 쓴다
        try:
            m = _fit(cat, 0 if m else None)
        except ToolError as e:
            if e.code != 'busy':
                raise
    return m if m and 'why' not in m else None


def due() -> list[str]:
    """다시 잴 부위"""
    out = []
    for cat in CATS:
        m = load(cat)
        if not m or age_s(tried(m)) > EVERY_S and (age_s(tried(m)) > OLD_S or market.stock_count(cat, tried(m)) >= NEW):
            out.append(cat)
    return out


def retrain(category: str) -> ModelInfo:
    _known(category)
    return _info(_fit(category))


def prepare(category: str, most: int = 5) -> tuple[int, str | None]:
    """근거가 모자라면 정해 둔 검색으로 하나씩 채우고 다시 잰다 -> (검색한 수, 한 일의 한 줄 | None)"""
    _known(category)
    found = stock(category)
    n, notes = 0, []
    for need, some in PROBES.get(category.split('.')[0], ()):
        if not any(_lack(found)) or n >= most:
            break
        q = query(category=category, need=gamedata.needs(need) if need else (), some=((some[0], gamedata.needs(some[1])),) if some else (),
                  listed_within='1day', count=30, note=f'값 모델의 근거 {category}')      # 근거는 이틀 안 매물뿐이라 갓 올라온 것만 찾는다
        did, why = market.fill(q)
        n += did
        notes += [] if did else [why]
        found = stock(category)
    m, thin = load(category), any(_lack(found))
    if not thin and (not m or 'why' in m or 'lack' in m):
        m = _fit(category)
        notes.append('다시 잼')
    if thin:
        notes.append(f'아직 모자람(매물 {len(found)}개)')
    return n, ' · '.join(([f'검색 {n}번'] if n else []) + list(dict.fromkeys(notes))) or None


def query(**kw):
    """안 적은 조건은 '안 가림'인 FindQuery"""
    return FindQuery(**{**dict(base=None, category=None, unique=None, name=None, seller=None, rarity='rare', need=(), some=(), without=(), ilvl=(None, None),
                               corrupted=None, desecrated=None, fractured=None, crafted=None, sockets_min=None, quality_min=None, armour_only=False,
                               listed_within=None, price_ex=(None, None), price_div=None, props_min={}, sums=(), count=10, patient=False, note=''), **kw})


# ---- 어림하기 ----

def predict(m, items):
    """[{ex, lo, hi, n, enough, raw}]. raw는 본 적 있는 값의 범위로 자르기 전 값(옵션끼리 견줄 때만 쓴다)."""
    beta, band, out = np.array(m['beta'][1:]), np.array(m['band']), []
    on = [i for i, c in enumerate(m['cols']) if not (c.endswith('^') or '*' in c) and beta[i]]      # 꺾임과 짝은 원래 옵션과 겹치므로 차이를 잴 때 안 센다
    if '_X' not in m:
        m['_X'] = _design(m['cols'], m['rows'])[:, on] * beta[on]
    for s in range(0, len(items), 250):         # 거리 행렬이 CPU 캐시에 들게 나눈다
        X = _design(m['cols'], [(feats(i, m['top']), i.base) for i in items[s:s + 250]])
        raw, lev = _raw(m, X), _lev(m, X)
        A = X[:, on] * beta[on]
        same = (A == A[0]).all(0)               # 같은 베이스의 아이템들은 다른 열이 몇 개뿐이다
        D = np.abs(m['_X'][:, same] - A[0, same]).sum(1)[None, :] + sum((np.abs(A[:, j, None] - m['_X'][:, j]) for j in np.flatnonzero(~same)), np.zeros((len(A), 1)))
        y = _cut(m, raw)
        z = band[np.searchsorted(band[:, 0], y, 'right') - 1]
        ok = _inside(m, X, raw) & (z[:, 1] >= MIN_RES) & (z[:, 4] <= GOOD) & (lev < (m['far'] or math.inf))
        out += [dict(zip(('ex', 'lo', 'hi', 'n', 'enough', 'raw'), r)) for r in
                zip(np.exp(y).tolist(), np.exp(y + z[:, 2]).tolist(), np.exp(y + z[:, 3]).tolist(), (D < NEAR).sum(1).tolist(), ok.tolist(), np.exp(raw).tolist())]
    return out


def estimate(m, items):
    old = f", 매물이 적어 {m['at'][5:16]}에 잰 앞의 모델을 씀" if 'lack' in m else ''
    return [PriceEstimate(kind='model', ex=p['ex'], lo=p['lo'], hi=p['hi'], enough=p['enough'] and not old, n=p['n'], at=m['at'],
                          why=f"값 모델의 어림(절반이 호가의 ×{m['half']} 안){old}" + ('' if p['enough'] and not old else ', 근거가 모자라 순위에는 못 쓴다'), search=None) for p in predict(m, items)]


def nothing(why, at=None):
    return PriceEstimate(kind='none', ex=None, lo=None, hi=None, enough=False, n=0, at=at or base.now(), why=why, search=None)


def guess(items: list[Item]) -> list[PriceEstimate]:
    """거래소에 묻지 않는 어림. 저장된 모델을 그대로 쓰고, 한 번도 안 잰 부위만 그 자리에서 잰다."""
    out, by = [None] * len(items), {}
    for i, it in enumerate(items):
        if it.rarity != 'Rare':
            out[i] = nothing('레어만 어림한다')
        else:
            by.setdefault(it.category, []).append(i)
    for cat, ix in by.items():
        m = (load(cat) or _fit(cat)) if cat in CATS else None
        got = estimate(m, [items[i] for i in ix]) if m and 'why' not in m else [nothing(m['why'] if m else '값 모델이 없는 부위')] * len(ix)
        for i, p in zip(ix, got):
            out[i] = p
    return out


# ---- 보기 ----

def name(c):
    if c.startswith('b:'):
        return c[2:]
    if c.endswith('^'):
        return name(c[:-1]) + ' 높은 굴림'
    if '*' in c:
        return ' + '.join(name(x) for x in c.split('*')) + ' 함께'
    if c in KO:
        return KO[c]
    stat, _, v = c.partition('@')
    try:
        ko = gamedata.stats(f'explicit.{stat}')[0].ko
    except ToolError:
        ko = stat
    return ko + (f' ({float(v):+g})' if v else '')


def _info(m):
    if 'why' in m:
        raise ToolError('not_found', f"{m['category']}: {m['why']}", f"poe price model {m['category']} --refit")
    has = np.count_nonzero(_design(m['cols'], m['rows']), axis=0)
    size = [(hi or lo) if '@' in c and '*' not in c else 1 for c, lo, hi in zip(m['cols'], *m['seen'])]      # 최고 굴림일 때, 단계마다 둔 옵션은 그 단계일 때
    rows = sorted(zip(m['cols'], np.array(m['beta'][1:]) * size, has), key=lambda x: -abs(x[1]))
    return ModelInfo(category=m['category'], at=m['at'], listings=m['n'], half_within=m['half'],
                     factors=tuple((name(c), round(math.exp(b), 2), int(n)) for c, b, n in rows if abs(b) >= 0.05))


def model(category: str | None = None) -> list[ModelInfo]:
    if category is None:
        return [_info(m) for m in map(load, CATS) if m and 'why' not in m]
    _known(category)
    return [_info(load(category) or _fit(category))]


def errors(category) -> TextTable:
    """예상한 값대마다 실제 호가와 얼마나 달랐나"""
    _known(category)
    m = load(category) or _fit(category)
    _info(m)
    return TextTable(f'{category} 값 모델의 오차', ('예상치', '매물', '절반이 드는 폭', '열에 여덟이 드는 폭', '믿을 만한가'),
                     tuple((f'{math.exp(a) / m["div"]:.0f} div부터', str(n), f'×{h:.2f}', f'×{math.exp(lo):.2f}~×{math.exp(hi):.2f}', '예' if n >= MIN_RES and h <= GOOD else '아니오') for a, n, lo, hi, h in m['band']),
                     (f"잰 때 {m['at']}, 매물 {m['n']}개, 검색 {m['srcs']}번. 검색을 통째로 빼고 맞힌 오차다",))


def look(category: str, words: list[str]) -> TextTable:
    """그 옵션의 크기마다 호가가 어떻게 갈리나(두 주 안의 매물). 낱말이 여럿이면 앞의 것은 있어야 하는 조건이고 마지막 것으로 나눈다."""
    _known(category)
    if not words:
        raise ToolError('bad_input', '볼 옵션의 줄임말을 하나 이상 적는다: poe price look armour.gloves 생명')
    keys = [{s.stat.split('.', 1)[-1] for s in gamedata.stats(w)} for w in words]
    size = lambda x, stats: sum((1 if v is None else v) for l in x.item.lines if l.kind not in ('rune', 'enchant') for s, v in l.stats if s in stats)
    found = [(size(x, keys[-1]), x.price.ex) for x in stock(category, 14 * 24) if all(size(x, k) for k in keys[:-1])]
    some = sorted({v for v, _ in found if v})
    edges = some if len(some) <= 6 else [round(float(q), 1) for q in np.unique(np.quantile([v for v, _ in found if v], (0, .2, .4, .6, .8)))]
    rows = []
    for lo, hi in zip([None, *edges], [None, *edges[1:], math.inf]):
        ex = [p for v, p in found if (not v if lo is None else v and lo <= v < hi)]
        if ex:
            rows.append(('없음' if lo is None else f'{lo:g}' if some == edges else f'{lo:g}부터', str(len(ex)), *(f'{np.quantile(ex, q):.3g}' for q in (.1, .5, .9))))
    return TextTable(f'{category} · {" · ".join(words)}', (words[-1], '매물', '싼 쪽 10% (ex)', '가운데', '비싼 쪽 10%'), tuple(rows), ('두 주 안에 본 레어의 호가다. 팔린 값이 아니다',))
