"""指示書91 順1 — 質問の方式（explain-v10）：求めの質問・組の質問・答えの形・語句の確かめ・判定表・形の失敗・選ぶ段 v0.5。テスト 631〜640。
架空の文だけを使う（KAORU・PA の文は使わない）。モデルは動かさない（偽の推論先 tests/t91_fake.py）。

631 質問のプロンプト：sha256 固定・節ごとに指示書91 の文と一字同じ・例は指示書の表の文を「／」で分けたもの。
    選ぶ段 v0.5 は v0.4 から 1 行だけ違う（same_field を足し、fails_if を外す）。ほかのプロンプトは前のまま
632 答えの形：種類ごと・C の有り無しで別のスキーマ（10 個）。答えの欄は「はい・いいえ・わからない」だけ・語句が先・答えが後・C に語句は無い
633 プロンプトの組み立て：質問の並び・例・答えの形の行。置き場所は 1 回だけ置き換える。人の名前・番号・欄の名前・目的の種類・ラベルの名前を渡さない
634 写した語句の確かめ：そろえ方（NFC・空白・前後のかぎかっこと句読点）・2 字以上・原文に一字違わず・見る部分と重なる（need_quote は含まれるだけ）
635 判定表：全組み合わせ（行い 81・物など 27・関心 81・両方 729）を、別に書いたプログラム（scripts/t91_table_check.py）と比べて同じ
636 機械が決めること：種類を機械で決める部品（N3 だけを聞く）・先に外す（相手が「関心がある」で終わる）・否定の句だけの求めを外す
637 偽の推論先で最後まで通す：JSON 崩れ・欄の欠け・値の違い・上限・推論先の誤りと、語句の間違い 4 種類（空・原文に無い・重ならない・短すぎる）と
    need_quote の間違いを、わざと入れる → すべて機械で止まる。求めの質問の失敗はその求めの組すべて。向きの形の失敗が 1 割を超えたら止める
638 選ぶ段への受け渡し：same_field は共鳴の目的だけに渡して状態に数える・補完では渡さず「目的が補完」と残す・組の行に fails_if が無い
639 版 explain-v10：鍵・既定は explain-v07 のまま・ほかの版の鍵は前と同じ・設定の確かめ・版の記録・記録に文が入らない・流れのカード・replay は断る
640 推論先：スキーマを渡したときだけ response_format（JSON スキーマ）を送る。ほかの版の送る中身は前と同じ
641 追補1（q91-v2）：条件はラベルを下げず、印 condition_flag（違う・分からない・なし）で残す。今の機械の条件の確かめも印を「違う」にする。
    印が違う・分からないの組は記録だけして、選ぶ段にもカードにも渡さない。印の数をラベルごとに数える
"""
import hashlib
import json
import os
import re
import sys
import unicodedata

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import explanation as X  # noqa: E402
import t91_fake as FK  # noqa: E402
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import card as CD  # noqa: E402
from explain_pipeline import endpoint as EP  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402

Q_SHA = "acb05d68bcf5d4056123d4658198219d02bc281fa4a69e35af73fb2403a1b153"
SEL05_SHA = "4f0e88483d83705736e0ae223b118a276cab31b078b38a0401b1ff2324552e78"
SCHEMAS_SHA = "ed7b9eadc1745e1142b56a838ff773091738e54eec75e6efb294715af93b642b"
INSTR = open(os.path.join(ROOT, "docs", "instructions", "91.md"), encoding="utf-8").read()


def _cfg():
    return RT.load(env={}, version="explain-v10")


def _run(sid, ep, spec=None):
    cfg = _cfg()
    return RN.run_pair(spec or SY.all_pairs()[sid], ep, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                       select_sha=cfg["prompts"]["select_sha256"], strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg),
                       questions=True)


def _pairs(rec):
    return {p["cand"]: p for d in rec["questions"].values() for p in d["pairs"]}


