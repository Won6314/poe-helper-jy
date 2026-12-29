"""바깥에서 받기. 요청 사이에 1초를 쉰다. gamedata에서 바깥에 닿는 곳은 여기뿐이고, 주소는 store.SOURCES에 있다."""
import csv, functools, html, http.client, io, re, time, urllib.error, urllib.parse, urllib.request

from app.base import ToolError

from . import store

_last = 0.0
got = [0, 0]        # 이 프로세스가 받은 [번, 바이트]


def get(url, binary=False):
    """-> (내용, 바뀐 날 | None)"""
    global _last
    time.sleep(max(0, _last + 1 - time.monotonic()))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'poe2-helper/0.2'}), timeout=120) as r:
            body = r.read()
            got[0] += 1
            got[1] += len(body)
            return body if binary else body.decode('utf-8'), r.headers.get('Last-Modified')
    except urllib.error.HTTPError as e:
        raise ToolError('not_found' if e.code == 404 else 'outside', f'{url}: 받지 못했다({e.code})') from None
    except (OSError, http.client.HTTPException) as e:
        raise ToolError('outside', f'{url}: 받지 못했다({e})') from None
    finally:
        _last = time.monotonic()


def address(name, lang='us'):
    """영어 이름 -> poe2db의 주소. 작은따옴표는 빠지고 빈칸은 _가 된다"""
    return store.address('poe2db', 말=lang, 쪽=urllib.parse.quote(name.replace(chr(39), '').replace(' ', '_')))


def page(name, lang='us'):
    return get(address(name, lang))[0].replace('\n', ' ')


def text(fragment):
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', fragment)).split())


@functools.lru_cache(None)
def game(table):
    """게임 파일의 표 하나 -> [{칸: 글}]. 한국어는 '<칸> (Korean)'에 있다"""
    return tuple(csv.DictReader(io.StringIO(get(store.address('게임 표', 표=table))[0])))
