"""Окно наблюдателя: мир идёт в фоне, страница в браузере показывает карту и жителей.
Запуск: python -m ainw.server [--port 8765]"""
import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .sim import Sim

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript")}


def make_handler(sim):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in STATIC:
                name, ctype = STATIC[u.path]
                with open(os.path.join(WEB, name), "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif u.path == "/api/map":
                self._json(sim.world.to_json())
            elif u.path == "/api/state":
                self._json(sim.snapshot(int(q.get("since", ["0"])[0])))
            elif u.path == "/api/agent":
                d = sim.agent_detail(q.get("id", [""])[0])
                self._json(d if d else {"error": "нет такого жителя"}, 200 if d else 404)
            else:
                self._json({"error": "не найдено"}, 404)

        def do_POST(self):
            if urlparse(self.path).path != "/api/control":
                return self._json({"error": "не найдено"}, 404)
            n = int(self.headers.get("Content-Length", 0))
            cmd = json.loads(self.rfile.read(n) or b"{}")
            with sim.lock:
                if cmd.get("pause") is not None:
                    sim.paused = bool(cmd["pause"])
                if cmd.get("speed"):
                    sim.speed = max(0.25, min(20.0, float(cmd["speed"])))
            self._json({"paused": sim.paused, "speed": sim.speed})

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--data", default=os.path.join(ROOT, "data"))
    args = ap.parse_args()
    sim = Sim(args.data)
    stop = threading.Event()
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(sim))
    print(f"Мир идёт. Смотреть: http://localhost:{args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        with sim.lock:
            sim.save()
        print("Мир сохранён.", flush=True)


if __name__ == "__main__":
    main()
