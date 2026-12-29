"""PoB 빌드 글에 무엇이 들었는지 읽는다. 고치는 것은 engine.edit이 한다."""
import base64, html, json, math, re, zlib

from app.base import ToolError
from app.contracts import SLOT_POB

ITEMS = ('ItemSet', 'Items', 'activeItemSet')
SKILLS = ('SkillSet', 'Skills', 'activeSkillSet')
SPEC = ('Spec', 'Tree', 'activeSpec')
# PoB가 붙이는 줄. 두 글이 같은 물건인지 볼 때 뺀다
MARKS = re.compile(r'(Rarity|Unique ID|Item Level|Implicits|LevelReq|Selected Variant|Base Type Id|Crafted|Prefix|Suffix|Armour|Evasion|Energy Shield|Charm Slots)\b[^:]*:')


def decode(text):
    """PoB 코드, PoB 글, 닌자 응답(JSON) -> PoB 글"""
    t = text.strip()
    if t.startswith('{'):
        try:
            d = json.loads(t)
        except ValueError:
            raise ToolError('bad_input', '닌자 응답(JSON)이 중간에 잘렸다') from None
        t = (d.get('charModel') or d).get('pathOfBuildingExport') or ''
        if not t:
            raise ToolError('bad_input', '이 응답에는 PoB 코드(pathOfBuildingExport)가 없다')
    if not t.startswith('<'):
        t = re.sub(r'\s', '', t).replace('+', '-').replace('/', '_').rstrip('=')
        try:
            t = zlib.decompress(base64.urlsafe_b64decode(t + '=' * (-len(t) % 4))).decode('utf-8')
        except (ValueError, zlib.error):
            raise ToolError('bad_input', 'PoB 코드가 아니거나 중간이 잘렸다. 쓸 수 있는 것: PoB 코드, poe.ninja 캐릭터 주소, PoB 빌드 글') from None
    if '<PathOfBuilding2>' not in t:
        raise ToolError('bad_input', 'PoE2용 PoB 빌드가 아니다')
    return t


def encode(xml):
    return base64.urlsafe_b64encode(zlib.compress(xml.encode('utf-8'), 9)).decode()


def attrs(tag):
    return {k: html.unescape(v) for k, v in re.findall(r'(\w+)="([^"]*)"', tag)}


def _active(xml, kind):
    """켜져 있는 묶음의 자리. Spec은 번호가 없어 차례로 고른다. 없으면 None"""
    elem, outer, key = kind
    m = re.search(rf'<{outer}\b[^>]*>', xml)
    want = attrs(m[0]).get(key, '1') if m else '1'
    for i, x in enumerate(re.finditer(rf'<{elem}\b[^>]*?(?:/>|>.*?</{elem}>)', xml, re.S), 1):
        if (str(i) if elem == 'Spec' else attrs(x[0].split('>', 1)[0]).get('id', str(i))) == want:
            return x.span()
    return None


def _block(xml, kind):
    at = _active(xml, kind)
    return xml[at[0]:at[1]] if at else ''


def head(xml):
    """(레벨, 직업의 영어 이름)"""
    a = attrs(re.search(r'<Build\b[^>]*>', xml)[0])
    asc = a.get('ascendClassName')
    return int(a.get('level') or 1), asc if asc and asc != 'None' else a.get('className') or ''


def gear(xml):
    """{PoB의 칸 이름: 아이템의 영어 글}. 트리의 주얼 칸은 'Jewel 24912'. 빈 칸은 없다"""
    raws = {}
    for m in re.finditer(r'<Item\b([^>]*)>(.*?)</Item>', xml, re.S):
        raw = html.unescape(re.sub(r'<ModRange[^>]*/>', '', m[2]))
        raws[attrs(m[1])['id']] = '\n'.join(x.strip() for x in raw.splitlines() if x.strip())
    out = {}
    for t in map(attrs, re.findall(r'<Slot\b[^>]*/>', _block(xml, ITEMS))):
        if raws.get(t.get('itemId')) and 'name' in t:
            out[t['name']] = raws[t['itemId']]
    for t in map(attrs, re.findall(r'<Socket\b[^>]*/>', _block(xml, SPEC))):
        if raws.get(t.get('itemId')):
            out['Jewel ' + t['nodeId']] = raws[t['itemId']]
    return out


def rolled(line):
    """옵션 한 줄에서 PoB의 표시({…})를 떼고 굴림 범위 (1-2)를 그 굴림의 수로. 굴림이 안 적혀 있으면 가운데"""
    at = float(m[1]) if (m := re.search(r'\{range:([\d.]+)\}', line)) else 0.5

    def one(m):
        lo, hi, places = float(m[1]), float(m[2]), max(len(x.partition('.')[2]) for x in m.groups())
        step = 10 ** places
        return f'{math.floor((lo + at * (hi - lo)) * step + 0.5) / step:g}'
    return re.sub(r'\((-?[\d.]+)-(-?[\d.]+)\)', one, re.sub(r'\{[^}]*\}', '', line))


