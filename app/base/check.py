"""python -m app.base.check: base의 함수가 약속대로 도나. 저장은 임시 폴더에만 한다."""
import os, tempfile, time

from .. import contracts as C
from . import POB_VERSION, ToolError, append, config, dto, fresh, host, locked, log, logs, pob, session, spawn, var, write
from .heavy import limits


# 새 프로세스로 부를 것들
def echo(item: C.Money, many: list[C.Money], by_node: dict[int, C.WeaponSet], note: str | None = None) -> tuple[C.Money, int]:
    print("이 글은 답에 섞이지 않는다")
    return item, len(many) + len(by_node)


def fail() -> None:
    raise ToolError("blocked", "한도", until="2026-12-27T17:20:00+09:00")


def crash() -> None:
    raise KeyError("x")


def hungry() -> None:
    host.limit_memory(2**30)
    bytearray(2**31)


def killed() -> None:
    host.stop(os.getpid())


def env(name: str) -> str | None:
    return os.environ.get(name)


def either(x: int | str | None) -> int | str | None:
    return x


def nest() -> None:
    fresh("base.check", "sleep")


def leave() -> int:
    spawn("base.check", "sleep")
    return 7


def sleep() -> None:
    time.sleep(60)


def code_of(f, *a, **k):
    try:
        f(*a, **k)
    except ToolError as e:
        return e.code


def main():
    one = C.Money(3, "chaos", None)
    assert fresh("base.check", "echo", one, [one, one], {5: 1}) == (one, 3)
    assert code_of(fresh, "base.check", "fail") == "blocked"
    assert code_of(fresh, "base.check", "crash") == "bug"
    wine = host.WINDOWS and hasattr(host.ctypes.WinDLL("ntdll"), "wine_get_version")      # Wine은 메모리 한도를 흉내 내지 않는다
    for name in () if wine else ("hungry",) if host.WINDOWS else ("hungry", "killed"):        # 메모리를 못 얻은 것과 운영체제가 끊은 것(윈도우는 끊은 까닭을 안 남긴다)
        try:
            fresh("base.check", name)
            assert False, name
        except ToolError as e:
            assert e.code == "outside" and "메모리가 모자라" in e.say and e.fix, (name, e.say)
    assert [limits(64, 251, False), limits(8, 31, False)] == [(28, 32), (8, 32)]
    assert [limits(*x, True) for x in ((16, 15.5), (8, 7.7), (64, 128), (1, 1))] == [(8, 11), (4, 5), (28, 32), (1, 1)]
    assert code_of(fresh, "base.check", "echo", one) == "bad_input"
    assert code_of(fresh, "base.check", "sleep", timeout_s=1) == "busy"
    assert fresh("base.check", "env", "POE_MARKET", env={"POE_MARKET": "saved"}) == "saved"
    assert [fresh("base.check", "either", x) for x in (5, "5", None)] == [5, "5", None]
    assert code_of(fresh, "base.check", "either", [5]) == "bad_input"
    job = spawn("base.check", "nest")
    while len(job.family.left()) < 2:
        time.sleep(0.1)
    job.kill()
    assert job.done() and not job.family.left() and code_of(job.result) == "busy"
    job = spawn("base.check", "leave")       # 답하고 끝났지만 뒤에 일을 남긴 것
    assert job.result() == 7 and job.family.left()
    job.kill()
    assert not job.family.left() and job.result() == 7
    with tempfile.TemporaryDirectory() as d:
        os.environ["POE_VAR"] = d
        write(var("a", "b.json"), "글")
        assert open(var("a", "b.json"), encoding="utf-8").read() == "글" and os.listdir(var("a", "")) == ["b.json"]
        with locked(var("x"), 0):
            assert code_of(lambda: locked(var("x"), 0.1).__enter__()) == "busy"
        append(var("r.jsonl"), one)
        assert dto.load(C.Money, open(var("r.jsonl")).read()) == one
        log("base", "check", n=1)
        assert logs(1, "base")[-1]["n"] == 1 and not logs(1, "tree")
        del os.environ["POE_VAR"]
    mark = C.TreeMark(1, 0.5, 1, "Normal", "alloc", -1, 1, 2, "ㄱ")
    assert '"from": -1' in dto.dump(mark) and dto.load(C.TreeMark, dto.dump(mark)) == mark
    c = config()
    with open(pob("repo", ".git", "HEAD"), encoding="utf-8") as f:
        have = f.read().strip()
    assert have.startswith(POB_VERSION), f"PoB의 판이 다르다: 받을 것 {POB_VERSION}, 있는 것 {have}"
    print("괜찮다 · 엔진", pob(), POB_VERSION, "· 대화", session(),"· 비어 있는 설정:", [k for k, v in vars(c).items() if not v])


if __name__ == "__main__":
    main()
