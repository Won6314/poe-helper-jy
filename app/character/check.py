"""짧은 확인: 견본 캐릭터 1명으로 대표 swap·compare·mods 1회만 확인한다. 거래소에 묻지 않는다."""
import contextlib, dataclasses, os, shutil, tempfile

from app import base
from app.base import ToolError
from app.contracts import Change, Money, PartSource, ToolStatus

E2E = os.path.join(base.ROOT, 'app', 'samples', 'e2e')
ME = '시험-92'
OLD_BOSS = {'boss': {'name': 'PoB 최상위 보스', 'level': 83, 'res': {'fire': 0, 'cold': -15, 'lightning': 0, 'chaos': 0}, 'res_add': 0, 'stun_inc': 0, 'damage_inc': 0, 'hits_as': 'pinnacle', 'curse_less': None}}
LISTING = '루비: 방어도 16% 증가; 치명타 피해 보너스 12% 증가; 화염 저항 최대치 +1%; 철퇴 사용 시 피해 10% 증가'
WANT = {'ps': -2.3, 'stampedeMove': 1.1, 'rareStampede': 1.4, 'bossEHP': 0.0}


@contextlib.contextmanager
def _room():
    was = {k: os.environ.get(k) for k in ('POE_VAR', 'POE_SETTINGS', 'POE_MARKET')}
    with tempfile.TemporaryDirectory(prefix='poe-character-') as d:
        for part in ('var', 'settings'):
            shutil.copytree(os.path.join(E2E, part), os.path.join(d, part))
        cfg = base.settings('config.json')
        if os.path.exists(cfg) and not os.path.exists(os.path.join(d, 'settings', 'config.json')):
            shutil.copy(cfg, os.path.join(d, 'settings', 'config.json'))
        os.environ.update(POE_VAR=os.path.join(d, 'var'), POE_SETTINGS=os.path.join(d, 'settings'), POE_MARKET='saved')
        try:
            yield
        finally:
            for k, v in was.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def _item(slot, source, **kw):
    return Change(**{**dict.fromkeys(f.name for f in dataclasses.fields(Change)), 'kind': 'item', 'slot': slot, 'source': source, 'node_set': 0, 'node_off': False, **kw})


def check() -> ToolStatus:
    from . import change, table
    bad = []
    with _room():
        try:
            got, _ = change.fetch(PartSource('text', LISTING))
            swapped = change.swap(ME, [_item('gloves_jewel', PartSource('listing', '1328.1'), got=got, paid=Money(3, 'chaos', 44.9))])
            t = table.compare([swapped.name, ME], ME, put=OLD_BOSS)
            c = t.columns[0]
            if {k: c.diff_pct[k] for k in WANT} != WANT:
                bad.append(f'diff_pct 불일치: { {k: c.diff_pct[k] for k in WANT} } != {WANT}')
            if c.wear != 'same' or c.price != Money(44.9, 'exalted', 44.9):
                bad.append(f'wear/price 불일치: {c.wear}, {c.price}')
            if {v for v in t.columns[1].diff_pct.values() if v is not None} != {0.0}:
                bad.append('자기 자신 비교가 0이 아님')
            m = table.mods(ME)
            if not m.rows:
                bad.append('mods 비어 있음')
        except ToolError as e:
            return ToolStatus('character', False, f'확인이 멈췄다: {e.say}', e.fix)
    return ToolStatus('character', not bad, ' / '.join(bad) or f"대표 swap·compare·mods 정상 (보스 한 방 {t.base.values['ps']:,.0f})", None)


if __name__ == '__main__':
    r = check()
    print(r.line)
    raise SystemExit(not r.ok)
