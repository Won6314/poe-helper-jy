"""짧은 확인. 장부를 임시 폴더로 옮겨(이미 옮긴 것이면 그대로 베껴) 셈하고 지운다. 옛 명령이 아직 있으면 그 출력의 수와 견준다."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile

from app.base import dto
from app.contracts import LedgerItem, ToolStatus

from . import core, store

HERE = os.path.dirname(os.path.abspath(__file__))
OLD = os.path.join(HERE, "..", "..", "helper", "helper.py")


def _old() -> tuple | None:
    """옛 명령의 (항목, 팔린 것, 남은 돈, 셀 수 있는 것, 약, 뺀 것, 장부에 없는 판매)."""
    if not os.path.exists(OLD):
        return None
    out = subprocess.run([sys.executable, OLD, "ledger"], capture_output=True, text=True, timeout=60).stdout
    a = re.search(r"장부: (\d+)개", out)
    b = re.search(r"팔린 것 (\d+)개 · 남은 돈 (?:약 )?(-?[\d.]+) div\(셀 수 있는 (\d+)개.*인 것 (\d+)개.*뺀 것 (\d+)개", out)
    c = re.search(r"장부에 없는 판매 (\d+)건", out)
    return (int(a[1]), int(b[1]), b[2], int(b[3]), int(b[4]), int(b[5]), int(c[1])) if a and b and c else ()


def check() -> ToolStatus:
    src, was = store.root(), os.environ.get("POE_VAR")
    if not os.path.isdir(src):
        return ToolStatus("ledger", True, "장부가 아직 없다", None)
    before = any('"v": 2' not in open(p, encoding="utf-8").read(40) for p in store.paths(src).values())
    old = _old() if before else None
    moved = tempfile.mkdtemp(prefix="poe-ledger-check-")
    os.environ["POE_VAR"] = moved
    try:
        shutil.copytree(src, os.path.join(moved, "ledger"))
        if not os.path.samefile(store.root(), os.path.join(moved, "ledger")):
            return ToolStatus("ledger", False, "POE_VAR로 자리를 바꾸지 못함", None)
        if before:
            from . import migrate
            migrate.move()
        items, sales, s = store.items(), store.sales(), core.summary()
        same = all(dto.load(LedgerItem, dto.dump(d)) == d for d in items)
        of = {d.sold.ref: d.id for d in items if d.sold and d.sold.source == core.HISTORY}
        hits = [(of.get(x.key), h[0].id) for x in sales for h in [core.match(items, x)] if len(h) == 1]
    finally:
        os.environ.pop("POE_VAR")
        if was is not None:
            os.environ["POE_VAR"] = was
        shutil.rmtree(moved, ignore_errors=True)
    new = (s.total, s.sold, None if s.net_div is None else f"{s.net_div:.1f}", s.counted, s.approx, s.skipped, s.unlinked)
    line = f"장부 {new[0]}개 · 팔린 것 {new[1]} · 남은 돈 {new[2]} div · 셀 수 있는 것 {new[3]} · 약 {new[4]} · 뺀 것 {new[5]} · 장부에 없는 판매 {new[6]} · 판매 {len(sales)}건"
    again, wrong = sum(a == b for a, b in hits), sorted(b for a, b in hits if a != b)
    line += f" · 옵션으로 다시 이은 것 {again}" + (f", 다르게 이은 장부 {wrong}" if wrong else "")
    line += "" if old is None else " · 옛 명령과 같음" if old == new else f" · 옛 명령과 다름: {old}"
    return ToolStatus("ledger", same and not wrong and old in (None, new), line + ("" if same else " · 다시 쓰면 달라짐"), None)


if __name__ == "__main__":
    print(check())
