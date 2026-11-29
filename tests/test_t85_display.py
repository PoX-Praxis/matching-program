"""指示書85 — 根拠の言い方と画面の小さな直し（費用 0・モデルは動かさない）。テスト 601〜608。架空の人・架空のカードだけ。

601 根拠の行：「〔欄の名前〕に、こう書いています」＋原文。種類ごとの決まり文句（その役割を担ってきた など）を使わない
602 関係の名前：3 つ（同じ関心・資源・役割）だけで、要素の対ごとに決まる（目的ごとに丸めない）。決まらない対は名前を出さず、
    その対を根拠にした ① も出さない
603 種類の印：根拠の行にだけ（関係の名前には付けない）。経験・申告・能力のときだけ。共鳴の目的の対・資源の対には付けない。
    「申告」の語は画面に出ない
604 目的の欄が無い人（v4）：見る人でも相手でも「〇〇が求めている相手」。「目的1」「あなたの目的」を使わない（画面1・一覧・画面3）
605 申し出の画面の最初の選択：つながる意味がある目的を explained → open の順に
606 「文からは分からないこと」に否定の句を並べない（今ある機械の否定の検出。説明の流れの入口が入れる）
607 on のとき、まだ作っていない組（none）はプレビューに戻す。allowlist は前のまま
608 pair_digest に画面の関係の名前が入る（a1.1）・運営の口 status に承認の記録の数・v4 のプロフィールの空の行に「—」を出さない
"""
import copy
import os
import re
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import explanation as X  # noqa: E402
import explanation_agreement as A  # noqa: E402
import explain_service as XSV  # noqa: E402,F401  否定の見分け（X.NEGATION_CHECK）を本番と同じに入れる
from test_t68_explanation import _case, _text  # noqa: E402

OLD_FACTS = ("その役割を担ってきた", "その立場で関われると書いている", "その資源を持っている", "関心が同じ")


def _pipe(card, viewer_v4=False):
    """架空のカードを、流れのカード（指示書81）の形にする。viewer_v4：見る人に目的の欄が無い（as-of の necessity が None）。"""
    c = copy.deepcopy(card)
    c["generation"]["prompt1_sha"] = X.PIPELINE_PROMPT1_SHA
    if viewer_v4:
        c["as_of"]["viewer"]["necessity"] = None
    c["output_digest"] = X.output_digest(c)
    return c


def _add_cite(card, ref, text):
    card["citations"] = [c for c in card["citations"] if c["ref"] != ref] + [{"ref": ref, "text": text}]


def _els(h):
    return re.findall(r'<li class="ex-el".*?</li>', h, flags=re.S)


# ── 601 根拠の行 ─────────────────────────────────────────────────────────────────────
def test_t601_evidence_row():
    card, names = _case("1_complement")
    h = X.render(card, "viewer", names)
    els = _els(h)
    assert els and all(e.count('class="ex-ev"') == 1 for e in els)
    for e, el in zip(card["purposes"][0]["elements"], els):
        field = X.FIELD_NAMES[X._field_key(e["offer_ref"])]
        assert f'{names["target"]} さんの「{field}」に、こう書いています：<span class="ex-q">「{e["offer_quote"]}」' in el
    t = _text(h)
    assert not any(f in t for f in OLD_FACTS) and "←" not in t


