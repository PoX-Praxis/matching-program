"""指示書96【実験】R を外した版（explain-v13・規則 q95-v2）と、7 回目の道（PC の Nemotron 9B・practice → r3old → r4）の確かめ。
テスト 675〜682。r3 の練習用（架空の文）と、テストの中で作った架空の組（練習用の文を写して番号を付け替えたもの）・偽の llama-server だけを使う。
モデルは動かさない。本試験 r4 のファイルは受け取らない・求めない（テストの中で作った架空の 120 組を、決めた sha256 を差し替えて使う）。

675 explain-v13：explain-v12 から R を外しただけ（設定の違いは版の名前と規則の版だけ・送る文は v11／v12 と一字同じ・札は v12 の R の前と同じ・
    決まりを入れない札は v11 の札と同じ）。v06〜v12・p81 の版の鍵と v10〜v12 の動きは main と同じ。既定は explain-v07 のまま。
    規則 q95-v2 は質問 v0.3 だけ。本番の形の流れ（runner）でも R を聞かない
676 偽の llama-server で practice を最後まで：前の組の線が無い r3old は組のファイルを開かずに止まる → --check（AI に何も聞かない）→
    流す → 1 回だけ → 採点（6 回目と質問ごとの答えが違う組 0・届いた）。送る設定は 6 回目と同じ・R の形は送らない・画面と JSON に文を出さない
677 practice の比べ：答えが違う組が 3 組以上なら 届かなかった で、r3old は止まる。2 組までなら 届いた
678 r3old（架空の 100 組）：5 回目の形の記録と、決まりを入れない札で比べる（変わった組 0）。§3 の線に届かなければ r4 は止まり、
    採点の記録と今の記録が合わなくても止まる
679 r4（架空の 120 組・R001〜R120・Q01〜Q24・reference 18）：r3old が届かなければ組のファイルを開かずに止まる。流すと、画面・採点の JSON・
    記録の数に id を出さない。組のファイルの確かめ（id の形・reference の数）
680 §3 の線（流す前に固定・境の値）と、組ごとの数える組・分母が違えば止まる
681 サーバーが落ちたら止まり、--resume で続けた結果は、止めずに流した結果と同じ。r4 で 2 回続けて止まったときの画面に id を出さない
682 README の 7 回目の節（1 つの枠に 1 行・貼る順・止まるところ）と config.toml の [t96]。r4・r3 の試験用のファイルはリポジトリに無い
"""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

import t91_fake as FK  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from test_t93 import _serve  # noqa: E402
from test_t94 import GPU, _serve_drop, fictional_100  # noqa: E402
from test_t95 import EXTRA, KEYS_MAIN, V02_SHA, V03_SHA, _h  # noqa: E402

KEY_V12 = "explain-v12:2511b9dbb72f09adf98051d968d936dd4f87944c64f2068bd6c711d78d922392"
KEY_V13 = "explain-v13:5b71a4290c2700347819499e0cc08f26014d6facedd888b9cc5bb82be675debd"
# main（3b05e45）で取った値（時刻の欄を除いた指紋）。explain-v10〜v12 の動きが変わらないこと
GOLDEN = {"r3:explain-v10": "cf5b5ce8e4419909", "pair:explain-v10:out": "42d6662afc0ddeae", "pair:explain-v10:rec": "de2087a6626dd7e2",
          "r3:explain-v11": "a463bf7f21846c25", "pair:explain-v11:out": "a1b84212994d1a61", "pair:explain-v11:rec": "2abea6e300fd33e0",
          "r3:explain-v12": "dbec0599c6a86882", "pair:explain-v12:out": "446474f3dc134bc9", "pair:explain-v12:rec": "09b018965294dc8f"}
R4_SHA = "455206044818d30a924f90a1f3798aa1119b1814aad3e3e3509947d7317f1d84"
R3OLD_SHA = "b943fbf30547e0d1df7f48026db570b39593f204d0bfb80525aae0fcc9de6e5f"
ID_RE = re.compile(r"R\d{3}|Q\d{2}")


def _jsonl(path):
    return [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]


def _texts():
    return [t for p in R3.load() for t in (p["need"], p["offer"]) if len(t) >= 8]


def _q(cfg):
    return R3.run(R3.load(), FK.FakeQ(), 1000, origin=0.0, sha=cfg["prompts"]["label_sha256"], rules=RT.questions(cfg))


def _pair_run(cfg, questions=None):
    return RN.run_pair(SY.all_pairs()["synL"], FK.FakeQ(), cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                       select_sha=cfg["prompts"]["select_sha256"], strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg),
                       questions=RT.questions(cfg) if questions is None else questions, question_max_tokens=RT.question_max_tokens(cfg),
                       question_effort=RT.question_reasoning_effort(cfg))


