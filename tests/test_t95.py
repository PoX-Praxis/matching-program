"""指示書95【実験】質問の方式の調整（質問 v0.3・規則 q95-v1・explain-v12）と、6 回目の道（PC の Nemotron 9B・練習用 50 組）の確かめ。
テスト 665〜674。r3 の練習用（架空の文）・架空の短い文・偽の llama-server だけを使う。モデルは動かさない。
試験用（local/t94/）は読まない（置いた写しを開かないことも確かめる）。KAORU×PA の入力は読まない。

665 質問 v0.3 は v0.2 ＋ 追補1 の節 PAIR R ＋ 指示書95 §4 の 2 つの節（一字同じ）・sha256・足した 3 つの節のほかは v0.2 と同じ・
    規則の版は質問のファイルで決まる
666 機械の決まり M1〜M4 の境（語の一覧・関心の欄・終わりの形・求めの語）・答えを「いいえ」にするだけ・判定表の直し（§3）の境・
    判定表の全組み合わせ（scripts/t95_table_check.py が 0 で終わる）
667 聞き直しの質問 R：同じ の組だけ別の 1 回で聞く・R の答え → 札（いいえ 同じ・はい／わからない／形の失敗 一部）・写した語句は
    求めの文で確かめて記録だけ・R の前の札と決まりを入れない札を残す・q91-v2（v0.2）では聞かず欄も足さない
668 explain-v06〜v11・p81 の版の鍵と、explain-v10／v11 の動き（r3 の流れ・本番の形の流れ）が main と同じ。explain-v12 の鍵と設定・
    既定は explain-v07 のまま・規則と質問のファイルが合わなければ止める・本番の形の流れ（ask_direction）でも R を聞く
669 偽の llama-server で最後まで：--check（AI に何も聞かない）→ 50 組を流す → 採点。送る中身（生成の設定は 4 回目と同じ・R の形の縛り）・
    記録（10 回ごとの主メモリ・版の鍵・主メモリの設定）・1 回だけ・試験用の写しを開かない・画面と採点の JSON に文を出さない
670 R のときにサーバーが落ちたら止まり（状態 error・その組を記録しない）、--resume でその組の質問から聞き直す。2 回続けて止まれば
    Claude に伝えるように出す。続けた結果は止めずに流した結果と同じ
671 §7 の決め方（流す前に固定・境の値）：うまくいった・R を使う・遅さが直った・決めない・数える組が 47（17・30・9）でなければ止める
672 --reread-t93：4 回目の形の記録（架空に組んだ答え。§0 の答えの型だけ）に §2・§3 を当て直すと、指示書の表の値になる。
    4 回目の記録を書き換えない・違えば「Claude に伝える」と出す
673 起動の設定：start_server.py --t95 だけ主メモリの設定を足す（4・5 回目の起動は同じ）・docker inspect／stats の読み・
    主メモリの設定が無ければ AI に何も聞かずに止まる・check_server.py --t95（答えの形 11 個）
674 README の 6 回目の節（1 つの枠に 1 行・貼る順・クリックで止まる・Enter で続く）と config.toml の [t95]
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
from test_t94 import GPU, _serve_drop  # noqa: E402

Y, N, U = QS.YES, QS.NO, QS.UNK
V02_SHA = "9d48f1408aa80382cdf6f7d6f38ce781bf619d095d34fa10fb673dee3b2e46ed"
V03_SHA = "d0955de90721a68ba0e04b8c661fa730cdc7de4dde9d245ba092ca717d68f97d"   # 追補1 で PAIR R を足した
EXTRA = ["--cache-ram", "0", "--ctx-checkpoints", "0"]
# main（393a085）で取った値（時刻の欄を除いた指紋）。explain-v10／v11 の動きと、全ての版の鍵が変わらないこと
GOLDEN = {"r3:explain-v10": "cf5b5ce8e4419909", "pair:explain-v10:out": "42d6662afc0ddeae", "pair:explain-v10:rec": "de2087a6626dd7e2",
          "r3:explain-v11": "a463bf7f21846c25", "pair:explain-v11:out": "a1b84212994d1a61", "pair:explain-v11:rec": "2abea6e300fd33e0"}
KEYS_MAIN = {
    "explain-v06": "explain-v06:38512d950afb3bd8eb178487f20caae7b93038e1a67e32792c2e590d32675b11",
    "p81": "p81:e042b6f5f3fcb5c9a523f0359375cfac66baca0e41deb128af853ac4f8ab2893",
    "explain-v07": "explain-v07:331fa7d5759897d23a68c4a6ea680e0dc2e8c9ae7897f72f3dcd6424d4a2b832",
    "explain-v08": "explain-v08:89bdbfb9be8e50d7cb386cbb9546e557004d5736778953339c546a95807ca043",
    "explain-v09": "explain-v09:7256a09cc82c6fec1397c3efdc41a28b1800476fc889130248a6fb32498d6f1c",
    "explain-v10": "explain-v10:23e307a58dacf19d31be803cfcae29670edba172fa8e2974c5a38be6a3800d2a",
    "explain-v11": "explain-v11:d63a8e24f18b4a2c63d1fce5f0f7fc63a9286a5caa81499658306f24694e06a2",
    "explain-v11-low": "explain-v11-low:14d4f07ddda2f8370b6951cee23c4968c403f4505bf904584b6ba6731118fc46"}
TIME = {"seconds", "t_send", "t_end", "t_first", "t_first_content", "t_start", "machine", "elapsed", "at"}


def _strip_time(o):
    if isinstance(o, dict):
        return {k: _strip_time(v) for k, v in o.items() if k not in TIME}
    if isinstance(o, list):
        return [_strip_time(v) for v in o]
    return o


def _h(o):
    return hashlib.sha256(json.dumps(_strip_time(o), ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _jsonl(path):
    return [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]


def _texts():
    return [t for p in R3.load() for t in (p["need"], p["offer"]) if len(t) >= 8]


def _u(text):
    return {"sentence": text, "part": text, "start": 0, "end": len(text)}


def _nd(kind, n3=N):
    return {"fail": None, "kind_raw": kind, "kind": kind, "answers": {"N3": n3}}


def _ans(kind, need, offer, yes=(), unk=(), quotes=None):
    """組の答え（架空）：yes の質問は「はい」で語句は相手の文、unk は「わからない」、ほかは「いいえ」。"""
    a = {"need_quote": need}
    for q in QS.KIND_Q[kind]:
        a[q] = Y if q in yes else (U if q in unk else N)
        a[f"{q}_quote"] = (quotes or {}).get(q, offer) if q in yes else ""
    return a


def _send(pair, r=None):
    """台本どおりに答える送り口。pair・r: 答えの dict か文字列。返り値: (send, 送った [(call, 形, 文)])。"""
    sent = []

    def send(call, prompt, name):
        sent.append((call, name, prompt))
        a = r if name == QS.R_SCHEMA else pair
        return {"text": a if isinstance(a, str) else json.dumps(a, ensure_ascii=False), "finish_reason": "stop"}, {}
    return send, sent


def _pair(kind, need, offer, yes=(), unk=(), r=None, sha=V03_SHA, interest=False, quotes=None):
    send, sent = _send(_ans(kind, need, offer, yes, unk, quotes), r)
    pr, _ = QS.ask_pair(send, "T900.pair", _nd(kind), _u(need), _u(offer), pr=QS.new_pair(id="T900"), sha=sha, offer_interest=interest)
    return pr, sent


# ── 665 ─────────────────────────────────────────────────────────────────────────
def test_t665_question_v03_is_v02_plus_two_sections():
    ins = open(os.path.join(ROOT, "docs", "instructions", "95.md"), encoding="utf-8").read()
    block = re.search(r"```\n(=== R ===\n.*?)```", ins, re.S).group(1)
    ad = open(os.path.join(ROOT, "docs", "instructions", "95_addendum1.md"), encoding="utf-8").read()
    head = re.search(r"```\n(=== PAIR R ===\n.*?)```", ad, re.S).group(1)
    v2 = open(QS.FILE_V02, encoding="utf-8", newline="").read()
    v3 = open(QS.FILE_V03, encoding="utf-8", newline="").read()
    assert v3 == v2 + head + block                                                  # 足すだけ（v0.2 の文は一字も変えない）
    assert hashlib.sha256(open(QS.FILE_V03, "rb").read()).hexdigest() == QS.SHA256_V03 == V03_SHA
    assert hashlib.sha256(open(QS.FILE_V02, "rb").read()).hexdigest() == QS.SHA256_V02 == V02_SHA
    s2, s3 = QS.sections(V02_SHA), QS.sections(V03_SHA)
    assert set(s3) - set(s2) == {"PAIR R", "R", "EX R"} and all(s3[k] == s2[k] for k in s2)
    assert "求めの文からそのまま写してください" in s3["R"] and s3["EX R"].count("→ R") == 3
    assert QS.rules_of(QS.SHA256) == QS.rules_of(V02_SHA) == "q91-v2" and QS.rules_of(V03_SHA) == "q95-v1"
    with pytest.raises(ValueError):
        QS.rules_of("0" * 64)
    from explain_pipeline import prompts as PR
    import explanation as X
    assert PR.is_questions(V03_SHA) and V03_SHA in X.PIPELINE_PROMPT1_SHAS
    assert QS.schema_names("q91-v2") == list(QS.SCHEMAS) and QS.schema_names("q95-v1") == list(QS.SCHEMAS) + ["q_r"]
    assert QS.SCHEMAS_R["q_r"]["required"] == ["R_quote", "R"] and QS.schema("q_r") == QS.SCHEMAS_R["q_r"]
    assert "q_r" not in QS.SCHEMAS                                                   # v10／v11 の形の sha256 は前のまま


# ── 666 ─────────────────────────────────────────────────────────────────────────
def test_t666_machine_rules_and_table_fix_boundaries():
    mr = QS.machine_rules
    all_y = {q: Y for q in ("I1", "I2", "I3")}
    # M1：求めが関心・相手が関心の欄でない・見る部分に「関心」「興味」が無い → I1 いいえ
    assert mr("関心", all_y, "川釣りに関心がある人", "週末は川で魚を釣ってきました", False)[1]["I1"]["rules"] == ["M1"]
    assert "I1" not in mr("関心", all_y, "川釣りに関心がある人", "週末は川で魚を釣ってきました", True)[1]          # 関心の欄
    assert "I1" not in mr("関心", all_y, "川釣りに関心がある人", "週末の川釣りに興味があり、魚を釣ってきました", False)[1]
    assert "I1" not in mr("行い", {"A1": Y, "A2": N, "A3": N}, "川で釣る人", "週末は川で魚を釣ってきました", False)[1]
    # M2：「好き」「趣味」「得意」「詳し」「くわし」があり「関心」「興味」が無い → I1 いいえ（関心の欄でも）
    for w in ("好きです", "趣味です", "得意です", "詳しいです", "くわしいです"):
        out, ch = mr("関心", all_y, "川釣りに関心がある人", "川釣りが" + w, True)
        assert ch["I1"]["rules"] == ["M2"] and out["I3"] == Y and "I3" not in ch
    assert "I1" not in mr("関心", all_y, "川釣りに関心がある人", "川釣りが好きで、関心もあります", True)[1]
    assert mr("関心", all_y, "川釣りに関心がある人", "川釣りが好きです", False)[1]["I1"]["rules"] == ["M1", "M2"]
    # M3：M2 の語が無い → I3 いいえ
    assert mr("関心", all_y, "川釣りに関心がある人", "週末の川釣りに関心があります", True)[1] == {"I3": {"ai": Y, "to": N, "rules": ["M3"]}}
    # M4：見る部分が「紹介できる・できます・する・します」で終わり、求めに「紹介」「つなぐ」「つなげる」が無い → A1・A2・B1・B2 いいえ
    both = {q: Y for q in ("A1", "A2", "A3", "B1", "B2")}
    for end in ("紹介できる", "紹介できます", "紹介する", "紹介します。"):
        out, ch = mr("両方", both, "書道の教室を開いてくれる人", "書道の先生を" + end, False)
        assert set(ch) == {"A1", "A2", "B1", "B2"} and out["A3"] == Y
    assert mr("両方", both, "書道の教室を開いてくれる人", "紹介できる先生が近くにいます", False)[1] == {}        # 終わりでない
    for need in ("書道の先生を紹介してくれる人", "書道の先生につなぐ人", "書道の先生とつなげる人"):
        assert mr("両方", both, need, "書道の先生を紹介できます", False)[1] == {}
    # 「いいえ」にするだけ：わからない も いいえ にし、もとから いいえ の答えは記録しない。AI の答えは変えない
    raw = {"I1": U, "I2": Y, "I3": N}
    out, ch = mr("関心", raw, "川釣りに関心がある人", "週末は川で魚を釣ってきました", False)
    assert out == {"I1": N, "I2": Y, "I3": N} and ch == {"I1": {"ai": U, "to": N, "rules": ["M1"]}} and raw == {"I1": U, "I2": Y, "I3": N}
    import itertools
    for kind, offer in (("関心", "川釣りが好きです"), ("関心", "魚を釣ってきました"), ("両方", "先生を紹介します"), ("行い", "先生を紹介します")):
        for vals in itertools.product(QS.ANSWERS, repeat=len(QS.KIND_Q[kind])):
            raw = dict(zip(QS.KIND_Q[kind], vals))
            out, ch = mr(kind, raw, "川釣りの教室を開いてくれる人", offer, False)
            assert all(out[q] in (raw[q], N) for q in raw) and all(raw[q] != N and out[q] == N for q in ch)
    # 判定表の直し（§3）：求めが行いで A3 が はい なら 補う（A1・A2 が はい でも）。両方・ほかは前のまま
    assert QS.decide95("行い", {"A1": Y, "A2": N, "A3": Y})[:1] == ("relational",)
    assert QS.decide95("行い", {"A1": N, "A2": Y, "A3": Y})[:1] == ("relational",)
    assert QS.decide95("行い", {"A1": Y, "A2": N, "A3": U})[:1] == ("same_kind",)
    assert QS.decide95("両方", {"A1": Y, "A2": N, "A3": Y, "B1": Y, "B2": N})[:1] == ("same_kind",)
    for kind in QS.KINDS:
        for vals in itertools.product(QS.ANSWERS, repeat=len(QS.KIND_Q[kind])):
            a = dict(zip(QS.KIND_Q[kind], vals))
            fixed = kind == "行い" and a["A3"] == Y and Y in (a["A1"], a["A2"])
            assert (QS.decide95(kind, a) != QS.decide(kind, a)) == fixed
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "t95_table_check.py")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0 and "すべて合う（強くなるのは A3 を弱めたときだけ）" in r.stdout
    assert '「はい」を弱めて強くなる：10（A3 のほか 0）' in r.stdout and r.stdout.count("「はい」を弱めて強くなる：0（A3 のほか 0）") == 3
    # 組の記録：AI の答えは answers に残し、変えた答えと決まり・決まりを入れない札・表の直しを足す
    pr, sent = _pair("行い", "書道の教室を開いてくれる人", "書道の先生を紹介できます", yes=("A1", "A2"))
    assert pr["answers"]["A1"] == Y and pr["ruled"] == {q: {"ai": Y, "to": N, "rules": ["M4"]} for q in ("A1", "A2")}
    assert (pr["label_model_norules"], pr["label_model_pre_r"], pr["label_model"], pr["label"]) == ("same_kind", "irrelevant", "irrelevant", "irrelevant")
    assert len(sent) == 1 and pr["r"] is None                                       # 同じ でないので R は聞かない
    pr, _ = _pair("行い", "書道の教室を開いてくれる人", "書道の教室を十年開いてきました", yes=("A1", "A3"))
    assert (pr["label_model_norules"], pr["label_model"], pr["table_fix_model"], pr["table_fix"]) == ("same_kind", "relational", True, True)
    pr, _ = _pair("関心", "川釣りに関心がある人", "週末は川で魚を釣ってきました", yes=("I1", "I3"))
    assert set(pr["ruled"]) == {"I1", "I3"} and pr["label_model"] == "irrelevant" and pr["label_model_norules"] == "same_interest"
    pr, _ = _pair("関心", "川釣りに関心がある人", "週末は川で魚を釣ってきました", yes=("I1",), interest=True)
    assert pr["ruled"] == {} and pr["label_model"] == "same_interest"


# ── 667 ─────────────────────────────────────────────────────────────────────────
def test_t667_question_r_only_for_same_kind():
    need, offer = "机と椅子を貸してくれる人", "折りたたみの机を十台、貸し出せます"
    no = {"R_quote": "", "R": N}
    pr, sent = _pair("物など", need, offer, yes=("B1",), r=no)
    assert [(c, n) for c, n, _ in sent] == [("T900.pair", "q_pair_thing"), ("T900.pair.r", "q_r")]
    s3 = QS.sections(V03_SHA)
    assert sent[1][2] == QS.r_prompt(need, need, offer, offer) and s3["R"] in sent[1][2] and s3["EX R"] in sent[1][2]
    assert QS.fmt(QS.R_FIELDS) in sent[1][2] and s3["B1"] not in sent[1][2]
    # 追補1：R 専用の頭の節 PAIR R を使う（PAIR の頭の need_quote・相手の文から写す指示は入らない）
    assert sent[1][2].startswith("二人の文を読み比べて、1 つの質問に答えてください。") and s3["PAIR"].split("@@")[0] not in sent[1][2]
    assert "need_quote" not in sent[1][2] and "相手の文の「見る部分」からそのまま写し" not in sent[1][2]
    assert "足りないものの語句を求めの文の「見る部分」からそのまま写し（R_quote）" in sent[1][2]
    assert "need_quote" in sent[0][2] and "相手の文の「見る部分」からそのまま写し" in sent[0][2]     # 組の質問は前のまま
    assert (pr["label_model_pre_r"], pr["label_model"], pr["label"]) == ("same_kind", "same_kind", "same_kind")
    assert pr["r"]["answer"] == N and pr["r"]["call"] == "T900.pair.r" and pr["r"]["fail"] is None
    # はい・わからない・形の失敗 → 一部（理由 R）
    pr, _ = _pair("物など", need, offer, yes=("B1",), r={"R_quote": "椅子", "R": Y})
    assert (pr["label_model"], pr["reason_model"], pr["detail_model"], pr["label"], pr["reason"]) == ("partial", "R", "R（はい）", "partial", "R")
    assert pr["r"]["quote_fail"] is None and pr["label_model_pre_r"] == "same_kind"
    pr, _ = _pair("物など", need, offer, yes=("B1",), r={"R_quote": "架空の語句", "R": Y})
    assert pr["r"]["quote_fail"] == "原文に無い" and pr["label_model"] == "partial"           # 語句の確かめは記録だけ
    pr, _ = _pair("物など", need, offer, yes=("B1",), r={"R_quote": "", "R": U})
    assert (pr["label_model"], pr["detail_model"]) == ("partial", "R（わからない）")
    pr, _ = _pair("物など", need, offer, yes=("B1",), r="壊れた答え")
    assert pr["r"]["fail"] == "json" and pr["r"]["answer"] is None and (pr["label_model"], pr["detail_model"]) == ("partial", "R（形の失敗）")
    # 同じ でない組（一部・補う・関係なし・わからない）は聞かない
    for yes, unk in ((("B2",), ()), ((), ()), ((), ("B1",))):
        pr, sent = _pair("物など", need, offer, yes=yes, unk=unk, r=no)
        assert len(sent) == 1 and pr["r"] is None and pr["label_model"] != "same_kind"
    # 確かめの後だけ 同じ（AI の答えのままは §3 で 補う。A3 の語句が相手の文に無い）→ R を聞き、確かめの後の札だけ下げる
    pr, sent = _pair("行い", "書道の教室を開いてくれる人", "書道の教室を十年開いてきました", yes=("A1", "A3"),
                     r={"R_quote": "", "R": Y}, quotes={"A3": "架空の語句はどこにも無い"})
    assert len(sent) == 2 and pr["label_model"] == "relational" and pr["label_pre_r"] == "same_kind" and pr["label"] == "partial"
    # q91-v2（質問 v0.2）では聞かず、欄も足さない
    pr, sent = _pair("物など", need, offer, yes=("B1",), r=no, sha=V02_SHA)
    assert len(sent) == 1 and pr["label_model"] == "same_kind"
    assert not {"r", "ruled", "label_model_pre_r", "label_pre_r", "label_model_norules", "table_fix_model", "table_fix"} & set(pr)


# ── 668 ─────────────────────────────────────────────────────────────────────────
def test_t668_versions_unchanged_and_v12():
    import explanation as X
    for v, k in KEYS_MAIN.items():
        assert RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k
    assert QS.SCHEMAS_SHA256 == "ed7b9eadc1745e1142b56a838ff773091738e54eec75e6efb294715af93b642b"
    for v in ("explain-v10", "explain-v11"):
        cfg = RT.load(env={}, version=v)
        sha = cfg["prompts"]["label_sha256"]
        assert _h(R3.run(R3.load(), FK.FakeQ(), 1000, origin=0.0, sha=sha)) == GOLDEN[f"r3:{v}"]
        o, rec = RN.run_pair(SY.all_pairs()["synL"], FK.FakeQ(), cells=RT.cells(cfg), label_sha=sha, select_sha=cfg["prompts"]["select_sha256"],
                             strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg), questions=True,
                             question_max_tokens=RT.question_max_tokens(cfg), question_effort=RT.question_reasoning_effort(cfg))
        assert (_h(o), _h(rec)) == (GOLDEN[f"pair:{v}:out"], GOLDEN[f"pair:{v}:rec"])
        assert RT.version_record(cfg, "local_http")["questions"]["rules"] == "q91-v2"
    # explain-v12：質問 v0.3・規則 q95-v1・既定ではない
    cfg = RT.load(env={}, version="explain-v12")
    assert RT.VERSIONS["explain-v12"].endswith(os.path.join("config", "explain_v12.toml")) and RT.load(env={})["version"]["id"] == "explain-v07"
    assert cfg["prompts"]["label_sha256"] == V03_SHA and RT.questions(cfg) == "q95-v1" and RT.question_max_tokens(cfg) == 4000
    key = RT.version_key(cfg, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    assert key.startswith("explain-v12:") and key not in KEYS_MAIN.values()
    q = RT.version_record(cfg, "local_http")["questions"]
    assert q["rules"] == "q95-v1" and q["schemas_r_sha256"] == QS.SCHEMAS_R_SHA256 and set(q["schemas"]) == set(QS.schema_names("q95-v1"))
    v11 = open(os.path.join(ROOT, "config", "explain_v11.toml"), encoding="utf-8").read()
    v12 = open(os.path.join(ROOT, "config", "explain_v12.toml"), encoding="utf-8").read()
    body = [x for x in v12.splitlines() if not x.startswith("#")]
    assert len([x for x in v12.splitlines() if x.startswith("#")]) >= 1
    diff = [(a, b) for a, b in zip([x for x in v11.splitlines() if not x.startswith("#")], body) if a != b]
    assert all(("explain-v1" in a and "explain-v12" in b) or (V02_SHA in a and V03_SHA in b) or ("q91-v2" in a and "q95-v1" in b)
               for a, b in diff) and len(diff) == 3
    for bad in ((V02_SHA, "q95-v1"), (V03_SHA, "q91-v2")):                       # 規則と質問のファイルが合わなければ止める
        c = copy.deepcopy(cfg)
        c["prompts"]["label_sha256"], c["pipeline"]["questions"] = bad
        with pytest.raises(ValueError):
            RT.questions(c)
    # 本番の形の流れ（ask_direction）でも R を聞く：R の前の札が 同じ の組だけ
    o, rec = RN.run_pair(SY.all_pairs()["synL"], FK.FakeQ(), cells=RT.cells(cfg), label_sha=V03_SHA, select_sha=cfg["prompts"]["select_sha256"],
                         strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg), questions=True,
                         question_max_tokens=RT.question_max_tokens(cfg), question_effort=RT.question_reasoning_effort(cfg))
    c = rec["counts"]["questions"]
    pairs = [p for d in rec["questions"].values() for p in d["pairs"]]
    assert c["calls"]["r"] > 0 and c["calls"]["total"] == c["calls"]["need"] + c["calls"]["pair"] + c["calls"]["r"]
    assert all(bool(p.get("r")) == ("same_kind" in (p["label_model_pre_r"], p["label_pre_r"])) for p in pairs)
    assert c["q95"]["r_asked"] == sum(1 for p in pairs if p.get("r")) and c["rules"] == "q95-v1"
    assert all(p["r"]["call"] == p["call"] + ".r" for p in pairs if p.get("r"))


# ── 669 ─────────────────────────────────────────────────────────────────────────
def _mods(tmp_path, monkeypatch, args=None):
    import run_t95
    import score_t95
    for mod in (run_t95, score_t95):
        monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
    for k in ("POX_T88_N_GPU_LAYERS", "POX_T88_PORT", "POX_T88_VERSION"):
        monkeypatch.delenv(k, raising=False)
    n = {"mem": 0}

    def mem(*a, **k):
        n["mem"] += 1
        return {"mem_usage": f"{n['mem']}.0GiB / 7.7GiB", "mem_used_mib": 1024.0 * n["mem"], "block_io": "0B / 1GB"}
    monkeypatch.setattr(run_t95, "gpu_sample", lambda *a, **k: dict(GPU))
    monkeypatch.setattr(run_t95, "mem_sample", mem)
    monkeypatch.setattr(run_t95, "container_args", lambda *a, **k: list(args if args is not None else ["-m", "/models/x", *EXTRA]))
    return run_t95, score_t95


def _decoy(tmp_path):
    """試験用の写し（架空）。開かれないことを確かめる。"""
    p = tmp_path / "t94" / "r3_test.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("[]", encoding="utf-8")
    return str(tmp_path / "t94")


def _spy(monkeypatch):
    import builtins
    opened, real = [], builtins.open

    def spy(file, *a, **k):
        opened.append(os.path.abspath(str(file)) if isinstance(file, (str, os.PathLike)) else file)
        return real(file, *a, **k)
    monkeypatch.setattr(builtins, "open", spy)
    return opened


def test_t669_fake_llama_end_to_end(tmp_path, monkeypatch, capsys):
    run_t95, score_t95 = _mods(tmp_path, monkeypatch)
    t94 = _decoy(tmp_path)
    import check_server
    srv = _serve({5: "length"})
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        monkeypatch.setenv("POX_T88_PORT", str(srv.server_port))
        check_server.main(["--t95"])
        monkeypatch.delenv("POX_T88_PORT")
        shown = capsys.readouterr().out
        assert "質問の答えの形 11/11 を受け付けた" in shown and "主メモリの設定 入っている（--cache-ram 0・--ctx-checkpoints 0）" in shown
        opened = _spy(monkeypatch)
        n0 = len(srv.bodies)
        assert run_t95.main(["--url", url, "--check"]) == 0 and len(srv.bodies) == n0        # AI には何も聞かない
        srv.bodies.clear()
        srv.inject = {5: "length"}
        assert run_t95.main(["--url", url]) == 0
        with pytest.raises(SystemExit):                                                   # 1 回だけ
            run_t95.main(["--url", url])
        assert score_t95.main([]) == 0
    finally:
        srv.shutdown()
    assert not [p for p in opened if isinstance(p, str) and p.startswith(t94)]             # 試験用は開かない
    out = tmp_path / "t95" / "run"
    assert {"record.json", "calls.jsonl", "needs.jsonl", "pairs.jsonl", "results.json", "config.toml", "questions_config.toml"} <= set(os.listdir(out))
    assert open(out / "questions_config.toml", "rb").read() == open(os.path.join(ROOT, "config", "explain_v12.toml"), "rb").read()
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["version"] == "t95" and rec["version_key"].startswith("t95:") and rec["questions_version"] == "explain-v12"
    assert rec["questions_prompt_sha256"] == V03_SHA and rec["rules"] == "q95-v1" and rec["questions"]["rules"] == "q95-v1"
    assert rec["questions"]["max_tokens"] == 1000 and rec["versions"]["server_extra"] == EXTRA and rec["versions"]["container_args_has_extra"]
    assert rec["decoding"] == {"temperature": 0.0, "top_k": 1, "top_p": 1.0, "min_p": 0.0, "seed": 0, "repeat_penalty": 1.0,
                               "enable_thinking": False, "max_tokens_questions": 1000, "cache_prompt": False}
    assert rec["segments"][0]["mem_start"] and rec["segments"][0]["mem_end"]
    calls = _jsonl(out / "calls.jsonl")
    assert len(srv.bodies) == len(calls) == rec["calls"]
    for b, c in zip(srv.bodies, calls):                                                   # 4 回目と同じ生成の設定
        assert b["chat_template_kwargs"] == {"enable_thinking": False} and b["cache_prompt"] is False
        assert (b["temperature"], b["top_k"], b["top_p"], b["min_p"], b["seed"], b["repeat_penalty"], b["max_tokens"]) == (0.0, 1, 1.0, 0.0, 0, 1.0, 1000)
        assert "reasoning_effort" not in b and b["response_format"]["json_schema"]["schema"] == QS.schema(c["schema"])
        assert b["messages"][0]["content"] == c["prompt"]
    assert [i for i, c in enumerate(calls) if c["mem"] is not None] == list(range(0, len(calls), 10))     # 10 回ごとの主メモリ
    assert all(c["gpu"] == GPU for c in calls)
    rcalls = [c for c in calls if c["schema"] == "q_r"]
    assert rcalls and all(c["call"].endswith(".pair.r") for c in rcalls) and all(QS.sections(V03_SHA)["R"] in c["prompt"] for c in rcalls)
    res = json.load(open(out / "results.json", encoding="utf-8"))
    pairs = res["pairs"]
    assert len(pairs) == 50 and calls[5]["finish_reason"] == "length" and res["counts"]["form_fail_by"]["length"] == 1
    assert all(bool(p.get("r")) == ("same_kind" in (p["label_model_pre_r"], p["label_pre_r"])) for p in pairs)
    assert len(rcalls) == sum(1 for p in pairs if p.get("r")) and len(calls) == 10 + sum(1 for p in pairs if p["asked"]) + len(rcalls)
    assert any(p["ruled"] for p in pairs) and all(p["label_model_norules"] is not None or not p["asked"] for p in pairs)
    # 採点：数・id・札の名前だけ（文を出さない）
    sc = json.load(open(tmp_path / "t95" / "score_t95.json", encoding="utf-8"))
    b = sc["brief"]
    assert b["done"] and b["scored"] == 47 and b["post"]["overclaim_of"] == 17 and b["post"]["find_of"] == 30 and b["r"]["same_of"] == 9
    assert b["form_fail"]["of"] == len(calls) and b["form_fail"]["r"] == len(rcalls) and b["form_fail"]["n"] == 1
    assert sc["result"]["tune"] in ("うまくいった", "うまくいかなかった") and sc["result"]["r"] in ("使う", "使わない")
    assert sc["memory"]["samples"] == len(range(0, len(calls), 10)) and sc["rules"] == "q95-v1"
    assert not {x["id"] for x in sc["changed"]} & {"T006", "T012", "T045"}
    shown = capsys.readouterr().out
    body = json.dumps(sc, ensure_ascii=False)
    for t in _texts():
        assert t not in body and t not in shown
    assert "結果：調整は" in shown and "| 言い過ぎ |" in shown and "R：聞いた組" in shown


# ── 670 ─────────────────────────────────────────────────────────────────────────
def _strip(x):
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k != "seconds"}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def test_t670_server_down_on_r_stops_and_resumes(tmp_path, monkeypatch, capsys):
    srv = _serve_drop(())
    try:
        run_t95, _ = _mods(tmp_path / "a", monkeypatch)
        assert run_t95.main(["--url", f"http://127.0.0.1:{srv.server_port}"]) == 0
    finally:
        srv.shutdown()
    a = tmp_path / "a" / "t95" / "run"
    order = [c["call"] for c in _jsonl(a / "calls.jsonl")]
    want = json.load(open(a / "results.json", encoding="utf-8"))
    ri = next(i for i, c in enumerate(order) if c.endswith(".pair.r"))
    pid = order[ri][:-7]
    assert order[ri - 1] == pid + ".pair"
    srv = _serve_drop({ri, ri + 2})                                                        # R で断つ → 続き → その組の R でまた断つ
    url = f"http://127.0.0.1:{srv.server_port}"
    b = tmp_path / "b"
    try:
        run_t95, score_t95 = _mods(b, monkeypatch)
        out = b / "t95" / "run"
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t95.main(["--url", url])
        shown = capsys.readouterr().out
        rec = json.load(open(out / "record.json", encoding="utf-8"))
        assert rec["state"] == "error" and rec["error"] == "server" and not (out / "results.json").exists()
        assert "サーバーが返事をしませんでした。start_server.py --t95 で起動し直し、--resume で続けてください" in shown
        assert pid not in {p["id"] for p in _jsonl(out / "pairs.jsonl")}                     # その組の答えは記録しない
        assert score_t95.score(str(out))["result"] == {"tune": "決めない", "r": "決めない", "slow": "決めない"}
        with pytest.raises(SystemExit):                                                   # 同じ組で 2 回続けて
            run_t95.main(["--url", url, "--resume"])
        shown = capsys.readouterr().out
        assert f"同じ求め・組（{order[ri]}）が、続きから流しても 2 回続けて返事をしませんでした" in shown
        assert run_t95.main(["--url", url, "--resume"]) == 0
        sent = srv.posts
    finally:
        srv.shutdown()
    assert sent == len(order) + 4                                                         # 断たれた R 2 回と、聞き直した組の質問 2 回
    got = json.load(open(out / "results.json", encoding="utf-8"))
    assert _strip(got["pairs"]) == _strip(want["pairs"]) and _strip(got["needs"]) == _strip(want["needs"]) and got["counts"] == want["counts"]
    calls = _jsonl(out / "calls.jsonl")
    assert [c["call"] for c in calls if c.get("error")] == [order[ri], order[ri]]
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["resumes"] == 2 and rec["server_error_twice"] == order[ri]
    assert [s.get("orphan_calls") for s in rec["segments"][1:]] == [[order[ri - 1], order[ri]], [order[ri - 1], order[ri], order[ri - 1], order[ri]]]


# ── 671 ─────────────────────────────────────────────────────────────────────────
def _b(over=2, find=22, share=0.1, exact=30, pre=30, down=2, fixed=True, done=True, of=(17, 30, 9)):
    return {"done": done, "post": {"overclaim": over, "overclaim_of": of[0], "find": find, "find_of": of[1], "exact": exact},
            "pre_r": {"exact": pre}, "r": {"same_to_partial": down, "same_of": of[2]}, "form_fail": {"share": share}, "slow": {"fixed": fixed}}


def test_t671_lines_fixed_before_running():
    import score_t95 as S
    assert S.LINES == {"overclaim_max": 2, "find_min": 22, "form_fail_max": 0.1, "r_same_to_partial_max": 2, "slow_ratio_max": 2.0, "slow_n": 10}
    assert (S.PAIRS, S.SCORED, S.OF) == (50, 47, {"overclaim": 17, "find": 30, "same": 9}) and S.ASIDE == ("T006", "T012", "T045")
    v = lambda **k: S.verdict(_b(**k))[0]  # noqa: E731
    assert v() == {"tune": "うまくいった", "r": "使う", "slow": "直った"}
    for k in ({"over": 3}, {"find": 21}, {"share": 0.1001}, {"share": None}):
        assert v(**k)["tune"] == "うまくいかなかった"
    assert v(exact=29)["r"] == "使わない" and v(exact=31)["r"] == "使う" and v(down=3)["r"] == "使わない"
    assert v(fixed=False)["slow"] == "直っていない" and v(fixed=None)["slow"] == "決めない"
    assert v(done=False) == {"tune": "決めない", "r": "決めない", "slow": "決めない"}
    for of in ((16, 30, 9), (17, 31, 9), (17, 30, 8)):
        with pytest.raises(ValueError):
            S.verdict(_b(of=of))
    # 遅さ：誤りの呼び出しを除き、並びのはじめの 10 回と最後の 10 回の中央
    mk = lambda secs, err=(): [{"t_send": 0.0, "t_end": s, **({"error": "x"} if i in err else {})} for i, s in enumerate(secs)]  # noqa: E731
    assert S.slow(mk([2.0] * 10 + [9.0] * 5 + [4.0] * 10))["fixed"] is True
    assert S.slow(mk([2.0] * 10 + [4.1] * 10))["fixed"] is False
    assert S.slow(mk([2.0] * 10 + [99.0] + [4.0] * 10, err={10}))["last"] == 4.0
    assert S.slow(mk([2.0] * 19))["fixed"] is None and S.slow(mk([0.0] * 20))["fixed"] is None
    # 形の失敗は、答えを記録した求め・組・R の呼び出しが分母
    pairs = [{"asked": True, "fail": None, "r": {"asked": True, "fail": "json"}}, {"asked": True, "fail": "length", "r": None}, {"asked": False}]
    f = S.form_fails(pairs, {"N01": {"fail": None}})
    assert (f["n"], f["of"], f["need"], f["pair"], f["r"], f["by"]) == (2, 4, 1, 2, 1, {"json": 1, "length": 1})


# ── 672 ─────────────────────────────────────────────────────────────────────────
KIND = {"N01": "関心", "N02": "行い", "N03": "物など", "N04": "行い", "N05": "物など", "N06": "行い", "N07": "行い",
        "N08": "関心", "N09": "関心", "N10": "行い"}
GOLD_ANS = {("行い", "同じ"): {"A1": Y}, ("行い", "一部"): {"A2": Y}, ("行い", "補う"): {"A3": Y}, ("行い", "わからない"): {"A1": U},
            ("物など", "同じ"): {"B1": Y}, ("物など", "一部"): {"B2": Y}, ("物など", "わからない"): {"B1": U},
            ("関心", "同じ関心"): {"I1": Y}, ("関心", "同じ領域の行い"): {"I2": Y}, ("関心", "わからない"): {"I3": Y}}
# 指示書95 §0 の答えの型（A1 と A2・A1 と A3・B1・関心の語が無い I1・好きの語が無い I3・「紹介できます」に A1）と、落とした 6 組
SPECIAL = {"T009": {"A1": Y, "A2": Y}, "T017": {"A1": Y, "A3": Y}, "T019": {"A1": Y, "A3": Y}, "T022": {"B1": Y}, "T024": {"B1": Y},
           "T030": {"A2": Y}, "T040": {"I1": Y, "I2": Y}, "T042": {"I1": Y, "I2": Y}, "T036": {"I1": U, "I2": U, "I3": Y},
           "T043": {"I3": Y}, "T045": {"I3": Y}, "T013": {"B2": Y},
           "T005": {}, "T008": {}, "T010": {}, "T046": {}, "T047": {}, "T048": {}}


def _t93_like():
    """4 回目の形の記録（架空に組んだ答え。KAORU の答えではない）。"""
    out = []
    for p in R3.load():
        k = KIND[p["need_id"]]
        a = {q: N for q in QS.KIND_Q[k]}
        a.update(SPECIAL.get(p["id"], GOLD_ANS.get((k, p["label"]), {})))
        lab = QS.decide(k, a)[0]
        out.append({"id": p["id"], "need_id": p["need_id"], "asked": True, "fail": None, "kind_raw": k, "kind": k,
                    "answers": {**a, "C": "機械"}, "label_model": lab, "label": lab})
    return out


def _put_t93(local, pairs):
    run = os.path.join(local, "t93", "run")
    os.makedirs(run, exist_ok=True)
    json.dump({"state": "done", "version_key": "t93:架空"}, open(os.path.join(run, "record.json"), "w", encoding="utf-8"))
    with open(os.path.join(run, "pairs.jsonl"), "w", encoding="utf-8") as f:
        for p in pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    open(os.path.join(run, "needs.jsonl"), "w").close()
    open(os.path.join(run, "calls.jsonl"), "w").close()
    return run


def test_t672_reread_t93(tmp_path, monkeypatch, capsys):
    import score_t95
    monkeypatch.setattr(score_t95, "LOCAL", str(tmp_path))
    t94 = _decoy(tmp_path)
    run = _put_t93(str(tmp_path), _t93_like())
    before = {n: hashlib.sha256(open(os.path.join(run, n), "rb").read()).hexdigest() for n in os.listdir(run)}
    opened = _spy(monkeypatch)
    capsys.readouterr()
    assert score_t95.main(["--reread-t93"]) == 0
    shown = capsys.readouterr().out
    assert "指示書の値と同じでした" in shown
    r = json.load(open(tmp_path / "t95" / "reread_t93.json", encoding="utf-8"))
    assert r["same_as_instruction"] == {"before": True, "after": True} and r["table_diff"] == 0
    assert (r["before"]["overclaim_ids"], r["after"]["overclaim_ids"]) == (["T009", "T030"], ["T030"])
    assert (r["before"]["find"], r["after"]["find"], r["before"]["exact"], r["after"]["exact"]) == (24, 24, 30, 36)
    assert (r["before"]["strengthened"], r["after"]["strengthened_ids"]) == (4, ["T022", "T024"])
    assert [(x["id"], x["rules"]) for x in r["changed"]] == [("T009", ["M4"]), ("T017", ["§3"]), ("T019", ["§3"]), ("T040", ["M1"]),
                                                             ("T042", ["M1"]), ("T043", ["M3"])]
    assert {n: hashlib.sha256(open(os.path.join(run, n), "rb").read()).hexdigest() for n in os.listdir(run)} == before   # 書き換えない
    assert not [p for p in opened if isinstance(p, str) and p.startswith(t94)]
    for t in _texts():
        assert t not in shown and t not in json.dumps(r, ensure_ascii=False)
    # 違えば Claude に伝える
    pairs = _t93_like()
    p = next(x for x in pairs if x["id"] == "T046")                                   # 落とした組を見つけた形にすると、見つける力が 25
    p["answers"].update(A1=Y)
    p["label_model"] = p["label"] = "same_kind"
    _put_t93(str(tmp_path), pairs)
    assert score_t95.main(["--reread-t93"]) == 0
    assert "指示書の値と違います" in capsys.readouterr().out
    import shutil
    shutil.rmtree(os.path.join(str(tmp_path), "t93"))
    assert score_t95.main(["--reread-t93"]) == 1


# ── 673 ─────────────────────────────────────────────────────────────────────────
class _R:
    def __init__(self, rc, out):
        self.returncode, self.stdout = rc, out


def test_t673_startup_memory_settings(tmp_path, monkeypatch, capsys):
    import run_t95
    import start_server
    from t88_common import load_config
    for k in ("POX_T88_N_GPU_LAYERS", "POX_T88_PORT", "POX_T88_VERSION", "POX_MODEL_DIR"):
        monkeypatch.delenv(k, raising=False)
    cfg, env = load_config({}), {}
    old, _ = start_server.command(cfg, env)
    new, _ = start_server.command(cfg, env, True)
    assert new == old + EXTRA and cfg["t95"]["server_extra"] == EXTRA and "--cache-ram" not in old
    # docker inspect・stats の読み
    ok = lambda *a, **k: _R(0, json.dumps(["-m", "/models/x", *EXTRA]))  # noqa: E731
    assert run_t95.container_args(ok) == ["-m", "/models/x", *EXTRA]
    assert run_t95.container_args(lambda *a, **k: _R(1, "")) is None and run_t95.container_args(lambda *a, **k: _R(0, "壊れた")) is None

    def boom(*a, **k):
        raise FileNotFoundError("docker")
    assert run_t95.container_args(boom) is None
    assert run_t95.memory_flags_ok(["-m", "x", *EXTRA], EXTRA) == (True, "--cache-ram 0・--ctx-checkpoints 0")
    assert run_t95.memory_flags_ok(["-m", "x", "--cache-ram", "0"], EXTRA) == (False, "足りない：--ctx-checkpoints 0")
    assert run_t95.memory_flags_ok(["--cache-ram", "8192", "--ctx-checkpoints", "0"], EXTRA)[0] is False
    assert run_t95.memory_flags_ok(None, EXTRA)[0] is False
    st = json.dumps({"MemUsage": "7.1GiB / 7.7GiB", "MemPerc": "92.21%", "BlockIO": "1.2GB / 38.7GB", "CPUPerc": "3.5%"})
    m = run_t95.mem_sample(lambda *a, **k: _R(0, st + "\n"), cache={})
    assert m["mem_usage"] == "7.1GiB / 7.7GiB" and m["mem_used_mib"] == 7270.4 and m["mem_limit_mib"] == 7884.8
    assert m["disk_write_mib"] == round(38.7e9 / 2 ** 20, 1) and m["block_io"] == "1.2GB / 38.7GB"
    cache, n = {}, {"calls": 0}

    def missing(*a, **k):
        n["calls"] += 1
        raise FileNotFoundError("docker")
    assert run_t95.mem_sample(missing, cache) == {} and run_t95.mem_sample(missing, cache) == {} and n["calls"] == 1   # 取れなければ空
    assert run_t95.mem_sample(lambda *a, **k: _R(1, ""), cache={}) == {}
    # 主メモリの設定が無いサーバーでは、AI に何も聞かずに止まる
    run_t95, _ = _mods(tmp_path, monkeypatch, args=["-m", "/models/x"])
    srv = _serve()
    try:
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t95.main(["--url", f"http://127.0.0.1:{srv.server_port}", "--check"])
        with pytest.raises(SystemExit):
            run_t95.main(["--url", f"http://127.0.0.1:{srv.server_port}"])
        assert srv.bodies == [] and not (tmp_path / "t95").exists()
    finally:
        srv.shutdown()
    shown = capsys.readouterr().out
    assert "足りない：--cache-ram 0・--ctx-checkpoints 0（start_server.py --t95 で起動し直す）" in shown


# ── 674 ─────────────────────────────────────────────────────────────────────────
def test_t674_readme_and_config():
    text = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = text.split("## 6 回目（指示書95）")[1].split("\n---\n")[0]
    blocks = re.findall(r"```powershell\n(.*?)```", sec, re.S)
    lines = [b.strip() for b in blocks]
    assert all(len(b.strip().splitlines()) == 1 for b in blocks)                       # 1 つの枠に 1 行
    run = ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline", "cd scripts\\experiments\\t88_nemotron_pc",
           "py score_t95.py --reread-t93", "py start_server.py --t95", "py check_server.py --t95", "py run_t95.py --check", "py run_t95.py",
           "py score_t95.py", "docker stop pox-t88"]
    resume = ["cd $HOME\\pox-t88\\scripts\\experiments\\t88_nemotron_pc", "py start_server.py --t95", "py check_server.py --t95",
              "py run_t95.py --resume"]
    assert lines == run + resume
    assert "クリックすると" in sec and "Enter を 1 回押す" in sec and "git stash" in sec and "local/t94/" in sec
    assert "指示書の値と同じでした" in sec and "2 回続けて止まったら" in sec
    from t88_common import load_config
    t = load_config({})["t95"]
    assert t == {"questions_version": "explain-v12", "max_tokens": 1000, "out": "t95/run", "server_extra": EXTRA, "mem_every": 10}
    for name in ("run_t95.py", "score_t95.py"):                                         # 試験用のフォルダを読まない
        src = open(os.path.join(EXP, name), encoding="utf-8").read()
        assert "r3_test" not in src and '"t94"' not in src and "t94/" not in src.replace("local/t94/", "")
