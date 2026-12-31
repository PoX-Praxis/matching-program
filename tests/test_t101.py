"""指示書101【実験】12 回目：表示の規則 d101-v1（二人の文を枠の中で上下に並べて見せる画面）・explain-v17・画面 3 の新しい形・
render_t101.py の確かめ。テスト 723〜732。
テストの中の架空の文（data/explanation_bench/synthetic_v1.json の 5 組と、test_t100・このファイルで書いた架空の人）と、偽の答えだけを使う。
モデルは動かさない。r4 のファイルは使わない・求めない。

723 片側だけ・両側・どちらにも無い（部品だけで見る。showable は変えない）・側の順（§2-2：申請した人の求めの側が先・片方だけなら、その側）
724 一つの目的に 2 組・100 字を超える文・目的が三つ・v4 の人（枠の上・間・下・「全文を見る」・「目的：」の行）
725 注意の文がくり返されない・「書かれていません」と禁止の語・数値が出ない（画面 1・画面 3・承認の後）・画面 1 に画面 3 だけの文が出ない
726 画面 3 の流れ：d101-v1 の申請だけ新しい形の文を返す・受けた人の render_digest は画面 3 に出した HTML から・承認の後も「あなた」と
    同じ側の順・合意の記録（a1.1）は、同じカードなら d101-v1 でも前と同じ
727 名前・文に記号や HTML の文字が入っても、置き換えが崩れない
728 前に保存した表示（d101-v1 でない）は、切り替えを入れても main と同じ。explain-v06〜v16 の鍵と表示も main と同じ。
    d101-v1 でない申請の受信箱の画面（テンプレート・返す文）も main と同じ
729 explain-v17：既定ではない・鍵・v16 と違うのは版の名前と表示の規則の版だけ・本番の流れは起動で断る・切り替えは v17 のときだけ
730 受信箱の画面 3 の形：§3 の並び・承認にだけチェックが要る・見送りの確認（1 回）と 400 字・押す所 44px 以上・名前はエスケープ
731 render_t101：11 回目の記録だけを読む・--check は何も書かない・カードが 11 回目と違えば止まる・前の記録は書き換えない・
    組ごとに 4 枚・画面 3 は書く欄とボタン・条件の行は枠の「間」の文の下・fictional_for_claude.html は架空の 5 組だけ・
    本番の部品の切り替えを元に戻す・画面に数値が無い
732 README 12 回目（1 つの枠に 1 行）・config.toml [t101]・本番の流れは render_t101 を呼ばない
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
sys.path[:0] = [ROOT, os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

import t101_revert as RV  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from test_t95 import KEYS_MAIN  # noqa: E402
from test_t96 import KEY_V12, KEY_V13  # noqa: E402
from test_t97 import KEY_V14  # noqa: E402
from test_t98 import COUNT_RE, _visible  # noqa: E402
from test_t99 import FIVE, KEY_V15, NAMES, ORDER6, ROLE, FakeW  # noqa: E402
from test_t100 import (DISPLAY_MAIN, KEY_V16, NAMES_CD, OneSided, OneSidedW, _display_digest, _one_sided, _reapply_setup,  # noqa: E402
                       _run, _walk)
from test_t61_resonance_gate import _cli, db  # noqa: E402,F401
from test_t65b2_two_layer import world2  # noqa: E402,F401
from test_t68_screens import _offer, _state, xs  # noqa: E402,F401

KEY_V17 = "explain-v17:60472a9491a69ada246a9eb78b4b4fff0d8d94a4556d1324615b7b7720f69ec0"

# 目的が三つ・一つの目的に 2 組・100 字を超える文（このファイルで書いた架空の二人）
LONG = ("川の生き物については、学生の頃から地元の川に通って魚や水生昆虫を調べ続け、観察の記録を毎年まとめて市の博物館に届けてきたほか、"
        "近所の小学校の総合学習の時間に呼ばれて、子どもたちと川に入って生き物を探す手伝いを何度もしてきました。")
E3 = {"id": "syn-e3", "schema_version": "v5",
      "purposes": [{"purpose_id": "p1", "向かう先": "地域の川の生き物を調べて、子ども向けの観察会を開きたい", "手段": "",
                    "必要像": [{"文": "川の生き物を調べ続けてきた人", "必須": True, "型": "経験"}]},
                   {"purpose_id": "p2", "向かう先": "古い農具を集めて、小さな展示室をつくりたい", "手段": "",
                    "必要像": [{"文": "古い農具を持っている人", "必須": True, "型": "資源"}]},
                   {"purpose_id": "p3", "向かう先": "週末に、地域の昔話を朗読する会を続けたい", "手段": "",
                    "必要像": [{"文": "朗読の練習を続けてきた人", "必須": False, "型": "経験"}]}],
      "与え像": [{"型": "経験", "文": "子ども会の行事の段取りを、長く担ってきました。"}], "関心": [], "現状": {}, "supporting_material": {}}
F3 = {"id": "syn-f3", "schema_version": "v5",
      "purposes": [{"purpose_id": "p1", "向かう先": "町の行事を、若い人と一緒に続けていきたい", "手段": "",
                    "必要像": [{"文": "行事の段取りを担ってきた人", "必須": True, "型": "経験"}]}],
      "与え像": [{"型": "経験", "文": LONG}], "関心": [], "現状": {}, "supporting_material": {}}
NAMES_EF = ("架空の五", "架空の六")
NOTE = "AI が、二人のプロフィールを読み比べた結果です。まちがえることがあります。"
NG_WORDS = ("書かれていません",)


def _three():
    return {"id": "synE3", "a": E3, "b": F3, "names": list(NAMES_EF),
            "people": {"A": {"name": NAMES_EF[0], "tag": "t-e"}, "B": {"name": NAMES_EF[1], "tag": "t-f"}}}


class _D101:
    """表示の規則 d101-v1 と C5 を入れて描き、終わったら元に戻す（d100 は切る）。"""

    def __init__(self, on=True):
        self.on = on

    def __enter__(self):
        import explanation as X
        self.X, self.keep = X, (X.PARAGRAPH_PART, X.DISPLAY_D100, X.DISPLAY_D101, X.NEGATION_CHECK)
        X.PARAGRAPH_PART = lambda: True
        X.DISPLAY_D100 = lambda: False
        X.DISPLAY_D101 = (lambda: True) if self.on else (lambda: False)
        return X

    def __exit__(self, *a):
        self.X.PARAGRAPH_PART, self.X.DISPLAY_D100, self.X.DISPLAY_D101, self.X.NEGATION_CHECK = self.keep


_CACHE = {}


def _cards(name):
    """架空の組のカード（explain-v16 のまま作る。explain-v17 は表示の規則の版のほか同じ）。"""
    if name not in _CACHE:
        if name == "synV4":
            spec, ep = _one_sided(), OneSidedW()
        elif name == "synV4none":
            spec, ep = _one_sided(), type("W", (OneSided, FakeW), {})(no_d=True)
        elif name == "synE3":
            spec, ep = _three(), OneSidedW()
        else:
            spec, ep = SY.all_pairs()[name], FakeW()
        _CACHE[name] = _run(spec, ep, "explain-v16")[0]["cards"]
    return copy.deepcopy(_CACHE[name])


def _names(name):
    return {"synV4": NAMES_CD, "synV4none": NAMES_CD, "synE3": NAMES_EF}.get(name, ("架空の一", "架空の二"))


def _sym(X, cards, w, names):
    nm = (names[0], names[1]) if w == "A" else (names[1], names[0])
    return X.render_symbolic(cards[w], names=nm)


def _sides(h):
    return re.findall(r'<div class="ex-dside" data-side="(main|rev)">', h)


def _frames(h):
    return re.findall(r'<div class="ex-frame" data-i="(\d+)" data-rel="(\w+)"', h)


# ── 723：片側だけ・両側・どちらにも無い・側の順 ─────────────────────────────────────────
def test_t723_one_sided_both_neither_and_side_order():
    with _D101() as X:
        # 片側だけ（C は v4 で目的の欄が無く、欠かせない要素も無い。D の求めの側にだけつながりがある）
        cards = _cards("synV4")
        a = _sym(X, cards, "A", NAMES_CD)          # 見る人＝C（申請した人）。C の求めにはつながりが無い → 相手の求めの側が先
        b = _sym(X, cards, "B", NAMES_CD)          # 見る人＝D。D の求めにつながりがある → D の求めの側が先
        assert X.is_d101(a) and X.is_d101(b)
        assert _sides(a) == ["rev", "main"] and _sides(b) == ["main", "rev"]
        for h in (a, b):
            assert h.count('<div class="ex-frame" data-i=') == 2 and h.count('<p class="ex-nf">') + h.count("ex-frame-none") == 1
            assert h.count(X.D101_TEXT["not_mismatch"]) == 1 and h.count(X.D101_BELOW) == 1
        assert "⟦T⟧の求めと、⟦V⟧" in a and a.index("⟦T⟧の求めと、⟦V⟧") < a.index("⟦V⟧の求めと、⟦T⟧")
        # 両側（synL：申請した人の求めの側が先）
        for name in ("synL", "synM", "synS10", "synM_kyomei"):
            cards = _cards(name)
            for w in ("A", "B"):
                h = _sym(X, cards, w, _names(name))
                assert _sides(h) == ["main", "rev"], (name, w)
                assert X.D101_BELOW not in h and "ex-frame-none" not in h
        # どちらにも無い（部品だけで見る。render_symbolic は前のまま出さない＝showable は変えない）
        cards = _cards("synV4none")
        for w in ("A", "B"):
            checked, _ = X.check(cards[w], names=NAMES_CD)
            assert X.showable(checked) is False and X.render_symbolic(cards[w], names=NAMES_CD) is None
            sides, first = X.d101_sides(checked)
            assert first == "main" and [re.search(r'data-side="(\w+)"', s).group(1) for s in sides] == ["main", "rev"]
            allh = "".join(sides)
            assert allh.count("ex-frame-none") + allh.count('<p class="ex-nf">') == 2 and "data-i=" not in allh
            assert allh.count(X.D101_BELOW) == 1                       # 画面 3 の「下の欄で尋ねられます」は全体で一度だけ
            assert allh.count(X.D101_TEXT["not_mismatch"]) == 2        # 側ごとに一度
    with _D101(on=False) as X:                                         # 切のときは前の形（印が無い）
        assert not X.is_d101(_sym(X, _cards("synV4"), "A", NAMES_CD))


# ── 724：一つの目的に 2 組・100 字を超える文・目的が三つ・v4 の人 ────────────────────────────
def test_t724_two_pairs_long_sentence_three_purposes_v4():
    assert len(LONG) > 100
    with _D101() as X:
        cards = _cards("synE3")
        h = _sym(X, cards, "A", NAMES_EF)
        main = h[h.index('data-side="main"'):h.index('data-side="rev"')]
        assert main.count('<div class="ex-purpose ex-dp"') == 3                                 # 目的が三つ
        for goal in ("地域の川の生き物を調べて、子ども向けの観察会を開きたい", "古い農具を集めて、小さな展示室をつくりたい",
                     "週末に、地域の昔話を朗読する会を続けたい"):
            assert f'<p class="ex-goal">目的：{goal}</p>' in main
        blocks = re.split(r'<div class="ex-purpose ex-dp"', main)[1:]
        assert [b.count('<div class="ex-frame" data-i=') for b in blocks] == [2, 2, 2]          # 一つの目的に 2 組
        assert main.count(f'<p class="ex-fr-s">{LONG}</p>') == main.count(LONG) == 6             # 100 字を超える一文を省かずに出す（各枠の下）
        assert "ex-full" not in main                                                            # 原文が一文だけなら「全文を見る」は無い
        for b in blocks:                                                                        # 枠の上・間・下
            f = b[b.index('<div class="ex-frame"'):]
            top, mid, bot = f.index("ex-fr-top"), f.index("ex-fr-mid"), f.index("ex-fr-bot")
            assert top < mid < bot and "⟦V⟧の「" in f[top:mid] and "⟦T⟧の「" in f[mid:]
            assert "ex-fr-top ⟦cV⟧" in f and "ex-fr-bot ⟦cT⟧" in f
        # 欠かせない要素の枠が先（目的 1 の 1 つ目の枠は求めの文「川の生き物を調べ続けてきた人」）
        assert blocks[0].index("川の生き物を調べ続けてきた人") < blocks[0].index('data-i="1"')
        # 原文がその一文より長いときは「全文を見る」（synL）
        hl = _sym(X, _cards("synL"), "A", _names("synL"))
        full = re.findall(r'<details class="ex-full"><summary>全文を見る</summary><p class="ex-full-s">(.*?)</p></details>', hl)
        assert full and all(len(t) > 0 for t in full)
        pairs = re.findall(r'<p class="ex-fr-s">([^<]*)</p><details class="ex-full"><summary>全文を見る</summary>'
                           r'<p class="ex-full-s">([^<]*)</p>', hl)
        assert len(pairs) == len(full)
        for one, whole in pairs:
            assert one in whole and one != whole
        # v4 の人（synS の B）：「目的：」の行が無い・求めの欄は「必要としている相手」
        cs = _cards("synS")
        hb = _sym(X, cs, "B", _names("synS"))
        side = hb[hb.index('data-side="main"'):]
        side = side[:side.index('data-side="rev"')] if 'data-side="rev"' in side else side
        assert "ex-goal" not in side and "の「必要としている相手」" in side
        ha = _sym(X, cs, "A", _names("synS"))
        assert "ex-goal" in ha[ha.index('data-side="main"'):ha.index('data-side="rev"')]                 # v5 の人には出す


# ── 725：くり返さない・書かない文・数値 ─────────────────────────────────────────────────
@pytest.fixture
def screens(monkeypatch):
    """架空の組（5 組・片側だけ・目的が三つ）の画面 1・画面 3・承認の後（申請した人・受けた人）。{(組, 向き, 画面): HTML}。"""
    import app as appmod
    out = {}
    with _D101() as X:
        for name in tuple(FIVE) + ("synV4", "synE3"):
            cards = _cards(name)
            n = _names(name)
            for w, (v, t) in (("A", (n[0], n[1])), ("B", (n[1], n[0]))):
                nm = {"viewer": v, "target": t}
                sym = X.render_symbolic(cards[w], names=(v, t))
                out[(name, w, 1)] = X.personalize(sym, "viewer", nm)
                out[(name, w, 3)] = X.incoming_html(sym, nm)
                monkeypatch.setattr(appmod, "_explanation_names", lambda a, b, nm=nm: nm)
                row = {"from_subject": "u-a", "to_subject": "u-b", "deleted_at": None, "supplements": [], "symbolic_html": sym,
                       "approved_at": "2026-12-28T00:00:00", "card_as_of": None}
                out[(name, w, "ap")] = appmod._approved_view("u-a", "u-b", row)["html"]
                out[(name, w, "ar")] = appmod._approved_view("u-b", "u-a", row)["html"]
    yield out


def test_t725_no_repeat_no_ng_words_no_numbers(screens):
    import explanation as X
    read = {k: X.D101_TEXT["read"].format(v=f"{(_names(k[0])[0] if k[1] == 'A' else _names(k[0])[1])} さん") for k in screens}
    for k, h in screens.items():
        v = _visible(h)
        assert "⟦" not in h and "<!--ex:d101:" not in h, k
        assert h.count(NOTE) == 1, k                                                   # 注意の文は一度だけ
        assert not [w for w in NG_WORDS + X.FORBIDDEN_WORDS if w in v], (k, [w for w in NG_WORDS + X.FORBIDDEN_WORDS if w in v])
        assert not COUNT_RE.search(v), (k, COUNT_RE.search(v).group(0) if COUNT_RE.search(v) else "")
        assert v.count(X.D101_TEXT["below"]) <= (1 if k[2] == 3 else 0), k                # 画面 3 だけ・全体で一度
        assert v.count(read[k]) == (1 if k[2] == 3 else 0), k                              # 「〇〇さんも、申請の前に…」は画面 3 だけ
        assert "あなた" in v and v.count(X.D101_TEXT["about"]) == 1, k
        assert "<details class=\"ex-about\">" in h and "<details class=\"ex-about\" open" not in h   # 最初は閉じている
        assert h.count('<div class="ex-dside"') in (1, 2)
        if k[2] in (1, 3):
            assert h.count("補足する") == 1                                           # 画面 1・画面 3 の部品は前のまま（画面 3 は画面が隠す）
        else:
            assert "補足する" not in h                                                # 承認の後は置かない
    for name in ("synV4",):                                                             # 片側だけ：画面 3 に「下の欄で尋ねられます」
        assert X.D101_TEXT["below"] in _visible(screens[(name, "A", 3)])
        assert X.D101_TEXT["below"] in _visible(screens[(name, "B", 3)])


# ── 726：画面 3 の流れ（申請 → 受信 → 承認） ─────────────────────────────────────────────
def _flow(monkeypatch, other, on):
    """架空の流れのカード（synL の A）で、me が other に申請し、other が承認する。返り値: (受信の JSON, 承認の記録の行, 承認の後の 2 つ)。"""
    import app as appmod
    import explanation as X
    import explanation_store as S
    cards = _cards("synL")

    def view(v, t):
        names = appmod._explanation_names(v, t)
        with _D101(on=on):
            sym = X.render_symbolic(cards["A"], names=tuple(names.values()))
        return {"card": cards["A"], "symbolic": sym, "names": names, "html": X.personalize(sym, "viewer", names)}
    monkeypatch.setattr(appmod, "_explanation_view", view)
    d = _cli("me").get(f"/api/explanations/card?with={other}").get_json()
    assert d["status"] == "ok" and ("あなた" in d["html"]) and "⟦" not in d["html"]
    assert _offer(other=other).status_code == 200 and _state("me", other) == "pending_out"
    inc = _cli(other).get("/api/explanations/incoming?with=me").get_json()
    assert _cli(other).post("/approve", json={"to_id": "me", "explanation_confirmed": True}).status_code == 200
    assert _state("me", other) == "connected"
    row = S.approved_render("me", other, db_path=appmod.DB)
    after = (_cli("me").get(f"/api/explanations/card?with={other}").get_json(),
             _cli(other).get("/api/explanations/card?with=me").get_json())
    return inc, row, after


def test_t726_screen3_flow_digest_and_agreement(xs, monkeypatch):
    import app as appmod
    import display_names
    import explanation as X
    import explanation_agreement as XA
    import explanation_store as S
    display_names.set_display_name("c_z", "ソラ", db_path=appmod.DB)
    monkeypatch.setenv("POX_EXPLANATION_ALLOWLIST", "me+c_full,me+c_z")
    inc, row, (ap, ar) = _flow(monkeypatch, "c_full", on=True)
    # d101-v1 の申請だけ、画面 3 の新しい形の文（申請した人の名前を入れたただの文）を返す
    assert inc["status"] == "ok" and inc["layout"] == X.D101_VERSION and inc["screen3"] == X.screen3_texts({"viewer": "アオイ"})
    assert inc["screen3"]["title"] == "アオイ さんから、つながりの申請が届きました"
    h = inc["html"]
    assert "⟦" not in h and "あなた" in h and "アオイ さん" in h and "ハル さん" not in h       # 画面 3 も読む人（ハル）は「あなた」
    assert X.D101_TEXT["read"].format(v="アオイ さん") in h
    assert _sides(h) == ["main", "rev"] and "ex-fr-top ex-them" in h and "ex-fr-bot ex-you" in h  # 申請した人の求めの側が先・色は人で
    # 受けた人の render_digest は、画面 3 に出した HTML（受信の口が返したもの）から作る
    assert S.verify_digest(h, row["recipient_digest"], row["recipient_key_id"])
    assert S.verify_digest(row["viewer_html"], row["viewer_digest"], row["viewer_key_id"]) and X.is_d101(row["symbolic_html"])
    # 承認の後：読む人を「あなた」・側の順は保存した表示のまま（二人とも同じ）・承認の時の日付
    for d, me_name, other_name in ((ap, "アオイ", "ハル"), (ar, "ハル", "アオイ")):
        assert d["status"] == "approved" and d["approved_at"] and "⟦" not in d["html"]
        assert "あなた" in d["html"] and f"{other_name} さん" in d["html"] and f"{me_name} さん" not in d["html"]
        assert _sides(d["html"]) == ["main", "rev"] and "補足する" not in d["html"]
        assert X.D101_TEXT["below"] not in d["html"] and "申請の前にこの内容を読んでいます" not in d["html"]
    assert "ex-fr-top ex-you" in ap["html"] and "ex-fr-top ex-them" in ar["html"]
    # 合意の記録（a1.1）：同じカードなら、前の表示（d101-v1 でない）で承認したときと同じ
    inc0, row0, _ = _flow(monkeypatch, "c_z", on=False)
    assert "layout" not in inc0 and "screen3" not in inc0 and not X.is_d101(row0["symbolic_html"])
    assert row["card_json"] == row0["card_json"]
    card = json.loads(row["card_json"])
    a1, a10 = XA.a1_object(card, "me", "c_full"), XA.a1_object(json.loads(row0["card_json"]), "me", "c_full")
    assert XA.CANON_VERSION == "a1.1" and a1 == a10 and XA.pair_digest(a1) == XA.pair_digest(a10)
    assert any(p["pairs"] for p in a1["purposes"])
    assert row["a1_json"] and row0["a1_json"] and row["agreed_event_hash"] and row0["agreed_event_hash"]   # 合意の記録は書いた
    x, y = json.loads(row["a1_json"]), json.loads(row0["a1_json"])
    assert json.dumps(x, sort_keys=True).replace("c_full", "R") == json.dumps(y, sort_keys=True).replace("c_z", "R")


# ── 727：名前・文の記号と HTML の文字 ───────────────────────────────────────────────────
def test_t727_names_and_texts_with_symbols():
    import explanation as X
    bad = {"viewer": '<b>&"⟦T⟧⟦cT⟧', "target": "⟦V⟧'<i>⟦below⟧"}
    with _D101() as X:
        cards = _cards("synL")
        card = cards["A"]
        ref = card["purposes"][0]["elements"][0]["need_ref"]                       # 枠に出る文
        c0 = next(c for c in card["citations"] if c["ref"] == ref)
        c0["text"] = c0["text"] + "⟦V⟧⟦cT⟧<script>&amp;"                        # 利用者の文の中の記号（引用の句はそのまま）
        sym = X.render_symbolic(card, names=("甲", "乙"))
        assert sym and "&#x27E6;V&#x27E7;&#x27E6;cT&#x27E7;&lt;script&gt;&amp;amp;" in sym and "<script>" not in sym
        n_v, n_t, n_cv, n_ct = (len(re.findall(re.escape(s), sym)) for s in ("⟦V⟧", "⟦T⟧", "⟦cV⟧", "⟦cT⟧"))
        assert n_v and n_t and n_cv and n_ct
        for reader, you in (("viewer", "V"), ("target", "T")):
            h = X.personalize(sym, reader, bad)
            assert "⟦" not in h.replace("&#x27E6;", "") and "<b>" not in h and "<i>" not in h and "<script>" not in h
            esc_v = '&lt;b&gt;&amp;&quot;&#x27E6;T&#x27E7;&#x27E6;cT&#x27E7; さん'
            esc_t = "&#x27E6;V&#x27E7;&#x27;&lt;i&gt;&#x27E6;below&#x27E7; さん"
            assert h.count("あなた") == (n_v if you == "V" else n_t)
            assert h.count(esc_t if you == "V" else esc_v) == (n_t if you == "V" else n_v)
            assert h.count("ex-you") == (n_cv if you == "V" else n_ct) and h.count("ex-them") == (n_ct if you == "V" else n_cv)
            plain = X.personalize(sym, reader, {"viewer": "甲", "target": "乙"})
            assert re.sub(r"ex-(you|them)", "", h).count("&#x27E6;V&#x27E7;&#x27E6;cT&#x27E7;&lt;script&gt;") == 1
            assert len(_frames(h)) == len(_frames(plain))
        inc = X.incoming_html(sym, bad)
        assert X.D101_TEXT["read"].format(v=esc_v) in inc and "⟦" not in inc.replace("&#x27E6;", "")
        assert "<b>" not in inc
    s3 = X.screen3_texts(bad)                                                          # 画面 3 の文はただの文（画面がエスケープする）
    assert s3["title"] == f'{bad["viewer"]} さんから、つながりの申請が届きました'
    t = open(os.path.join(ROOT, "templates", "inbox.html"), encoding="utf-8").read()
    fn = t[t.index("async function renderD101("):t.index("\n}\n", t.index("async function renderD101("))]
    uses = re.findall(r"\$\{([^}]*\bs\.\w+[^}]*)\}", fn)
    assert uses and all(re.fullmatch(r"escHtml\(s\.\w+\)", u.strip()) for u in uses), uses


# ── 728：前に保存した表示・v06〜v16・d101-v1 でない受信箱は main と同じ ────────────────────────────
def test_t728_old_saved_versions_and_inbox_same_as_main(xs, monkeypatch):
    import explanation as X
    # 前に保存した表示（d101-v1 でない）：切り替えを入れても、並べ直す道（画面 3・承認の後・画面 1）は前のまま
    for name in ("synL", "synV4", "synS"):
        cards = _cards(name)
        for w in ("A", "B"):
            with _D101(on=False) as X:
                old = X.render_symbolic(cards[w], names=_names(name))
                nm = {"viewer": "見る人", "target": "受けた人"}
                base = (X.personalize(old, "viewer", nm), X.incoming_html(old, nm), X.side_layout(old, first="rev"))
            assert not X.is_d101(old)
            with _D101(on=True) as X:
                assert (X.personalize(old, "viewer", nm), X.incoming_html(old, nm), X.side_layout(old, first="rev")) == base
                assert X.is_d101(X.render_symbolic(cards[w], names=_names(name)))
    # explain-v06〜v16：鍵は main と同じ・表示の規則は d101-v1 でない（切り替えは入らない）・切のときの表示は main と 1 バイトも同じ
    keys = {**KEYS_MAIN, "explain-v12": KEY_V12, "explain-v13": KEY_V13, "explain-v14": KEY_V14, "explain-v15": KEY_V15,
            "explain-v16": KEY_V16}
    import explain_service as XSV
    for v, k in keys.items():
        c = RT.load(env={}, version=v)
        assert RT.version_key(c, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k and RT.display(c) != X.D101_VERSION
        monkeypatch.setenv("POX_EXPLAIN_VERSION", v)
        monkeypatch.setattr(XSV, "_CFG", None, raising=False)
        assert XSV._display_d101() is False
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)
    monkeypatch.delenv("POX_EXPLAIN_VERSION")
    keep = X.DISPLAY_D101
    X.DISPLAY_D101 = lambda: False
    try:
        assert _display_digest() == DISPLAY_MAIN
    finally:
        X.DISPLAY_D101 = keep
    # d101-v1 でない申請の受信箱：テンプレートは d101-v1 の部分を除けば main と 1 バイトも同じ・受信の口は前の形の文だけ返す
    import t106_screens as P106                                                               # 指示書106 で直した受信箱は前の値に読み替える
    import t109_screens as P109                                                               # 指示書109 で直した受信箱も
    import t107_screens as P107                                                               # 指示書107 で直した受信箱も
    import t110_screens as P110                                                               # 指示書110 で直した受信箱・やり取りも
    for f in RV.MAIN_SHA256:
        d = P110.main_sha256(f, RV.reverted_sha256(f))
        assert P106.main_sha256(f, P109.main_sha256(f, P107.main_sha256(f, d))) == RV.MAIN_SHA256[f], f
    t = open(os.path.join(ROOT, "templates", "inbox.html"), encoding="utf-8").read()
    assert t.count("renderD101(") == 2 and 'd.layout === "d101-v1" && d.screen3 && o' in t     # 呼ぶのは d101-v1 の申請だけ
    assert _offer().status_code == 200                                                        # 前のカード（v0.4 の形の架空の 1 組）
    inc = _cli("c_full").get("/api/explanations/incoming?with=me").get_json()
    assert inc["status"] == "ok" and set(inc) == {"status", "html", "applicant_name"} and not X.is_d101(inc["html"])
    assert "あなた" not in inc["html"]


# ── 729：explain-v17 ─────────────────────────────────────────────────────────────────
def test_t729_v17_version(monkeypatch):
    import explanation as X
    cfg = RT.load(env={}, version="explain-v17")
    assert RT.load(env={})["version"]["id"] == "explain-v07" and cfg["version"]["id"] == "explain-v17"      # 既定ではない
    assert RT.version_key(cfg, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == KEY_V17
    assert RT.display(cfg) == X.D101_VERSION == "d101-v1" and RT.DISPLAYS[:2] == ("d100-v1", "d101-v1")   # d102-v1 は test_t102
    assert RT.version_record(cfg, "local_http")["display"] == "d101-v1"
    assert set(RT.VERSIONS) - {"explain-v18"} == set(KEYS_MAIN) | {f"explain-v1{i}" for i in range(2, 8)}   # v18 は test_t102
    lines = (lambda v: [x for x in open(RT.VERSIONS[v], encoding="utf-8").read().splitlines() if x.strip() and not x.startswith("#")])
    diff = sorted(set(lines("explain-v17")) ^ set(lines("explain-v16")))
    assert [d.split("=")[0].strip() for d in diff] == ["display", "display", "id", "id"]       # v16 と違うのは版の名前と表示の規則の版だけ
    for bad in ({"write": "w99-v1"}, {"display": "d101-v2"}):
        c = copy.deepcopy(cfg)
        c["pipeline"].update(bad)
        with pytest.raises(ValueError):
            RT.display(c)
    import explain_service as XSV
    assert X.DISPLAY_D101 is XSV._display_d101 and X._d101() is False                         # 本番の既定の版では切
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v17")
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)
    assert XSV._display_d101() is True and XSV._display_d100() is False                       # 切り替えは v17 のときだけ
    monkeypatch.setenv("POX_EXPLAIN_BACKEND", "local_http")                                    # 本番の流れは explain-v17 を起動で断る
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT", "http://127.0.0.1:1")
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT_KEY", "x" * 32)
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)
    with pytest.raises(SystemExit):
        XSV.startup_check()
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)


# ── 730：受信箱の画面 3 の形 ──────────────────────────────────────────────────────────
def test_t730_inbox_screen3_shape():
    import explanation as X
    t = open(os.path.join(ROOT, "templates", "inbox.html"), encoding="utf-8").read()
    fn = t[t.index("async function renderD101("):t.index("\n}\n", t.index("async function renderD101("))]
    order = ["s.title", "mdOf(o.at)", "s.profile", "ib-msgs", 'class="ib-explain"', 'class="ib-exchange"', "s.decide_head",
             "s.approve_label", "s.decline_label", 'class="ex-confirm"', 'class="ib-approve" disabled', 'class="ib-decline"']
    assert [fn.index(x) for x in order] == sorted(fn.index(x) for x in order)
    assert "onchange=\"syncApprove(this)\"" in fn and "askDecline(this)" in fn and "doDecline(" in fn   # 承認だけチェックが要る
    assert fn.count("disabled") == 1 and '<textarea maxlength="400"' in fn and "s.decline_confirm" in fn
    assert "skipOffer: true" in fn and "head: s.ask_head" in fn and "note: s.ask_note" in fn          # 申し出の文は並びに出さない
    assert ".ex-supp-btn" in fn
    css = t[t.index("/* d101-v1 { */"):t.index("/* } d101-v1 */")]
    assert re.search(r"\.ib-actions\.ib-stack \{[^}]*flex-direction: column", css)
    assert re.search(r"\.ib-actions\.ib-stack button \{[^}]*width: 100%;[^}]*min-height: 48px", css)
    assert re.search(r"\.ex-check \{[^}]*min-height: 44px", css) and re.search(r"\.ex-x-send \{[^}]*min-height: 44px", css)
    assert "overflow-wrap: anywhere" in css
    e = open(os.path.join(ROOT, "templates", "_explanation.html"), encoding="utf-8").read()
    ecss = e[e.index("/* d101-v1 { */"):e.index("/* } d101-v1 */")]
    assert re.search(r"summary \{[^}]*min-height: 44px", ecss) or "min-height: 44px" in ecss
    assert "var(--band-main)" in ecss and "var(--band-rev)" in ecss
    s = X.D101_SCREEN3
    assert s["approve_text"] == "接続が成立し、メッセージを送り合えるようになります。つながったことは、ほかの人にも公開され、記録に残ります。"
    # 指示書109 §5 で直した文（受信箱の「見送ると」）
    assert s["decline_text"] == ("{v}に伝わり、ここでのやり取りは消えます。どちらかがプロフィールを作り直すと、また申請できるようになります。"
                                 "続けて断りたいときは、次の確認で「今後は受けない」を選べます。")
    assert s["ask_note"] == "二人だけが読めます。送っても、承認したことにはなりません。"
    assert s["decide_head"] == "どうするかは、あなたが決めてください" and s["check"] == "AI の読み比べと、分からない所を読みました"
    assert s["decline_confirm"] in t and s["decline_note"] in t                                       # 見送りの確認と補足は今の文のまま


# ── 731：render_t101 ──────────────────────────────────────────────────────────────────
def test_t731_render_t101(tmp_path, monkeypatch, capsys):
    import explanation as X
    RA, _RD = _reapply_setup(tmp_path, monkeypatch)
    assert RA.main([]) == 0
    import render_t101 as R
    monkeypatch.setattr(R, "LOCAL", str(tmp_path))
    src = tmp_path / "t100"
    before = {os.path.join(dp, f): hashlib.sha256(open(os.path.join(dp, f), "rb").read()).hexdigest()
              for dp, _d, fs in os.walk(src) for f in fs}
    keep = (X.PARAGRAPH_PART, X.DISPLAY_D100, X.DISPLAY_D101)
    capsys.readouterr()
    assert R.main(["--check"]) == 0 and not (tmp_path / "t101").exists()                      # 確かめは何も書かない
    assert R.main([]) == 0
    out = capsys.readouterr().out
    assert (X.PARAGRAPH_PART, X.DISPLAY_D100, X.DISPLAY_D101) == keep                          # 本番の部品の切り替えを元に戻す
    after = {os.path.join(dp, f): hashlib.sha256(open(os.path.join(dp, f), "rb").read()).hexdigest()
             for dp, _d, fs in os.walk(src) for f in fs}
    assert before == after                                                                     # 前の記録は書き換えない
    assert not [n for n in NAMES if n in out] and "NG" not in out
    root = tmp_path / "t101"
    rec = json.load(open(root / "record.json", encoding="utf-8"))
    assert rec["display"] == "d101-v1" and rec["explain_version_key"] == KEY_V17 and rec["calls"] == 0 and rec["state"] == "done"
    pages = [os.path.join(dp, f) for dp, _d, fs in os.walk(root) for f in fs if f.endswith(".html")]
    assert len(pages) == 3 + 6 * 4                                                             # 組ごとに 4 枚
    for p in pages:
        h = open(p, encoding="utf-8").read()
        v = _visible(h)
        assert "⟦" not in h and "<!--ex:d101:" not in h, p
        assert not COUNT_RE.search(v), (p, COUNT_RE.search(v).group(0))
        assert not [w for w in NG_WORDS + X.FORBIDDEN_WORDS if w in v], p
    n_cond = 0
    for name in ORDER6:
        d = root / "screens" / name
        for f, kind in (("screen1_A_sees_B.html", 1), ("screen1_B_sees_A.html", 1), ("screen3_B_receives_from_A.html", 3),
                        ("screen3_A_receives_from_B.html", 3)):
            h = open(d / f, encoding="utf-8").read()
            assert "ex-d101" in h and h.count(NOTE) == 1
            if kind == 3:                                                                       # 書く欄とボタン（形だけ）
                assert "<textarea" in h and 'class="ib-approve" disabled' in h and 'class="ib-decline"' in h
                assert "ib-stack" in h and "補足する" not in h and "申請の前にこの内容を読んでいます" in h
            else:
                assert "申請の前にこの内容を読んでいます" not in h and X.D101_TEXT["below"] not in h
            for m in re.finditer(r'<div class="t101-cond">', h):                                 # 条件の行は枠の「間」の文の下
                n_cond += 1
                assert h.rfind('<p class="ex-fr-mid">', 0, m.start()) > h.rfind('<div class="ex-fr-top', 0, m.start())
                assert h.find('<div class="ex-fr-bot', m.start()) > m.start()
    assert n_cond > 0
    fc = open(root / "fictional_for_claude.html", encoding="utf-8").read()
    role = set()
    _walk(ROLE, role)
    assert not [n for n in NAMES if n in fc] and not [t for t in role if t in fc] and fc.count("<h1>") == 5
    kp = open(root / "kaoru_pa_screens.html", encoding="utf-8").read()
    assert kp.count('<div class="t98-shot">') == 4
    idx = open(root / "index.html", encoding="utf-8").read()
    assert 'href="kaoru_pa_screens.html"' in idx and 'href="fictional_for_claude.html"' in idx
    # カードが 11 回目の出力と違えば、何も書かずに止まる（前の出力も消さない）
    o = json.load(open(src / "synL" / "outputs.json", encoding="utf-8"))
    o["write"]["A_need"][0]["meaning"] = "架空の違う文です。"
    json.dump(o, open(src / "synL" / "outputs.json", "w", encoding="utf-8"), ensure_ascii=False)
    stamp = os.path.getmtime(root / "record.json")
    capsys.readouterr()
    assert R.main([]) == 1
    assert "NG" in capsys.readouterr().out and os.path.getmtime(root / "record.json") == stamp
    import shutil
    shutil.rmtree(src)
    with pytest.raises(SystemExit):
        R.main([])


# ── 732 ─────────────────────────────────────────────────────────────────────────
def test_t732_readme_config_and_production_untouched():
    for d in ("src", "scripts/explain_pipeline", "templates"):                           # 本番の流れは 12 回目の一式を呼ばない
        for dp, _ds, fs in os.walk(os.path.join(ROOT, d)):
            for f in fs:
                if f.endswith((".py", ".html")):
                    t = open(os.path.join(dp, f), encoding="utf-8").read()
                    assert "render_t101" not in t and "t88_nemotron_pc" not in t, f
    assert "render_t101" not in open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    text = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = text.split("## 12 回目（指示書101）")[1].split("\n---\n")[0]
    blocks = [b.strip() for b in re.findall(r"```powershell\n(.*?)```", sec, re.S)]
    assert all(len(b.splitlines()) == 1 for b in blocks)                                   # 1 つの枠に 1 行
    assert blocks == ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline",
                      "cd scripts\\experiments\\t88_nemotron_pc", "py render_t101.py --check", "py render_t101.py",
                      "Start-Process $HOME\\pox-t88\\local\\t101\\kaoru_pa_screens.html", "Start-Process $HOME\\pox-t88\\local\\t101\\index.html"]
    assert "start_server" not in sec.split("1. リポジトリ")[1]                              # サーバーは要らない
    for w in ("r4 のファイルは使いません", "KAORU×PA の画面は渡しません", "fictional_for_claude.html", "kaoru_pa_screens.html",
              "何度描き直してもかまいません", "見本と同じように読めるか", "py reapply_t100.py"):
        assert w in sec, w
    from t88_common import load_config
    cfg = load_config({})
    assert cfg["t101"] == {"version": "explain-v17", "out": "t101", "t100": "t100"}
    assert cfg["t100"] == {"version": "explain-v16", "out": "t100", "t99": "t99"}           # 11 回目の設定は前のまま
    src = open(os.path.join(EXP, "render_t101.py"), encoding="utf-8").read()
    assert "r4_test.json" not in src and "urlopen" not in src and "start_server" not in src and "Endpoint" not in src
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    assert not [f for f in tracked if f.startswith("local/")]
