"""指示書100【実験】11 回目：explain-v16（書く段の規則 w100-v1・表示の規則 d100-v1）と、10 回目の答えに当て直す道
（reapply_t100.py・render_t100.py）の確かめ。テスト 712〜722。
テストの中の架空の文（data/explanation_bench/synthetic_v1.json の 5 組と、このファイル・test_t99 で書いた架空の人）と、偽の llama-server だけを使う。
モデルは動かさない。r4 のファイルは使わない・求めない。

712 a：求めの見る部分が「人」で終わるときは AI の need を使わない（need の確かめをしない・who の確かめは今のまま）。終わらなければ前のまま
713 b：「役立つものを提供できる」は根拠が資源のときだけ（補う・同じ）。w99-v1 は前のまま
714 c：共鳴の「という関心に」は求めが関心のときだけ（目的の文・「関心」「興味」がある求める相手の文）。w99-v1・補完は前のまま
715 d：形 B の句が一文の途中で切れていれば元の一文（相手・求めとも・80 字を超えれば句のまま）。外れたら句の形 B、それも外れたら最後の文
716 e〜g（d100-v1）：当たる例・当たらない例。切のとき（explain-v06〜v15）の表示は main と 1 バイトも同じ
717 片側だけの組（目的の欄が無く欠かせない要素も無い人 × 目的がある人）：画面 3 の 2 枚が違う内容（受けた人の側が先・両方の側）・
    画面 1 にも出なかった側が「分かりません」。二人のどちらにも説明が無いカードは今までどおり出さない
718 保存した記号のままの HTML を並べ直す道（side_layout・incoming_html・承認の後の表示）が e の形でも動く。前に保存した表示は描き直さない
719 explain-v16：既定ではない・鍵・設定の確かめ・本番の流れは起動で断る。explain-v06〜v15・p81 の鍵と動き（explain-v15 の書く段の出力）は main と同じ
720 reapply_t100：サーバーにも AI にも聞かない・--check は何も書かない・何度でも同じ・前の記録は書き換えない・選んだ組やプロンプトが
    前と違えば止まる・カードは文のほか 10 回目と同じ・r4 を開かない・PowerShell に文が無い
721 render_t100：形 A・形 B の並べ書きが無い・g の言い方・fictional_for_claude.html は架空の 5 組だけ・kaoru_pa_screens.html は 4 枚・
    本番の部品の切り替えを元に戻す・画面に数値が無い
722 README 11 回目（1 つの枠に 1 行）・config.toml [t100]・本番の流れは reapply_t100・render_t100 を呼ばない
"""
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

import t91_fake as FK  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from explain_pipeline import write as WR  # noqa: E402
from test_t95 import KEYS_MAIN  # noqa: E402
from test_t96 import KEY_V12, KEY_V13, _spy, _strip  # noqa: E402
from test_t97 import KEY_V14  # noqa: E402
from test_t98 import COUNT_RE, _visible  # noqa: E402
from test_t99 import FIVE, KEY_V15, NAMES, ORDER6, ROLE, FakeW, _run15, _serve, _setup, _texts, _tree  # noqa: E402

KEY_V16 = "explain-v16:49d0f99c28ad093d9463ec2950928ecab0db863d72ea84ce5b8d7a32d73e9511"
# 指示書100 の前の main（1e1ccc3）で、このファイルの _display_digest・_behavior_digest を計算した値
DISPLAY_MAIN = "c68be890394a8c7344cdbc861568a3737da2d5ee130114c3214384f8900ffa5e"
BEHAVIOR_MAIN = "9eb8e1b341052eb923f1d03b20db0a421bbc2271a54fe84fb8bd2a05d4e93e0d"

# 片側だけの組（このファイルで書いた架空の二人）：C は目的の欄が無く（v4）欠かせない要素も無い。D は目的がある（v5）
C4 = {"id": "syn-c4", "schema_version": "v4",
      "必要像": [{"文": "古い写真の傷を直す方法を教えてくれる人", "必須": False}],
      "現状": {"持っているもの": "古いフィルムカメラと暗室の道具一式。", "できること_型": "写真の現像を、長く続けてきました。"}}
D5 = {"id": "syn-d5", "schema_version": "v5",
      "purposes": [{"purpose_id": "p1", "向かう先": "町の商店街の昔の写真を集めて、写真展を開きたい", "手段": "",
                    "必要像": [{"文": "写真の現像を続けてきた人", "必須": True, "型": "経験"}]}],
      "与え像": [{"型": "経験", "文": "町内会の掲示板を毎月作っています。"}], "関心": [], "現状": {}, "supporting_material": {}}
NAMES_CD = ("架空の三", "架空の四")


def _one_sided():
    return {"id": "synV4", "a": C4, "b": D5, "names": list(NAMES_CD),
            "people": {"A": {"name": NAMES_CD[0], "tag": "t-c"}, "B": {"name": NAMES_CD[1], "tag": "t-d"}}}


class OneSided(FK.FakeQ):
    """組の質問：C（v4）の求めの組はすべて「いいえ」、D の求めの組はすべて「はい」。求めの質問は N3 だけ「いいえ」。no_d：D の組も「いいえ」。"""

    def __init__(self, no_d=False, **kw):
        super().__init__(**kw)
        self.no_d = no_d

    def complete(self, prompt, max_tokens, schema=None, **kw):
        p = FK.parse_prompt(prompt)
        if p["stage"] not in ("pair", "need"):
            return super().complete(prompt, max_tokens, schema, **kw)
        if p["stage"] == "pair":
            no = self.no_d or any(p["need_sentence"] in x["文"] for x in C4["必要像"])
            out = {f: (p["need_part"] if f == "need_quote" else "" if f.endswith("_quote") and no else
                       p["part"] if f.endswith("_quote") else QS.NO if no else QS.YES) for f in p["fields"]}
        else:
            out = {f: QS.NO if f == "N3" else QS.YES for f in p["fields"] if not f.endswith("_quote")}
            out.update({f: (p["part"] if out.get(f[:-6]) == QS.YES else "") for f in p["fields"] if f.endswith("_quote")})
        self.calls.append({"stage": p["stage"], "schema": (schema or {}).get("name")})
        return {"text": json.dumps(out, ensure_ascii=False), "reasoning": "", "finish_reason": "stop", "usage": {}, "timings": None,
                "t_send": 0.0, "t_end": 0.0}


