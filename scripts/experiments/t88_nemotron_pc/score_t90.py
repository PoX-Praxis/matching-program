"""指示書90 順3【C】：3 回目（explain-v09）の架空の組を、正解つきの対応表で採点する。本番の流れからは呼ばれない。
- 表：data/explanation_bench/synthetic_v1_r2_candidates_v1.json（sha256 を config.toml の [fictional_v09] で固定。違えば止める）
- 採点の決まりは KAORU の決定 3〜7（2026-12-27・報告90 §7）。表の scoring と組ごとの score に書いてあるものだけを使う
  - 関係ありの組：候補のどれか一つに関係ありのラベルがあれば「見つけた」
  - 説明できないの組（関係ない）：候補のどれか一つに関係ありのラベルがあれば「言い過ぎ」
  - 関係ありのラベル：same_kind・relational・partial・resolves（共鳴の目的では same_interest も）。組ごとの relation_labels
  - 候補なしの組は採点しない。画面の ① の根拠（カードの組）に出ていないかだけを確かめる
  - 参考の 4 組（S27・S32・S47・S57）は採点しない。ラベルだけを並べる
  - 合格の線：言い過ぎ 1 割以下・見つける力 半分以上
- 合否（正式）は、モデルの答えのまま（区分けに合わず unclear に下げる前・確かめの前）で出す（KAORU の決定 2026-12-27・報告90 §9）。
  確かめの後（下げた後・本番と同じ確かめの後）の数は、参考として後に並べる
- 答えの無い組（向きの失敗など）が採点する組にあれば、合否は「決められない」
- KAORU×PA は採点しない（数と状態だけを並べる）
入力:  local/t88/out_v09/（run_t88.py --version explain-v09 の出力）
出力:  local/t88/out_v09/score_t90.json（数・番号・ラベルの名前だけ。文は書かない）
使い方:  py score_t90.py --version explain-v09"""
import hashlib
import json
import os
import sys
from collections import Counter

from t88_common import ROOT, die, fictional, load_config, load_env, out_dir, pick_version, pipeline_path, say

pipeline_path()
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import card as CD  # noqa: E402
from explain_pipeline import checks as CK  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402


def load_table(fc):
    raw = open(os.path.join(ROOT, fc["score_table"]), "rb").read()
    if hashlib.sha256(raw).hexdigest() != fc["score_table_sha256"]:
        die("対応表が、決めたときと違います（採点の表を替えない）")
    return json.loads(raw.decode("utf-8"))


def model_link(v):
    return str(v["lab"].get("link_model") or v["link"])


def read_spec(sid, folder, cells, bound_for_no_purpose):
    """1 組の出力を読み、候補と確かめの後のラベルを返す。返り値: (atoms {id: 部品}, cands, checked, cards, record)。"""
    spec = SY.all_pairs()[sid]
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    A = {a["id"]: a for a in atoms}
    bf = tuple(w for w, d in (("A", spec["a"]), ("B", spec["b"])) if bound_for_no_purpose and not FL.has_purposes(d))
    cands, _, _ = PR.label_candidates(atoms, tuple(cells), bf)
    out = json.load(open(os.path.join(folder, "outputs.json"), encoding="utf-8"))
    cards = json.load(open(os.path.join(folder, "cards.json"), encoding="utf-8"))["cards"]
    record = json.load(open(os.path.join(folder, "record.json"), encoding="utf-8"))
    checked = CK.check_labels({pid: (out["label"].get(pid) or {}).get("text") for pid in RN.LABEL_IDS}, cands, A)
    return A, cands, checked, cards, record


def evidence_hits(cards, A, need_fields, other_ids):
    """候補なしの組が、カードの組（根拠）に出ているか。返り値: {"cited": ① が指す組に出た数, "elements": 組に出た数}。"""
    hits = {"cited": 0, "elements": 0}
    for who, card in cards.items():
        need = {CD.card_ref(f, who) for f in need_fields}
        other = {CD.card_ref(A[i]["field"], who) for i in other_ids if i in A}
        for key in ("purposes", "reverse_purposes"):
            for p in card.get(key) or []:
                els = p.get("elements") or []
                cites = set((p.get("meaning") or {}).get("cites") or [])
                for k, e in enumerate(els):
                    if e.get("need_ref") in need and e.get("offer_ref") in other:
                        hits["elements"] += 1
                        hits["cited"] += int(k in cites)
    return hits


def share(n, d):
    return round(n / d, 4) if d else None


