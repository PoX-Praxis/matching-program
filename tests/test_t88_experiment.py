"""指示書88【実験】PC で小さいモデルを試す道の、動くかだけの確かめ。テスト 613。架空の人だけ。モデルは動かさない（偽のサーバー）。

613 1 回の流れ（入力 → ラベル v0.3 → 確かめ → 選ぶ段 v0.3 → カード → 画面の HTML）が通る。送る中身は、考える機能を切り
    （enable_thinking=false）、段ごとの JSON スキーマで形を縛る。版の記録にスキーマの sha256 が残る。
    本番のコード（src/・app.py・scripts/explain_pipeline/）は、実験のフォルダを読まない
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

from explain_pipeline import synthetic as SY  # noqa: E402
from test_t80_explain_pipeline import fake_answer  # noqa: E402


class FakeServer(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send({"status": "ok"})
        if self.path == "/props":
            return self._send({"chat_template": "{{ messages }}", "default_generation_settings": {"n_ctx": 16384},
                               "build_info": "fake", "model_path": "/models/fake.gguf"})
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/tokenize":
            return self._send({"tokens": list(range(len(body["content"]) // 2))})
        self.server.bodies.append(body)
        _, text = fake_answer(body["messages"][0]["content"])
        self._send({"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "timings": {"prompt_n": 100, "prompt_ms": 10.0, "predicted_n": 50, "predicted_ms": 500.0, "predicted_per_second": 100.0}})


def test_t613_experiment_runs_and_is_isolated(tmp_path, monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
    srv.daemon_threads, srv.bodies = True, []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        import render_t88
        import run_t88
        import t88_common
        monkeypatch.setattr(run_t88, "LOCAL", str(tmp_path))
        monkeypatch.setattr(render_t88, "LOCAL", str(tmp_path))
        sp = SY.pairs()[0]
        json.dump({"order": ["s1", "s2"], "people": {"s1": {"input": sp["a"], "name": "架空A"}, "s2": {"input": sp["b"], "name": "架空B"}}},
                  open(tmp_path / "input.json", "w", encoding="utf-8"), ensure_ascii=False)
        monkeypatch.setattr(sys, "argv", ["run_t88.py", "--url", f"http://127.0.0.1:{srv.server_port}"])
        run_t88.main()
        rec = json.load(open(tmp_path / "out" / "record.json", encoding="utf-8"))
        cfg = t88_common.load_config({})
        sc = t88_common.schemas(cfg)
        assert len(srv.bodies) == 4 and len(rec["record"]["requests"]) == 4
        stages = []
        for b in srv.bodies:
            assert b["chat_template_kwargs"] == {"enable_thinking": False} and b["temperature"] == 0 and b["top_k"] == 1
            stage = b["response_format"]["json_schema"]["name"]
            assert b["response_format"]["json_schema"]["schema"] == sc[stage]["schema"]
            stages.append(stage)
        assert stages == ["label", "label", "select", "select"]
        assert rec["versions"]["grammar"] == {k: {"file": v["file"], "sha256": v["sha256"]} for k, v in sc.items()}
        assert rec["versions"]["prompts"]["select_sha256"] == "ea02fa7db399cebb032b890549d11d91d6ccb5ddce7f03539e655a3bc07abc15"
        assert rec["versions"]["model"]["sha256"] == "c6c8c69a363798f2bd0d40dcd68d6ea407d6abfa456f00b02d7e1cee11eed9ec"
        assert len(rec["versions"]["input_sha256"]) == 64 and "架空A" not in json.dumps(rec, ensure_ascii=False)   # 記録に名前・文を書かない
        render_t88.main()
        pages = sorted(os.listdir(tmp_path / "screens"))
        assert len(pages) == 5 and "index.html" in pages
    finally:
        srv.shutdown()
    # 本番のコードは、実験のフォルダを読まない
    for d in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts", "explain_pipeline")):
        for n in os.listdir(d):
            if n.endswith(".py"):
                assert "experiments" not in open(os.path.join(d, n), encoding="utf-8").read(), n
    assert "experiments" not in open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
