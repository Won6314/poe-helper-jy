"""poe tree …"""
from __future__ import annotations

from app import character, gamedata, tree
from app.base import ToolError
from app.base.cmd import Cmd
from app.contracts import TreeAsk, TreeMarks
from . import plan as _plan
from .graph import SET_KO


def _nodes(text):
    return tuple(gamedata.node(int(w) if w.isdigit() else w).id for w in (z.strip() for z in (text or "").split(",")) if w)


def _find_args(p):
    p.add_argument("name", help="결과의 이름. 찾은 트리는 캐릭터 '트리 <이름>'으로 남는다")
    p.add_argument("--start", default="지금", help="출발 캐릭터")
    p.add_argument("--level", type=int, help="몇 레벨의 포인트로(처음 값: 출발 캐릭터의 레벨)")
    p.add_argument("--sets", choices=("all", "set2"), default="all", help="set2: 공용과 세트 1은 그대로 두고 세트 2만")
    p.add_argument("--lock", help="꼭 넣을 노드(번호나 이름, 쉼표로). 잠그고 찾은 뒤 풀고 다시 찾는다")
    p.add_argument("--lock-all", action="store_true", help="--lock을 끝까지 잠근다")
    p.add_argument("--ban", help="이번에만 안 찍을 노드")
    p.add_argument("--anoint", help="목걸이에 바른 것으로 칠 노드")
    p.add_argument("--swap-only", action="store_true", help="묶음 1~3개 교체까지만")
    p.add_argument("--hold", action="store_true", help="찍힌 것은 빼지 않고 남은 포인트만 쓴다")
    p.add_argument("--minutes", type=float, default=30, help="시간 상한")
    p.add_argument("--floor-from", choices=("now", "start"), default="now", help="하한과 점수의 0점: now는 `지금`의 값, start는 출발 캐릭터의 값(남의 빌드)")


def _find(a):
    oil = _nodes(a.anoint)
    return tree.find(TreeAsk(name=a.name, start=a.start, level=a.level or character.get(a.start).level, sets=a.sets, lock=_nodes(a.lock), lock_all=a.lock_all, ban=_nodes(a.ban),
                             anoint=oil[0] if oil else None, swap_only=a.swap_only, keep_all=a.hold, minutes=a.minutes, floor_from=a.floor_from))


def _find_text(r):
    c, known = r.table.columns[0], gamedata.nodes()

    def names(ids):
        big = [known[i].ko or known[i].en for i in ids if i in known and known[i].kind in ("notable", "keystone", "jewel")]
        return f"{len(ids)}칸" + (f" ({', '.join(big)})" if big else "")
    out = [f"{r.character} ← {r.ask.start} · {r.table.setup.label}"]
    for key, label in r.table.rows:
        was, now, pct = r.table.base.values.get(key), c.now.values.get(key), c.diff_pct.get(key)
        if was is not None and now is not None:
            out.append(f"  {label}: {was:,.0f} → {now:,.0f}" + (f" ({pct:+.1f}%)" if pct is not None else ""))
    out += [f"새로 찍거나 옮김 {names(r.added)}", f"뺌 {names(r.removed)}", *("주의: " + n for n in c.notes), f"잰 횟수 {r.measured}, 멈춘 까닭: {r.stopped}", f'다음: poe tree order "{r.character}"']
    return "\n".join(out)


def _step(s):
    to, was = SET_KO.get(s.to_set, ""), SET_KO.get(s.from_set, "")
    what = {"alloc": f"{to} 찍기", "refund": f"{was}에서 빼기", "move": f"{was} → {to} 옮기기"}[s.kind]
    return f"{s.n:3d}. L{s.level} {what}: {s.ko}" + (f" ({s.pick})" if s.pick else "") + f" — {s.where}"


def _plan_text(p):
    return "\n".join([f"{p.goal}까지 {len(p.steps)}단계 · {p.made_at}", *map(_step, p.steps)])


def _order_args(p):
    p.add_argument("goal", help="최종 트리가 든 캐릭터")
    p.add_argument("--via", action="append", default=[], help="거쳐 갈 트리: 95=캐릭터. 여러 번 적을 수 있다")
    p.add_argument("--lock", help="먼저 찍을 노드")


def _via(rows):
    out = {}
    for r in rows:
        lv, _, name = r.partition("=")
        if not lv.isdigit() or not name:
            raise ToolError("bad_input", f"--via는 95=캐릭터로 적는다: {r}")
        out[int(lv)] = name
    return out


def _next_args(p):
    p.add_argument("--all", action="store_true", help="남은 단계를 모두")
    p.add_argument("--marks", action="store_true", help="트리 화면에 띄울 표시")


def _next(a):
    return tree.marks() if a.marks else _plan.left_steps(most=None) if a.all else tree.next()


def _next_text(n):
    if isinstance(n, TreeMarks):
        return "\n".join([f"표시: 빼기 {n.counts['refund']}, 옮기기 {n.counts['move']}, 찍기 {n.counts['alloc']}", *(f"{m.step:3d}. {m.kind} {m.ko} [{m.id}]" for m in n.markers)])
    head = f"남은 포인트 {n.passive_left}(세트 1 {n.set_left[0]}, 세트 2 {n.set_left[1]}) · {n.done}/{n.total}단계"
    return "\n".join([head, *map(_step, n.steps), *([n.why_none] if n.why_none else [])])


COMMANDS = {
    "tree next": Cmd(_next_args, _next, _next_text),
    "tree find": Cmd(_find_args, _find, _find_text),
    "tree order": Cmd(_order_args, lambda a: tree.order(a.goal, _via(a.via), _nodes(a.lock)), _plan_text),
    "tree use": Cmd(lambda p: p.add_argument("goal", help="순서표를 만들어 둔 캐릭터"), lambda a: tree.use(a.goal), _plan_text),
}
