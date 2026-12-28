"""指示書97【実験】規則 q95-v3（M5「好き」などとだけ書いた文・M6 広すぎる文・判定表の直しは渡す言葉があるときだけ）・版 explain-v14・
8 回目の道（7 回目の答えの当て直し score_t97.py --reread → 本試験 run_t97.py --set r4 → score_t97.py --set r4）の確かめ。テスト 683〜690。
r3 の練習用（架空の文）と、テストの中の短い架空の文・テストの中で作った架空の組・偽の llama-server だけを使う。モデルは動かさない。
本試験 r4 のファイルは受け取らない・求めない（テストの中で作った架空の 120 組を、決めた sha256 を差し替えて使う）。

683 §1 の境の例：M5（関心だけ・「好き」など 5 語・「関心」「興味」があれば当てない・AI のどれかが「はい」なら I3 を「はい」・どれも「はい」でなければ I3 は変えない）、
    M6（広すぎる語 10 個・A1・A2・B1・B2・I2 の「はい」だけを わからない に・A3・I1 はそのまま）、判定表の直し（渡す言葉 14 個があるときだけ 補う）、
    当てる順（M1〜M4 → M5 → M6。変えた答えの記録の決まりの並び）・組の記録の give
684 全組み合わせの確かめ（scripts/t97_table_check.py）：札が一つに決まる・M5・M6 は札を強くしない・当てる順で答えが変わらない・渡す言葉で変わるのは行いだけ
685 explain-v14：設定の違いは版の名前と規則の版だけ・送る文は explain-v13 と一字同じ・札が変わるのは決まりが当たる組だけ。v06〜v13・p81 の鍵と
    v10〜v13 の動きは main と同じ。既定は explain-v07 のまま。q95-v3 は質問 v0.3 だけ。本番の形の流れ（runner）でも動く
686 --reread：偽のサーバーで流した 7 回目の practice・r3old に当て直す。q95-v2 で記録の札が出る（違い 0）・当て直しの札は explain-v14 で流した札と同じ・
    7 回目の記録を書き換えない・画面と JSON に文を出さない・7 回目の記録が無ければ 決めない
687 関門と r4：当て直しの記録が無い・届かない・記録が変わった → r4 のファイルを開かずに止まる。届けば流せる（--check は何も聞かない・1 回だけ）・
    画面・採点の JSON に id を出さない・送る設定は 7 回目と同じ・記録に規則 q95-v3
688 線（流す前に固定・境の値）・見込み・次にすること・分母が違えば止まる・r4 の線は指示書96 のまま
689 r4 でサーバーが落ちたら止まり、--resume で続けた結果は、止めずに流した結果と同じ。2 回続けて止まったときの画面に id を出さない
690 README の 8 回目（1 つの枠に 1 行・貼る順・r4 を写す命令）・config.toml [t97]・7 回目の画面の言い方は前のまま・試験用のファイルはリポジトリに無い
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
from test_t95 import EXTRA, KEYS_MAIN, V02_SHA, V03_SHA, _h  # noqa: E402
from test_t96 import GOLDEN as GOLDEN96, KEY_V12, KEY_V13, _jsonl, _no_ids, _put, _r3old, _spy, _strip, _texts, fictional_r4  # noqa: E402

KEY_V14 = "explain-v14:8eeb8c94773f40bba1c608fbec6855755fc0bf37e81b79a11961500269b60568"
# main（6371ad7）で取った値（時刻の欄を除いた指紋・規則の版は版の設定から渡す）。explain-v13 の動きが変わらないこと
GOLDEN = {**GOLDEN96, "r3:explain-v13": "c5abfc1af92bd67a", "pair:explain-v13:out": "3356a55a5bc18bc2", "pair:explain-v13:rec": "3784787ba4cf7a9b"}
Y, N, U = QS.YES, QS.NO, QS.UNK


# ── 683 ─────────────────────────────────────────────────────────────────────────
def _r(kind, raw, offer, need="地域の催しを手伝ってほしい", oi=False):
    adj, ch = QS.machine_rules97(kind, raw, need, offer, oi)
    return adj, ch, QS.decide97(kind, adj, QS.has_give(offer))[0]


def test_t683_rules_boundaries():
    I = lambda a, b, c: {"I1": a, "I2": b, "I3": c}  # noqa: E731,E741
    # M5：関心で「好き」などがあり「関心」「興味」が無い → I1・I2 は いいえ、AI のどれかが はい なら I3 を はい（札は わからない）
    for w in ("好き", "趣味", "得意", "詳し", "くわし"):
        adj, ch, lab = _r("関心", I(Y, Y, N), f"写真を撮るのが{w}です")
        assert adj == I(N, N, Y) and lab == "unclear" and "M5" in ch["I2"]["rules"] and ch["I3"] == {"ai": N, "to": Y, "rules": ["M5"]}
    assert _r("関心", I(N, N, Y), "写真が好きです")[2] == "unclear"                       # I3 だけ はい → そのまま
    assert _r("関心", I(N, Y, U), "写真が好きです")[0] == I(N, N, Y)                      # I2 だけ はい → I3 を はい
    adj, ch, lab = _r("関心", I(U, U, U), "写真が好きです")                               # どれも はい でない → I3 は変えない
    assert adj == I(N, N, U) and lab == "unclear" and "I3" not in ch
    adj, ch, lab = _r("関心", I(N, U, N), "写真が好きです")
    assert adj == I(N, N, N) and lab == "irrelevant"
    for t in ("写真が好きで、関心もあります", "写真が好きで、興味があります"):              # 「関心」「興味」があれば M5 は当てない
        adj, ch, lab = _r("関心", I(Y, Y, N), t)
        assert adj == I(Y, Y, N) and lab == "same_interest" and not ch
    adj, ch, lab = _r("行い", {"A1": Y, "A2": N, "A3": N}, "写真が好きです")                 # 求めが関心でなければ当てない
    assert lab == "same_kind" and not ch
    # M6：広すぎる語 → A1・A2・B1・B2・I2 の はい を わからない（A3・I1・いいえ・わからない はそのまま）
    for w in ("関わ", "かかわ", "携わ", "たずさわ", "あれこれ", "いろいろ", "色々", "ひととおり", "一通り", "何かと"):
        adj, ch, lab = _r("行い", {"A1": Y, "A2": Y, "A3": N}, f"町の行事に{w}ってきました")
        assert adj == {"A1": U, "A2": U, "A3": N} and lab == "unclear" and ch["A1"] == {"ai": Y, "to": U, "rules": ["M6"]}
    assert _r("行い", {"A1": Y, "A2": N, "A3": Y}, "町の行事に関わってきました")[0] == {"A1": U, "A2": N, "A3": Y}
    assert _r("物など", {"B1": Y, "B2": Y}, "道具をいろいろ持っています")[0] == {"B1": U, "B2": U}
    adj, ch, lab = _r("関心", I(Y, Y, N), "町の行事に関わってきました", oi=True)
    assert adj == I(Y, U, N) and lab == "same_interest" and set(ch) == {"I2"}             # I1 はそのまま
    adj, ch, lab = _r("両方", {"A1": Y, "A2": U, "A3": Y, "B1": Y, "B2": N}, "道具をあれこれ持っています")
    assert adj == {"A1": U, "A2": U, "A3": Y, "B1": U, "B2": N} and lab == "relational"
    # 判定表の直し：行いで A3 が はい のとき 補う にするのは、渡す言葉があるときだけ
    for w in ("貸", "使って", "使え", "使わせ", "開けら", "開放", "渡せ", "渡し", "出せ", "譲", "分けて", "分けら", "許可", "許し"):
        assert QS.has_give(f"倉庫を{w}ます") and _r("行い", {"A1": Y, "A2": N, "A3": Y}, f"倉庫を{w}ます")[2] == "relational"
    assert _r("行い", {"A1": Y, "A2": N, "A3": Y}, "倉庫の片付けができます")[2] == "same_kind"
    assert _r("行い", {"A1": N, "A2": Y, "A3": Y}, "倉庫の片付けができます")[2] == "partial"
    assert _r("行い", {"A1": N, "A2": U, "A3": Y}, "倉庫の片付けができます")[2] == "relational"   # A1・A2 が はい でなければ 今までどおり
    assert _r("両方", {"A1": Y, "A2": N, "A3": Y, "B1": N, "B2": N}, "倉庫を貸せます")[2] == "partial"   # 両方は変えない
    assert not QS.has_give("倉庫の片付けができます")
    # 当てる順：M1〜M4 → M5 → M6。M6 は M5 が いいえ にした答えに当たらない・M4 が いいえ にした答えにも当たらない
    adj, ch, _ = _r("関心", I(Y, Y, N), "釣りが好きで、いろいろ関わってきました")
    assert ch == {"I1": {"ai": Y, "to": N, "rules": ["M1", "M2", "M5"]}, "I2": {"ai": Y, "to": N, "rules": ["M5"]},
                  "I3": {"ai": N, "to": Y, "rules": ["M5"]}}
    adj, ch, _ = _r("行い", {"A1": Y, "A2": Y, "A3": Y}, "町の行事に関わり、人を紹介できます")
    assert ch == {"A1": {"ai": Y, "to": N, "rules": ["M4"]}, "A2": {"ai": Y, "to": N, "rules": ["M4"]}}
    adj, ch, lab = _r("関心", I(N, N, Y), "町の行事に参加してきました")                      # M3 は q95-v2 と同じ（「好き」などが無い → I3 は いいえ）
    assert ch == {"I3": {"ai": Y, "to": N, "rules": ["M3"]}} and lab == "irrelevant"
    assert QS.machine_rules("関心", I(Y, Y, N), "x", "写真が好きです", False) == (I(N, Y, N), {"I1": {"ai": Y, "to": N, "rules": ["M1", "M2"]}})
    # 組の記録：q95-v3 は give を足す・決まりを入れない札は q91-v2 の判定表
    pr = _ask_one("関心", I(Y, Y, N), "写真を撮るのが好きです")
    assert pr["label_model"] == "unclear" and pr["label_model_norules"] == "same_interest" and pr["give"] is False and pr["answers"]["I1"] == Y
    assert pr["label"] == "unclear" and set(pr["ruled"]) == {"I1", "I2", "I3"} and not pr["table_fix_model"]
    pr = _ask_one("行い", {"A1": Y, "A2": N, "A3": Y}, "倉庫を貸せます")
    assert pr["label_model"] == "relational" and pr["give"] is True and pr["table_fix_model"] and pr["label_model_norules"] == "same_kind"
    pr = _ask_one("行い", {"A1": Y, "A2": N, "A3": Y}, "倉庫の片付けができます")
    assert pr["label_model"] == "same_kind" and pr["give"] is False and not pr["table_fix_model"]
    pr13 = _ask_one("行い", {"A1": Y, "A2": N, "A3": Y}, "倉庫の片付けができます", rules="q95-v2")
    assert pr13["label_model"] == "relational" and "give" not in pr13 and pr13["table_fix_model"]


def _ask_one(kind, ans, offer, need="地域の催しを手伝ってほしい", rules="q95-v3"):
    """組の質問を 1 回（AI の答えを決めて返す偽の send）。語句は見る部分を写す。"""
    nu, ou = R3.whole(need), R3.whole(offer)

    def send(call, prompt, name):
        d = {"need_quote": need}
        for q, a in ans.items():
            d[q], d[f"{q}_quote"] = a, (offer if a == Y else "")
        return {"text": json.dumps(d, ensure_ascii=False), "finish_reason": "stop"}, {}
    nd = {"fail": None, "kind_raw": kind, "kind": kind, "answers": {"N3": N}}
    pr, _q = QS.ask_pair(send, "P.pair", nd, nu, ou, sha=V03_SHA, offer_interest=False, rules=rules)
    return pr


# ── 684 ─────────────────────────────────────────────────────────────────────────
def test_t684_table_check(capsys):
    import t97_table_check as TC
    assert TC.main() == 0
    out = capsys.readouterr().out
    assert "すべて合う（M5・M6 は札を強くしない）" in out
    res = TC.check(QS)
    assert {k: r["n"] for k, r in res.items()} == {"行い": 3456, "物など": 1152, "関心": 3456, "両方": 31104}
    for kind, r in res.items():
        assert r["diff"] == r["not_one"] == r["c_dependent"] == r["order_diff"] == 0 and not r["stronger"]
    assert res["行い"]["give_changes"] == {"渡す言葉 あり 補う・なし 一部": 96, "渡す言葉 あり 補う・なし 同じ": 144}
    assert not res["物など"]["give_changes"] and not res["関心"]["give_changes"] and not res["両方"]["give_changes"]
    assert set(res["関心"]["none_moves"]) <= {f"{x}：{a}→{b}" for x in ("M5", "M5・M6") for a, b in (("わからない", "関係なし"), ("関係なし", "わからない"))}


# ── 685 ─────────────────────────────────────────────────────────────────────────
def _pair_run(cfg):
    return RN.run_pair(SY.all_pairs()["synL"], FK.FakeQ(), cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                       select_sha=cfg["prompts"]["select_sha256"], strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg),
                       questions=RT.questions(cfg), question_max_tokens=RT.question_max_tokens(cfg),
                       question_effort=RT.question_reasoning_effort(cfg))


def _q(cfg, pairs=None):
    return R3.run(pairs or R3.load(), FK.FakeQ(), 1000, origin=0.0, sha=cfg["prompts"]["label_sha256"], rules=RT.questions(cfg))


def test_t685_v14_is_v13_plus_rules():
    import explanation as X
    for v, k in {**KEYS_MAIN, "explain-v12": KEY_V12, "explain-v13": KEY_V13, "explain-v14": KEY_V14}.items():
        assert RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k
    assert RT.load(env={})["version"]["id"] == "explain-v07"
    for v in ("explain-v10", "explain-v11", "explain-v12", "explain-v13"):                # main と同じ動き
        cfg = RT.load(env={}, version=v)
        assert _h(_q(cfg)) == GOLDEN[f"r3:{v}"]
        o, rec = _pair_run(cfg)
        assert (_h(o), _h(rec)) == (GOLDEN[f"pair:{v}:out"], GOLDEN[f"pair:{v}:rec"])
    cfg = RT.load(env={}, version="explain-v14")
    assert RT.questions(cfg) == QS.RULES_V97 == "q95-v3" and cfg["prompts"]["label_sha256"] == V03_SHA and RT.question_max_tokens(cfg) == 4000
    v13 = [x for x in open(os.path.join(ROOT, "config", "explain_v13.toml"), encoding="utf-8").read().splitlines() if not x.startswith("#")]
    v14 = [x for x in open(os.path.join(ROOT, "config", "explain_v14.toml"), encoding="utf-8").read().splitlines() if not x.startswith("#")]
    diff = [(a, b) for a, b in zip(v13, v14) if a != b]
    assert len(v13) == len(v14) and len(diff) == 2
    assert ('id = "explain-v13"', 'id = "explain-v14"') in diff and any("q95-v2" in a and "q95-v3" in b for a, b in diff)
    q = RT.version_record(cfg, "local_http")["questions"]
    assert q["rules"] == "q95-v3" and "schemas_r_sha256" not in q and set(q["schemas"]) == set(QS.SCHEMAS)
    assert QS.rules_of(V03_SHA, "q95-v3") == "q95-v3" and QS.rules_of(V03_SHA) == "q95-v1"
    for sha in (V02_SHA, QS.SHA256):
        with pytest.raises(ValueError):
            QS.rules_of(sha, "q95-v3")
        c = copy.deepcopy(cfg)
        c["prompts"]["label_sha256"] = sha
        with pytest.raises(ValueError):
            RT.questions(c)
    # r3 の流れ：送る文は explain-v13 と一字同じ・AI の答えも同じ・札が変わるのは決まりが当たる組だけ
    a, b = _q(RT.load(env={}, version="explain-v13")), _q(cfg)
    assert [(x["call"], x["prompt"], x["schema"]) for x in a["calls"]] == [(x["call"], x["prompt"], x["schema"]) for x in b["calls"]]
    A, G = {p["id"]: p for p in a["pairs"]}, {p["id"]: p for p in R3.load()}
    moved = set()
    for p in b["pairs"]:
        x = A[p["id"]]
        assert p["answers"] == x["answers"] and p["label_model_norules"] == x["label_model_norules"] and not {"r", "label_model_pre_r"} & set(p)
        if p["label_model"] != x["label_model"]:
            moved.add(p["id"])
            o = QS.norm(G[p["id"]]["offer"])
            hit = {r for v in p["ruled"].values() for r in v["rules"]} & {"M5", "M6"}
            assert hit or (not p["give"] and x["table_fix_model"])                      # M5・M6 か、渡す言葉が無くて 補う にしなくなった
            assert any(w in o for w in QS.LIKE_WORDS + QS.BROAD_WORDS) or not QS.has_give(o)
    assert moved == {"T002", "T008", "T029", "T034"}
    asked = [p for p in b["pairs"] if p["asked"] and not p["fail"]]
    assert asked and all(p["give"] == QS.has_give(G[p["id"]]["offer"]) for p in asked) and any(p["give"] for p in asked)
    # 本番の形の流れ（runner）：q95-v3 で動き、R を聞かず、q96 の数（決まり）に M5・M6 が数えられる
    o, rec = _pair_run(cfg)
    qc = rec["counts"]["questions"]
    assert qc["rules"] == "q95-v3" and "r" not in qc["calls"] and "q96" in qc and "q95" not in qc
    assert all("give" in p for d in rec["questions"].values() for p in d["pairs"] if p["asked"])


# ── 686 ─────────────────────────────────────────────────────────────────────────
def _mods97(tmp_path, monkeypatch):
    import run_t97
    import score_t97
    for mod in (run_t97, score_t97):
        monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
    n = {"mem": 0}

    def mem(*a, **k):
        n["mem"] += 1
        return {"mem_usage": f"{n['mem']}.0GiB / 7.7GiB", "mem_used_mib": 1024.0 * n["mem"], "block_io": "0B / 1GB"}
    monkeypatch.setattr(run_t97, "gpu_sample", lambda *a, **k: dict(GPU))
    monkeypatch.setattr(run_t97, "mem_sample", mem)
    monkeypatch.setattr(run_t97, "container_args", lambda *a, **k: ["-m", "/models/x", *EXTRA])
    return run_t97, score_t97


def _t96_both(tmp_path, monkeypatch):
    """偽のサーバーで 6 回目 → 7 回目の practice・r3old（架空の 100 組）を流す。返り値: (run_t96, run_t97, score_t97, サーバー, 口, 100 組)。"""
    run_t96, _s96, srv, url, pairs = _r3old(tmp_path, monkeypatch)
    assert run_t96.main(["--set", "r3old", "--url", url]) == 0
    run_t97, score_t97 = _mods97(tmp_path, monkeypatch)
    return run_t96, run_t97, score_t97, srv, url, pairs


def _sha_tree(folder):
    return {n: hashlib.sha256(open(os.path.join(folder, n), "rb").read()).hexdigest() for n in sorted(os.listdir(folder))}


def test_t686_reread(tmp_path, monkeypatch, capsys):
    run_t96, run_t97, S97, srv, url, pairs = _t96_both(tmp_path, monkeypatch)
    srv.shutdown()
    before = {n: _sha_tree(tmp_path / "t96" / n) for n in ("practice", "r3old")}
    capsys.readouterr()
    assert S97.main(["--reread"]) == 0
    shown = capsys.readouterr().out
    assert {n: _sha_tree(tmp_path / "t96" / n) for n in ("practice", "r3old")} == before     # 7 回目の記録は書き換えない
    r = json.load(open(tmp_path / "t97" / "reread.json", encoding="utf-8"))
    assert r["rules"] == "q95-v3" and set(r["sets"]) == {"practice", "r3old"}
    v14 = RT.load(env={}, version="explain-v14")
    for name, rows in (("practice", R3.load()), ("r3old", pairs)):
        x = r["sets"][name]
        assert x["table_diff"] == 0 and x["state"] == "done" and x["scored"] == {"practice": 47, "r3old": 89}[name]
        assert (x["after"]["overclaim_of"], x["after"]["find_of"]) == {"practice": (17, 30), "r3old": (28, 61)}[name]
        # 当て直しの札は、同じ答えで explain-v14 を流した札と同じ（偽のサーバーと偽の推論先は同じ答え）
        run = {p["id"]: p["label_model"] for p in _q(v14, rows)["pairs"]}
        recs, _n, _c, _rec = run_t96.SC.load_run(str(tmp_path / "t96" / name))
        G = {g["id"]: g for g in rows}
        assert {p["id"]: S97.relabel(p, G[p["id"]])[1] for p in recs} == run
        ex = set(run_t96.excluded(name, rows))
        moved = {p["id"] for p in recs if p["id"] not in ex and run[p["id"]] != p["label_model"]}
        assert {c["id"] for c in x["changed"]} == moved
        assert x["result"] in ("届いた", "届かなかった") and x["sources"]["results_sha256"] == before[name]["results.json"]
    assert {c["id"] for c in r["sets"]["practice"]["changed"]} == {"T002", "T008", "T029", "T034"}
    assert {tuple(c["by"]) for c in r["sets"]["practice"]["changed"]} <= {("M5",), ("M6",), ("§3（渡す言葉なし）",)}
    body = json.dumps(r, ensure_ascii=False)
    for t in _texts() + [t for p in pairs for t in (p["need"], p["offer"]) if len(t) >= 8]:
        assert t not in body and t not in shown
    assert "| 言い過ぎ |" in shown and "結果：" in shown and "指示書の見込み" in shown
    # 7 回目の記録が無ければ 決めない（r4 へ進めない）
    os.rename(tmp_path / "t96" / "r3old", tmp_path / "t96" / "r3old_x")
    assert S97.reread()["result"] == "決めない"
    os.rename(tmp_path / "t96" / "r3old_x", tmp_path / "t96" / "r3old")
    rec = tmp_path / "t96" / "practice" / "record.json"
    d = json.load(open(rec, encoding="utf-8"))
    json.dump({**d, "rules": "q95-v1"}, open(rec, "w", encoding="utf-8"))                     # 7 回目の規則でない記録は当て直さない
    with pytest.raises(ValueError):
        S97.reread()
    capsys.readouterr()
    assert S97.main(["--reread"]) == 1 and "止めました" in capsys.readouterr().out


# ── 687 ─────────────────────────────────────────────────────────────────────────
def _loose(monkeypatch, S97):
    """関門を通る道（テストの中だけ）：偽の答えの数で両方の道を通すため、線の値だけを緩める。"""
    monkeypatch.setitem(S97.LINES, "practice", {"overclaim_max": 17, "find_min": 0})
    monkeypatch.setitem(S97.LINES, "r3old", {"overclaim_max": 28, "find_min": 0})


def test_t687_gate_and_r4(tmp_path, monkeypatch, capsys):
    run_t96, run_t97, S97, srv, url, _pairs = _t96_both(tmp_path, monkeypatch)
    rows = fictional_r4()
    path = tmp_path / "t96" / "r4_test.json"
    monkeypatch.setitem(run_t96.SETS["r4"], "sha256", _put(str(path), rows))
    try:
        opened = _spy(monkeypatch)
        n0 = len(srv.bodies)
        capsys.readouterr()
        for extra in (["--check"], []):                                              # 当て直しの記録が無い → 止まる
            with pytest.raises(SystemExit):
                run_t97.main(["--set", "r4", "--url", url, *extra])
        assert "当て直しの記録 local/t97/reread.json がありません" in capsys.readouterr().out
        monkeypatch.setitem(S97.LINES, "practice", {"overclaim_max": -1, "find_min": 999})   # 届かない道
        assert S97.main(["--reread"]) == 0
        assert json.load(open(tmp_path / "t97" / "reread.json", encoding="utf-8"))["result"] == "届かなかった"
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t97.main(["--set", "r4", "--url", url])
        assert "線に届いていません" in capsys.readouterr().out
        _loose(monkeypatch, S97)
        assert run_t97.gate()[0] is False                                            # 記録は届かなかったまま → 止まる
        assert S97.main(["--reread"]) == 0
        assert run_t97.gate() == (True, "practice・r3old の当て直しが線に届いた（記録と当て直しが同じ）")
        res = tmp_path / "t96" / "practice" / "results.json"
        raw = open(res, "rb").read()
        open(res, "wb").write(raw + b"\n")                                            # 7 回目の記録が変わった → 止まる
        assert not run_t97.gate()[0] and "合いません" in run_t97.gate()[1]
        open(res, "wb").write(raw)
        assert len(srv.bodies) == n0 and str(path) not in opened and not (tmp_path / "t97" / "r4").exists()   # 何も聞かず、ファイルも開かない
        for bad in (["--set", "r3old"], ["--set", "practice"], []):                  # 8 回目に流す組は r4 だけ
            with pytest.raises(SystemExit):
                run_t97.main([*bad, "--url", url])
        assert len(srv.bodies) == n0
        capsys.readouterr()
        assert run_t97.main(["--set", "r4", "--url", url, "--check"]) == 0 and len(srv.bodies) == n0   # AI には何も聞かない
        assert run_t97.main(["--set", "r4", "--url", url]) == 0
        with pytest.raises(SystemExit):                                              # 1 回だけ
            run_t97.main(["--set", "r4", "--url", url])
        assert S97.main(["--set", "r4"]) == 0
        shown = capsys.readouterr().out
    finally:
        srv.shutdown()
    out = tmp_path / "t97" / "r4"
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    r96 = json.load(open(tmp_path / "t96" / "r3old" / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["version"] == "t97" and rec["set"] == "r4" and rec["version_key"].startswith("t97:")
    assert rec["questions_version"] == "explain-v14" and rec["rules"] == "q95-v3" and rec["questions_prompt_sha256"] == V03_SHA
    assert rec["same_as_t96"] and all(rec["same_as_t96"].values()) and rec["t96_version_key"] == r96["version_key"]
    assert rec["decoding"] == r96["decoding"] and rec["versions"]["generation"] == r96["versions"]["generation"]
    assert rec["versions"]["server_extra"] == EXTRA and rec["excluded"] == 18 and rec["pairs"] == 120 and rec["needs"] == 24
    assert open(out / "questions_config.toml", "rb").read() == open(os.path.join(ROOT, "config", "explain_v14.toml"), "rb").read()
    calls = _jsonl(out / "calls.jsonl")
    bodies = srv.bodies[n0:]
    assert len(bodies) == len(calls) == rec["calls"]
    for b, c in zip(bodies, calls):                                                  # 7 回目と同じ生成の設定
        assert b["chat_template_kwargs"] == {"enable_thinking": False} and b["cache_prompt"] is False
        assert (b["temperature"], b["top_k"], b["seed"], b["max_tokens"]) == (0.0, 1, 0, 1000) and c["schema"] in QS.SCHEMAS
    pr = _jsonl(out / "pairs.jsonl")
    assert len(pr) == 120 and all("give" in p for p in pr if p["asked"] and not p["fail"])
    sc = json.load(open(tmp_path / "t97" / "score_r4.json", encoding="utf-8"))
    body = json.dumps(sc, ensure_ascii=False)
    assert _no_ids(shown) and _no_ids(body)                                           # id を出さない（画面・採点の JSON）
    for t in _texts():
        assert t not in body and t not in shown
    assert sc["brief"]["scored"] == 102 and (sc["brief"]["overclaim_of"], sc["brief"]["find_of"]) == (42, 60) and sc["rules_version"] == "q95-v3"
    assert "overclaim_ids" not in sc["rules"] and "changed_pairs" not in sc["machine"] and sc["compare"] is None
    assert sc["result"] in ("届いた", "届かなかった") and sc["next"] == S97.NEXT_R4[sc["result"]]
    assert "線（指示書97 §3（指示書96 §3 のまま））" in shown and "id も出していません" in shown


# ── 688 ─────────────────────────────────────────────────────────────────────────
def _b(name, over, find, done=True, scored=None, of=None):
    import run_t96
    S = run_t96.SETS[name]
    o = of or (S["of"]["overclaim"], S["of"]["find"])
    return {"done": done, "scored": scored or S["scored"], "overclaim": over, "overclaim_of": o[0], "find": find, "find_of": o[1]}


def test_t688_lines_fixed_before_running():
    import score_t96 as S96
    import score_t97 as S
    assert S.LINES == {"practice": {"overclaim_max": 1, "find_min": 15}, "r3old": {"overclaim_max": 2, "find_min": 31},
                       "r4": {"overclaim_max": 4, "find_min": 30}}
    assert S.LINES["r4"] == S96.LINES["r4"] and S.RULES == "q95-v3"
    assert S.EXPECT == {"practice": {"overclaim": 0, "find": 25, "exact": 39}, "r3old": {"overclaim": 0, "find": 48, "exact": 68}}
    for name, ok, ng in (("practice", (1, 15), [(2, 15), (1, 14)]), ("r3old", (2, 31), [(3, 31), (2, 30)]), ("r4", (4, 30), [(5, 60), (0, 29)])):
        assert S.verdict(name, _b(name, *ok))[0] == "届いた"
        for x in ng:
            assert S.verdict(name, _b(name, *x))[0] == "届かなかった"
        assert S.verdict(name, _b(name, 0, 60, done=False)) == ("決めない", {})
    for name, kw in (("practice", {"scored": 46}), ("r3old", {"of": (27, 62)}), ("r4", {"scored": 101})):
        with pytest.raises(ValueError):
            S.verdict(name, _b(name, 0, 0, **kw))
    assert S.NEXT["届いた"].startswith("py run_t97.py --set r4 --check") and S.NEXT["届かなかった"].startswith("r4 は流さずに止まる")
    assert "KAORU×PA" in S.NEXT_R4["届いた"] and "追加学習" in S.NEXT_R4["届かなかった"] and "見ない" in S.NEXT_R4["届かなかった"]
    import run_t96
    assert run_t96.SETS["r4"]["sha256"] == "455206044818d30a924f90a1f3798aa1119b1814aad3e3e3509947d7317f1d84"
    assert run_t96.SETS["r4"]["file"] == ("t96", "r4_test.json")


# ── 689 ─────────────────────────────────────────────────────────────────────────
def _r4_ready(tmp_path, monkeypatch):
    run_t96, run_t97, S97, srv, url, _pairs = _t96_both(tmp_path, monkeypatch)
    srv.shutdown()
    monkeypatch.setitem(run_t96.SETS["r4"], "sha256", _put(str(tmp_path / "t96" / "r4_test.json"), fictional_r4()))
    _loose(monkeypatch, S97)
    assert S97.main(["--reread"]) == 0
    return run_t97


def test_t689_server_down_and_resume(tmp_path, monkeypatch, capsys):
    run_t97 = _r4_ready(tmp_path / "a", monkeypatch)
    srv = _serve()
    try:
        assert run_t97.main(["--set", "r4", "--url", f"http://127.0.0.1:{srv.server_port}"]) == 0
    finally:
        srv.shutdown()
    a = tmp_path / "a" / "t97" / "r4"
    want = json.load(open(a / "results.json", encoding="utf-8"))
    order = [c["call"] for c in _jsonl(a / "calls.jsonl")]
    pi = next(i for i, c in enumerate(order) if c.endswith(".pair") and i > 3)
    run_t97 = _r4_ready(tmp_path / "b", monkeypatch)
    srv = _serve_drop({pi, pi + 1})                                                   # 組で断つ → 続き → 同じ組でまた断つ
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t97.main(["--set", "r4", "--url", url])
        shown = capsys.readouterr().out
        out = tmp_path / "b" / "t97" / "r4"
        rec = json.load(open(out / "record.json", encoding="utf-8"))
        assert rec["state"] == "error" and rec["error"] == "server" and not (out / "results.json").exists()
        assert "start_server.py --t95 で起動し直し、--resume で続けてください" in shown and _no_ids(shown)
        with pytest.raises(SystemExit):
            run_t97.main(["--set", "r4", "--url", url, "--resume"])
        shown = capsys.readouterr().out
        assert "同じ求め・組が、続きから流しても 2 回続けて返事をしませんでした" in shown and _no_ids(shown)
        assert run_t97.main(["--set", "r4", "--url", url, "--resume"]) == 0
        assert _no_ids(capsys.readouterr().out)
    finally:
        srv.shutdown()
    got = json.load(open(out / "results.json", encoding="utf-8"))
    assert _strip(got) == _strip(want)
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["resumes"] == 2 and rec["server_error_twice"] == order[pi]


# ── 690 ─────────────────────────────────────────────────────────────────────────
def test_t690_readme_config_and_no_test_files():
    text = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = text.split("## 8 回目（指示書97）")[1].split("\n---\n")[0]
    blocks = re.findall(r"```powershell\n(.*?)```", sec, re.S)
    assert all(len(b.strip().splitlines()) == 1 for b in blocks)                       # 1 つの枠に 1 行
    run = ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline", "cd scripts\\experiments\\t88_nemotron_pc",
           "py score_t97.py --reread", 'Copy-Item "$HOME\\Downloads\\r4_test.json" $HOME\\pox-t88\\local\\t96\\r4_test.json',
           "py start_server.py --t95", "py check_server.py --t95",
           "py run_t97.py --set r4 --check", "py run_t97.py --set r4", "py score_t97.py --set r4", "docker stop pox-t88"]
    resume = ["cd $HOME\\pox-t88\\scripts\\experiments\\t88_nemotron_pc", "py start_server.py --t95", "py check_server.py --t95",
              "py run_t97.py --set r4 --resume"]
    assert [b.strip() for b in blocks] == run + resume
    assert "クリックすると" in sec and "Enter を 1 回押す" in sec and "git stash" in sec and "2 回続けて止まったら" in sec
    assert "r4 を流さずに止まる" in sec and "id も出ません" in sec and "書き換えません" in sec
    assert "17 組のうち 1 組まで" in sec and "30 組のうち 15 組から" in sec and "28 組のうち 2 組まで" in sec and "61 組のうち 31 組から" in sec
    assert "42 組のうち 4 組まで" in sec and "60 組のうち 30 組から" in sec
    from t88_common import load_config
    cfg = load_config({})
    assert cfg["t97"] == {"questions_version": "explain-v14", "max_tokens": 1000, "out": "t97", "mem_every": 10}
    assert cfg["t96"]["questions_version"] == "explain-v13" and cfg["t95"]["server_extra"] == EXTRA   # 7 回目・起動の設定は前のまま
    # 7 回目の画面の言い方は前のまま（前の回の名前と線の題は、引数を渡したときだけ替わる）
    import run_t96
    import score_t96
    assert run_t96._diff(1, 2) == "違う（6 回目 2・今 1）" and run_t96._diff(1, 2, "7 回目") == "違う（7 回目 2・今 1）"
    assert score_t96.show.__defaults__[-1] == "指示書96 §3"
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    assert not [f for f in tracked if os.path.basename(f) in ("r4_test.json", "r3_test.json")]   # 試験用のファイルはリポジトリに無い
    src = open(os.path.join(EXP, "run_t97.py"), encoding="utf-8").read()
    assert "r4_test.json" in src and "455206044818" not in src.replace("4552…", "")   # r4 の sha256 は 7 回目の決めた値（run_t96.SETS）をそのまま使う
