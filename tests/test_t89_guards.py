"""指示書89 順2 — 取り違えを止める機械の確かめ（規則の版 g89-v1）。テスト 614〜619。架空の人・架空の文だけ。モデルは動かさない。

614 C1 目的の種類と ① の型（当たる・当たらない）
615 C2 人の取り違え（相手自身の求めの並びが ① にある・見る人の文にもある・1 語だけの重なり・内容語 1 語の部品）
616 C3 根拠に無い句（記録だけ。落とさない）・同じ人の別の目的の句
617 C4 否定の句だけの組（形・ラベルの段の後で外す・カードの要素から外す）
618 C5 段落の要素に「すべて」を付けない（表示の側。いまの版に確かめがあるときだけ）
619 版：explain-v08 だけに入る・鍵に規則の版・知らない版は止まる・流れで数が記録に残る（文は記録に入れない）
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import explain_service as XSV  # noqa: E402
import explanation as X  # noqa: E402
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import card as CD  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import guards as GD  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from test_t83_select_v03 import Rec  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for n in (RT.VERSION_ENV, RT.STRIP_ENV, RT.BOUND_ENV, RT.CELLS_ENV):
        monkeypatch.delenv(n, raising=False)
    XSV._CFG = None
    yield
    XSV._CFG = None


def _people(a_purposes=None, b_need="古い写真の整理を手伝ってくれる人"):
    a = {"id": "t-a", "schema_version": "v5", "与え像": [{"型": "申告", "文": "週末に会場の受付を手伝えます"}], "関心": [], "現状": {},
         "purposes": a_purposes or [{"purpose_id": "p1", "向かう先": "子どもの読書会を開きたい", "手段": "", "種類": "補完",
                                     "必要像": [{"文": "絵本を選べる人", "必須": True, "型": "経験"}]}], "supporting_material": {}}
    b = {"id": "t-b", "schema_version": "v5", "与え像": [{"型": "経験", "文": "図書館で十年、児童書の担当をしてきました"}], "関心": [],
         "purposes": [{"purpose_id": "p1", "向かう先": "祖父の写真を残したい", "手段": "", "種類": "補完",
                       "必要像": [{"文": b_need, "必須": True, "型": "経験"}]}], "現状": {}, "supporting_material": {}}
    F, META = FL.pair_fields(a, b)
    return F, META, AT.build_atoms(F, META)


def _card(F, META, atoms, meaning, kind="補完", need_prefix="A.necessity.p1", extra=None, need_text=None):
    need = next(x for x in atoms if x["field"].startswith(need_prefix) and (need_text is None or x["text"] == need_text))
    off = next(x for x in atoms if x["field"].startswith("B.offer"))
    els = [{"need_ref": CD.card_ref(need["field"], "A"), "must": True, "need_quote": need["text"],
            "offer_ref": CD.card_ref(off["field"], "A"), "offer_quote": off["text"], "relation": "R1"}] + list(extra or [])
    p = {"ref": "viewer.purpose.p1", "order": 0, "number": 1, "title": F["A.purpose.p1"], "kind": kind, "status": "explained",
         "meaning": {"text": meaning, "cites": [0]}, "elements": els, "unknown": [], "missing_must": []}
    return {"status": "explained", "purposes": [p], "reverse_purposes": [], "citations": CD.citations(F, "A")}


def _run(card, F, META, atoms):
    det = []
    out, c = GD.guard_card(card, "A", F, META, atoms, details=det)
    return out["purposes"][0], c, det


OK_MEANING = "{O}は、図書館で十年、児童書の担当をしてきた人で、{N}の絵本を選べる人という求めに、関われる可能性があります。"


def test_t614_c1_kind_and_ending():
    F, META, atoms = _people()
    p, c, _ = _run(_card(F, META, atoms, OK_MEANING), F, META, atoms)
    assert p["status"] == "explained" and p["meaning"] and c["c1"] == 0 and c["dropped"] == 0          # 補完 × 補完の型
    bad = "{O}は、図書館で十年、児童書の担当をしてきた人で、{N}の読書会に、同じ関心を持つ相手になれる可能性があります。"
    p, c, det = _run(_card(F, META, atoms, bad), F, META, atoms)
    assert p["status"] == "not_covered" and p["meaning"] is None and c["c1"] == 1 and det[0]["dropped"] == ["c1"]   # 補完 × 共鳴の型
    p, c, _ = _run(_card(F, META, atoms, OK_MEANING, kind="共鳴"), F, META, atoms)
    assert p["status"] == "not_covered" and c["c1"] == 1                                                 # 共鳴 × 補完の型（逆）
    p, c, _ = _run(_card(F, META, atoms, bad, kind="共鳴"), F, META, atoms)
    assert p["status"] == "explained" and c["c1"] == 0                                                   # 共鳴 × 共鳴の型


def test_t615_c2_other_persons_need():
    F, META, atoms = _people()
    mixed = "{O}は、図書館で十年、児童書の担当をしてきた人で、{N}の古い写真の整理に、関われる可能性があります。"
    p, c, det = _run(_card(F, META, atoms, mixed), F, META, atoms)
    assert p["status"] == "not_covered" and c["c2"] == 1 and det[0]["dropped"] == ["c2"]                 # 相手自身の求め（写真・整理）
    p, c, _ = _run(_card(F, META, atoms, OK_MEANING), F, META, atoms)
    assert c["c2"] == 0 and p["status"] == "explained"
    # 見る人の文にも同じ並びがあれば、取り違えとは言えない（落とさない）
    own = [{"purpose_id": "p1", "向かう先": "古い写真の整理を、子どもの読書会で使いたい", "手段": "", "種類": "補完",
            "必要像": [{"文": "絵本を選べる人", "必須": True, "型": "経験"}]}]
    F2, META2, atoms2 = _people(a_purposes=own)
    p, c, _ = _run(_card(F2, META2, atoms2, mixed), F2, META2, atoms2)
    assert c["c2"] == 0 and p["status"] == "explained"
    # 1 語だけの重なり（「写真」）は当てない（C2_MIN_WORDS = 2）
    one = "{O}は、図書館で十年、児童書の担当をしてきた人で、{N}の絵本を選べる人という求めに、写真の本からも関われる可能性があります。"
    p, c, _ = _run(_card(F, META, atoms, one), F, META, atoms)
    assert c["c2"] == 0 and p["status"] == "explained"
    # 内容語が 1 語だけの相手の部品は見ない（長さは副次の条件）
    F3, META3, atoms3 = _people(b_need="仲間")
    p, c, _ = _run(_card(F3, META3, atoms3, "{O}は、図書館で十年、児童書の担当をしてきた人で、{N}の仲間に、関われる可能性があります。"),
                   F3, META3, atoms3)
    assert c["c2"] == 0
    assert GD.C2_MIN_WORDS == 2 and GD.C2_MIN_CHARS == 8


def test_t616_c3_record_only():
    F, META, atoms = _people()
    p, c, det = _run(_card(F, META, atoms, OK_MEANING), F, META, atoms)
    assert c["c3_words"] == 0 and c["c3_purposes"] == 0                                                  # 引用と見出しの語だけ
    add = "{O}は、図書館で十年、児童書の担当をしてきた人で、{N}の絵本を選べる人という求めに、地域の両方から関われる可能性があります。"
    p, c, det = _run(_card(F, META, atoms, add), F, META, atoms)
    assert p["status"] == "explained" and p["meaning"]["text"] == add                                   # 記録だけ（落とさない・書き直さない）
    assert c["c3_words"] == 2 and c["c3_purposes"] == 1 and set(det[0]["c3_words"]) == {"地域", "両方"}
    # 同じ人の別の目的の句
    two = [{"purpose_id": "p1", "向かう先": "子どもの読書会を開きたい", "手段": "", "種類": "補完",
            "必要像": [{"文": "絵本を選べる人", "必須": True, "型": "経験"}]},
           {"purpose_id": "p2", "向かう先": "畑の野菜を売りたい", "手段": "", "種類": "補完",
            "必要像": [{"文": "朝市の出店を手伝える人", "必須": False, "型": "経験"}]}]
    F2, META2, atoms2 = _people(a_purposes=two)
    other = "{O}は、図書館で十年、児童書の担当をしてきた人で、{N}の朝市の出店に、関われる可能性があります。"
    p, c, det = _run(_card(F2, META2, atoms2, other), F2, META2, atoms2)
    assert p["status"] == "explained" and c["c3_other_purpose"] == 1


def test_t617_c4_negation_only():
    assert GD.negation_only("お金の話ではなく") and GD.negation_only("大きな会社でなく、")
    assert GD.negation_only("はなく")                                                                    # 切れ端
    assert GD.negation_only("店を開くので", "店を開くのではなく、場を分け合いたい。")                     # 切れ端の前
    assert not GD.negation_only("店を開くので", "店を開くので、手伝ってほしい。")
    assert not GD.negation_only("地域の暮らしの話をしたい") and not GD.negation_only("販売ではなく、作り方を教えられる人")
    # ラベルの段の後で外す
    neg = [{"purpose_id": "p1", "向かう先": "子どもの読書会を開きたい", "手段": "", "種類": "補完",
            "必要像": [{"文": "お金の話ではなく、絵本を選べる人を探しています", "必須": True, "型": "経験"}]}]
    F, META, atoms = _people(a_purposes=neg)
    A = {a["id"]: a for a in atoms}
    nid = next(a["id"] for a in atoms if a["text"] == "お金の話ではなく")
    pid = next(a["id"] for a in atoms if a["text"] == "絵本を選べる人を探しています")
    oid = next(a["id"] for a in atoms if a["field"].startswith("B.offer"))
    labels = {"C001": {"cand": {"pair": "C001", "dir": "N_by_O", "cell": "A", "left": nid, "right": oid}, "final": "same_kind"},
              "C002": {"cand": {"pair": "C002", "dir": "N_by_O", "cell": "A", "left": pid, "right": oid}, "final": "same_kind"}}
    kept, n = GD.filter_labels(labels, A, F)
    assert n == 1 and list(kept) == ["C002"]
    # カードの要素：① が否定の句だけの組を指していれば、① を落とす
    off = A[oid]
    neg_el = {"need_ref": CD.card_ref(A[nid]["field"], "A"), "must": True, "need_quote": "お金の話ではなく",
              "offer_ref": CD.card_ref(off["field"], "A"), "offer_quote": off["text"], "relation": "R1"}
    card = _card(F, META, atoms, OK_MEANING, extra=[neg_el], need_text="絵本を選べる人を探しています")
    card["purposes"][0]["meaning"]["cites"] = [1]
    p, c, det = _run(card, F, META, atoms)
    assert c["c4_elements"] == 1 and p["status"] == "not_covered" and p["meaning"] is None and det[0]["dropped"] == ["c4"]
    # 指していなければ、組だけ外して ① は残す（印を付け直す）
    card = _card(F, META, atoms, OK_MEANING, extra=[neg_el], need_text="絵本を選べる人を探しています")
    card["purposes"][0]["elements"] = [neg_el] + card["purposes"][0]["elements"][:1]
    card["purposes"][0]["meaning"]["cites"] = [1]
    p, c, _ = _run(card, F, META, atoms)
    assert c["c4_elements"] == 1 and p["status"] == "explained" and p["meaning"]["cites"] == [0] and len(p["elements"]) == 1


def _v4_card():
    """synS（二人目は目的の欄が無い v4）の、二人目から見たカード。二人目の求めている相手の目的を、組が覆った形にする。"""
    out, _ = RN.run_pair(SY.pairs()[2], Rec(), cells=("A", "B", "C"))
    card = out["cards"]["B"]
    p = card["purposes"][0]
    assert not X.viewer_has_purposes(card) and p["elements"]
    p.update(status="explained", unknown=[], missing_must=[],
             meaning={"text": "{O}は、{N}の求めに、関われる可能性があります。", "cites": [0]})
    card["status"] = "explained"
    return card


def test_t618_c5_paragraph_not_all(monkeypatch):
    card = _v4_card()
    monkeypatch.setattr(X, "PARAGRAPH_PART", None)
    html = X.render_symbolic(card, names=("架空P5", "架空P6"))
    assert X.STATE_TEXT["all"] in html                                        # 確かめが無い版：前のまま
    monkeypatch.setattr(X, "PARAGRAPH_PART", lambda: True)
    html = X.render_symbolic(card, names=("架空P5", "架空P6"))
    assert X.STATE_TEXT["all"] not in html and X.STATE_TEXT["part"] in html   # 段落の要素：「すべて」→「一部」
    # 目的の欄がある人の目的には当てない
    F, META, atoms = _people()
    assert GD.guard_card(_card(F, META, atoms, OK_MEANING), "A", F, META, atoms)[1]["c5"] == 0
    # explain_service の入口：いまの版に確かめがあるときだけ
    monkeypatch.setattr(X, "PARAGRAPH_PART", XSV._paragraph_part)
    assert not X._paragraph_part()
    monkeypatch.setenv(RT.VERSION_ENV, "explain-v08")
    XSV._CFG = None
    assert X._paragraph_part()


def test_t619_version_and_flow(monkeypatch):
    v07, v08 = RT.load(version="explain-v07"), RT.load(version="explain-v08")
    assert RT.guards(v07) is None and RT.guards(v08) == GD.GUARD_VERSION == "g89-v1"
    assert RT.version_key(v07, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION).startswith("explain-v07:331fa7d5")   # v07 は前のまま
    k8 = RT.version_key(v08, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    v08b = json.loads(json.dumps({k: v for k, v in v08.items()}))
    v08b["pipeline"].pop("guards")
    assert k8 != RT.version_key(v08b, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)                              # 規則の版が鍵に入る
    assert RT.version_record(v08, "hf_jobs")["guards"] == "g89-v1" and "guards" not in RT.version_record(v07, "hf_jobs")
    v08b["pipeline"]["guards"] = "g89-v0"
    with pytest.raises(ValueError):
        RT.guards(v08b)
    with pytest.raises(ValueError):
        RN.run_pair(SY.pairs()[0], Rec(), guards="g89-v0")
    # 流れ：確かめの数が記録に残る（語は outputs にだけ）。確かめが無ければ前のまま
    out, rec = RN.run_pair(SY.pairs()[0], Rec(), cells=("A", "B", "C"), guards=RT.guards(v08))
    g = rec["counts"]["guards"]
    assert g["version"] == "g89-v1" and set(g["cards"]) == {"A", "B"} and isinstance(g["c4_labels"], int)
    assert set(out["guards"]) == {"A", "B"}
    assert all(isinstance(v, (int, type(None), str)) for c in g["cards"].values() for v in c.values())     # 記録は数だけ
    out0, rec0 = RN.run_pair(SY.pairs()[0], Rec(), cells=("A", "B", "C"))
    assert "guards" not in rec0["counts"] and "guards" not in out0
