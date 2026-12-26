"""指示書90 順3【B】【C】【D】— ラベル v0.4（候補を小分けにして読ませる）・explain-v09・PC の一式の 3 回目・採点。テスト 625〜630。
架空の文だけを使う（KAORU・PA の文は使わない）。モデルは動かさない（偽の推論先・偽のサーバー）。

625 ラベル v0.4 のプロンプト：sha256 固定・ラベルの定義の文は v0.3 と一字同じ・区分けの文字が無い・一覧は一つ（決まった並び）。
    ラベル v0.3 のプロンプト・候補・数は前と一字同じ（sha256 固定）
626 小分け：同じ左の部品ごと・1 回 10 組まで・すべての候補にちょうど 1 回・番号は小分けの中だけの Q01…・決まった種で混ぜる・
    その回の部品だけを並べる・区分けの文字を出さない
627 版 explain-v09：ラベル v0.4 ＋ 小分け 10・種 0 ＋ 選ぶ段 v0.4 ＋ 確かめ g89-v1。既定は explain-v07 のまま。v06・v07・v08・p81 の
    鍵は前と同じ。小分けとプロンプトが合わない設定は読まない。PC の一式：版・出力のフォルダ・架空の組 4 つ（固定）・答えの形（区分けなし）
628 答えの読み：区分けに合わないラベルは unclear に下げて数える・一覧に無い語も数える。JSON が崩れる・上限で止まる・候補が欠ける／重なる
    小分けがあれば、その向きを止め（残りを送らない）、答えを使わず、選ぶ段も送らない。本番の make_pair は作らない（failed）。
    ラベル v0.4 のカードも流れのカード（explanation.is_pipeline）として確かめる
629 採点（決定 3〜7）：候補のどれか一つに関係ありのラベル → 見つけた／言い過ぎ。線は言い過ぎ 1 割以下・見つける力 半分以上（境目）。
    正式の合否はモデルの答えのまま（決定 2026-12-27）、確かめの後は参考。答えの無い組があれば決められない。候補なしの組が根拠に出たら数える
630 PC の一式を偽のサーバーで通す（入力＋架空の組 4 つ → 小分け → 確かめ → 選ぶ段 → カード → 採点）。送る中身はラベル v0.4 の形。
    記録に小分けごとのトークン・時間、入力の合計、モデルの答えの分布、下げた数。記録・採点に部品の文が入らない
"""
import copy
import hashlib
import json
import os
import re
import sys
import threading
import time
from http.server import ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

import explanation as X  # noqa: E402
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from test_t80_explain_pipeline import fake_answer  # noqa: E402

V04_SHA = "a26a2aa02898c91112c21df14318b0a8cdcfb8dee78be95f37f171c7c9b5aff7"
V03_SHA = "02ec1ca8362431e8caafd0dd59c62e461e532e53ec5632f4d16beb268c7e9f6e"
V03_PROMPTS_SHA = "819f465bb83792d68b4cc59bb9f4ebe25ad4acac8c9d1e95b3e2c0402872d8dd"   # SY.pairs() の v0.3 のプロンプト・候補・数（変える前と同じ）
TABLE_SHA = "6d5f94354d95180b3a8e910239f32d2b1a2277f9e39d00b8992d334ce5a674c8"
DEF = re.compile(r"^- ([a-z_]+)(?:（[^）]*）)?：(.+)$", re.M)
QROW = re.compile(r"^(Q\d{2})：(\S+) × (\S+)$", re.M)


def _atoms(sid):
    sp = SY.all_pairs()[sid]
    F, META = FL.pair_fields(sp["a"], sp["b"])
    return AT.build_atoms(F, META)


class FakeEP:
    """同じプロンプトには同じ答え。answer(prompt, i) で答えを差し替えられる。"""

    def __init__(self, answer=None):
        self.prompts, self.answer = [], answer

    def complete(self, prompt, max_tokens):
        self.prompts.append(prompt)
        now = time.time()
        r = {"text": fake_answer(prompt)[1], "reasoning": None, "finish_reason": "stop", "usage": {"prompt_tokens": len(prompt) // 3,
             "completion_tokens": 40}, "timings": None, "t_send": now, "t_first": now, "t_first_content": now, "t_end": now}
        if self.answer:
            r.update(self.answer(prompt, len(self.prompts)) or {})
        return r