# ── 675 ─────────────────────────────────────────────────────────────────────────
def test_t675_v13_is_v12_without_r():
    import explanation as X
    for v, k in {**KEYS_MAIN, "explain-v12": KEY_V12}.items():
        assert RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k
    assert QS.SCHEMAS_SHA256 == "ed7b9eadc1745e1142b56a838ff773091738e54eec75e6efb294715af93b642b"
    for v in ("explain-v10", "explain-v11", "explain-v12"):                       # main と同じ動き（規則を渡しても渡さなくても）
        cfg = RT.load(env={}, version=v)
        sha = cfg["prompts"]["label_sha256"]
        assert _h(R3.run(R3.load(), FK.FakeQ(), 1000, origin=0.0, sha=sha)) == GOLDEN[f"r3:{v}"] == _h(_q(cfg))
        for qv in (True, RT.questions(cfg)):
            o, rec = _pair_run(cfg, qv)
            assert (_h(o), _h(rec)) == (GOLDEN[f"pair:{v}:out"], GOLDEN[f"pair:{v}:rec"])
    # explain-v13：設定の違いは版の名前と規則の版だけ（頭の説明の行を除く）・既定ではない
    cfg = RT.load(env={}, version="explain-v13")
    assert RT.VERSIONS["explain-v13"].endswith(os.path.join("config", "explain_v13.toml")) and RT.load(env={})["version"]["id"] == "explain-v07"
    assert RT.version_key(cfg, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == KEY_V13
    assert cfg["prompts"]["label_sha256"] == V03_SHA and RT.questions(cfg) == QS.RULES_V96 == "q95-v2" and RT.question_max_tokens(cfg) == 4000
    v12 = [x for x in open(os.path.join(ROOT, "config", "explain_v12.toml"), encoding="utf-8").read().splitlines() if not x.startswith("#")]
    v13 = [x for x in open(os.path.join(ROOT, "config", "explain_v13.toml"), encoding="utf-8").read().splitlines() if not x.startswith("#")]
    diff = [(a, b) for a, b in zip(v12, v13) if a != b]
    assert len(v12) == len(v13) and len(diff) == 2
    assert ('id = "explain-v12"', 'id = "explain-v13"') in diff and any("q95-v1" in a and "q95-v2" in b for a, b in diff)
    q = RT.version_record(cfg, "local_http")["questions"]
    assert q["rules"] == "q95-v2" and "schemas_r_sha256" not in q and set(q["schemas"]) == set(QS.SCHEMAS) == set(QS.schema_names("q95-v2"))
    # 規則の版と質問のファイル：q95-v2 は v0.3 だけ・渡さなければ前のまま質問のファイルで決まる
    assert QS.rules_of(V03_SHA) == "q95-v1" and QS.rules_of(V03_SHA, "q95-v2") == "q95-v2" and QS.rules_of(V02_SHA) == "q91-v2"
    for sha, rules in ((V02_SHA, "q95-v2"), (QS.SHA256, "q95-v2"), (V02_SHA, "q95-v1"), (V03_SHA, "q91-v2")):
        with pytest.raises(ValueError):
            QS.rules_of(sha, rules)
        c = copy.deepcopy(cfg)
        c["prompts"]["label_sha256"], c["pipeline"]["questions"] = sha, rules
        with pytest.raises(ValueError):
            RT.questions(c)
    # r3 の流れ：R を聞かない・送る文は v11 と v12（R を除く）と一字同じ・札は v12 の R の前と同じ・決まりを入れない札は v11 の札と同じ
    a, b, c = (_q(RT.load(env={}, version=v)) for v in ("explain-v11", "explain-v12", "explain-v13"))
    assert not [x for x in c["calls"] if x["call"].endswith(".r") or x["schema"] == QS.R_SCHEMA]
    assert [(x["call"], x["prompt"]) for x in c["calls"]] == [(x["call"], x["prompt"]) for x in a["calls"]] \
        == [(x["call"], x["prompt"]) for x in b["calls"] if not x["call"].endswith(".r")]
    A, B = {p["id"]: p for p in a["pairs"]}, {p["id"]: p for p in b["pairs"]}
    for p in c["pairs"]:
        assert (p["label_model"], p["label"], p["ruled"]) == (B[p["id"]]["label_model_pre_r"], B[p["id"]]["label_pre_r"], B[p["id"]]["ruled"])
        assert p["label_model_norules"] == A[p["id"]]["label_model"] and p["answers"] == A[p["id"]]["answers"]
        assert not {"r", "label_model_pre_r", "label_pre_r"} & set(p)
    assert any(p["ruled"] for p in c["pairs"]) and c["counts"]["sent"] == len(c["calls"])
    # 本番の形の流れ（runner・ask_direction）：R を聞かない・q96 の数を足す（q95 の数は無い）
    o, rec = _pair_run(cfg)
    qc = rec["counts"]["questions"]
    assert qc["rules"] == "q95-v2" and "schemas_r_sha256" not in qc and "r" not in qc["calls"] and "q95" not in qc and "q96" in qc
    assert not [r for r in rec["requests"] if (r.get("question") or {}).get("kind") == "r"]
    assert qc["calls"]["total"] == qc["calls"]["need"] + qc["calls"]["pair"]
    pairs = [p for d in rec["questions"].values() for p in d["pairs"]]
    assert all("label_model_pre_r" not in p for p in pairs) and qc["q96"]["table_fix_model"] == sum(1 for p in pairs if p.get("table_fix_model"))
    # 本番の生成とジョブの中の流し方は、版の規則の版を渡す
    svc = open(os.path.join(ROOT, "src", "explain_service.py"), encoding="utf-8").read()
    assert "questions=RT.questions(cfg) or False" in svc and "questions=bool(RT.questions(cfg))" not in svc
    assert "rules=RT.questions(cfg)" in open(os.path.join(ROOT, "scripts", "explain_pipeline", "r3_main.py"), encoding="utf-8").read()


# ── 676 ─────────────────────────────────────────────────────────────────────────
def _mods(tmp_path, monkeypatch, args=None):
    import run_t95
    import run_t96
    import score_t95
    import score_t96
    for mod in (run_t95, score_t95, run_t96, score_t96):
        monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
    for k in ("POX_T88_N_GPU_LAYERS", "POX_T88_PORT", "POX_T88_VERSION"):
        monkeypatch.delenv(k, raising=False)
    n = {"mem": 0}

    def mem(*a, **k):
        n["mem"] += 1
        return {"mem_usage": f"{n['mem']}.0GiB / 7.7GiB", "mem_used_mib": 1024.0 * n["mem"], "block_io": "0B / 1GB"}
    for mod in (run_t95, run_t96):
        monkeypatch.setattr(mod, "gpu_sample", lambda *a, **k: dict(GPU))
        monkeypatch.setattr(mod, "mem_sample", mem)
        monkeypatch.setattr(mod, "container_args", lambda *a, **k: list(args if args is not None else ["-m", "/models/x", *EXTRA]))
    return run_t95, run_t96, score_t96


def _spy(monkeypatch):
    import builtins
    opened, real = [], builtins.open

    def spy(file, *a, **k):
        opened.append(os.path.abspath(str(file)) if isinstance(file, (str, os.PathLike)) else file)
        return real(file, *a, **k)
    monkeypatch.setattr(builtins, "open", spy)
    return opened


def _practice(tmp_path, monkeypatch, inject=None, score=True):
    """6 回目（explain-v12）を偽のサーバーで流し、同じサーバーで practice（explain-v13）を流して採点する。返り値: (モジュール, 採点, サーバー)。"""
    run_t95, run_t96, score_t96 = _mods(tmp_path, monkeypatch)
    srv = _serve()
    url = f"http://127.0.0.1:{srv.server_port}"
    assert run_t95.main(["--url", url]) == 0
    srv.bodies.clear()
    srv.inject = dict(inject or {})
    assert run_t96.main(["--set", "practice", "--url", url]) == 0
    sc = None
    if score:
        assert score_t96.main(["--set", "practice"]) == 0
        sc = json.load(open(tmp_path / "t96" / "score_practice.json", encoding="utf-8"))
    return (run_t96, score_t96), sc, srv, url


def test_t676_practice_end_to_end(tmp_path, monkeypatch, capsys):
    run_t95, run_t96, score_t96 = _mods(tmp_path, monkeypatch)
    import check_server
    srv = _serve()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        assert run_t95.main(["--url", url]) == 0                                       # 6 回目（偽）
        monkeypatch.setenv("POX_T88_PORT", str(srv.server_port))
        check_server.main(["--t95"])                                                  # サーバーは 6 回目のまま
        monkeypatch.delenv("POX_T88_PORT")
        assert "主メモリの設定 入っている" in capsys.readouterr().out
        opened = _spy(monkeypatch)
        n0 = len(srv.bodies)
        with pytest.raises(SystemExit):                                               # practice が届く前の r3old は止まる
            run_t96.main(["--set", "r3old", "--url", url, "--check"])
        assert not [p for p in opened if isinstance(p, str) and os.sep + "t94" + os.sep in p]   # 組のファイルを開かない
        assert "practice の採点の記録" in capsys.readouterr().out
        assert run_t96.main(["--set", "practice", "--url", url, "--check"]) == 0 and len(srv.bodies) == n0   # AI には何も聞かない
        srv.bodies.clear()
        assert run_t96.main(["--set", "practice", "--url", url]) == 0
        with pytest.raises(SystemExit):                                               # 1 組につき 1 回だけ
            run_t96.main(["--set", "practice", "--url", url])
        assert score_t96.main(["--set", "practice"]) == 0
    finally:
        srv.shutdown()
    out = tmp_path / "t96" / "practice"
    assert {"record.json", "calls.jsonl", "needs.jsonl", "pairs.jsonl", "results.json", "config.toml", "questions_config.toml"} <= set(os.listdir(out))
    assert open(out / "questions_config.toml", "rb").read() == open(os.path.join(ROOT, "config", "explain_v13.toml"), "rb").read()
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    rec95 = json.load(open(tmp_path / "t95" / "run" / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["version"] == "t96" and rec["set"] == "practice" and rec["version_key"].startswith("t96:")
    assert rec["questions_version"] == "explain-v13" and rec["rules"] == "q95-v2" and rec["questions_prompt_sha256"] == V03_SHA
    assert rec["same_as_t95"] and all(rec["same_as_t95"].values()) and rec["t95_version_key"] == rec95["version_key"]
    assert rec["decoding"] == rec95["decoding"] and rec["versions"]["server_extra"] == rec95["versions"]["server_extra"] == EXTRA
    assert rec["versions"]["generation"] == rec95["versions"]["generation"] and rec["pairs_sha256"] == R3.SHA256 and rec["pairs"] == 50
    calls = _jsonl(out / "calls.jsonl")
    assert len(srv.bodies) == len(calls) == rec["calls"] and not [c for c in calls if c["schema"] == QS.R_SCHEMA or c["call"].endswith(".r")]
    for b, c in zip(srv.bodies, calls):                                               # 6 回目と同じ生成の設定・R の形は送らない
        assert b["chat_template_kwargs"] == {"enable_thinking": False} and b["cache_prompt"] is False
        assert (b["temperature"], b["top_k"], b["top_p"], b["min_p"], b["seed"], b["repeat_penalty"], b["max_tokens"]) == (0.0, 1, 1.0, 0.0, 0, 1.0, 1000)
        assert b["response_format"]["json_schema"]["schema"] == QS.schema(c["schema"]) and c["schema"] in QS.SCHEMAS
    assert [i for i, c in enumerate(calls) if c["mem"] is not None] == list(range(0, len(calls), 10))
    res = json.load(open(out / "results.json", encoding="utf-8"))
    assert len(res["pairs"]) == 50 and len(calls) == 10 + sum(1 for p in res["pairs"] if p["asked"])
    sc = json.load(open(tmp_path / "t96" / "score_practice.json", encoding="utf-8"))
    assert sc["result"] == "届いた" and sc["checks"] == {"diff_le_2": True} and sc["next"].startswith("py run_t96.py --set r3old")
    cmp = sc["compare"]
    assert cmp["ok"] and cmp["n"] == 0 and cmp["of"] == 50 and cmp["text_diff_calls"] == 0 and cmp["calls_compared"] == len(calls)
    assert cmp["label_model_diff"] == 0 and cmp["calls_only_t96"] == 0 and cmp["calls_only_t95"] == 0
    b = sc["brief"]
    assert b["done"] and b["scored"] == 47 and (b["overclaim_of"], b["find_of"]) == (17, 30) and sc["rules_version"] == "q95-v2"
    assert sc["form_fail"]["of"] == len(calls) and sc["form_fail"]["r"] == 0 and sc["results_sha256"] == hashlib.sha256(
        open(out / "results.json", "rb").read()).hexdigest()
    assert not {x["id"] for x in sc["machine"]["changed_pairs"]} & set(QS.KIND_Q) and not {"T006", "T012", "T045"} & set(sc["rules"]["overclaim_ids"])
    shown = capsys.readouterr().out
    body = json.dumps(sc, ensure_ascii=False)
    for t in _texts():
        assert t not in body and t not in shown
    assert "| 言い過ぎ |" in shown and "6 回目と質問ごとの答えが違った組 0/50" in shown and "結果：届いた" in shown


# ── 677 ─────────────────────────────────────────────────────────────────────────
def test_t677_practice_differs(tmp_path, monkeypatch, capsys):
    (run_t96, _s), sc, srv, url = _practice(tmp_path / "a", monkeypatch, inject={0: "length"})   # はじめの求めが形の失敗：その求めの 5 組が違う
    try:
        assert sc["result"] == "届かなかった" and sc["compare"]["n"] == 5 and sc["compare"]["by_question"]["求めの形の失敗"] == 5
        assert sc["next"].startswith("止まって、この画面を Claude に伝える")
        capsys.readouterr()
        n0 = len(srv.bodies)
        with pytest.raises(SystemExit):
            run_t96.main(["--set", "r3old", "--url", url])
        assert len(srv.bodies) == n0 and "practice は §3 の線に届いていません" in capsys.readouterr().out
    finally:
        srv.shutdown()
    (_r, _s), sc, srv, _u = _practice(tmp_path / "b", monkeypatch, inject={1: "json", 2: "json"})     # 2 組だけ違う
    srv.shutdown()
    assert sc["compare"]["n"] == 2 and sc["result"] == "届いた" and sc["compare"]["by_question"]["組の形の失敗"] == 2
    assert sc["compare"]["ids"] == ["T001", "T002"] and "求めの形の失敗" not in sc["compare"]["by_question"]
    assert sc["compare"]["text_diff_calls"] == 2


# ── 678 ─────────────────────────────────────────────────────────────────────────
def _put(path, pairs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = json.dumps(pairs, ensure_ascii=False, indent=1).encode("utf-8")
    open(path, "wb").write(raw)
    return hashlib.sha256(raw).hexdigest()


def _t94_like(local, pairs):
    """5 回目の形の記録（explain-v11・規則 q91-v2）を、偽の推論先で作る（偽のサーバーと同じ答え）。"""
    cfg = RT.load(env={}, version="explain-v11")
    res = R3.run(pairs, FK.FakeQ(), 1000, origin=0.0, sha=cfg["prompts"]["label_sha256"])
    out = os.path.join(local, "t94", "run")
    os.makedirs(out, exist_ok=True)
    json.dump({"needs": res["needs"], "pairs": res["pairs"], "counts": res["counts"]}, open(os.path.join(out, "results.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    json.dump({"state": "done", "version_key": "t94:fake"}, open(os.path.join(out, "record.json"), "w", encoding="utf-8"))
    return res


def _r3old(tmp_path, monkeypatch):
    (run_t96, score_t96), sc, srv, url = _practice(tmp_path, monkeypatch)
    assert sc["result"] == "届いた"
    pairs = fictional_100()
    sha = _put(str(tmp_path / "t94" / "r3_test.json"), pairs)
    monkeypatch.setitem(run_t96.SETS["r3old"], "sha256", sha)
    _t94_like(str(tmp_path), pairs)
    return run_t96, score_t96, srv, url, pairs


def test_t678_r3old_and_gate(tmp_path, monkeypatch, capsys):
    run_t96, score_t96, srv, url, pairs = _r3old(tmp_path, monkeypatch)
    try:
        assert run_t96.main(["--set", "r3old", "--url", url, "--check"]) == 0
        assert run_t96.main(["--set", "r3old", "--url", url]) == 0
        capsys.readouterr()
        assert score_t96.main(["--set", "r3old"]) == 0
        shown = capsys.readouterr().out
        sc = json.load(open(tmp_path / "t96" / "score_r3old.json", encoding="utf-8"))
        assert sc["brief"]["scored"] == 89 and (sc["brief"]["overclaim_of"], sc["brief"]["find_of"]) == (28, 61)
        assert sc["compare"]["ok"] and sc["compare"]["n"] == 0 and sc["compare"]["of"] == 100 and sc["compare"]["answers_diff"] == 0
        assert "5 回目の札と、決まりを入れない札が変わった組 0/100" in shown
        rec = json.load(open(tmp_path / "t96" / "r3old" / "record.json", encoding="utf-8"))
        assert rec["excluded"] == list(run_t96.SC.STAGE4_EXCLUDE) and rec["pairs"] == 100
        # r4 の前の線：数え直しで決める（線の値は変えずに、架空の答えの数で両方の道を通す）
        r = sc["rules"]
        reached = r["overclaim"] <= 2 and r["find"] >= 31
        assert sc["result"] == ("届いた" if reached else "届かなかった")
        ok, note = run_t96.gate("r4")
        assert ok is reached
        monkeypatch.setitem(score_t96.LINES, "r3old", {"overclaim_max": 28, "find_min": 0})   # 届いた道（テストの中だけ）
        assert run_t96.gate("r4")[0] is False                                         # 採点の記録が前の線のまま → 止まる
        assert score_t96.main(["--set", "r3old"]) == 0
        assert run_t96.gate("r4") == (True, "r3old は §3 の線に届いた（採点の記録と数え直しが同じ）")
        res = tmp_path / "t96" / "r3old" / "results.json"
        raw = open(res, "rb").read()
        open(res, "wb").write(raw + b"\n")                                            # 採点の後に記録が変わった → 止まる
        ok, note = run_t96.gate("r4")
        assert not ok and "合いません" in note
        open(res, "wb").write(raw)
        monkeypatch.setitem(score_t96.LINES, "r3old", {"overclaim_max": -1, "find_min": 999})  # 届かなかった道
        assert score_t96.main(["--set", "r3old"]) == 0
        ok, note = run_t96.gate("r4")
        assert not ok and "届いていません" in note
    finally:
        srv.shutdown()


# ── 679 ─────────────────────────────────────────────────────────────────────────
def fictional_r4():
    """練習用 50 組（架空）を写して 120 組・24 の求めにし、番号を R001〜R120・Q01〜Q24 に付け替える。reference を 18 組に付け、
    数える 102 組が、言い過ぎの分母 42・見つける力の分母 60 になるようにする。"""
    base = R3.load()
    by_need = {}
    for p in base:
        by_need.setdefault(p["need_id"], []).append(p)
    neg = lambda ps: sum(1 for p in ps if p["label"] in ("関係なし", "わからない"))  # noqa: E731
    extra = sorted(by_need, key=lambda n: -neg(by_need[n]))[:4]
    groups = [g for _ in range(2) for g in by_need.values()] + [by_need[n] for n in extra]
    rows = []
    for qi, g in enumerate(groups, 1):
        for p in g:
            rows.append({**p, "need_id": f"Q{qi:02d}", "reference": False})
    for i, p in enumerate(rows, 1):
        p["id"] = f"R{i:03d}"
    n = [p for p in rows if p["label"] in ("関係なし", "わからない")]
    y = [p for p in rows if p["label"] not in ("関係なし", "わからない")]
    assert len(rows) == 120 and len(n) >= 42 and len(y) >= 60
    for p in n[:len(n) - 42] + y[:len(y) - 60]:
        p["reference"] = True
    return rows


def _no_ids(text):
    return not ID_RE.search(text)


def test_t679_r4_gate_and_no_ids(tmp_path, monkeypatch, capsys):
    run_t96, score_t96, srv, url, _pairs = _r3old(tmp_path, monkeypatch)
    rows = fictional_r4()
    path = tmp_path / "t96" / "r4_test.json"
    try:
        assert run_t96.main(["--set", "r3old", "--url", url]) == 0
        monkeypatch.setitem(score_t96.LINES, "r3old", {"overclaim_max": -1, "find_min": 999})   # r3old が届かない
        assert score_t96.main(["--set", "r3old"]) == 0
        sha = _put(str(path), rows)
        monkeypatch.setitem(run_t96.SETS["r4"], "sha256", sha)
        opened = _spy(monkeypatch)
        n0 = len(srv.bodies)
        capsys.readouterr()
        for extra in (["--check"], []):                                              # 何も聞かず、組のファイルも開かずに止まる
            with pytest.raises(SystemExit):
                run_t96.main(["--set", "r4", "--url", url, *extra])
        assert len(srv.bodies) == n0 and str(path) not in opened and not (tmp_path / "t96" / "r4").exists()
        assert "前の組が §3 の線に届いた記録がありません" in capsys.readouterr().out
        monkeypatch.setitem(score_t96.LINES, "r3old", {"overclaim_max": 28, "find_min": 0})     # 届いた道（テストの中だけ）
        assert score_t96.main(["--set", "r3old"]) == 0
        capsys.readouterr()
        assert run_t96.main(["--set", "r4", "--url", url, "--check"]) == 0
        assert run_t96.main(["--set", "r4", "--url", url]) == 0
        assert score_t96.main(["--set", "r4"]) == 0
        shown = capsys.readouterr().out
    finally:
        srv.shutdown()
    sc = json.load(open(tmp_path / "t96" / "score_r4.json", encoding="utf-8"))
    body = json.dumps(sc, ensure_ascii=False)
    assert _no_ids(shown), [shown[max(0, m.start() - 30):m.end() + 10] for m in ID_RE.finditer(shown)][:4]
    assert _no_ids(body), [body[max(0, m.start() - 30):m.end() + 10] for m in ID_RE.finditer(body)][:4]   # id を出さない（画面・採点の JSON）
    for t in _texts():
        assert t not in body and t not in shown
    assert sc["brief"]["scored"] == 102 and (sc["brief"]["overclaim_of"], sc["brief"]["find_of"]) == (42, 60) and sc["compare"] is None
    assert "overclaim_ids" not in sc["rules"] and "changed_pairs" not in sc["machine"] and sc["result"] in ("届いた", "届かなかった")
    assert "言い過ぎの id" not in shown and "id も出していません" in shown
    rec = json.load(open(tmp_path / "t96" / "r4" / "record.json", encoding="utf-8"))
    assert rec["excluded"] == 18 and rec["pairs"] == 120 and rec["needs"] == 24 and rec["set"] == "r4"
    assert len(_jsonl(tmp_path / "t96" / "r4" / "pairs.jsonl")) == 120


def test_t679_r4_file_checks(tmp_path, monkeypatch):
    import run_t96
    monkeypatch.setattr(run_t96, "LOCAL", str(tmp_path))
    path = str(tmp_path / "t96" / "r4_test.json")
    assert run_t96.read_set("r4")[0] is None                                          # 置いていない
    rows = fictional_r4()
    monkeypatch.setitem(run_t96.SETS["r4"], "sha256", _put(path, rows))
    pairs, checks, info = run_t96.read_set("r4")
    assert pairs is not None and info["needs"] == 24 and len(info["excluded"]) == 18 and all(ok for _n, ok, _t in checks)
    assert all(_no_ids(t) for _n, _ok, t in checks)
    bad = copy.deepcopy(rows)
    bad[0]["id"], bad[1]["need_id"], bad[2]["reference"] = "R121", "Q25", not bad[2]["reference"]
    monkeypatch.setitem(run_t96.SETS["r4"], "sha256", _put(path, bad))
    pairs, checks, _ = run_t96.read_set("r4")
    got = {n: (ok, t) for n, ok, t in checks}
    assert pairs is None and not got["id の形"][0] and not got["need_id の形"][0] and not got["外す組（reference が true）"][0]
    assert got["id の形"][1] == "R と 3 桁の数（1〜120）でない id 1" and got["need_id の形"][1] == "Q と 2 桁の数（1〜24）でない need_id 1"
    assert all(_no_ids(t) for _n, _ok, t in checks)


# ── 680 ─────────────────────────────────────────────────────────────────────────
def _b(name, over, find, done=True, scored=None, of=None):
    import run_t96
    S = run_t96.SETS[name]
    o = of or (S["of"]["overclaim"], S["of"]["find"])
    return {"done": done, "scored": scored or S["scored"], "overclaim": over, "overclaim_of": o[0], "find": find, "find_of": o[1]}


def test_t680_lines_fixed_before_running():
    import run_t96
    import score_t96 as S
    assert S.LINES == {"practice": {"diff_max": 2}, "r3old": {"overclaim_max": 2, "find_min": 31}, "r4": {"overclaim_max": 4, "find_min": 30}}
    assert {k: (v["pairs"], v["scored"], v["of"]["overclaim"], v["of"]["find"]) for k, v in run_t96.SETS.items()} == {
        "practice": (50, 47, 17, 30), "r3old": (100, 89, 28, 61), "r4": (120, 102, 42, 60)}
    assert run_t96.SETS["r4"]["sha256"] == R4_SHA and run_t96.SETS["r3old"]["sha256"] == R3OLD_SHA and run_t96.SETS["practice"]["sha256"] == R3.SHA256
    assert [run_t96.SETS[k]["before"] for k in ("practice", "r3old", "r4")] == [None, "practice", "r3old"]
    assert [run_t96.SETS[k]["ids"] for k in ("practice", "r3old", "r4")] == [True, True, False]
    assert S.verdict("r3old", _b("r3old", 2, 31))[0] == "届いた"
    assert S.verdict("r3old", _b("r3old", 3, 31))[0] == "届かなかった" and S.verdict("r3old", _b("r3old", 2, 30))[0] == "届かなかった"
    assert S.verdict("r4", _b("r4", 4, 30))[0] == "届いた"
    assert S.verdict("r4", _b("r4", 5, 60))[0] == "届かなかった" and S.verdict("r4", _b("r4", 0, 29))[0] == "届かなかった"
    p = _b("practice", 0, 30)
    assert S.verdict("practice", p, {"ok": True, "n": 2})[0] == "届いた" and S.verdict("practice", p, {"ok": True, "n": 3})[0] == "届かなかった"
    assert S.verdict("practice", p, {"ok": False})[0] == "比べられない" and S.verdict("practice", p, None)[0] == "比べられない"
    assert S.verdict("r4", _b("r4", 0, 60, done=False)) == ("決めない", {})
    for name, kw in (("r3old", {"scored": 88}), ("r4", {"of": (41, 61)}), ("practice", {"of": (17, 29)})):
        with pytest.raises(ValueError):
            S.verdict(name, _b(name, 0, 0, **kw), {"ok": True, "n": 0})
    assert S.NEXT[("r3old", "届かなかった")].startswith("r4 は流さずに止まる") and "KAORU×PA" in S.NEXT[("r4", "届いた")]
    assert "追加学習" in S.NEXT[("r4", "届かなかった")]


# ── 681 ─────────────────────────────────────────────────────────────────────────
def _strip(x):
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k not in ("seconds", "t_send", "t_end")}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def test_t681_server_down_and_resume(tmp_path, monkeypatch, capsys):
    (_r, _s), _sc, srv, _u = _practice(tmp_path / "a", monkeypatch, score=False)
    srv.shutdown()
    a = tmp_path / "a" / "t96" / "practice"
    want = json.load(open(a / "results.json", encoding="utf-8"))
    order = [c["call"] for c in _jsonl(a / "calls.jsonl")]
    pi = next(i for i, c in enumerate(order) if c.endswith(".pair") and i > 3)
    b = tmp_path / "b"
    run_t95, run_t96, _s = _mods(b, monkeypatch)
    srv = _serve()
    assert run_t95.main(["--url", f"http://127.0.0.1:{srv.server_port}"]) == 0
    srv.shutdown()
    srv = _serve_drop({pi, pi + 1})                                                   # 組で断つ → 続き → 同じ組でまた断つ
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t96.main(["--set", "practice", "--url", url])
        shown = capsys.readouterr().out
        out = b / "t96" / "practice"
        rec = json.load(open(out / "record.json", encoding="utf-8"))
        assert rec["state"] == "error" and rec["error"] == "server" and not (out / "results.json").exists()
        assert "start_server.py --t95 で起動し直し、--resume で続けてください" in shown
        assert order[pi][:-5] not in {p["id"] for p in _jsonl(out / "pairs.jsonl")}
        with pytest.raises(SystemExit):
            run_t96.main(["--set", "practice", "--url", url, "--resume"])
        assert f"同じ求め・組（{order[pi]}）が、続きから流しても 2 回続けて" in capsys.readouterr().out
        assert run_t96.main(["--set", "practice", "--url", url, "--resume"]) == 0
    finally:
        srv.shutdown()
    got = json.load(open(out / "results.json", encoding="utf-8"))
    assert _strip(got) == _strip(want)
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["resumes"] == 2 and rec["server_error_twice"] == order[pi]
    # r4 では、2 回続けて止まったときの画面にも id を出さない
    import run_t96 as T
    src = open(T.__file__, encoding="utf-8").read()
    assert "f'（{down.call}）' if S['ids'] else ''" in src


def test_t681_r4_twice_message_has_no_id(tmp_path, monkeypatch, capsys):
    run_t96, score_t96, srv, url, _pairs = _r3old(tmp_path, monkeypatch)
    srv.shutdown()
    rows = fictional_r4()
    monkeypatch.setitem(run_t96.SETS["r4"], "sha256", _put(str(tmp_path / "t96" / "r4_test.json"), rows))
    srv = _serve()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        assert run_t96.main(["--set", "r3old", "--url", url]) == 0
    finally:
        srv.shutdown()
    monkeypatch.setitem(score_t96.LINES, "r3old", {"overclaim_max": 28, "find_min": 0})          # 届いた道（テストの中だけ）
    assert score_t96.main(["--set", "r3old"]) == 0
    srv = _serve_drop({3, 4})
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t96.main(["--set", "r4", "--url", url])
        with pytest.raises(SystemExit):
            run_t96.main(["--set", "r4", "--url", url, "--resume"])
        shown = capsys.readouterr().out
        assert "同じ求め・組が、続きから流しても 2 回続けて返事をしませんでした" in shown and _no_ids(shown)
        assert run_t96.main(["--set", "r4", "--url", url, "--resume"]) == 0
        assert _no_ids(capsys.readouterr().out)
    finally:
        srv.shutdown()


# ── 682 ─────────────────────────────────────────────────────────────────────────
def test_t682_readme_config_and_no_test_files():
    text = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = text.split("## 7 回目（指示書96）")[1].split("\n---\n")[0]
    blocks = re.findall(r"```powershell\n(.*?)```", sec, re.S)
    assert all(len(b.strip().splitlines()) == 1 for b in blocks)                       # 1 つの枠に 1 行
    run = ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline", "cd scripts\\experiments\\t88_nemotron_pc",
           "py start_server.py --t95", "py check_server.py --t95"]
    for s in ("practice", "r3old", "r4"):
        run += [f"py run_t96.py --set {s} --check", f"py run_t96.py --set {s}", f"py score_t96.py --set {s}"]
    run += ["docker stop pox-t88"]
    resume = ["cd $HOME\\pox-t88\\scripts\\experiments\\t88_nemotron_pc", "py start_server.py --t95", "py check_server.py --t95",
              "py run_t96.py --set practice --resume"]
    assert [b.strip() for b in blocks] == run + resume
    assert "クリックすると" in sec and "Enter を 1 回押す" in sec and "git stash" in sec and "2 回続けて止まったら" in sec
    assert "r4 を流さずに止まる" in sec and "local/t96/r4_test.json" in sec and "id も出ません" in sec
    from t88_common import load_config
    cfg = load_config({})
    assert cfg["t96"] == {"questions_version": "explain-v13", "max_tokens": 1000, "out": "t96", "mem_every": 10}
    assert cfg["t95"]["server_extra"] == EXTRA                                         # 起動の設定は 6 回目のまま
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    assert not [f for f in tracked if os.path.basename(f) in ("r4_test.json", "r3_test.json")]   # 試験用のファイルはリポジトリに無い
    src = open(os.path.join(EXP, "run_t96.py"), encoding="utf-8").read() + open(os.path.join(EXP, "score_t96.py"), encoding="utf-8").read()
    assert R4_SHA in src and "r4_test.json" in src
