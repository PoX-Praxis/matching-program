"""指示書89 順4：記録に足すもの（段ごとの時間・ラベルの分布・same_kind の組の中身・C1〜C5 の数・採用された根拠の組）。
本番の流れからは呼ばれない。record.json には数・欄の名前・番号だけを書く。文は same_kind_texts.json（local/ の中）にだけ書く。"""
from collections import Counter

from t88_common import pipeline_path

pipeline_path()
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import checks as CK  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import guards as GD  # noqa: E402

GUARD_KEYS = ("c1", "c2", "c3_words", "c3_purposes", "c3_other_purpose", "c4_elements", "c5", "dropped")


def stages(rec):
    """段ごとの数と時間（秒）。機械の段は runner の記録（prep・check・card）。"""
    out = {}
    for q in rec["requests"]:
        s = out.setdefault(q["stage"], {"requests": 0, "seconds": 0.0, "prompt_n": 0, "predicted_n": 0, "finish": []})
        tm = q.get("timings") or {}
        s["requests"] += 1
        s["seconds"] = round(s["seconds"] + (q.get("t_end") or 0) - (q.get("t_send") or 0), 1)
        s["prompt_n"] += int(tm.get("prompt_n") or 0)
        s["predicted_n"] += int(tm.get("predicted_n") or 0)
        s["finish"].append(q.get("finish_reason"))
    out["machine"] = dict(rec.get("machine") or {})
    return out


def labels(spec, out, cells, bound_for_no_purpose=False):
    """ラベルの段の答えを、本番と同じ確かめ（CK.check_labels）で読み直し、分布（モデルの答え・確かめの後）と same_kind の組を返す。
    返り値: (分布, same_kind の組（文なし）, same_kind の組の文（local/ だけ）)。"""
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    A = {a["id"]: a for a in atoms}
    bf = tuple(w for w, d in (("A", spec["a"]), ("B", spec["b"])) if bound_for_no_purpose and not FL.has_purposes(d))
    _, cands, _ = PR.label_prompts(atoms, tuple(cells), bf)
    checked = CK.check_labels({pid: (out["label"].get(pid) or {}).get("text") for pid in RN.LABEL_IDS}, cands, A)
    dist = {"final": dict(Counter(v["final"] for v in checked.values())), "model": dict(Counter(model_link(v) for v in checked.values())),
            "answered": len(checked), "candidates": len(cands), "by_dir": {}, "by_cell": {}, "by_cell_model": {}}
    for v in checked.values():
        c = v["cand"]
        dist["by_dir"].setdefault(c["dir"], Counter())[v["final"]] += 1
        dist["by_cell"].setdefault(c["cell"], Counter())[v["final"]] += 1
        dist["by_cell_model"].setdefault(c["cell"], Counter())[model_link(v)] += 1
    for k in ("by_dir", "by_cell", "by_cell_model"):
        dist[k] = {c: dict(sorted(x.items())) for c, x in sorted(dist[k].items())}
    rows, texts = [], []
    for k, v in sorted(checked.items()):
        if "same_kind" not in (v["final"], model_link(v)):               # モデルが same_kind と言った組（確かめで unclear にした組も）
            continue
        c, L, R = v["cand"], A[v["cand"]["left"]], A[v["cand"]["right"]]
        rows.append({"pair": k, "dir": c["dir"], "cell": c["cell"], "model": model_link(v), "label": v["final"], "why_n": len(v["why"]),
                     "need": {"who": L["who"], "field": L["field"], "kind": L["kind"], "purpose_kind": L.get("purpose_kind"),
                              "negation_only": GD.negation_only(L["text"], F.get(L["field"].split("#")[0], ""))},
                     "other": {"who": R["who"], "field": R["field"], "kind": R["kind"]}})
        texts.append({"pair": k, "need_text": L["text"], "other_text": R["text"]})
    return dist, rows, texts


def model_link(v):
    """モデルが答えたラベル（ラベル v0.4 で区分けに合わず unclear に下げたものは、下げる前の語）。"""
    return str(v["lab"].get("link_model") or v["link"])


def batches(rec):
    """ラベル v0.4 の小分けの数（指示書90 順3【B】の 8）：向きごとの回数・送った数・通ったか・入力と出力のトークン・部品の行（重なりを含む）・
    区分けに合わず unclear に下げた数・モデルの答えの分布。小分けの無い版は None。"""
    lb = (rec.get("counts") or {}).get("label_batches")
    if not lb:
        return None
    out = {k: sum(int(st[k]) for st in lb.values()) for k in ("batches", "sent", "candidates", "prompt_tokens", "completion_tokens",
                                                             "atom_lines", "demoted", "invalid", "unknown")}
    out["atoms_unique"] = (rec["counts"].get("label_tokens") or {}).get("atoms_unique")    # 両方の向きで、一度ずつ数えた部品
    out["ok"] = all(st["ok"] for st in lb.values())
    out["model"] = dict(sorted(sum((Counter(st["model"]) for st in lb.values()), Counter()).items()))
    out["by_dir"] = {pid: {k: st[k] for k in ("ok", "fail", "batches", "sent", "prompt_tokens", "completion_tokens", "demoted")}
                     for pid, st in lb.items()}
    out["per_batch"] = [{"id": q["id"], "items": q["batch"]["items"], "atoms": q["batch"]["atoms"],
                         "prompt_tokens": RN.tokens(q)[0], "completion_tokens": RN.tokens(q)[1],
                         "seconds": round((q.get("t_end") or 0) - (q.get("t_send") or 0), 2), "finish": q.get("finish_reason")}
                        for q in rec["requests"] if q.get("batch")]
    return out


def adopted(cards):
    """採用された根拠の組（カードごと・目的ごと。欄の参照と関係だけ。文は書かない）。"""
    out = {}
    for who, card in cards.items():
        rows = []
        for key in ("purposes", "reverse_purposes"):
            for p in card.get(key) or []:
                rows.append({"side": key, "ref": p.get("ref"), "kind": p.get("kind"), "status": p.get("status"),
                             "cites": list((p.get("meaning") or {}).get("cites") or []),
                             "elements": [{"need_ref": e["need_ref"], "offer_ref": e["offer_ref"], "relation": e.get("relation")}
                                          for e in p.get("elements") or []]})
        out[who] = rows
    return out


def guards_total(rec):
    """C1〜C5 の当たった数（カード 2 枚の合計と、ラベルの段の後の C4）。確かめの無い版は None。"""
    g = (rec.get("counts") or {}).get("guards")
    if not g:
        return None
    tot = {k: sum(int(c.get(k) or 0) for c in g["cards"].values()) for k in GUARD_KEYS}
    tot["c4_labels"] = g.get("c4_labels")
    tot["version"] = g.get("version")
    return tot
