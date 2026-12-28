"""指示書94【実験】段階 4：PC の Nemotron 9B に、試験用の組を 1 回だけ解かせる道の確かめ。テスト 660〜663。
試験用のファイルは使わない（受け取っていない）。テストの中で、r3 の練習用（架空の文）の番号を付け替えて 100 組を作る。
偽の llama-server だけを使う。モデルは動かさない。KAORU×PA の入力は読まない。

660 偽の llama-server で最後まで：4 回目の記録を作る → --check（AI に何も聞かない）→ 100 組を流す → 採点。
    記録（timings・GPU・区切り・版の鍵）・1 回だけ・4 回目の記録を書き換えない・画面と採点の JSON に文と組の id を出さない
661 途中で止めて --resume で続ける（Ctrl+C・停電のように終わりが切れた行・記録が無かった呼び出し）。答えのある求め・組は
    聞き直さない。続けた結果は、止めずに流した結果と同じ。続きから流した回数と時刻が残る
662 流す前に止める確かめ：ファイルが無い・sha256・欄・組の数・4 回目と設定が違う・4 回目の記録が無い・サーバーが返事をしない。
    止めるときに文を出さない（欄の名前だけ）
663 §4 の線（境の値）・数える組 89（28・61）でなければ止める・GPU の記録の読み・--t93-times・README の 5 回目の節
664 追補1：途中の 1 回（求めのとき・組のとき）でサーバーが接続を断ると、そこで止まる（状態 error・done にならない・その答えを
    記録しない）→ --resume で続け、止めずに流した結果と同じになる。同じ呼び出しで 2 回続けて止まれば、Claude に伝えるように出す。
    上限で止まった答え（AI の答えの失敗）では止まらず、聞き直さない
"""
import hashlib
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

from explain_pipeline import r3 as R3  # noqa: E402
from test_t93 import FakeLlama, _serve  # noqa: E402

STAGE4 = ("T054", "T069", "T072", "T080", "T088", "T094", "T095", "T099", "T108", "T114", "T142")
NEG = ("関係なし", "わからない")
GPU = {"mem_used_mib": 7100, "mem_total_mib": 8192, "temp_c": 71, "util_pct": 97, "sm_mhz": 1650, "mem_mhz": 6800,
       "power_w": 180.5, "pstate": "P2", "throttle": "0x0000000000000000"}


def fictional_100():
    """練習用 50 組（架空）を 2 つ写し、番号を付け替えた 100 組。外す 11 組に、関係なし・わからない 10 組と関係あり 1 組を置く
    （数える 89 組が、言い過ぎの分母 28・見つける力の分母 61 になるように）。"""
    base = R3.load()
    rows = [dict(p) for p in base] + [{**p, "need_id": p["need_id"] + "x"} for p in base]
    neg = [p for p in rows if p["label"] in NEG]
    pos = [p for p in rows if p["label"] not in NEG]
    assert (len(neg), len(pos)) == (38, 62)
    first, rest = neg[:10] + pos[:1], neg[10:] + pos[1:]
    others = [f"T{i:03d}" for i in range(1, 200) if f"T{i:03d}" not in STAGE4][:len(rest)]
    for p, i in zip(first, STAGE4):
        p["id"] = i
    for p, i in zip(rest, others):
        p["id"] = i
    return sorted(first + rest, key=lambda p: p["id"])


