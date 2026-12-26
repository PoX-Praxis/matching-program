"""指示書86 順1 — 選ぶ段 v0.4（① の強さを、弱いほうの引用に合わせる）・版 explain-v08・「〜ではなく」を外す。テスト 609〜612。
モデルは動かさない。架空の人だけ。

609 プロンプト：sha・v0.3 がもと（v0.3 の本文はそのまま残る）・決まり 6〜12（指示書89 §2-1 の内容語の一文を含む）・例 1〜3（悪い例・良い例）・置き場所の印が同じ
610 版：explain-v08 は選ぶ段のプロンプト・取り違えの確かめ（指示書89）・版の名前だけが v07 と違う。v07 の鍵は前のまま。本番の既定は explain-v07 のまま。
    流れで選ぶ段に v0.4 が渡る
611 例とお手本に KAORU・PA の文が入っていない（手元に写しがあるときだけ 8 字で照合）
612 §2-5：「〜ではなく」「〜でなく」で終わる句は、「文からは分からないこと」に並べない（形だけで見る）
"""
import hashlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import explain_service as XSV  # noqa: E402
import explanation as X  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from test_t68_explanation import _case, _text  # noqa: E402
from test_t83_select_v03 import Rec  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for n in (RT.VERSION_ENV, RT.STRIP_ENV, RT.BOUND_ENV, RT.CELLS_ENV):
        monkeypatch.delenv(n, raising=False)
    XSV._CFG = None
    yield
    XSV._CFG = None


def test_t609_prompt_v04():
    raw = open(PR.SELECT_FILE_V04, "rb").read()
    assert hashlib.sha256(raw).hexdigest() == PR.SELECT_SHA256_V04 == "f4b3c466cfd49be17aba438759cd97f65ca54339de09d7cbad40b9f960caa784"
    t, v03 = raw.decode("utf-8"), open(PR.SELECT_FILE_V03, encoding="utf-8").read()
    assert hashlib.sha256(v03.encode("utf-8")).hexdigest() == PR.SELECT_SHA256_V03                     # v0.3 は直さない
    for line in v03.splitlines():                                                                      # v0.3 の行は残る（1 行だけ、
        assert line in t or line.startswith("     - 補完："), line                                       # 決まり 7・8 への指し示しを足した）
    for n in range(6, 13):
        assert f"\n{n}. " in t, n
    for k in ("弱いほうに合わせる", "S1：その役割・資源を名指している", "S2：近い営みを書いている", "S3：書いていない",
              "どちらも S1", "可能性としても書かない", "chosen を空にし", "求めの欄の全文を言い直さない", "「{N}の求めに」",
              "「〜している人」「〜を持っている人」", "「〜したいという関心に」", "「〜したいに」とつながない",
              "同じ関心を持つ相手になれる可能性があります。」は残す",
              "① には、選んだ組の引用に無い内容語（名詞・動詞・固有名詞）を足さない（文の型の決まった言い回しは除く）。"):   # 指示書89 §2-1
        assert k in t, k
    for k in ("## 例 1（文の求め）", "## 例 2（段落の求め）", "2-a：", "2-b：", "## 例 3（文の形・決まり 11・12）"):
        assert k in t, k
    assert t.count("- 悪い：") + t.count("  - 悪い：") >= 3 and t.count("良い：") >= 4
    assert "{O}さん" not in t and "{N}さん" not in t                                                  # 画面で「〇〇 さん」になる
    assert PR._PH.findall(t) == PR._PH.findall(v03)                                                   # 差し込みの口は同じ


