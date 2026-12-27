"""指示書91 追補2 §4：r3 のジョブの中身を最後まで通すための偽の vLLM（OpenAI 互換の口だけ。モデルは走らせない）。

  python tests/t91_fake_vllm.py --port 8000 [--inject length:3,json:7]

- GET /health・GET /version（0.33.0）・POST /v1/chat/completions・POST /tokenize
- 答えは tests/t91_fake.py の answer（同じプロンプトには同じ答え）。--inject は「崩れの種類:何回目（0 から）」
- 受け取った体の形（max_tokens・response_format があるか・温度など）を、標準出力に 1 行ずつ数だけ書く（文は書かない）
- vLLM のように、起動の行と throughput の行も書く（vllm_log の parse が拾えるか確かめるため）"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import t91_fake as FK  # noqa: E402

STATE = {"n": 0, "inject": {}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {})
        if self.path == "/version":
            return self._send(200, {"version": "0.33.0"})
        return self._send(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/tokenize":
            return self._send(200, {"count": len(body.get("prompt") or "")})
        if self.path != "/v1/chat/completions":
            return self._send(404, {})
        i = STATE["n"]
        STATE["n"] += 1
        prompt = body["messages"][0]["content"]
        kind = STATE["inject"].get(i)
        rf = body.get("response_format") or {}
        print(json.dumps({"fake_request": i, "max_tokens": body.get("max_tokens"), "schema": (rf.get("json_schema") or {}).get("name"),
                          "strict": (rf.get("json_schema") or {}).get("strict"), "temperature": body.get("temperature"),
                          "seed": body.get("seed"), "reasoning_effort": body.get("reasoning_effort"), "stream": body.get("stream"),
                          "inject": kind}), flush=True)
        if kind == "error":
            return self._send(500, {"error": "fake"})
        reasoning, text, finish = FK.answer(prompt, kind)
        print(f"INFO 00-00 00:00:00 [loggers.py:1] Engine 000: Avg prompt throughput: {len(prompt)}.0 tokens/s, "
              f"Avg generation throughput: {len(text)}.0 tokens/s, Running: 1 reqs, Waiting: 0 reqs, GPU KV cache usage: 0.1%", flush=True)
        return self._send(200, {"choices": [{"message": {"content": text, "reasoning_content": reasoning}, "finish_reason": finish}],
                                "usage": {"prompt_tokens": len(prompt), "completion_tokens": len(text) + len(reasoning)}})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--inject", default="")
    a = ap.parse_args(argv)
    for x in filter(None, a.inject.split(",")):
        k, n = x.split(":")
        STATE["inject"][int(n)] = k
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    print("INFO 00-00 00:00:00 [api_server.py:1] Application startup complete.", flush=True)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