def _run(sid, ep, version="explain-v09"):
    cfg = RT.load(env={}, version=version)
    return RN.run_pair(SY.all_pairs()[sid], ep, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                       select_sha=cfg["prompts"]["select_sha256"], strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg),
                       label_batch=RT.label_batch(cfg))


def test_t625_label_v04_prompt():
    raw4 = open(PR.LABEL_FILE_V04, "rb").read()
    assert hashlib.sha256(raw4).hexdigest() == V04_SHA == PR.LABEL_SHA256_V04
    assert hashlib.sha256(open(PR.LABEL_FILE, "rb").read()).hexdigest() == V03_SHA == PR.LABEL_SHA256      # v0.3 は変えない
    v3, v4 = open(PR.LABEL_FILE, encoding="utf-8").read(), raw4.decode("utf-8")
    d3, d4 = {}, {}
    for m in DEF.finditer(v3):
        if m.group(1) in PR.LINKS_V04:
            d3.setdefault(m.group(1), set()).add(m.group(2))
    for m in DEF.finditer(v4):
        if m.group(1) in PR.LINKS_V04:
            d4[m.group(1)] = m.group(2)
    assert set(d3) == set(d4) == set(PR.LINKS_V04)
    assert all(d3[k] == {d4[k]} for k in d3)                                     # 定義の文は一字同じ
    order = [m.group(1) for m in DEF.finditer(v4) if m.group(1) in PR.LINKS_V04]
    assert tuple(order) == PR.LINKS_V04                                           # 一覧は一つ・この並び
    # v0.3 の区分けごとの一覧（機械が確かめに使う）
    for cell, links in PR.CELL_LINKS.items():
        assert re.search(rf"^## {cell}：", v3, re.M) and set(links) <= set(PR.LINKS_V04)
        block = v3.split(f"## {cell}：")[1].split("\n## ")[0].split("\n# ")[0]
        assert tuple(m.group(1) for m in DEF.finditer(block) if m.group(1) in PR.LINKS_V04) == links
    assert not re.search(r"cell|(?<![A-Za-z])[ABC](?![A-Za-z])", v4)                # 区分けの文字を見せない
    assert '"pair": "Q01"' in v4 and '"cell"' not in v4
    assert PR.placeholders(PR.LABEL_FILE_V04) == PR.placeholders(PR.LABEL_FILE)
    assert PR.label_file(V04_SHA) == PR.LABEL_FILE_V04 and PR.is_batched(V04_SHA) and not PR.is_batched(V03_SHA)
    with pytest.raises(ValueError):
        PR.label_file("0" * 64)
    h = hashlib.sha256()
    for sp in SY.pairs():
        F, META = FL.pair_fields(sp["a"], sp["b"])
        at = AT.build_atoms(F, META)
        for cells in (("A", "B", "C"), ("A",)):
            h.update(json.dumps(list(PR.label_prompts(at, cells, ("B",))), ensure_ascii=False, sort_keys=True).encode())
    assert h.hexdigest() == V03_PROMPTS_SHA


