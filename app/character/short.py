"""모자란 것: 상한에 모자란 저항, 요구 능력치, 정신력. 기준의 주의와 상태의 경고가 이것 하나를 쓴다."""
from app import engine

ELE = {'fire': '화염', 'cold': '냉기', 'lightning': '번개'}
RES = {**ELE, 'chaos': '카오스'}
STAT = {'str': '힘', 'dex': '민첩', 'int': '지능'}


def lacks(m, full):
    """full = 저항을 상한까지 채워 잰 것. 모자라지 않으면 None"""
    v, out = m.values, []

    def gap(s):
        return [f'{ko} {v[k]:g}/{full.values[k]:g}%' for r, ko in RES.items() if (k := f'res{s}.{r}') in v and v[k] < full.values.get(k, v[k])]
    if full:
        one, two = gap(''), gap('2')
        out += ['상한에 모자란 저항: ' + ', '.join(one)] if one else []
        out += ['상한에 모자란 저항(무기 세트 2): ' + ', '.join(two)] if two and two != one else []
    for k, ko in STAT.items():
        for s in ('', '2'):
            have, need = v.get(f'{k}{s}.have'), v.get(f'{k}{s}.need')
            if have is not None and need is not None and have < need:
                out.append(f'요구 {ko} {have:g}/{need:g}(무기 세트 {s or 1})')
    if v.get('spirit.free', 0) < 0:
        out.append(f"정신력 {v['spirit.free']:g}")
    return out


def _maybe(v):
    """상한에 모자랄 수 있나. 넘친 저항은 상한까지 찬 것이고, 세트 2는 세트 1보다 낮을 때 의심한다"""
    return any(v.get(f'resTotal.{r}', 0) <= v[f'res.{r}'] or v.get(f'res2.{r}', v[f'res.{r}']) < v[f'res.{r}'] for r in RES if f'res.{r}' in v)


def fill(builds, got, setup):
    """저항이 상한에 모자란 것만 상한까지 채워 다시 잰다 -> [Measurement | None]"""
    todo = [i for i, m in enumerate(got) if not m.err and _maybe(m.values)]
    out = [None] * len(got)
    for i, full in zip(todo, engine.measure([builds[i] for i in todo], setup, fill_res=True) if todo else ()):
        if not full.err and any(full.values.get(k, x) > x for k, x in got[i].values.items() if k.startswith(('res.', 'res2.'))):
            out[i] = full
    return out
