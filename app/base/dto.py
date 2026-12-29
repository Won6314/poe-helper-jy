"""DTO를 쓰고 읽고 뽑는다. 표기 규칙은 설계 5.0. 확인과 뽑기는 gen.py."""
from __future__ import annotations
import dataclasses, functools, inspect, json, math, os, types, typing
from typing import Any, Literal

from .errors import ToolError

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANY_OK = {("CraftRule", "when"), ("CraftRule", "steps"), ("PobFix", "put"), ("MeasureRules", "always"), ("MeasureRules", "groups"), ("TreeRule", "put"), ("GameEvent", "data"), ("PobTable", "rows")}


@functools.cache
def fields(cls) -> dict[str, tuple[str, Any]]:
    """JSON 이름 → (파이썬 이름, 타입). 끝의 _는 JSON에서 뗀다(from_ → from)"""
    hints = typing.get_type_hints(cls)
    return {f.name.removesuffix("_"): (f.name, hints[f.name]) for f in dataclasses.fields(cls)}


def is_dto(tp) -> bool:
    return isinstance(tp, type) and dataclasses.is_dataclass(tp)


def _arms(tp) -> list:
    """A | B | None → [A, B]. |가 없으면 빈 목록"""
    return [a for a in typing.get_args(tp) if a is not type(None)] if typing.get_origin(tp) in (typing.Union, types.UnionType) else []


def _optional(tp):
    """(None을 뺀 타입, None을 받나)"""
    rest = _arms(tp)
    if rest:
        if len(rest) == 1:
            return rest[0], True
        raise TypeError(f"DTO의 칸에서 |는 | None에만 쓴다: {tp}")
    return tp, False


# ---- 쓰기 ----

def plain(x: Any) -> Any:
    """DTO, DTO의 목록이나 사전 → json이 쓰는 값"""
    if is_dto(type(x)):
        return {j: plain(getattr(x, n)) for j, (n, _) in fields(type(x)).items()}
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if x is None or isinstance(x, (str, bool, int)):
        return x
    if isinstance(x, float):
        if not math.isfinite(x):
            raise ToolError("bad_input", f"JSON에 못 쓰는 수: {x}")
        return x
    raise ToolError("bad_input", f"DTO에 못 넣는 값: {type(x).__name__}")


def dump(x: Any, indent: int | None = None) -> str:
    return json.dumps(plain(x), ensure_ascii=False, indent=indent, allow_nan=False)


# ---- 읽기 ----

def _bad(where: str, say: str):
    return ToolError("bad_input", f"{where or '맨 위'}: {say}")


def _short(x) -> str:
    return repr(x)[:60]


def build(tp, x: Any, where: str = "", table: bool = False) -> Any:
    """json이 읽은 값 → tp. table이면 엔진이 돌려준 Lua 표도 받는다: 없는 칸은 None을 받는 칸일 때만 None, 빈 표는 타입대로"""
    arms = _arms(tp)
    if len(arms) > 1 and x is not None:      # 함수의 인자와 답에만 있다(int | str). 먼저 맞는 것
        for a in arms:
            try:
                return build(a, x, where, table)
            except ToolError:
                pass
        raise _bad(where, f"{spell(tp)}이 와야 하는데 {_short(x)}")
    tp, none_ok = (tp, type(None) in typing.get_args(tp)) if len(arms) > 1 else _optional(tp)
    if x is None:
        if none_ok or tp is Any or tp is type(None):
            return None
        raise _bad(where, "null이 올 수 없다")
    if tp is Any:
        return _lua(x) if table else x
    if table:
        x = _shallow(x, tp)
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if is_dto(tp):
        if not isinstance(x, dict):
            raise _bad(where, f"{tp.__name__}이 와야 하는데 {_short(x)}")
        fs = fields(tp)
        more = [k for k in x if k not in fs]
        less = [k for k, (_, t) in fs.items() if k not in x and not (table and _optional(t)[1])]
        if more or less:
            raise _bad(where, tp.__name__ + (f"에 없는 칸 {more}" if more else "") + (f"의 빠진 칸 {less}" if less else ""))
        return tp(**{n: build(t, x.get(j), f"{where}.{j}" if where else j, table) for j, (n, t) in fs.items()})
    if origin is Literal:
        if table and isinstance(x, float) and x.is_integer():
            x = int(x)
        if any(x == a and type(x) is type(a) for a in args):
            return x
        raise _bad(where, f"{_short(x)}는 {', '.join(map(str, args))} 가운데 하나가 아니다")
    if origin in (tuple, list):
        if not isinstance(x, (list, tuple)):
            raise _bad(where, f"목록이 와야 하는데 {_short(x)}")
        if origin is list or args[-1:] == (Ellipsis,):
            got = [build(args[0], v, f"{where}[{i}]", table) for i, v in enumerate(x)]
            return got if origin is list else tuple(got)
        if len(x) != len(args):
            raise _bad(where, f"{len(args)}개가 와야 하는데 {len(x)}개")
        return tuple(build(a, v, f"{where}[{i}]", table) for i, (a, v) in enumerate(zip(args, x)))
    if origin is dict:
        if not isinstance(x, dict):
            raise _bad(where, f"사전이 와야 하는데 {_short(x)}")
        return {_key(args[0], k, where): build(args[1], v, f"{where}.{k}", table) for k, v in x.items()}
    if tp is float and isinstance(x, (int, float)) and not isinstance(x, bool):
        return x
    if tp is int and table and isinstance(x, float) and x.is_integer():
        return int(x)
    if tp in (int, str, bool) and type(x) is tp:
        return x
    raise _bad(where, f"{spell(tp)}이 와야 하는데 {_short(x)}")