def _put(local, pairs):
    path = os.path.join(local, "t94", "r3_test.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = json.dumps(pairs, ensure_ascii=False, indent=1).encode("utf-8")
    open(path, "wb").write(raw)
    return hashlib.sha256(raw).hexdigest()


def _mods(tmp_path, monkeypatch, sha=None, gpu=GPU):
    import run_t93
    import run_t94
    import score_t93
    import score_t94
    for mod in (run_t93, run_t94, score_t93, score_t94):
        monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
    for k in ("POX_T88_N_GPU_LAYERS", "POX_T88_PORT", "POX_T88_VERSION"):
        monkeypatch.delenv(k, raising=False)
    if sha:
        monkeypatch.setattr(run_t94, "TEST_SHA256", sha)
    monkeypatch.setattr(run_t94, "gpu_sample", lambda *a, **k: dict(gpu))
    return run_t93, run_t94, score_t94


def _texts():
    return [t for p in R3.load() for t in (p["need"], p["offer"]) if len(t) >= 8]


def _files(folder):
    return {n: hashlib.sha256(open(os.path.join(folder, n), "rb").read()).hexdigest() for n in sorted(os.listdir(folder))}


def _jsonl(path):
    return [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]


def _strip(x):
    """時間の数（回ごとに違う）を外した記録。"""
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k != "seconds"}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def _setup(tmp_path, monkeypatch, srv, pairs=None):
    """4 回目の記録を偽のサーバーで作り、試験用（架空の 100 組）を置く。"""
    sha = _put(str(tmp_path), pairs or fictional_100())
    run_t93, run_t94, score_t94 = _mods(tmp_path, monkeypatch, sha)
    url = f"http://127.0.0.1:{srv.server_port}"
    assert run_t93.main(["--url", url]) == 0
    return run_t94, score_t94, url


