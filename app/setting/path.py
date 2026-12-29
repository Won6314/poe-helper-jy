"""세팅 안의 자리("boss.res.fire", "goals.장갑.worth_div", "rules.results.ps.label")를 따라가 읽고 바꾼다. 칸의 타입은 contracts에서 읽는다."""
import dataclasses, json, types, typing

from app.base import ToolError, dto

ID = ('key', 'name', 'skill')       # 목록에서 하나를 고를 때 쓰는 칸. 없으면 0부터 센 번호


def _bare(tp):
    """X | None -> (X, 참)"""
    if typing.get_origin(tp) in (typing.Union, types.UnionType):
        rest = [a for a in typing.get_args(tp) if a is not type(None)]
        return (rest[0] if len(rest) == 1 else typing.Union[tuple(rest)]), True
    return tp, tp is typing.Any


def _deep(tp):
    return dataclasses.is_dataclass(tp) or typing.get_origin(tp) in (dict, tuple)


def _no(where, have):
    raise ToolError('bad_input', f'그런 자리가 없습니다: {where}. 쓸 수 있는 것: ' + (', '.join(map(str, have)) or '없음'))


def _pick(tp, value, parts, where):
    """자리의 첫 마디 -> (열쇠, 그 아래의 타입, 남은 마디). 사전의 열쇠와 값의 이름에는 점이 들 수 있다"""
    tp, _ = _bare(tp)
    if dataclasses.is_dataclass(tp):
        hints = typing.get_type_hints(tp)
        return (parts[0], hints[parts[0]], parts[1:]) if parts[0] in hints else _no('.'.join(where + parts[:1]), hints)
    if typing.get_origin(tp) is dict:
        sub = typing.get_args(tp)[1]
        return (parts[0], sub, parts[1:]) if _deep(_bare(sub)[0]) else ('.'.join(parts), sub, [])
    if typing.get_origin(tp) is tuple:
        sub = typing.get_args(tp)[0]
        ids = [next((x[k] for k in ID if isinstance(x, dict) and k in x), None) for x in value]
        for n in range(len(parts), 0, -1):
            name = '.'.join(parts[:n])
            if name in ids:
                return ids.index(name), sub, parts[n:]
        if parts[0].isdigit() and int(parts[0]) < len(value):
            return int(parts[0]), sub, parts[1:]
        _no('.'.join(where + parts[:1]), [x for x in ids if x] or range(len(value)))
    _no('.'.join(where + parts), ['.'.join(where)])


def _coerce(tp, v):
    """명령에서 온 글을 그 칸의 타입으로"""
    if dataclasses.is_dataclass(v):
        return dto.plain(v)
    tp, _ = _bare(tp)
    if not isinstance(v, str) or tp is str:
        return v
    if typing.get_origin(tp) is tuple and not v.lstrip().startswith('['):
        try:
            return [_coerce(typing.get_args(tp)[0], x.strip()) for x in v.split(',') if x.strip()]
        except ValueError:
            return v
    try:
        return json.loads(v)
    except ValueError:
        return v


def change(tp, old, parts, value, where=()):
    """old는 JSON 모양. 바꾼 새것을 준다. 사전의 열쇠에 None을 넣으면 지운다(None이 값인 사전은 빼고)"""
    where = list(where)
    if not parts:
        return _coerce(tp, value)
    key, sub, rest = _pick(tp, old, parts, where)
    if isinstance(old, list):
        return old[:key] + [change(sub, old[key], rest, value, where + parts[:1])] + old[key + 1:]
    if key not in old:
        if rest or where[:1] == ['content']:         # 컨텐츠의 이름은 게임이 정한 것이라 틀린 글자로 새로 생기지 않게 한다
            _no('.'.join(where + [key]), old)
        old = {**old, key: None}
    new = change(sub, old[key], rest, value, where + [key])
    if new is None and typing.get_origin(_bare(tp)[0]) is dict and (sub is typing.Any or not _bare(sub)[1]):
        return {k: v for k, v in old.items() if k != key}
    return {**old, key: new}


def find(tp, plain, thing, parts, where=()):
    """자리에 있는 것 그대로(DTO면 DTO). plain은 같은 것의 JSON 모양"""
    if not parts:
        return thing
    key, sub, rest = _pick(tp, plain, parts, list(where))
    if isinstance(plain, dict) and key not in plain:
        _no('.'.join([*where, key]), plain)
    if isinstance(thing, dict):
        inner = next(v for k, v in thing.items() if str(k) == key)
    else:
        inner = thing[key] if isinstance(thing, tuple) else getattr(thing, key)
    return find(sub, plain[key], inner, rest, [*where, str(key)])