def _key(tp, k, where):
    if tp is int:
        try:
            return int(k)
        except ValueError:
            raise _bad(where, f"열쇠가 번호가 아니다: {_short(k)}") from None
    return build(tp, str(k), f"{where}의 열쇠")


def load(tp, text: str) -> Any:
    """글 → tp. tp는 DTO나 list[DTO] 같은 타입"""
    try:
        x = json.loads(text)
    except ValueError as e:
        raise ToolError("bad_input", f"JSON이 아니다: {e}") from None
    return build(tp, x)


# ---- Lua 표 ----

def _is_lua(x) -> bool:
    return not isinstance(x, (dict, list, tuple, str, bytes)) and hasattr(x, "items") and hasattr(x, "keys")


def _pairs(x):
    return [(k.decode("utf-8") if isinstance(k, bytes) else k, v) for k, v in x.items()]


def _shallow(x, tp):
    """한 겹만 푼다. 목록인지 사전인지는 tp가 정한다"""
    if isinstance(x, bytes):
        return x.decode("utf-8")
    if not _is_lua(x):
        return x
    got = dict(_pairs(x))
    if typing.get_origin(tp) not in (tuple, list) or not all(isinstance(k, (int, float)) for k in got):
        return got
    size, args = max(got, default=0), typing.get_args(tp)
    if args[-1:] != (Ellipsis,) and typing.get_origin(tp) is tuple:
        size = max(size, len(args))      # 짝의 끝이 nil이면 Lua 표에서 사라진다
    return [got.get(i) for i in range(1, int(size) + 1)]


def _lua(x):
    """모양을 모르는 Lua 표: 1부터 이어지면 목록, 그 밖은 사전(번호 열쇠는 글), 빈 표는 {}. 함수는 뺀다"""
    if isinstance(x, bytes):
        return x.decode("utf-8")
    if isinstance(x, (list, tuple)):
        return [_lua(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _lua(v) for k, v in x.items()}
    if _is_lua(x):
        got = {k: v for k, v in _pairs(x) if _is_lua(v) or not callable(v)}
        if got and set(got) == set(range(1, len(got) + 1)):
            return [_lua(got[i]) for i in range(1, len(got) + 1)]
        return {str(int(k)) if isinstance(k, float) and k.is_integer() else str(k): _lua(v) for k, v in got.items()}
    return x


def from_table(tp, table: Any) -> Any:
    """엔진이 돌려준 Lua 표(lupa) → 공용 DTO"""
    return build(tp, table, table=True)


# ---- 타입을 글로 ----

def spell(tp) -> str:
    """타입 → 파이썬 글. 새 프로세스가 답의 타입을 이 글로 알린다"""
    if tp is type(None):
        return "None"
    if tp is Any:
        return "Any"
    if _arms(tp):
        return " | ".join(map(spell, typing.get_args(tp)))
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if origin is Literal:
        return f"Literal[{', '.join(map(repr, args))}]"
    if origin:
        return f"{origin.__name__}[{', '.join('...' if a is Ellipsis else spell(a) for a in args)}]"
    return tp.__name__


def named(text: str) -> Any:
    """spell의 글 → 타입"""
    from .. import contracts
    got = eval(text, {"__builtins__": {}, "Any": Any, "Literal": Literal, "tuple": tuple, "list": list, "dict": dict,
                      "str": str, "int": int, "float": float, "bool": bool, **{c.__name__: c for c in classes(contracts)}})
    return type(None) if got is None else got


def _short_type(tp) -> str:
    """dto.json과 dto.ps1의 글: str|null · a,b|null · [Tile] 목록 · (str, float) 짝 · {int: Item} 사전"""
    inner, none_ok = _optional(tp)
    origin, args = typing.get_origin(inner), typing.get_args(inner)
    if origin is Literal:
        out = ",".join(map(str, args))
    elif origin is tuple:
        out = f"[{_short_type(args[0])}]" if args[-1] is Ellipsis else f"({', '.join(map(_short_type, args))})"
    elif origin is dict:
        out = f"{{{_short_type(args[0])}: {_short_type(args[1])}}}"
    else:
        out = "any" if inner is Any else inner.__name__
    return out + ("|null" if none_ok else "")


@functools.cache
def classes(module) -> tuple[type, ...]:
    """그 파일에서 정한 DTO를 적힌 차례로"""
    return tuple(c for c in vars(module).values() if is_dto(c) and c.__module__ == module.__name__)


def json_text(module) -> str:
    rows = {c.__name__: {j: _short_type(t) for j, (_, t) in fields(c).items()} for c in classes(module)}
    return "{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in rows.items()) + "\n}\n"


