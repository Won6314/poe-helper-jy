"""정복자의 성 100곳을 어느 진영이 언제 차지했나. GGG의 공개 API에서 받아 앞의 것과 견주고, 바뀐 것만 남긴다.

데몬이 30분에 한 번, 사람이 명령을 부를 때 바로 받는다. 어느 쪽이든 마지막에 물은 지 5분이 안 됐으면 다시 묻지 않는다(사용자 12-31).
성의 이름은 이 API에 없다. 번호와 자리로 보인다. 차지한 사람의 계정 이름은 남기지 않는다.
"""
import datetime, http.client, json, math, re, time, urllib.error, urllib.parse, urllib.request

from app import base
from app.base import ToolError
from app.contracts import CastleReport, CastleRow

URL = 'https://web.poecdn.com/api/endgame-castles/'
WHO = 'poe-helper-jy (+https://github.com/Won6314/poe-helper-jy)'      # GGG가 물은 쪽을 알 수 있게 적는 것. 사용자의 것은 넣지 않는다
AUTO_SEC, GAP_SEC = 1800, 300
MOST_WAIT_SEC = 6 * 3600              # 거듭 실패하면 30분, 1시간, 2시간 … 여기까지 늘린다
KEEP_SEC = 30 * 86400
KO = {'Karui': '카루이', 'Ezomyte': '에조미어', 'Maraketh': '마라케스'}
STATE = {'UnderAttack': '공격받는 중', 'Destroyed': '무너짐'}
SIDES = ('동쪽', '북동쪽', '북쪽', '북서쪽', '서쪽', '남서쪽', '남쪽', '남동쪽')
KST = datetime.timezone(datetime.timedelta(hours=9))


def _path():
    return base.var('content', 'castles.json')


def _load():
    try:
        with open(_path(), encoding='utf-8') as f:
            d = json.load(f)
    except (FileNotFoundError, ValueError):
        d = {}
    league = base.config().league
    return d if d.get('league') == league else {'league': league, 'at': None, 'tried': 0, 'wait': 0, 'fails': 0, 'began': None, 'castles': {}, 'changes': []}


def _iso(sec):
    return datetime.datetime.fromtimestamp(sec, KST).isoformat(timespec='seconds')


def _sec(iso):
    return datetime.datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()


def _download(league):
    """-> {번호: 성}. 못 받으면 ToolError. until은 서버가 기다리라고 한 때"""
    try:
        with urllib.request.urlopen(urllib.request.Request(URL + urllib.parse.quote(league), headers={'User-Agent': WHO}), timeout=20) as r:
            rows = json.loads(r.read().decode('utf-8'))['data']
        got = {str(c['index']): {'x': c['block_x'], 'y': c['block_y'], 'faction': c['faction'], 'captured': c['captured'] and _iso(_sec(c['captured'])), 'near': c['adjacent_castle_indices'],
                                 'state': [k for k, on in (c.get('flags') or {}).items() if on]} for c in rows}
    except urllib.error.HTTPError as e:
        after = e.headers.get('Retry-After') or ''
        raise ToolError('outside', f'성 자료를 못 받았다({e.code})', until=_iso(time.time() + int(after)) if after.isdigit() else None) from None
    except (OSError, http.client.HTTPException) as e:
        raise ToolError('outside', f'성 자료를 못 받았다({e})') from None
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ToolError('outside', f'성 자료의 모양이 바뀌었다({type(e).__name__}: {e})') from None
    if not got:
        raise ToolError('outside', '성 자료가 비어 있다')
    return got


def changed(old, new):
    """앞의 것과 지금 것 -> 바뀐 성. 차지한 시각만 새로우면 그사이 뺏겼다 되찾은 것이라 이것도 바뀐 것이다"""
    return [{'index': int(i), 'from': old[i]['faction'], 'to': c['faction'], 'captured': c['captured']} for i, c in new.items()
            if i in old and (c['faction'], c['captured']) != (old[i]['faction'], old[i]['captured'])]


def _ready(d, gap):
    """다시 물어도 되는 때"""
    return max(d['tried'] + gap, d['wait'])


def castles_poll(by_hand: bool = False) -> str | None:
    """물을 때가 됐으면 받아 견준다. 답: 못 받은 까닭. 받았거나 아직 때가 아니면 None"""
    with base.locked(_path(), 30):
        d, now = _load(), time.time()
        if now < _ready(d, GAP_SEC if by_hand else AUTO_SEC):
            return None
        d['tried'] = now
        try:
            new = _download(d['league'])
        except ToolError as e:
            d['fails'] += 1
            d['wait'] = max(now + min(AUTO_SEC * 2 ** (d['fails'] - 1), MOST_WAIT_SEC), _sec(e.until) if e.until else 0)
            base.write(_path(), json.dumps(d, ensure_ascii=False))
            base.log('content', 'castles_failed', error=e.say, wait=_iso(d['wait']))
            return e.say
        more = changed(d['castles'], new)
        d.update(at=_iso(now), began=d['began'] or _iso(now), fails=0, wait=0, castles=new, changes=[c for c in d['changes'] if not c['captured'] or _sec(c['captured']) > now - KEEP_SEC] + more)
        base.write(_path(), json.dumps(d, ensure_ascii=False))
        base.log('content', 'castles', changed=len(more))
        return None


