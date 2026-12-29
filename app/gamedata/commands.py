"""poe data …"""
import os

from app import gamedata
from app.base.cmd import Cmd

from . import craft, fetch, store, web
from .goal import say

P_KO = {'certain': '정해짐', 'weights': '비중표', 'uniform': '똑같다고 봄', 'assumed': '추정', 'unknown': '모름'}


def _list_text(rows):
    out = [f'{t.name}: {t.rows}줄 · 받은 때 {t.fetched_at[:16]} · 바뀐 때 {t.changed_at[:16]} · 판 {(t.version or "없음")[:16]} · {t.source}' for t in rows]
    miss = [n for n in store.TABLES if n not in {t.name for t in rows}]
    if miss:
        out.append(f'없는 표: {", ".join(miss)}. poe data refresh <표>, 처음이면 poe data refresh 전부')
    out += ['', '출처'] + [f'- {k}: {s.address} · 판 {s.version} · {s.gives} → {", ".join(t for t, x in store.TABLES.items() if k in x.sources)}' for k, s in store.SOURCES.items()] + ['']
    out.append('손으로 적은 것(app/gamedata/hand): ' + ', '.join(sorted(f for f in os.listdir(store.HAND) if f.endswith('.json'))) + ', 대탐험 아이콘의 견본 그림')
    if store.have('craft_weights.json'):
        tree, unknown = craft.left_out()
        out.append('비중을 모르는 옵션(craft_options의 weight=None): ' + ', '.join(f'{k} {len(v)}개' for k, v in unknown.items()) + '. 목록은 poe data craft-rules --lost [베이스]')
        out.append('창세의 나무로만 붙어 craft_options에서 뺀 옵션: ' + ', '.join(f'{k} {len(v)}개' for k, v in tree.items()))
    away = store.have('boss.json') and store.load('boss.json')['lost']
    if away:
        out.append('못 받은 보스: ' + ' / '.join(away.values()))
    return '\n'.join(out)


def all_text(got):
    """refresh_all의 답을 글로"""
    lost = {k: v for k, v in got.items() if isinstance(v, str)}
    out = [f'{k}: {v.rows}줄' for k, v in got.items() if k not in lost]
    out.append(f'{len(out)}개를 받았다. 게임 자료의 출처에서 {web.got[0]}번, {web.got[1] / 1e6:.1f}MB')
    if lost:
        out += ['', f'못 받은 표 {len(lost)}개. 앞서 받은 것이 있으면 그것을 그대로 쓴다'] + [f'- {k}: {why}\n  {"앞의 표를 쓴다" if store.info(k) else "이 표가 없어 안 되는 것: " + store.TABLES[k].without}' for k, why in lost.items()]
    return '\n'.join(out)


def _boss(a):
    if a.new:
        fetch.add_boss(a.name)
    return gamedata.boss(a.name)


def _boss_text(b):
    r = b.res
    return (f'{b.ko} ({b.en}) {b.page_level}레벨\n체력 {b.life:,.0f} · 방어도 {b.armour:,.0f} · 저항 화염 {r["fire"]:g} 냉기 {r["cold"]:g} 번개 {r["lightning"]:g} 카오스 {r["chaos"]:g} · 기절 한계 ×{b.stun:g}\n'
            + '\n'.join(f'- {k}: {v}' for k, v in b.source.items()))


def _word(a):
    return [gamedata.add_word(a.word, a.stat)] if a.stat else gamedata.stats(a.word)


def _word_text(rows):
    return '\n'.join(f'{say(r.stat)} · {r.stat} · {r.en}' + (f' · 줄임말 {r.word}' if r.word else '') for r in rows[:30]) + (f'\n그 밖에 {len(rows) - 30}개' if len(rows) > 30 else '')


def _rules(a):
    if a.lost is not None:
        tree, unknown = craft.left_out()
        lost = {**{f'{k} (비중 모름)': v for k, v in unknown.items()}, **{f'{k} (창세의 나무로만 붙어 뺌)': v for k, v in tree.items()}}
        return {k: v for k, v in lost.items() if not a.lost or k.split(' (')[0] == craft.site_name(a.lost)}
    if a.corrupted:
        return {f'{a.corrupted}에 바알 오브가 붙일 수 있는 인챈트(확률은 공개되지 않음)': [o.ko + ''.join(f' {lo:g}~{hi:g}' for _, lo, hi in o.ranges if hi) for o in gamedata.corrupted_options(a.corrupted)]}
    words = a.word.lower().split()
    return [r for r in gamedata.craft_rules() if all(w in f'{r.id} {r.ko} {r.source}'.lower() for w in words)]


def _rules_text(rows):
    if isinstance(rows, dict):
        return '\n'.join(f'{k}: {", ".join(v)}' for k, v in rows.items()) or '비중을 모르거나 뺀 옵션이 없다'
    out = [f'{r.ko} [{r.id}] · 재료 {", ".join(f"{m}×{n}" for m, n in r.materials) or "-"} · 확률 {P_KO[r.chance]}' + (' · 꺼 둠' if r.when.get('off') else '') + (f' · 얻을 수 없음: {r.when["gone"]}' if r.when.get('gone') else '') + (f' · 셈하지 않음: {r.when["reason"]}' if r.when.get('reason') else '')
           + (f' · 듣는 제작 {", ".join(r.when["for"])}' if r.when.get('for') else '') + f' · 출처 {r.source}' for r in rows]
    bare = craft.without_address()
    return '\n'.join(out + [f'{len(rows)}줄. 출처에 주소가 없는 규칙 {len(bare)}개' + (': ' + ', '.join(bare) if bare else '')])


def _rules_args(p):
    p.add_argument('word', nargs='?', default='', help='이 낱말이 든 것만')
    p.add_argument('--lost', nargs='?', const='', metavar='베이스', help='비중을 모르는 옵션과, 창세의 나무로만 붙어 뺀 옵션')
    p.add_argument('--corrupted', metavar='베이스', help='바알 오브가 그 베이스에 붙일 수 있는 인챈트')


def _boss_args(p):
    p.add_argument('name', help='한국어나 영어 이름')
    p.add_argument('--new', action='store_true', help='poe2db에서 새로 받는다. 처음 찾는 보스는 영어 이름으로 적는다')


def _word_args(p):
    p.add_argument('word', help='줄임말이나 게임의 문구')
    p.add_argument('stat', nargs='?', help='거래소 옵션 번호. 주면 줄임말로 더한다')


COMMANDS = {
    'data list': Cmd(lambda p: None, lambda a: gamedata.tables(), _list_text),
    'data boss': Cmd(_boss_args, _boss, _boss_text),
    'data word': Cmd(_word_args, _word, _word_text),
    'data craft-rules': Cmd(_rules_args, _rules, _rules_text),
}