@pytest.mark.parametrize("sid", ["synL", "synM_kyomei", "synS10", "synS"])
def test_t626_label_batches(sid):
    atoms = _atoms(sid)
    A = {a["id"]: a for a in atoms}
    batches, cands, info = PR.label_batches(atoms, ("A", "B", "C"), (), 10, 0)
    _, cands3, info3 = PR.label_prompts(atoms, ("A", "B", "C"), ())
    assert cands == cands3 and info == info3                                      # 候補の番号は v0.3 と同じ
    seen = []
    for pid, bs in batches.items():
        for b in bs:
            assert 1 <= len(b["items"]) <= 10 and b["dir"] == pid
            assert [q for q, _c in b["items"]] == [f"Q{i + 1:02d}" for i in range(len(b["items"]))]
            assert {cands[c]["left"] for _q, c in b["items"]} == {b["left"]}       # 同じ左の部品
            assert all(cands[c]["dir"] == pid for _q, c in b["items"])
            p = b["prompt"]
            assert not re.search(r"（[ABC]）|\bcell\b|C\d{3}", p)                   # 区分けの文字・C 番号を出さない
            rows = QROW.findall(p)
            assert [r[0] for r in rows] == [q for q, _c in b["items"]]
            shown = set(re.findall(r"^([NO]\d{2})〔", p, re.M))
            used = {x for r in rows for x in r[1:]}
            assert shown == used                                                    # その回の部品だけ
            assert len(shown) == len(b["atoms"])
            for a in b["atoms"]:
                assert A[a]["text"] in p
            seen += [c for _q, c in b["items"]]
        n_left = len({cands[c]["left"] for c in cands if cands[c]["dir"] == pid})
        assert len(bs) >= n_left
    assert sorted(seen) == sorted(cands) and len(seen) == len(set(seen))             # ちょうど 1 回ずつ
    # 決まった種：同じ種なら同じ・違う種なら並びが変わる。区分けの並び（C 番号の順）のままではない
    again, _, _ = PR.label_batches(atoms, ("A", "B", "C"), (), 10, 0)
    assert again == batches
    if sid == "synL":
        other, _, _ = PR.label_batches(atoms, ("A", "B", "C"), (), 10, 1)
        order = lambda bb: [c for pid in bb for b in bb[pid] for _q, c in b["items"]]   # noqa: E731
        assert order(other) != order(batches) and order(batches) != sorted(order(batches))
        assert max(len(b["items"]) for bs in batches.values() for b in bs) == 10
        assert PR._split(11, 10) == [6, 5] and PR._split(10, 10) == [10] and PR._split(23, 10) == [8, 8, 7]


def test_t627_version_v09_and_pc_kit():
    import explain_service as XSV
    import t88_common
    keys = {v: RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) for v in RT.VERSIONS}
    assert keys["explain-v07"].startswith("explain-v07:331fa7d5") and keys["explain-v08"].startswith("explain-v08:89bdbfb9")
    assert keys["explain-v06"].startswith("explain-v06:38512d95") and keys["p81"].startswith("p81:e042b6f5")
    assert keys["explain-v09"].startswith("explain-v09:7256a09c")
    assert RT.DEFAULT_VERSION == "explain-v07" and RT.load(env={})["version"]["id"] == "explain-v07"
    assert XSV.startup_check is not None
    c9, c8 = RT.load(env={}, version="explain-v09"), RT.load(env={}, version="explain-v08")
    assert c9["prompts"]["label_sha256"] == V04_SHA and c9["prompts"]["select_sha256"] == c8["prompts"]["select_sha256"]
    assert RT.guards(c9) == RT.guards(c8) == "g89-v1" and RT.cells(c9) == RT.cells(c8) and RT.strip_label_words(c9)
    assert RT.label_batch(c9) == {"size": 10, "seed": 0} and RT.label_batch(c8) is None
    bad = copy.deepcopy(c8)
    bad["pipeline"]["label_batch_size"] = 10
    with pytest.raises(ValueError):
        RT.label_batch(bad)                                                        # v0.3 に小分けは使えない
    bad = copy.deepcopy(c9)
    bad["pipeline"].pop("label_batch_size")
    with pytest.raises(ValueError):
        RT.label_batch(bad)                                                        # v0.4 は小分けが要る
    # PC の一式
    cfg = t88_common.load_config({}, "explain-v09")
    assert "explain-v09" in t88_common.VERSIONS and cfg["outputs"]["explain-v09"] == "out_v09"
    assert cfg["pipeline"]["label_batch"] == {"size": 10, "seed": 0}
    fc = t88_common.fictional(cfg)
    assert fc["pairs"] == ["synS", "synL", "synM_kyomei", "synS10"] and fc["versions"] == ["explain-v09"]      # 固定（結果を見て替えない）
    assert fc["score_table_sha256"] == TABLE_SHA
    assert hashlib.sha256(open(os.path.join(ROOT, fc["score_table"]), "rb").read()).hexdigest() == TABLE_SHA
    assert hashlib.sha256(open(os.path.join(ROOT, fc["source"]), "rb").read()).hexdigest() == fc["source_sha256"]
    assert t88_common.fictional(t88_common.load_config({}, "explain-v08"))["pairs"] == ["synS", "synL"]           # 2 回目のまま
    assert t88_common.fictional(t88_common.load_config({}, "explain-v07")) == {}
    sc = t88_common.schemas(cfg)
    lab = sc["label"]["schema"]["properties"]["labels"]["items"]
    assert sc["label"]["file"].endswith("label_v0.4.schema.json") and "cell" not in lab["properties"]
    assert tuple(lab["properties"]["link"]["enum"]) == PR.LINKS_V04 and lab["required"] == ["pair", "link"]
    assert t88_common.schemas(t88_common.load_config({}, "explain-v08"))["label"]["file"].endswith("label_v0.3.schema.json")


