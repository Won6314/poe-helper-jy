"""장부 파일. 아이템은 ledger/<년-월>/<번호>.json, 판매는 ledger/sales/<년-월>.jsonl, 묶음은 backup/ledger-<날짜>.tar.gz."""
from __future__ import annotations

import dataclasses
import glob
import json
import os
import tarfile

from app import base
from app.base import ToolError, dto
from app.contracts import LedgerItem, Sale

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    KEEP = json.load(_f)["keep_backups"]

V = 2
MOVE = "python3 -m app.ledger.migrate"


def now() -> str:
    return base.now()


def root() -> str:
    return base.var("ledger")


def lock():
    return base.locked(root())


def paths(folder: str | None = None) -> dict[int, str]:
    found = glob.glob(os.path.join(glob.escape(folder or root()), "[0-9]*-[0-9]*", "[0-9]*.json"))
    return dict(sorted((int(os.path.basename(p)[:-5]), p) for p in found))


def month(path: str) -> str:
    return os.path.basename(os.path.dirname(path))


def read(path: str) -> LedgerItem:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if json.loads(text).get("v") != V:
        raise ToolError("not_set", f"옛 모양의 장부 파일이다: {path}", MOVE)
    return dto.load(LedgerItem, text)


def items(only: str | None = None) -> list[LedgerItem]:
    return [read(p) for p in paths().values() if not only or month(p) == only]


def _chain(d: LedgerItem) -> LedgerItem:
    """단계마다의 before는 앞 단계의 after(첫 단계는 start)다. 앞을 모르면 ()."""
    steps, last = [], d.start
    for s in d.steps:
        steps.append(dataclasses.replace(s, before=last))
        last = s.after
    return dataclasses.replace(d, steps=tuple(steps))


def write(path: str, d: LedgerItem) -> LedgerItem:
    d = _chain(d)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    base.write(path, dto.dump(d))
    return d


def save(d: LedgerItem) -> LedgerItem:
    """잠금을 쥔 채로 부른다."""
    first_today()
    path = paths().get(d.id) or os.path.join(root(), ((d.buy and d.buy.at) or now())[:7], f"{d.id}.json")
    return write(path, d)


# ---- 판매 ----

def sale_files(folder: str | None = None) -> list[str]:
    return sorted(glob.glob(os.path.join(glob.escape(folder or root()), "sales", "*.jsonl")))


def sales() -> list[Sale]:
    out = []
    for p in sale_files():
        with open(p, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if row.get("v") != 1:
                    raise ToolError("not_set", f"옛 모양의 판매 파일이다: {p}", MOVE)
                out.append(dto.build(Sale, row["row"]))
    return out


def sale_line(s: Sale) -> dict:
    return {"v": 1, "row": dto.plain(s)}


def add_sales(new: list[Sale]) -> None:
    """잠금을 쥔 채로 부른다. 이미 있는 것은 넘어간다."""
    have = {s.key for s in sales()}
    new = [s for s in sorted(new, key=lambda s: s.at) if s.key not in have]
    if new:
        first_today()
        os.makedirs(os.path.join(root(), "sales"), exist_ok=True)
    for s in new:
        base.append(os.path.join(root(), "sales", s.at[:7] + ".jsonl"), sale_line(s))


# ---- 묶음 ----

def pack(name: str, folder: str | None = None) -> str:
    """장부 폴더를 backup/<name>.tar.gz로 묶는다 -> 그 자리."""
    os.makedirs(folder or root(), exist_ok=True)
    path = base.var("backup", name + ".tar.gz")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with tarfile.open(tmp, "w:gz") as t:
            t.add(folder or root(), arcname="ledger")
        os.replace(tmp, path)
    except OSError as e:
        raise ToolError("outside", f"장부를 묶지 못해 적지 않았다: {e}")
    return path


def backup() -> str:
    path = pack(f"ledger-{now()[:10]}")
    for old in sorted(glob.glob(os.path.join(glob.escape(os.path.dirname(path)), "ledger-20*.tar.gz")))[:-KEEP]:
        os.remove(old)
    return path


def first_today() -> None:
    """그날 처음 쓰기 전의 장부를 묶어 둔다."""
    if not os.path.exists(base.var("backup", f"ledger-{now()[:10]}.tar.gz")):
        backup()