def test_t631_question_prompt_is_the_instruction_text():
    raw = open(QS.FILE, encoding="utf-8").read()
    assert hashlib.sha256(raw.encode("utf-8")).hexdigest() == Q_SHA == QS.SHA256 == PR.QUESTIONS_SHA256
    assert PR.label_file(Q_SHA) == QS.FILE and PR.is_questions(Q_SHA) and not PR.is_batched(Q_SHA)
    s = QS.sections()
    assert set(s) == {"NEED", "PAIR", "N1", "N2", "N3", "A1", "A2", "A3", "B1", "B2", "I1", "I2", "I3", "C",
                      "EX 行い", "EX 物など", "EX 関心", "EX 両方"}
    need = s["NEED"].replace("@@QUESTIONS@@", "\n".join(s[q] for q in QS.NEED_Q)).replace("@@FORMAT@@", QS.fmt(QS.need_fields(False)))
    assert need in INSTR                                                     # §2 の枠（N1〜N3 と答えの形を入れたもの）
    assert s["PAIR"] in INSTR                                                # §3-1 の共通の文
    for q in ("N1", "N2", "N3", "A1", "A2", "A3", "B1", "B2", "I1", "I2", "I3", "C"):
        assert s[q] in INSTR
    # 例：指示書 §3-3 の表の行を「／」で分けた文（「× …」だけの片は、前の求めの続き）
    rows = dict(re.findall(r"^\| (行い|物など|関心|両方) \| (.+) \|$", INSTR, re.M))
    for kind, row in rows.items():
        lines = [re.sub(r"^(- |　)", "", x) for x in s["EX " + kind].splitlines()]
        assert lines == row.split("／")
    assert '{"need_quote": "…", "A1_quote": "…", "A1": "…", "A2_quote": "…", "A2": "…", "A3_quote": "…", "A3": "…", "C": "…"}' in INSTR
    assert QS.fmt(QS.pair_fields("行い", True)) in INSTR                    # §3-4 の答えの形と同じ
    # 選ぶ段 v0.5：v0.4 から 1 行だけ違う（ラベルの説明に same_field を足し、fails_if を外す）
    v04 = PR.template(PR.SELECT_FILE_V04, PR.SELECT_SHA256_V04).splitlines()
    v05 = PR.template(PR.SELECT_FILE_V05, SEL05_SHA).splitlines()
    diff = [(a, b) for a, b in zip(v04, v05) if a != b]
    assert len(v04) == len(v05) and len(diff) == 1
    a, b = diff[0]
    assert "fails_if" in a and "fails_if" not in b and "same_field＝同じ対象についての行い（関心があるとは書いていない）" in b
    assert b.replace("／same_field＝同じ対象についての行い（関心があるとは書いていない）", "") == a.replace("・fails_if。", "。")
    assert "fails_if" not in "\n".join(v05) and PR.select_file(SEL05_SHA) == PR.SELECT_FILE_V05
    # ほかのプロンプトは前のまま
    for path, sha in ((PR.LABEL_FILE, PR.LABEL_SHA256), (PR.LABEL_FILE_V04, PR.LABEL_SHA256_V04), (PR.SELECT_FILE_V04, PR.SELECT_SHA256_V04),
                      (PR.SELECT_FILE_V03, PR.SELECT_SHA256_V03), (PR.SELECT_FILE, PR.SELECT_SHA256), (PR.SELECT_FILE_V01, PR.SELECT_SHA256_V01)):
        PR.template(path, sha)


def test_t632_answer_schemas():
    assert len(QS.SCHEMAS) == 10 and QS.SCHEMAS_SHA256 == SCHEMAS_SHA
    assert set(QS.SCHEMAS) == {"q_need", "q_need_n3"} | {f"q_pair_{k}{c}" for k in ("act", "thing", "interest", "both") for c in ("", "_c")}
    for name, sc in QS.SCHEMAS.items():
        props = list(sc["properties"])
        assert sc["required"] == props and sc["additionalProperties"] is False and sc["type"] == "object"
        for i, f in enumerate(props):
            if f.endswith("_quote"):
                assert sc["properties"][f] == {"type": "string"}
                if f != "need_quote":
                    assert props[i + 1] == f[:-6]                              # 語句が先・答えが後
            else:
                assert sc["properties"][f] == {"type": "string", "enum": ["はい", "いいえ", "わからない"]}
        assert "C_quote" not in props                                          # C に写す語句は求めない
        assert ("C" in props) == name.endswith("_c")
    assert list(QS.SCHEMAS["q_need"]["properties"]) == ["N1_quote", "N1", "N2_quote", "N2", "N3_quote", "N3"]
    assert list(QS.SCHEMAS["q_need_n3"]["properties"]) == ["N3_quote", "N3"]
    assert list(QS.SCHEMAS["q_pair_both_c"]["properties"]) == ["need_quote", "A1_quote", "A1", "A2_quote", "A2", "A3_quote", "A3",
                                                                "B1_quote", "B1", "B2_quote", "B2", "C"]
    assert list(QS.SCHEMAS["q_pair_interest"]["properties"]) == ["need_quote", "I1_quote", "I1", "I2_quote", "I2", "I3_quote", "I3"]