def test_t628_batch_reading_and_failures():
    atoms = _atoms("synS10")
    batches, cands, _ = PR.label_batches(atoms, ("A", "B", "C"), (), 10, 0)
    b = next(x for x in batches["N_by_O"] if {cands[c]["cell"] for _q, c in x["items"]} >= {"A", "C"})
    qa = next(q for q, c in b["items"] if cands[c]["cell"] == "A")
    qc = next(q for q, c in b["items"] if cands[c]["cell"] == "C")
    labs = [{"pair": q, "link": "irrelevant"} for q, _c in b["items"]]
    labs[[q for q, _c in b["items"]].index(qa)]["link"] = "constrains"            # A に constrains → 下げる
    labs[[q for q, _c in b["items"]].index(qc)]["link"] = "bogus"                 # 一覧に無い語 → 下げる
    r = {"text": json.dumps({"labels": labs + [{"pair": "Q99", "link": "irrelevant"}]}), "finish_reason": "stop"}
    why, out, c = RN.read_batch(r, b, cands)
    assert why is None and c["demoted"] == 1 and c["invalid"] == 1 and c["unknown"] == 1 and len(out) == len(b["items"])
    got = {x["pair"]: x for x in out}
    assert all(x["pair"] in cands for x in out)                                    # C 番号に戻す
    ca, cc = dict(b["items"])[qa], dict(b["items"])[qc]
    assert got[ca]["link"] == "unclear" and got[ca]["link_model"] == "constrains"
    assert got[cc]["link"] == "unclear" and got[cc]["link_model"] == "bogus"
    assert c["model"]["constrains"] == 1 and c["model_by_cell"]["A"]["constrains"] == 1
    assert RN.read_batch({"text": "{崩れ", "finish_reason": "stop"}, b, cands)[0] == "json"
    assert RN.read_batch({"text": r["text"], "finish_reason": "length"}, b, cands)[0] == "length"
    assert RN.read_batch({"text": None}, b, cands)[0] == "error"
    assert RN.read_batch({"text": json.dumps({"labels": labs[1:]}), "finish_reason": "stop"}, b, cands)[0] == "missing"
    assert RN.read_batch({"text": json.dumps({"labels": labs + labs[:1]}), "finish_reason": "stop"}, b, cands)[0] == "duplicate"

    # 1 つの小分けが崩れたら、その向きを止める（残りを送らない・答えを使わない・選ぶ段も送らない）。もう一つの向きは使う
    def broken(prompt, i):
        return {"text": "{崩れた答え"} if "Q01：" in prompt and "N_need_met_by_O" in prompt and i == 2 else None

    ep = FakeEP(broken)
    out, rec = _run("synS10", ep)
    st = rec["counts"]["label_batches"]
    assert st["N_by_O"]["ok"] is False and st["N_by_O"]["fail"] == {"batch": "N_by_O.02", "reason": "json"}
    assert st["N_by_O"]["sent"] == 2 < st["N_by_O"]["batches"] and st["O_by_N"]["ok"] and st["O_by_N"]["sent"] == st["O_by_N"]["batches"]
    assert out["label"]["N_by_O"]["text"] is None and json.loads(out["label"]["O_by_N"]["text"])["labels"]
    assert out["select"]["A_need"].get("skipped") == "label_failed" and out["select"]["B_need"]["text"]
    assert [q["id"] for q in rec["requests"] if q["stage"] == "select"] == ["B_need"]
    assert sum(1 for p in ep.prompts if "N_need_met_by_O" in p and "Q01：" in p) == 2
    # 本番の make_pair は、向きが失敗したら作らない
    import explain_service as XSV

    class Ctx:
        def inputs_of(self, k):
            sp = SY.all_pairs()["synS10"]
            return {"x1": sp["a"], "x2": sp["b"]}[k]

        def name_of(self, k):
            return ""

    res = XSV.make_pair("x1", "x2", Ctx(), FakeEP(broken), RT.load(env={}, version="explain-v09"))
    assert res == {"status": "failed", "reason": "label_batch"}
    ok = XSV.make_pair("x1", "x2", Ctx(), FakeEP(), RT.load(env={}, version="explain-v09"))
    assert ok["status"] == "done" and ok["record"]["counts"]["label_batches"]["N_by_O"]["ok"]
    # ラベル v0.4 のカードも流れのカード（形の決まりを当てない・安全の確かめは当てる）。当てないと出せなくなる
    assert set(X.PIPELINE_PROMPT1_SHAS) == set(PR.LABEL_FILES)
    for card in ok["cards"].values():
        assert card["generation"]["prompt1_sha"] == V04_SHA and X.is_pipeline(card)
        kept, _problems = X.check(card, names=())
        assert X.showable(kept)
    rp = XSV.replay("x1", "x2", Ctx(), {}, {}, cfg=RT.load(env={}, version="explain-v09"))
    assert rp["stored"] is False and rp["diffs"][0]["kind"] == "版"


