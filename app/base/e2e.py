"""값 일치 시험의 자료(app/samples/e2e)를 더하고 본다.

  python -m app.base.e2e market <파일 …>    POE_MARKET_KEEP으로 남긴 답들을 사람 이름을 바꿔 market/에 더한다. 안 쓰는 것은 손으로 지운다
  python -m app.base.e2e twice              아이템마다 저장된 답으로 두 번 값을 매겨 같은지 본다. 두 번 다 새 폴더, 새 프로세스다
  python -m app.base.e2e paths              '제작 길' 묶음의 아이템마다 길이 몇 개 나오는지 본다. 길이 있는 아이템이 하나도 없으면 실패다"""
import contextlib, glob, json, os, re, shutil, sys, tempfile

from . import ROOT, ToolError, fresh, settings, write
from .listing import listing

E2E = os.path.join(ROOT, "app", "samples", "e2e")
DONE = re.compile(r"판매자(\d+)#0000")      # 이미 바꾼 이름


def market(files: list[str]) -> int:
    """같은 사람은 같은 이름으로 바꾼다. 값은 판매자마다 하나씩 센다"""
    had = [int(n) for p in glob.glob(os.path.join(E2E, "market", "*.json")) for n in DONE.findall(open(p, encoding="utf-8").read())]
    first, names, old, texts = max(had, default=0) + 1, {}, set(), {}
    for p in files:
        with open(p, encoding="utf-8") as f:
            x = json.load(f)
        if set(x) != {"at", "body", "search", "entries"}:
            raise SystemExit(f"{p}: at, body, search, entries 네 칸이어야 한다")
        for e in x["entries"]:
            seller, a = e["listing"], e["listing"]["account"]
            if DONE.fullmatch(a["name"]):
                continue
            old |= {a["name"], a.get("lastCharacterName") or a["name"]}
            a["name"] = names.setdefault(a["name"], f"판매자{first + len(names)}#0000")
            if "lastCharacterName" in a:
                a["lastCharacterName"] = a["name"].split("#")[0]
            for k in ("whisper", "whisper_token", "hideout_token"):
                seller.pop(k, None)
            if "stash" in seller:
                seller["stash"]["name"] = "1"
        texts[os.path.basename(p)] = x
    texts = {n: json.dumps(x, ensure_ascii=False) for n, x in texts.items()}
    left = sorted(o for o in old if any(o in t for t in texts.values()))
    if left:
        raise SystemExit(f"사람 이름이 남아 옮기지 않았다: {left}")
    for n, t in texts.items():
        write(os.path.join(E2E, "market", n), t)
    print(f"답 {len(texts)}개를 더함, 판매자 {len(names)}명의 이름을 바꿈")
    return 0


@contextlib.contextmanager
def _place():
    """e2e를 옮긴 새 폴더에서 저장된 답만 쓰는 환경"""
    with tempfile.TemporaryDirectory(prefix="poe-e2e-") as top:
        for d in ("var", "settings"):
            shutil.copytree(os.path.join(E2E, d), os.path.join(top, d))
        shutil.copy(settings("config.json"), os.path.join(top, "settings"))
        yield {"POE_VAR": os.path.join(top, "var"), "POE_SETTINGS": os.path.join(top, "settings"), "POE_MARKET": "saved"}


def _item(path: str, env):
    with open(path, encoding="utf-8") as f:
        return fresh("gamedata", "read_clip", f.read(), env=env)


def _price(path: str):
    with _place() as env:
        try:
            r = fresh("value", "price", _item(path, env), env=env)
        except ToolError as e:
            return None, f"{e.code}: {e.say}"[:200]
        return (r.verdict, r.best.kind, r.best.ex, r.best.lo, r.best.hi, r.best.n), " · ".join(t.why[:90] for t in r.tried)


def twice() -> int:
    bad = 0
    for p in sorted(glob.glob(os.path.join(E2E, "items", "*.txt"))):
        (a, why), (b, _) = _price(p), _price(p)
        lost = a is None or "저장한 답에 없는 검색" in why
        bad += a != b or lost
        print(f"{'다르다' if a != b else '답이 없다' if lost else '같다'}  {os.path.basename(p)}  {a}  {why}" + (f"\n    둘째 {b}" if a != b else ""))
    return 1 if bad else 0


def paths() -> int:
    some = 0
    for x in listing()["시험"]["아이템"]:
        if "제작 길" not in x["묶음"]:
            continue
        with _place() as env:
            try:
                item = _item(os.path.join(E2E, x["파일"]), env)
                worth = fresh("value", "price", item, env=env).best
                p = fresh("craft", "solve", fresh("craft", "item_ask", item, worth, env=env), 300, env=env, timeout_s=330)
            except ToolError as e:
                print(f"막힘  {x['파일']}  {e.code}: {e.say}"[:300])
                continue
        some += bool(p.paths)
        print(f"길 {len(p.paths)}  추정 {len(p.guessed)}  {x['파일']}  {p.state}  지금 값 {worth.kind} {worth.ex}, 배율 {p.scale}  {p.why or ''}" + "".join(f"\n    {q.net_ex:+.0f} ex, 완성 {q.done:.0%}, 재료 {q.cost_ex:.0f} ex, {len(q.steps)}단계" for q in p.paths))
    return 0 if some else 1


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit(market(sys.argv[2:]) if what == "market" else twice() if what == "twice" else paths() if what == "paths" else print(__doc__))