# ── 602 関係の名前 ───────────────────────────────────────────────────────────────────
def test_t602_relation_names_per_pair():
    assert set(X.RELATION_NAMES.values()) == {"同じ関心の組み合わせ", "資源に関わる組み合わせ", "役割に関わる組み合わせ"}
    g = X.relation_group
    assert g("共鳴", {"offer_ref": "target.state.持っているもの"}) == "interest"          # 1. 共鳴の目的
    assert g("補完", {"offer_ref": "target.state.持っているもの"}) == "resource"         # 2. 資源
    for ref in ("target.offer.1", "target.state.できること_型", "target.state.経験"):       # 3. 経験・申告・能力
        assert g("補完", {"offer_ref": ref}) == "role"
    for ref in ("target.interest.1", "target.state.未分類", "target.state.縛られているもの"):  # 4. 決まらない
        assert g("補完", {"offer_ref": ref}) is None
    # 同じ目的の中でも、対ごとに名前が決まる（丸めない）
    card, names = _case("1_complement")
    p = card["purposes"][0]
    _add_cite(card, "target.state.持っているもの", "古い倉庫と、作業に使える机があります。")
    p["elements"][1].update(offer_ref="target.state.持っているもの", offer_quote="古い倉庫", relation="R3")
    h = X.render(card, "viewer", names)
    rels = re.findall(r'<div class="ex-rel">［(.*?)］</div>', h)
    assert {"役割に関わる組み合わせ", "資源に関わる組み合わせ"} <= set(rels) and set(rels) <= set(X.RELATION_NAMES.values())
    assert re.findall(r'data-rel="([a-z]+)"', h)[:2] == ["role", "resource"]
    # 決まらない対：名前を出さず、その対を根拠にした ① も出さない
    card, names = _case("1_complement")
    p = card["purposes"][0]
    _add_cite(card, "target.interest.1", "古い道具の手入れに関心があります。")
    p["elements"][0]["offer_ref"], p["elements"][0]["offer_quote"] = "target.interest.1", "古い道具の手入れ"
    assert 0 in p["meaning"]["cites"]
    kept, problems = X.check(card)
    assert any("関係の名前が決まらない" in x for x in problems) and any("この目的の説明を出さない" in x for x in problems)
    assert not any(e["offer_ref"] == "target.interest.1" for q in kept["purposes"] for e in q["elements"])
    assert "古い道具の手入れ" not in _text(X.render(card, "viewer", names) or "")


# ── 603 種類の印 ─────────────────────────────────────────────────────────────────────
def test_t603_kind_marks():
    mk = X.kind_mark
    assert mk("補完", {"offer_ref": "target.state.経験"}) == X.KIND_MARKS["経験"]
    assert mk("補完", {"offer_ref": "target.offer.2"}) == X.KIND_MARKS["申告"]
    assert mk("補完", {"offer_ref": "target.state.できること_型"}) == X.KIND_MARKS["能力"]
    assert mk("補完", {"offer_ref": "target.state.持っているもの"}) is None              # 資源には付けない
    assert mk("共鳴", {"offer_ref": "target.offer.2"}) is None                          # 共鳴の目的の対には付けない
    assert all("申告" not in w for w in X.KIND_MARKS.values())
    for case in ("1_complement", "2_resonance", "3_sparse", "4_stale_supplemented", "5_same_target_other_viewer"):
        card, names = _case(case)
        for reader in ("viewer", "recipient"):
            h = X.render(card, reader, names) or ""
            assert "申告" not in h, (case, reader)                                       # 画面に「申告」を出さない
            assert all("ex-mark" not in r for r in re.findall(r'<div class="ex-rel">.*?</div>', h))   # 関係の名前には付けない
            for el in _els(h):
                rel = re.search(r'data-rel="([a-z]+)"', el).group(1)
                ev = re.search(r'<div class="ex-ev">.*?</div>', el, flags=re.S).group(0)
                assert ("ex-mark" in ev) == (rel == "role"), (case, rel)                # 役割の対だけ・根拠の行にだけ
    card, names = _case("2_resonance")
    h = X.render(card, "viewer", names)
    res = [el for el in _els(h) if 'data-rel="interest"' in el]
    assert res and all("ex-mark" not in el for el in res)