def lines(raw):
    """아이템 글에서 PoB가 붙이는 줄을 뺀 것: 이름, 베이스, 옵션"""
    return [rolled(x) for x in (raw or '').split('\n') if not MARKS.match(x)]


def same_item(a, b):
    """두 글이 같은 물건인가. PoB가 다시 적으며 바뀌는 표시 줄은 안 본다"""
    return lines(a) == lines(b)


def gems(xml):
    """[(스킬 이름, ((젬 이름, 레벨, 퀄리티, 켜짐), …))]. 앞이 스킬 젬이다"""
    out = []
    for m in re.finditer(r'<Skill\b[^>]*?(?:/>|>.*?</Skill>)', _block(xml, SKILLS), re.S):
        g = [attrs(t) for t in re.findall(r'<Gem\b[^>]*>', m[0])]
        if g:
            out.append((g[0].get('nameSpec') or '?', tuple((x.get('nameSpec') or '?', x.get('level') or '', x.get('quality') or '0', x.get('enabled') != 'false') for x in g)))
    return out


def main_skill(xml):
    """PoB에서 골라 둔 주 스킬의 이름. 그 묶음의 앞 젬이고, 한 묶음의 다른 스킬을 골랐으면 몇 번째인지 붙인다. 없으면 None"""
    n = attrs((re.search(r"<Build\b[^>]*>", xml) or [""])[0]).get("mainSocketGroup", "")
    n = int(n) if n.isdigit() else 0
    found = re.findall(r"<Skill\b[^>]*?(?:/>|>.*?</Skill>)", _block(xml, SKILLS), re.S)[n - 1:n] if n else []
    gem = found and re.search(r"<Gem\b[^>]*>", found[0])
    if not gem:
        return None
    at = attrs(re.match(r"<Skill\b[^>]*>", found[0])[0]).get("mainActiveSkill") or "1"
    return (attrs(gem[0]).get("nameSpec") or "?") + (f" 묶음의 {at}번째 스킬" if at.isdigit() and at != "1" else "")


def tree_version(xml):
    """찍은 트리의 판("1.0"). 안 적혀 있으면 None"""
    v = attrs((re.search(r"<Spec\b[^>]*>", _block(xml, SPEC)) or [""])[0]).get("treeVersion")
    return v and v.replace("_", ".")


def nodes(xml):
    """{찍은 노드: 무기 세트(0 = 공용)}, {능력치 노드: str|dex|int}"""
    spec = _block(xml, SPEC)
    ids = lambda tag, key: [int(x) for m in re.findall(rf'<{tag}\b[^>]*>', spec)[:1] for x in attrs(m).get(key, '').split(',') if x]
    out = dict.fromkeys(ids('Spec', 'nodes'), 0)
    for s in (1, 2, 3):
        out.update(dict.fromkeys(ids(f'WeaponSet{s}', 'nodes'), s))
    return out, {n: k for k in ('str', 'dex', 'int') for n in ids('AttributeOverride', k + 'Nodes')}


def stats(xml):
    """파일에 적힌 능력치(그 파일을 만든 쪽이 셈한 것)"""
    return {k: float(v) for k, v in re.findall(r'<PlayerStat stat="(\w+)" value="([-\d.e+]+)"', xml)}


def pob_slots(slot):
    """우리 칸 이름 -> PoB의 칸 이름들"""
    if slot.startswith('jewel:'):
        return ('Jewel ' + slot[6:],)
    if slot not in SLOT_POB:
        raise ToolError('bad_input', f'그런 칸이 없다: {slot}')
    return SLOT_POB[slot]


def our_slot(pob):
    """PoB의 칸 이름 -> 우리 칸 이름. 우리가 안 쓰는 칸은 None"""
    if pob.startswith('Jewel '):
        return 'jewel:' + pob[6:]
    return next((k for k, v in SLOT_POB.items() if v == (pob,)), None)


def sockets(xml):
    """켜진 젬 [(PoB의 칸 이름 | None, 주는 곳의 글 | None, (젬의 칸들 …))]. 꺼진 스킬과 꺼진 젬은 뺀다"""
    out = []
    for m in re.finditer(r'<Skill\b[^>]*?(?:/>|>.*?</Skill>)', _block(xml, SKILLS), re.S):
        a = attrs(m[0].split('>', 1)[0])
        g = tuple(x for t in re.findall(r'<Gem\b[^>]*>', m[0]) for x in [attrs(t)] if x.get('enabled') != 'false')
        if g and a.get('enabled') != 'false':
            out.append((a.get('slot'), a.get('source'), g))
    return out


def picked(xml):
    """{고르는 노드: 고른 것의 번호}. 퀘스트 보상이 이렇게 적힌다"""
    return {int(a['nodeId']): int(a['effectId']) for t in re.findall(r'<VariantOverride\b[^>]*>', _block(xml, SPEC)) for a in [attrs(t)]}
