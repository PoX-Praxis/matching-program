"""指示書91 追補2 — 予備の 1 回（順3）の準備：質問の段の上限・r3 の流し方・記録と採点・ジョブの準備。テスト 642〜648。
r3 の練習用（架空の文だけ）と偽の推論先・偽の vLLM だけを使う。モデルは走らせない。ジョブは起こさない（偽の Jobs の口だけ）。

642 r3 の練習用：sha256 固定・50 組・id・欄。試験用（r3_test.json）は置かない。段階 4 の外す id は練習用に無い
643 AI に送る文：label・need_type・need_condition・offer_field・decided_by・condition_flag・reference を入れない（値を目印に替えても、
    送る文は一字も変わらず、目印はどこにも出ない）。一文と見る部分は文の全体
644 r3 の流し方：求めの質問は need_id ごとに 1 回・種類を機械で決めるものは N3 だけ・組の質問は explain-v10 と同じ関数・先に外す・
    条件の印・記録（答え・語句・考えた文・2 つのラベル・印・理由・token・時間）
645 質問の段の上限 4,000（選ぶ段は 30,000 のまま）。上限で止まれば形の失敗。設定の確かめ・版の鍵
646 ジョブの準備：渡す一覧（質問のプロンプト・設定・r3 の練習用）・explain-v10 の設定のまま（入れ物・起動の引数）・55 分で止める・
    割り当て待ち 2 時間・KAORU の許可の引数が無ければ動かない・1 回だけ・起動の前に記録を書く・待つ側の取り消し
647 偽の vLLM でジョブの中身（bash）を最後まで通す：記録のファイル・送った体（上限 4,000・スキーマ・strict・温度 0・seed 0）・
    vLLM のログ・形の失敗をわざと入れる
648 採点：数え方（言い過ぎ・見つける力・強めすぎた・種類・印）・組の一覧と外す id を受け取る
649 採点の直し（KAORU の決定 2026-12-28）：言い過ぎは正解が関係なし・わからないの組を合わせて数える／練習用では T006・T012・T045 を
    参考にし、除いた数と全部の数を両方出す／stage4 の外す id は 11 組
"""
import hashlib
import json
import os
import socket
import subprocess
import sys
from datetime import date

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import explanation as X  # noqa: E402
import t91_fake as FK  # noqa: E402
import t91_r3_score as SC  # noqa: E402
from explain_pipeline import hf_job as HJOB  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402

R3_SHA = "c94ae6543d8d5ba6d386468406a982dc0494522b7c38a16b985a9fe195483822"
KEYS = {"id", "need_id", "need", "need_source", "need_type", "need_condition", "offer", "offer_field", "label", "decided_by",
        "condition_flag", "reference", "definition"}


def _cfg():
    return RT.load(env={}, version="explain-v10")


def test_t642_r3_practice_file_fixed():
    path = os.path.join(ROOT, "data", "explanation_bench", "r3", "r3_practice.json")
    assert R3.FILE == path and R3.SHA256 == R3_SHA
    assert hashlib.sha256(open(path, "rb").read()).hexdigest() == R3_SHA
    pairs = R3.load()
    assert len(pairs) == 50 and [p["id"] for p in pairs] == [f"T{i:03d}" for i in range(1, 51)]
    assert all(set(p) == KEYS for p in pairs) and {p["definition"] for p in pairs} == {"v1.1"}
    assert len({p["need_id"] for p in pairs}) == 10 and set(R3.HIDDEN) < KEYS
    assert not set(SC.STAGE4_EXCLUDE) & {p["id"] for p in pairs}
    found = [os.path.join(d, f) for d, _, fs in os.walk(ROOT) if ".git" not in d for f in fs if f.startswith("r3_test")]
    assert found == []                                                           # 試験用は置かない（追補2 §2）
    with pytest.raises(ValueError):                                              # 練習用は sha256 を確かめる
        orig = R3.FILE
        try:
            R3.FILE = os.path.join(ROOT, "data", "explanation_bench", "v2", "v2_labels.json")
            R3.load()
        finally:
            R3.FILE = orig