class OneSidedW(OneSided, FakeW):
    pass


def _cfg(v):
    return RT.load(env={}, version=v)


def _run(spec, ep, version):
    cfg = _cfg(version)
    return RN.run_pair(spec, ep, direction_parallel=False, max_tokens=1000, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                       select_sha=cfg["prompts"]["select_sha256"], bound_for_no_purpose=RT.bound_for_no_purpose(cfg),
                       strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg), questions=RT.questions(cfg),
                       question_max_tokens=1000, write=RT.write(cfg), write_max_tokens=RT.write_max_tokens(cfg))


class _Switch:
    """表示の切り替え（C5・d100）を入れて描き、終わったら元に戻す。"""

    def __init__(self, c5=True, d100=False):
        self.c5, self.d100 = c5, d100

    def __enter__(self):
        import explanation as X
        self.X, self.keep = X, (X.PARAGRAPH_PART, getattr(X, "DISPLAY_D100", None), X.NEGATION_CHECK)
        X.PARAGRAPH_PART = (lambda: True) if self.c5 else (lambda: False)
        if hasattr(X, "DISPLAY_D100"):
            X.DISPLAY_D100 = (lambda: True) if self.d100 else (lambda: False)
        return X

    def __exit__(self, *a):
        X = self.X
        X.PARAGRAPH_PART, X.NEGATION_CHECK = self.keep[0], self.keep[2]
        if hasattr(X, "DISPLAY_D100"):
            X.DISPLAY_D100 = self.keep[1]


def _screens(cards, names, X):
    """画面 1・画面 3 の 4 枚（render_t98 の SCREENS と同じ並び）：{(種類, 見る人): HTML}。"""
    out = {}
    for me, other in (("A", "B"), ("B", "A")):
        nm = {"viewer": names[0 if me == "A" else 1], "target": names[1 if me == "A" else 0]}
        sym = X.render_symbolic(cards[me], names=tuple(nm.values()))
        out[(1, me)] = X.personalize(sym, "viewer", nm) if sym else None
        out[(3, me)] = X.incoming_html(sym, nm) if sym else None
    return out


# ── main と同じことを確かめる値（このファイルの関数で、main の部品のまま計算した値と比べる） ───────────────────────────
def _main_cards():
    """表示の確かめに使うカード：架空の 5 組（explain-v15・偽の答え）・片側だけの組（explain-v15）・架空の 3 組（explain-v14）。"""
    P = SY.all_pairs()
    out = [(sid + ":v15", _run15(P[sid], FakeW())[0]["cards"]) for sid in FIVE]
    out.append(("synV4:v15", _run15(_one_sided(), OneSidedW())[0]["cards"]))
    v14 = _cfg("explain-v14")
    for sid in ("synS", "synL", "synM"):
        o, _ = RN.run_pair(P[sid], FK.FakeQ(), direction_parallel=False, max_tokens=6144, cells=RT.cells(v14),
                           label_sha=v14["prompts"]["label_sha256"], select_sha=v14["prompts"]["select_sha256"],
                           bound_for_no_purpose=RT.bound_for_no_purpose(v14), strip_label_words=RT.strip_label_words(v14),
                           guards=RT.guards(v14), questions=RT.questions(v14), question_max_tokens=1000)
        out.append((sid + ":v14", o["cards"]))
    return out


def _display_digest():
    """表示の規則を切ったときの画面（記号のまま・画面 1・画面 3・承認の後の並べ直し・短い形）を、C5 の入と切で 1 つの sha256 に。"""
    h = hashlib.sha256()
    cards = _main_cards()
    for c5 in (False, True):
        with _Switch(c5=c5, d100=False) as X:
            X.NEGATION_CHECK = None
            for name, cs in cards:
                for w in ("A", "B"):
                    nm = {"viewer": "見る人" + w, "target": "相手" + w}
                    sym = X.render_symbolic(cs[w], names=tuple(nm.values()))
                    parts = [name, w, str(c5), sym or "-", X.personalize(sym, "viewer", nm) or "-",
                             (X.incoming_html(sym, nm) if sym else "-"), (X.side_layout(sym, first="main") if sym else "-") or "-",
                             json.dumps(X.short_form(cs[w], names=tuple(nm.values())), ensure_ascii=False, sort_keys=True)]
                    h.update("\x1e".join(parts).encode("utf-8"))
    return h.hexdigest()


def _behavior_digest():
    """explain-v15 の書く段の出力・カード・数（架空の 5 組と片側だけの組・偽の答え）を 1 つの sha256 に。"""
    P = SY.all_pairs()
    h = hashlib.sha256()
    for sid, spec, ep in [(s, P[s], FakeW()) for s in FIVE] + [("synV4", _one_sided(), OneSidedW())]:
        o, rec = _run15(spec, ep)
        h.update(json.dumps([sid, _strip(o["write"]), o["cards"], rec["counts"]["write"]], ensure_ascii=False, sort_keys=True).encode("utf-8"))
    return h.hexdigest()


# ── 712〜715：書く段の規則 w100-v1 ───────────────────────────────────────────────────
def _u(sentence, part):
    i = sentence.index(part)
    return {"sentence": sentence, "part": part, "start": i, "end": i + len(part)}


def _r(who, need):
    return {"text": json.dumps({"who": who, "need": need}, ensure_ascii=False), "finish_reason": "stop"}


OU = _u("写真の現像を、長く続けてきました。", "写真の現像を、長く続けてきました")
WHO = "写真の現像を長く続けてきた人"
C_KIND = {"label": "same_kind", "basis": "経験", "field": "A.necessity.p1.1"}


