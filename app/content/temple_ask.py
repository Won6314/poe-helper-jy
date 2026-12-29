"""Temple Solver(app/content/temple_solver/, MPL-2.0)를 불러 콘솔 화면의 배치를 받는다."""
import glob
import json
import os
import shutil
import subprocess

from PIL import Image

from app.base import ToolError

HOME = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'temple_solver')


def ask(path, state, hand=None):
    """계산기의 답(run.mjs의 out). state: 계산기의 설정, hand: 읽은 카드 대신 쓸 것."""
    node = shutil.which('node')
    if not node:
        raise ToolError('not_set', 'node가 없어 사원 계산기를 못 돌린다', 'poe doc 구축의 프로그램 표를 보고 깐다: sudo apt install -y nodejs')
    images, pixels = [], []
    for name, file in [('screen', path)] + [(os.path.basename(f), f) for f in sorted(glob.glob(os.path.join(HOME, 'assets', '*.webp')))]:
        im = Image.open(file).convert('RGBA')
        images.append({'name': name, 'w': im.width, 'h': im.height})
        pixels.append(im.tobytes())
    head = json.dumps({'images': images, 'state': state, 'hand': hand}).encode() + b'\n'
    done = subprocess.run([node, os.path.join(HOME, 'run.mjs')], input=head + b''.join(pixels), capture_output=True, timeout=120)
    if done.returncode:
        raise ToolError('outside', '사원 계산기가 멈췄다: ' + done.stderr.decode()[-400:])
    return json.loads(done.stdout)