def _score_folder(tmp_path, links_for, cards_for=None):
    """表の候補に、links_for(組の番号, score, 候補) のラベルを付けた出力を架空の 3 組ぶん書く（v0.4 の答えを C 番号に戻した形）。"""
    import score_t90 as ST
    table = json.load(open(os.path.join(ROOT, "data", "explanation_bench", "synthetic_v1_r2_candidates_v1.json"), encoding="utf-8"))
    by = {sid: {"N_by_O": [], "O_by_N": []} for sid in table["cover"]["to_cover_60"]}
    for pid, e in table["pairs"].items():
        for c in e["in"][e["cover"]]["candidates"]:
            link = links_for(pid, e["score"], c)
            if link is not None:
                by[e["cover"]][c["dir"]].append({"pair": c["cid"], "link": link})
    for sid, d in by.items():
        f = tmp_path / "fictional" / sid
        f.mkdir(parents=True, exist_ok=True)
        out = {"label": {pid: {"text": json.dumps({"labels": v})} for pid, v in d.items()}, "select": {}}
        json.dump(out, open(f / "outputs.json", "w", encoding="utf-8"))
        json.dump({"cards": (cards_for or {}).get(sid, {"A": {}, "B": {}})}, open(f / "cards.json", "w", encoding="utf-8"))
        json.dump({"label_batches": {"demoted": 0}}, open(f / "record.json", "w", encoding="utf-8"))
    return ST, table