def test_t712_rule_a_need_part():
    nu = _u("写真の現像を続けてきた人を探しています。", "写真の現像を続けてきた人")
    assert WR.need_is_part(nu, WR.W100) and not WR.need_is_part(nu, WR.WRITE_VERSION)
    for need, w99_fail in (("", ["1"]), ("現像を教えてくれる人", ["3"]), ("あ" * 81, ["1"]), ("写真の現像を続けてきた人", [])):
        old = WR.assemble("補完", C_KIND, nu, OU, _r(WHO, need), NAMES, None, WR.WRITE_VERSION, {})
        new = WR.assemble("補完", C_KIND, nu, OU, _r(WHO, need), NAMES, None, WR.W100, {})
        assert old["a_fail"] == w99_fail and ("hits" not in old)                               # w99-v1 は前のまま
        assert new["used"] == "A" and new["a_fail"] == [] and "a" in new["hits"]            # need の確かめをしない
        assert f"「{nu['part']}」という求めに" in new["sentence"] and new["ai_need"] == need    # 見る部分のまま（記録は AI の答えのまま）
    r = {"text": json.dumps({"who": WHO}, ensure_ascii=False), "finish_reason": "stop"}          # need の欄が無くても読める
    assert WR.assemble("補完", C_KIND, nu, OU, r, NAMES, None, WR.W100, {})["used"] == "A"
    bad = WR.assemble("補完", C_KIND, nu, OU, _r("絵本の翻訳をしてきた人", ""), NAMES, None, WR.W100, {})
    assert bad["used"] == "B" and "3" in bad["a_fail"]                                     # who の確かめは今のまま
    for r in (None, {"text": "{", "finish_reason": "stop"}, {"text": "{}", "finish_reason": "length"}):
        assert WR.assemble("補完", C_KIND, nu, OU, r, NAMES, None, WR.W100, {})["a_fail"] == ["1"]
    nu2 = _u("古い写真の傷を直すことを手伝ってほしい。", "古い写真の傷を直すこと")             # 当たらない：「こと」で終わる
    assert not WR.need_is_part(nu2, WR.W100)
    for rules in (WR.WRITE_VERSION, WR.W100):
        x = WR.assemble("補完", C_KIND, nu2, OU, _r(WHO, ""), NAMES, None, rules, {})
        assert x["a_fail"] == ["1"] and x["a_read"] == "empty" and "a" not in (x.get("hits") or [])
        y = WR.assemble("補完", C_KIND, nu2, OU, _r(WHO, "古い写真の傷を直すこと"), NAMES, None, rules, {})
        assert y["used"] == "A" and "a" not in (y.get("hits") or [])


def test_t713_rule_b_provide_only_for_resource():
    for label in ("relational", "same_kind"):
        assert WR.ending("補完", label, "資源", WR.W100) == ("求め", WR.END_PROVIDE)
        for basis in ("経験", "能力", "申告", "関心", ""):
            assert WR.ending("補完", label, basis, WR.W100) == ("求め", WR.END_RELATE)
    for basis in ("経験", "資源", ""):                                                      # w99-v1 は前のまま（補うは資源でなくても提供）
        assert WR.ending("補完", "relational", basis) == ("求め", WR.END_PROVIDE)
    assert WR.ending("補完", "same_kind", "経験") == ("求め", WR.END_RELATE)
    for rules in (WR.WRITE_VERSION, WR.W100):                                              # ほかのラベルは同じ
        assert WR.ending("補完", "partial", "経験", rules) == ("求め", WR.END_PART)
        assert WR.ending("補完", "same_interest", "関心", rules) == ("求め", WR.END_RELATE)
        assert WR.ending("共鳴", "same_interest", "関心", rules)[1] == WR.END_SAME_INTEREST
    nu = _u("古い写真の傷を直すことを手伝ってほしい。", "古い写真の傷を直すこと")
    c = {**C_KIND, "label": "relational"}
    new = WR.assemble("補完", c, nu, OU, _r(WHO, "古い写真の傷を直すこと"), NAMES, None, WR.W100, {})
    old = WR.assemble("補完", c, nu, OU, _r(WHO, "古い写真の傷を直すこと"), NAMES, None, WR.WRITE_VERSION, {})
    assert new["sentence"].endswith(WR.END_RELATE + "。") and old["sentence"].endswith(WR.END_PROVIDE + "。") and "b" in new["hits"]
    res = WR.assemble("補完", {**c, "basis": "資源"}, nu, OU, _r(WHO, "古い写真の傷を直すこと"), NAMES, None, WR.W100, {})
    assert res["sentence"].endswith(WR.END_PROVIDE + "。") and "b" not in res["hits"]


def test_t714_rule_c_interest_noun():
    F = {"A.purpose.p1": "町の写真の会を続けたい", "A.necessity.p1.1": "古い写真に興味がある人", "A.necessity.p1.2": "写真の現像に関心がある人",
         "A.necessity.p1.3": "写真の現像を続けてきた人"}
    want = {"A.purpose.p1": True, "A.necessity.p1.1": True, "A.necessity.p1.2": True, "A.necessity.p1.3": False}
    for f, ok in want.items():
        assert WR.is_interest({"field": f}, F) is ok
    nu = _u("写真の現像を続けてきた人と話したい。", "写真の現像を続けてきた人")
    for f, ok in want.items():
        c = {"label": "same_field", "basis": "経験", "field": f}
        new = WR.assemble("共鳴", c, nu, OU, _r(WHO, ""), NAMES, None, WR.W100, F)
        old = WR.assemble("共鳴", c, nu, OU, _r(WHO, "写真の現像を続けてきた人"), NAMES, None, WR.WRITE_VERSION, F)
        assert ("」という関心に、" in new["sentence"]) is ok and ("」という求めに、" in new["sentence"]) is (not ok)
        assert ("c" in new["hits"]) is (not ok)
        assert "」という関心に、" in old["sentence"]                                         # w99-v1 は前のまま（共鳴はいつも関心）
        assert "」という求めに、" in new["b"] or ok                                           # 形 B も同じ
    c = {**C_KIND, "field": "A.necessity.p1.2"}                                            # 補完の目的はいつも「求め」
    x = WR.assemble("補完", c, nu, OU, _r(WHO, ""), NAMES, None, WR.W100, F)
    assert "」という求めに、" in x["sentence"] and "c" not in x["hits"]


