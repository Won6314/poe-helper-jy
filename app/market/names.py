"""거래소가 주는 이름 목록과 상인 이력."""
import re, time
from app import base, gamedata
from app.base import ToolError
from app.contracts import Sale, TradeNames
from . import limit, site, store


def _clean(t):
    return re.sub(r'\[(?:[^|\]]+\|)?([^\]]+)\]', r'\1', t)


def trade_names() -> TradeNames:
    """bases의 종류는 거래소의 큰 갈래("armour")까지만 안다. "armour.gloves"까지는 거래소가 주지 않는다"""
    stats = {e['id']: _clean(e['text']) for g in site.data('stats') for e in g['entries']}
    bases = {e['type']: g['id'] for g in site.data('items') for e in g['entries'] if 'name' not in e}
    items = {e['id']: (e['text'], g['id']) for g in site.data('static') for e in g['entries'] if e['id'] != 'sep'}
    if len(stats) < 5000 or len(items) < 300:
        raise ToolError('outside', f'거래소의 이름 목록이 너무 짧다(옵션 {len(stats)}, 재료 {len(items)})')
    return TradeNames(at=base.now(), stats=stats, bases=bases, items=items)


def sale(s: dict) -> Sale:
    """상인 이력의 원문 하나"""
    p = s['price']
    return Sale(key=s['item_id'], at=store.korean(s['time']), item=gamedata.read_listing({'id': s['item_id'], 'item': s['item'], 'listing': {}}), price=store.money(p['amount'], p['currency']))


def sales(gap_h: float = 6) -> list[Sale]:
    """거래소가 주는 최근 판매 전부. 마지막으로 물은 지 gap_h시간이 안 지났으면 묻지 않고 빈 목록이다(6시간까지만 안다)"""
    if gap_h and time.time() - limit.last('history') < gap_h * 3600:
        return []
    out = []
    for s in site.history():
        try:
            out.append(sale(s))
        except ToolError as e:
            base.log('market', 'sale_read_fail', id=s.get('item_id'), error=e.say[:200])
    return out