def test_t633_prompt_building():
    s = QS.sections()
    full, n3 = QS.need_prompt("架空の文の全体。", "架空の見る部分", False), QS.need_prompt("架空の文の全体。", "架空の見る部分", True)
    assert all(s[q] in full for q in QS.NEED_Q) and s["N3"] in n3 and s["N1"] not in n3 and s["N2"] not in n3
    assert full.rstrip().endswith(QS.fmt(QS.need_fields(False))) and n3.rstrip().endswith('{"N3_quote": "…", "N3": "…"}')
    assert "文の全体：「架空の文の全体。」\n見る部分：「架空の見る部分」" in full
    for kind in QS.KINDS:
        for c in (False, True):
            p = QS.pair_prompt("求めの架空の文。", "求めの架空", "相手の架空の文。", "相手の架空", kind, c)
            qs = list(QS.KIND_Q[kind]) + (["C"] if c else [])
            block = p[p.find("文が広すぎて"):p.find("\n例\n")]
            assert [m for m in re.findall(r"^([ABIC]\d?)：", block, re.M)] == qs
            assert s["EX " + kind] in p and p.rstrip().endswith(QS.fmt(QS.pair_fields(kind, c)))
            assert "@@" not in p
    # 置き場所は 1 回だけ置き換える（人の文に @@…@@ があっても、そのまま）
    p = QS.need_prompt("文に@@QUESTIONS@@と書いた。", "@@FORMAT@@", False)
    assert p.count("@@QUESTIONS@@") == 1 and p.count("@@FORMAT@@") == 1 and s["N1"] in p
    # 人の名前・番号・欄の名前・目的の種類・ラベルの名前を渡さない
    sp = SY.all_pairs()["synM_kyomei"]
    ep = FK.FakeQ(keep_prompts=True)
    _run("synM_kyomei", ep)
    qp = [p for p in ep.prompts if FK.parse_prompt(p)["stage"] != "select"]
    assert qp and len(qp) == sum(1 for c in ep.calls if c["stage"] != "select")
    for p in qp:
        assert not any(n in p for n in sp["names"])
        assert not re.search(r"\b[NOCPQ]\d{2,3}\b", p)
        assert not re.search(r"necessity|purpose|offer|interest|state\.|experience", p)
        assert "補完" not in p and "共鳴" not in p
        assert not any(w in p for w in QS.LINKS + ("topic_only", "resolves"))


def test_t634_quote_check():
    u = {"sentence": "地域の集会所を、月に二回借りられる。", "part": "月に二回借りられる。", "start": 8, "end": 18}
    assert u["sentence"][u["start"]:u["end"]] == u["part"]
    assert QS.check_quote("月に二回", u) is None
    assert QS.check_quote("「月に 二回」。", u) is None                         # 空白・前後のかぎかっこと句読点を除く
    assert QS.check_quote("集会所を、月に", u) is None                          # 少しでも重なればよい
    assert QS.check_quote("地域の集会所", u) == "見る部分と重ならない"
    assert QS.check_quote("地域の集会所", u, overlap=False) is None             # need_quote は一文に含まれるだけでよい
    assert QS.check_quote("週に三回", u) == "原文に無い"
    assert QS.check_quote("月", u) == "短すぎる" and QS.check_quote("「月」", u) == "短すぎる"
    assert QS.check_quote("", u) == "空" and QS.check_quote("「」。", u) == "空" and QS.check_quote(None, u) == "空"
    assert QS.check_quote("　\n ", u) == "空"
    # NFC：分けて書いた濁点（か＋゛）も、合わせた字と同じに見る
    v = {"sentence": "がっこうで教える。", "part": "がっこうで教える。", "start": 0, "end": 9}
    assert QS.check_quote(unicodedata.normalize("NFD", "がっこう"), v) is None
    assert QS.norm_quote(" 「a b」、") == "ab" and QS.MIN_QUOTE == 2
    assert set(QS.QUOTE_FAILS) == {"空", "原文に無い", "見る部分と重ならない", "短すぎる"}


def test_t635_decision_table_matches_independent_program():
    import t91_table_check as TC
    res = TC.check(QS.decide, QS.condition_flag)
    assert {k: v["n"] for k, v in res.items()} == {"行い": 81, "物など": 27, "関心": 81, "両方": 729}
    assert all(v["diff"] == 0 and v["flag_diff"] == 0 and v["c_dependent"] == 0 for v in res.values())   # C はラベルに関わらない（追補1）
    assert TC.main() == 0
    Y, N, U = QS.YES, QS.NO, QS.UNK
    assert QS.decide("行い", {"A1": N, "A2": Y, "A3": Y, "C": Y}) == ("partial", None, "A2")
    assert QS.decide("行い", {"A1": Y, "A2": N, "A3": N, "C": U}) == ("same_kind", None, "A1")           # 前は わからない（条件）
    assert QS.decide("行い", {"A1": N, "A2": U, "A3": N, "C": Y}) == ("unclear", "AI の答え", None)
    assert QS.decide("物など", {"B1": N, "B2": N, "C": N}) == ("irrelevant", None, None)
    assert QS.decide("関心", {"I1": N, "I2": N, "I3": Y, "C": Y}) == ("unclear", "AI の答え", "I3")
    assert QS.decide("関心", {"I1": N, "I2": Y, "I3": N, "C": Y})[0] == "same_field"
    both = {"A1": Y, "A2": N, "A3": Y, "B1": N, "B2": N, "C": Y}
    assert QS.decide("両方", both) == ("partial", None, "片方だけ（A1）")
    assert QS.decide("両方", {**both, "A1": N, "B2": Y}) == ("partial", None, "一部の作業（B2）")
    assert QS.decide("両方", {**both, "B1": Y})[0] == "same_kind"
    assert QS.decide("両方", {**both, "A1": N})[0] == "relational"