def test_t715_rule_d_whole_sentence_in_form_b():
    s = "古い写真の傷を直す方法を知りたい。"
    assert WR.whole(_u(s, "古い写真の傷を直す")) == (s, True)                               # 途中で切れている
    assert WR.whole(_u(s, "古い写真の傷を直す方法を知りたい")) == ("古い写真の傷を直す方法を知りたい", False)   # 終わりは同じ（句点を除く）
    assert WR.whole(_u("古い写真を直したい 。 ", "古い写真を直したい")) == ("古い写真を直したい", False)
    long = "写真の" + "あ" * 80 + "現像。"
    assert len(long) > 80 and WR.whole(_u(long, "写真の")) == ("写真の", False)              # 80 字を超えるときは見る部分のまま
    nu = _u(s, "古い写真の傷を直す")
    ou = _u("写真の現像を、長く続けてきました。", "写真の現像を")
    old = WR.assemble("補完", C_KIND, nu, ou, None, NAMES, None, WR.WRITE_VERSION, {})
    new = WR.assemble("補完", C_KIND, nu, ou, None, NAMES, None, WR.W100, {})
    assert old["sentence"] == old["b"] and "「写真の現像を」" in old["sentence"] and "b_whole" not in old   # w99-v1 は前のまま
    assert new["used"] == "B" and "d" in new["hits"] and new["sentence"] == new["b_whole"]
    assert "「写真の現像を、長く続けてきました」と書いていて" in new["sentence"]              # 相手の文も
    assert "の「古い写真の傷を直す方法を知りたい」という求めに" in new["sentence"]            # 求めの文も
    one = WR.assemble("補完", C_KIND, _u(s, "古い写真の傷を直す方法を知りたい"), ou, None, NAMES, None, WR.W100, {})
    assert "「写真の現像を、長く続けてきました」" in one["sentence"] and "d" in one["hits"]   # 片方だけ切れていても
    keep = WR.assemble("補完", C_KIND, _u(s, "古い写真の傷を直す方法を知りたい"), OU, None, NAMES, None, WR.W100, {})
    assert keep["b_whole"] is None and keep["sentence"] == keep["b"] and "d" not in keep["hits"]   # 当たらない：切れていない
    # 入れた一文が確かめ（名前）に外れたら、見る部分の形 B。それも外れたら最後の文
    ou_name = _u(f"写真の現像を、{NAMES[0]}さんと長く続けてきました。", "写真の現像を")
    x = WR.assemble("補完", C_KIND, nu, ou_name, None, NAMES, None, WR.W100, {})
    assert x["b_whole_fail"] and x["used"] == "B" and x["sentence"] == x["b"] and "d" not in x["hits"]
    ou_both = _u(f"{NAMES[0]}さんと写真の現像を長く続けてきました。", f"{NAMES[0]}さんと写真の現像を")
    y = WR.assemble("補完", C_KIND, nu, ou_both, None, NAMES, None, WR.W100, {})
    assert y["b_whole_fail"] and y["b_fail"] and y["used"] == "fallback" and y["sentence"] == WR.FALLBACK
    # 形 A が通れば d は使わない
    z = WR.assemble("補完", C_KIND, _u("写真の現像を続けてきた人を探しています。", "写真の現像を続けてきた人"), ou,
                    _r(WHO, ""), NAMES, None, WR.W100, {})
    assert z["used"] == "A" and "d" not in z["hits"]


# ── 716〜718：表示の規則 d100-v1 ─────────────────────────────────────────────────────
def test_t716_display_rules_e_f_g_and_off_is_main():
    import explanation as X
    assert X.D100_VERSION == "d100-v1"
    assert _display_digest() == DISPLAY_MAIN                                                # 切のとき（explain-v06〜v15）は main と 1 バイトも同じ
    out16, _ = _run(_one_sided(), OneSidedW(), "explain-v16")
    cards = out16["cards"]
    c_side = cards["A"]["purposes"][0]                                                      # C（v4）の求め：組も欠かせない要素も無い
    assert c_side["status"] == "not_covered" and not c_side["elements"] and not c_side["missing_must"] and c_side["unknown"]
    assert X._purpose_state(c_side) is None and X._purpose_state(c_side, True) == "unknown"   # e
    quiet = {**c_side, "unknown": []}                                                       # 当たらない：分からないことも無い
    assert X._purpose_state(quiet, True) is None
    assert X._purpose_state({**c_side, "status": "pending"}, True) is None
    assert X._state_text("unknown", False, True) == X.D100_TEXT["unknown_need"] == "この求めについては、公開の文からは分かりません。"   # f
    assert X._state_text("unknown", True, True) == X.STATE_TEXT["unknown"]                 # 当たらない：目的の欄がある人
    assert X._state_text("all", True, True) == X.D100_TEXT["all"] == "この目的に、つながる意味があります。"   # g
    for st in ("all", "part", "unknown"):                                                   # 切のときは前のまま
        for hp in (True, False):
            assert X._state_text(st, hp, False) == X.STATE_TEXT[st]
    assert X._state_text("part", True, True) == X.STATE_TEXT["part"]
    with _Switch(d100=True) as X1:
        on = {w: X1.render_symbolic(cards[w], names=NAMES_CD) for w in ("A", "B")}
    with _Switch(d100=False) as X0:
        off = {w: X0.render_symbolic(cards[w], names=NAMES_CD) for w in ("A", "B")}
    for w in ("A", "B"):
        assert 'data-ref="viewer.purpose.p1"' in on[w] and 'data-ref="target.purpose.p1"' in on[w]     # 両方の側が出る
        assert X.D100_TEXT["unknown_need"] in on[w] and X.D100_TEXT["all"] in on[w]
        assert X.STATE_TEXT["all"] not in on[w] and X.D100_TEXT["all"] not in off[w] and X.D100_TEXT["unknown_need"] not in off[w]
        assert "── 文からは分からないこと ──" in on[w] and X.STATE_TEXT["unknown"] not in on[w]
    assert 'data-ref="viewer.purpose.p1"' not in off["A"] and 'data-ref="target.purpose.p1"' not in off["B"]   # 前は C の側を出さなかった
    # C5（目的の欄が無い人の側は「一部」）は g より先：目的の欄が無い人の側の all は「一部」のまま（g にしない）
    p_all = copy.deepcopy(cards["B"]["purposes"][0])
    with _Switch(d100=True) as X1:
        h_v5 = X1._purpose_html(p_all, X1.V, X1.T, {}, reverse=False, has_purposes=True, paragraph_part=True, d100=True)
        h_v4 = X1._purpose_html(p_all, X1.V, X1.T, {}, reverse=False, has_purposes=False, paragraph_part=True, d100=True)
    assert X.D100_TEXT["all"] in h_v5 and X.STATE_TEXT["part"] in h_v4 and X.D100_TEXT["all"] not in h_v4
    # 流れのカードでないカード（前の版）には効かない
    legacy = copy.deepcopy(cards["A"])
    legacy["generation"]["prompt1_sha"] = "0" * 64
    with _Switch(d100=True) as X1:
        assert not X1.is_pipeline(legacy)
        h_on = X1.render_symbolic(legacy, names=NAMES_CD)
        X1.DISPLAY_D100 = lambda: False
        assert h_on == X1.render_symbolic(legacy, names=NAMES_CD)
    with _Switch(d100=True) as X1:                                                          # 切り替えが読めないときは前のまま
        X1.DISPLAY_D100 = lambda: 1 / 0
        assert X1.render_symbolic(cards["A"], names=NAMES_CD) == off["A"]


