"""짧은 확인: 상태가 읽히고, 로그인한 PoB를 둘이 함께 빌리면 하나는 기다린다. 거래소와 캐릭터는 묻지 않는다.

  python3 -m app.account.check [캐릭터 이름]      이름을 주면 그 캐릭터를 한 번 실제로 받는다
  python3 -m app.account.check --trade            거래소에 실제로 두 번 묻는다(검색 한 번, 받기 한 번)
"""
import sys, threading, time
from app import account
from app.base import ToolError
from app.contracts import ToolStatus


def check() -> ToolStatus:
    s = account.status()
    if s.state != '됨':
        return account.health()
    held, errors, gate = [], [], threading.Barrier(2)

    def borrow():
        try:
            gate.wait()
            with account.open_pob():
                start = time.time()
                time.sleep(2)
                held.append((start, time.time()))
        except ToolError as e:
            errors.append(e)
    ts = [threading.Thread(target=borrow) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    if errors:
        return ToolStatus('account', False, f'빌리지 못했다: {errors[0]}', getattr(errors[0], 'fix', None))
    (_, end), (start, _) = sorted(held)
    ok = start >= end
    return ToolStatus('account', ok, f'로그인 됨, 캐릭터 {len(s.characters)}. 둘이 빌리니 ' + (f'하나가 앞의 것이 끝나고 {start - end:.1f}초 뒤에 빌렸다' if ok else '둘이 겹쳤다'), None)


if __name__ == '__main__':
    if sys.argv[1:] == ["--trade"]:
        with account.open_pob() as p:
            r = p.search({"query": {"status": {"option": "securable"}, "type": "Topaz Ring", "stats": [{"type": "and", "filters": []}]}, "sort": {"price": "asc"}})
            print(r["status"], r["headers"], {k: v for k, v in r["body"].items() if k != "result"}, len(r["body"]["result"]))
            f = p.fetch(r["body"]["result"][:2], r["body"]["id"])
            print(f["status"], f["headers"], [(e["listing"]["price"], e["item"]["typeLine"]) for e in f["body"]["result"] if e])
            try:
                p.fetch(["x"] * 11, "")
            except ToolError as e:
                print(e.code, e)
    elif len(sys.argv) > 1:
        t = time.time()
        b = account.character(sys.argv[1])
        print(b.name, b.char_class, b.level, b.taken_at, f'xml {len(b.xml)}자, 장비 {b.xml.count("<Item ")}, {time.time() - t:.1f}초')
    else:
        print(account.status())
        print(check())