def test_t636_machine_kinds_prefilter_and_negation():
    sp = SY.all_pairs()["synM_kyomei"]
    F, META = FL.pair_fields(sp["a"], sp["b"])
    atoms = AT.build_atoms(F, META)
    side = [a for a in atoms if a["kind"] == "側"]
    for a in side:
        mk = QS.machine_kind(a, META)
        if ".purpose." in a["field"]:
            assert mk == {"補完": "行い", "共鳴": "関心"}[META[a["field"]]["目的の種類"]]
        elif re.search(r"(関心|興味)がある人", a["text"]):
            assert mk == "関心"
        else:
            assert mk is None
    ep = FK.FakeQ(keep_prompts=True)
    out, rec = _run("synM_kyomei", ep)
    needs = [n for d in rec["questions"].values() for n in d["needs"]]
    assert all(n["schema"] == ("q_need_n3" if n["machine_kind"] else "q_need") for n in needs)
    assert {n["kind_raw"] for n in needs if n["machine_kind"]} <= {"行い", "関心"}
    # 先に外す：相手が「関心がある」で終わり、求めが関心でない組は聞かずに関係なし
    A = {a["id"]: a for a in atoms}
    pre = [p for p in _pairs(rec).values() if p["detail_model"] == "先に外す（関心がある）"]
    assert pre and all(not p["asked"] and p["label_model"] == "irrelevant" and p["kind_raw"] != "関心" for p in pre)
    assert all(QS.OFFER_INTEREST_END.search(A[p["offer"]]["text"]) for p in pre)
    asked = [p for p in _pairs(rec).values() if p["asked"]]
    assert not any(QS.OFFER_INTEREST_END.search(A[p["offer"]]["text"]) and p["kind_raw"] != "関心" for p in asked)
    assert QS.OFFER_INTEREST_END.search("架空の祭りに関心がある") and QS.OFFER_INTEREST_END.search("架空の祭りに関心があります。")
    assert not QS.OFFER_INTEREST_END.search("架空の祭りに興味がある")              # 指示書 §4-1 は「関心がある」だけ
    assert not QS.OFFER_INTEREST_END.search("架空の祭りに関心がある人と話してきた")
    # 種類がわからない求めの組は聞かない（すべて わからない・求めの種類）
    unk = [p for p in _pairs(rec).values() if p["kind_raw"] == QS.KIND_UNKNOWN]
    assert unk and all(not p["asked"] and p["label"] == p["label_model"] == "unclear" and p["reason"] == "求めの種類" for p in unk)
    # 否定の句だけの求めは外す（C4 と同じ）：聞かない・ラベルを付けない
    neg = json.loads(json.dumps(sp))
    neg["a"]["purposes"][0]["向かう先"] = "派手な宣伝ではなく、町工場の技を残したい"              # 目的の文は「〜ではなく、」で部品が分かれる
    F2, META2 = FL.pair_fields(neg["a"], neg["b"])
    a2 = AT.build_atoms(F2, META2)
    keep, drop = QS.need_atoms(a2, "A", F2)
    assert len(drop) == 1 and drop[0]["text"].endswith("ではなく") and len(keep) == 3
    ep2 = FK.FakeQ()
    out2, rec2 = _run("synM_kyomei", ep2, spec=neg)
    ex = [p for p in _pairs(rec2).values() if p["label"] == "excluded"]
    assert ex and all(not p["asked"] and p["need"] == drop[0]["id"] for p in ex)
    assert rec2["questions"]["N_by_O"]["negation_only"] == 1
    assert not any(n["atom"] == drop[0]["id"] for n in rec2["questions"]["N_by_O"]["needs"])


def _first_pass(sid):
    ep = FK.FakeQ(keep_prompts=True)
    _out, rec = _run(sid, ep)
    return ep, rec