def judge(over, find, lines, missing):
    if missing:
        return "決められない（答えの無い組がある）"
    ok = over is not None and find is not None and over <= lines["overclaim_max"] and find >= lines["find_min"]
    return "合格" if ok else "不合格"


def score(cfg, folder):
    fc = fictional(cfg)
    if not fc.get("score_table"):
        die(f"この版（{cfg['experiment']['version']}）には採点の表がありません（explain-v09 だけ）")
    table = load_table(fc)
    sc, lines = table["scoring"], table["scoring"]["lines"]
    p = cfg["pipeline"]
    specs = {}
    for sid in table["cover"]["to_cover_60"]:                      # 採点する 3 組（synS は参考：採点しない）
        f = os.path.join(folder, "fictional", sid)
        if not os.path.exists(os.path.join(f, "record.json")):
            die(f"{os.path.relpath(f, ROOT)} に出力がありません（先に run_t88.py --version {cfg['experiment']['version']}）")
        specs[sid] = read_spec(sid, f, p["cells"], p["bound_for_no_purpose"])
    rows, refs, none_rows, bad_map = [], [], [], []
    for pid, e in sorted(table["pairs"].items()):
        cov = e["cover"]
        A, cands, checked, cards, _rec = specs[cov]
        m = e["in"][cov]
        for c in m["candidates"]:                                   # 表の候補が、この回の候補と同じか（番号・向き・区分け・部品）
            got = cands.get(c["cid"])
            if not got or any(got[k] != c[k] for k in ("dir", "cell", "left", "right")):
                bad_map.append(pid)
        ref = pid in sc["reference"]
        if m["status"] == "なし":                                   # 候補なし（参考の組も）：根拠に出ていないかだけ
            none_rows.append({"pair": pid, "cover": cov, "reference": ref,
                              **evidence_hits(cards, A, m["need_fields"], [a["id"] for a in m["other_atoms"]])})
            if ref:
                refs.append({"pair": pid, "cover": cov, "r2": e["r2"]["label"], "status": "なし", "candidates": []})
            continue
        labs = [(c["cid"], c["cell"], checked.get(c["cid"])) for c in m["candidates"]]
        row = {"pair": pid, "cover": cov, "r2": e["r2"]["label"], "class": e["score"]["class"], "purpose_kind": m.get("purpose_kind"),
               "status": m["status"],
               "candidates": [{"cid": cid, "cell": cell, "final": v["final"] if v else None, "model": model_link(v) if v else None}
                              for cid, cell, v in labs],
               "answered": all(v for _c, _l, v in labs)}
        rel = set(e["score"]["relation_labels"])
        row["relation_final"] = any(v and v["final"] in rel for _c, _l, v in labs)
        row["relation_model"] = any(v and model_link(v) in rel for _c, _l, v in labs)
        (rows if e["score"]["scored"] else refs).append(row)
    if bad_map:
        die(f"対応表の候補が、この回の候補と違います（{', '.join(sorted(set(bad_map)))}）。表の版と流れの版を確かめてください")
    pos = [r for r in rows if r["class"] == "関係あり"]
    neg = [r for r in rows if r["class"] == "関係ない"]
    missing = [r["pair"] for r in rows if not r["answered"]]
    res = {"table_sha256": fc["score_table_sha256"], "decided": sc["decided"], "lines": {k: lines[k] for k in ("overclaim_max", "find_min")},
           "scored": {"関係あり": len(pos), "関係ない": len(neg)}, "missing": missing}
    for basis, key in (("final", "relation_final"), ("model", "relation_model")):
        over = [r["pair"] for r in neg if r[key]]
        found = [r["pair"] for r in pos if r[key]]
        o, f = share(len(over), len(neg)), share(len(found), len(pos))
        res[basis] = {"overclaim": {"n": len(over), "of": len(neg), "share": o, "pairs": over},
                      "find": {"n": len(found), "of": len(pos), "share": f, "pairs": found},
                      "judge": judge(o, f, lines, missing)}
    res["judge"] = res["model"]["judge"]                           # 正式（KAORU の決定 2026-12-27）
    res["judge_basis"] = "モデルの答えのまま（区分けに合わず unclear に下げる前・確かめの前）"
    res["reference_basis"] = "確かめの後（区分けに合わず unclear に下げた後・本番と同じ確かめの後）"
    res["reference"] = refs
    res["none"] = {"pairs": len(none_rows), "reference": sum(r["reference"] for r in none_rows),
                   "in_cited_evidence": sum(r["cited"] for r in none_rows),
                   "in_elements": sum(r["elements"] for r in none_rows), "rows": none_rows}
    res["rows"] = rows
    dist = {"final_by_cell": {}, "model_by_cell": {}, "demoted": 0, "invalid": 0, "unknown": 0, "batches": {}}
    for sid, (_A, cands, checked, _cards, rec) in specs.items():
        for v in checked.values():
            cell = v["cand"]["cell"]
            dist["final_by_cell"].setdefault(cell, Counter())[v["final"]] += 1
            dist["model_by_cell"].setdefault(cell, Counter())[model_link(v)] += 1
        lb = rec.get("label_batches") or {}
        for k in ("demoted", "invalid", "unknown"):
            dist[k] += int(lb.get(k) or 0)
        dist["batches"][sid] = {k: lb.get(k) for k in ("ok", "batches", "sent", "candidates", "prompt_tokens", "completion_tokens",
                                                       "atom_lines", "atoms_unique", "demoted")}
    for k in ("final_by_cell", "model_by_cell"):
        dist[k] = {c: dict(sorted(x.items())) for c, x in sorted(dist[k].items())}
    res["labels"] = dist
    kp = os.path.join(folder, "record.json")                    # KAORU×PA：採点しない（数と状態だけ）
    if os.path.exists(kp):
        r = json.load(open(kp, encoding="utf-8"))
        lb = r.get("label_batches") or {}
        res["kaoru_pa"] = {"scored": False, "labels_final": (r.get("labels") or {}).get("final"),
                           "labels_model": (r.get("labels") or {}).get("model"),
                           "batches": {k: lb.get(k) for k in ("ok", "batches", "sent", "candidates", "prompt_tokens", "completion_tokens",
                                                              "atom_lines", "atoms_unique", "demoted", "invalid")}}
    return res


