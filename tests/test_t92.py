"""指示書92 順1 — 質問 v0.2・explain-v11／explain-v11-low・下見の 2 回目の準備・採点を並べる。テスト 650〜656。
架空の文と偽の推論先・偽の vLLM だけを使う。モデルは走らせない。ジョブは起こさない（偽の Jobs の口だけ）。

650 質問 v0.2 のファイル：sha256 固定・直した節は指示書92 の文と一字同じ・求めの例・行いの例の 1 行・書いていない節は v0.1 と一字同じ
651 質問の文の組み立て：N3 だけのときは v0.1 と一字同じ（例を足さない）・N1〜N3 のときは質問の後に例・既定（v0.1）は前のまま
652 版：explain-v11（質問 v0.2・medium）・explain-v11-low（質問の段だけ low）。どちらも既定ではない・鍵は別・v06〜v10 の鍵は前のまま・
    設定の確かめ
653 考える深さは質問の段だけ：explain-v11-low は求め・組の質問に low を送り、選ぶ段には送らない（推論先の設定の medium）。
    explain-v11 は送らない（推論先の設定の medium）。推論先の体は渡したときだけ reasoning_effort を替える
654 ジョブの準備（下見の 2 回目）：渡す一覧（質問 v0.2・2 つの設定）・1 つのジョブで medium → low の順・出力は medium と low に分ける・
    許可の引数・1 回だけ（local/t92_r3/launch.json）・起動の前に記録を書く・1 回目（t91）の形は前のまま
655 偽の vLLM でジョブの中身（bash）を最後まで通す：2 つの版を続けて流し、記録は分かれる・送った体（medium・low・上限 4,000）・
    送った文は質問 v0.2・並べた採点が読める
656 流す前に決めたこと（§5）：47 組・AI の答えのまま・low を使う条件・段階 4 の条件（境の値）・流し終えていない版があれば決めない
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import date

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import explanation as X  # noqa: E402
import t91_fake as FK  # noqa: E402
import t91_r3_score as SC  # noqa: E402
import t92_r3_score as SC2  # noqa: E402
import test_t91_r3 as T91  # noqa: E402
from explain_pipeline import endpoint as EP  # noqa: E402
from explain_pipeline import hf_job as HJOB  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402

V01_SHA = "acb05d68bcf5d4056123d4658198219d02bc281fa4a69e35af73fb2403a1b153"
V02_SHA = "9d48f1408aa80382cdf6f7d6f38ce781bf619d095d34fa10fb673dee3b2e46ed"
INSTR = open(os.path.join(ROOT, "docs", "instructions", "92.md"), encoding="utf-8").read()
CHANGED = ("N1", "N2", "A1", "A2", "B1", "B2", "I1", "I2")


def _blocks():
    """指示書92 §2 のコードの囲み（順に N1・N2 ／ 求めの例 ／ A1〜I2）。"""
    sec = INSTR.split("## 2. ", 1)[1].split("## 3. ", 1)[0]
    return re.findall(r"^```\n(.*?)\n```$", sec, re.M | re.S)


def _split(block):
    """囲みを質問ごとに分ける（「X1：」で始まる行から、次の質問の前まで）。"""
    out, cur = {}, None
    for line in block.splitlines():
        m = re.match(r"^([A-Z][0-9])：", line)
        if m:
            cur = m.group(1)
            out[cur] = line
        else:
            out[cur] += "\n" + line
    return out


def _cfg(v):
    return RT.load(env={}, version=v)


def test_t650_questions_v02_is_the_instruction_text():
    raw = open(QS.FILE_V02, "rb").read()
    assert hashlib.sha256(raw).hexdigest() == V02_SHA == QS.SHA256_V02 == PR.QUESTIONS_SHA256_V02
    assert QS.FILE_V02 == os.path.join(ROOT, "docs", "prompts", "explanation_questions_v0.2.txt") == PR.QUESTIONS_FILE_V02
    assert PR.label_file(V02_SHA) == QS.FILE_V02 and PR.is_questions(V02_SHA) and not PR.is_batched(V02_SHA)
    assert hashlib.sha256(open(QS.FILE, "rb").read()).hexdigest() == V01_SHA == QS.SHA256      # v0.1 は前のまま
    s1, s2 = QS.sections(), QS.sections(V02_SHA)
    assert set(s2) == set(s1) | {"EX 求め"}
    b = _blocks()
    assert len(b) == 3
    want = {**_split(b[0]), **_split(b[2])}
    assert set(want) == set(CHANGED)
    for q in CHANGED:                                                            # §2-1・§2-2：指示書の文と一字同じ
        assert s2[q] == want[q] and s2[q] != s1[q], q
    assert s2["EX 求め"] == b[1]                                                 # §2-1：求めの例
    # §2-3：行いの例に 1 行（「棚を作れる」の行の後）
    row = re.search(r"^\| 行い \| `(.+)`（「棚を作れる」の行の後） \|$", INSTR, re.M).group(1)
    l1, l2 = s1["EX 行い"].splitlines(), s2["EX 行い"].splitlines()
    i = next(k for k, x in enumerate(l1) if "棚を作れる" in x)
    assert l2 == l1[:i + 1] + [row] + l1[i + 1:]
    # 書いていない節は v0.1 と一字同じ
    for k in set(s1) - set(CHANGED) - {"EX 行い"}:
        assert s2[k] == s1[k], k
    # ファイルの違いは、直した節と足した節だけ（節の並びも同じ。求めの例は N3 の後）
    names = re.findall(r"^=== (.+) ===$", raw.decode("utf-8"), re.M)
    names1 = re.findall(r"^=== (.+) ===$", open(QS.FILE, encoding="utf-8").read(), re.M)
    assert [n for n in names if n != "EX 求め"] == names1 and names[names.index("N3") + 1] == "EX 求め"
    assert QS.NEED_EXAMPLES == "EX 求め" and "EX 求め" not in s1
    with pytest.raises(ValueError):
        QS.sections("0" * 64)


def test_t651_prompt_building():
    sent = "週末に、点字の本を作れて、校正も手伝える人を探しています。"
    part = "点字の本を作れて、校正も手伝える人"
    s2 = QS.sections(V02_SHA)
    # N3 だけ（種類を機械で決める求め）：v0.1 と一字同じ（例は足さない）
    assert QS.need_prompt(sent, part, True, V02_SHA) == QS.need_prompt(sent, part, True) == QS.need_prompt(sent, part, True, V01_SHA)
    assert "例\n" not in QS.need_prompt(sent, part, True, V02_SHA)
    # N1〜N3：質問の後に例・その後に答えの形
    full = QS.need_prompt(sent, part, False, V02_SHA)
    qs = "\n".join(s2[q] for q in QS.NEED_Q)
    assert qs + "\n\n" + s2["EX 求め"] in full
    assert full.index(s2["EX 求め"]) < full.index(QS.fmt(QS.need_fields(False)))
    assert full.replace("\n\n" + s2["EX 求め"], "", 1) == QS.need_prompt(sent, part, False, V01_SHA).replace(
        "\n".join(QS.sections()[q] for q in QS.NEED_Q), qs)
    # 既定（sha なし）は v0.1 のまま
    assert QS.need_prompt(sent, part, False) == QS.need_prompt(sent, part, False, V01_SHA) and "EX 求め" not in QS.sections()
    # 組の質問：直した質問と、行いの例の 1 行。答えの形は同じ
    for kind, qs_ in (("行い", ("A1", "A2")), ("物など", ("B1", "B2")), ("関心", ("I1", "I2"))):
        p2 = QS.pair_prompt(sent, part, "点訳した文の校正なら手伝えます。", "点訳した文の校正なら手伝えます", kind, True, V02_SHA)
        p1 = QS.pair_prompt(sent, part, "点訳した文の校正なら手伝えます。", "点訳した文の校正なら手伝えます", kind, True)
        for q in qs_:
            assert s2[q] in p2 and QS.sections()[q] in p1
        assert p2.splitlines()[-1] == p1.splitlines()[-1]                     # 答えの形
    p2 = QS.pair_prompt(sent, part, "x", "x", "行い", False, V02_SHA)
    assert "× 点字の本を作れる知人を紹介できる → すべて いいえ" in p2


def test_t652_versions_v11():
    keys = {v: RT.version_key(_cfg(v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) for v in RT.VERSIONS}
    for v, head in (("explain-v06", "38512d95"), ("explain-v07", "331fa7d5"), ("explain-v08", "89bdbfb9"), ("explain-v09", "7256a09c"),
                    ("p81", "e042b6f5"), ("explain-v10", "23e307a5")):
        assert keys[v].startswith(f"{v}:{head}"), v                           # 前の版の鍵は前のまま
    assert keys["explain-v11"].startswith("explain-v11:") and keys["explain-v11-low"].startswith("explain-v11-low:")
    assert len({k.split(":", 1)[1] for k in keys.values()}) == len(keys)        # 鍵はみな別
    assert RT.DEFAULT_VERSION == "explain-v07" and RT.version_of({}) == "explain-v07"   # どちらも既定にしない
    v10, v11, low = _cfg("explain-v10"), _cfg("explain-v11"), _cfg("explain-v11-low")
    assert v11["prompts"] == {"label_sha256": V02_SHA, "select_sha256": v10["prompts"]["select_sha256"]} == low["prompts"]
    assert RT.questions(v11) == RT.questions(low) == "q91-v2" and RT.question_max_tokens(v11) == RT.question_max_tokens(low) == 4000
    assert RT.question_reasoning_effort(v10) is None and RT.question_reasoning_effort(v11) is None
    assert RT.question_reasoning_effort(low) == "low"
    assert v11["generation"] == low["generation"] == v10["generation"] and v11["generation"]["reasoning_effort"] == "medium"
    for sec in ("engine", "hf_jobs", "pipeline", "model"):
        a = {k: v for k, v in v11.get(sec, {}).items()}
        c = {k: v for k, v in low.get(sec, {}).items() if k != "question_reasoning_effort"}
        assert a == c and a == {k: v for k, v in v10.get(sec, {}).items()}, sec
    # 設定ファイルの違い：v10→v11 は id と質問のファイル（と頭の説明）、v11→v11-low は id と 1 行（と頭の説明）
    def body(v):
        return [x for x in open(RT.VERSIONS[v], encoding="utf-8").read().splitlines() if not x.startswith("#")]
    b10, b11, bl = body("explain-v10"), body("explain-v11"), body("explain-v11-low")
    assert len(b10) == len(b11) and [(a, c) for a, c in zip(b10, b11) if a != c] == [
        ('id = "explain-v10"', 'id = "explain-v11"'),
        (next(x for x in b10 if x.startswith("label_sha256")), next(x for x in b11 if x.startswith("label_sha256")))]
    extra = [x for x in bl if x not in b11]
    assert len(bl) == len(b11) + 1 and extra[0] == 'id = "explain-v11-low"' and extra[1].startswith('question_reasoning_effort = "low"')
    # 版の記録
    r11, rl = RT.version_record(v11, "hf_jobs"), RT.version_record(low, "hf_jobs")
    assert r11["questions"]["prompt_sha256"] == rl["questions"]["prompt_sha256"] == V02_SHA
    assert "reasoning_effort" not in r11["questions"] and rl["questions"]["reasoning_effort"] == "low"
    assert RT.version_record(v10, "hf_jobs")["questions"]["prompt_sha256"] == V01_SHA
    # 設定が合わなければ読まない：知らない深さ・質問の方式でない版の深さ
    c = json.loads(json.dumps({k: v for k, v in low.items() if not k.startswith("_")}))
    c["pipeline"]["question_reasoning_effort"] = "minimal"
    with pytest.raises(ValueError):
        RT.questions(c)
    c = json.loads(json.dumps({k: v for k, v in _cfg("explain-v09").items() if not k.startswith("_")}))
    c["pipeline"]["question_reasoning_effort"] = "low"
    with pytest.raises(ValueError):
        RT.questions(c)


def _run(v, ep, sid="synL"):
    cfg = _cfg(v)
    return RN.run_pair(SY.all_pairs()[sid], ep, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                       select_sha=cfg["prompts"]["select_sha256"], strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg),
                       questions=True, question_effort=RT.question_reasoning_effort(cfg))


def test_t653_effort_only_on_question_stage():
    eps = {}
    for v in ("explain-v10", "explain-v11", "explain-v11-low"):
        ep = FK.FakeQ(keep_prompts=True)
        out, rec = _run(v, ep)
        eps[v] = (ep, out, rec)
        stages = {c["stage"] for c in ep.calls}
        assert {"need", "pair", "select"} <= stages, v
    lo = eps["explain-v11-low"][0].calls
    assert {c.get("effort") for c in lo if c["stage"] in ("need", "pair")} == {"low"}
    assert all("effort" not in c for c in lo if c["stage"] == "select")       # 選ぶ段は推論先の設定（medium）のまま
    for v in ("explain-v10", "explain-v11"):
        assert all("effort" not in c for c in eps[v][0].calls), v              # 送らない（推論先の設定の medium）
    # 送った文：v11・v11-low は質問 v0.2（同じ文）、v10 は v0.1
    s2 = QS.sections(V02_SHA)
    p11 = [p for c, p in zip(eps["explain-v11"][0].calls, eps["explain-v11"][0].prompts) if c["stage"] != "select"]
    plo = [p for c, p in zip(lo, eps["explain-v11-low"][0].prompts) if c["stage"] != "select"]
    p10 = [p for c, p in zip(eps["explain-v10"][0].calls, eps["explain-v10"][0].prompts) if c["stage"] != "select"]
    assert p11 == plo and p11 != p10 and any(s2["A1"] in p for p in p11) and not any(s2["A1"] in p for p in p10)
    # 記録：質問のプロンプトの sha256 と深さ
    q = eps["explain-v11-low"][2]["counts"]["questions"]
    assert q["prompt_sha256"] == V02_SHA and eps["explain-v10"][2]["counts"]["questions"]["prompt_sha256"] == V01_SHA
    # 推論先の体：渡したときだけ reasoning_effort を替える（ほかは同じ）
    ep = EP.from_runtime(_cfg("explain-v11-low"), "http://127.0.0.1:1", None)
    plain, low = ep.body("文", 100), ep.body("文", 100, None, "low")
    assert plain["reasoning_effort"] == "medium" and low["reasoning_effort"] == "low"
    assert {k: v for k, v in low.items() if k != "reasoning_effort"} == {k: v for k, v in plain.items() if k != "reasoning_effort"}
    assert ep.body("文", 100, None, None) == plain
    # 前の形の推論先（effort を取らない）でも、深さを渡さない版はそのまま動く
    class Old:
        def complete(self, prompt, max_tokens, schema=None):
            return {"text": "{}", "reasoning": "", "finish_reason": "stop"}
    r, rr = RN._call(Old(), "label", "x", "文", 10, 0.0, lambda: 0.0, schema={"name": "q_need", "schema": {}})
    assert rr["error"] is None


def test_t654_job_prep_second_preview(tmp_path):
    plan = HJOB.T92_PLAN
    assert HJOB.PLANS == {"t91": HJOB.R3_PLAN, "t92": plan}
    assert [v for v, _ in plan["runs"]] == ["explain-v11", "explain-v11-low"] and [s for _, s in plan["runs"]] == ["medium", "low"]
    assert plan["prefix"] == "private-t92r3" and plan["name"] == "pox-t92-r3" and plan["local"] == os.path.join(ROOT, "local", "t92_r3")
    assert set(plan["code"]) >= set(HJOB.R3_CODE) | {os.path.join("docs", "prompts", "explanation_questions_v0.2.txt"),
                                                      os.path.join("config", "explain_v11.toml"), os.path.join("config", "explain_v11_low.toml")}
    files = HJOB.r3_bundle(str(tmp_path / "b"), plan["code"])
    assert {os.path.join("code", f).replace(os.sep, "/") for f in plan["code"]} <= set(files)
    assert os.path.exists(tmp_path / "b" / "code" / "docs" / "prompts" / "explanation_questions_v0.2.txt")
    cfg = HJOB.r3_cfg("explain-v11")
    assert cfg["engine"] == _cfg("explain-v10")["engine"] and cfg["hf_jobs"] == _cfg("explain-v10")["hf_jobs"]
    spec = HJOB.r3_spec(cfg, plan)
    sh = spec["command"][2]
    i11, ilo = sh.index("--version explain-v11 --out /out/medium"), sh.index("--version explain-v11-low --out /out/low")
    assert i11 < ilo and sh.count("r3_main.py --version") == 2 and sh.count("vllm serve") == 1       # 1 つの vLLM で続けて
    assert "timeout -k 30 3300" in sh and spec["scheduling_timeout"] == 7200 and spec["name"] == "pox-t92-r3"
    assert "/work/private-t92r3/code" in sh
    # 1 回目（t91）の形は前のまま（版を指定するようになっただけ）
    sh1 = HJOB.r3_spec(HJOB.r3_cfg(), HJOB.R3_PLAN)["command"][2]
    assert sh1.count("r3_main.py --version explain-v10 --out /out ") == 1 and "/work/private-t91r3/code" in sh1
    # 起動：許可が無ければ口を呼ばない／あれば起動の前に記録を書く／2 回目は起こさない
    mark = str(tmp_path / "mark" / "launch.json")
    api = T91.FakeJobs()
    with pytest.raises(SystemExit):
        HJOB.r3_launch(["t92-launch"], api=api, bucket="ns/bkt", mark=mark, bundle_dir=str(tmp_path / "b2"), plan=plan)
    assert api.calls == [] and not os.path.exists(mark)
    rec = HJOB.r3_launch(["t92-launch", "--kaoru-permitted", "2026-12-28"], api=api, bucket="ns/bkt", mark=mark,
                         bundle_dir=str(tmp_path / "b2"), plan=plan)
    assert rec["runs"] == ["explain-v11", "explain-v11-low"] and rec["name"] == "pox-t92-r3" and rec["kaoru_permitted"] == "2026-12-28"
    assert [c[0] for c in api.calls] == ["sync", "run"] and api.calls[0][1] == "hf://buckets/ns/bkt/private-t92r3"
    assert api.calls[1][1]["volumes"][1]["path"] == "out/pox-t92-r3" and json.load(open(mark, encoding="utf-8"))["job_id"] == "job-fake"
    with pytest.raises(SystemExit):
        HJOB.r3_launch(["t92-launch", "--kaoru-permitted", "2026-12-28"], api=T91.FakeJobs(), bucket="ns/bkt", mark=mark,
                       bundle_dir=str(tmp_path / "b3"), plan=plan)
    # 既定の印の場所は版ごと（1 回目の印があっても、2 回目の印とは別）
    assert HJOB.R3_MARK == os.path.join(HJOB.R3_PLAN["local"], "launch.json") != os.path.join(plan["local"], "launch.json")
    assert HJOB.r3_permission(["t92-launch", "--kaoru-permitted", "2026-12-28"], today=date(2026, 12, 28)) == "2026-12-28"
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "explain_pipeline", "hf_job.py"), "t92-launch"],
                       capture_output=True, text=True)
    assert p.returncode != 0 and "--kaoru-permitted" in p.stderr
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "explain_pipeline", "hf_job.py"), "t92-plan"], capture_output=True, text=True)
    out = json.loads(p.stdout)
    assert out["name"] == "pox-t92-r3" and out["runs"] == ["explain-v11", "explain-v11-low"] and out["max_run_seconds"] == 3300


def test_t655_job_contents_two_runs_on_fake_vllm(tmp_path):
    work, out, tmp = tmp_path / "work", tmp_path / "out", tmp_path / "tmp"
    for d in (work, out, tmp):
        d.mkdir()
    plan = HJOB.T92_PLAN
    HJOB.r3_bundle(str(work / plan["prefix"]), plan["code"])
    port = T91._free_port()
    serve = f"{sys.executable} {os.path.join(ROOT, 'tests', 't91_fake_vllm.py')} --port {port}"
    sh = HJOB.r3_job_script(HJOB.r3_cfg("explain-v11"), prefix=plan["prefix"], work=str(work), out=str(out), tmp=str(tmp),
                            python=sys.executable, check_version=False, port=port, serve=serve, runs=plan["runs"])
    p = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, timeout=600, cwd=str(tmp))
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]
    assert "[kp] run explain-v11 rc 0" in p.stdout and "[kp] run explain-v11-low rc 0" in p.stdout and "[kp] rc 0" in p.stdout
    assert p.stdout.index("[kp] run explain-v11 rc 0") < p.stdout.index("[kp] run explain-v11-low\n")
    assert {"vllm.log", "gpu.csv", "medium", "low"} <= set(os.listdir(out))
    recs, calls = {}, {}
    for sub, v in (("medium", "explain-v11"), ("low", "explain-v11-low")):
        d = out / sub
        assert {"calls.jsonl", "needs.jsonl", "pairs.jsonl", "results.json", "record.json", "config.toml", "vllm_log.json"} <= set(os.listdir(d))
        rec = json.load(open(d / "record.json", encoding="utf-8"))
        assert rec["state"] == "done" and rec["version"] == v and rec["version_key"].startswith(v + ":")
        assert rec["questions_prompt_sha256"] == V02_SHA and rec["pairs_sha256"] == R3.SHA256 and rec["pairs"] == 50
        assert open(d / "config.toml", "rb").read() == open(RT.VERSIONS[v], "rb").read()
        recs[sub] = rec
        calls[sub] = [json.loads(x) for x in open(d / "calls.jsonl", encoding="utf-8")]
        assert len(json.load(open(d / "results.json", encoding="utf-8"))["pairs"]) == 50
    assert recs["medium"]["decoding"] == {"temperature": 0, "top_p": 1, "seed": 0, "reasoning_effort": "medium", "max_tokens_questions": 4000}
    assert recs["low"]["decoding"] == {**recs["medium"]["decoding"], "reasoning_effort_questions": "low"}
    assert recs["medium"]["t_end"] <= recs["low"]["t_start"]                  # 続けて（medium の後に low）
    assert all("reasoning_effort" not in c for c in calls["medium"]) and {c["reasoning_effort"] for c in calls["low"]} == {"low"}
    # 送った文は質問 v0.2（2 つの版で同じ文）
    s2 = QS.sections(V02_SHA)
    assert [c["prompt"] for c in calls["medium"]] == [c["prompt"] for c in calls["low"]]
    assert any(s2["EX 求め"] in c["prompt"] for c in calls["medium"]) and any(s2["A1"] in c["prompt"] for c in calls["medium"])
    # 偽の vLLM が受け取った体：先に medium、後に low（上限 4,000・スキーマ・温度 0・seed 0）
    reqs = [json.loads(x.split("\t", 1)[1]) for x in open(out / "vllm.log", encoding="utf-8") if "fake_request" in x]
    n = len(calls["medium"])
    assert len(reqs) == n + len(calls["low"]) and n == len(calls["low"])
    assert {r["reasoning_effort"] for r in reqs[:n]} == {"medium"} and {r["reasoning_effort"] for r in reqs[n:]} == {"low"}
    assert {(r["max_tokens"], r["strict"], r["temperature"], r["seed"]) for r in reqs} == {(4000, True, 0, 0)}
    # 並べた採点が読める（47 組・AI の答えのまま）
    sc = SC2.score(str(out))
    assert set(sc["runs"]) == {"medium", "low"} and sc["brief"]["medium"]["scored"] == sc["brief"]["low"]["scored"] == 47
    assert sc["brief"]["medium"]["overclaim_of"] == 17 and sc["brief"]["medium"]["find_of"] == 30
    assert sc["decision"]["use"] in ("medium", "low") and sc["decision"]["stopped"] is None
    assert sc["job"]["job_seconds"] == round(recs["low"]["t_end"], 1)
    lines = []
    SC2.show(sc, say=lines.append)
    assert lines[0] == "| | medium（explain-v11） | low（explain-v11-low） |" and any(x.startswith("使うほう：") for x in lines)
    # 版が違う記録を取り違えたら止める
    os.rename(out / "medium", out / "x")
    os.rename(out / "low", out / "medium")
    os.rename(out / "x", out / "low")
    with pytest.raises(ValueError):
        SC2.score(str(out))


def _b(over, find, ff=0, calls=59, dem=0, yes=40, done=True):
    return {"done": done, "state": "done" if done else "error", "pairs_done": 50 if done else 20, "scored": 47,
            "form_fail": ff, "calls": calls, "form_fail_share": round(ff / calls, 3), "yes_demoted": dem, "yes": yes,
            "yes_demoted_share": (dem / yes) if yes else 0.0, "overclaim": over, "overclaim_of": 17, "find": find, "find_of": 30}


def test_t656_rules_fixed_before_running():
    assert SC2.ASIDE == ("T006", "T012", "T045") == SC.PRACTICE_ASIDE
    D = SC2.decide
    med = _b(2, 20)
    # low を使う：すべて満たす（境の値：言い過ぎ +1・見つける力 −2・形の失敗 1 割ちょうど・落ちた「はい」2 割ちょうど）
    assert D(med, _b(3, 18, ff=5, calls=50, dem=8, yes=40))["use"] == "low"
    # 一つでも満たさなければ medium
    assert D(med, _b(4, 20))["use"] == "medium" and D(med, _b(4, 20))["low_checks"]["overclaim_not_2_more"] is False
    assert D(med, _b(2, 17))["use"] == "medium" and D(med, _b(2, 17))["low_checks"]["find_not_3_less"] is False
    assert D(med, _b(2, 20, ff=6, calls=50))["use"] == "medium"
    assert D(med, _b(2, 20, dem=9, yes=40))["use"] == "medium"
    assert D(med, _b(2, 20, dem=0, yes=0))["use"] == "low"                       # 「はい」が無ければ 0 とみる
    # 段階 4：選んだほうで見る（言い過ぎ 2 組まで・見つける力 15 組から）
    r = D(med, _b(3, 20))
    assert r["use"] == "low" and r["stage4"] is False and r["stage4_checks"] == {"overclaim_le_2": False, "find_ge_15": True}
    r = D(_b(2, 15), _b(4, 15))
    assert r["use"] == "medium" and r["stage4"] is True
    r = D(_b(1, 14), _b(1, 14))
    assert r["use"] == "low" and r["stage4"] is False and r["stage4_checks"]["find_ge_15"] is False
    # 流し終えていない版があれば決めない
    r = D(med, _b(0, 30, done=False))
    assert r["use"] is None and r["stage4"] is None and r["stopped"]
    # 数える組が 47 組の形でなければ止める
    bad = dict(_b(2, 20), overclaim_of=19)
    with pytest.raises(ValueError):
        D(bad, _b(2, 20, ff=9, calls=50))
    # 値は §5 のまま
    assert (SC2.FORM_FAIL_MAX, SC2.YES_DEMOTED_MAX, SC2.OVER_MORE_MAX, SC2.FIND_LESS_MAX) == (0.1, 0.2, 1, 2)
    assert (SC2.STAGE4_OVER_MAX, SC2.STAGE4_OVER_OF, SC2.STAGE4_FIND_MIN, SC2.STAGE4_FIND_OF) == (2, 17, 15, 30)