def test_t637_fake_end_to_end_with_injected_errors():
    sid = "synL"
    ep0, rec0 = _first_pass(sid)
    calls = [(c["i"], c["schema"], FK.parse_prompt(p)) for c, p in zip(ep0.calls, ep0.prompts)]
    order = [i for i, sc, p in calls if p["stage"] == "pair"]
    # 語句の「重ならない」は、相手の一文が見る部分より長い組で入れる
    over = [i for i in order if FK.outside(calls[i][2]["sentence"], calls[i][2]["part"])]
    plan = {}
    kinds = ["json", "missing", "value", "length", "q_empty", "q_absent", "q_short", "q_need"]
    free = [i for i in order if i not in over[:1]]
    for k, kind in enumerate(kinds):
        plan[free[k * 5]] = kind
    plan[over[0]] = "q_nooverlap"
    ep = FK.FakeQ(lambda i, p, s: plan.get(i), keep_prompts=True)
    out, rec = _run(sid, ep)
    reqs = rec["requests"]
    pairs = {p["call"]: p for d in rec["questions"].values() for p in d["pairs"] if p["call"]}
    want_q = {"q_empty": "空", "q_absent": "原文に無い", "q_nooverlap": "見る部分と重ならない", "q_short": "短すぎる", "q_need": "need_quote"}
    for i, kind in plan.items():
        p = pairs[reqs[i]["id"]]
        if kind in FK.FORM:                                                     # 形の失敗：その組だけ わからない（両方のラベル）
            assert p["fail"] == kind and p["label_model"] == p["label"] == "unclear" and p["reason"] == p["reason_model"] == "形の失敗"
        else:                                                                    # 語句の間違い：AI の答えのままは付く・確かめの後は下げる
            assert p["fail"] is None and p["label_model"] == "same_kind" and p["label"] == "unclear" and p["reason"] == "語句の確かめ"
            assert set(p["demoted"]) == set(QS.KIND_Q[p["kind_raw"]]) and set(p["demoted"].values()) == {want_q[kind]}
            if kind == "q_need":
                assert p["need_quote_fail"] == "原文に無い"
            assert p["answers"]["C"] in (QS.YES, "機械")                       # C は下げない
    q = rec["counts"]["questions"]
    assert q["form_fail_by"] == {"json": 1, "length": 1, "missing": 1, "value": 1}
    assert {"空", "原文に無い", "見る部分と重ならない", "短すぎる"} <= set(q["quote_fails"]) and q["need_quote_fails"] == {"原文に無い": 1}
    assert q["directions_ok"] == {"N_by_O": True, "O_by_N": True}                # 4 / 送った回数 は 1 割以下
    assert q["yes_demoted"] > 0 and 0 < q["yes_demoted_share"] < 1
    # 「いいえ」は下げない
    for p in pairs.values():
        for qq, v in p["answers"].items():
            if v != QS.YES:
                assert qq not in p["demoted"]
    # 求めの質問が失敗したら、その求めの組をすべて わからない（形の失敗）。聞かない
    need_i = next(i for i, sc, p in calls if sc == "q_need")
    ep2 = FK.FakeQ(lambda i, p, s: "json" if i == need_i else None)
    out2, rec2 = _run(sid, ep2)
    nd = next(n for d in rec2["questions"].values() for n in d["needs"] if n["fail"] == "json")
    mine = [p for p in _pairs(rec2).values() if p["need"] == nd["atom"]]
    assert mine and all(not p["asked"] and p["label"] == "unclear" and p["reason"] == "形の失敗" for p in mine)
    # 向きの中で形の失敗が送った回数の 1 割を超えたら、その向きを止める（選ぶ段に渡さない）。もう一つの向きは使う
    n_dir = [i for i, sc, p in calls if p["stage"] == "pair" and rec0["requests"][i]["question"]["dir"] == "N_by_O"]
    bad = set(n_dir[:int(len(n_dir) * 0.2)])
    ep3 = FK.FakeQ(lambda i, p, s: "missing" if i in bad else None)
    out3, rec3 = _run(sid, ep3)
    q3 = rec3["counts"]["questions"]
    assert q3["directions_ok"] == {"N_by_O": False, "O_by_N": True}
    assert out3["select"]["A_need"].get("skipped") == "label_failed" and out3["select"]["B_need"]["text"]
    assert out3["label"]["N_by_O"]["text"] is None and out3["label"]["O_by_N"]["questions"] is True and json.loads(out3["label"]["O_by_N"]["text"])["labels"]
    assert q3["by_direction"]["N_by_O"]["form_fail"] / q3["by_direction"]["N_by_O"]["sent"] > QS.FORM_FAIL_SHARE
    # 本番の make_pair：止めた向きがあれば作らない（failed）・推論先の誤りは予定に残す（pending）
    import explain_service as XSV

    class Ctx:
        def inputs_of(self, k):
            sp = SY.all_pairs()[sid]
            return {"x1": sp["a"], "x2": sp["b"]}[k]

        def name_of(self, k):
            return ""

    assert XSV.make_pair("x1", "x2", Ctx(), FK.FakeQ(lambda i, p, s: "missing" if i in bad else None), _cfg()) == \
        {"status": "failed", "reason": "questions"}
    assert XSV.make_pair("x1", "x2", Ctx(), FK.FakeQ(lambda i, p, s: "error" if i == 3 else None), _cfg())["status"] == "pending"
    ok = XSV.make_pair("x1", "x2", Ctx(), FK.FakeQ(), _cfg())
    assert ok["status"] == "done" and all(X.is_pipeline(c) for c in ok["cards"].values())


