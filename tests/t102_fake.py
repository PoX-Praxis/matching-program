"""指示書102 の偽の PC の llama-server（テストと、run_t102.py の試しの通し方の確かめに使う）。モデルは動かさない。
- 鍵（Authorization: Bearer か X-Api-Key）が合わなければ 401。通行証（CF-Access-Client-Id・CF-Access-Client-Secret）を求める
  ときは、合わなければ 403（Cloudflare Access の代わり）。/health は鍵なしで返す（llama-server と同じ）
- GET /props：モデルのファイル・文脈の長さ・同時の数・エンジンの版（版の設定の値。変えて違うモデルの代わりにできる）
- POST /v1/chat/completions：質問の段は tests/t91_fake.py の答え、書く段は tests/test_t99.py の write_answer
- 崩し方：drop（その番号の呼び出しで答えずに接続を断つ）・slow（その番号で待つ秒）・redirect（すべての呼び出しを転送で返す）・
  down（/health を 503 にする）
- 届いたもの：posts（呼び出しの数）・bodies（送られた中身）・paths・headers の名前（値は持たない）"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import t91_fake as FK  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import write as WR  # noqa: E402

KEY = "k" * 40                                     # 架空の鍵（32 文字以上）
ACCESS = ("fake-access-id.access", "f" * 64)        # 架空の通行証
WRITE_HEAD = WR.template().split("@@")[0]


def props_of(cfg):
    m, e, g = cfg["model"], cfg["engine"], cfg["generation"]
    return {"model_path": "/models/" + m["file"], "default_generation_settings": {"n_ctx": int(g["ctx_size"])},
            "total_slots": int(g["parallel"]), "build_info": f"b{int(e['build'])}-{str(e['commit'])[:8]}",
            "chat_template": "{{ messages }}"}


class FakePc(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj, extra=None):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _gate(self):
        srv = self.server
        srv.paths.append(self.path)
        srv.header_names.append(sorted(self.headers.keys()))
        if srv.redirect:
            self._send(302, {}, {"Location": srv.redirect})
            return False
        if srv.access:
            if (self.headers.get("CF-Access-Client-Id"), self.headers.get("CF-Access-Client-Secret")) != srv.access:
                self._send(403, {"error": "access"})
                return False
        key = self.headers.get("X-Api-Key") or (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if key != srv.key:
            self._send(401, {"error": {"message": "Invalid API Key", "type": "authentication_error"}})
            return False
        return True

    def do_GET(self):
        srv = self.server
        if self.path == "/health":
            srv.paths.append(self.path)
            return self._send(503 if srv.down else 200, {"status": "loading" if srv.down else "ok"})
        if not self._gate():
            return None
        if self.path == "/props":
            return self._send(200, srv.props)
        return self._send(404, {})

    def do_POST(self):
        srv = self.server
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not self._gate():
            return None
        body = json.loads(raw or b"{}")
        if self.path == "/tokenize":
            return self._send(200, {"tokens": list(range(len(body.get("content") or "")))})
        if self.path != "/v1/chat/completions":
            return self._send(404, {})
        i = srv.posts
        srv.posts += 1
        if i in srv.drop:                                  # 答えずに接続を断つ（落ちた AI の代わり）
            self.close_connection = True
            return None
        if i in srv.slow:
            time.sleep(srv.slow[i])
        srv.bodies.append(body)
        prompt = body["messages"][0]["content"]
        if prompt.startswith(WRITE_HEAD):
            from test_t99 import write_answer
            text, finish = write_answer(prompt), "stop"
        else:
            _, text, finish = FK.answer(prompt)
        return self._send(200, {"choices": [{"message": {"content": text}, "finish_reason": finish}],
                                "timings": {"prompt_n": len(prompt) // 2, "prompt_ms": 5.0, "predicted_n": len(text) // 2,
                                            "predicted_ms": 20.0, "predicted_per_second": 40.0}})


def serve(cfg=None, key=KEY, access=ACCESS, drop=(), slow=None, redirect=None, props=None):
    """偽の PC の AI を 127.0.0.1 の空いた口で起こす。戻り値はサーバー（url・posts・bodies・paths・header_names・down・drop・slow）。"""
    cfg = cfg or RT.load(env={}, version="explain-v18")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakePc)
    srv.daemon_threads = True
    srv.key, srv.access, srv.drop, srv.slow, srv.redirect = key, access, set(drop), dict(slow or {}), redirect
    srv.props = props or props_of(cfg)
    srv.down, srv.posts, srv.bodies, srv.paths, srv.header_names = False, 0, [], [], []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.url = f"http://127.0.0.1:{srv.server_port}"
    return srv