def _run(pairs, inject=None, max_tokens=4000):
    ep = FK.FakeQ(inject, keep_prompts=True)
    res = R3.run(pairs, ep, max_tokens, origin=0.0, clock=lambda: 0.0)
    return ep, res


def test_t643_hidden_fields_never_sent():
    pairs = R3.load()
    ep, _res = _run(pairs)
    masked = [{**p, **{k: f"＃隠し{k}{p['id']}＃" for k in R3.HIDDEN}} for p in pairs]
    ep2, _ = _run(masked)
    assert ep2.prompts == ep.prompts                                             # 送らない欄を替えても、送る文は一字も同じ
    assert not any("＃隠し" in t for t in ep2.prompts)
    for p in pairs:                                                              # 一文と見る部分は文の全体（節に切らない）
        assert any(f"文の全体：「{p['need']}」\n見る部分：「{p['need']}」" in t for t in ep.prompts if t.startswith(QS.sections()["NEED"][:10]))
    pair_prompts = [t for t in ep.prompts if FK.parse_prompt(t)["stage"] == "pair"]
    for t in pair_prompts:
        d = FK.parse_prompt(t)
        assert d["need_part"] == d["need_sentence"] and d["part"] == d["sentence"]
        assert d["sentence"] in {p["offer"] for p in pairs}
    assert all(c["stage"] in ("need", "pair") for c in ep.calls)


def test_t644_r3_flow_records():
    pairs = R3.load()
    ep, res = _run(pairs)
    mk = {p["need_id"]: R3.machine_kind(p) for p in pairs}
    assert {k: v for k, v in mk.items() if v} == {"N01": "関心", "N04": "行い", "N08": "関心", "N09": "関心"}
    assert len(res["needs"]) == 10 and sum(1 for c in ep.calls if c["schema"] == "q_need_n3") == 4
    assert sum(1 for c in ep.calls if c["schema"] == "q_need") == 6
    # 求めの質問は need_id ごとに 1 回（はじめて出てきたとき）
    needs_order = [c["schema"].startswith("q_need") for c in ep.calls]
    assert sum(needs_order) == 10
    by = {p["id"]: p for p in res["pairs"]}
    assert len(by) == 50
    # 先に外す：T021（相手が「関心があります」で終わる・求めは物）は、種類がわかれば聞かずに関係なし
    t21 = by["T021"]
    assert not t21["asked"] and (t21["detail_model"] == "先に外す（関心がある）" or t21["reason"] == "求めの種類")
    for p in res["pairs"]:
        for k in ("answers", "quotes", "reasoning", "label_model", "label", "condition_flag_model", "condition_flag", "reason", "prompt_tokens",
                  "completion_tokens", "seconds", "need_answers", "machine_kind", "held"):
            assert k in p
        if p["asked"]:
            assert p["reasoning"] == "質問に答えた。" and p["quotes"] is not None and p["completion_tokens"] > 0
        assert p["label"] in QS.LINKS and p["condition_flag"] in QS.CONDITION_FLAGS
        assert p["held"] == QS.HOLD.get(p["condition_flag"])
    assert res["counts"]["sent"] == len(ep.calls) == 10 + sum(1 for p in res["pairs"] if p["asked"])
    assert {c["max_tokens"] for c in ep.calls} == {4000}
    # 同じ関数：explain-v10 の ask_pair と同じ答えから同じラベル（ここでは記録の形が同じこと）
    assert set(QS.new_pair(id="x", need_id="y")) <= set(res["pairs"][0])
    # 送った文（呼び出しごと）を残す
    _ep, res2 = _run(pairs)
    assert [c["prompt_sha256"] for c in res2["calls"]] == [hashlib.sha256(t.encode()).hexdigest() for t in ep.prompts]