def test_t638_select_handoff_same_field():
    ep = FK.FakeQ(keep_prompts=True)
    out, rec = _run("synM_kyomei", ep)
    sel = [p for p in ep.prompts if FK.parse_prompt(p)["stage"] == "select"]
    assert len(sel) == 2 and not any("fails_if" in p for p in sel)
    blocks = [b for p in sel for b in re.split(r"\n\n(?=## 目的 )", p[p.find("## 目的 "):])]
    for b in blocks:
        rows = re.findall(r"^  - P\d{3}：.*$", b, re.M)
        assert all(r.count("・") == 2 for r in rows)                          # 番号・ラベル・根拠の種類だけ（fails_if が無い）
        if "（補完" in b.splitlines()[0]:
            assert not any("・same_field・" in r for r in rows)
    assert any("・same_field・" in r for b in blocks if "（共鳴）" in b.splitlines()[0] for r in re.findall(r"^  - .*$", b, re.M))
    prs = _pairs(rec)
    sp = SY.all_pairs()["synM_kyomei"]
    F, META = FL.pair_fields(sp["a"], sp["b"])
    atoms = AT.build_atoms(F, META)
    kinds = {a: p["kind"] for w in ("A", "B") for p in PR.purposes(atoms, F, META, w) for a in p["side_ids"]}
    sf = [p for p in prs.values() if p["label"] == "same_field"]
    assert sf
    for p in sf:
        assert p.get("not_passed") == (None if kinds[p["need"]] == "共鳴" else "目的が補完")
    assert rec["counts"]["questions"]["same_field_not_passed"] == sum(1 for p in sf if kinds[p["need"]] != "共鳴") > 0
    # 状態：共鳴の目的では same_field も数える（補完では数えない）。partial は数えない
    A = {a["id"]: a for a in atoms}
    res_p = next(p for p in PR.purposes(atoms, F, META, "B") if p["kind"] == "共鳴")
    left = res_p["side_ids"][0]
    right = next(a["id"] for a in atoms if a["who"] == "A" and a["kind"] in ("力", "関心") and not a["exclude"])
    lab = {"C900": {"cand": {"pair": "C900", "dir": "O_by_N", "cell": "A", "left": left, "right": right}, "link": "same_field",
                    "final": "same_field", "why": [], "lab": {}}}
    on = CD.base_purposes("B", "B", "O_by_N", lab, atoms, F, META, same_field=True)
    off = CD.base_purposes("B", "B", "O_by_N", lab, atoms, F, META)
    p_on = next(p for p in on if p["kind"] == "共鳴")
    assert p_on["status"] == "explained" and p_on["elements"][0]["relation"] == ("R4" if A[right]["kind"] == "関心" else
                                                                                 CD.REL5[A[right]["basis"]])
    assert next(p for p in off if p["kind"] == "共鳴")["status"] == "not_covered"
    comp_p = next(p for p in PR.purposes(atoms, F, META, "A") if p["kind"] == "補完")
    lab2 = {"C901": {"cand": {"pair": "C901", "dir": "N_by_O", "cell": "A", "left": comp_p["side_ids"][0],
                              "right": next(a["id"] for a in atoms if a["who"] == "B" and a["kind"] == "力")},
                     "link": "same_field", "final": "same_field", "why": [], "lab": {}}}
    assert all(not p["elements"] for p in CD.base_purposes("A", "A", "N_by_O", lab2, atoms, F, META, same_field=True))
    lab3 = {k: {**v, "final": "partial", "link": "partial"} for k, v in lab.items()}
    assert next(p for p in CD.base_purposes("B", "B", "O_by_N", lab3, atoms, F, META, same_field=True)
                if p["kind"] == "共鳴")["status"] == "not_covered"
    # ① に same_field が入ったら消す（この版だけ）
    assert CD.strip_label_words("{O}は same_field の人で、関われる可能性があります。", {}, CD.LABEL_WORD_RE_Q).count("same_field") == 0
    assert "same_field" in CD.strip_label_words("same_field", {})                  # ほかの版の消し方は前のまま