def test_t660_fake_llama_end_to_end(tmp_path, monkeypatch, capsys):
    srv = _serve()
    try:
        run_t94, score_t94, url = _setup(tmp_path, monkeypatch, srv)
        t93 = tmp_path / "t93" / "run"
        before = _files(t93)
        n93 = len(srv.bodies)
        capsys.readouterr()
        assert run_t94.main(["--url", url, "--check"]) == 0                       # 確かめだけ：AI に何も聞かない・何も書かない
        shown = capsys.readouterr().out
        assert len(srv.bodies) == n93 and not (tmp_path / "t94" / "run").exists()
        assert "合わない" not in shown and "確かめはすべて合いました" in shown and "求め 20・組 100（呼び出しは最大 120 回）" in shown
        assert run_t94.main(["--url", url]) == 0
        with pytest.raises(SystemExit):                                           # 1 回だけ
            run_t94.main(["--url", url])
        with pytest.raises(SystemExit):                                           # 流し終えたら続きもしない
            run_t94.main(["--url", url, "--resume"])
        assert score_t94.main([]) == 0
        assert score_t94.main(["--t93-times"]) == 0
    finally:
        srv.shutdown()
    assert _files(t93) == before                                                  # 4 回目の記録は書き換えない
    out = tmp_path / "t94" / "run"
    assert {"record.json", "calls.jsonl", "needs.jsonl", "pairs.jsonl", "results.json", "config.toml", "questions_config.toml"} <= set(os.listdir(out))
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    rec93 = json.load(open(t93 / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["version"] == "t94" and rec["version_key"].startswith("t94:") and rec["pairs"] == 100
    assert rec["t93_version_key"] == rec93["version_key"] and all(rec["same_as_t93"].values()) and len(rec["same_as_t93"]) == 11
    for k in ("questions_prompt_sha256", "questions", "decoding", "config_sha256", "questions_config_sha256"):
        assert rec[k] == rec93[k]
    for k in ("model", "engine", "server", "generation", "server_props"):
        assert rec["versions"][k] == rec93["versions"][k]
    assert rec["resumes"] == 0 and [s["kind"] for s in rec["segments"]] == ["start"] and rec["segments"][0]["state"] == "done"
    calls = _jsonl(out / "calls.jsonl")
    assert len(calls) == rec["calls"] == len(srv.bodies) - n93 and 100 <= len(calls) <= 120
    assert all(c["timings"]["prompt_ms"] == 5.0 and c["gpu"] == GPU and c["segment"] == 1 for c in calls)
    for b in srv.bodies[n93:]:                                                    # 送る中身は 4 回目と同じ
        assert b["chat_template_kwargs"] == {"enable_thinking": False} and b["cache_prompt"] is False and b["max_tokens"] == 1000
        assert (b["temperature"], b["top_k"], b["seed"]) == (0.0, 1, 0) and "reasoning_effort" not in b
    res = json.load(open(out / "results.json", encoding="utf-8"))
    assert [p["id"] for p in res["pairs"]] == [p["id"] for p in fictional_100()] and len(res["needs"]) == 20
    sc = json.load(open(tmp_path / "t94" / "score_t94.json", encoding="utf-8"))
    assert sc["result"] in ("合格", "不合格") and sc["brief"]["scored"] == 89 and (sc["brief"]["overclaim_of"], sc["brief"]["find_of"]) == (28, 61)
    assert sc["recorded"]["all_100"]["scored"] == 100 and sc["slow"]["with_timings"] == sc["slow"]["with_gpu"] == len(calls)
    assert len(sc["slow"]["blocks"]) == -(-len(calls) // 10) and sc["slow"]["blocks"][0]["temp_c_max"] == 71
    shown = capsys.readouterr().out
    body = json.dumps(sc, ensure_ascii=False)
    for t in _texts():                                                            # 文を出さない
        assert t not in body and t not in shown
    assert not re.search(r"T\d{3}", body) and not re.search(r"T\d{3}", shown)     # 組ごとの id（と札）を出さない
    assert '"ids"' not in body and "by_need" not in body
    assert "結果：" in shown and "| 言い過ぎ |" in shown and "遅くなった原因を見る記録" in shown
    assert "timings が残っていません（読む・出すの内訳は分からない）" in shown       # 4 回目の記録には timings が無い


def test_t661_resume_does_not_ask_again(tmp_path, monkeypatch, capsys):
    import t88_endpoint
    # 止めずに流した結果（比べるもと）
    a = tmp_path / "a"
    srv = _serve()
    try:
        run_t94, _, url = _setup(a, monkeypatch, srv)
        n = len(srv.bodies)
        assert run_t94.main(["--url", url]) == 0
        straight = len(srv.bodies) - n
    finally:
        srv.shutdown()
    want = json.load(open(a / "t94" / "run" / "results.json", encoding="utf-8"))
    # 途中で止めて、続きから流す
    b = tmp_path / "b"
    real = t88_endpoint.NemotronQuestionsEndpoint.complete
    stop = {"at": None, "i": 0}

    def complete(self, *x, **k):
        stop["i"] += 1
        if stop["at"] is not None and stop["i"] > stop["at"]:
            raise KeyboardInterrupt
        return real(self, *x, **k)
    srv = _serve()
    try:
        run_t94, score_t94, url = _setup(b, monkeypatch, srv)
        monkeypatch.setattr(t88_endpoint.NemotronQuestionsEndpoint, "complete", complete)
        n0 = len(srv.bodies)
        out = b / "t94" / "run"
        stop.update(at=7, i=0)
        with pytest.raises(KeyboardInterrupt):                                    # Ctrl+C
            run_t94.main(["--url", url])
        with pytest.raises(SystemExit):                                           # --resume が無ければ流さない
            run_t94.main(["--url", url])
        rec = json.load(open(out / "record.json", encoding="utf-8"))
        assert rec["state"] == "stopped" and rec["calls"] == 7 and not (out / "results.json").exists()
        sc = score_t94.score(str(out), str(b / "t94" / "r3_test.json"))
        assert sc["result"] == "決めない" and sc["brief"]["scored"] == 89
        stop.update(at=40, i=0)
        with pytest.raises(KeyboardInterrupt):                                    # 続きの途中でまた止まる
            run_t94.main(["--url", url, "--resume"])
        # 停電のように：状態は running のまま・組の最後の 1 行が残らなかった・呼び出しの記録の終わりが切れた
        rec = json.load(open(out / "record.json", encoding="utf-8"))
        rec["state"] = "running"
        json.dump(rec, open(out / "record.json", "w", encoding="utf-8"), ensure_ascii=False)
        lines = open(out / "pairs.jsonl", encoding="utf-8").read().splitlines(keepends=True)
        cut = max(i for i, x in enumerate(lines) if json.loads(x)["asked"])       # 聞いた組の記録が、終わりから消えた
        lost = json.loads(lines[cut])
        open(out / "pairs.jsonl", "w", encoding="utf-8").write("".join(lines[:cut]))
        with open(out / "calls.jsonl", "a", encoding="utf-8") as f:
            f.write('{"call": "架空の切れた行')
        stop.update(at=None, i=0)
        capsys.readouterr()
        assert run_t94.main(["--url", url, "--resume"]) == 0
        shown = capsys.readouterr().out
        sent = len(srv.bodies) - n0
    finally:
        srv.shutdown()
    orphan = [lost["call"]]
    assert sent == straight + len(orphan)                                         # 聞き直したのは、答えの記録が無かった 1 回だけ
    calls = _jsonl(out / "calls.jsonl")
    ids = [c["call"] for c in calls]
    assert len(ids) == straight + len(orphan) and len(set(ids)) == straight
    assert [i for i in set(ids) if ids.count(i) > 1] == orphan
    got = json.load(open(out / "results.json", encoding="utf-8"))
    assert _strip(got["pairs"]) == _strip(want["pairs"]) and _strip(got["needs"]) == _strip(want["needs"])
    assert got["counts"]["form_fail"] == want["counts"]["form_fail"]
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["resumes"] == 2 and [s["kind"] for s in rec["segments"]] == ["start", "resume", "resume"]
    assert [s["state"] for s in rec["segments"]] == ["stopped", "stopped", "done"] and all(s["at"] for s in rec["segments"])
    assert rec["segments"][2]["orphan_calls"] == orphan and rec["segments"][2]["repaired"] == {"calls.jsonl": len('{"call": "架空の切れた行'.encode("utf-8"))}
    assert (out / "calls.jsonl.partial").exists() and rec["active_seconds"] <= rec["t_end"]
    assert {c["segment"] for c in calls} == {1, 2, 3}
    assert "続きから流します（2 回目の続き" in shown and f"答えの記録が無かった呼び出し {len(orphan)}（そのうちサーバーが返事をしなかった 0）" in shown
    for t in _texts():
        assert t not in shown


def test_t662_checks_stop_before_asking(tmp_path, monkeypatch, capsys):
    srv = _serve()
    try:
        pairs = fictional_100()
        run_t94, _, url = _setup(tmp_path, monkeypatch, srv, pairs)
        n = len(srv.bodies)
        path = tmp_path / "t94" / "r3_test.json"

        def stops(argv=("--check",)):
            capsys.readouterr()
            with pytest.raises(SystemExit):
                run_t94.main(["--url", url, *argv])
            s = capsys.readouterr().out
            for t in _texts():
                assert t not in s
            return s
        # sha256 が決めた値と違う
        monkeypatch.setattr(run_t94, "TEST_SHA256", "0" * 64)
        assert "合わない  sha256" in stops() and "合わない  sha256" in stops(())
        # 欄が足りない・練習用に無い欄（欄の名前だけを出す）
        bad = [dict(p) for p in pairs]
        bad[3].pop("need_type")
        bad[5]["memo"] = "架空のメモの文はここに"
        monkeypatch.setattr(run_t94, "TEST_SHA256", _put(str(tmp_path), bad))
        s = stops()
        assert "足りない欄 need_type・練習用に無い欄 memo" in s and "架空のメモの文" not in s
        # 組の数
        monkeypatch.setattr(run_t94, "TEST_SHA256", _put(str(tmp_path), pairs[:99]))
        assert "合わない  組の数：99 組" in stops()
        # 数える組の札の数が違う（言い過ぎの分母・見つける力の分母）
        moved = [dict(p) for p in pairs]
        next(p for p in moved if p["id"] not in STAGE4 and p["label"] == "同じ")["label"] = "関係なし"
        monkeypatch.setattr(run_t94, "TEST_SHA256", _put(str(tmp_path), moved))
        assert "合わない  数える組：89 組・言い過ぎの分母 29・見つける力の分母 60" in stops()
        # 4 回目と設定が違う（テストの中だけで 4 回目の記録を変える）
        monkeypatch.setattr(run_t94, "TEST_SHA256", _put(str(tmp_path), pairs))
        p93 = tmp_path / "t93" / "run" / "record.json"
        keep = open(p93, "rb").read()
        rec93 = json.loads(keep)
        rec93["versions"]["generation"]["temperature"] = 0.5
        rec93["versions"]["server_props"]["chat_template_sha256"] = "1" * 64
        p93.write_text(json.dumps(rec93, ensure_ascii=False), encoding="utf-8")
        s = stops()
        assert "合わない  生成の設定：違う：temperature（4 回目 0.5・今 0.0）" in s and "合わない  チャットの型" in s
        assert "合う   モデル（sha256 を含む）：同じ" in s
        # 4 回目の記録が無い
        os.remove(p93)
        s = stops()
        assert "合わない  4 回目の記録：local/t93/run/record.json がありません" in s
        open(p93, "wb").write(keep)
        # ファイルが無い
        os.remove(path)
        assert "合わない  ファイル：local/t94/r3_test.json がありません（KAORU が置く）" in stops()
        _put(str(tmp_path), pairs)
        with pytest.raises(SystemExit):
            run_t94.main(["--url", url, "--check", "--resume"])
        with pytest.raises(SystemExit):                                           # 記録が無ければ続きは無い
            run_t94.main(["--url", url, "--resume"])
        assert len(srv.bodies) == n                                               # どの場合も AI には何も聞いていない
        assert not (tmp_path / "t94" / "run").exists()
    finally:
        srv.shutdown()
    # サーバーが返事をしない
    capsys.readouterr()
    with pytest.raises(SystemExit):
        run_t94.main(["--url", url, "--check"])
    assert "合わない  返事：ありません" in capsys.readouterr().out


def _b(over, find, done=True, scored=89, of=(28, 61)):
    return {"done": done, "state": "done", "pairs_done": 100, "pairs": 100, "scored": scored, "missing": 0, "overclaim": over,
            "overclaim_of": of[0], "find": find, "find_of": of[1], "calls": 120}


def test_t663_lines_gpu_times_readme(tmp_path, monkeypatch, capsys):
    import run_t94 as R
    import score_t94 as S
    V = (lambda b: S.verdict(b)[0])
    assert V(_b(2, 31)) == "合格" and V(_b(0, 61)) == "合格"                       # 境の値ちょうど
    assert V(_b(3, 31)) == "不合格" and V(_b(2, 30)) == "不合格" and V(_b(3, 30)) == "不合格"
    assert V(_b(0, 61, done=False)) == "決めない"
    for b in (_b(2, 31, scored=88), _b(2, 31, of=(27, 61)), _b(2, 31, of=(28, 62)), _b(2, 31, done=False, scored=90)):
        with pytest.raises(ValueError):                                           # 数える組が 89（28・61）でなければ止める
            S.verdict(b)
    assert S.LINES == {"overclaim_max": 2, "find_min": 31} and (R.SCORED, R.OF) == (89, {"overclaim": 28, "find": 61})
    assert R.TEST_SHA256 == "b943fbf30547e0d1df7f48026db570b39593f204d0bfb80525aae0fcc9de6e5f" and R.TEST_PAIRS == 100
    import t91_r3_score as SC
    assert len(SC.STAGE4_EXCLUDE) == 11 and SC.STAGE4_EXCLUDE == STAGE4
    # GPU の記録：nvidia-smi の 1 行を読む・足した項目が読めなければ基本の 6 つ・無ければ空

    class P:
        def __init__(self, code, out):
            self.returncode, self.stdout = code, out
    seen = []

    def full(cmd, **k):
        seen.append(cmd[1])
        return P(0, "7100, 8192, 71, 97, 1650, 6800, 180.50, P2, 0x0000000000000004\n")
    assert R.gpu_sample(full, {}) == {**GPU, "throttle": "0x0000000000000004"}

    def basic(cmd, **k):
        seen.append(cmd[1])
        return P(0, "7100, 8192, 71, [N/A], 1650, 6800\n") if cmd[1].count(",") == 5 else P(6, "")
    assert R.gpu_sample(basic, {}) == {"mem_used_mib": 7100, "mem_total_mib": 8192, "temp_c": 71, "util_pct": None, "sm_mhz": 1650, "mem_mhz": 6800}

    def missing(cmd, **k):
        raise FileNotFoundError
    c = {}
    assert R.gpu_sample(missing, c) == {} and c == {"missing": True} and R.gpu_sample(full, c) == {}
    # --t93-times：timings があれば 読む・出す・そのほか
    monkeypatch.setattr(S, "LOCAL", str(tmp_path))
    d = tmp_path / "t93" / "run"
    d.mkdir(parents=True)
    rows = [{"call": "N01.need", "t_send": 1.0, "t_end": 4.0, "timings": {"prompt_ms": 500.0, "predicted_ms": 2000.0}},
            {"call": "T001.pair", "t_send": 5.0, "t_end": 28.0, "timings": {"prompt_ms": 800.0, "predicted_ms": 21000.0}},
            {"call": "T002.pair", "t_send": 30.0, "t_end": 52.0}]
    (d / "calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    capsys.readouterr()
    assert S.main(["--t93-times"]) == 0
    s = capsys.readouterr().out
    assert "1：読む 0.5・出す 2.0・そのほか 0.5 秒" in s and "2：読む 0.8・出す 21.0・そのほか 1.2 秒" in s and "3：全体 22.0 秒（timings なし）" in s
    assert "N01" not in s and "T001" not in s
    # README の 5 回目：貼る順・ファイルを置く命令（元の場所を書き換える）・--check・--resume・stash に触らない
    readme = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = readme.split("## 5 回目（指示書94）", 1)[1].split("\n## ", 1)[0]
    main, rest = sec.split("### 途中で止まったとき", 1)
    cmds = [x.strip() for x in main.splitlines() if x.startswith("   ") and not x.strip().startswith("```") and x.strip()]
    assert cmds == ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline",
                    "New-Item -ItemType Directory -Force local\\t94 | Out-Null",
                    'Copy-Item "$HOME\\Downloads\\r3_test.json" local\\t94\\r3_test.json',
                    "cd scripts\\experiments\\t88_nemotron_pc", "py start_server.py", "py check_server.py --t93",
                    "py run_t94.py --check", "py run_t94.py", "py score_t94.py", "py score_t94.py --t93-times", "docker stop pox-t88"]
    again = [x.strip() for x in rest.split("```powershell", 1)[1].split("```", 1)[0].splitlines() if x.strip()]
    assert again == ["cd $HOME\\pox-t88\\scripts\\experiments\\t88_nemotron_pc", "py start_server.py", "py check_server.py --t93",
                     "py run_t94.py --resume"]
    assert "stash" in main and not any(c.startswith("git stash") for c in cmds + again)
    assert "書き換えてから貼る" in main and "local/t88/input.json" in sec and "要りません" in sec and "b943fbf3" in sec
    # run_t94 は KAORU×PA の入力を読まない
    src = open(os.path.join(EXP, "run_t94.py"), encoding="utf-8").read()
    assert "fetch_input" not in src and 'input.json"' not in src and "t88/input" not in src


class DropLlama(FakeLlama):
    """偽の llama-server：決めた番目の POST で、答えずに接続を断つ（落ちた・返事をしないサーバーの代わり）。"""

    def do_POST(self):
        i = self.server.posts
        self.server.posts += 1
        if i in self.server.drop:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.close_connection = True
            return
        return super().do_POST()


def _serve_drop(drop, inject=None):
    import threading
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), DropLlama)
    srv.daemon_threads, srv.bodies, srv.inject, srv.posts, srv.drop = True, [], dict(inject or {}), 0, set(drop)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_t664_server_down_stops_and_resumes(tmp_path, monkeypatch, capsys):
    def straight(folder, ln=None):
        srv = _serve_drop(())
        try:
            run_t94, _, url = _setup(folder, monkeypatch, srv)
            if ln is not None:
                srv.inject = {len(srv.bodies) + ln: "length"}
            assert run_t94.main(["--url", url]) == 0
        finally:
            srv.shutdown()
        return folder / "t94" / "run"
    order = [c["call"] for c in _jsonl(straight(tmp_path / "a0") / "calls.jsonl")]             # 呼び出しの並び
    nd = next(i for i, c in enumerate(order) if c.endswith(".need") and i > 0)                 # 求めのとき
    pr = next(i for i, c in enumerate(order) if c.endswith(".pair") and i > nd + 3)             # 組のとき
    ln = next(i for i, c in enumerate(order) if c.endswith(".pair") and i > pr + 3)             # 上限で止まる答え（組なので後の並びは同じ）
    # 止めずに流した結果（比べるもと）：上限で止まる答えを 1 回入れる
    want = json.load(open(straight(tmp_path / "a", ln) / "results.json", encoding="utf-8"))
    # 流し直す：nd 番目で断つ → 続き → pr 番目で 2 回続けて断つ → 続き → 続き
    b = tmp_path / "b"
    srv = _serve_drop(())
    try:
        run_t94, score_t94, url = _setup(b, monkeypatch, srv)
        base = srv.posts
        srv.drop = {base + nd, base + 1 + pr, base + 2 + pr}
        srv.inject = {len(srv.bodies) + ln: "length"}
        out = b / "t94" / "run"
        capsys.readouterr()
        with pytest.raises(SystemExit):                                           # 求めのときに落ちた
            run_t94.main(["--url", url])
        shown = capsys.readouterr().out
        rec = json.load(open(out / "record.json", encoding="utf-8"))
        assert rec["state"] == "error" and rec["error"] == "server" and not (out / "results.json").exists()
        assert "サーバーが返事をしませんでした。start_server.py で起動し直し、--resume で続けてください" in shown and "2 回続けて止まったら" in shown
        calls = _jsonl(out / "calls.jsonl")
        assert len(calls) == nd + 1 and calls[-1]["call"] == order[nd] and calls[-1]["error"]
        assert order[nd][:-5] not in {d["need_id"] for d in _jsonl(out / "needs.jsonl")}          # その答えは記録しない
        assert rec["segments"][0]["server_error"]["call"] == order[nd]
        sc = score_t94.score(str(out), str(b / "t94" / "r3_test.json"))
        assert sc["result"] == "決めない"
        with pytest.raises(SystemExit):                                           # done ではないので、--resume が無ければ流さない
            run_t94.main(["--url", url])
        with pytest.raises(SystemExit):                                           # 組のときに落ちた
            run_t94.main(["--url", url, "--resume"])
        shown = capsys.readouterr().out
        assert "サーバーが返事をしなかった 1" in shown
        assert order[pr][:-5] not in {p["id"] for p in _jsonl(out / "pairs.jsonl")}
        with pytest.raises(SystemExit):                                           # 同じ組で 2 回続けて
            run_t94.main(["--url", url, "--resume"])
        shown = capsys.readouterr().out
        assert f"同じ呼び出し（{order[pr]}）が、続きから流しても 2 回続けて返事をしませんでした" in shown
        assert json.load(open(out / "record.json", encoding="utf-8"))["server_error_twice"] == order[pr]
        assert run_t94.main(["--url", url, "--resume"]) == 0                      # サーバーが戻れば最後まで
        sent = srv.posts - base
    finally:
        srv.shutdown()
    assert sent == len(order) + 3                                                 # 聞き直したのは、断たれた 3 回だけ
    got = json.load(open(out / "results.json", encoding="utf-8"))
    assert _strip(got["pairs"]) == _strip(want["pairs"]) and _strip(got["needs"]) == _strip(want["needs"])
    assert got["counts"] == want["counts"] and got["counts"]["form_fail_by"]["length"] == 1
    calls = _jsonl(out / "calls.jsonl")
    errs = [c["call"] for c in calls if c.get("error")]
    assert errs == [order[nd], order[pr], order[pr]]
    ok = [c["call"] for c in calls if not c.get("error")]
    assert ok == order and [c["call"] for c in calls if c["finish_reason"] == "length"] == [order[ln]]   # 上限で止まった答えは聞き直さない
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["resumes"] == 3 and [s["state"] for s in rec["segments"]] == ["error", "error", "error", "done"]
    assert [s.get("orphan_calls") for s in rec["segments"][1:]] == [[order[nd]], [order[pr]], [order[pr], order[pr]]]
