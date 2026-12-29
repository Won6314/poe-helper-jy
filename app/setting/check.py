"""짧은 확인(설계 10.2). 세팅을 옮긴 폴더에서 바꿔 보므로 진짜 세팅은 안 건드린다."""
import os, shutil, tempfile

from app.base import ToolError
from app.contracts import ToolStatus


def _refused(f, *a):
    try:
        f(*a)
    except ToolError as e:
        return e.code == 'bad_input'
    return False


def check() -> ToolStatus:
    import argparse
    from app.setting import commands, core
    bad, was, mine = [], os.environ.get('POE_SETTINGS'), core._file(core.MINE)
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(mine, d)
        os.environ['POE_SETTINGS'] = d
        try:
            first = core.resolve()
            if core.resolve(put={'rules.always.multiplierRage': 31}).key == first.key or core.resolve(put={'boss.level': '82'}).key == first.key:
                bad.append('수를 바꿔도 key가 같음')
            if core.resolve(put={'boss.res.fire': str(float(core.get().boss.res.get('fire') or 0))}).key != first.key:
                bad.append('같은 수인데 key가 다름')
            once = core.get(put={'score.wear_min_pct': '3', 'rules.always.multiplierRage': 31})
            if (once.score.wear_min_pct, once.rules.always['multiplierRage']) != (3, 31) or core.get().score.wear_min_pct == 3 or not _refused(core.get, core.MINE, {'score.wear': 'ㅁ'}):
                bad.append('이번만 바꾸는 것이 안 되거나 저장됨')
            one, two = core.get().rules.results[:2]
            for path, v in (('rules.always.enemyIsBoss', 'Pinnacle'), ('rules.groups.boss.enemyFireResist', 45), ('rules.lines', ['Enemies have -20% to Fire Resistance']),
                            (f'rules.results.{one.key}.value', 'MainHand.AverageHit * EnemyDamageMult'), (f'rules.results.{one.key}.label', two.label), ('score.wear_min_pcts', 3), ('content.expedition.지두', 6),
                            ('tree.enough', {'mana': 1}), ('tree.weight', {'mana': 1}), *((f'tree.{x}', {k: 0}) for k in core.get().tree.raise_keys[:1] for x in ('enough', 'weight')), ('tree.put', {'mob.ress.fire': 75}), ('tree.put', {'tree.set_points': 1})):
                if not _refused(core.put, core.MINE, path, v):
                    bad.append(f'거절하지 않음: {path}')
            if core.resolve() != first:
                bad.append('거절한 것이 저장됨')

            def target(*words):
                p = argparse.ArgumentParser()
                commands.COMMANDS['setting target'].args(p)
                return commands.COMMANDS['setting target'].run(p.parse_args(words)).enemies[0].res
            if set(target('--res', '0').values()) != {0} or len(core.get().boss.res) != 4:
                bad.append('--res 0이 네 원소를 0으로 만들지 않음')
            if target('--res', '화염=45')['fire'] != 45 or target('--res', '자료') is None or core.get().boss.res:
                bad.append('--res 화염=45나 자료가 안 됨')
            key = core.resolve().key
            if core.put(core.MINE, 'tree.put', '{"mob.res.fire": 75}').tree.put != {'mob.res.fire': 75} or core.resolve().key != key:
                bad.append('tree.put이 저장되지 않거나 다른 명령의 조건까지 바꿈')
            core.put(core.MINE, 'score.wear_min_pct', '3')
            if core.get().score.wear_min_pct != 3 or not os.path.exists(core._file(core.MINE) + '.prev'):
                bad.append('저장이 안 됨')
        finally:
            os.environ.pop('POE_SETTINGS')
            if was:
                os.environ['POE_SETTINGS'] = was
    return ToolStatus('setting', not bad, ' / '.join(bad) or f'조건을 바꾸면 key가 바뀌고, 적을 rules에 넣으면 거절함 · {first.label}', None)


if __name__ == '__main__':
    print(check())