def test_t629_scoring_rules(tmp_path):
    import t88_common
    cfg = t88_common.load_config({}, "explain-v09")

    def perfect(pid, sc, c):
        return sc["relation_labels"][0] if sc["class"] == "関係あり" else "irrelevant"

    ST, table = _score_folder(tmp_path, perfect)
    res = ST.score(cfg, str(tmp_path))
    assert res["scored"] == {"関係あり": 12, "関係ない": 27} and res["missing"] == []
    m = res["model"]
    assert (m["overclaim"]["n"], m["find"]["n"], m["judge"]) == (0, 12, "合格")
    assert res["judge"] == m["judge"] and res["judge_basis"].startswith("モデルの答えのまま")     # 正式はモデルの答え（決定 2026-12-27）
    # 確かめで下げられても、正式の合否はモデルの答えで決まる（確かめの後は参考）
    ST, _ = _score_folder(tmp_path, lambda pid, sc, c: "same_kind" if sc["class"] == "関係ない" else perfect(pid, sc, c))
    r = ST.score(cfg, str(tmp_path))
    assert r["model"]["overclaim"]["n"] > 2 and r["judge"] == r["model"]["judge"] == "不合格"
    assert len(res["reference"]) == 4 and {r["pair"] for r in res["reference"]} == {"S27", "S32", "S47", "S57"}
    assert res["none"]["pairs"] == 20 and res["none"]["reference"] == 3 and res["none"]["in_elements"] == 0
    neg = sorted(p for p, e in table["pairs"].items() if e["score"]["scored"] and e["score"]["class"] == "関係ない")
    pos = sorted(p for p, e in table["pairs"].items() if e["score"]["scored"] and e["score"]["class"] == "関係あり")
    multi_pos = next(p for p in pos if len(table["pairs"][p]["in"][table["pairs"][p]["cover"]]["candidates"]) > 1)

    def rule(n_over, n_find, one_hit=None):
        def f(pid, sc, c):
            cs = table["pairs"][pid]["in"][table["pairs"][pid]["cover"]]["candidates"]
            if pid in neg[:n_over]:
                return "relational" if c["cid"] == cs[-1]["cid"] else "irrelevant"              # どれか一つ → 言い過ぎ
            if pid == one_hit:
                return "partial" if c["cid"] == cs[-1]["cid"] else "topic_only"                  # どれか一つ → 見つけた
            if pid in pos[:n_find]:
                return sc["relation_labels"][0]
            return "irrelevant"
        return f

    for n_over, n_find, judge in ((2, 6, "合格"), (3, 12, "不合格"), (0, 5, "不合格"), (2, 12, "合格")):
        ST, _ = _score_folder(tmp_path, rule(n_over, n_find))
        r = ST.score(cfg, str(tmp_path))["model"]
        assert (r["overclaim"]["n"], r["find"]["n"], r["judge"]) == (n_over, n_find, judge), (n_over, n_find)
    ST, _ = _score_folder(tmp_path, rule(0, 0, multi_pos))
    assert ST.score(cfg, str(tmp_path))["model"]["find"]["pairs"] == [multi_pos]
    # same_interest は共鳴の目的の組（P4 の求め）だけ関係ありのラベル：見つけた・言い過ぎは P4 の組だけ
    ST, _ = _score_folder(tmp_path, lambda pid, sc, c: "same_interest")
    r = ST.score(cfg, str(tmp_path))["model"]
    kyomei = (lambda ps: sorted(p for p in ps if "same_interest" in table["pairs"][p]["score"]["relation_labels"]))  # noqa: E731
    assert r["find"]["pairs"] == kyomei(pos) and "S31" in kyomei(pos) and r["overclaim"]["pairs"] == kyomei(neg) and kyomei(neg)
    assert all(table["pairs"][p]["in"]["synM_kyomei"]["purpose_kind"] == "共鳴" for p in kyomei(neg) + kyomei(pos))
    # 答えの無い組がある → 決められない
    ST, _ = _score_folder(tmp_path, lambda pid, sc, c: None if pid == pos[0] else perfect(pid, sc, c))
    r = ST.score(cfg, str(tmp_path))
    assert r["missing"] == [pos[0]] and r["judge"].startswith("決められない")
    # 候補なしの組が根拠に出たら数える（① が指すものと、組に出たもの）
    s03 = table["pairs"]["S03"]["in"][table["pairs"]["S03"]["cover"]]
    from explain_pipeline import card as CD
    other = AT.build_atoms(*FL.pair_fields(SY.all_pairs()["synL"]["a"], SY.all_pairs()["synL"]["b"]))
    field = {a["id"]: a["field"] for a in other}[s03["other_atoms"][0]["id"]]
    el = {"need_ref": CD.card_ref(s03["need_fields"][0], "A"), "offer_ref": CD.card_ref(field, "A")}
    cards = {"synL": {"A": {"purposes": [{"elements": [el], "meaning": {"cites": [0]}}]}, "B": {}}}
    ST, _ = _score_folder(tmp_path, perfect, cards)
    r = ST.score(cfg, str(tmp_path))["none"]
    assert r["in_elements"] == 1 and r["in_cited_evidence"] == 1 and next(x for x in r["rows"] if x["pair"] == "S03")["cited"] == 1


