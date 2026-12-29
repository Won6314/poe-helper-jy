"""짧은 확인. 바깥에 묻지 않는다. saved/의 둘은 같은 때(2026-12-27)에 받은 것이다: economy.json은 닌자의 답(이름과 값만), old.json은 옛 `craft prices`가 만든 표."""
import json, os

from app.contracts import ToolStatus
from .economy import age_h, convert, money, saved

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved')


def _read(name):
    with open(os.path.join(SAVED, name), encoding='utf-8') as f:
        return json.load(f)


def health() -> ToolStatus:
    t = saved()
    if not t:
        return ToolStatus('ninja', False, '받은 시세가 없다', 'poe price refresh')
    old = age_h(t.at) > 6
    line = f'시세 {len(t.ex)}개, {t.at[5:16].replace("T", " ")}, 1 div = {t.ex_per_div:g} ex' + (f', 못 받은 종류 {len(t.errors)}개' if t.errors else '')
    return ToolStatus('ninja', not (old or t.errors), line, 'poe price refresh' if old or t.errors else None)


def check() -> ToolStatus:
    t, old = convert(_read('economy.json'), {}), _read('old.json')
    new = {k: round(v, 3) for k, v in t.ex.items()}                      # 옛 표는 소수 셋째 자리까지다
    bad = [f'{k} {old["items"].get(k)} → {new.get(k)}' for k in sorted(old['items'].keys() | new.keys()) if old['items'].get(k) != new.get(k)]
    if t.ex_per_div != old['ex_per_div']:
        bad.append(f'1 div {old["ex_per_div"]} → {t.ex_per_div}')
    if '없는-이름' in t.ex or money(t, 3, '없는-이름').ex is not None:
        bad.append('모르는 이름의 값이 None이 아니다')
    if money(t, 3, 'chaos').ex != 3 * t.ex['chaos']:
        bad.append('chaos를 ex로 못 바꿈')
    return ToolStatus('ninja', not bad, f'{len(bad)}개 다름: ' + ', '.join(bad[:5]) if bad else f'저장된 답으로 만든 시세 {len(new)}개가 옛 시세와 같다. 모르는 이름은 None', None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