def test_t639_version_v10_records_and_display():
    import explain_service as XSV
    keys = {v: RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) for v in RT.VERSIONS}
    assert keys["explain-v06"].startswith("explain-v06:38512d95") and keys["explain-v07"].startswith("explain-v07:331fa7d5")
    assert keys["explain-v08"].startswith("explain-v08:89bdbfb9") and keys["explain-v09"].startswith("explain-v09:7256a09c")
    assert keys["p81"].startswith("p81:e042b6f5") and keys["explain-v10"].startswith("explain-v10:985b717b")
    assert RT.DEFAULT_VERSION == "explain-v07" and RT.version_of({}) == "explain-v07"
    cfg = _cfg()
    assert RT.questions(cfg) == QS.RULES_VERSION == "q91-v2" and RT.cells(cfg) == ("A",) and RT.label_batch(cfg) is None
    assert cfg["prompts"] == {"label_sha256": Q_SHA, "select_sha256": SEL05_SHA} and RT.guards(cfg) == "g89-v1"
    for v in ("explain-v06", "explain-v07", "explain-v08", "explain-v09", "p81"):
        assert RT.questions(RT.load(env={}, version=v)) is None
    rec = RT.version_record(cfg, "hf_jobs")
    assert rec["questions"]["rules"] == "q91-v2" and rec["questions"]["schemas_sha256"] == SCHEMAS_SHA
    assert rec["questions"]["schemas"] == {k: QS.schema_sha256(k) for k in QS.SCHEMAS}
    # 設定が合わなければ読まない
    for bad in ({"cells": "ABC"}, {"questions": "q00"}, {"questions": ""}):
        c = json.loads(json.dumps({k: v for k, v in cfg.items() if not k.startswith("_")}))
        c["pipeline"].update(bad)
        with pytest.raises(ValueError):
            RT.questions(c)
    c = json.loads(json.dumps({k: v for k, v in cfg.items() if not k.startswith("_")}))
    c["prompts"]["select_sha256"] = PR.SELECT_SHA256_V04
    with pytest.raises(ValueError):
        RT.questions(c)
    with pytest.raises(ValueError):
        RN.run_pair(SY.all_pairs()["synS"], FK.FakeQ(), cells=("A", "B", "C"), questions=True)
    # 記録には数・番号・答えの語だけ（部品の文・写した語句が入らない）。写した語句は outputs にだけ
    sp = SY.all_pairs()["synS10"]
    out, rr = _run("synS10", FK.FakeQ())
    F, META = FL.pair_fields(sp["a"], sp["b"])
    texts = [a["text"] for a in AT.build_atoms(F, META)]
    dump = json.dumps(rr, ensure_ascii=False)
    pieces = {t[i:i + 8] for t in texts for i in range(max(0, len(t) - 7))}
    assert not [p for p in pieces if p in dump]
    assert out["questions"]["N_by_O"]["pairs"] and json.dumps(out["questions"], ensure_ascii=False)
    q = rr["counts"]["questions"]
    for k in ("calls", "prompt_tokens", "completion_tokens", "labels_model", "labels", "reasons", "need_kinds_raw", "need_kinds",
              "yes_demoted_share", "same_field_not_passed", "rules", "schemas_sha256", "prompt_sha256"):
        assert k in q
    one = next(p for d in rr["questions"].values() for p in d["pairs"] if p["asked"])
    for k in ("answers", "label_model", "label", "reason", "prompt_tokens", "completion_tokens", "seconds"):
        assert k in one
    assert q["calls"]["total"] == sum(1 for r in rr["requests"] if r["stage"] == "label")
    # v10 のカードは流れのカード（形の決まりを当てない）。replay は断る
    for card in out["cards"].values():
        assert card["generation"]["prompt1_sha"] == Q_SHA and card["generation"]["prompt2_sha"] == SEL05_SHA and X.is_pipeline(card)
    assert any(X.showable(X.check(c, names=())[0]) for c in out["cards"].values())
    rp = XSV.replay("x1", "x2", None, {}, {}, cfg=cfg)
    assert rp["stored"] is False and rp["diffs"][0]["kind"] == "版"


def test_t640_endpoint_sends_schema_only_when_given():
    ep = EP.LocalHttp(base_url="http://127.0.0.1:1", stream=False)
    plain = ep.body("文", 100)
    assert "response_format" not in plain and plain == ep.body("文", 100, None)
    sc = {"name": "q_need", "schema": QS.SCHEMAS["q_need"]}
    b = ep.body("文", 100, sc)
    assert b["response_format"] == {"type": "json_schema", "json_schema": {"name": "q_need", "schema": QS.SCHEMAS["q_need"], "strict": True}}
    assert {k: v for k, v in b.items() if k != "response_format"} == plain
    # 推論先が 2 つの引数しか取らない（前の形）なら、スキーマの無い版はそのまま動く
    calls = []

    class Old:
        def complete(self, prompt, max_tokens):
            calls.append(1)
            return {"text": "{}", "reasoning": "", "finish_reason": "stop"}

    r, rr = RN._call(Old(), "label", "N_by_O", "文", 10, 0.0, lambda: 0.0)
    assert calls == [1] and rr["error"] is None


def _whole(t):
    return {"sentence": t, "part": t, "start": 0, "end": len(t)}


