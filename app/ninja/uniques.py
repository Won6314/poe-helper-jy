"""유니크의 시세. 받고 저장하는 방식은 화폐와 같고(economy), 표와 잠금은 따로다. 그래서 한쪽이 실패해도 다른 쪽은 그대로다.

닌자의 값은 이름과 베이스마다 하나다. 굴림이나 고른 옵션이 좋은 것이 얼마인지는 모른다.
"""
import dataclasses, re

from app import base
from app.contracts import UniquePrice, UniqueTable

from . import economy

URL = 'https://poe.ninja/poe2/api/economy/stash/current/item/overview?'
TYPES = ('UniqueWeapons', 'UniqueArmours', 'UniqueAccessories', 'UniqueFlasks', 'UniqueCharms', 'UniqueJewels', 'UniqueTablets')      # UniqueRelics는 404다
ROLL = re.compile(r'\(-?[\d.]+--?[\d.]+\)')


def _path():
    return base.var('ninja', 'uniques.json')


def saved():
    return economy.load(_path(), UniqueTable)


def _texts(mods):
    """옵션들의 글. "[Melee|Melee] Skills" → "Melee Skills" """
    return [re.sub(r'\[(?:[^\]|]*\|)?([^\]]*)\]', r'\1', m['text']) for m in mods or () if m.get('text')]


def convert(answers, errors):
    """{종류: {"at", "answer"}} -> UniqueTable. 값이 없는 줄은 넣지 않는다(모름)."""
    rows, last = [], max(answers.values(), key=lambda a: a['at'])
    for kind in TYPES:
        if kind not in answers:
            continue
        a = answers[kind]['answer']
        for x in a['lines']:
            if x.get('primaryValue'):
                rows.append(UniquePrice(name=x['name'], base=x['baseType'], ex=x['primaryValue'] * a['core']['rates']['exalted'], listings=x.get('listingCount') or 0,
                                        corrupted=bool(x.get('corrupted')), options=sum(bool(m.get('optional')) for m in x.get('explicitModifiers') or ()),
                                        rolls=tuple(s for k in ('implicitModifiers', 'explicitModifiers') for s in _texts(x.get(k)) if ROLL.search(s)),
                                        skills=tuple(_texts(x.get('grantedSkillModifiers'))), at=answers[kind]['at']))
    rates = last['answer']['core']['rates']
    return UniqueTable(v=1, at=last['at'], chaos_ex=rates['exalted'] / rates['chaos'] if rates.get('chaos') else None, rows=tuple(rows), errors=errors)


def unique_prices(name: str | None = None, base_en: str | None = None, corrupted: bool | None = None, max_age_h: float = 6) -> UniqueTable:
    """조건에 맞는 줄만 남긴 표. 이름과 베이스는 영어이고 글자까지 같아야 한다. 안 적은 조건은 가리지 않는다. 줄이 없으면 모르는 것이다(0이 아니다)"""
    t = economy.keep(_path(), UniqueTable, URL, TYPES, 'uniques', convert, max_age_h)
    return dataclasses.replace(t, rows=tuple(r for r in t.rows if name in (None, r.name) and base_en in (None, r.base) and corrupted in (None, r.corrupted)))