def test_t645_question_max_tokens():
    cfg = _cfg()
    assert RT.question_max_tokens(cfg) == 4000 and int(cfg["generation"]["max_tokens"]) == 30000
    for v in ("explain-v06", "explain-v07", "explain-v08", "explain-v09", "p81"):
        assert RT.question_max_tokens(RT.load(env={}, version=v)) is None
    keys = {v: RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) for v in RT.VERSIONS}
    assert keys["explain-v10"].startswith("explain-v10:23e307a5")                # 追補1（q91-v2）・追補2（上限 4,000）の後の鍵
    assert keys["explain-v07"].startswith("explain-v07:331fa7d5") and keys["explain-v09"].startswith("explain-v09:7256a09c")
    assert RT.version_record(cfg, "hf_jobs")["questions"]["max_tokens"] == 4000
    bad = json.loads(json.dumps({k: v for k, v in RT.load(env={}, version="explain-v09").items() if not k.startswith("_")}))
    bad["pipeline"]["question_max_tokens"] = 4000
    with pytest.raises(ValueError):
        RT.questions(bad)
    # 流れの中：質問の段は 4,000、選ぶ段は 30,000
    ep = FK.FakeQ()
    RN.run_pair(SY.all_pairs()["synL"], ep, max_tokens=int(cfg["generation"]["max_tokens"]), cells=RT.cells(cfg),
                label_sha=cfg["prompts"]["label_sha256"], select_sha=cfg["prompts"]["select_sha256"],
                strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg), questions=True,
                question_max_tokens=RT.question_max_tokens(cfg))
    assert {c["max_tokens"] for c in ep.calls if c["stage"] != "select"} == {4000}
    assert {c["max_tokens"] for c in ep.calls if c["stage"] == "select"} == {30000}
    # 本番の make_pair も設定の上限を渡す
    src = open(os.path.join(ROOT, "src", "explain_service.py"), encoding="utf-8").read()
    assert "question_max_tokens=RT.question_max_tokens(cfg)" in src
    # 上限で止まった答えは形の失敗（length）
    ep3, res3 = _run(R3.load()[:5], inject=lambda i, p, s: "length" if i == 1 else None)
    assert res3["counts"]["form_fail_by"]["length"] == 1 and res3["pairs"][0]["fail"] == "length"
    assert res3["pairs"][0]["label"] == "unclear" and res3["pairs"][0]["reason"] == "形の失敗"


class FakeJobs:
    """偽の Jobs の口（起こさない）。呼ばれたことだけを残す。"""

    def __init__(self, stages=()):
        self.calls, self.stages = [], list(stages)

    def sync_bucket(self, **k):
        self.calls.append(("sync", k["dest"]))

    def run_job(self, **k):
        self.calls.append(("run", k))

        class J:
            id = "job-fake"
        return J()

    def inspect_job(self, job_id):
        st = self.stages.pop(0) if len(self.stages) > 1 else self.stages[0]

        class S:
            stage = st

        class J:
            status = S()
        return J()

    def fetch_job_logs(self, job_id):
        return ["[kp] r3 start", "ほかの行"]

    def cancel_job(self, job_id):
        self.calls.append(("cancel", job_id))
        self.stages = ["CANCELED"]