def test_t717_one_sided_screen3_differs():
    out16, _ = _run(_one_sided(), OneSidedW(), "explain-v16")
    out15, _ = _run(_one_sided(), OneSidedW(), "explain-v15")
    names = {"A": NAMES_CD[0], "B": NAMES_CD[1]}
    with _Switch(d100=True) as X:
        new = _screens(out16["cards"], NAMES_CD, X)
    with _Switch(d100=False) as X:
        old = _screens(out15["cards"], NAMES_CD, X)
    head = re.compile(r'<h4 class="ex-ph">(.*?)</h4>')
    # 前：画面 3 の 2 枚は、どちらも D の目的だけ（同じ内容）
    assert [h.replace(names["A"], "").replace(names["B"], "") for h in head.findall(old[(3, "A")])] == \
        [h.replace(names["A"], "").replace(names["B"], "") for h in head.findall(old[(3, "B")])]
    assert len(head.findall(old[(3, "A")])) == len(head.findall(old[(3, "B")])) == 1
    # 今：画面 3 の 2 枚が違う内容。受けた人の側が先・両方の側が出る
    for me, recipient in (("A", "B"), ("B", "A")):
        h = new[(3, me)]
        assert h.index('class="ex-side ex-side-rev"') < h.index('class="ex-side ex-side-main"')
        assert len(head.findall(h)) == 2
        first = head.findall(h)[0]
        assert f"{names[recipient]} さん" in first                                          # 先に出るのは受けた人の求め・目的
    assert head.findall(new[(3, "A")]) != head.findall(new[(3, "B")])
    assert "あなた" not in new[(3, "A")] + new[(3, "B")]
    c_head = "が求めている相手『古い写真の傷を直す方法を教えてくれる人』について"
    assert c_head in head.findall(new[(3, "B")])[0] and c_head in head.findall(new[(3, "A")])[1]
    assert "この求めについては、公開の文からは分かりません。" in new[(3, "A")] + new[(3, "B")]
    # 画面 1 にも、出なかった側が「分かりません」と出る
    for me in ("A", "B"):
        assert "この求めについては、公開の文からは分かりません。" in new[(1, me)] and len(head.findall(new[(1, me)])) == 2
        assert "この求めについては" not in (old[(1, me)] or "")
    # 二人のどちらにも説明が無いカードは今までどおり出さない（showable は変えない）
    none16, _ = _run(_one_sided(), OneSidedW(no_d=True), "explain-v16")
    with _Switch(d100=True) as X:
        for w in ("A", "B"):
            assert not X.showable(none16["cards"][w]) and X.render_symbolic(none16["cards"][w], names=NAMES_CD) is None


def test_t718_saved_html_relayout_with_e(monkeypatch):
    import app as appmod
    out16, _ = _run(_one_sided(), OneSidedW(), "explain-v16")
    with _Switch(d100=True) as X:
        saved = {w: X.render_symbolic(out16["cards"][w], names=NAMES_CD) for w in ("A", "B")}
    with _Switch(d100=False) as X:
        saved_old = {w: X.render_symbolic(out16["cards"][w], names=NAMES_CD) for w in ("A", "B")}
    for w in ("A", "B"):
        for first in ("main", "rev"):
            lay = X.side_layout(saved[w], first=first)
            assert lay is not None and 'class="ex-side ex-side-rev"' in lay and 'class="ex-side ex-side-main"' in lay
            a, b = ('ex-side-main', 'ex-side-rev') if first == "main" else ('ex-side-rev', 'ex-side-main')
            assert lay.index(a) < lay.index(b)
        nm = {"viewer": "見る人", "target": "受けた人"}
        inc = X.incoming_html(saved[w], nm)
        assert 'data-layout="incoming"' in inc and inc.index("ex-side-rev") < inc.index("ex-side-main")
        with _Switch(d100=True):                                                           # 保存した表示は、切り替えで変わらない（描き直さない）
            assert X.side_layout(saved_old[w], first="rev") == X.side_layout(saved_old[w], first="rev")
            assert X.incoming_html(saved_old[w], nm) == _incoming_off(saved_old[w], nm)
    monkeypatch.setattr(appmod, "_explanation_names", lambda v, t: {"viewer": "申請した人", "target": "受けた人"})
    row = {"from_subject": "u-c", "to_subject": "u-d", "deleted_at": None, "supplements": [], "symbolic_html": saved["A"],
           "approved_at": "2026-12-28T00:00:00", "card_as_of": None}
    a = appmod._approved_view("u-c", "u-d", row)["html"]                                    # 申請者（C）
    b = appmod._approved_view("u-d", "u-c", row)["html"]                                    # 受けた人（D）
    assert a.index("ex-side-main") < a.index("ex-side-rev") and b.index("ex-side-rev") < b.index("ex-side-main")
    for h in (a, b):
        assert "この求めについては、公開の文からは分かりません。" in h and "この目的に、つながる意味があります。" in h