# ── 604 目的の欄が無い人（v4）の呼び方 ───────────────────────────────────────────────────
def test_t604_v4_heading_everywhere():
    card, names = _case("1_complement")
    v4 = _pipe(card, viewer_v4=True)
    assert not X.viewer_has_purposes(v4) and X.viewer_has_purposes(_pipe(card)) and X.viewer_has_purposes(card)
    h = X.render(v4, "viewer", names)
    t = _text(h)
    assert "あなたの目的" not in t                                  # 見る人（v4）の側に「目的1」を使わない（相手の目的の番号はそのまま）
    assert "■ あなたが求めている相手『" in t and "あなたが求めている相手に、つながる意味があります。" in t
    r = _text(X.render(v4, "recipient", names))
    assert f'{names["viewer"]} さんが求めている相手『' in r and f'{names["viewer"]} さんの目的' not in r
    short = X.short_form(v4, names=tuple(names.values()))
    assert short and all("目的" not in s["head"] and "が求めている相手『" in s["head"] for s in short if not s["reverse"])
    sym = X.render_symbolic(v4, names=tuple(names.values()))
    inc = _text(X.incoming_html(sym, names))
    assert f'{names["viewer"]} さん（申請した人）が求めている相手から見た' in inc and "（申請した人）の目的から見た" not in inc
    # 目的の欄がある人は前のまま（目的の番号）
    assert "あなたの目的1" in _text(X.render(_pipe(card), "viewer", names))


# ── 605 申し出の画面の最初の選択 ──────────────────────────────────────────────────────────
def test_t605_offer_default_explained_then_open(monkeypatch):
    import app as appmod
    card, _ = _case("1_complement")
    p1 = card["purposes"][0]
    p2 = copy.deepcopy(p1)
    p2.update(ref="viewer.purpose.p2", number=2, order=1)
    for e in p2["elements"]:
        e["need_ref"] = e["need_ref"].replace(".p1.", ".p2.")
    for u in p2["unknown"]:
        u["need_ref"] = u["need_ref"].replace(".p1.", ".p2.")
    for c in list(card["citations"]):
        if c["ref"].startswith("viewer.need.p1."):
            card["citations"].append({"ref": c["ref"].replace(".p1.", ".p2."), "text": c["text"]})
    p1["missing_must"] = ["viewer.need.p1.1-3"]                     # p1 は open（欠かせない要素に覆われていないものがある）
    card["purposes"] = [p1, p2]
    card = _pipe(card)
    kept, _ = X.check(card)
    assert [X._rank(p) for p in kept["purposes"]] == [1, 0]
    monkeypatch.setattr(appmod, "_explain_input", lambda s: {"purposes": [{"purpose_id": "pa"}, {"purpose_id": "pb"}]})
    assert appmod._meaning_purpose_ids("me", card) == ["pb", "pa"]  # explained → open の順（プロフィールの順ではない）
    tpl = open(os.path.join(ROOT, "templates", "profile.html"), encoding="utf-8").read()
    assert "explainMeaningPurposes.find(" in tpl                     # 最初に選ぶのは、この並びの先頭


# ── 606 否定の句 ─────────────────────────────────────────────────────────────────────
def test_t606_negation_not_in_unknown(monkeypatch):
    card, names = _case("1_complement")
    p = card["purposes"][0]
    _add_cite(card, "viewer.need.p1.1-3", "会議に出ない。地域の行事を企画し、人を集めてきた人。")
    p["unknown"] = [{"need_ref": "viewer.need.p1.1-3", "need_quote": "会議に出ない"},
                    {"need_ref": "viewer.need.p1.1-3", "need_quote": "地域の行事を企画し、人を集めてきた人"}]
    assert X.negated_phrase("会議に出ない") and not X.negated_phrase("地域の行事を企画し、人を集めてきた人")
    kept, problems = X.check(card)
    assert [u["need_quote"] for u in kept["purposes"][0]["unknown"]] == ["地域の行事を企画し、人を集めてきた人"]
    assert any("否定の句を分からないことに出さない（1）" in x for x in problems)
    t = _text(X.render(card, "viewer", names))
    assert "「会議に出ない」" not in t and "「地域の行事を企画し、人を集めてきた人」" in t
    monkeypatch.setattr(X, "NEGATION_CHECK", None)                    # 検出が無ければ見分けない（新しい判断を足さない）
    monkeypatch.setattr(X, "_NEG_CACHE", {})
    assert not X.negated_phrase("会議に出ない")


