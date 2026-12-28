"""指示書93【実験】PC の Nemotron 9B に、質問の方式で r3 の練習用 50 組を解かせる道の確かめ。テスト 657〜659。
r3 の練習用（架空の文）と偽の llama-server だけを使う。モデルは動かさない。KAORU×PA の入力は読まない。

657 偽の llama-server で最後まで：サーバーの確かめ（質問の答えの形 10 個）→ 50 組を流す → 採点。送る中身は 1〜3 回目と同じ生成の設定
    （考える機能を切る・温度 0・top-k 1・seed 0・cache_prompt false）・上限 1,000・質問ごとの JSON スキーマ・質問 v0.2。
    上限で止まれば形の失敗。記録（送った文・答え・2 つのラベル・条件の印・token・時間・版・モデルの sha256）・1 回だけ・
    採点に文を出さない
658 途中で止まっても（Ctrl+C）、そこまでの記録を残す。もう一度は流さない。採点は「決めない」
659 §3 の線（流す前に固定・境の値）・120b の 1 回目の数・README の 4 回目の節（貼る順・stash に触らない・入力と鍵は要らない）
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

import t91_fake as FK  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402

V02_SHA = "9d48f1408aa80382cdf6f7d6f38ce781bf619d095d34fa10fb673dee3b2e46ed"
MODEL_SHA = "c6c8c69a363798f2bd0d40dcd68d6ea407d6abfa456f00b02d7e1cee11eed9ec"


class FakeLlama(BaseHTTPRequestHandler):
    """偽の llama-server（OpenAI の形・usage は返さず timings だけ）。答えは tests/t91_fake.py の answer。"""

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
                               "build_info": "fake", "model_path": "/models/nemotron-9b-ja-Q4_K_M.gguf"})
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][0]["content"]
        s = QS.sections()
        heads = (s["NEED"], s["PAIR"], QS.sections(QS.SHA256_V03)["PAIR R"])      # PAIR R は指示書95 追補1 の聞き直しの質問
        if not any(prompt.startswith(h.split("@@")[0]) for h in heads):
            return self._send({"choices": [{"message": {"content": '{"items": ["架空"]}'}, "finish_reason": "stop"}],
                               "timings": {"prompt_n": 10, "predicted_n": 5, "prompt_per_second": 900.0, "predicted_per_second": 40.0}})
        i = len(self.server.bodies)
        self.server.bodies.append(body)
        _, text, finish = FK.answer(prompt, self.server.inject.get(i))
        self._send({"choices": [{"message": {"content": text}, "finish_reason": finish}],
                    "timings": {"prompt_n": len(prompt) // 2, "prompt_ms": 5.0, "predicted_n": len(text) // 2, "predicted_ms": 20.0,
                                "predicted_per_second": 40.0}})


def _serve(inject=None):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlama)
    srv.daemon_threads, srv.bodies, srv.inject = True, [], dict(inject or {})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _mods(tmp_path, monkeypatch):
    import run_t93
    import score_t93
    for mod in (run_t93, score_t93):
        monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
    for k in ("POX_T88_N_GPU_LAYERS", "POX_T88_PORT", "POX_T88_VERSION"):
        monkeypatch.delenv(k, raising=False)
    return run_t93, score_t93


def _texts():
    return [t for p in R3.load() for t in (p["need"], p["offer"]) if len(t) >= 8]


def test_t657_fake_llama_end_to_end(tmp_path, monkeypatch, capsys):
    run_t93, score_t93 = _mods(tmp_path, monkeypatch)
    import check_server
    srv = _serve({3: "length"})
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        monkeypatch.setenv("POX_T88_PORT", str(srv.server_port))
        check_server.main(["--t93"])
        monkeypatch.delenv("POX_T88_PORT")
        shown = capsys.readouterr().out
        assert f"質問の答えの形 {len(QS.SCHEMAS)}/{len(QS.SCHEMAS)} を受け付けた" in shown
        assert run_t93.main(["--url", url]) == 0
        with pytest.raises(SystemExit):                                           # 1 回だけ
            run_t93.main(["--url", url])
        assert score_t93.main([]) == 0
    finally:
        srv.shutdown()
    out = tmp_path / "t93" / "run"
    assert {"record.json", "calls.jsonl", "needs.jsonl", "pairs.jsonl", "results.json", "config.toml", "questions_config.toml"} <= set(os.listdir(out))
    assert open(out / "questions_config.toml", "rb").read() == open(os.path.join(ROOT, "config", "explain_v11.toml"), "rb").read()
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["version"] == "t93" and rec["questions_version"] == "explain-v11" and rec["version_key"].startswith("t93:")
    assert rec["questions_prompt_sha256"] == V02_SHA and rec["questions"]["rules"] == QS.RULES_VERSION and rec["questions"]["max_tokens"] == 1000
    assert rec["versions"]["model"]["sha256"] == MODEL_SHA and rec["pairs_sha256"] == R3.SHA256 and rec["pairs"] == 50
    assert rec["decoding"] == {"temperature": 0.0, "top_k": 1, "top_p": 1.0, "min_p": 0.0, "seed": 0, "repeat_penalty": 1.0,
                               "enable_thinking": False, "max_tokens_questions": 1000, "cache_prompt": False}
    # 送った中身：1〜3 回目と同じ生成の設定・上限 1,000・質問ごとの JSON スキーマ・考える深さは送らない
    calls = [json.loads(x) for x in open(out / "calls.jsonl", encoding="utf-8")]
    assert len(srv.bodies) == len(calls) == rec["calls"] and 50 <= len(calls) <= 59
    for b, c in zip(srv.bodies, calls):
        assert b["chat_template_kwargs"] == {"enable_thinking": False} and b["cache_prompt"] is False
        assert (b["temperature"], b["top_k"], b["top_p"], b["min_p"], b["seed"], b["repeat_penalty"], b["max_tokens"]) == (0.0, 1, 1.0, 0.0, 0, 1.0, 1000)
        assert "reasoning_effort" not in b and "stream" not in b
        js = b["response_format"]["json_schema"]
        assert b["response_format"]["type"] == "json_schema" and js["name"] == c["schema"] and js["schema"] == QS.SCHEMAS[c["schema"]]
        assert b["messages"][0]["content"] == c["prompt"]
    s2 = QS.sections(V02_SHA)
    assert any(s2["EX 求め"] in b["messages"][0]["content"] for b in srv.bodies)            # 質問 v0.2（求めの例）
    assert any(s2["A1"] in b["messages"][0]["content"] for b in srv.bodies)
    assert all(c["usage"]["completion_tokens"] is not None for c in calls)                  # usage が無ければ timings で埋める
    res = json.load(open(out / "results.json", encoding="utf-8"))
    assert res["counts"]["form_fail_by"]["length"] == 1 and calls[3]["finish_reason"] == "length"      # 上限で止まれば形の失敗
    assert len(res["pairs"]) == 50 and all({"label", "label_model", "condition_flag", "condition_flag_model"} <= set(p) for p in res["pairs"])
    # 採点：数・id・札の名前だけ（文を出さない）
    sc = json.load(open(tmp_path / "t93" / "score_t93.json", encoding="utf-8"))
    assert sc["result"] in ("届いた", "惜しい", "大きく届かない") and sc["brief"]["scored"] == 47
    assert sc["brief"]["overclaim_of"] == 17 and sc["brief"]["find_of"] == 30 and sc["brief"]["form_fail"] == 1
    assert sc["ref_120b"]["overclaim"] == {"n": 4, "of": 17} and sc["questions_prompt_sha256"] == V02_SHA and sc["model_sha256"] == MODEL_SHA
    assert sc["time"]["pair_call_seconds"]["n"] > 0 and sc["time"]["kaoru_pa_90"]["calls"] == 90
    assert set(sc["misses"]) == {"overclaim", "missed", "other"} and not {x["id"] for v in sc["misses"].values() for x in v} & {"T006", "T012", "T045"}
    shown = capsys.readouterr().out
    body = json.dumps(sc, ensure_ascii=False)
    for t in _texts():
        assert t not in body and t not in shown
    assert "結果：" in shown and "| 言い過ぎ |" in shown


def test_t658_interrupted_run_keeps_records(tmp_path, monkeypatch):
    run_t93, score_t93 = _mods(tmp_path, monkeypatch)
    import t88_endpoint
    real = t88_endpoint.NemotronQuestionsEndpoint.complete
    n = {"i": 0}

    def complete(self, *a, **k):
        n["i"] += 1
        if n["i"] > 7:
            raise KeyboardInterrupt
        return real(self, *a, **k)
    monkeypatch.setattr(t88_endpoint.NemotronQuestionsEndpoint, "complete", complete)
    srv = _serve()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        with pytest.raises(KeyboardInterrupt):
            run_t93.main(["--url", url])
        with pytest.raises(SystemExit):                                           # 記録があれば流さない（やり直さない）
            run_t93.main(["--url", url])
    finally:
        srv.shutdown()
    out = tmp_path / "t93" / "run"
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "stopped" and rec["error"] == "KeyboardInterrupt" and rec["calls"] == 7
    assert len(open(out / "calls.jsonl", encoding="utf-8").read().splitlines()) == 7 and not (out / "results.json").exists()
    assert (out / "pairs.jsonl").exists() and len(srv.bodies) == 7
    sc = score_t93.score(str(out))
    assert sc["result"] == "決めない" and sc["checks"] == {} and sc["brief"]["pairs_done"] < 50


def _b(over, find, ff=0, calls=59, dem=0, yes=40, done=True):
    return {"done": done, "state": "done", "pairs_done": 50, "scored": 47, "form_fail": ff, "calls": calls,
            "form_fail_share": round(ff / calls, 4), "yes_demoted": dem, "yes": yes, "yes_demoted_share": (dem / yes) if yes else 0.0,
            "overclaim": over, "overclaim_of": 17, "find": find, "find_of": 30}


def test_t659_lines_and_readme():
    import score_t93 as S
    V = (lambda b: S.verdict(b)[0])
    # 届いた：すべての境の値ちょうど
    assert V(_b(2, 15, ff=5, calls=50, dem=8, yes=40)) == "届いた"
    assert V(_b(0, 30, dem=0, yes=0)) == "届いた"                                # 「はい」が無ければ 0 割
    # 惜しい：届いたではないが、形の失敗 1 割以下・言い過ぎ 5 まで・見つける力 12 から
    assert V(_b(3, 15)) == "惜しい" and V(_b(2, 14)) == "惜しい" and V(_b(5, 12)) == "惜しい"
    assert V(_b(2, 15, dem=9, yes=40)) == "惜しい"                               # 落ちた「はい」2 割を超えても、惜しいの線は見ない
    # 大きく届かない
    assert V(_b(6, 20)) == "大きく届かない" and V(_b(2, 11)) == "大きく届かない" and V(_b(0, 30, ff=6, calls=50)) == "大きく届かない"
    assert V(_b(0, 30, done=False)) == "決めない"
    with pytest.raises(ValueError):
        S.verdict(dict(_b(2, 15), overclaim_of=19))
    assert S.ASIDE == ("T006", "T012", "T045") and S.LINES == {
        "届いた": {"form_fail_max": 0.1, "yes_demoted_max": 0.2, "overclaim_max": 2, "find_min": 15},
        "惜しい": {"form_fail_max": 0.1, "overclaim_max": 5, "find_min": 12}}
    assert {k: S.REF_120B[k] for k in ("overclaim", "find", "form_fail", "yes_demoted")} == {
        "overclaim": {"n": 4, "of": 17}, "find": {"n": 26, "of": 30}, "form_fail": {"n": 0, "of": 54}, "yes_demoted": {"n": 0, "of": 69}}
    # README の 4 回目：貼る順・stash に触らない・入力と鍵は要らない
    readme = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = readme.split("## 4 回目（指示書93）", 1)[1].split("\n## ", 1)[0]
    cmds = [x.strip() for x in sec.splitlines() if x.startswith("   ") and not x.strip().startswith("```") and x.strip()]
    assert cmds == ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline", "cd scripts\\experiments\\t88_nemotron_pc",
                    "py start_server.py", "py check_server.py --t93", "py run_t93.py", "py score_t93.py", "docker stop pox-t88"]
    assert "stash" in sec and not any("git stash" == c or c.startswith("git stash ") for c in cmds)
    assert "local/t88/input.json" in sec and "鍵" in sec and "要りません" in sec
    # run_t93 は KAORU×PA の入力を読まない・試験用を読まない
    src = open(os.path.join(EXP, "run_t93.py"), encoding="utf-8").read()
    assert "fetch_input" not in src and "r3_test" not in src and 'input.json"' not in src