def _walk(x, out, min_len=8):
    if isinstance(x, dict):
        for v in x.values():
            _walk(v, out, min_len)
    elif isinstance(x, list):
        for v in x:
            _walk(v, out, min_len)
    elif isinstance(x, str) and len(x) >= min_len:
        out.add(x)


def _incoming_off(sym, nm):
    with _Switch(d100=False) as X:
        return X.incoming_html(sym, nm)


# ── 719：版 ─────────────────────────────────────────────────────────────────────────
def test_t719_v16_version_and_others_same_as_main(monkeypatch):
    import explanation as X
    cfg = _cfg("explain-v16")
    assert RT.load(env={})["version"]["id"] == "explain-v07" and cfg["version"]["id"] == "explain-v16"      # 既定ではない
    assert RT.version_key(cfg, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == KEY_V16
    for v, k in {**KEYS_MAIN, "explain-v12": KEY_V12, "explain-v13": KEY_V13, "explain-v14": KEY_V14, "explain-v15": KEY_V15}.items():
        c = _cfg(v)
        assert RT.version_key(c, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k
        assert RT.display(c) is None and "display" not in RT.version_record(c, "local_http")
    assert set(RT.VERSIONS) - {"explain-v17", "explain-v18"} == set(KEYS_MAIN) | {"explain-v12", "explain-v13", "explain-v14", "explain-v15", "explain-v16"}   # v17 は test_t101・v18 は test_t102
    assert RT.write(cfg) == WR.W100 == "w100-v1" and RT.display(cfg) == "d100-v1" and WR.WRITE_VERSIONS == ("w99-v1", "w100-v1")
    rec = RT.version_record(cfg, "local_http")
    assert rec["display"] == "d100-v1" and rec["write"] == {"rules": "w100-v1", "prompt_sha256": WR.SHA256,
                                                             "schema_sha256": WR.SCHEMA_SHA256, "max_tokens": 300}
    lines = (lambda v: [x for x in open(RT.VERSIONS[v], encoding="utf-8").read().splitlines() if x.strip() and not x.startswith("#")])
    diff = sorted(set(lines("explain-v16")) ^ set(lines("explain-v15")))
    assert [d.split("=")[0].strip() for d in diff] == ["display", "id", "id", "write", "write"]       # v15 と違うのは版の名前・書く段・表示だけ
    import reapply_t100
    assert all(ok for _n, ok, _d in reapply_t100.version_rows(cfg))
    for bad in ({"display": "d100-v2"}, {"write": "w99-v1"}, {"write": "w100-v2"}):           # 設定の確かめ
        c = copy.deepcopy(cfg)
        c["pipeline"].update(bad)
        with pytest.raises(ValueError):
            RT.display(c)
    c = copy.deepcopy(_cfg("explain-v14"))
    c["pipeline"]["display"] = "d100-v1"
    with pytest.raises(ValueError):
        RT.display(c)
    spec = SY.all_pairs()["synS"]
    with pytest.raises(ValueError):                                                        # runner も知らない規則の版は断る
        RN.run_pair(spec, FakeW(), cells=("A",), label_sha=cfg["prompts"]["label_sha256"], select_sha=WR.SHA256, questions="q95-v3",
                    write="w100-v2")
    import explain_service as XSV                                                          # 本番の流れは explain-v16 を起動で断る
    assert X.DISPLAY_D100 is XSV._display_d100 and X._d100() is False                     # 本番の既定の版では切
    monkeypatch.setenv("POX_EXPLAIN_BACKEND", "local_http")
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v16")
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT", "http://127.0.0.1:1")
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT_KEY", "x" * 32)
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)
    with pytest.raises(SystemExit):
        XSV.startup_check()
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)
    # explain-v15 の動き（書く段の出力・カード・数）は main と同じ。w100-v1 は文のほかは同じ（選んだ組・状態・カードの形）
    assert _behavior_digest() == BEHAVIOR_MAIN
    for sid in FIVE:
        o15, r15 = _run15(SY.all_pairs()[sid], FakeW())
        o16, r16 = _run(SY.all_pairs()[sid], FakeW(), "explain-v16")
        assert [(p["n"], p["status"], p["candidates"], [c["cand"] for c in p["chosen"]]) for res in o15["write"].values() for p in res] == \
            [(p["n"], p["status"], p["candidates"], [c["cand"] for c in p["chosen"]]) for res in o16["write"].values() for p in res]
        assert r16["counts"]["write"]["version"] == "w100-v1" and set(r16["counts"]["write"]["hits"]) <= set("abcd")
        assert set(r16["counts"]["write"]) - set(r15["counts"]["write"]) == {"hits", "form_b_whole", "form_b_whole_fail"}
        for w in ("A", "B"):
            a, b = copy.deepcopy(o15["cards"][w]), copy.deepcopy(o16["cards"][w])
            for c in (a, b):
                c.pop("output_digest")
                for p in c["purposes"] + c["reverse_purposes"]:
                    p.pop("meaning")
            assert a == b


