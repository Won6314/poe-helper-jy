"""무엇을 풀지(CraftAsk)를 만드는 기본값. 명령과 judge가 함께 쓴다: 같은 아이템이면 같은 물음이라야 id와 답이 같다."""
import json, os
from app import base, ninja
from app.contracts import CraftAsk, Item, PriceEstimate

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    BUDGET_DIV = json.load(_f)['ask']['budget_div']


def budget_ex() -> float:
    return BUDGET_DIV * ninja.prices().ex_per_div


def item_ask(item: Item, worth: PriceEstimate | None) -> CraftAsk:
    """가진 아이템 하나를 올리는 물음. worth는 value.price(item).best."""
    return CraftAsk(goal=None, setting=base.config().default_setting, item=item, scan=None, worth=worth, budget_ex=budget_ex(), min_chance=0.0)
