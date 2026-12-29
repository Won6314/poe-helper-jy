"""docs/tools.json의 모듈 목록 읽기와 doc check의 1, 2, 5, 7(설계 3.21).

  python -m app.base.listing [모듈]    목록을 본다. 모듈을 안 적으면 확인만 한다"""
from __future__ import annotations
import fnmatch, json, os, re, subprocess, sys
from typing import Any

from . import dto
from .files import ROOT

PLACE = os.path.join(ROOT, "docs", "tools.json")


def listing() -> dict[str, Any]:
    with open(PLACE, encoding="utf-8") as f:
        return json.load(f)


def _type(tp, path: list[str]):
    """타입 안을 따라간다. 사전의 열쇠와 목록의 번호는 한 겹을 벗긴다. 없는 칸이면 None"""
    for name in path:
        tp = dto._optional(tp)[0]
        if name == "[]":
            args = getattr(tp, "__args__", ())
            tp = args[1] if getattr(tp, "__origin__", None) is dict else args[0] if args else None
        else:
            tp = dto.fields(tp)[name][1] if dto.is_dto(tp) and name in dto.fields(tp) else None
        if tp is None:
            return None
    return tp


def _has(place: str) -> bool:
    """"Measurement.values["ps"]" 같은 자리가 contracts.py에 있나"""
    from .. import contracts
    head, *rest = re.sub(r"\[[^\]]*\]", ".[]", place).split(".")
    top = getattr(contracts, head, None)
    return dto.is_dto(top) and _type(top, rest) is not None


def problems() -> list[str]:
    from .. import contracts
    x, bad = listing(), []
    # 1. 코드와 자료 파일마다 주인이 하나
    files = subprocess.run(["git", "-C", ROOT, "-c", "core.quotepath=off", "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True, check=True).stdout.splitlines()
    owners = [(p, m["이름"]) for group in ("공용", "모듈", "장") for m in x.get(group, ()) for p in m["파일"]]
    for f in files:
        if f.endswith(".md") or "/fixtures/" in f or f.startswith("app/samples/e2e/"):
            continue
        fits = [(p, who) for p, who in owners if fnmatch.fnmatchcase(f, p)]
        best = {who for p, who in fits if len(p) == max(len(q) for q, _ in fits)}
        if len(best) != 1:
            bad.append(f"1. {f}: " + (f"{', '.join(sorted(best))}에 겹쳐 든다" if best else "주인이 없다"))
    # 2. DTO 이름과 값의 칸
    names = {c.__name__ for c in dto.classes(contracts)}
    bad += [f"2. {m['이름']}의 {side}: {n}은 contracts.py에 없다" for m in x["모듈"] for side in ("입력", "출력") for n in m[side] if n != "*" and n not in names]
    bad += [f"2. 값 '{v['값']}': {place}가 contracts.py에 없다" for v in x["값"] for place in v["칸"] if not _has(place)]
    # 5. 저장소, 바깥, 명령의 주인이 하나
    seen: dict[tuple[str, str], str] = {}
    for m in x["모듈"] + x["공용"]:
        stores = [p for s in m.get("저장소", ()) for p in (s["자리"] if isinstance(s, dict) else [s])]
        for kind, things in (("저장소", stores), ("바깥", m.get("바깥", ())), ("명령", m.get("명령", ()))):
            for t in things:
                if (kind, t) in seen:
                    bad.append(f"5. {kind} {t}: 주인이 둘이다({seen[kind, t]}, {m['이름']})")
                seen[kind, t] = m["이름"]
    # 7. 조건의 자리
    held = set()
    for c in x["조건"]:
        if c["자리"].startswith("UserSetting."):
            held.add(c["자리"].split(".")[1])
            if not _has(c["자리"]):
                bad.append(f"7. 조건 '{c['조건']}': {c['자리']}가 contracts.py에 없다")
    left = set(dto.fields(contracts.UserSetting)) - held
    if left != {"v", "name", "purpose"}:
        bad.append(f"7. UserSetting에서 조건에 없는 칸: {sorted(left - {'v', 'name', 'purpose'})}")
    return bad


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(json.dumps(next(m for m in listing()["모듈"] if m["이름"] == sys.argv[1]), ensure_ascii=False, indent=1))
    else:
        got = problems()
        print("\n".join(got) or "괜찮다: doc check 1, 2, 5, 7")
        sys.exit(bool(got))