# ── 720〜721：当て直す・画面 ────────────────────────────────────────────────────────
def _reapply_setup(tmp_path, monkeypatch):
    """9 回目・10 回目を偽のサーバーで流しておき、サーバーを止める。返り値: (reapply_t100, render_t100)。"""
    srv, url = _serve()
    try:
        _r98, run_t99 = _setup(tmp_path, monkeypatch, url)
        assert run_t99.main(["--url", url]) == 0
    finally:
        srv.shutdown()                                                                     # 当て直しはサーバーを使わない
    import reapply_t100
    import render_t100
    monkeypatch.setattr(reapply_t100, "LOCAL", str(tmp_path))
    monkeypatch.setattr(render_t100, "LOCAL", str(tmp_path))

    def no_net(*a, **k):
        raise AssertionError("サーバーに送った")
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", no_net)
    return reapply_t100, render_t100


def test_t720_reapply(tmp_path, monkeypatch, capsys):
    RA, _RD = _reapply_setup(tmp_path, monkeypatch)
    before = {d: _tree(tmp_path / d) for d in ("t98", "t99")}
    opened = _spy(monkeypatch)
    capsys.readouterr()
    assert RA.main(["--check"]) == 0 and not (tmp_path / "t100").exists()                 # --check は何も書かない
    assert RA.main([]) == 0
    out = capsys.readouterr().out
    assert {d: _tree(tmp_path / d) for d in ("t98", "t99")} == before                     # 前の記録は書き換えない
    assert not [p for p in opened if isinstance(p, str) and p.endswith("r4_test.json")]
    leaks = [t for t in _texts(8) if t in out] + [n for n in NAMES if n in out]
    assert not leaks                                                                      # PowerShell に文・名前は出さない
    for word in ("10 回目から変わった", "決まりごと", "使った形", "e（出なかった側を出した）", "f（この求めについては）", "g（この目的に）",
                 "形 B（見る部分）も外れた"):
        assert word in out
    root = tmp_path / "t100"
    rec = json.load(open(root / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["done"] == list(ORDER6) and rec["version_key"].startswith("t100:")
    assert rec["explain_version_key"] == KEY_V16 and rec["write_rules"] == "w100-v1" and rec["display"] == "d100-v1"
    first = {}
    for name in ORDER6:
        assert sorted(os.listdir(root / name)) == ["behind.json", "cards.json", "outputs.json", "record.json"]
        r = json.load(open(root / name / "record.json", encoding="utf-8"))
        assert r["state"] == "done" and r["calls"] == 0 and r["versions"]["pipeline"]["display"] == "d100-v1"
        assert r["record"]["replayed_from"]["stage4"] == f"local/{'t98' if name in ('synS', 'synL', 'kaoru_pa') else 't99'}/{name}"
        assert not [q for q in r["record"]["requests"] if q["stage"] == "label"]           # 段4 は前の答え
        o = json.load(open(root / name / "outputs.json", encoding="utf-8"))
        o99 = json.load(open(tmp_path / "t99" / name / "outputs.json", encoding="utf-8"))
        assert RA.chosen_of(o) == RA.chosen_of(o99)                                         # 選んだ組は 10 回目と同じ
        c, c99 = json.load(open(root / name / "cards.json", encoding="utf-8")), json.load(open(tmp_path / "t99" / name / "cards.json", encoding="utf-8"))
        for w in ("A", "B"):                                                                # カードは ① の文のほか 10 回目と同じ
            a, b = copy.deepcopy(c["cards"][w]), copy.deepcopy(c99["cards"][w])
            for x in (a, b):
                x.pop("output_digest")
                for p in x["purposes"] + x["reverse_purposes"]:
                    p.pop("meaning")
            assert a == b
        ch = r["changes"]
        assert ch["sentences"] == sum(len(p["chosen"]) for res in o["write"].values() for p in res)
        assert ch["changed"] == sum(1 for a, b in zip(RA.write_rows(o), RA.write_rows(o99)) if a["sentence"] != b["sentence"])
        first[name] = (open(root / name / "cards.json", "rb").read(), open(root / name / "outputs.json", "rb").read())
    assert rec["totals"]["sentences"] == sum(json.load(open(root / n / "record.json", encoding="utf-8"))["changes"]["sentences"] for n in ORDER6)
    assert RA.main([]) == 0                                                                # 何度でも当て直せる（同じになる）
    for name in ORDER6:
        assert (open(root / name / "cards.json", "rb").read(), open(root / name / "outputs.json", "rb").read()) == first[name]
    # 前と違えば止まる：選んだ組
    bad = tmp_path / "bad"
    shutil.copytree(tmp_path, bad, ignore=shutil.ignore_patterns("bad"))
    monkeypatch.setattr(RA, "LOCAL", str(bad))
    p = bad / "t99" / "synL" / "outputs.json"
    o = json.load(open(p, encoding="utf-8"))
    res = next(res for res in o["write"].values() if any(x["candidates"] for x in res))
    pp = next(x for x in res if x["candidates"])
    pp["candidates"] = pp["candidates"][::-1] + ["X999"]
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    capsys.readouterr()
    assert RA.main([]) == 1
    rb = json.load(open(bad / "t100" / "record.json", encoding="utf-8"))
    assert rb["state"] == "error" and rb["error"]["pair"] == "synL" and rb["done"] == ["synS"] and not (bad / "t100" / "synL").exists()
    assert RA.CHOSEN_NG in capsys.readouterr().out
    # 前と違えば止まる：書く段のプロンプト
    shutil.copyfile(tmp_path / "t99" / "synL" / "outputs.json", p)
    o = json.load(open(p, encoding="utf-8"))
    c0 = next(c for res in o["write"].values() for x in res for c in x["chosen"])
    c0["nu"]["sentence"] = c0["nu"]["sentence"] + "架空"
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    assert RA.main([]) == 1 and "プロンプトが 10 回目と違う" in json.load(open(bad / "t100" / "record.json", encoding="utf-8"))["error"]["why"]
    # 10 回目が無ければ止まる（何も書かない）
    shutil.rmtree(bad / "t99")
    shutil.rmtree(bad / "t100")
    with pytest.raises(SystemExit):
        RA.main(["--check"])
    with pytest.raises(SystemExit):
        RA.main([])
    assert not (bad / "t100").exists()


def test_t721_render(tmp_path, monkeypatch, capsys):
    import explanation as X
    RA, RD = _reapply_setup(tmp_path, monkeypatch)
    assert RA.main([]) == 0
    keep = (X.PARAGRAPH_PART, X.DISPLAY_D100)
    st = copy.deepcopy(X.STATE_TEXT)
    capsys.readouterr()
    assert RD.main([]) == 0
    out = capsys.readouterr().out
    assert (X.PARAGRAPH_PART, X.DISPLAY_D100) == keep and X.STATE_TEXT == st               # 本番の部品の切り替えを元に戻す
    assert not [t for t in _texts(8) if t in out] and not [n for n in NAMES if n in out]
    root = tmp_path / "t100"
    pages = [os.path.join(dp, f) for dp, _d, fs in os.walk(root) for f in fs if f.endswith(".html")]
    assert len(pages) == 3 + 6 * 5
    allh = ""
    for p in pages:
        h = open(p, encoding="utf-8").read()
        allh += h
        v = _visible(h)
        assert not COUNT_RE.search(v), (p, COUNT_RE.search(v).group(0))
        assert "t99-forms" not in h and "形 A" not in v and "形 B" not in v                  # 並べ書きは外した
        assert "⟦" not in h
    assert X.STATE_TEXT["all"] not in allh and "この目的に、つながる意味があります。" in allh      # g
    for name in ORDER6:                                                                     # 画面 3 は受けた人の側が先
        for f in ("screen3_B_receives_from_A.html", "screen3_A_receives_from_B.html"):
            h = open(root / "screens" / name / f, encoding="utf-8").read()
            if "ex-side-rev" in h and "ex-side-main" in h:
                assert h.index("ex-side-rev") < h.index("ex-side-main")
    fc = open(root / "fictional_for_claude.html", encoding="utf-8").read()
    role = set()                                                                           # KAORU×PA の役（test_t99 の ROLE）の文
    _walk(ROLE, role)
    assert not [n for n in NAMES if n in fc] and not [t for t in role if t in fc]
    assert fc.count("<h1>") == 5
    kp = open(root / "kaoru_pa_screens.html", encoding="utf-8").read()
    assert kp.count('<div class="t98-shot">') == 4
    for f in ("screen1_A_sees_B.html", "screen3_B_receives_from_A.html", "screen1_B_sees_A.html", "screen3_A_receives_from_B.html"):
        body = open(root / "screens" / "kaoru_pa" / f, encoding="utf-8").read()
        inner = re.search(r'【実験】手元の画面（本番ではない）：.*?</p>(.*)</body>', body, re.S).group(1)
        assert inner in kp
    idx = open(root / "index.html", encoding="utf-8").read()
    assert 'href="kaoru_pa_screens.html"' in idx and 'href="fictional_for_claude.html"' in idx
    # 条件の行は 9 回目のまま。行がある目的の状態の 1 行は g の言い方（render_t98 の既定は前のまま）
    import render_t98 as R98
    assert R98.annotate.__defaults__ == (None, None) and RD.STATE_ALL_COND == "この目的に、つながる意味があります。条件は確かめてください。"
    sym = '<div class="ex-purpose" data-ref="viewer.purpose.p1"><p class="ex-state">' + X.D100_TEXT["all"] + "</p></div>"
    assert R98.annotate(sym, {"purposes": [], "reverse_purposes": []}, [], "A") == (sym, 0)


# ── 722 ─────────────────────────────────────────────────────────────────────────
def test_t722_readme_config_and_production_untouched():
    for d in ("src", "scripts/explain_pipeline", "templates"):                           # 本番の流れは 11 回目の一式を呼ばない
        for dp, _ds, fs in os.walk(os.path.join(ROOT, d)):
            for f in fs:
                if f.endswith((".py", ".html")):
                    t = open(os.path.join(dp, f), encoding="utf-8").read()
                    assert "reapply_t100" not in t and "render_t100" not in t and "t88_nemotron_pc" not in t, f
    assert "reapply_t100" not in open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    text = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = text.split("## 11 回目（指示書100）")[1].split("\n---\n")[0]
    blocks = [b.strip() for b in re.findall(r"```powershell\n(.*?)```", sec, re.S)]
    assert all(len(b.splitlines()) == 1 for b in blocks)                                   # 1 つの枠に 1 行
    assert blocks == ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline",
                      "cd scripts\\experiments\\t88_nemotron_pc", "py reapply_t100.py --check", "py reapply_t100.py", "py render_t100.py",
                      "Start-Process $HOME\\pox-t88\\local\\t100\\kaoru_pa_screens.html", "Start-Process $HOME\\pox-t88\\local\\t100\\index.html"]
    assert "start_server" not in sec.split("1. リポジトリ")[1]                              # サーバーは要らない
    for w in ("r4 のファイルは使いません", "KAORU×PA の画面と裏側の一覧は渡しません", "fictional_for_claude.html", "kaoru_pa_screens.html",
              "何度当て直してもかまいません", "画面 3 の 2 枚が、受けた人に分かる内容になっているか", "py -3.11 -m pip install"):
        assert w in sec, w
    from t88_common import load_config
    cfg = load_config({})
    assert cfg["t100"] == {"version": "explain-v16", "out": "t100", "t99": "t99"}
    assert cfg["t99"]["version"] == "explain-v15"                                          # 10 回目の設定は前のまま
    src = "".join(open(os.path.join(EXP, f), encoding="utf-8").read() for f in ("reapply_t100.py", "render_t100.py"))
    assert "r4_test.json" not in src and "NemotronWriteEndpoint" not in src and "start_server" not in src
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    assert not [f for f in tracked if f.startswith("local/")]
