"""무엇을 풀지(CraftAsk)를 만드는 기본값. 명령과 judge가 함께 쓴다: 같은 아이템이면 같은 물음이라야 id와 답이 같다."""
from app import ninja
from app.contracts import CraftAsk, Item, PriceEstimate

BUDGET_DIV = 3.0        # 아이템 하나에 쓸 재료비 상한의 기본값


def budget_ex() -> float:
    return BUDGET_DIV * ninja.prices().ex_per_div


def item_ask(item: Item, worth: PriceEstimate | None) -> CraftAsk:
    """가진 아이템 하나를 올리는 물음. worth는 value.price(item).best."""
    return CraftAsk(goal=None, setting='내빌드', item=item, scan=None, worth=worth, budget_ex=budget_ex(), min_chance=0.0)