def ps1_text(tops: list[type]) -> str:
    """tops와 그 안에 든 DTO 모두를 PowerShell 표로. pc가 app/pc/shapes.py의 것으로 app/pc/windows/dto.ps1을 만든다"""
    seen: list[type] = []

    def visit(tp):
        if is_dto(tp) and tp not in seen:
            seen.append(tp)
            for _, t in fields(tp).values():
                visit(t)
        for a in typing.get_args(tp):
            visit(a)
    for c in tops:
        visit(c)
    quote = lambda s: "'" + s.replace("'", "''") + "'"
    return "$Dto = @{}\n" + "".join(f"$Dto.{c.__name__} = [ordered]@{{ {'; '.join(f'{quote(j)} = {quote(_short_type(t))}' for j, (_, t) in fields(c).items())} }}\n" for c in seen)


# ---- 확인 ----

def problems(module, any_ok=ANY_OK) -> list[str]:
    """5.0의 표기 규칙을 어긴 곳"""
    out = []

    def walk(tp, where):
        try:
            tp, _ = _optional(tp)
        except TypeError as e:
            out.append(f"{where}: {e}")
            return
        origin, args = typing.get_origin(tp), typing.get_args(tp)
        if tp is Any:
            if tuple(where.split(".")) not in any_ok:
                out.append(f"{where}: Any를 쓸 수 없는 자리")
        elif origin is Literal or tp in (str, int, float, bool) or is_dto(tp):
            pass
        elif origin is tuple and args:
            for a in args:
                if a is not Ellipsis:
                    walk(a, where)
        elif origin is dict:
            if args[0] not in (str, int) and typing.get_origin(args[0]) is not Literal:
                out.append(f"{where}: 사전의 열쇠는 str이나 int")
            walk(args[1], where)
        else:
            out.append(f"{where}: 쓸 수 없는 타입 {tp}")
    for c in classes(module):
        if c.__bases__ != (object,) or not c.__dataclass_params__.frozen:
            out.append(f"{c.__name__}: 상속 없는 @dataclass(frozen=True)여야 한다")
        for f in dataclasses.fields(c):
            if f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING:
                out.append(f"{c.__name__}.{f.name}: 기본값이 있다")
        out += [f"{c.__name__}.{k}: 메서드가 있다" for k, v in vars(c).items() if inspect.isfunction(v) and not k.startswith("__")]
        for n, t in typing.get_type_hints(c).items():
            walk(t, f"{c.__name__}.{n}")
    return out


def sample(name: str) -> Any:
    """app/samples/<DTO>.json을 DTO로. 부를 모듈이 아직 없을 때 쓴다"""
    from .. import contracts
    try:
        with open(os.path.join(APP, "samples", name + ".json"), encoding="utf-8") as f:
            return load(getattr(contracts, name), f.read())
    except (FileNotFoundError, AttributeError):
        raise ToolError("not_found", f"견본이 없다: {name}") from None
