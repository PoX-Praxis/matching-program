#!/usr/bin/env python3
"""指示書90 — 正解つきの架空の組の対応表（費用 0・モデルは使わない）。

r2 の 60 組（求め × 相手の文。data/explanation_bench/synthetic_v1_labels_r2.json）が、今のラベルの段
（explain-v08 の部品と候補の作り方：fields → atoms → candidates・候補 A・B・C）のどの候補（部品 × 部品）に当たるかを並べる。

- 正解の札は r2 のまま写す（付け直さない・足さない）
- 架空の組は scripts/explain_pipeline/synthetic.py の作り方（相手の文の置き場所は r1 の札で決まる。KAORU 決定 5）
- 順3（KAORU 決定 2026-12-27）：60 組を覆う組は synL・synM_kyomei・synS10。採点の決まり（決定 3〜7）を表の scoring に書く。
  PC の一式で流す synS は参考として並べる（採点には使わない。S51・S52 は synS10 でも覆う）
使い方: python3 scripts/t90_r2_candidates.py [--check]   （--check は書かずに、置いてあるファイルと同じか確かめる）"""
import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [p for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts")) if p not in sys.path]
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import fields as FD  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402

BENCH = os.path.join(ROOT, "data", "explanation_bench")
SYN = os.path.join(BENCH, "synthetic_v1.json")
R2 = os.path.join(BENCH, "synthetic_v1_labels_r2.json")
OUT = os.path.join(BENCH, "synthetic_v1_r2_candidates_v1.json")
VERSION = "explain-v08"
COVER = ("synL", "synM_kyomei", "synS10")      # 60 組を覆う組（KAORU 決定 1・2）
SPECS = COVER + ("synS",)                      # synS は参考（PC の一式で流す。採点しない）
HOW = {"synL": "synthetic.py の PLAN（P1 × P2・10 文ずつ）",
       "synM_kyomei": "synthetic.py の EXTRA（P3 × P4・10 文ずつ。目的の種類を synthetic_v1 のとおり渡す：P4 は共鳴）",
       "synS10": "synthetic.py の EXTRA（P5 × P6・10 文ずつ。二人とも v5 の形）",
       "synS": "synthetic.py の PLAN（P5 × P6・2 文ずつ・二人目は v4）。参考。二人目に与え像の欄が無く、S41・S42 は入力に入らない"}
# 採点の決まり（KAORU 決定 3〜7・2026-12-27。走らせる前に固定）
RELATION = ("same_kind", "relational", "partial", "resolves")       # 関係あり（決定 6）
RELATION_KYOMEI = ("same_interest",)                               # 共鳴の目的では、これも関係あり
R2_RELATION = ("R1", "R2", "R3")
R2_RELATION_KYOMEI = ("R4",)
REFERENCE = ("S27", "S32", "S47", "S57")                           # 採点に入れず参考として出す（決定 5）
LINES = {"overclaim_max": 0.10, "find_min": 0.50}                   # 決定 7


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def atom_view(a):
    return {"id": a["id"], "kind": a["kind"], "basis": a["basis"], "exclude": a["exclude"], "text": a["text"]}


def map_spec(spec_id, spec, src):
    F, META = FD.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    _prompts, cands, info = PR.label_prompts(atoms, cells=("A", "B", "C"))
    by_lr = {(c["left"], c["right"]): cid for cid, c in cands.items()}
    pa, pb = SY.people_of(spec_id)
    out = {}
    for x in src["pairs"]:
        if x["person"] not in (pa, pb):
            continue
        need_who, hold_who = ("A", "B") if x["person"] == pa else ("B", "A")
        need = [a for a in atoms if a["who"] == need_who and a["field"].split(".")[1] == "necessity" and F[a["field"].split("#")[0]] == x["need"].rstrip()]
        place, s0 = None, None
        for fk, text in F.items():         # 相手の文の置き場所（与え像・関心は 1 文 1 欄、持っているものは架空の現状の文とつながる）
            if fk.startswith(hold_who + ".") and x["other"] in text and fk.split(".")[1] in ("offer", "interest", "state"):
                place, s0 = fk, text.find(x["other"])
                break
        if place is None:
            continue                                                    # この組に入っていない（synS は 2 文ずつ・v4）
        other = [a for a in atoms if a["field"] == place and s0 <= a["start"] and a["end"] <= s0 + len(x["other"])]
        cs = []
        for n in need:
            for o in other:
                cid = by_lr.get((n["id"], o["id"]))
                if cid:
                    cs.append({"cid": cid, "dir": cands[cid]["dir"], "cell": cands[cid]["cell"], "left": n["id"], "right": o["id"]})
        side_kind = need[0]["purpose_kind"] if need else None
        if len(cs) >= 2:
            status, why = "複数", f"相手の文が節で {len(other)} 部品に切れ、残る部品が {len(cs)} つ。どれか一つに関係ありのラベルがあれば、その組の答えとする（決定 3）"
        elif len(cs) == 1 and len(other) == 1:
            status, why = "1つ", ""
        elif len(cs) == 1:
            drop = [o["id"] + "（" + "・".join(o["exclude"]) + "）" for o in other if o["exclude"]]
            status, why = "1つ（文の一部）", (f"相手の文が {len(other)} 部品に切れ、外すものに当たる部品 {len(drop)} つが候補から外れる（{'、'.join(drop)}）。"
                                             "残る部分に同じ札を当てる（決定 3）")
        else:
            status = "なし"
            kinds = {o["kind"] for o in other}
            if kinds == {"関心"} and side_kind != "共鳴":
                why = f"関心の欄に置かれる（r1 の札）。求める側の目的の種類が{side_kind or '無し（v4）'}で、関心は共鳴の目的のときだけ候補にする"
            elif other and all(o["exclude"] for o in other):
                why = "外すもの（関門）に当たり、どの部品も候補から外れる（" + "、".join(o["id"] + "：" + "・".join(o["exclude"]) for o in other) + "）"
            else:
                why = "理由を機械で決められない（要確認）"
            why += "。ラベルの段の採点から外す（決定 4）"
        out[x["id"]] = {"need_who": need_who, "need_fields": sorted({a["field"] for a in need}), "purpose_kind": side_kind, "placed": place,
                        "other_atoms": [atom_view(o) for o in other], "candidates": cs, "status": status, "why": why}
    counts = {"atoms": len(atoms), "candidates": len(cands), "cells": {d: info[d]["cells"] for d in info}}
    labeled = {(c["left"], c["right"]) for m in out.values() for c in m["candidates"]}
    counts["candidates_with_r2"] = len(labeled)
    counts["candidates_without_r2"] = len(cands) - len(labeled)
    return out, counts


def score_rule(pid, r2label, m):
    """採点の扱い（決定 3〜6）。返り値: {class, relation_labels, scored, out}。"""
    kyomei = m["purpose_kind"] == "共鳴"
    rel = r2label in R2_RELATION + (R2_RELATION_KYOMEI if kyomei else ())
    labels = list(RELATION + (RELATION_KYOMEI if kyomei else ()))
    if pid in REFERENCE:
        scored, why = False, "参考（置き場所が r1 の札で決まり、文の形と違う。決定 5）"
    elif m["status"] == "なし":
        scored, why = False, "候補なし（決定 4。画面の ① の根拠に出ていないかだけ確かめる）"
    else:
        scored, why = True, ""
    return {"class": "関係あり" if rel else "関係ない", "relation_labels": labels, "scored": scored, "out": why}


def build():
    src = json.load(open(SYN, encoding="utf-8"))
    r2 = json.load(open(R2, encoding="utf-8"))
    cfg = RT.load(env={}, version=VERSION)
    assert cfg["pipeline"]["cells"] == "ABC" and cfg["prompts"]["label_sha256"] == PR.LABEL_SHA256
    allp = SY.all_pairs(src)
    maps, counts = {}, {}
    for sid in SPECS:
        maps[sid], counts[sid] = map_spec(sid, allp[sid], src)
    pairs = {}
    for x in src["pairs"]:
        pid = x["id"]
        cov = next(s for s in COVER if pid in maps[s])
        pairs[pid] = {"person": x["person"], "need_ref": x["need_ref"], "must": x["must"], "need": x["need"], "other": x["other"],
                      "r1": x["expl_label"], "r2": r2["labels"][pid], "cover": cov,
                      "score": score_rule(pid, r2["labels"][pid]["label"], maps[cov][pid]),
                      "in": {sid: maps[sid][pid] for sid in SPECS if pid in maps[sid]}}
    cover = {}
    for sid in SPECS:
        ids = [p for p in pairs if sid in pairs[p]["in"]]
        st = {}
        for p in ids:
            st[pairs[p]["in"][sid]["status"]] = st.get(pairs[p]["in"][sid]["status"], 0) + 1
        cover[sid] = {"how": HOW[sid], "use": "採点" if sid in COVER else "参考", "pairs": ids, "n": len(ids), "status": st, **counts[sid]}
    status = {}
    for p in pairs.values():
        s = p["in"][p["cover"]]["status"]
        status[s] = status.get(s, 0) + 1
    scored = [p for p in pairs.values() if p["score"]["scored"]]
    return {
        "_note": ("指示書90 の対応表（2026-12-27 Claude 作成・機械で作った）。架空の文だけ。正解の札は r2 のまま写した（付け直していない）。"
                  "順3 で KAORU の決定（覆う組・採点の決まり・合格の線）を入れて作り直した。作り直しは scripts/t90_r2_candidates.py"),
        "version": "r2-cand-v1",
        "source": {"synthetic": {"file": "data/explanation_bench/synthetic_v1.json", "sha256": sha(SYN)},
                   "labels_r2": {"file": "data/explanation_bench/synthetic_v1_labels_r2.json", "sha256": sha(R2)},
                   "pipeline": {"version": VERSION, "cells": cfg["pipeline"]["cells"], "label_prompt_sha256": PR.LABEL_SHA256,
                                "made_by": "scripts/explain_pipeline（synthetic.all_pairs → fields.pair_fields → atoms.build_atoms → prompts.label_prompts）"}},
        "keys": {"cover": "採点に使う組（synL・synM_kyomei・synS10 のどれか）", "in": "組の番号 → その組での当てはめ",
                 "need_who": "求める側（A＝一人目・B＝二人目）。A の求めは N_by_O、B の求めは O_by_N",
                 "placed": "相手の文を置いた欄（synthetic.py が r1 の札で決める：R3→持っているもの、R4・判断できない→関心、ほか→与え像）",
                 "candidates": "ラベルの段の候補（cid は explain-v08 のラベルのプロンプトの番号。left＝求めの部品、right＝相手の文の部品）",
                 "status": "1つ／1つ（文の一部）／複数／なし", "score": "採点の扱い（class＝r2 の札の対応・scored＝採点に入れるか）"},
        "scoring": {"decided": "KAORU 2026-12-27（報告90 §6 の 6 つを承認）",
                    "relation_labels": list(RELATION), "relation_labels_kyomei_extra": list(RELATION_KYOMEI),
                    "r2_relation": list(R2_RELATION), "r2_relation_kyomei_extra": list(R2_RELATION_KYOMEI),
                    "r2_unrelated": "説明できない（関係ありのラベル以外は、関係ない）",
                    "multi": "関係ありの組は、候補のどれか一つに関係ありのラベルがあれば見つけた。説明できないの組は、どれか一つに関係ありのラベルがあれば言い過ぎ",
                    "partial_sentence": "文の一部だけが候補に残る組は、残る部分に同じ札を当てる",
                    "none": "候補が無い組は、ラベルの段の採点から外す。画面の ① の根拠に出ていないかは確かめる",
                    "reference": list(REFERENCE),
                    "lines": {"overclaim": f"説明できないの組のうち、関係ありと言った割合が {LINES['overclaim_max']:.0%} 以下（こちらを重く見る）",
                              "find": f"関係ありの組のうち、関係ありと読めた割合が {LINES['find_min']:.0%} 以上",
                              "overclaim_max": LINES["overclaim_max"], "find_min": LINES["find_min"]},
                    "scored_pairs": {"関係あり": sum(1 for p in scored if p["score"]["class"] == "関係あり"),
                                     "関係ない": sum(1 for p in scored if p["score"]["class"] == "関係ない")}},
        "cover": {"to_cover_60": list(COVER), "covered": len(pairs), "status_in_cover": status, "specs": cover},
        "pairs": pairs,
    }


def dump(d):
    return json.dumps(d, ensure_ascii=False, indent=1, sort_keys=False) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    d = build()
    if a.check:
        same = open(OUT, encoding="utf-8").read() == dump(d)
        print("同じ" if same else "違う")
        sys.exit(0 if same else 1)
    open(OUT, "w", encoding="utf-8", newline="\n").write(dump(d))
    print(OUT, "covered", d["cover"]["covered"], d["cover"]["status_in_cover"], "scored", d["scoring"]["scored_pairs"])


if __name__ == "__main__":
    main()
