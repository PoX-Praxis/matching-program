"""指示書88・89【実験】PC で小さいモデルを試す道の、動くかだけの確かめ。テスト 613・620。架空の人だけ。モデルは動かさない（偽のサーバー）。

613 1 回の流れ（入力 → ラベル v0.3 → 確かめ → 選ぶ段 v0.3 → カード → 画面の HTML）が通る。送る中身は、考える機能を切り
    （enable_thinking=false）、段ごとの JSON スキーマで形を縛る。版の記録にスキーマの sha256 が残る。
    本番のコード（src/・app.py・scripts/explain_pipeline/）は、実験のフォルダを読まない
620 版を選べる（既定 explain-v07）。explain-v08 の回は確かめ（g89-v1）・選ぶ段 v0.4 で、別のフォルダ（out_v08）に書き、
    1 回目のフォルダに触れない。架空の組（synS・synL。固定）も同じ回に流す。記録に、段ごとの時間・ラベルの分布・
    same_kind の組（文なし。文は same_kind_texts.json だけ）・C1〜C5 の数・採用された根拠の組。記録のあるフォルダには書かない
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
        for mod in (run_t88, render_t88, t88_common):
            monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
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


def _serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
    srv.daemon_threads, srv.bodies = True, []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_t620_version_v08_second_run(tmp_path, monkeypatch):
    import pytest
    import render_t88
    import run_t88
    import t88_common
    for mod in (run_t88, render_t88, t88_common):
        monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
    monkeypatch.delenv("POX_T88_VERSION", raising=False)
    cfg7, cfg8 = t88_common.load_config({}), t88_common.load_config({}, "explain-v08")
    assert cfg7["experiment"]["version"] == "explain-v07" and cfg7["pipeline"]["guards"] is None                 # 既定は explain-v07
    assert cfg7["prompts"]["select_sha256"].startswith("ea02fa7d") and cfg8["prompts"]["select_sha256"].startswith("f4b3c466")
    assert cfg8["pipeline"]["guards"] == "g89-v1" and cfg8["prompts"]["label_sha256"] == cfg7["prompts"]["label_sha256"]
    assert t88_common.out_dir(cfg7) == os.path.join(str(tmp_path), "out") and t88_common.out_dir(cfg8) == os.path.join(str(tmp_path), "out_v08")
    # 架空の組は事前に決めて固定（結果を見て替えない）
    assert cfg8["fictional"]["pairs"] == ["synS", "synL"] and cfg8["fictional"]["versions"] == ["explain-v08"]
    import hashlib
    assert hashlib.sha256(open(os.path.join(ROOT, cfg8["fictional"]["source"]), "rb").read()).hexdigest() == cfg8["fictional"]["source_sha256"]
    with pytest.raises(SystemExit):
        t88_common.pick_version(cfg7, {}, ["run_t88.py", "--version", "explain-v99"])     # 知らない版（v09 は指示書90 で足した）
    assert t88_common.pick_version(cfg7, {"POX_T88_VERSION": "explain-v08"}, ["run_t88.py"]) == "explain-v08"
    # 1 回目の出力（out/）を置いておき、触れないことを見る
    os.makedirs(tmp_path / "out")
    (tmp_path / "out" / "record.json").write_text("first", encoding="utf-8")
    sp = SY.pairs()[1]
    json.dump({"order": ["s1", "s2"], "people": {"s1": {"input": sp["a"], "name": "架空A"}, "s2": {"input": sp["b"], "name": "架空B"}}},
              open(tmp_path / "input.json", "w", encoding="utf-8"), ensure_ascii=False)
    srv = _serve()
    try:
        url = f"http://127.0.0.1:{srv.server_port}"
        monkeypatch.setattr(sys, "argv", ["run_t88.py", "--version", "explain-v08", "--url", url])
        run_t88.main()
        assert (tmp_path / "out" / "record.json").read_text(encoding="utf-8") == "first"
        assert len(srv.bodies) == 12                                                     # KAORU×PA の場所 ＋ 架空 2 組 × 4
        heads = {s: open(os.path.join(ROOT, "docs", "prompts", f), encoding="utf-8").read().split("@@")[0]
                 for s, f in (("v04", "explanation_select_v0.4.txt"),)}
        sel = [b["messages"][0]["content"] for b in srv.bodies if b["response_format"]["json_schema"]["name"] == "select"]
        assert len(sel) == 6 and all(t.startswith(heads["v04"]) for t in sel)
        for d in (tmp_path / "out_v08", tmp_path / "out_v08" / "fictional" / "synS", tmp_path / "out_v08" / "fictional" / "synL"):
            rec = json.load(open(d / "record.json", encoding="utf-8"))
            assert rec["version"] == "explain-v08" and rec["versions"]["pipeline"]["guards"] == "g89-v1"
            assert set(rec["stages"]) == {"label", "select", "machine"} and rec["stages"]["label"]["requests"] == 2
            assert sum(rec["labels"]["final"].values()) == rec["labels"]["answered"] and rec["labels"]["candidates"] >= rec["labels"]["answered"]
            assert set(rec["guards"]) >= {"c1", "c2", "c3_words", "c4_labels", "c4_elements", "c5", "dropped", "version"}
            assert set(rec["adopted"]) == {"A", "B"} and all("need_ref" in e for r in rec["adopted"]["A"] for e in r["elements"])
            texts = json.load(open(d / "same_kind_texts.json", encoding="utf-8"))
            assert len(texts) == len(rec["same_kind"])
            assert all(set(r) >= {"pair", "dir", "cell", "model", "label", "need", "other"} and "text" not in json.dumps(r["need"]) for r in rec["same_kind"])
            dumped = json.dumps(rec, ensure_ascii=False)
            assert "架空A" not in dumped and "架空P5" not in dumped and "架空P1" not in dumped      # 記録に名前・文を書かない
            for t in texts:
                assert t["need_text"] not in dumped
        assert json.load(open(tmp_path / "out_v08" / "fictional" / "synS" / "record.json", encoding="utf-8"))["pair"] == "synS"
        # 記録のあるフォルダには書かない（1 回で判断する）
        with pytest.raises(SystemExit):
            run_t88.main()
        assert len(srv.bodies) == 12
        render_t88.main()
        top = sorted(os.listdir(tmp_path / "out_v08" / "screens"))
        assert "index.html" in top and len([f for f in top if f.endswith(".html")]) == 5
        for pid in ("synS", "synL"):
            assert len(os.listdir(tmp_path / "out_v08" / "screens" / "fictional" / pid)) == 4
        assert not (tmp_path / "screens").exists()                                       # 1 回目の画面の置き場所に書かない
    finally:
        srv.shutdown()
