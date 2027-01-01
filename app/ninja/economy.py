"""화폐와 재료의 시세. 종류마다 받은 답을 ninja/economy/<종류>.json에 두고, 그 답들로 표 하나(ninja/prices.json)를 만든다.

못 받은 종류는 앞서 받은 답을 그대로 쓰고, 까닭과 언제 값인지를 errors에 적는다. 유니크의 표(uniques)도 keep으로 같은 길을 쓴다.
"""
import dataclasses, datetime, json, os, time, urllib.parse, urllib.request

from app import base
from app.base import ToolError, dto
from app.contracts import Money, PriceTable

URL = 'https://poe.ninja/poe2/api/economy/exchange/current/overview?'
TYPES = ('Currency', 'Ritual', 'Abyss', 'Essences', 'Breach', 'Delirium', 'Runes', 'SoulCores', 'Idols', 'Forgemarks', 'Expedition',
         'Fragments', 'UncutGems', 'Verisium', 'LineageSupportGems')
RETRY_S = 3600          # 하나도 못 받았으면 이만큼 지나야 저절로 다시 해 본다
KST = datetime.timezone(datetime.timedelta(hours=9))


def saved_only():
    """시험: 저장한 것만 쓰고 바깥에 묻지 않는다."""
    return os.environ.get('POE_MARKET') == 'saved'


def _path():
    return base.var('ninja', 'prices.json')


def load(path, cls):
    try:
        with open(path, encoding='utf-8') as f:
            return dto.load(cls, f.read())
    except FileNotFoundError:
        return None


def saved():
    return load(_path(), PriceTable)


def age_h(at):
    return (datetime.datetime.now(KST) - datetime.datetime.fromisoformat(at)).total_seconds() / 3600


def convert(answers, errors):
    """{종류: {"at", "answer"}} -> PriceTable. 값이 없는 줄은 넣지 않는다(모름)."""
    ex, per_div = {}, None
    for kind in TYPES:
        if kind not in answers:
            continue
        a = answers[kind]['answer']
        rate = a['core']['rates']['exalted']           # 1 div = n ex
        per_div = per_div or rate
        for line in a['lines']:
            if line.get('primaryValue'):
                ex[line['id']] = line['primaryValue'] * rate
    ex.update(exalted=1.0, divine=per_div)
    return PriceTable(v=1, at=max(a['at'] for a in answers.values()), ex_per_div=per_div, ex=ex, errors=errors)


def _download(url, league, kind):
    url += urllib.parse.urlencode({'league': league, 'type': kind})
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'poe2-helper/0.1'}), timeout=20) as r:
        a = json.loads(r.read().decode('utf-8'))
    if not ((a.get('core') or {}).get('rates') or {}).get('exalted') or not a.get('lines'):
        raise ValueError('답에 환율이나 품목이 없음')
    return a


def _receive(old, path, url, kinds, what, build):
    league, answers, errors, got = base.config().league, {}, {}, 0
    for i, kind in enumerate(kinds):
        one = base.var('ninja', 'economy', kind + '.json')
        try:
            if not got and i >= 2:                     # 처음 둘이 다 안 되면 나머지를 기다리지 않는다
                raise OSError(errors[kinds[0]])
            row = {'league': league, 'at': base.now(), 'answer': _download(url, league, kind)}
            base.write(one, json.dumps(row, ensure_ascii=False))
            answers[kind], got = row, got + 1
        except (OSError, ValueError) as e:
            errors[kind] = str(e)[:120]
            try:
                with open(one, encoding='utf-8') as f:
                    row = json.load(f)
                if row['league'] == league:
                    answers[kind] = row
            except FileNotFoundError:
                pass
    base.log('ninja', what, ok=bool(got), got=got, failed=len(errors))
    if not got and not old:
        raise ToolError('outside', f'poe.ninja 시세를 하나도 못 받았다: {errors[kinds[0]]}')
    if not got:
        table = dataclasses.replace(old, errors=errors)
    else:
        table = build(answers, {k: e + (f" ({answers[k]['at'][5:16].replace('T', ' ')}의 값을 씀)" if k in answers else '') for k, e in errors.items()})
    base.write(path, dto.dump(table))
    return table


def keep(path, cls, url, kinds, what, build, max_age_h):
    """path에 둔 표. 오래됐으면 새로 받는다. 표마다 따로 잠근다"""
    def enough(t):
        if not t or saved_only():
            return bool(t)
        failed = age_h(t.at) > max_age_h and time.time() - os.path.getmtime(path) < RETRY_S      # 방금 해 봤는데 못 받은 것
        return max_age_h > 0 and (failed or age_h(t.at) <= max_age_h)
    old = load(path, cls)
    if enough(old):
        return old
    if saved_only():
        raise ToolError('outside', '저장한 시세가 없다(POE_MARKET=saved라 받지 않는다)')
    try:
        with base.locked(path, 0 if old else 120):
            old = load(path, cls)                      # 기다리는 동안 다른 프로세스가 받았을 수 있다
            return old if enough(old) else _receive(old, path, url, kinds, what, build)
    except ToolError as e:
        if e.code == 'busy' and old:
            return old
        raise


def prices(max_age_h: float = 6) -> PriceTable:
    return keep(_path(), PriceTable, URL, TYPES, 'prices', convert, max_age_h)


def money(table, amount, currency):
    one = table.ex.get(currency) if table else None
    return Money(amount=amount, currency=currency, ex=None if one is None else amount * one)


def to_ex(amount: float, currency: str) -> Money:
    try:
        return money(prices(), amount, currency)
    except ToolError:
        return money(None, amount, currency)


def images() -> dict[str, str]:
    """받아 둔 답에 있는 품목마다 게임 그림의 주소"""
    out = {}
    for kind in TYPES:
        try:
            with open(base.var('ninja', 'economy', kind + '.json'), encoding='utf-8') as f:
                out.update({x['id']: x['image'] for x in json.load(f)['answer']['items'] if x.get('image')})
        except FileNotFoundError:
            pass
    return out
