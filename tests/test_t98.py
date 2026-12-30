"""指示書98【実験】9 回目：KAORU×PA の説明を、PC の Nemotron 9B で 1 回作る道（run_t98.py・render_t98.py）の確かめ。テスト 691〜699。
テストの中の架空の文（data/explanation_bench/synthetic_v1.json の組）と、偽の llama-server だけを使う。モデルは動かさない。
KAORU×PA の役は架空の組 synM（synS・synL と違う文）。r4 のファイルは使わない・求めない（8 回目の採点の記録は、テストの中で作った架空のもの）。

691 3 組がこの順に最後まで流れて記録が残る。送る文と設定は explain-v14 のまま（質問の段は 8 回目、選ぶ段は 1〜3 回目と同じ送り方）・--check は何も聞かない・1 回だけ
692 サーバーが落ちたら、その組の答えを残さずに止まる。--resume は終わった組を流し直さず、途中の組をはじめから流す（結果は止めずに流したのと同じ）
693 条件の行：N3 が はい・わからない・cond_clash で出る、いいえ で出ない。文は元の一文のまま。行のある目的だけ「すべてに」の 1 行を替える
694 条件の印で選ぶ段に渡さなかった組は、画面 1 の下の別の枠に出る（① なし・画面 3 には出さない）。無ければ枠ごと出さない
695 画面 3（と画面 1）で、今の画面で見せない文は出さない（行の 1 行目だけ）
696 fictional_for_claude.html に KAORU×PA の役の文・名前が無い。KAORU×PA のフォルダを開かない
697 PowerShell の出力に文が無い。画面に数値（点数・割合・件数）が無い
698 explain-v06〜v14・p81 の鍵、本番の画面の部品（src/explanation.py・templates/）は main と同じ。本番の流れは run_t98 を呼ばない
699 README の 9 回目（1 つの枠に 1 行・貼る順・止まったときの続け方）・config.toml [t98]
"""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

import t91_fake as FK  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from test_t93 import FakeLlama  # noqa: E402
from test_t94 import GPU  # noqa: E402
from test_t95 import EXTRA, KEYS_MAIN  # noqa: E402
from test_t96 import KEY_V12, KEY_V13, _spy, _strip  # noqa: E402
from test_t97 import KEY_V14  # noqa: E402

KAORU_ROLE = "synM"                       # KAORU×PA の役（架空）
NAMES = ("架空の一", "架空の二")
# main（e3bd6b0）の本番の画面の部品（src/explanation.py と templates/ の全ファイル）の指紋
COMPONENTS_MAIN = "0cfeaaf8ac84382721e73275b5484fa624f9b2ab956b99332b3f90092b824219"   # 指示書99 までの main（src/explanation.py ＋ templates/）
TEMPLATES_MAIN = "d904121cdc582d3719438f647c12b50be03660374006af7cf9a2e23053b4b6b5"   # templates/ だけ（指示書100 の前の main と同じ）


# ── 偽のサーバー（質問の段は test_t93 と同じ答え・選ぶ段は tests/t91_fake.py の答え） ─────────────
class Fake98(FakeLlama):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        i = self.server.posts
        self.server.posts += 1
        if i in self.server.drop:                                    # 答えずに接続を断つ（落ちた・返事をしないサーバーの代わり）
            self.close_connection = True
            return
        body = json.loads(raw)
        prompt = body["messages"][0]["content"]
        self.server.bodies.append(body)
        _, text, finish = FK.answer(prompt)                          # 質問の段は test_t93 の偽のサーバーと同じ答え・選ぶ段は test_t80 の答え
        self._send({"choices": [{"message": {"content": text}, "finish_reason": finish}],
                    "timings": {"prompt_n": len(prompt) // 2, "prompt_ms": 5.0, "predicted_n": len(text) // 2, "predicted_ms": 20.0,
                                "predicted_per_second": 40.0}})


def _serve(drop=()):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake98)
    srv.daemon_threads, srv.bodies, srv.inject, srv.posts, srv.drop = True, [], {}, 0, set(drop)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def _texts(min_len=6):
    """入力の文（3 組の全ての欄の値）。"""
    out = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and len(x) >= min_len:
            out.add(x)
    P = SY.all_pairs()
    for pid in ("synS", "synL", KAORU_ROLE):
        walk(P[pid]["a"])
        walk(P[pid]["b"])
    return out


def _role_texts():
    """KAORU×PA の役の文で、架空の 2 組（synS・synL）のどこにも無いもの（部品・一文の長さまで）。"""
    P = SY.all_pairs()
    fic = json.dumps([P["synS"], P["synL"]], ensure_ascii=False)
    out = set()
    for side in ("a", "b"):
        for v in json.dumps(P[KAORU_ROLE][side], ensure_ascii=False).split('"'):
            for s in re.split(r"[。、]", v):
                if len(s) >= 6 and s not in fic:
                    out.add(s)
    return out