def test_t646_job_prep(tmp_path):
    cfg = _cfg()
    want = {os.path.join("docs", "prompts", "explanation_questions_v0.1.txt"), os.path.join("docs", "prompts", "explanation_select_v0.5.txt"),
            os.path.join("config", "explain_v10.toml"), os.path.join("data", "explanation_bench", "r3", "r3_practice.json"),
            os.path.join("scripts", "explain_pipeline", "r3.py"), os.path.join("scripts", "explain_pipeline", "r3_main.py"),
            os.path.join("scripts", "explain_pipeline", "questions.py"), os.path.join("scripts", "explain_pipeline", "runtime.py"),
            os.path.join("scripts", "explain_pipeline", "hfjobs.py")}
    assert want <= set(HJOB.R3_CODE)
    assert {os.path.join("docs", "prompts", "explanation_questions_v0.1.txt"), os.path.join("docs", "prompts", "explanation_select_v0.5.txt")} <= set(HJOB.CODE)
    assert not any(x.startswith("local") or "input.json" in x for x in HJOB.R3_CODE)          # KAORU×PA は流さない
    files = HJOB.r3_bundle(str(tmp_path / "b"))
    assert {os.path.join("code", w) for w in want} <= set(files)
    s = HJOB.r3_spec(cfg)
    assert s["image"] == cfg["engine"]["image"] and "@sha256:" in s["image"] and s["flavor"] == "h200"
    assert s["timeout"] == "3h" and s["scheduling_timeout"] == 7200 and s["name"] == "pox-t91-r3"
    sh = s["command"][2]
    for part in ("timeout -k 30 3300 bash", "VLLM_BATCH_INVARIANT=1 vllm serve openai/gpt-oss-120b", "--max-num-seqs 1",
                 "--no-enable-prefix-caching", "--max-model-len 40960", "--seed 0", 'v == "0.33.0"', "r3_main.py", "nvidia-smi >",
                 "vllm.log", "/work/private-t91r3/code"):
        assert part in sh, part
    assert HJOB.r3_max_cost(cfg) == 4.583
    # 許可の引数
    for argv in ([], ["r3-launch"], ["r3-launch", "--kaoru-permitted"], ["r3-launch", "--kaoru-permitted", "12/28"],
                 ["r3-launch", "--kaoru-permitted", "2099-01-01"]):
        with pytest.raises(SystemExit):
            HJOB.r3_permission(argv, today=date(2026, 12, 28))
    assert HJOB.r3_permission(["r3-launch", "--kaoru-permitted", "2026-12-28"], today=date(2026, 12, 28)) == "2026-12-28"
    # 起動：許可が無ければ口を呼ばない／あれば起動の前に記録を書く／2 回目は起こさない
    api = FakeJobs()
    mark = str(tmp_path / "mark" / "launch.json")
    with pytest.raises(SystemExit):
        HJOB.r3_launch(["r3-launch"], api=api, bucket="ns/bkt", mark=mark, bundle_dir=str(tmp_path / "b2"))
    assert api.calls == [] and not os.path.exists(mark)
    seen = {}
    real_run = api.run_job

    def run_job(**k):
        seen["mark_before_run"] = os.path.exists(mark)
        return real_run(**k)
    api.run_job = run_job
    rec = HJOB.r3_launch(["r3-launch", "--kaoru-permitted", "2026-12-27"], api=api, bucket="ns/bkt", mark=mark, bundle_dir=str(tmp_path / "b2"))
    assert seen["mark_before_run"] and rec["job_id"] == "job-fake" and rec["kaoru_permitted"] == "2026-12-27"
    assert json.load(open(mark, encoding="utf-8"))["job_id"] == "job-fake"
    kinds = [c[0] for c in api.calls]
    assert kinds == ["sync", "run"] and api.calls[0][1] == "hf://buckets/ns/bkt/private-t91r3"
    run = api.calls[1][1]
    assert [v["mount_path"] for v in run["volumes"]] == ["/work", "/out"] and run["volumes"][0]["read_only"] is True
    assert run["volumes"][1]["path"] == "out/pox-t91-r3" and run["image"] == cfg["engine"]["image"]
    with pytest.raises(SystemExit):
        HJOB.r3_launch(["r3-launch", "--kaoru-permitted", "2026-12-27"], api=FakeJobs(), bucket="ns/bkt", mark=mark,
                       bundle_dir=str(tmp_path / "b3"))
    # 待つ側の取り消し：割り当て待ちが 2 時間を超えたら・動き出してから上限＋5 分を超えたら
    t = {"now": 0.0}
    clock = (lambda: t["now"])

    def sleep(s):
        t["now"] += 600
    api2 = FakeJobs(["SCHEDULING"])
    out = []
    r = HJOB.r3_watch("job-fake", api2, cfg, clock=clock, sleep=sleep, out=lambda *a: out.append(" ".join(map(str, a))))
    assert ("cancel", "job-fake") in api2.calls and r["stage"] == "CANCELED" and r["running_seconds"] == 0.0
    assert any("割り当て待ち" in x for x in out) and any(x.startswith("log: [kp]") for x in out) and not any("ほかの行" in x for x in out)
    t["now"] = 0.0
    api3 = FakeJobs(["RUNNING"])
    r = HJOB.r3_watch("job-fake", api3, cfg, clock=clock, sleep=sleep, out=lambda *a: None)
    assert ("cancel", "job-fake") in api3.calls and r["running_seconds"] > 3300
    t["now"] = 0.0
    api4 = FakeJobs(["SCHEDULING", "RUNNING", "COMPLETED"])
    r = HJOB.r3_watch("job-fake", api4, cfg, clock=clock, sleep=sleep, out=lambda *a: None)
    assert r["stage"] == "COMPLETED" and not any(c[0] == "cancel" for c in api4.calls)
    # 命令の口：許可が無ければ止まる（Jobs の口には触れない）
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "explain_pipeline", "hf_job.py"), "r3-launch"], capture_output=True, text=True)
    assert p.returncode != 0 and "--kaoru-permitted" in p.stderr


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _job(tmp_path, inject=""):
    work, out, tmp = tmp_path / "work", tmp_path / "out", tmp_path / "tmp"
    for d in (work, out, tmp):
        d.mkdir()
    HJOB.r3_bundle(str(work / HJOB.R3_PREFIX))
    port = _free_port()
    serve = f"{sys.executable} {os.path.join(ROOT, 'tests', 't91_fake_vllm.py')} --port {port}" + (f" --inject {inject}" if inject else "")
    sh = HJOB.r3_job_script(_cfg(), work=str(work), out=str(out), tmp=str(tmp), python=sys.executable, check_version=False, port=port,
                            serve=serve)
    p = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, timeout=300, cwd=str(tmp))
    return p, out