def test_t610_version_v08(monkeypatch):
    v07, v08 = RT.load(version="explain-v07"), RT.load(version="explain-v08")
    assert RT.version_of() == RT.DEFAULT_VERSION == "explain-v07"                                     # 本番の既定は v07 のまま
    k7 = RT.version_key(v07, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    k8 = RT.version_key(v08, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    assert k7.startswith("explain-v07:331fa7d5") and k8.startswith("explain-v08:") and k7 != k8
    assert v08["prompts"] == {"label_sha256": v07["prompts"]["label_sha256"], "select_sha256": PR.SELECT_SHA256_V04}
    for sec in ("model", "engine", "generation", "hf_jobs"):                                          # 違いは選ぶ段と
        assert v07[sec] == v08[sec], sec
    assert {k: v for k, v in v08["pipeline"].items() if k != "guards"} == v07["pipeline"]             # 確かめ（指示書89）だけ
    assert RT.guards(v08) == "g89-v1" and RT.guards(v07) is None
    assert RT.strip_label_words(v08) and RT.cells(v08) == ("A", "B", "C") and not RT.bound_for_no_purpose(v08)
    assert RT.version_record(v08, "hf_jobs")["prompts"]["select"] == PR.SELECT_SHA256_V04
    monkeypatch.setenv(RT.VERSION_ENV, "explain-v08")
    cfg = XSV.runtime()
    ep = Rec()
    out, _ = RN.run_pair(SY.pairs()[0], ep, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                         select_sha=cfg["prompts"]["select_sha256"], strip_label_words=RT.strip_label_words(cfg))
    head = open(PR.SELECT_FILE_V04, encoding="utf-8").read().split("@@")[0]
    assert ep.prompts[2].startswith(head) and ep.prompts[3].startswith(head)
    assert out["cards"]["A"]["generation"]["prompt2_sha"] == PR.SELECT_SHA256_V04
    assert XSV.version_key().startswith("explain-v08:")


def test_t611_examples_not_from_people():
    """例とお手本に KAORU・PA の文が入っていないこと（手元の写し local/ があるときだけ、8 字の切れ端で照合する）。"""
    paths = [os.path.join(ROOT, "local", f) for f in ("kaoru_v5_public.json", "pa_v4_public.json")]
    if not all(os.path.exists(p) for p in paths):
        pytest.skip("手元の写しが無い（CI）")
    extra = [os.path.join(ROOT, "local", "kaoru_pa_screen", d, f) for d, f in
             (("run_2026-11-26b", "inputs.json"), ("prod_2026-11-27_v07", "export.json"), ("t85", "pa_public_profile.json"))]

    def texts(x):
        if isinstance(x, dict):
            for v in x.values():
                yield from texts(v)
        elif isinstance(x, list):
            for v in x:
                yield from texts(v)
        elif isinstance(x, str):
            yield x
    pieces = set()
    for p in paths + [e for e in extra if os.path.exists(e)]:
        doc = json.load(open(p, encoding="utf-8"))
        if p.endswith("export.json"):
            doc = [v["input"] for v in doc["people"].values()]                 # 入力だけ（カードの決まった文は除く）
        for t in texts(doc):
            pieces.update(t[i:i + 8] for i in range(max(0, len(t) - 7)))
    added = open(PR.SELECT_FILE_V04, encoding="utf-8").read().replace(
        open(PR.SELECT_FILE_V01, encoding="utf-8").read().split("# 部品")[0], "")
    hits = [p for p in pieces if p in added and not p.replace("-", "").replace(":", "").replace("T", "").isdigit()]
    assert not hits


@pytest.mark.parametrize("q,neg", [
    ("肩書きではなく", True), ("肩書きではなく、", True), ("研究者でなく", True), ("外の人でなく。", True),
    ("肩書きではなく実際に手を動かしてきた人", False),                         # 途中にあるだけなら外さない（終わりの形だけ）
    ("地域の行事を企画してきた人", False),
])
def test_t612_surface_negation(q, neg, monkeypatch):
    monkeypatch.setattr(X, "NEGATION_CHECK", None)                            # 形だけで見る（今ある検出が無くても効く）
    monkeypatch.setattr(X, "_NEG_CACHE", {})
    assert X.negated_phrase(q) is neg


def test_t612_surface_negation_in_card():
    card, names = _case("1_complement")
    p = card["purposes"][0]
    card["citations"] = [c for c in card["citations"] if c["ref"] != "viewer.need.p1.1-3"] + [
        {"ref": "viewer.need.p1.1-3", "text": "肩書きではなく、地域の行事を企画し、人を集めてきた人。"}]
    p["unknown"] = [{"need_ref": "viewer.need.p1.1-3", "need_quote": "肩書きではなく、"},
                    {"need_ref": "viewer.need.p1.1-3", "need_quote": "地域の行事を企画し、人を集めてきた人"}]
    kept, problems = X.check(card)
    assert [u["need_quote"] for u in kept["purposes"][0]["unknown"]] == ["地域の行事を企画し、人を集めてきた人"]
    assert any("否定の句を分からないことに出さない（1）" in x for x in problems)
    t = _text(X.render(card, "viewer", names))
    assert "肩書きではなく" not in t and "「地域の行事を企画し、人を集めてきた人」" in t
