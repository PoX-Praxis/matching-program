"""指示書90 — 正解つきの架空の組の対応表（data/explanation_bench/synthetic_v1_r2_candidates_v1.json）。テスト 622・623・624。
架空の文だけ。モデルは使わない。順3（KAORU 決定 2026-12-27）で、覆う組と採点の決まりを入れて作り直し、sha256 を固定した。"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [p for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts")) if p not in sys.path]
import t90_r2_candidates as T  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402

SYN_SHA = "018235232543a730603eaad00b43a4b1afe3de413bf76247ccd651f8003eea37"
R2_SHA = "0d69445d54ceb35666d642cd53cbe2b4661815a6629eeffb686ab0b97882bf24"
TABLE_SHA = "6d5f94354d95180b3a8e910239f32d2b1a2277f9e39d00b8992d334ce5a674c8"      # 順3 で固定（変えるなら新しい版のファイル）


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_t622_sources_unchanged_and_r2_copied_verbatim():
    assert _sha(T.SYN) == SYN_SHA and _sha(T.R2) == R2_SHA                   # 元の 2 つは変えていない
    assert _sha(T.OUT) == TABLE_SHA                                           # 対応表は固定
    d = json.load(open(T.OUT, encoding="utf-8"))
    assert d["source"]["synthetic"]["sha256"] == SYN_SHA and d["source"]["labels_r2"]["sha256"] == R2_SHA
    r2 = json.load(open(T.R2, encoding="utf-8"))["labels"]
    assert sorted(d["pairs"]) == sorted(r2) and len(r2) == 60
    for pid, p in d["pairs"].items():
        assert p["r2"] == r2[pid]                                             # 札は r2 のまま（付け直していない）
    assert d["cover"]["covered"] == 60 and d["cover"]["to_cover_60"] == ["synL", "synM_kyomei", "synS10"]
    for pid, p in d["pairs"].items():                                         # 1つ でないものには扱いが書いてある
        for m in p["in"].values():
            assert (m["status"] == "1つ") == (m["why"] == "")
            assert len(m["candidates"]) == {"1つ": 1, "1つ（文の一部）": 1, "なし": 0}.get(m["status"], len(m["candidates"]))


def test_t623_table_regenerates_from_pipeline():
    assert open(T.OUT, encoding="utf-8").read() == T.dump(T.build())         # 今の部品と候補の作り方から、同じ表ができる


def test_t624_scoring_rules_fixed_before_running():
    d = json.load(open(T.OUT, encoding="utf-8"))
    s = d["scoring"]
    assert s["relation_labels"] == ["same_kind", "relational", "partial", "resolves"] and s["relation_labels_kyomei_extra"] == ["same_interest"]
    assert s["r2_relation"] == ["R1", "R2", "R3"] and s["r2_relation_kyomei_extra"] == ["R4"]
    assert s["lines"]["overclaim_max"] == 0.10 and s["lines"]["find_min"] == 0.50
    assert s["reference"] == ["S27", "S32", "S47", "S57"]
    assert s["scored_pairs"] == {"関係あり": 12, "関係ない": 27}
    for pid, p in d["pairs"].items():
        m = p["in"][p["cover"]]
        assert p["score"]["scored"] == (pid not in s["reference"] and m["status"] != "なし")
        if m["purpose_kind"] == "共鳴":                                       # 共鳴の目的（P4）だけ R4・same_interest も関係あり
            assert "same_interest" in p["score"]["relation_labels"]
    assert d["pairs"]["S31"]["score"] == {"class": "関係あり", "relation_labels": ["same_kind", "relational", "partial", "resolves", "same_interest"],
                                          "scored": True, "out": ""}
    # synthetic.py：pairs() の 3 組は前のまま。足した 2 組は all_pairs() だけ
    assert [s["id"] for s in SY.pairs()] == ["synL", "synM", "synS"]
    allp = SY.all_pairs()
    assert list(allp) == ["synL", "synM", "synS", "synS10", "synM_kyomei"]
    assert allp["synM_kyomei"]["b"]["purposes"][0]["種類"] == "共鳴" and "種類" not in allp["synM"]["b"]["purposes"][0]
    assert allp["synS10"]["b"]["schema_version"] == "v5"