def _setup(tmp_path, monkeypatch, url, done="届いた"):
    """手元の local/ を作る：前に取った入力（架空の synM）・8 回目の記録（偽のサーバーの props で作った同じ設定）・8 回目の採点の記録。"""
    import run_t96
    import run_t98
    from run_t88 import props
    from run_t95 import decoding
    import run_t97
    for m in (run_t98, run_t96):
        monkeypatch.setattr(m, "LOCAL", str(tmp_path))
    monkeypatch.setattr(run_t98, "gpu_sample", lambda *a, **k: dict(GPU))
    monkeypatch.setattr(run_t98, "mem_sample", lambda *a, **k: {"mem_usage": "1GiB / 7GiB"})
    monkeypatch.setattr(run_t98, "container_args", lambda *a, **k: ["-m", "/models/x", *EXTRA])
    m = SY.all_pairs()[KAORU_ROLE]
    os.makedirs(tmp_path / "t88", exist_ok=True)
    json.dump({"order": ["u2", "u1"], "people": {"u1": {"input": m["a"], "name": NAMES[0]}, "u2": {"input": m["b"], "name": NAMES[1]}}},
              open(tmp_path / "t88" / "input.json", "w", encoding="utf-8"), ensure_ascii=False)
    c97 = run_t97.load_t97({})
    mm, e = c97["model"], c97["engine"]
    os.makedirs(tmp_path / "t97" / "r4", exist_ok=True)
    json.dump({"versions": {"model": {k: mm[k] for k in ("official", "revision", "file", "sha256", "quant")},
                            "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": c97["server"],
                            "server_extra": c97["server_extra"], "generation": c97["generation"], "server_props": props(url)},
               "decoding": decoding(c97), "questions_prompt_sha256": c97["prompts"]["label_sha256"], "rules": "q95-v3", "version_key": "t97:x"},
              open(tmp_path / "t97" / "r4" / "record.json", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"rules_version": "q95-v3", "result": done}, open(tmp_path / "t97" / "score_r4.json", "w", encoding="utf-8"), ensure_ascii=False)
    return run_t98


def _run(tmp_path, monkeypatch, capsys=None):
    srv, url = _serve()
    try:
        run_t98 = _setup(tmp_path, monkeypatch, url)
        assert run_t98.main(["--url", url]) == 0
    finally:
        srv.shutdown()
    return run_t98, srv


def _render(tmp_path, monkeypatch):
    import render_t98 as R
    monkeypatch.setattr(R, "LOCAL", str(tmp_path))
    return R


def _pair(R, tmp_path, name):
    return R.load_pair(os.path.join(str(tmp_path), "t98", name))


def _want(spec):
    """explain-v14 の設定をそのまま使って偽の推論先で流したときの、送る文・上限・形の名前（runner をじかに呼ぶ）。"""
    cfg = RT.load(env={}, version="explain-v14")
    ep = FK.FakeQ(keep_prompts=True)
    RN.run_pair(spec, ep, direction_parallel=False, max_tokens=6144, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                select_sha=cfg["prompts"]["select_sha256"], bound_for_no_purpose=RT.bound_for_no_purpose(cfg),
                strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg), questions=RT.questions(cfg), question_max_tokens=1000)
    return [(p, c["max_tokens"], c["schema"] or "select") for p, c in zip(ep.prompts, ep.calls)]


