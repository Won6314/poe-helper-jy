"""거래소에 요청을 보내는 하나뿐인 곳. 검색과 받기는 로그인한 PoB로 글로벌에만 묻는다(사용자 12-30). 카카오와 글로벌의 매물은 같다. 카카오에는 한국어 이름 목록과 상인 이력만 묻는다.

한도에 걸리거나 거래소가 막으면 멈춘다. 다른 길로 돌아가지 않는다.
POE_MARKET=saved면 아무것도 보내지 않고 app/samples/e2e/market/*.json({"at", "body", "search", "entries"})의 답만 쓴다.
POE_MARKET=kakao면(웹 화면만) PoB가 안 될 때 카카오에 묻는다.
"""
import functools, glob, itertools, json, os, urllib.error, urllib.parse, urllib.request
from dataclasses import dataclass, replace
from app import account, base, gamedata
from app.base import ToolError
from . import limit

SAVED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'samples', 'e2e', 'market')
MOST = 4                    # 한 번 찾을 때 나눠 묻는 영어 이름의 수


@dataclass(frozen=True)
class Answer:
    at: str                     # 거래소가 답한 때. 저장된 답이면 그것을 받은 때
    total: int
    cut: bool                   # 맞는 것이 너무 많아(1만 건 안팎) 일부만 담아 준 답. 담은 것 안에서만 싼 순이다
    raws: dict[str, dict | None]     # 매물 번호 → 원문. None = 사라짐. 덜 온 답에서 모르는 것은 넣지 않는다
    via: str
    why: str | None             # 카카오로 간 까닭
    note: str | None            # 덜 받은 까닭
    missed: bool = False        # 영어 이름 가운데 못 물은 것이 있다. 더 싼 것이 거기 있을 수 있다
    runs: tuple[tuple[str, ...], ...] = ()     # 거래소가 준 번호의 차례(싼 순). 나눠 물은 영어 이름마다 한 줄. 받지 않기로 한 것도 들어 있다


def saved():
    return os.environ.get('POE_MARKET') == 'saved'


@functools.cache
def _answers():
    out = []
    for path in sorted(glob.glob(os.path.join(SAVED, '*.json'))):
        with open(path, encoding='utf-8') as f:
            x = json.load(f)
        if miss := {'at', 'body', 'search', 'entries'} - set(x):
            raise ToolError('bad_input', f"{path}: 저장한 답에 없는 칸이 있다: {', '.join(sorted(miss))}")
        out.append(x)
    return out


def now():
    """지금. 저장된 답으로 돌 때는 그 가운데 마지막으로 받은 때다. 그래야 며칠 뒤에도 '올린 지 이틀 안'이 같은 매물을 고른다"""
    return max(x['at'] for x in _answers()) if saved() and _answers() else base.now()


# ---- 답 읽기 ----

def _body(r, policy):
    """{'status', 'headers', 'body'} -> 본문. 한도를 세고, 거절이면 오류를 낸다"""
    limit.after(policy, r['status'], r['headers'])
    b = r['body']
    if r['status'] == 200 and isinstance(b, dict):
        return b
    err = b.get('error') if isinstance(b, dict) else None
    say = (err.get('message') if isinstance(err, dict) else None) or json.dumps(b, ensure_ascii=False)[:200]
    if r['status'] in (401, 403):
        if policy.endswith('_pob'):
            raise ToolError('not_set', '거래소가 PoB의 로그인을 거절했다', 'poe account login')
        raise ToolError('not_set', '거래소가 로그인을 거절했다', '맥 Chrome에서 거래소에 다시 로그인한다')
    raise ToolError('bad_input' if r['status'] == 400 else 'outside', f"거래소가 거절했다({r['status']}): {say}")


