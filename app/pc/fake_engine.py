"""확인용 가짜 지도 엔진. isle_engine.py의 약속(켜는 법, 주소, 답의 모양)만 지키고 화면은 읽지 않는다. check.ps1이 게임 PC에서처럼 따로 켠다.

seed 666은 못 켜는 엔진이다. /got은 받은 것을 돌려주고, /lose는 지도를 놓친 척하고, /error는 state의 error를 바꾼다."""
import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
MARK = {"kind": "num", "x": 983.0, "y": 636.0, "n": 1, "text": None, "color": None, "points": [], "w": None, "h": None, "png": None}


class Engine(BaseHTTPRequestHandler):
    seed, port, view, tracking, got, error = 0, 0, "read", True, [], None

    def log_message(self, *_):
        pass

    def say(self, x, code=200):
        b = json.dumps(x, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def refused(self):
        if self.headers["Host"] == f"127.0.0.1:{Engine.port}":
            return False
        self.say({"error": "host"}, 403)
        return True

    def do_GET(self):
        if self.refused():
            return
        if self.path == "/state":
            self.say({"seed": Engine.seed, "at": time.time(), "tracking": Engine.tracking, "shift": [64.8, -100.2], "speed": [1.1, -0.4], "frames": 812, "added": 214,
                      "full": False, "left": "오른쪽 위", "known": 0.93, "view": Engine.view, "error": Engine.error})
        elif self.path == "/look":
            self.say({"version": 5, "marks": [MARK] if Engine.view in ("look", "plan") else []})
        elif self.path == "/ask":
            with open(os.path.join(SAMPLES, "IsleAsk.json"), encoding="utf-8") as f:
                self.say(json.load(f))
        elif self.path == "/got":
            self.say(Engine.got)
        else:
            self.say(None, 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.refused():
            return
        Engine.got.append([self.path, body])
        if self.path == "/view":
            Engine.view = body["view"]
        elif self.path == "/lose":
            Engine.tracking = False
        elif self.path == "/error":
            Engine.error = body["error"]
        self.say({})
        if self.path == "/quit":
            threading.Thread(target=self.server.shutdown).start()


def watch(parent: int) -> None:
    while True:
        try:
            os.kill(parent, 0)
        except OSError:
            os._exit(0)
        time.sleep(1)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--parent", type=int, required=True)
    p.add_argument("--port", type=int, default=47831)
    a = p.parse_args()
    if a.seed == 666:
        sys.exit("포트가 막혔습니다")
    Engine.seed, Engine.port = a.seed, a.port
    threading.Thread(target=watch, args=(a.parent,), daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", a.port), Engine).serve_forever()