def test_t647_job_contents_on_fake_vllm(tmp_path):
    p, out = _job(tmp_path, inject="length:3,json:7,value:12")
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]
    assert "[kp] done" in p.stdout and "[kp] rc 0" in p.stdout
    names = set(os.listdir(out))
    assert {"calls.jsonl", "needs.jsonl", "pairs.jsonl", "results.json", "record.json", "config.toml", "vllm.log", "vllm_log.json",
            "nvidia_smi.txt", "nvidia_smi_end.txt", "gpu.csv"} <= names
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["version"] == "explain-v10" and rec["version_key"].startswith("explain-v10:23e307a5")
    assert rec["image"].endswith("d825baf9ce4b1b6bfc5ecc7b79880c7e6748c65a72d697ce3d47607aafa84c6e") and rec["pairs_sha256"] == R3_SHA
    assert rec["decoding"] == {"temperature": 0, "top_p": 1, "seed": 0, "reasoning_effort": "medium", "max_tokens_questions": 4000}
    assert "--max-num-seqs" in rec["serve_args"] and rec["config_sha256"]
    assert open(out / "config.toml", "rb").read() == open(os.path.join(ROOT, "config", "explain_v10.toml"), "rb").read()
    calls = [json.loads(x) for x in open(out / "calls.jsonl", encoding="utf-8")]
    res = json.load(open(out / "results.json", encoding="utf-8"))
    assert len(res["pairs"]) == 50 and len(calls) == res["counts"]["sent"] and all(c["prompt"] and c["prompt_sha256"] for c in calls)
    assert res["counts"]["form_fail_by"] == {"error": 0, "length": 1, "json": 1, "missing": 0, "value": 1}
    assert res["counts"]["ok"] is True                                            # 3 / 49 は 1 割以下
    # 偽の vLLM が受け取った体（vLLM のログに数だけ）
    reqs = [json.loads(x.split("\t", 1)[1]) for x in open(out / "vllm.log", encoding="utf-8") if "fake_request" in x]
    assert len(reqs) == len(calls)
    assert {(r["max_tokens"], r["strict"], r["temperature"], r["seed"], r["reasoning_effort"]) for r in reqs} == {(4000, True, 0, 0, "medium")}
    assert {r["schema"] for r in reqs} <= set(QS.SCHEMAS)
    vl = json.load(open(out / "vllm_log.json", encoding="utf-8"))
    assert vl["throughput_lines"] > 0 and "api_startup_complete" in vl["startup"]
    # 採点が読める（外す id は練習用に無い）
    sc = SC.score(str(out), exclude=SC.exclude_ids("stage4"))
    assert sc["summary"]["form_fail"]["n"] == 3 and sc["summary"]["finish_length"] == 1
    assert sc["reference_all"]["scored"] == 50 and sc["reference_all"]["exclude_not_found"] == sorted(SC.STAGE4_EXCLUDE)
    assert sc["reference"]["scored"] == 47 and sc["aside"] == ["T006", "T012", "T045"]
    # 途中で止まったとき（results.json が無い）も、そこまでを読める
    os.remove(out / "results.json")
    sc2 = SC.score(str(out))
    assert sc2["pairs_done"] == 50 and sc2["summary"]["form_fail"]["n"] == 3
    # 2 回目は書かない（作り直さない）
    q = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "explain_pipeline", "r3_main.py"), "--out", str(out), "--base-url",
                        "http://127.0.0.1:9"], capture_output=True, text=True)
    assert q.returncode != 0 and "作り直さない" in q.stderr


