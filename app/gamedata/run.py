"""손으로 돌려 보는 입구: python3 -m app.gamedata.run refresh 옵션 | clip < 글 | clips <폴더> | pob <캐릭터 xml>"""
import glob, html, json, re, sys

from app import gamedata
from app.base import dto


def show(item):
    print(f'{item.rarity} {item.name} | {item.base} ({item.base_en}) {item.category} i{item.ilvl} 착용 {item.need_level} 품질 {item.quality} 홈 {item.sockets} {item.runes} 타락 {item.corrupted} 스킬 {item.skills} 수 {item.count} {item.props}')
    for x in item.lines:
        print(f'  {x.kind} {x.side}{x.tier} {x.mod_id} {x.stats}{" 숨음" if x.hidden else ""} | {x.text!r} | {x.en!r}')
    for u in item.unknown:
        print('  !! 못 읽음', u)


def clips(folder):
    """저장된 복사 글 전부: 못 읽은 줄이 있는 것만 보인다"""
    seen, bad = set(), 0
    for f in sorted(glob.glob(folder + '/*.jsonl')):
        for l in open(f, encoding='utf-8'):
            t = json.loads(l).get('text') if '"event": "clip"' in l else None
            if not t or t in seen:
                continue
            seen.add(t)
            try:
                it = gamedata.read_clip(t)
            except gamedata.fetch.ToolError as e:
                print('오류', e, t[:80].replace('\n', ' '))
                continue
            miss = [x for x in it.lines if not x.stats and not x.hidden or x.kind not in ('implicit', 'rune', 'enchant') and it.rarity in ('Rare', 'Magic') and not x.mod_id]
            if it.unknown or miss:
                bad += 1
                show(it)
    print(f'글 {len(seen)}개, 볼 것 {bad}개')


if __name__ == '__main__':
    what, *rest = sys.argv[1:]
    if what == 'refresh':
        for t in rest:
            print(gamedata.refresh(t))
    elif what == 'clip':
        show(gamedata.read_clip(sys.stdin.read()))
    elif what == 'clips':
        clips(rest[0])
    elif what == 'pob':
        for m in re.finditer(r'<Item [^>]*>(.*?)(?:<ModRange|</Item>)', open(rest[0], encoding='utf-8').read(), re.S):
            show(gamedata.read_pob(html.unescape(m[1])))
    elif what == 'raw':
        print(gamedata.read_clip(sys.stdin.read()).raw_en)
    elif what == 'needs':
        print(*gamedata.needs(rest[0], tuple(rest[1:])), sep='\n')
