#!/usr/bin/env python3
"""指示書90 順1 — 正解つきの架空の組の対応表（費用 0・モデルは使わない）。

r2 の 60 組（求め × 相手の文。data/explanation_bench/synthetic_v1_labels_r2.json）が、今のラベルの段
（explain-v08 の部品と候補の作り方：fields → atoms → candidates・候補 A・B・C）のどの候補（部品 × 部品）に当たるかを並べる。

- 正解の札は r2 のまま写す（付け直さない・足さない）
- 架空の組は scripts/explain_pipeline/synthetic.py の作り方のまま（相手の文の置き場所は r1 の札で決まる。synthetic.py は変えない）
- 一つに決まらない対応（候補が 2 つ以上・候補が無い・文の一部だけが残る）は決めない。理由だけ書く（KAORU が決める）
- 案の組（コードに無いもの）は、synthetic.py の関数をそのまま呼んで作る：
  - synS10：P5 × P6 を 10 文ずつ（synS は 2 文ずつで、60 組のうち 4 組しか覆わない）。二人とも v5 の形（synL・synM と同じ）
  - synM_kyomei：synM の P4 の目的の種類を、synthetic_v1 のとおり「共鳴」にしたもの（synthetic.py は種類を渡さず、規則で補完になる）
使い方: python3 scripts/t90_r2_candidates.py [--check]   （--check は書かずに、置いてあるファイルと同じか確かめる）"""
import argparse
import copy
import hashlib
import json
import os
import subprocess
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
COVER = ("synL", "synM", "synS10")          # 60 組を覆う組（synS10 は案）


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def specs(src):
    """既存の 3 組（synthetic.py のまま）と、案の 2 組。返り値: {番号: (spec, 説明)}。"""
    out = {s["id"]: (s, "既存（scripts/explain_pipeline/synthetic.py の PLAN）") for s in SY.pairs(src)}
    out["synS"] = (out["synS"][0], out["synS"][1] + "。2 文ずつ。二人目（P6）は v4 の形で与え像の欄が無く、P5 の求めへの相手の文 S41・S42 は入力に入らない")
    s10 = {"id": "synS10", "a": SY.person(src, "P5", SY._others(src, "P6", 10)), "b": SY.person(src, "P6", SY._others(src, "P5", 10))}
    out["synS10"] = (s10, "案（コードに無い）：P5 × P6 を 10 文ずつ。二人とも v5 の形。synthetic.py の person をそのまま呼ぶ")
    km = copy.deepcopy(out["synM"][0])
    km["id"] = "synM_kyomei"
    km["b"]["purposes"][0]["種類"] = "共鳴"
    out["synM_kyomei"] = (km, "案（コードに無い）：synM の P4 の目的の種類を、synthetic_v1 のとおり共鳴にしたもの")
    return out


def holder_of(spec_id, src):
    """組の (一人目, 二人目) の人の番号。"""
    plan = {p[0]: (p[1], p[2]) for p in SY.PLAN}
    plan.update({"synS10": ("P5", "P6"), "synM_kyomei": ("P3", "P4")})
    return plan[spec_id]


def atom_view(a):
    return {"id": a["id"], "kind": a["kind"], "basis": a["basis"], "exclude": a["exclude"], "text": a["text"]}


def map_spec(spec_id, spec, src):
    F, META = FD.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    _prompts, cands, info = PR.label_prompts(atoms, cells=("A", "B", "C"))
    by_lr = {(c["left"], c["right"]): cid for cid, c in cands.items()}
    pa, pb = holder_of(spec_id, src)
    out = {}
    for x in src["pairs"]:
        if x["person"] not in (pa, pb):
            continue
        need_who, hold_who = ("A", "B") if x["person"] == pa else ("B", "A")
        need = [a for a in atoms if a["who"] == need_who and a["field"].split(".")[1] == "necessity" and F[a["field"].split("#")[0]] == x["need"].rstrip()]
        need_fields = {a["field"] for a in need}
        # 相手の文の置き場所（与え像・関心は 1 文 1 欄、持っているものは架空の現状の文とつながる）
        place, s0 = None, None
        for fk, text in F.items():
            if fk.startswith(hold_who + ".") and x["other"] in text and fk.split(".")[1] in ("offer", "interest", "state"):
                place, s0 = fk, text.find(x["other"])
                break
        if place is None:
            continue                                                    # この組に入っていない（synS は 2 文ずつ）
        other = [a for a in atoms if a["field"] == place and s0 <= a["start"] and a["end"] <= s0 + len(x["other"])]
        cs = []
        for n in need:
            for o in other:
                cid = by_lr.get((n["id"], o["id"]))
                if cid:
                    cs.append({"cid": cid, "dir": cands[cid]["dir"], "cell": cands[cid]["cell"], "left": n["id"], "right": o["id"]})
        side_kind = need[0]["purpose_kind"] if need else None
        if len(cs) >= 2:
            status, why = "複数", f"相手の文が節で {len(other)} 部品に切れ、残る部品が {len(cs)} つ。r2 の札をどの候補に当てるか（全部に同じ札か・どれか一つか）は決めていない"
        elif len(cs) == 1 and len(other) == 1:
            status, why = "1つ", ""
        elif len(cs) == 1:
            drop = [o["id"] + "（" + "・".join(o["exclude"]) + "）" for o in other if o["exclude"]]
            status, why = "1つ（文の一部）", (f"相手の文が {len(other)} 部品に切れ、外すものに当たる部品 {len(drop)} つが候補から外れる（{'、'.join(drop)}）。"
                                             "残る部品だけで r2 の札（文の全体に付けた札）が当たるかは決めていない")
        else:
            status = "なし"
            kinds = {o["kind"] for o in other}
            if kinds == {"関心"} and side_kind != "共鳴":
                if spec_id == "synM" and x["person"] == "P4":
                    why = ("関心の欄に置かれる（r1 の札）。P4 の目的の種類は synthetic_v1 では共鳴だが、synthetic.py が種類を渡さず、"
                           "規則（欠かせない要素が無く、関心の型の要素も無い）で補完になる。関心は共鳴の目的のときだけ候補にする")
                else:
                    why = f"関心の欄に置かれる（r1 の札）。求める側の目的の種類が{side_kind or '無し（v4）'}で、関心は共鳴の目的のときだけ候補にする"
            elif other and all(o["exclude"] for o in other):
                why = "外すもの（関門）に当たり、どの部品も候補から外れる（" + "、".join(o["id"] + "：" + "・".join(o["exclude"]) for o in other) + "）"
            else:
                why = "理由を機械で決められない（要確認）"
        out[x["id"]] = {"need_who": need_who, "need_fields": sorted(need_fields), "placed": place, "other_atoms": [atom_view(o) for o in other],
                        "candidates": cs, "status": status, "why": why}
    counts = {"atoms": len(atoms), "candidates": len(cands), "cells": {d: info[d]["cells"] for d in info}}
    labeled = {(c["left"], c["right"]) for m in out.values() for c in m["candidates"]}
    counts["candidates_with_r2"] = len(labeled)
    counts["candidates_without_r2"] = len(cands) - len(labeled)
    return out, counts


