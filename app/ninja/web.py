"""poe.ninja 빌드 화면이 부르는 API를 읽는다. 맥 Chrome의 빌린 탭 안에서 같은 출처 fetch로만 묻고, 요청 사이에 GAP초를 쉰다.

답은 ninja/<주소의 해시>.bin에 두고 다시 쓴다. 판(version)은 화면을 열어 알아내고 3일 쓴다(표본을 이어 쓰려고).
검색의 답은 protobuf다. 형식 문서가 없어 필드 번호로 읽는다(pb). 모양이 바뀌면 raw로 본다.
"""
import base64, contextlib, datetime, hashlib, json, os, re, time, urllib.parse

from app import base
from app.base import ToolError
from .economy import KST, age_h, saved_only

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    _WC = json.load(_f)['web']

SITE = _WC['site']
GAP = _WC['gap']
OK = tuple(_WC['ok_prefixes'])
FETCH = """async () => { const r = await fetch(%s, {credentials: 'include'}); const b = new Uint8Array(await r.arrayBuffer());
 let s = ''; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
 return [r.status, btoa(s)]; }"""


def shape(what):
    return ToolError('outside', f'poe.ninja 답의 모양이 다르다: {what}', 'poe usage net으로 화면이 부르는 주소를 다시 본다')


class Web:
    """with 안에서만 산다. 탭은 저장한 답이 없어 처음 물을 때 빌린다."""

    def __enter__(self):
        self._tab = self._held = self._lock = None
        self._last = 0.0
        self.oldest = time.time()           # 이 안에서 쓴 검색 답 가운데 가장 먼저 받은 때. 판 번호는 자료의 때가 아니다
        return self

    def __exit__(self, *a):
        try:
            if self._held:
                self._held.__exit__(*a)
        finally:
            if self._lock:
                self._lock.__exit__(*a)

    def tab(self, page=None):
        if saved_only():
            raise ToolError('outside', '저장한 답이 없다(POE_MARKET=saved라 묻지 않는다)')
        if not self._tab:
            lock = base.locked(base.var('ninja', 'tab'), 300)       # 요청 간격을 모든 프로세스가 함께 지킨다
            lock.__enter__()
            self._lock = lock
            held = base.tab('poe2builds')
            self._tab = held.__enter__()
            self._held = held
            league = re.sub(r'[^a-z0-9]', '', base.config().league.lower())
            self._tab.navigate(SITE + (page or '/poe2/builds/' + league), timeout_s=90)
            time.sleep(6)
        return self._tab

    def calls(self, page=None):
        return [x for x in self.tab(page).network().splitlines() if re.search(r'https://poe\.ninja/\S*api/', x)]

    def get(self, path, max_age_s=None):
        """GET -> bytes. max_age_s=None이면 저장한 답을 계속 쓴다."""
        if not path.startswith(OK):
            raise ToolError('bad_input', '읽는 주소는 ' + ', '.join(OK))
        fn = base.var('ninja', hashlib.sha1(path.encode()).hexdigest()[:20] + '.bin')
        if os.path.exists(fn) and (max_age_s is None or saved_only() or time.time() - os.path.getmtime(fn) < max_age_s):
            if '/search?' in path:
                self.oldest = min(self.oldest, os.path.getmtime(fn))
            with open(fn, 'rb') as f:
                return f.read()
        tab = self.tab()
        time.sleep(max(0, self._last + GAP - time.time()))
        res = tab.script(FETCH % json.dumps(path), timeout_s=90)
        self._last = time.time()
        if not isinstance(res, list) or len(res) != 2:
            raise shape(str(res)[:200])
        body = base64.b64decode(res[1])
        if res[0] == 404:
            raise ToolError('not_found', 'poe.ninja에 없다: ' + urllib.parse.unquote(path.partition('?')[2] or path))
        if res[0] != 200:
            raise ToolError('outside', f'poe.ninja가 {res[0]}으로 답했다: {path.partition("?")[0]} {body[:120]!r}')
        tmp = f'{fn}.{os.getpid()}.tmp'                              # base.write는 글만 쓴다
        with open(tmp, 'wb') as f:
            f.write(body)
        os.replace(tmp, fn)
        return body

    def version(self):
        """화면이 부른 검색 주소에서 (판, 리그의 짧은 이름)을 얻는다."""
        p, league = base.var('ninja', 'version.json'), base.config().league
        try:
            with open(p, encoding='utf-8') as f:
                v = json.load(f)
            if v.get('league', league) == league and (saved_only() or age_h(v['at_iso']) < 72):
                return v
        except FileNotFoundError:
            pass
        m = re.search(r'/poe2/builds/([0-9a-f]{64})/search\?overview=([\w-]+)', '\n'.join(self.calls()))
        if not m:
            raise shape('화면에서 판을 못 찾음')
        v = {'at_iso': base.now(), 'league': league, 'version': m[1], 'overview': m[2]}
        base.write(p, json.dumps(v, ensure_ascii=False))
        return v

    def taken(self):
        """쓴 검색 답을 받은 때. 판 번호는 같은 채로 자료가 새로워지므로 판을 알아낸 때를 쓰지 않는다."""
        return datetime.datetime.fromtimestamp(self.oldest, KST).isoformat(timespec='seconds')

    def forget(self):
        """닌자가 지난 판을 더 주지 않는다. 다음에 화면에서 새로 알아낸다."""
        with contextlib.suppress(FileNotFoundError):
            os.unlink(base.var('ninja', 'version.json'))

    def search_path(self, query):
        v = self.version()
        return f"/api/protected/poe2/builds/{v['version']}/search?overview={v['overview']}" + ('&' + query if query else '')

    def names(self, h):
        """이름 사전(NDIC v2): 머리 24바이트, [묶음 크기, 묶음 수, 개수, (글 시작, 길이 시작)×묶음 수], 길이 varint들, 이어 붙인 글."""
        b = self.get('/api/lookup/poe2/builds/dictionary/' + h)
        u = lambda i: int.from_bytes(b[i:i + 4], 'little')
        if b[:4] != b'NDIC' or u(4) != 2:
            raise shape(f'이름 사전 {b[:8]!r}')
        i, lens, out = 36 + 8 * u(28), [], []
        for _ in range(u(32)):
            n, i = _varint(b, i)
            lens.append(n)
        if i + sum(lens) != len(b):
            raise shape('이름 사전의 길이')
        for n in lens:
            out.append(b[i:i + n].decode('utf-8'))
            i += n
        return out

    def search(self, **kw):
        """-> {total, dims: {무엇: {이름: 명수}}, rows: [{name, account, level, class, dps, life, es, ehp}]}. rows는 많아야 100명(sort가 없으면 레벨 높은 순).

        값이 여럿인 조건은 목록으로 준다(skills=['Stampede', 'Ancestral Cry']: 둘 다 쓰는 사람, items=['!이름']: 안 낀 사람).
        닌자는 모르는 이름의 조건을 말없이 버리고 나머지로 답한다. 그래서 조건이 먹었는지 이 답 안에서 본다.
        받은 때가 다른 답과 명수를 견주지 않는다. 같은 판에서도 명수가 하루에 크게 바뀐다.
        """
        max_age_s = kw.pop('max_age_s', None)
        body = self.get(self.search_path(urllib.parse.urlencode({k: x for k, x in kw.items() if x}, doseq=True)), max_age_s)
        try:
            res, dims, dicts, cols, known = {'total': 0, 'dims': {}}, [], {}, {}, {}
            for f, x in pb(dict(pb(body))[1]):
                if f == 1:
                    res['total'] = x
                elif f == 2:
                    dims.append(pb(x))
                elif f == 6:
                    d = dict(pb(x))
                    dicts[d[1].decode()] = d[2].decode()
                elif f == 12:
                    p = pb(x)
                    cols[dict(p)[1].decode()] = p
            for p in dims:
                d = dict(p)
                nm, cnt = self.names(dicts[d[2].decode()]), {}
                for f, x in p:
                    if f == 3:
                        e = dict(pb(x))
                        cnt[nm[e.get(1, 0)]] = e.get(2, 0)
                res['dims'][d[1].decode()] = cnt
                known[d[1].decode()] = set(nm)
            text = lambda c: [x.decode() for f, x in cols[c] if f == 7]
            people, accounts, levels = text('name'), text('account'), _ints(cols['level'])
            jobs = [self.names(dicts['class'])[i] for i in _ints(cols['class'])]
            none, dps = [None] * len(people), f"{kw.get('sort')}.total"
            columns = {'name': people, 'account': accounts, 'level': levels, 'class': jobs, 'dps': [_short(x) for x in text(dps)] if dps in cols else none,
                       'life': _ints(cols['life']) if 'life' in cols else none, 'es': _ints(cols['energyshield']) if 'energyshield' in cols else none,
                       'ehp': [_short(x) for x in text('ehp__str')] if 'ehp__str' in cols else none}
            if len({len(x) for x in columns.values()}) > 1:
                raise ValueError('열의 길이 ' + str({k: len(x) for k, x in columns.items()}))
            res['rows'] = [dict(zip(columns, r)) for r in zip(*columns.values())]
        except (KeyError, IndexError, ValueError, AttributeError, TypeError) as e:
            raise shape(f'검색 ({type(e).__name__} {e})') from e
        for dim in ('class', 'skills', 'items', 'allskills', 'keypassives', 'anointed', 'affinities'):
            for x in [kw[dim]] if isinstance(kw.get(dim), str) else kw.get(dim) or ():
                name, want = (x[1:], 0) if x.startswith('!') else (x, res['total'])
                if name not in known[dim]:
                    raise ToolError('bad_input', f'poe.ninja에 그런 이름이 없다: {name}', '닌자에 나온 영어 그대로 적는다. 직업과 스킬은 poe usage top에 나온다')
                if dim == 'skills' and want and name not in res['dims'][dim]:      # 스킬과 보조 젬은 이름 사전이 같다
                    raise ToolError('bad_input', f'{name}을 주 스킬로 쓰는 사람이 없다', '보조 젬이나 다른 젬이면 --gem으로 적는다')
                if res['dims'][dim].get(name, 0) != want:
                    raise shape(f"{dim} 조건이 안 먹음: {x} {res['dims'][dim].get(name, 0)} != {want}")
        if kw.get('sort') and res['rows']:
            if dps not in cols:
                raise ToolError('bad_input', f"poe.ninja가 {kw['sort'].removeprefix('dps-')}의 DPS를 주지 않는다", 'DPS가 있는 공격 스킬로 차례를 정하거나 --sort를 뺀다')
            order = [r['dps'] for r in res['rows'] if r['dps'] is not None]
            if order != sorted(order, reverse=True):
                raise shape('DPS 차례가 안 먹음')
        lo, hi = int(kw.get('min-level') or 0), int(kw.get('max-level') or 1000)
        if not all(lo <= r['level'] <= hi for r in res['rows']):
            raise shape(f'레벨 조건이 안 먹음 {lo}~{hi}')
        return res

    def _of_person(self, what, account, name, max_age_s):
        v = self.version()
        q = urllib.parse.urlencode({'account': account, 'name': name, 'overview': v['overview'], 'timeMachine': ''})
        return json.loads(self.get(f"/api/protected/characters/poe2/builds/{v['version']}/{what}?{q}", max_age_s))

    def person(self, account, name, max_age_s=None):
        return self._of_person('character', account, name, max_age_s)

    def pob(self, account, name, max_age_s=None):
        """PoB 코드. 화면은 'Copy PoB code'를 누를 때만 부르므로 usage net에는 안 나온다."""
        try:
            return self._of_person('pob-export', account, name, max_age_s)['export']
        except (KeyError, TypeError, ValueError) as e:
            raise shape(f'PoB 코드 ({type(e).__name__} {e})') from e