def show(res):
    f, m = res["final"], res["model"]
    say(f"採点（架空の 3 組・r2 の 60 組のうち {res['scored']['関係あり'] + res['scored']['関係ない']} 組）")
    say(f"  合否（正式・モデルの答えのまま）: {res['judge']}")
    say(f"    言い過ぎ: {m['overclaim']['n']}/{m['overclaim']['of']}（{m['overclaim']['share']}）・線 {res['lines']['overclaim_max']} 以下")
    say(f"    見つける力: {m['find']['n']}/{m['find']['of']}（{m['find']['share']}）・線 {res['lines']['find_min']} 以上")
    say(f"  確かめの後（参考）: 言い過ぎ {f['overclaim']['n']}/{f['overclaim']['of']}（{f['overclaim']['share']}）・"
        f"見つける力 {f['find']['n']}/{f['find']['of']}（{f['find']['share']}）・{f['judge']}")
    if res["missing"]:
        say(f"  答えの無い組: {', '.join(res['missing'])}")
    say(f"  候補なしの組 {res['none']['pairs']}（うち参考 {res['none']['reference']}）: ① が指す組に出た {res['none']['in_cited_evidence']}・"
        f"カードの組に出た {res['none']['in_elements']}")
    say("  参考の組（採点しない・モデルの答え／確かめの後）: " + "・".join(
        f"{r['pair']} " + ("/".join(f"{c['model']}→{c['final']}" for c in r["candidates"]) or "候補なし")
        for r in sorted(res["reference"], key=lambda r: r["pair"])))
    L = res["labels"]
    say("  区分けごと（モデルの答え） " + json.dumps(L["model_by_cell"], ensure_ascii=False))
    say("  区分けごと（確かめの後・参考） " + json.dumps(L["final_by_cell"], ensure_ascii=False))
    say(f"  区分けに合わず unclear に下げた {L['demoted']}・一覧に無い語 {L['invalid']}・知らない番号 {L['unknown']}")
    if res.get("kaoru_pa"):
        k = res["kaoru_pa"]
        say("  KAORU×PA（採点しない） モデルの答え " + json.dumps(k["labels_model"], ensure_ascii=False) + "・確かめの後（参考） " +
            json.dumps(k["labels_final"], ensure_ascii=False) + "・小分け " + json.dumps(k["batches"], ensure_ascii=False))


def main():
    env = load_env()
    cfg = load_config(env, pick_version(load_config(env), env))
    folder = out_dir(cfg)
    res = score(cfg, folder)
    json.dump(res, open(os.path.join(folder, "score_t90.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    show(res)
    say(f"書きました: {os.path.relpath(os.path.join(folder, 'score_t90.json'), ROOT)}（数・番号・ラベルの名前だけ）")


if __name__ == "__main__":
    main()