def test_t630_pc_kit_end_to_end_fake_server(tmp_path, monkeypatch):
    import render_t88
    import run_t88
    import score_t90
    import t88_common
    from test_t88_experiment import FakeServer
    for mod in (run_t88, render_t88, t88_common, score_t90):
        if hasattr(mod, "LOCAL"):
            monkeypatch.setattr(mod, "LOCAL", str(tmp_path))
    monkeypatch.delenv("POX_T88_VERSION", raising=False)
    sp = SY.all_pairs()["synM"]                                                   # KAORU×PA の代わり（架空の組）
    json.dump({"order": ["s1", "s2"], "people": {"s1": {"input": sp["a"], "name": "架空A"}, "s2": {"input": sp["b"], "name": "架空B"}}},
              open(tmp_path / "input.json", "w", encoding="utf-8"), ensure_ascii=False)
    os.makedirs(tmp_path / "out_v08")
    (tmp_path / "out_v08" / "record.json").write_text("second", encoding="utf-8")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
    srv.daemon_threads, srv.bodies = True, []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(sys, "argv", ["run_t88.py", "--version", "explain-v09", "--url", f"http://127.0.0.1:{srv.server_port}"])
        run_t88.main()
        monkeypatch.setattr(sys, "argv", ["score_t90.py", "--version", "explain-v09"])
        score_t90.main()
        monkeypatch.setattr(sys, "argv", ["render_t88.py", "--version", "explain-v09"])
        render_t88.main()
        with pytest.raises(SystemExit):                                           # 記録のあるフォルダには書かない
            monkeypatch.setattr(sys, "argv", ["run_t88.py", "--version", "explain-v09", "--url", f"http://127.0.0.1:{srv.server_port}"])
            run_t88.main()
    finally:
        srv.shutdown()
    out = tmp_path / "out_v09"
    assert (tmp_path / "out_v08" / "record.json").read_text(encoding="utf-8") == "second"
    assert sorted(os.listdir(out / "fictional")) == ["synL", "synM_kyomei", "synS", "synS10"]
    labels = [b for b in srv.bodies if b["response_format"]["json_schema"]["name"] == "label"]
    assert labels and all("cell" not in b["response_format"]["json_schema"]["schema"]["properties"]["labels"]["items"]["properties"]
                          for b in labels)
    for b in labels:
        p = b["messages"][0]["content"]
        assert p.startswith(open(PR.LABEL_FILE_V04, encoding="utf-8").read().split("@@")[0])
        assert 1 <= len(QROW.findall(p)) <= 10 and not re.search(r"（[ABC]）", p)
    rec = json.load(open(out / "record.json", encoding="utf-8"))
    lb = rec["label_batches"]
    assert lb["ok"] and lb["batches"] == lb["sent"] == len(lb["per_batch"]) and lb["candidates"] == rec["labels"]["candidates"]
    assert lb["prompt_tokens"] == sum(q["prompt_tokens"] for q in lb["per_batch"]) > 0 and lb["atom_lines"] >= lb["atoms_unique"]
    assert all({"prompt_tokens", "completion_tokens", "seconds", "items", "atoms"} <= set(q) for q in lb["per_batch"])
    assert sum(lb["model"].values()) == lb["candidates"] and lb["demoted"] > 0
    assert rec["labels"]["by_cell_model"] and sum(rec["labels"]["model"].values()) == lb["candidates"]
    sc = json.load(open(out / "score_t90.json", encoding="utf-8"))
    assert sc["scored"] == {"関係あり": 12, "関係ない": 27} and sc["judge"] in ("合格", "不合格") and sc["missing"] == []
    assert sc["kaoru_pa"]["scored"] is False and sc["labels"]["demoted"] > 0 and set(sc["labels"]["final_by_cell"]) <= {"A", "B", "C"}
    assert sc["none"]["pairs"] == 20 and sc["none"]["in_elements"] == 0
    assert (out / "screens" / "index.html").exists()
    fic = [json.load(open(out / "fictional" / s / "record.json", encoding="utf-8")) for s in ("synL", "synM_kyomei", "synS10")]
    assert all(any(v["showable"] for v in r["summary"].values()) for r in fic)                # 流れのカードとして確かめる
    # 記録・採点に部品の文が入らない（文は outputs.json・cards.json・same_kind_texts.json だけ）
    texts = [a["text"] for sid in ("synM", "synL", "synM_kyomei", "synS10", "synS") for a in _atoms(sid) if len(a["text"]) >= 8]
    for f in [out / "record.json", out / "score_t90.json"] + [out / "fictional" / s / "record.json" for s in os.listdir(out / "fictional")]:
        body = f.read_text(encoding="utf-8")
        assert not any(t in body for t in texts), f