def build():
    src = json.load(open(SYN, encoding="utf-8"))
    r2 = json.load(open(R2, encoding="utf-8"))
    cfg = RT.load(env={}, version=VERSION)
    assert cfg["pipeline"]["cells"] == "ABC" and cfg["prompts"]["label_sha256"] == PR.LABEL_SHA256
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip() or None
    sp = specs(src)
    maps, counts = {}, {}
    for sid, (spec, _how) in sp.items():
        maps[sid], counts[sid] = map_spec(sid, spec, src)
    pairs = {}
    for x in src["pairs"]:
        pid = x["id"]
        pairs[pid] = {"person": x["person"], "need_ref": x["need_ref"], "must": x["must"], "need": x["need"], "other": x["other"],
                      "r1": x["expl_label"], "r2": r2["labels"][pid], "in": {sid: maps[sid][pid] for sid in sp if pid in maps[sid]}}
    cover = {}
    for sid in sp:
        ids = [p for p in pairs if sid in pairs[p]["in"]]
        st = {}
        for p in ids:
            st[pairs[p]["in"][sid]["status"]] = st.get(pairs[p]["in"][sid]["status"], 0) + 1
        cover[sid] = {"how": sp[sid][1], "pairs": ids, "n": len(ids), "status": st, **counts[sid]}
    covered = sorted({p for sid in COVER for p in cover[sid]["pairs"]})
    status = {}
    for sid in COVER:
        for p in cover[sid]["pairs"]:
            s = pairs[p]["in"][sid]["status"]
            status[s] = status.get(s, 0) + 1
    return {
        "_note": ("指示書90 順1 の対応表（2026-12-27 Claude 作成・機械で作った）。架空の文だけ。正解の札は r2 のまま写した（付け直していない）。"
                  "status が「1つ」でないものは決めていない（KAORU が決める）。作り直しは scripts/t90_r2_candidates.py"),
        "version": "r2-cand-v1",
        "source": {"synthetic": {"file": "data/explanation_bench/synthetic_v1.json", "sha256": sha(SYN)},
                   "labels_r2": {"file": "data/explanation_bench/synthetic_v1_labels_r2.json", "sha256": sha(R2)},
                   "pipeline": {"version": VERSION, "cells": cfg["pipeline"]["cells"], "label_prompt_sha256": PR.LABEL_SHA256,
                                "made_by": "scripts/explain_pipeline（fields.pair_fields → atoms.build_atoms → prompts.label_prompts）",
                                "code_commit_at_build": commit}},
        "keys": {"in": "組の番号 → その組での当てはめ",
                 "need_who": "求める側（A＝一人目・B＝二人目）。A の求めは N_by_O、B の求めは O_by_N",
                 "placed": "相手の文を置いた欄（synthetic.py が r1 の札で決める：R3→持っているもの、R4・判断できない→関心、ほか→与え像）",
                 "candidates": "ラベルの段の候補（cid はその組のラベルのプロンプトの番号。left＝求めの部品、right＝相手の文の部品）",
                 "status": "1つ／1つ（文の一部）／複数／なし", "why": "1つ でないときの理由（決めていない）"},
        "cover": {"to_cover_60": list(COVER), "covered": len(covered), "status_in_cover": status, "specs": cover},
        "pairs": pairs,
    }


def dump(d):
    return json.dumps(d, ensure_ascii=False, indent=1, sort_keys=False) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    d = build()
    d["source"]["pipeline"]["code_commit_at_build"] = None if a.check else d["source"]["pipeline"]["code_commit_at_build"]
    if a.check:
        old = json.load(open(OUT, encoding="utf-8"))
        old["source"]["pipeline"]["code_commit_at_build"] = None
        same = dump(old) == dump(d)
        print("同じ" if same else "違う")
        sys.exit(0 if same else 1)
    open(OUT, "w", encoding="utf-8").write(dump(d))
    print(OUT, "covered", d["cover"]["covered"], d["cover"]["status_in_cover"])


if __name__ == "__main__":
    main()
