"""指示書90 順1 — 正解つきの架空の組の対応表（data/explanation_bench/synthetic_v1_r2_candidates_v1.json）。テスト 622・623。
架空の文だけ。モデルは使わない。"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [p for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts")) if p not in sys.path]
import t90_r2_candidates as T  # noqa: E402

SYN_SHA = "018235232543a730603eaad00b43a4b1afe3de413bf76247ccd651f8003eea37"
R2_SHA = "0d69445d54ceb35666d642cd53cbe2b4661815a6629eeffb686ab0b97882bf24"


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_t622_sources_unchanged_and_r2_copied_verbatim():
    assert _sha(T.SYN) == SYN_SHA and _sha(T.R2) == R2_SHA                   # 元の 2 つは変えていない
    d = json.load(open(T.OUT, encoding="utf-8"))
    assert d["source"]["synthetic"]["sha256"] == SYN_SHA and d["source"]["labels_r2"]["sha256"] == R2_SHA
    r2 = json.load(open(T.R2, encoding="utf-8"))["labels"]
    assert sorted(d["pairs"]) == sorted(r2) and len(r2) == 60
    for pid, p in d["pairs"].items():
        assert p["r2"] == r2[pid]                                             # 札は r2 のまま（付け直していない）
    assert d["cover"]["covered"] == 60 and d["cover"]["to_cover_60"] == ["synL", "synM", "synS10"]
    for pid, p in d["pairs"].items():                                         # 1つ でないものには理由がある（決めていない）
        for m in p["in"].values():
            assert (m["status"] == "1つ") == (m["why"] == "")
            assert len(m["candidates"]) == {"1つ": 1, "1つ（文の一部）": 1, "なし": 0}.get(m["status"], len(m["candidates"]))


def test_t623_table_regenerates_from_pipeline():
    d = T.build()
    d["source"]["pipeline"]["code_commit_at_build"] = None
    old = json.load(open(T.OUT, encoding="utf-8"))
    old["source"]["pipeline"]["code_commit_at_build"] = None
    assert T.dump(old) == T.dump(d)                                           # 今の部品と候補の作り方から、同じ表ができる