def test_t641_condition_flag_keeps_label_and_holds_pair(monkeypatch):
    Y, N, U = QS.YES, QS.NO, QS.UNK
    assert QS.RULES_VERSION == "q91-v2" and "条件" not in QS.REASONS and QS.CONDITION_FLAGS == ("なし", "違う", "分からない")
    # 印：つながりのあるラベルだけ。C いいえ → 違う・わからない → 分からない・はい／聞かない → なし・機械の条件の確かめ → 違う
    for lab in QS.FLAG_LINKS:
        assert [QS.condition_flag(lab, c) for c in (Y, N, U, None)] == ["なし", "違う", "分からない", "なし"]
        assert QS.condition_flag(lab, Y, clash=True) == QS.condition_flag(lab, None, clash=True) == "違う"
    for lab in ("unclear", "irrelevant", "excluded", None):
        assert {QS.condition_flag(lab, c, k) for c in (Y, N, U, None) for k in (False, True)} == {"なし"}
    # 組の質問 1 回（ask_pair）：架空の求めと相手の文。種類は行い・N3 はい（C を聞く）
    need = "地域で、古い自転車を直せる人。"
    offer = "古い自転車を直してきました。"

    def send_with(c, offer_text=offer):
        def send(call, prompt, name):
            assert name == "q_pair_act_c"
            d = {"need_quote": need, "A1_quote": offer_text, "A1": Y, "A2_quote": "", "A2": N, "A3_quote": "", "A3": N, "C": c}
            return {"text": json.dumps(d, ensure_ascii=False), "finish_reason": "stop"}, {"prompt_tokens": 9, "completion_tokens": 9}
        return send
    nd = {"fail": None, "kind_raw": "行い", "kind": "行い", "answers": {"N1": Y, "N2": N, "N3": Y}}
    for c, want in ((N, "違う"), (U, "分からない"), (Y, "なし")):
        pr, q = QS.ask_pair(send_with(c), "x", nd, _whole(need), _whole(offer), pr=QS.new_pair(cand="C001"))
        assert pr["label_model"] == pr["label"] == "same_kind" and pr["reason"] is None          # 下げない
        assert pr["condition_flag_model"] == pr["condition_flag"] == want and pr["answers"]["C"] == c
        assert QS.held({"C001": pr}) == ({"C001": QS.HOLD[want]} if want != "なし" else {})
    # 今の機械の条件の確かめ（表 §7：求めに「地域で」・相手に「オンラインで」）：下げずに確かめの後の印を「違う」
    far = "オンラインで古い自転車を直してきました。"
    pr, _ = QS.ask_pair(send_with(Y, far), "x", nd, _whole(need), _whole(far), pr=QS.new_pair(cand="C002"))
    assert pr["cond_clash"] and pr["label"] == "same_kind" and pr["reason"] is None and pr["machine"] == []
    assert pr["condition_flag_model"] == "なし" and pr["condition_flag"] == "違う" and QS.held({"C002": pr}) == {"C002": "条件が違う"}
    # 関門（§1）は前のまま わからない（今の機械の確かめ）に下げ、印は なし
    pr, _ = QS.ask_pair(send_with(N), "x", nd, _whole(need), _whole(offer), gate=True, pr=QS.new_pair(cand="C003"))
    assert pr["label"] == "unclear" and pr["reason"] == "今の機械の確かめ" and pr["condition_flag"] == "なし"
    assert pr["label_model"] == "same_kind" and pr["condition_flag_model"] == "違う"
    # N3 いいえ：C は聞かない → 印は なし
    nd3 = {**nd, "answers": {"N1": Y, "N2": N, "N3": N}}

    def send_noc(call, prompt, name):
        assert name == "q_pair_act" and "C" not in QS.pair_fields("行い", False)
        d = {"need_quote": need, "A1_quote": offer, "A1": Y, "A2_quote": "", "A2": N, "A3_quote": "", "A3": N}
        return {"text": json.dumps(d, ensure_ascii=False), "finish_reason": "stop"}, {}
    pr, _ = QS.ask_pair(send_noc, "x", nd3, _whole(need), _whole(offer), pr=QS.new_pair(cand="C004"))
    assert pr["with_c"] is False and pr["answers"]["C"] == "機械" and pr["condition_flag"] == "なし" and pr["label"] == "same_kind"
    # 流れの中：C を聞く組をすべて「C いいえ」にする → 印が違うの組は選ぶ段とカードに渡さない・記録に残す・数える
    passed, carded = [], []
    real, real_card = PR.select_prompts, CD.make_card

    def spy(atoms, labels, *a, **k):
        passed.append(set(labels))
        return real(atoms, labels, *a, **k)

    def spy_card(w, people, F, META, atoms, labels, *a, **k):
        carded.append(set(labels))
        return real_card(w, people, F, META, atoms, labels, *a, **k)
    monkeypatch.setattr(RN.PR, "select_prompts", spy)
    monkeypatch.setattr(RN.CD, "make_card", spy_card)
    ep = FK.FakeQ(lambda i, p, sch: "c_no" if (sch or "").endswith("_c") else None)
    out, rec = _run("synL", ep)
    pairs = _pairs(rec)
    held = {k for k, p in pairs.items() if p["condition_flag"] == "違う"}
    assert held and all(p["label"] in QS.FLAG_LINKS and p["with_c"] and p["not_passed"] == "条件が違う" for k, p in pairs.items() if k in held)
    assert passed and not (passed[0] & held)
    assert all(pairs[k]["condition_flag"] == "なし" for k in passed[0])
    q = rec["counts"]["questions"]
    assert q["condition_held"] == {"条件が違う": len(held)}
    assert sum(c.get("違う", 0) for c in q["condition_flags"].values()) == len(held)
    assert set(q["condition_flags"]) == set(q["labels"]) and "条件" not in q["reasons"]
    assert q["directions_ok"] == {"N_by_O": True, "O_by_N": True}
    assert sum(rec["counts"]["labels"].values()) == sum(1 for p in pairs.values() if p["label"] != "excluded")   # 記録の数には残す
    assert len(carded) == 2 and all(c == passed[0] for c in carded)        # カード（状態・根拠）にも渡さない