def _http(url, body=None):
    req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, {'Content-Type': 'application/json', 'User-Agent': 'poe2-helper/0.1', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, headers, raw = r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        status, headers, raw = e.code, dict(e.headers), e.read()
    except OSError as e:
        raise ToolError('outside', f'거래소에 닿지 못했다: {e}') from None
    try:
        got = json.loads(raw)
    except ValueError:
        got = {'raw': raw.decode('utf-8', 'replace')[:300]}
    return {'status': status, 'headers': headers, 'body': got}


def _fetch(ask, ids, policies, patient, ready, have=0):
    """매물을 10개씩 받는다. ready면 첫 묶음의 자리는 이미 잡았다. have = 이미 가진 것의 수. 도중에 한도에 걸리면 받은 데까지(가진 것이 있으면 0개여도) 준다 -> (번호마다 원문, 덜 받은 까닭)"""
    raws = {}
    for i in range(0, len(ids), 10):
        ten = ids[i:i + 10]
        try:
            if i or not ready:
                limit.reserve(policies, patient)
            got = _body(ask(ten), policies[0]).get('result') or []
        except ToolError as e:
            if e.code != 'blocked' or not (raws or have):
                raise
            return raws, f'{e.say}. 매물은 {len(raws)}개까지만 {"새로 " if have else ""}받았다'
        here = {e['id']: e for e in got if e and e.get('id')}
        raws.update({k: here.get(k) for k in ten if k in here or len(got) == len(ten)})
    return raws, None


# ---- 로그인한 PoB ----

def _unique(ko):
    """젬과 이름이 같은 고유가 있어(이중성 = 고유 Duality, 젬 Duplicity) 고유의 이름에서만 찾는다"""
    r = gamedata.name(ko)
    return (r.en,) if r and r.group == 'Unique' else tuple(x.en for x in gamedata.names('Unique') if x.ko == ko)


def _names(text, what, find=gamedata.english):
    """검색에 쓸 영어 이름들. 영어로 적은 것은 그대로"""
    if not text or text.isascii():
        return (text,)
    ens = find(text)
    if not ens:
        raise ToolError('bad_input', f'모르는 {what}: {text}', '게임에 보이는 이름을 그대로, 처음부터 끝까지 적는다')
    return ens


def _english(body):
    """글로벌이 알아듣는 검색문들. 한국어 이름 하나에 영어가 여럿이면(유물 = Remains, Remnant, Relic) 하나씩 따로 묻는다"""
    q = body['query']
    terms = _names(q.get('term'), '이름')
    terms = [t for t in terms if not any(t != o and t.startswith(o) for o in terms)]      # 거래소는 앞부분만 맞아도 찾는다: Corpse Finger가 Corpse Fingers까지 준다
    ways = [dict(zip(('type', 'name', 'term'), x)) for x in itertools.product(_names(q.get('type'), '베이스'), _names(q.get('name'), '고유', _unique), terms)]
    if len(ways) > MOST:
        raise ToolError('bad_input', f"영어 이름이 {len(ways)}개라 한 번에 못 찾는다: {', '.join(' '.join(filter(None, w.values())) for w in ways)}", '이 가운데 하나를 영어로 적는다')
    return [{**body, 'query': {**q, **{k: v for k, v in w.items() if v}}} for w in ways]


def _by_pob(use, reserve, patient):
    """자리를 잡고 PoB를 빌려 use(pob)를 한다"""
    limit.reserve(reserve, patient)
    with account.open_pob() as p:
        return use(p)


def _kakao(path, body=None):
    return _http(f"{base.config().kakao['base']}/{path}", body)


def _to_kakao(e):
    """PoB가 안 될 때 카카오에 묻나. 웹 화면(app/web의 도커)만 그런다: PoB 로그인을 갖지 않고 켜지기 때문이다. 화면에서 로그인을 끝까지 마치는 것이 확인되면 지운다(12-30)"""
    if os.environ.get('POE_MARKET') != 'kakao' or e.code not in ('not_set', 'busy', 'engine', 'outside'):      # 한도(blocked)는 넘어가지 않는다
        return False
    base.log('market', 'kakao', why=e.say)
    return True


def _league():
    return urllib.parse.quote(base.config().league)


def _partial(s):
    return bool(s.get('inexact')) or (s.get('total') or 0) >= 10000


# ---- 밖에서 부르는 것 ----

def search(body: dict, count: int, patient: bool, pick=None) -> Answer:
    """검색 하나와 앞쪽 매물 count개. 영어 이름이 여럿이라 나눠 물었으면 합친 답이고, 매물은 물은 차례대로다. pick(번호들)이 그 가운데 받을 것을 고른다(안 주면 모두)"""
    if saved():
        x = next((x for x in _answers() if x['body'] == body), None)
        if not x:
            raise ToolError('outside', 'POE_MARKET=saved인데 저장한 답에 없는 검색이다: ' + json.dumps(body['query'], ensure_ascii=False)[:300])
        ids = (x['search'].get('result') or [])[:count]
        have = {e['id']: e for e in x['entries'] if e}
        return Answer(x['at'], x['search'].get('total') or 0, _partial(x['search']), {i: have[i] for i in (pick(ids) if pick else ids) if i in have}, 'PoB', None, None, runs=(tuple(ids),))
    keep = os.environ.get('POE_MARKET_KEEP')      # 시험에 쓸 답을 이 폴더에 남긴다. 저장된 답과 같은 모양이라 매물을 다 받는다

    def run(s, ask, policies, via, why=None):
        ids = (s.get('result') or [])[:count]
        want = pick(ids) if pick and not keep else ids
        if ids and not want:
            limit.back(policies[0])
        raws, stop = _fetch(ask, want, policies, patient, True, len(ids) - len(want))
        if keep:
            base.write(os.path.join(keep, s['id'][-24:] + '.json'), json.dumps({'at': base.now(), 'body': body, 'search': s, 'entries': list(raws.values())}, ensure_ascii=False))
        return Answer(base.now(), s.get('total') or 0, _partial(s), raws, via, why, stop, runs=(tuple(ids),))

    def pob(p, en):
        s = _body(p.search(en), 'search_pob')
        return run(s, lambda ten: p.fetch(ten, s['id']), ('fetch_pob',), 'PoB')
    out, ways = [], _english(body)
    for en in ways:
        try:
            out.append(_by_pob(lambda p: pob(p, en), ('search_pob', 'fetch_pob'), patient))
        except ToolError as e:
            if out and e.code == 'blocked':      # 앞에서 받은 것은 살린다
                out[-1] = replace(out[-1], missed=True, note=f'영어 이름 {len(ways)}개 가운데 {len(out)}개까지만 찾았다: {e.say}')
                break
            if out or any(g['type'] == 'weight' for g in body['query']['stats']) or not _to_kakao(e):      # 무게를 곱한 합은 로그인하지 않은 카카오가 거절한다
                raise
            limit.reserve(('search', 'fetch'), patient)
            s = _body(_kakao(f'search/poe2/{_league()}', body), 'search')
            return run(s, lambda ten: _kakao(f"fetch/{','.join(ten)}?query={s['id']}"), ('fetch',), '카카오', e.say)
    if len(out) == 1:
        return out[0]
    return replace(out[0], missed=out[-1].missed, total=sum(a.total for a in out), cut=any(a.cut for a in out), raws={k: v for a in out for k, v in a.raws.items()}, runs=tuple(r for a in out for r in a.runs), note=' · '.join(a.note for a in out if a.note) or None)


def fetch(ids: list[str], patient: bool) -> dict[str, dict | None]:
    """매물 번호로 다시 받기만 한다 -> 번호마다 원문"""
    if not ids:
        return {}
    if saved():
        have = {e['id']: e for x in _answers() for e in x['entries'] if e}
        return {i: have[i] for i in ids if i in have}
    try:
        return _by_pob(lambda p: _fetch(lambda ten: p.fetch(ten, ''), ids, ('fetch_pob',), patient, True), ('fetch_pob',), patient)[0]
    except ToolError as e:
        if not _to_kakao(e):
            raise
    return _fetch(lambda ten: _kakao(f"fetch/{','.join(ten)}?query="), ids, ('fetch',), patient, False)[0]


def data(name: str) -> list[dict]:
    """data/stats, items, static의 묶음들. 한도가 없는 이름 목록이다"""
    if saved():
        raise ToolError('outside', 'POE_MARKET=saved에서는 이름 목록을 받지 않는다')
    r = _kakao(f'data/{name}')
    if r['status'] != 200 or 'result' not in r['body']:
        raise ToolError('outside', f"거래소가 이름 목록({name})을 주지 않았다({r['status']})")
    return r['body']['result']


# ---- 맥 Chrome의 로그인으로만 되는 것: 상인 이력 ----

_JS = """async () => {
 const a = %s;
 const r = await fetch(a.url, {method: a.body === null ? 'GET' : 'POST', headers: {'Accept': 'application/json', 'Content-Type': 'application/json'},
   body: a.body === null ? undefined : JSON.stringify(a.body), credentials: 'include'});
 const h = {}; r.headers.forEach((v, k) => { if (k.startsWith('x-rate-limit') || k === 'retry-after') h[k] = v; });
 const t = await r.text(); let b; try { b = JSON.parse(t); } catch (e) { b = {raw: t.slice(0, 300)}; }
 return {status: r.status, headers: h, body: b};
}"""


def site_fetch(url: str, body: dict | None = None) -> dict:
    """로그인한 Chrome의 같은 출처 탭에서 한 번 받는다. 쿠키는 탭 밖으로 나오지 않는다"""
    u = urllib.parse.urlsplit(url)
    with base.tab('poe2site') as t:
        t.navigate(f'{u.scheme}://{u.netloc}/robots.txt', 30)
        r = t.script(_JS % json.dumps({'url': url, 'body': body}, ensure_ascii=False), 30)
    if not isinstance(r, dict) or 'status' not in r:
        raise ToolError('outside', f'맥 Chrome의 답을 못 읽었다: {str(r)[:200]}')
    return r


def history() -> list[dict]:
    """내가 판 것의 원문들. 거래소가 최근 것만 준다"""
    if saved():
        raise ToolError('outside', 'POE_MARKET=saved에서는 상인 이력을 받지 않는다')
    limit.reserve(('history',))
    return _body(site_fetch(f"{base.config().kakao['base']}/history/poe2/{_league()}"), 'history').get('result') or []
