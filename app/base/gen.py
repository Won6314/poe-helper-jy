"""python -m app.base.gen check    contracts.py가 규칙을 지키나, 견본을 읽어 다시 쓰면 같은 글자인가, generated/dto.json이 최신인가
python -m app.base.gen write    generated/dto.json을 다시 뽑고 견본을 같은 모양으로 다시 쓴다
python -m app.base.gen put      표준 입력의 {"DTO 이름": 값}을 견본으로 쓴다"""
import glob, json, os, sys

from .dto import APP, build, classes, dump, json_text, load, problems
from .errors import ToolError


def put() -> None:
    from .. import contracts
    from .files import write
    for name, x in json.load(sys.stdin).items():
        try:
            write(os.path.join(APP, "samples", name + ".json"), dump(build(getattr(contracts, name), x), indent=1) + "\n")
        except (ToolError, AttributeError) as e:
            print(f"{name}: {e}")


def main(what: str) -> int:
    from .. import contracts
    from .files import write
    if what == "put":
        put()
        what = "write"
    bad = problems(contracts)
    names = [c.__name__ for c in classes(contracts)]
    have = {os.path.basename(p)[:-5]: p for p in glob.glob(os.path.join(APP, "samples", "*.json"))}
    lack = names if os.path.isdir(os.path.join(APP, "samples")) else []      # 코드만 올린 저장소에는 견본이 없다
    bad += [f"견본이 없다: {n}" for n in lack if n not in have] + [f"DTO가 없는 견본: {n}" for n in have if n not in names]
    for n in names:
        if n in have:
            with open(have[n], encoding="utf-8") as f:
                text = f.read()
            try:
                again = dump(load(getattr(contracts, n), text), indent=1) + "\n"
            except ToolError as e:
                bad.append(f"견본 {n}: {e}")
                continue
            if again != text:
                write(have[n], again) if what == "write" else bad.append(f"견본 {n}: 다시 쓰면 글자가 다르다")
    e2e = os.path.join(APP, "samples", "e2e")
    for where, tp in {"var/characters/*.json": contracts.CharacterFile, "var/finds/*.json": contracts.FindResult, "var/ninja/prices.json": contracts.PriceTable, "var/ninja/uniques.json": contracts.UniqueTable, "settings/setting-*.json": contracts.UserSetting}.items():
        for p in glob.glob(os.path.join(e2e, where)):
            try:
                with open(p, encoding="utf-8") as f:
                    load(tp, f.read())
            except ToolError as e:
                bad.append(f"e2e {os.path.basename(p)}: {e}")
    path, new = os.path.join(APP, "generated", "dto.json"), json_text(contracts)
    if what == "write":
        write(path, new)
    elif not os.path.exists(path) or open(path, encoding="utf-8").read() != new:
        bad.append("generated/dto.json이 옛것이다: python -m app.base.gen write")
    print("\n".join(bad) or f"괜찮다: DTO {len(names)}개, 견본 {len(have)}개")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "check"))
