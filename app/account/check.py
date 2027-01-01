"""짧은 확인: 로그인 상태와 PoB 동시 대여 잠금만 본다."""
import threading
from app import account
from app.base import ToolError
from app.contracts import ToolStatus


def check() -> ToolStatus:
    s = account.status()
    if s.state != '됨':
        return account.health()
    entered, lock, inside, overlap, errors = threading.Event(), threading.Lock(), [0], [False], []

    def borrow(wait_first: bool):
        if wait_first:
            entered.wait(2)
        try:
            with account.open_pob():
                with lock:
                    inside[0] += 1
                    if inside[0] > 1:
                        overlap[0] = True
                if not wait_first:
                    entered.set()
                    threading.Event().wait(0.05)
                with lock:
                    inside[0] -= 1
        except ToolError as e:
            errors.append(e)
            entered.set()

    t1, t2 = threading.Thread(target=borrow, args=(False,)), threading.Thread(target=borrow, args=(True,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    if errors:
        return ToolStatus('account', False, f'빌리지 못했다: {errors[0]}', getattr(errors[0], 'fix', None))
    return ToolStatus('account', not overlap[0], f'로그인 됨, 캐릭터 {len(s.characters)}, 동시 대여 잠금 ' + ('정상' if not overlap[0] else '겹침'), None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
