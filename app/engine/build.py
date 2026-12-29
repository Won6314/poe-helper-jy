"""PoB 원본(<엔진 폴더>/repo)을 LuaJIT이 읽는 사본(<엔진 폴더>/run)으로 만든다. setup.sh가 한 번 부른다: python3 -m app.engine.build
1. PoB 전용 문법(+=, ?., continue, |x| ->)을 표준 문법으로 바꾼다.
2. 피해 전환의 순서 버그를 고친다: 스킬의 전환과 전역 전환(화염의 화신)이 겹치면 pairs()의 순서에 따라 값이 실행마다 달라졌다. PoB 원본이 고친 판이면 건너뛴다."""
import glob
import os
import re
import shutil

from app.engine import call, place

ASSIGN = re.compile(r'''((?:^|\bthen |\belse |\bdo )\s*)([A-Za-z_][\w.]*(?:\[[^\]\n]*\])?(?:\.\w+)*) (\+|-|\*|/|\.\.)= (.*?)(\r?$| elseif\b| else\b| end\b)''', re.M)
SAFE = re.compile(r'((?:[A-Za-z_]\w*|\([^()\n]* or _E\))(?:\.\w+|\[[^\[\]\n]*\]|:\w+\([^()\n]*\))*)\?\.(\[)?')
CONTINUE = re.compile(r'(^\s*|then )continue\b(?! *=)')
OLD = '''		for fromType, data in pairs(tempConversions) do
			if fromType == damageType then
				activeSkill.conversionTable[damageType].mult = data.mult
			else
				activeSkill.conversionTable[damageType][fromType] = data.base
			end
			for toType, amount in pairs(data.conv) do'''
NEW = '''		-- [local fix] set mult/base for every entry first, then add conversions, so pairs() order cannot overwrite added amounts
		for fromType, data in pairs(tempConversions) do
			if fromType == damageType then
				activeSkill.conversionTable[damageType].mult = data.mult
			else
				activeSkill.conversionTable[damageType][fromType] = data.base
			end
		end
		for fromType, data in pairs(tempConversions) do
			for toType, amount in pairs(data.conv) do'''


def _depth(line):
    return len(line) - len(line.lstrip('\t'))


def convert(q: str, start: int) -> tuple[str, int]:
    """파일 하나의 글 → (바꾼 글, 쓴 라벨의 끝 번호)"""
    if q[:1] == '#':
        q = '--' + q      # 첫 줄 '#@'는 dofile이 못 읽는다
    q = ASSIGN.sub(lambda m: f'{m[1]}{m[2]} = {m[2]} {m[3]} ({m[4].rstrip()}){m[5]}', q)
    q = q.replace(')?.:', '):')      # (expr)?.:method()
    for _ in range(6):
        q, n = SAFE.subn(lambda m: f'({m[1]} or _E)' + ('[' if m[2] else '.'), q)
        if not n:
            break
    q = re.sub(r'\|([\w, ]+)\| -> ([^{}\n]+?)( \})', r'function(\1) return \2 end\3', q)
    lines, i = q.split('\n'), 0
    while i < len(lines):
        x = lines[i]
        if CONTINUE.search(x) and 'goto' not in x and '::' not in x and '--' not in x.split('continue')[0]:
            top = i - 1
            while top >= 0 and not (lines[top].strip() and _depth(lines[top]) < _depth(x) and re.match(r'\s*(for|while)\b', lines[top])):
                top -= 1
            end = i + 1
            while not (_depth(lines[end]) == _depth(lines[top]) and re.match(r'\s*end\b', lines[end])):
                end += 1
            start += 1
            lines[i] = re.sub(r'\bcontinue\b', f'goto _cont{start}', x, count=1)
            lines.insert(end, '\t' * (_depth(lines[top]) + 1) + f'::_cont{start}::')
        i += 1
    return '\n'.join(lines), start


def main():
    repo, run = place.DIR + '/repo', place.DIR + '/run'
    shutil.rmtree(run, ignore_errors=True)
    os.makedirs(run + '/runtime')
    shutil.copytree(repo + '/src', run + '/src')
    shutil.copytree(repo + '/runtime/lua', run + '/runtime/lua')
    labels, left = 0, []
    for p in sorted(glob.glob(run + '/src/**/*.lua', recursive=True)):
        if '/Data/' in p or '/TreeData/' in p:
            continue
        with open(p, encoding='latin-1', newline='') as f:
            was = f.read()
        now, labels = convert(was, labels)
        if p.endswith('/Modules/CalcOffence.lua') and 'set every remaining share first, then add every conversion' not in now:
            if now.count(OLD) != 1:
                raise SystemExit('피해 전환의 순서를 고칠 자리를 못 찾았다. PoB의 CalcOffence.lua가 바뀌었다')
            now = now.replace(OLD, NEW)
        if now != was:
            with open(p, 'w', encoding='latin-1', newline='') as f:
                f.write(now)
        left += [f'{p[len(run) + 1:]}: {x.strip()[:120]}' for x in now.split('\n') if re.search(r'\w\?\.|\)\?\.|\]\?\.', x) and '"' not in x]
    call.retire()      # 지운 앞의 사본을 물고 있는 PoB가 답하지 않게
    print(f'PoB {place.commit()[:9]}: 바꾼 continue {labels}개, 못 바꾼 줄 {left[:10] or "없음"}')


if __name__ == '__main__':
    main()