def test_t648_scoring_definitions():
    gold = [{"id": f"G{i}", "need_id": "N1" if i < 5 else "N2", "need_type": "行い" if i < 5 else "物", "label": lab,
             "condition_flag": "違う" if i == 0 else "なし"}
            for i, lab in enumerate(["同じ", "一部", "補う", "関係なし", "関係なし", "同じ領域の行い", "わからない", "同じ関心"])]
    got = ["same_kind", "same_kind", "relational", "partial", "irrelevant", "same_interest", "same_kind", "unclear"]
    pairs = [{"id": g["id"], "label_model": lab, "label": "unclear" if g["id"] == "G1" else lab, "condition_flag_model": "違う" if i == 0 else "なし",
              "condition_flag": "なし", "kind_raw": "行い" if i < 5 else "物など", "kind": "行い" if i < 5 else "物など", "machine_kind": None}
             for i, (g, lab) in enumerate(zip(gold, got))]
    needs = {"N1": {"kind_raw": "行い", "kind": "行い", "machine_kind": None}, "N2": {"kind_raw": "両方", "kind": "物など", "machine_kind": None}}
    r = SC.reference(gold, pairs, needs)
    m = r["metrics_raw"]
    assert m["overclaim"] == {"n": 2, "of": 3, "share": 0.6667, "ids": ["G3", "G6"],          # 関係なしに 一部・わからないに 同じ
                              "by_gold": {"関係なし": {"n": 1, "of": 2}, "わからない": {"n": 1, "of": 1}}}
    assert m["find"]["n"] == 4 and m["find"]["of"] == 5                                     # G0・G1・G2・G5（G7 は わからない）
    assert m["find_direct"] == {"n": 1, "of": 2} and m["find_other"] == {"n": 3, "of": 3}
    assert m["strengthened"] == {"n": 1, "ids": ["G1"]} and m["strengthened_field_to_interest"] == {"n": 1, "ids": ["G5"]}
    assert r["metrics_checked"]["find"]["n"] == 3 and r["metrics_checked"]["strengthened"]["n"] == 0
    assert r["table_raw"]["わからない"] == {"同じ": 1} and r["gold_counts"]["関係なし"] == 2
    assert r["need_kind"]["asked"] == 2 and r["need_kind"]["raw_hit"] == 1 and r["need_kind"]["checked_hit"] == 2   # 物 → 物など
    assert r["condition_flag"]["hit_model"] == 8 and r["condition_flag"]["hit_checked"] == 7
    # 外す id と、答えの無い組
    r2 = SC.reference(gold, pairs[:-1], needs, exclude=("G3", "T080"))
    assert r2["scored"] == 7 and r2["excluded"] == ["G3"] and r2["exclude_not_found"] == ["T080"] and r2["missing"] == ["G7"]
    assert r2["metrics_raw"]["overclaim"]["n"] == 1 and r2["metrics_raw"]["overclaim"]["ids"] == ["G6"]
    assert r2["table_raw"]["同じ関心"] == {"答えなし": 1}
    assert SC.exclude_ids("A1, B2") == ("A1", "B2")