def _varint(b, i):
    n = s = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 127) << s
        if c < 128:
            return n, i
        s += 7


def _ints(col):
    """수의 열: varint를 이어 붙인 것."""
    b, i, out = b''.join(x for f, x in col if f == 6), 0, []
    while i < len(b):
        n, i = _varint(b, i)
        out.append(n)
    return out


def _short(t):
    """닌자가 줄여 적은 수 "105k" -> 105000.0. 모르는 모양은 None."""
    m = re.fullmatch(r'([\d.]+)([kmb]?)', t.replace(',', '').lower())
    return float(m[1]) * {'': 1, 'k': 1e3, 'm': 1e6, 'b': 1e9}[m[2]] if m else None


def pb(b):
    """protobuf 한 메시지 -> [(필드 번호, 값)]. 길이 있는 값은 bytes 그대로. 메시지가 아니면 ValueError."""
    out, i = [], 0
    try:
        while i < len(b):
            k, i = _varint(b, i)
            f, w = k >> 3, k & 7
            if not f:
                raise ValueError('필드 0')
            if w == 0:
                v, i = _varint(b, i)
            elif w in (1, 2, 5):
                n = 8 if w == 1 else 4
                if w == 2:
                    n, i = _varint(b, i)
                v, i = b[i:i + n], i + n
            else:
                raise ValueError(f'wire {w}')
            if i > len(b):
                raise ValueError('길이 초과')
            out.append((f, v))
    except IndexError:
        raise ValueError('끝이 잘림') from None
    return out


