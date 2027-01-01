"""짧은 확인. 바깥에 묻지 않는다. saved/의 economy.json(닌자의 답, 이름과 값만)과 old.json(옛 `craft prices`가 만든 표)은 같은 때(2026-12-27)에 받은 것이고,
uniques.json은 2027-01-01에 받은 유니크의 답에서 쓰는 칸만 남긴 것이다."""
import json, os, re, tempfile
from unittest import mock

from app import base, gamedata
from app.base import ToolError
from app.contracts import ToolStatus
from . import economy, uniques
from .economy import age_h, convert, money, saved

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved')


def _read(name):
    with open(os.path.join(SAVED, name), encoding='utf-8') as f:
        return json.load(f)


def health() -> ToolStatus:
    t, u = saved(), uniques.saved()
    if not t:
        return ToolStatus('ninja', False, '받은 시세가 없다', 'poe price refresh')
    old = age_h(t.at) > 6
    line = f'시세 {len(t.ex)}개, {t.at[5:16].replace("T", " ")}, 1 div = {t.ex_per_div:g} ex' + (f', 못 받은 종류 {len(t.errors)}개' if t.errors else '')
    line += f', 유니크 {len(u.rows)}줄, {u.at[5:16].replace("T", " ")}' + (f', 못 받은 종류 {len(u.errors)}개' if u.errors else '') if u else ', 유니크 시세는 아직 안 받음'
    return ToolStatus('ninja', not (old or t.errors), line, 'poe price refresh' if old or t.errors else None)


def _uniques():
    """저장된 유니크의 답 -> (틀린 것들, 한 줄)"""
    answers = _read('uniques.json')
    t, bad = uniques.convert(answers, {}), []
    names = {u.en for u in gamedata.names('Unique')}      # gamedata.name은 이름이 같은 재료(Temporalis)를 먼저 주므로 묶음으로 본다
    named = [r for r in t.rows if r.name in names]
    lists = {}
    for r in t.rows:
        if r.base not in lists:
            try:
                lists[r.base] = {u.en for u in gamedata.uniques(r.base)}
            except ToolError:
                lists[r.base] = set()
    maul = next(r for r in t.rows if (r.name, r.base) == ('Tidebreaker', 'Pointed Maul'))
    if maul.skills != ('Level (11-19) Anchor Drop',) or '+(2-3) to Level of all Melee Skills' not in maul.rolls:
        bad.append(f'물결 분쇄기의 굴림과 스킬을 못 읽음: {maul.rolls} {maul.skills}')
    if len({(r.name, r.base) for r in t.rows}) != len(t.rows):
        bad.append('이름과 베이스가 같은 유니크가 두 줄이다')
    if len(named) != len(t.rows):
        bad.append('이름을 모르는 유니크: ' + ', '.join(r.name for r in t.rows if r.name not in names))
    down = mock.Mock(side_effect=OSError('막음'))
    with tempfile.TemporaryDirectory(prefix='ninja-check-') as d, mock.patch.dict(os.environ, {'POE_VAR': d, 'POE_MARKET': ''}), mock.patch.object(base, 'config', return_value=mock.Mock(league='시험')):
        now = lambda url, league, kind: answers[kind]['answer'] if kind in answers else down()
        with mock.patch.object(economy, '_download', now):      # 화폐는 다 막히고 유니크만 온다
            one = uniques.unique_prices('Headhunter', 'Heavy Belt', False)
            if len(one.rows) != 1 or one.rows[0].ex < 1000 or uniques.unique_prices('Headhunter', 'Heavy Belt', True).rows:
                bad.append(f'헤드헌터의 줄을 못 찾음: {one.rows}')
            try:
                economy.prices()
                bad.append('화폐를 못 받았는데 표가 나옴')
            except ToolError:
                pass
        with mock.patch.object(economy, '_download', down):     # 다 막히면 앞의 답을 쓰고 까닭을 적는다
            again = uniques.unique_prices(max_age_h=0)
            if len(again.rows) != len(t.rows) or len(again.errors) != len(uniques.TYPES):
                bad.append('못 받았을 때 앞의 유니크 시세를 안 씀')
    plain = [r for r in t.rows if not re.match('Rune(mastered|forged) ', r.base)]      # 룬벼림한 베이스는 목록에 따로 없다
    lost = [f'{r.name}({r.base})' for r in plain if r.name not in lists[r.base]]
    return bad, f'유니크 {len(t.rows)}줄의 이름을 모두 앎. 룬벼림을 뺀 {len(plain)}줄 가운데 베이스의 유니크 목록에 없는 것 {len(lost)}: {", ".join(lost)}'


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
    wrong, line = _uniques()
    bad += wrong
    return ToolStatus('ninja', not bad, f'{len(bad)}개 다름: ' + ', '.join(bad[:5]) if bad else f'저장된 답으로 만든 시세 {len(new)}개가 옛 시세와 같다. 모르는 이름은 None. {line}', None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
