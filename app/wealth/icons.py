"""화폐마다의 게임 그림. 닌자 답에 적힌 주소에서 처음 쓸 때 받아 wealth/icons/에 둔다. 못 받은 것은 없는 채로 두고 다음에 다시 받는다."""
import concurrent.futures, functools, io, os, urllib.request

from PIL import Image

from app import base, ninja


def _file(url):
    return base.var('wealth', 'icons', url.rsplit('/', 1)[-1])


def _fetch(url) -> bool:
    path = _file(url)
    if os.path.exists(path):
        return True
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'poe2-helper/0.2'}), timeout=15) as r:
            data = r.read(1 << 20)
        with Image.open(io.BytesIO(data), formats=['WEBP', 'PNG']) as im:
            im.load()
        with open(path + '.new', 'wb') as f:
            f.write(data)
        os.replace(path + '.new', path)
        return True
    except (OSError, ValueError):
        return False


def fetch() -> tuple[int, int]:
    """-> (있는 그림, 모두)"""
    ninja.prices()                                      # 그림의 주소는 시세의 답에 있다. 처음 쓰는 컴퓨터에는 그 답이 아직 없다
    urls = sorted(set(ninja.images().values()))
    if not urls or not any(map(_fetch, urls[:2])):      # 처음 둘이 다 안 되면 나머지를 기다리지 않는다
        return 0, len(urls)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        return sum(pool.map(_fetch, urls)), len(urls)


@functools.cache
def groups() -> dict[str, tuple[str, ...]]:
    """그림 파일 -> 그 그림을 쓰는 품목들(등급이나 레벨만 다른 것)"""
    out = {}
    for i, url in ninja.images().items():
        out.setdefault(_file(url), []).append(i)
    return {f: tuple(ids) for f, ids in out.items() if os.path.exists(f)}


@functools.cache
def picture(path: str) -> Image.Image:
    with Image.open(path) as im:
        return im.convert('RGBA')