def _dump(b, depth=0, width=6):
    """형식을 모르는 protobuf를 사람이 볼 줄로(같은 필드는 앞 width개만)."""
    out, seen, pad = [], {}, '  ' * depth
    for f, v in pb(b):
        seen[f] = seen.get(f, 0) + 1
        if seen[f] > width:
            continue
        if isinstance(v, int):
            out.append(f'{pad}{f}: {v}')
            continue
        try:
            s = v.decode('utf-8')
            if s.isprintable():
                out.append(f'{pad}{f}: "{s[:200]}"')
                continue
        except UnicodeDecodeError:
            pass
        try:
            out += [f'{pad}{f}: {{'] + _dump(v, depth + 1, width) + [pad + '}']
        except ValueError:
            out.append(f'{pad}{f}: <{len(v)}바이트 {v[:16].hex()}>')
    return out + [f'{pad}({f}번 필드 모두 {n}개)' for f, n in seen.items() if n > width]


def raw(address: str) -> str:
    """address = API 주소, 'search?class=…'(판을 붙여 준다), 'net'이나 'net /poe2/…'(그 화면이 부르는 주소 목록)."""
    with Web() as w:
        if address == 'net' or address.startswith('net '):
            page = address[4:].strip() or None
            if page and not page.startswith(('/poe2/builds', '/poe2/profile')):
                raise ToolError('bad_input', '/poe2/builds, /poe2/profile 화면만 연다')
            return '\n'.join(w.calls(page))
        b = w.get(w.search_path(address.partition('?')[2]) if address.startswith('search') else address, 3600)
    try:
        return json.dumps(json.loads(b), ensure_ascii=False, indent=1)
    except ValueError:
        try:
            return '\n'.join(_dump(b))
        except ValueError:
            return '모르는 형식 ' + repr(b[:4000])


def shared_pob(number: str) -> str:
    """공유 주소 poe.ninja/poe2/pob/<번호>의 PoB 코드"""
    with Web() as w:
        return w.get(f'/poe2/pob/raw/{number}').decode('utf-8', 'replace')