def _fake_run(folder, labels):
    """採点だけを試す記録（r3_main の出力の形・labels：{id: (AI の答えのまま, 確かめの後)}）。"""
    os.makedirs(folder, exist_ok=True)
    pairs = [{"id": p["id"], "need_id": p["need_id"], "asked": True, "label_model": labels.get(p["id"], ("irrelevant",) * 2)[0],
              "label": labels.get(p["id"], ("irrelevant",) * 2)[1], "condition_flag_model": "なし", "condition_flag": "なし",
              "kind_raw": "行い", "kind": "行い", "machine_kind": None, "answers": {}, "demoted": {}} for p in R3.load()]
    json.dump({"pairs": pairs, "needs": {}, "counts": {}}, open(os.path.join(folder, "results.json"), "w", encoding="utf-8"))
    return folder


def test_t649_scoring_decisions_2026_12_28(tmp_path):
    gold = {p["id"]: p["label"] for p in R3.load()}
    # 1. 言い過ぎ：正解が関係なし（15）・わからない（4）を合わせた 19 組が分母
    folder = _fake_run(str(tmp_path / "a"), {i: ("same_kind", "irrelevant") for i, g in gold.items() if g in ("関係なし", "わからない")})
    sc = SC.score(folder, aside="none")
    m = sc["reference"]["metrics_raw"]["overclaim"]
    assert (m["n"], m["of"]) == (19, 19) and m["by_gold"] == {"関係なし": {"n": 15, "of": 15}, "わからない": {"n": 4, "of": 4}}
    assert sc["reference"]["metrics_checked"]["overclaim"]["n"] == 0 and sc["aside"] == [] and sc["reference"]["scored"] == 50
    # 2. 練習用の参考の組：T006（一部）・T012（わからない）・T045（関係なし）。除いた数と全部の数の両方
    assert SC.PRACTICE_ASIDE == ("T006", "T012", "T045") and [gold[i] for i in SC.PRACTICE_ASIDE] == ["一部", "わからない", "関係なし"]
    folder = _fake_run(str(tmp_path / "b"), {"T006": ("same_kind",) * 2, "T012": ("same_kind",) * 2, "T045": ("partial",) * 2})
    sc = SC.score(folder)
    assert sc["aside"] == ["T006", "T012", "T045"] and sc["reference"]["aside"] == ["T006", "T012", "T045"]
    assert sc["reference"]["scored"] == 47 and sc["reference_all"]["scored"] == 50
    assert sc["reference"]["metrics_raw"]["overclaim"]["n"] == 0 and sc["reference_all"]["metrics_raw"]["overclaim"]["n"] == 2
    assert sc["reference"]["metrics_raw"]["overclaim"]["of"] == 17 and sc["reference_all"]["metrics_raw"]["overclaim"]["of"] == 19
    assert sc["reference"]["metrics_raw"]["find"]["of"] == 30 and sc["reference_all"]["metrics_raw"]["find"]["of"] == 31
    assert sc["reference_all"]["metrics_raw"]["find"]["n"] == 1 and sc["reference_all"]["metrics_raw"]["strengthened"]["ids"] == ["T006"]
    assert SC.aside_ids(None) == SC.PRACTICE_ASIDE and SC.aside_ids(None, "other.json") == () and SC.aside_ids("none") == ()
    assert SC.aside_ids("T001, T002") == ("T001", "T002")
    said = []
    SC.show(sc, say=said.append)
    assert any("除いた数" in x and "47 組" in x for x in said) and any("全部の数" in x and "50 組" in x for x in said)
    # 3. stage4 の外す id は 11 組（練習用には無い）
    assert SC.exclude_ids("stage4") == ("T054", "T069", "T072", "T080", "T088", "T094", "T095", "T099", "T108", "T114", "T142")
    assert not hasattr(R3, "STAGE4_EXCLUDE")
    sc = SC.score(folder, exclude=SC.exclude_ids("stage4"))
    assert sc["reference_all"]["exclude_not_found"] == sorted(SC.STAGE4_EXCLUDE) and sc["reference_all"]["scored"] == 50
    # 命令の形でも同じ
    out = tmp_path / "s.json"
    assert SC.main(["--run", folder, "--exclude", "stage4", "--json", str(out)]) == 0
    assert json.load(open(out, encoding="utf-8"))["aside"] == ["T006", "T012", "T045"]
    assert SC.main(["--run", folder, "--aside", "none", "--json", str(out)]) == 0
    assert json.load(open(out, encoding="utf-8"))["reference"]["scored"] == 50
