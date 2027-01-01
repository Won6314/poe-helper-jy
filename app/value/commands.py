"""poe price …"""
import dataclasses

from app import base, gamedata, ninja
from app import value
from app.base.cmd import Cmd
from app.contracts import Item, PriceTable
from app.value import fit


def _item(text):
    """이름 하나 -> 옵션을 모르는 아이템"""
    row = gamedata.name(text)
    blank = Item(rarity='Other', name=text, base=None, base_en=None, category=None, ilvl=None, need_level=None, quality=None, sockets=None, runes=(), corrupted=False, sanctified=False,
                 identified=True, lines=(), skills={}, count=1, props={}, unknown=(), raw_en=None)
    if row and row.group == 'Unique':
        return dataclasses.replace(gamedata.unique(row.ko), lines=())       # 굴림을 모르므로 이름만으로 찾는다
    return dataclasses.replace(blank, rarity='Currency', name=row.ko) if row else blank


def _price(a):
    if a.what is None:
        if a.urgent:
            raise base.ToolError('bad_input', '--urgent는 하나의 값을 물을 때만 쓴다. 시세표는 거래소에 묻지 않는다')
        return ninja.prices()
    item = gamedata.read_clip(base.stdin()) if a.what == '-' else _item(a.what)
    if a.urgent:
        base.log('value', 'urgent', item=item.name or item.base)
    return value.price(item, a.urgent)


def _price_args(p):
    p.add_argument('what', nargs='?', help='이름, 또는 -(복사한 글을 표준 입력으로). 없으면 화폐와 재료의 시세표')
    p.add_argument('--urgent', action='store_true', help='사용자가 직접 시킨 한 건에만. 공용 한도가 다 찼을 때 사용자 몫으로 찾는다')


def _num(x):
    return '모름' if x is None else f'{x:.0f}' if x >= 10 else f'{x:.3g}'


KIND = {'table': '닌자 시세', 'model': '어림', 'search': '매물', 'salvage': '부수기', 'known_junk': '쓰레기로 정함', 'none': '모름'}


def _price_text(r):
    if isinstance(r, PriceTable):
        return '\n'.join([f'{r.at[5:16]} poe.ninja · 1 div = {r.ex_per_div:g} ex'] + [f'{k}  {_num(v)} ex' for k, v in sorted(r.ex.items(), key=lambda x: -x[1])]
                         + [f'못 받음 {k}: {v}' for k, v in r.errors.items()])
    b = r.best
    out = [f"{ {'sell': '팔기', 'junk': '버리기', 'unknown': '모름'}[r.verdict]} · {r.label}" + (f' · {_num(b.ex)} ex' if b.ex is not None else '') + ('' if b.enough else ' (근거 약함)'), b.why]
    if r.raw:
        out.append(f'가장 싼 매물 {r.raw.amount:g} {r.raw.currency}')
    out += [f'- {KIND[e.kind]} {_num(e.ex)} ex' + (f' ({_num(e.lo)}~{_num(e.hi)})' if e.lo is not None else '') + f' · {e.why}' for e in r.tried]
    for s in {e.search.url: e.search for e in (b, *r.tried) if e.search}.values():
        out += [s.query.note, s.url]
    if r.class_key:
        out.append(f'분류 {r.class_key}')
    return '\n'.join(out)


def _model(a):
    if a.check:
        return fit.errors(a.category) if a.category else [fit.errors(m.category) for m in value.model()]
    if a.refit:
        return [value.retrain(a.category)] if a.category else [m for c in value.due() for m in _try(c)]
    return value.model(a.category)


def _try(category):
    try:
        return [value.retrain(category)]
    except base.ToolError:          # 근거가 모자란 부위
        return []


def _model_args(p):
    p.add_argument('category', nargs='?', help='부위 하나(armour.gloves). 없으면 잰 부위 모두')
    p.add_argument('--check', action='store_true', help='예상한 값대마다의 오차')
    p.add_argument('--refit', action='store_true', help='지금 다시 잰다. 부위를 안 적으면 낡은 것만')


def _table_text(t):
    if isinstance(t, list):
        return '\n\n'.join(map(_table_text, t))
    return '\n'.join([t.title, ' | '.join(t.columns), *(' | '.join(r) for r in t.rows), *t.notes])


def _held(category):
    m = fit.load(category)
    return f' · 매물이 적어 앞의 모델을 씀({fit.tried(m)[5:16]}에 다시 재 봄)' if m and 'lack' in m else ''


def _model_text(r):
    if not isinstance(r, list) or r and not hasattr(r[0], 'factors'):
        return _table_text(r)
    out = [f'{m.category} · {m.at[5:16]} · 매물 {m.listings}개 · 절반이 호가의 ×{m.half_within} 안' + _held(m.category) for m in r]
    return '\n'.join(out + ([f'  ×{x:g} {t} ({n})' for t, x, n in r[0].factors] if len(r) == 1 else [])) or '잰 부위가 없다. poe price model <부위> --refit'


def _look_args(p):
    p.add_argument('category', help='부위(armour.gloves)')
    p.add_argument('words', nargs='+', help='옵션의 줄임말. 앞의 것은 있어야 하는 조건, 마지막 것으로 나눈다')


def _unjunk(a):
    value.junk(a.key, False)
    return a.key


COMMANDS = {
    'price': Cmd(_price_args, _price, _price_text),
    'price unjunk': Cmd(lambda p: p.add_argument('key', help='분류의 글. poe price - 가 끝줄에 보인다'), _unjunk, lambda k: f'쓰레기에서 뺌: {k}'),
    'price model': Cmd(_model_args, _model, _model_text),
    'price look': Cmd(_look_args, lambda a: value.look(a.category, a.words), _table_text),
}