# ── 607 on で未生成の組はプレビューに戻す ─────────────────────────────────────────────────
def test_t607_on_none_falls_back_to_preview(monkeypatch):
    import app as appmod
    import ledger
    appmod.app.config["TESTING"] = True
    monkeypatch.setattr(appmod._xs, "enabled_for", lambda *a, **k: True)
    monkeypatch.setattr(ledger, "connection_state", lambda *a, **k: "none")
    monkeypatch.setattr(appmod, "_explanation_view", lambda *a, **k: None)
    c = appmod.app.test_client()
    with c.session_transaction() as s:
        s["subject_id"] = "me"
    monkeypatch.setenv("POX_EXPLANATION", "on")
    assert c.get("/api/explanations/card?with=x9").get_json() == {"status": "none", "preview": True}
    monkeypatch.setenv("POX_EXPLANATION", "allowlist")
    assert c.get("/api/explanations/card?with=x9").get_json() == {"status": "none"}
    tpl = open(os.path.join(ROOT, "templates", "profile.html"), encoding="utf-8").read()
    assert 'if (d.status === "none" && d.preview) return false;' in tpl   # false ＝ プレビュー（今と同じ表示）を出す


# ── 608 pair_digest・承認の記録の数・v4 のプロフィール ─────────────────────────────────────
def test_t608_digest_renders_and_v4_profile(monkeypatch):
    monkeypatch.setenv("POX_EXPLANATION_DIGEST_KEY", "k" * 48)
    card, _ = _case("1_complement")
    a1 = A.a1_object(card, "me", "you")
    assert A.CANON_VERSION == "a1.1" and a1["relation_names_version"] == X.RELATION_NAMES_VERSION
    assert all(x["relation_name"] in X.RELATION_NAMES.values() for p in a1["purposes"] for x in p["pairs"])
    res = copy.deepcopy(card)
    res["purposes"][0]["kind"] = "共鳴"                              # 関係の名前だけが変わる
    b1 = A.a1_object(res, "me", "you")
    assert {x["relation"] for p in a1["purposes"] for x in p["pairs"]} == {x["relation"] for p in b1["purposes"] for x in p["pairs"]}
    assert A.pair_digest(a1)[0] != A.pair_digest(b1)[0]
    # 運営の口 status：承認の記録の数（数だけ）
    import app as appmod
    import explanation_store as S
    import schema
    appmod.DB = os.path.join(tempfile.mkdtemp(), "t.db")
    schema.init(appmod.DB)
    appmod.app.config["TESTING"] = True
    assert S.render_counts({frozenset(("me", "you"))}, db_path=appmod.DB) == {"pending": 0, "approved": 0, "other": 0}
    monkeypatch.setenv(XSV.DRAIN_TOKEN_ENV, "d" * 40)
    monkeypatch.setenv("POX_EXPLANATION_ALLOWLIST", "me+you")
    st = appmod.app.test_client().get("/ops/explanations/status", headers={XSV.DRAIN_HEADER: "d" * 40}).get_json()
    assert st["renders"] == {"pending": 0, "approved": 0, "other": 0}
    # v4 のプロフィール：空の行は「—」を出さずに行ごと出さない
    tpl = open(os.path.join(ROOT, "templates", "_profile_view.html"), encoding="utf-8").read()
    v4 = tpl[tpl.index("function bodyV4("):tpl.index("function bodyV5(")]
    assert '"—"' not in v4 and "itemIf(" in v4 and "stateBlock(pv, true)" in v4