def place(x, y):
    """성의 칸 번호 -> (오른쪽, 위, 방향). 아틀라스는 비스듬히 그려져 x가 늘면 오른쪽 위, y가 늘면 왼쪽 위로 간다"""
    right, up = x - y, x + y
    return right, up, SIDES[round(math.degrees(math.atan2(44 * up, 54 * right)) / 45) % 8] if right or up else '가운데'


def since_when(text, now=None):
    """'3h', '90m', '2d', '14:00'(지난 그 시각), '12-31 09:00' -> 초"""
    now = time.time() if now is None else now
    if m := re.fullmatch(r'(\d+(?:\.\d+)?)(m|h|d|분|시간|일)', text.strip()):
        return now - float(m[1]) * {'m': 60, '분': 60, 'h': 3600, '시간': 3600, 'd': 86400, '일': 86400}[m[2]]
    here = datetime.datetime.fromtimestamp(now, KST)
    try:
        if m := re.fullmatch(r'(\d{1,2}):(\d\d)', text.strip()):
            t = here.replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
            return (t if t <= here else t - datetime.timedelta(days=1)).timestamp()
        if m := re.fullmatch(r'(\d{1,2})-(\d{1,2}) (\d{1,2}):(\d\d)', text.strip()):
            t = here.replace(month=int(m[1]), day=int(m[2]), hour=int(m[3]), minute=int(m[4]), second=0, microsecond=0)
            return (t if t <= here else t.replace(year=t.year - 1)).timestamp()
    except ValueError:
        pass
    raise ToolError('bad_input', f"때는 3h, 90m, 2d, 14:00, '12-31 09:00'처럼 적는다: {text}")


def _marks_path():
    return base.var('content', 'castle-marks.json')


def marks():
    """사용자가 밝혀 뒀다고 표시한 성 {번호: 붙인 이름}. 이름은 비어 있을 수 있다. 리그마다 따로다"""
    try:
        with open(_marks_path(), encoding='utf-8') as f:
            return json.load(f).get(base.config().league, {})
    except FileNotFoundError:
        return {}


def castles_mark(indices: tuple[int, ...], on: bool = True, name: str | None = None) -> CastleReport:
    """성을 표시하거나(이름도 붙인다) 표시를 지운다 -> 표시한 성 모두"""
    known = _known()['castles']
    if lost := [i for i in indices if str(i) not in known]:
        raise ToolError('not_found', f'그런 번호의 성이 없다: {", ".join(map(str, lost))}. poe castles list로 본다')
    if name and len(indices) > 1:
        raise ToolError('bad_input', '이름은 성 하나에만 붙인다')
    with base.locked(_marks_path(), 5):
        mine, league = dict(marks()), base.config().league
        for i in map(str, indices):
            if on:
                mine[i] = mine.get(i, '') if name is None else ' '.join(name.split())
            else:
                mine.pop(i, None)
        try:
            with open(_marks_path(), encoding='utf-8') as f:
                kept = json.load(f)
        except FileNotFoundError:
            kept = {}
        base.write(_marks_path(), json.dumps({**kept, league: mine}, ensure_ascii=False))
    return report(_known(), None, mine=True)


def report(d, since, why=None, mine=False):
    """since가 None이면 바뀌지 않은 성까지 모두. mine이면 표시한 성만"""
    rows, mark = [], marks()
    for i, c in d['castles'].items():
        past = sorted((x for x in d['changes'] if x['index'] == int(i) and x['captured'] and _sec(x['captured']) >= since), key=lambda x: x['captured']) if since is not None else []
        if mine and i not in mark or since is not None and not past and not (c['captured'] and _sec(c['captured']) >= since):
            continue
        right, up, side = place(c['x'], c['y'])
        owners = (c['faction'],) if since is None else (past[0]['from'], *(x['to'] for x in past)) if past else (None, c['faction'])      # 모으기 전에 바뀐 것은 이전 주인을 모른다
        rows.append(CastleRow(index=int(i), side=side, right=right, up=up, owners=tuple(KO.get(o, o) for o in owners), captured=c['captured'] or (past[-1]['captured'] if past else ''),
                              state=tuple(STATE.get(s, s) for s in c['state']), near=tuple(c['near']), mine=i in mark, name=mark.get(i) or None))
    count = {}
    for c in d['castles'].values():
        k = KO.get(c['faction'], c['faction']) or '없음'
        count[k] = count.get(k, 0) + 1
    return CastleReport(at=d['at'], since=None if since is None else _iso(since), again=_iso(_ready(d, GAP_SEC)), began=d['began'], factions=dict(sorted(count.items(), key=lambda x: -x[1])),
                        rows=tuple(sorted(rows, key=lambda r: r.captured, reverse=True)), error=why)


def _known(why=None):
    d = _load()
    if not d['at']:
        raise ToolError('outside', why or '성 자료를 아직 한 번도 못 받았다. poe castles로 받는다', until=_iso(_ready(d, GAP_SEC)))
    return d


def castles(since: str = '6h', mine: bool = False) -> CastleReport:
    """since 뒤로 주인이 바뀐 성. 부르면 바로 받고, 물은 지 5분이 안 됐으면 받아 둔 것으로 답한다"""
    when = since_when(since)
    why = castles_poll(by_hand=True)
    return report(_known(why), when, why, mine)


def castles_list(mine: bool = False) -> CastleReport:
    """바뀌었는지와 상관없이 성마다의 지금 주인"""
    why = castles_poll(by_hand=True)
    return report(_known(why), None, why, mine)
