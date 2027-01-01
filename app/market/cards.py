"""고른 매물을 지금 대화의 채팅에 카드 한 장으로 띄운다."""
import os, re, subprocess
from dataclasses import replace
from app import base
from app.base import ToolError
from . import finds

KIND = {'fractured': '분열', 'desecrated': '훼손', 'crafted': '제작'}
ROOM = {'Rare': 3, 'Magic': 1}                  # 접두와 접미가 저마다 몇 자리인가. 주얼 레어는 둘


def price(x):
    p = x.price
    return f'{p.amount:g} {p.currency}'.replace(' divine', ' div').replace(' exalted', ' ex') if p else '값 없음'


def extra(i):
    """홈, 룬, 품질, 타락처럼 옵션 칸 밖의 것"""
    enchant = [x.text.replace('\n', ' / ') for x in i.lines if x.kind == 'enchant']
    return [x for x in ('타락' if i.corrupted else '', '성화' if i.sanctified else '', '' if i.identified else '미확인', f'{i.sockets}칸' if i.sockets else '', f"박힌 룬: {', '.join(i.runes)}" if i.runes else '',
                        f'품질 {i.quality}%' if i.quality else '', *(f'{k} {v:g}' for k, v in i.props.items()), *(f'{k} {v}레벨' for k, v in i.skills.items()), f"인챈트: {' / '.join(enchant)}" if enchant else '') if x]


def _table(i):
    """접두와 접미를 좌우로. 빈 자리는 '빈칸'"""
    mods = [x for x in i.lines if x.kind not in ('implicit', 'rune', 'enchant')]
    text = lambda x: '아직 안 드러난 훼손' if x.hidden else x.text.replace('\n', ' / ').replace('~', '–')
    if i.rarity not in ROOM or not any(x.side for x in mods):
        return '\n'.join(f'- {text(x)}' for x in mods) + ''.join(f'\n- {u}' for u in i.unknown)
    n = 2 if (i.category or '').startswith('jewel') and i.rarity == 'Rare' else ROOM[i.rarity]
    cell = lambda x: text(x) + (f' **{t}**' if (t := ' '.join(filter(None, ('T%d' % x.tier if x.tier else '', KIND.get(x.kind, ''))))) and not x.hidden else '')
    cols = [[cell(x) for x in mods if x.side == s] for s in 'PS']
    cols = [c + ['빈칸'] * (n - len(c)) for c in cols]
    high = max(map(len, cols))
    rows = [f'| {a} | {b} |' for a, b in zip(*(c + [''] * (high - len(c)) for c in cols))]
    return '\n'.join(['| 접두 | 접미 |', '|---|---|', *rows]) + ''.join(f'\n\n- 접두·접미 모름: {text(x)}' for x in mods if not x.side) + ''.join(f'\n\n- 못 읽은 줄: {u}' for u in i.unknown)


def _picked(picks):
    out, whole = [], {}
    for p in picks:
        if not re.fullmatch(r'\d{1,9}', p):
            x = finds.saved(p)
            out.append((p, x))
            if x.no:
                whole.setdefault(x.no.split('.')[0], None)
            continue
        r = finds.result(int(p))
        out += [(x.no, x) for x in r.listings]
        whole.setdefault(p, None)
    if not out:
        raise ToolError('not_found', '고른 검색에 매물이 없다')
    return out, [finds.result(int(n)) for n in whole]


def card(picks: tuple[str, ...], notes: dict[str, str]) -> str:
    chosen, whole = _picked(picks)
    old = [x for _, x in chosen]
    try:
        now = finds.refresh(old)
    except ToolError as e:                      # 한도 등으로 못 받으면 저장한 값으로 띄우고 그렇게 적는다
        base.log('market', 'share_unchecked', code=e.code, error=e.say[:200])
        now = [replace(x, alive=None) for x in old]
    out, opened = [], set()
    for (ref, was), x in zip(chosen, now):
        mark = {None: f"지금 있는지 확인 못 함({x.seen_at[5:16].replace('T', ' ')} 호가)", False: '팔렸거나 내림', True: '있음'}[x.alive] + (f' (값 바뀜, 전에는 {price(was)})' if x.alive and price(x) != price(was) else '')
        i, title = x.item, f'{x.item.name or x.item.base} · {price(x)}'
        fixed = [y.text.replace('\n', ' / ') for y in i.lines if y.kind == 'implicit' and y.text]
        head = ' · '.join([ref, (i.base or '') + (f' i{i.ilvl}' if i.ilvl else ''), *extra(i), mark, *fixed])
        note = notes.get(ref) or notes.get(x.no or '')
        # 제목은 찾은 조건으로 여는 검색이다(사용자 12-30 '옵션 넣어서 줘야겠다 / 사람이름 말고'). 판매자로 거른 것은 팔리면 빈 화면이라 아래에 따로 둔다
        like = finds.like_url(was) or x.url
        opened.add(like)
        only = f'[이 매물만 보기]({x.url})' if x.url and x.url != like else ''
        out.append('\n\n'.join(filter(None, [f"### {f'[{title}]({like})' if like else title}\n{head}", _table(i), note, only])))
    links = ' · '.join(f'[검색 {r.no} 전체 {r.total}건]({r.url})' for r in whole if r.query and r.url and r.url not in opened)
    return '\n\n'.join(out + ([links] if links else []))


def share(picks: tuple[str, ...], title: str, notes: dict[str, str]) -> tuple[bool, str]:
    """notes = 매물 번호 → 그 매물 밑에 붙일 글"""
    import json
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as f:
        cc = json.load(f)['cards']
    text = card(picks, notes)
    try:
        p = subprocess.run([os.path.expanduser(cc['mc_out_bin']), '--title', title], input=text, capture_output=True, text=True, timeout=cc['share_timeout_s'])
        ok, said = p.returncode == 0, (p.stderr or p.stdout).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        ok, said = False, str(e)
    if not ok:
        base.log('market', 'share_fail', error=said[:200])
    return ok, text