# ── 691 ─────────────────────────────────────────────────────────────────────────
def test_t691_three_pairs_and_same_as_v14(tmp_path, monkeypatch, capsys):
    srv, url = _serve()
    try:
        run_t98 = _setup(tmp_path, monkeypatch, url)
        assert run_t98.main(["--check", "--url", url]) == 0 and srv.posts == 0            # --check は AI に何も聞かない
        assert not (tmp_path / "t98" / "record.json").exists()
        assert run_t98.main(["--url", url]) == 0
        n = srv.posts
        for extra in ([], ["--resume"]):                                              # 1 回だけ（流し終えたら、やり直さない）
            with pytest.raises(SystemExit):
                run_t98.main(["--url", url, *extra])
        assert srv.posts == n
    finally:
        srv.shutdown()
    root = tmp_path / "t98"
    rec = json.load(open(root / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["done"] == ["synS", "synL", "kaoru_pa"] and rec["version_key"].startswith("t98:")
    assert rec["rules"] == "q95-v3" and rec["questions_version"] == "explain-v14" and all(rec["same_as_t97"].values())
    assert rec["pipeline"] == {"cells": ["A"], "questions": "q95-v3", "strip_label_words": True, "bound_for_no_purpose": False, "guards": "g89-v1"}
    assert rec["select"]["file"] == "schemas/select_v0.3.schema.json" and rec["select"]["max_tokens"] == 6144
    cfg = run_t98.load_t98({})
    specs = run_t98.specs(cfg, run_t98.read_input()[0], run_t98.fictional_source(cfg)[0])     # 流した組（runner に渡す形）
    assert [s["id"] for s in specs] == ["synS", "synL", "kaoru_pa"]
    sent, k = srv.bodies, 0
    import run_t97
    from t88_endpoint import NemotronEndpoint, NemotronQuestionsEndpoint
    from t88_common import schemas
    c97 = run_t97.load_t97({})
    q97 = NemotronQuestionsEndpoint("http://127.0.0.1:1", c97)                      # 8 回目の質問の段の送り方
    old = object.__new__(NemotronEndpoint)                                            # 1〜3 回目の選ぶ段の送り方
    old.cfg, old.model, old.calls = cfg, cfg["model"]["name"], []
    old.schemas = {"select": schemas({**cfg, "prompts": {"label_sha256": RT.load(env={}, version="explain-v07")["prompts"]["label_sha256"]}})["select"]}
    old.heads = {"select": PR.template(PR.select_file(cfg["prompts"]["select_sha256"]), cfg["prompts"]["select_sha256"]).split("@@")[0]}
    for name, spec in zip(("synS", "synL", "kaoru_pa"), specs):
        want = _want(spec)
        got = sent[k:k + len(want)]
        k += len(want)
        assert [(b["messages"][0]["content"], b["max_tokens"], b["response_format"]["json_schema"]["name"]) for b in got] == want
        for b, (prompt, mt, sch) in zip(got, want):
            if sch == "select":
                assert b == old.body(prompt, mt)
            else:
                assert b == q97.body(prompt, mt, schema={"name": sch, "schema": QS.SCHEMAS[sch]} if sch in QS.SCHEMAS else
                                     {"name": sch, "schema": b["response_format"]["json_schema"]["schema"]})
        r = json.load(open(root / name / "record.json", encoding="utf-8"))
        assert r["state"] == "done" and r["calls"] == len(want) <= r["max_calls"]
        assert sorted(os.listdir(root / name)) == ["behind.json", "cards.json", "outputs.json", "record.json"]
        doc = json.load(open(root / name / "cards.json", encoding="utf-8"))
        assert set(doc["cards"]) == {"A", "B"} and doc["cards"]["A"]["generation"]["decoding"]["max_tokens_select"] == 6144
    assert k == len(sent)
    assert json.load(open(root / "synS" / "record.json", encoding="utf-8"))["max_calls"] == 17
    assert json.load(open(root / "synL" / "record.json", encoding="utf-8"))["max_calls"] == 98
    assert {b["max_tokens"] for b in sent} == {1000, 6144}
    assert all(b["cache_prompt"] is False and b["chat_template_kwargs"] == {"enable_thinking": False} and b["temperature"] == 0
               and b["top_k"] == 1 and b["seed"] == 0 for b in sent)
    calls = [json.loads(x) for x in open(root / "run_calls.jsonl", encoding="utf-8")]
    assert len(calls) == len(sent) and [c["pair"] for c in calls] == ["synS"] * 17 + ["synL"] * (len(calls) - 17 - r["calls"]) + ["kaoru_pa"] * r["calls"]
    assert sum(c["mem"] is not None for c in calls) == len(range(0, len(calls), 10))


def test_t691_check_stops(tmp_path, monkeypatch, capsys):
    """流す前に止める確かめ（入力・架空の組の sha256・8 回目と同じ設定・8 回目の採点）。どれも AI には何も聞かない。"""
    srv, url = _serve()
    try:
        run_t98 = _setup(tmp_path, monkeypatch, url)
        opened = _spy(monkeypatch)
        cases = []
        inp = tmp_path / "t88" / "input.json"
        raw = open(inp, "rb").read()
        d = json.loads(raw)
        d["people"]["u1"]["input"] = {}
        cases.append(("入力", lambda: open(inp, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False)), lambda: open(inp, "wb").write(raw)))
        cases.append(("入力", lambda: os.remove(inp), lambda: open(inp, "wb").write(raw)))
        sc = tmp_path / "t97" / "score_r4.json"
        cases.append(("8 回目の採点", lambda: json.dump({"rules_version": "q95-v3", "result": "届かなかった"}, open(sc, "w", encoding="utf-8")),
                      lambda: json.dump({"rules_version": "q95-v3", "result": "届いた"}, open(sc, "w", encoding="utf-8"))))
        r97 = tmp_path / "t97" / "r4" / "record.json"
        raw97 = open(r97, "rb").read()
        d97 = json.loads(raw97)
        d97["decoding"] = {**d97["decoding"], "top_k": 40}
        cases.append(("送る設定", lambda: open(r97, "w", encoding="utf-8").write(json.dumps(d97, ensure_ascii=False)), lambda: open(r97, "wb").write(raw97)))
        d97b = json.loads(raw97)
        d97b["rules"] = "q95-v2"
        cases.append(("規則の版", lambda: open(r97, "w", encoding="utf-8").write(json.dumps(d97b, ensure_ascii=False)), lambda: open(r97, "wb").write(raw97)))
        cases.append(("8 回目の記録", lambda: os.remove(r97), lambda: open(r97, "wb").write(raw97)))
        for row, broke, fix in cases:
            broke()
            for extra in (["--check"], []):
                capsys.readouterr()
                with pytest.raises(SystemExit):
                    run_t98.main(["--url", url, *extra])
                assert f"合わない  {row}：" in capsys.readouterr().out
            fix()
        real = run_t98.load_t98
        monkeypatch.setattr(run_t98, "load_t98", lambda env: {**real(env), "t98": {**real(env)["t98"], "source_sha256": "0" * 64}})
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t98.main(["--check", "--url", url])
        assert "合わない  架空の組のもとのファイル：" in capsys.readouterr().out
        monkeypatch.setattr(run_t98, "load_t98", real)
        assert srv.posts == 0 and not (tmp_path / "t98" / "record.json").exists()
        assert run_t98.main(["--check", "--url", url]) == 0
    finally:
        srv.shutdown()
    assert not [p for p in opened if isinstance(p, str) and p.endswith("r4_test.json")]       # r4 のファイルは開かない
    assert [p for p in opened if isinstance(p, str) and p.endswith("score_r4.json")]          # 8 回目の採点の記録だけを読む


# ── 692 ─────────────────────────────────────────────────────────────────────────
def _files(folder):
    return {n: open(os.path.join(folder, n), "rb").read() for n in sorted(os.listdir(folder))}


def test_t692_server_down_and_resume(tmp_path, monkeypatch, capsys):
    run_t98, srv = _run(tmp_path / "a", monkeypatch)
    want = {n: json.load(open(tmp_path / "a" / "t98" / n / "outputs.json", encoding="utf-8")) for n in ("synS", "synL", "kaoru_pa")}
    nS = 17
    first, second = nS + 5, nS + 6 + 5                                              # synL の 6 回目で断つ → 続きの synL の 6 回目でまた断つ
    srv, url = _serve(drop={first, second})
    b = tmp_path / "b"
    try:
        run_t98 = _setup(b, monkeypatch, url)
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t98.main(["--url", url])
        out = capsys.readouterr().out
        root = b / "t98"
        rec = json.load(open(root / "record.json", encoding="utf-8"))
        assert rec["state"] == "error" and rec["error"] == "server" and rec["done"] == ["synS"]
        assert rec["segments"][-1]["server_error"]["pair"] == "synL"
        assert not (root / "synL").exists() and not (root / "synL.tmp").exists() and not (root / "kaoru_pa").exists()   # 途中の組の答えは残さない
        assert run_t98.SERVER_DOWN in out and run_t98.TWICE in out and "--resume" in out
        synS = _files(root / "synS")
        with pytest.raises(SystemExit):                                              # --resume でなければ流さない（前の記録は消さない）
            run_t98.main(["--url", url])
        assert srv.posts == first + 1
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t98.main(["--url", url, "--resume"])
        out = capsys.readouterr().out
        rec = json.load(open(root / "record.json", encoding="utf-8"))
        assert rec["server_error_twice"] == "synL" and "2 回続けて止まりました" in out and rec["resumes"] == 1
        assert run_t98.main(["--url", url, "--resume"]) == 0
        posts = srv.posts
        with pytest.raises(SystemExit):                                              # 流し終えたら、続きもしない
            run_t98.main(["--url", url, "--resume"])
        assert srv.posts == posts
    finally:
        srv.shutdown()
    assert _files(root / "synS") == synS                                             # 終わった組は流し直さない（書き換えない）
    pS = {x["messages"][0]["content"] for x in srv.bodies[:nS]}
    assert not pS & {x["messages"][0]["content"] for x in srv.bodies[nS:]}           # synS の文は、止まった後に一度も送っていない
    for n in ("synS", "synL", "kaoru_pa"):
        got = json.load(open(root / n / "outputs.json", encoding="utf-8"))
        assert _strip(got) == _strip(want[n])                                        # 止めずに流したのと同じ
    rec = json.load(open(root / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["resumes"] == 2 and [s["kind"] for s in rec["segments"]] == ["start", "resume", "resume"]
    calls = [json.loads(x) for x in open(root / "run_calls.jsonl", encoding="utf-8")]
    assert [c["n"] for c in calls] == list(range(1, len(calls) + 1)) and sum(1 for c in calls if c["error"]) == 2
    assert [c["pair"] for c in calls if c["error"]] == ["synL", "synL"]


# ── 693〜695 ──────────────────────────────────────────────────────────────────────
def _screens(R, data):
    css = ""
    return {f: (b or "") for f, _t, b in R.screens(data, css, "")}


def _shown(R, data):
    """画面 1（A が見る）の根拠に出た組と、その目的の状態（記号のままの HTML の data-state）。"""
    import explanation as X
    me = "A"
    nm = (data["names"]["A"] or "A", data["names"]["B"] or "B")
    checked, _ = X.check(data["cards"][me], names=nm)
    sym = X.render_symbolic(data["cards"][me], names=nm)
    out = []
    for p in (checked.get("purposes") or []) + (checked.get("reverse_purposes") or []):
        if p.get("status") in X.SHOWN_STATUSES:
            st = re.search(rf'data-ref="{re.escape(p["ref"])}"[^>]*data-state="([^"]+)"', sym)
            for e in p.get("elements") or []:
                for q in R.matches(R.entries(data["behind"]), me, e):
                    out.append((q, p["ref"], st.group(1) if st else None))
    return out


def _set(data, cand, dirn, **kw):
    for d in data["behind"]["dirs"]:
        for p in d["pairs"]:
            if p["cand"] == cand and d["dir"] == dirn:
                p.update(kw)


def _quiet(data):
    """どの組にも条件の行・別の枠が出ないようにする（N3 いいえ・cond_clash なし・条件の印 なし）。"""
    d = copy.deepcopy(data)
    for x in d["behind"]["dirs"]:
        for p in x["pairs"]:
            p.update(n3=QS.NO, cond_clash=False, condition_flag="なし")
    return d


def _ready(tmp_path, monkeypatch):
    _run(tmp_path, monkeypatch)
    R = _render(tmp_path, monkeypatch)
    for name in ("synL", "kaoru_pa", "synS"):                                        # 「すべてに」の目的に根拠の組がある組
        data = _pair(R, tmp_path, name)
        hit = [x for x in _shown(R, data) if x[2] == "all"]
        if hit:
            return R, data, hit[0]
    raise AssertionError("「すべてに」の目的に根拠の組がある組が無い")


def test_t693_condition_line(tmp_path, monkeypatch):
    import explanation as X
    R, data, (q, ref, _st) = _ready(tmp_path, monkeypatch)
    base = _screens(R, _quiet(data))
    s1, s3 = "screen1_A_sees_B.html", "screen3_B_receives_from_A.html"
    assert R.COND_HEAD not in base[s1] + base[s3] and R.STATE_ALL_COND not in base[s1] + base[s3]
    assert X.STATE_TEXT["all"] in base[s1]
    lines = [R.COND_HEAD, R.COND_NEED.format(s=q["need_info"]["sentence"]), R.COND_OFFER.format(s=q["offer"]["sentence"])]
    for n3, clash, shown in ((QS.YES, False, True), (QS.UNK, False, True), (QS.NO, False, False), (QS.NO, True, True), (None, False, False)):
        d = _quiet(data)
        _set(d, q["cand"], q["dir"], n3=n3, cond_clash=clash)
        sc = _screens(R, d)
        for f in (s1, s3):
            assert all(line in sc[f] for line in lines) is shown, (n3, clash, f)
            assert (R.STATE_ALL_COND in sc[f]) is shown
            assert "条件が合って" not in sc[f] and "条件が違" not in sc[f]
        if shown:                                                                   # 行は根拠の下に 1 つ・元の一文のまま（要約しない）
            blk = re.findall(r'<div class="t98-cond">(.*?)</div>', sc[s1], re.S)
            assert len(blk) == 1 and [re.sub(r"<[^>]+>", "", x) for x in re.findall(r"<p[^>]*>.*?</p>", blk[0])] == lines
            li = re.search(r'<li class="ex-el"[^>]*>((?:(?!</li>).)*t98-cond(?:(?!</li>).)*)</li>', sc[s1], re.S)
            assert li and q["offer"]["part"] in li.group(1)
            assert sc[s1].count(R.STATE_ALL_COND) == 1                               # 替えるのは、行がある目的だけ
            assert sc[s1].replace(R.STATE_ALL_COND, X.STATE_TEXT["all"]).count(X.STATE_TEXT["all"]) == base[s1].count(X.STATE_TEXT["all"])


def test_t694_held_box(tmp_path, monkeypatch):
    R, data, (q, _ref, _st) = _ready(tmp_path, monkeypatch)
    base = _screens(R, _quiet(data))
    assert all(R.HELD_HEAD not in v for v in base.values())                           # 無ければ枠ごと出さない
    d = _quiet(data)
    pick = next(p for x in d["behind"]["dirs"] if x["need_who"] == "A" for p in x["pairs"] if p["cand"] != q["cand"])
    pick.update(condition_flag="違う", not_passed="条件が違う")
    nd = next(n for x in d["behind"]["dirs"] for n in x["needs"] if n["atom"] == pick["need"])
    sc = _screens(R, d)
    for f in ("screen1_A_sees_B.html", "screen1_B_sees_A.html"):
        assert sc[f].count(R.HELD_HEAD) == 1
        box = sc[f][sc[f].index(R.HELD_HEAD):]
        assert R.COND_NEED.format(s=nd["sentence"]) in box and R.COND_OFFER.format(s=pick["offer"]["sentence"]) in box
        assert "ex-meaning" not in box and "ex-el" not in box                       # ① は作らない
    assert "── あなたの求め ──" in sc["screen1_A_sees_B.html"] and "あなたの求め" not in sc["screen1_B_sees_A.html"]
    assert all(R.HELD_HEAD not in sc[f] for f in sc if f.startswith("screen3"))     # 画面 3 には出さない
    for flag in ("分からない",):
        pick.update(condition_flag=flag)
        assert R.HELD_HEAD in _screens(R, d)["screen1_A_sees_B.html"]
    pick.update(condition_flag="なし", not_passed=None)
    assert all(R.HELD_HEAD not in v for v in _screens(R, d).values())


def test_t695_screen3_does_not_show_hidden_text(tmp_path, monkeypatch):
    R, data, (q, _ref, _st) = _ready(tmp_path, monkeypatch)
    hidden = "架空の見せない一文です。"
    d = _quiet(data)
    _set(d, q["cand"], q["dir"], n3=QS.YES)
    for x in d["behind"]["dirs"]:
        for p in x["pairs"]:
            if p["cand"] == q["cand"] and x["dir"] == q["dir"]:
                p["offer"] = {**p["offer"], "sentence": hidden}
    sc = _screens(R, d)
    for f in ("screen1_A_sees_B.html", "screen3_B_receives_from_A.html"):
        assert R.COND_HEAD in sc[f] and hidden not in sc[f]
        blk = re.findall(r'<div class="t98-cond">(.*?)</div>', sc[f], re.S)
        assert len(blk) == 1 and "求めの文" not in blk[0] and "相手の文" not in blk[0]    # 1 行目だけ
    for f in ("screen1_A_sees_B.html", "screen1_B_sees_A.html"):                   # 別の枠も同じ決まり
        pick = d["behind"]["dirs"][0]["pairs"][0]
        pick.update(condition_flag="分からない")
        pick["offer"] = {**pick["offer"], "sentence": hidden}
        s = _screens(R, d)[f]
        assert R.HELD_HEAD in s and hidden not in s
    assert R.allowed({"x": "架空の一文。もう一文。"}, "x", "もう一文。") and not R.allowed({"x": "架空の一文。"}, "x", "もう一文。")
    assert not R.allowed({"x": "架空の一文。"}, "y", "架空の一文。") and not R.allowed({"x": "架空"}, "x", "")


# ── 696 ─────────────────────────────────────────────────────────────────────────
def test_t696_for_claude_has_no_kaoru_pa(tmp_path, monkeypatch, capsys):
    _run(tmp_path, monkeypatch)
    R = _render(tmp_path, monkeypatch)
    assert R.main([]) == 0
    root = tmp_path / "t98"
    opened = _spy(monkeypatch)
    path = R.for_claude("")
    assert path and not [p for p in opened if isinstance(p, str) and os.sep + "kaoru_pa" in p]   # KAORU×PA のフォルダを開かない
    text = open(path, encoding="utf-8").read()
    role = _role_texts()
    kp = "".join(open(root / "screens" / "kaoru_pa" / f, encoding="utf-8").read() for f in os.listdir(root / "screens" / "kaoru_pa"))
    assert role and any(t in kp for t in role)                                        # 役の文は KAORU×PA の画面にはある
    assert not [t for t in role if t in text] and not [n for n in NAMES if n in text]
    P = SY.all_pairs()
    assert any(t in text for t in json.dumps(P["synS"]["a"], ensure_ascii=False).split('"') if len(t) >= 6)
    assert "架空 synS" in text and "架空 synL" in text and "裏側の一覧" in text
    import shutil
    shutil.rmtree(root / "kaoru_pa")
    shutil.rmtree(root / "screens" / "kaoru_pa")
    assert open(R.for_claude(""), encoding="utf-8").read() == text                    # KAORU×PA が無くても同じページ
    idx = open(root / "index.html", encoding="utf-8").read()
    i = [idx.index(h) for h in ("KAORU×PA の画面", "裏側の一覧", "架空の組")]
    assert i == sorted(i) and "fictional_for_claude.html" in idx


# ── 697 ─────────────────────────────────────────────────────────────────────────
COUNT_RE = re.compile(r"[0-9０-９]+\s*(件|組|個|割|点|回|人|つ)|[%％]|[0-9０-９]+\s*/\s*[0-9０-９]+")


def _visible(h):
    h = re.sub(r"<style>.*?</style>", "", h, flags=re.S)
    return html_unescape(re.sub(r"<[^>]+>", " ", h))


def html_unescape(s):
    import html
    return html.unescape(s)


def test_t697_no_texts_on_console_no_numbers_on_screens(tmp_path, monkeypatch, capsys):
    srv, url = _serve()
    try:
        run_t98 = _setup(tmp_path, monkeypatch, url)
        capsys.readouterr()
        assert run_t98.main(["--check", "--url", url]) == 0
        assert run_t98.main(["--url", url]) == 0
        R = _render(tmp_path, monkeypatch)
        assert R.main([]) == 0
        out = capsys.readouterr().out
    finally:
        srv.shutdown()
    assert "札（機械の決まりを入れた札）" in out and "確かめ C1〜C4 で落ちた" in out and "条件の印" in out and "求めの N3" in out
    assert "段ごとの時間" in out and "形の失敗" in out and "機械の決まりで変えた答え" in out and "① 出" in out
    leaks = [t for t in _texts(8) if t in out] + [n for n in NAMES if n in out]
    assert not leaks                                                                  # 文・名前は出さない
    P = SY.all_pairs()
    names = set(NAMES) | {n for pid in ("synS", "synL") for n in P[pid].get("names") or []}
    root = tmp_path / "t98"
    pages = [os.path.join(dp, f) for dp, _d, fs in os.walk(root) for f in fs if f.endswith(".html")]
    assert len(pages) == 2 + 3 * 5
    for p in pages:
        v = _visible(open(p, encoding="utf-8").read())
        assert not COUNT_RE.search(v), (p, COUNT_RE.search(v).group(0))
        if p.endswith(("behind.html", "index.html")):                                 # 足した画面は、数字そのものを出さない
            for n in names:
                v = v.replace(n, "")
            v = re.sub(r"「[^」]*」", "", v)
            v = re.sub(r"M[1-6]|N[1-3]|画面[13]", "", v)                             # 決まり・質問・画面の名前（数値ではない）
            assert not re.search(r"[0-9０-９]", v), (p, re.search(r".{0,10}[0-9０-９].{0,10}", v).group(0))


# ── 698 ─────────────────────────────────────────────────────────────────────────
def _components(explanation=True):
    """本番の画面の部品の sha256。explanation=False は templates/ だけ（指示書100 で src/explanation.py に表示の規則 d100-v1 の
    切り替えを足した。切のときの表示が main と 1 バイトも同じことは test_t100 の 716 で確かめる）。
    指示書101 で inbox.html・_explanation.html に足した塊（d101-v1 のときだけ当たる）は、外してから数える（tests/t101_revert.py）。
    指示書103 で直したポリシーの画面（privacy・policy_update・login・index）は、103 のとおりなら main の値に読み替える（tests/t103_policy.py）。
    指示書106 で直した画面（profile・mypage・inbox）も、106 のとおりなら前の値に読み替える（tests/t106_screens.py）。
    指示書109 で直した画面（profile・mypage・inbox・conversation）も、109 のとおりなら前の値に読み替える（tests/t109_screens.py）。
    指示書107 で直した画面（_nav・_theme・about・conversation・inbox・mypage・profile）も、107 のとおりなら前の値に読み替える
    （tests/t107_screens.py）。指示書110 で直した画面も、110 のとおりなら前の値に読み替える（tests/t110_screens.py）。"""
    import t101_revert as R101
    import t103_policy as P103
    import t106_screens as P106
    import t109_screens as P109
    import t107_screens as P107
    import t110_screens as P110
    files = (["src/explanation.py"] if explanation else []) + sorted(subprocess.run(["git", "ls-files", "templates/"], cwd=ROOT, capture_output=True, text=True).stdout.split())
    h = hashlib.sha256()
    for f in files:
        d = R101.reverted_sha256(f) if f in R101.MAIN_SHA256 else hashlib.sha256(open(os.path.join(ROOT, f), "rb").read()).hexdigest()
        d = P106.main_sha256(f, P109.main_sha256(f, P107.main_sha256(f, P110.main_sha256(f, P103.main_sha256(f, d)))))
        h.update(f.encode() + b"\0" + d.encode() + b"\n")
    return len(files), h.hexdigest()


def test_t698_keys_and_components_same_as_main(tmp_path, monkeypatch):
    import explanation as X
    for v, k in {**KEYS_MAIN, "explain-v12": KEY_V12, "explain-v13": KEY_V13, "explain-v14": KEY_V14}.items():
        assert RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k
    assert set(RT.VERSIONS) - {"explain-v15", "explain-v16", "explain-v17", "explain-v18"} == set(KEYS_MAIN) | {"explain-v12", "explain-v13", "explain-v14"}   # v15〜v18 は test_t99〜test_t102
    assert _components(False) == (23, TEMPLATES_MAIN)                                 # 本番の画面のテンプレートは main と同じ（表示は test_t100 の 716）
    before = {k: getattr(X, k) for k in ("render_symbolic", "personalize", "incoming_html", "check", "render", "STATE_TEXT")}
    st = copy.deepcopy(X.STATE_TEXT)
    _run(tmp_path, monkeypatch)
    R = _render(tmp_path, monkeypatch)
    assert R.main([]) == 0
    assert {k: getattr(X, k) for k in before} == before and X.STATE_TEXT == st      # 画面を作っても本番の部品を差し替えない
    for d in ("src", "scripts/explain_pipeline", "templates"):                       # 本番の流れは 9 回目の一式を呼ばない
        for dp, _ds, fs in os.walk(os.path.join(ROOT, d)):
            for f in fs:
                if f.endswith((".py", ".html")):
                    t = open(os.path.join(dp, f), encoding="utf-8").read()
                    assert "run_t98" not in t and "render_t98" not in t and "t88_nemotron_pc" not in t, f
    assert "run_t98" not in open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()


# ── 699 ─────────────────────────────────────────────────────────────────────────
def test_t699_readme_and_config():
    text = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = text.split("## 9 回目（指示書98）")[1].split("\n---\n")[0]
    blocks = re.findall(r"```powershell\n(.*?)```", sec, re.S)
    assert all(len(b.strip().splitlines()) == 1 for b in blocks)                       # 1 つの枠に 1 行
    run = ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline", "cd scripts\\experiments\\t88_nemotron_pc",
           "py start_server.py --t95", "py check_server.py --t95", "py run_t98.py --check", "py run_t98.py", "py render_t98.py",
           "Start-Process $HOME\\pox-t88\\local\\t98\\index.html", "docker stop pox-t88"]
    resume = ["cd $HOME\\pox-t88\\scripts\\experiments\\t88_nemotron_pc", "py start_server.py --t95", "py check_server.py --t95",
              "py run_t98.py --resume"]
    assert [b.strip() for b in blocks] == run + resume
    assert "クリックすると" in sec and "Enter を 1 回押す" in sec and "git stash" in sec and "2 回続けて止まったら" in sec
    assert "終わった組は流し直さずに" in sec and "fictional_for_claude.html" in sec and "r4 のファイルは使いません" in sec
    assert "KAORU×PA の画面と裏側の一覧は渡しません" in sec and "約 10 分" in sec and "17・98・92" in sec
    from t88_common import load_config
    cfg = load_config({})
    assert cfg["t98"] == {"questions_version": "explain-v14", "question_max_tokens": 1000, "select_max_tokens": 6144, "out": "t98",
                          "fictional": ["synS", "synL"], "source": cfg["fictional"]["source"], "source_sha256": cfg["fictional"]["source_sha256"],
                          "max_calls": {"synS": 17, "synL": 98, "kaoru_pa": 92}, "mem_every": 10}
    assert cfg["generation"]["max_tokens"] == 6144 and cfg["grammar"]["select"] == "schemas/select_v0.3.schema.json"
    assert cfg["t97"]["questions_version"] == "explain-v14" and cfg["t95"]["server_extra"] == EXTRA   # 8 回目・起動の設定は前のまま
    src = open(os.path.join(EXP, "run_t98.py"), encoding="utf-8").read() + open(os.path.join(EXP, "render_t98.py"), encoding="utf-8").read()
    assert "r4_test.json" not in src                                                  # r4 のファイルを使わない
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    assert not [f for f in tracked if f.startswith("local/")]
