"""指示書91 追補2 §3：r3 の記録をまとめ、正解の札と比べる（モデルは走らせない。費用 0）。本番の流れからは呼ばれない。

  python scripts/t91_r3_score.py --run local/t91_r3/run [--gold 組の一覧の JSON] [--exclude T054,T069 | --exclude stage4] [--json 出力]

- まとめ（関門 G3 で見るもの）：形の失敗の数・割合・理由／「はい」のうち語句の確かめで落ちた数・割合・理由／
  1 回あたりの出力 token（中央・最大）・時間（中央・最大）・全体の時間と費用の見積もり／KAORU×PA の 90 回に当てはめた時間の見込み
- 参考（合否にしない）：正解の札 × AI の答えのままの札の表・確かめの後の表／言い過ぎ・見つける力・強めすぎた数／求めの種類・条件の印の当たり
  数え方（定義 v1.1 §0-1・§7-2。段階 2 の案 v0.2 §6 の文はこの環境に無いので、v1.1 の文から決めた）：
  - 関係あり＝同じ・一部・補う・同じ関心・同じ領域の行い。「そのまま応える」（同じ・同じ関心）と、それ以外（一部・補う・同じ領域の行い）を分けても数える
  - 言い過ぎ＝正解が関係なし・わからないの組のうち、AI が関係ありの札を付けた数（分母は正解が関係なし・わからないの組。
    KAORU の決定 2026-12-28。関係なし・わからないに分けた数も出す）
  - 見つける力＝正解が関係ありの組のうち、AI も関係ありの札を付けた数（分母は正解が関係ありの組）
  - 強めすぎた＝正解が一部・補うの組で、AI が同じと言った数（v1.1 §7-2 の 2）。正解が同じ領域の行いで AI が同じ関心も別に数える
  - 正解が わからない の組は、言い過ぎの分母に入れる（見つける力には入れない）
- 組の一覧（--gold）と外す id（--exclude）を受け取れる（段階 4 で使う。stage4 は STAGE4_EXCLUDE の 11 組。KAORU の決定 2026-12-28）
- 練習用（--gold を付けないとき）では T006・T012・T045 を参考にし、除いた数（reference）と全部の数（reference_all）を両方出す
  （KAORU の決定 2026-12-28）。--aside で替えられる（--aside none で参考の組なし）
- 出すのは数・番号・札の名前だけ（文は出さない）"""
import argparse
import json
import os
import statistics
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "src")]
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402

JA = {"same_kind": "同じ", "partial": "一部", "relational": "補う", "same_interest": "同じ関心", "same_field": "同じ領域の行い",
      "irrelevant": "関係なし", "unclear": "わからない"}
CODE = {v: k for k, v in JA.items()}
RELATED = ("同じ", "一部", "補う", "同じ関心", "同じ領域の行い")
DIRECT = ("同じ", "同じ関心")                       # そのまま応える
KIND_JA = {"物": "物など"}                          # ファイルの need_type → 種類の名前
PRICE_DEFAULT = 5.0
KAORU_PA_CALLS = 90                                  # 報告91 §5（KAORU×PA の回数）
NOT_RELATED = ("関係なし", "わからない")              # 言い過ぎの分母（KAORU の決定 2026-12-28）
STAGE4_EXCLUDE = ("T054", "T069", "T072", "T080", "T088", "T094", "T095", "T099", "T108", "T114", "T142")   # 段階 4 で外す 11 組（練習用には無い）
PRACTICE_ASIDE = ("T006", "T012", "T045")            # 練習用で参考にする組（除いた数と全部の数を両方出す）


def _read_jsonl(path):
    if not os.path.exists(path):
        return []
    return [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]


def load_run(folder):
    """記録のフォルダ（r3_main の出力）。results.json が無ければ（途中で止まった）pairs.jsonl を使う。"""
    res = os.path.join(folder, "results.json")
    rec = json.load(open(os.path.join(folder, "record.json"), encoding="utf-8")) if os.path.exists(os.path.join(folder, "record.json")) else {}
    calls = _read_jsonl(os.path.join(folder, "calls.jsonl"))
    if os.path.exists(res):
        r = json.load(open(res, encoding="utf-8"))
        return r["pairs"], r["needs"], calls, rec
    pairs = _read_jsonl(os.path.join(folder, "pairs.jsonl"))
    needs = {n["need_id"]: n for n in _read_jsonl(os.path.join(folder, "needs.jsonl"))}
    return pairs, needs, calls, rec


def exclude_ids(arg):
    if not arg:
        return ()
    if arg == "stage4":
        return STAGE4_EXCLUDE
    return tuple(x.strip() for x in arg.split(",") if x.strip())


def _share(n, d):
    return round(n / d, 4) if d else None


def _med_max(xs):
    xs = [x for x in xs if x is not None]
    return {"median": (round(statistics.median(xs), 3) if xs else None), "max": (round(max(xs), 3) if xs else None), "n": len(xs)}


def summary(pairs, needs, calls, rec, price=PRICE_DEFAULT):
    """関門 G3 で見るもの（§3 の 3）。"""
    sent = len(calls)
    fails = Counter(c for c in ([n.get("fail") for n in needs.values()] + [p.get("fail") for p in pairs if p.get("asked")]) if c)
    yes, dem, why = 0, 0, Counter()
    for nd in needs.values():
        if nd.get("machine_kind"):
            continue
        for q in ("N1", "N2"):
            if (nd.get("answers") or {}).get(q) == QS.YES:
                yes += 1
                if q in (nd.get("demoted") or {}):
                    dem += 1
                    why[nd["demoted"][q]] += 1
    for p in pairs:
        for q in QS.KIND_Q.get(p.get("kind_raw") or "", ()):
            if (p.get("answers") or {}).get(q) == QS.YES:
                yes += 1
                if q in (p.get("demoted") or {}):
                    dem += 1
                    why[p["demoted"][q]] += 1
    out_tok = [((c.get("usage") or {}).get("completion_tokens")) for c in calls]
    in_tok = [((c.get("usage") or {}).get("prompt_tokens")) for c in calls]
    secs = [(c["t_end"] - c["t_send"]) if (c.get("t_end") is not None and c.get("t_send") is not None) else None for c in calls]
    t_start, t_end = rec.get("t_start"), rec.get("t_end")
    run_s = (t_end - t_start) if (t_start is not None and t_end is not None) else None
    job_s = t_end                                                     # ジョブの始まり（origin）から終わりまで（起動を含む）
    per = _med_max(secs)
    est = None
    if per["median"] is not None:
        est = {"calls": KAORU_PA_CALLS, "seconds_median": round(per["median"] * KAORU_PA_CALLS, 1),
               "seconds_max": round(per["max"] * KAORU_PA_CALLS, 1), "startup_seconds": t_start,
               "usd_median": round(((t_start or 0) + per["median"] * KAORU_PA_CALLS) / 3600 * price, 3),
               "usd_max": round(((t_start or 0) + per["max"] * KAORU_PA_CALLS) / 3600 * price, 3)}
    return {"calls": sent, "calls_need": sum(1 for c in calls if c.get("schema", "").startswith("q_need")),
            "calls_pair": sum(1 for c in calls if c.get("schema", "").startswith("q_pair")),
            "form_fail": {"n": sum(fails.values()), "share": _share(sum(fails.values()), sent), "by": dict(sorted(fails.items())),
                          "over_10pct": bool(sent and sum(fails.values()) > QS.FORM_FAIL_SHARE * sent)},
            "finish_length": sum(1 for c in calls if c.get("finish_reason") == "length"),
            "yes_demoted": {"n": dem, "of": yes, "share": _share(dem, yes), "by": dict(sorted(why.items()))},
            "completion_tokens": _med_max(out_tok), "prompt_tokens": {**_med_max(in_tok), "sum": sum(x for x in in_tok if x)},
            "seconds_per_call": per, "startup_seconds": t_start, "run_seconds": None if run_s is None else round(run_s, 1),
            "job_seconds": None if job_s is None else round(job_s, 1),
            "usd_est": None if job_s is None else round(job_s / 3600 * price, 3), "kaoru_pa_estimate": est,
            "condition_held": dict(Counter(p["held"] for p in pairs if p.get("held")))}


def _metrics(gold, got):
    """gold・got：{id: 札（日本語）}。"""
    neg = [i for i, g in gold.items() if g in NOT_RELATED]
    pos = [i for i, g in gold.items() if g in RELATED]
    over = [i for i in neg if got.get(i) in RELATED]
    find = [i for i in pos if got.get(i) in RELATED]
    direct = [i for i in pos if gold[i] in DIRECT]
    other = [i for i in pos if gold[i] not in DIRECT]
    strong = [i for i in pos if gold[i] in ("一部", "補う") and got.get(i) == "同じ"]
    strong_f = [i for i in pos if gold[i] == "同じ領域の行い" and got.get(i) == "同じ関心"]
    return {"overclaim": {"n": len(over), "of": len(neg), "share": _share(len(over), len(neg)), "ids": sorted(over),
                          "by_gold": {g: {"n": sum(1 for i in over if gold[i] == g), "of": sum(1 for i in neg if gold[i] == g)}
                                      for g in NOT_RELATED}},
            "find": {"n": len(find), "of": len(pos), "share": _share(len(find), len(pos))},
            "find_direct": {"n": sum(1 for i in direct if got.get(i) in RELATED), "of": len(direct)},
            "find_other": {"n": sum(1 for i in other if got.get(i) in RELATED), "of": len(other)},
            "exact": {"n": sum(1 for i, g in gold.items() if got.get(i) == g), "of": len(gold)},
            "strengthened": {"n": len(strong), "ids": sorted(strong)},
            "strengthened_field_to_interest": {"n": len(strong_f), "ids": sorted(strong_f)}}


def _table(gold, got):
    t = {}
    for i, g in gold.items():
        row = t.setdefault(g, Counter())
        row[got.get(i) or "答えなし"] += 1
    return {g: dict(sorted(c.items())) for g, c in sorted(t.items())}


def reference(gold_pairs, pairs, needs, exclude=()):
    """参考の比べ（§3 の 4）。合否にしない。"""
    ex = set(exclude)
    by_id = {p["id"]: p for p in pairs}
    scored = [g for g in gold_pairs if g["id"] not in ex]
    gold = {g["id"]: g["label"] for g in scored}
    raw = {i: JA.get(by_id[i]["label_model"]) for i in gold if i in by_id}
    chk = {i: JA.get(by_id[i]["label"]) for i in gold if i in by_id}
    kinds = {}
    for g in scored:
        nid = g["need_id"]
        if nid in kinds:
            continue
        want = KIND_JA.get(g["need_type"], g["need_type"])
        nd = needs.get(nid) or (by_id.get(g["id"]) or {})
        mk = (needs.get(nid) or {}).get("machine_kind", (by_id.get(g["id"]) or {}).get("machine_kind"))
        kinds[nid] = {"gold": want, "raw": nd.get("kind_raw"), "checked": nd.get("kind"), "machine": bool(mk)}
    flags = {"model": Counter(), "checked": Counter()}
    flag_hit = {"model": 0, "checked": 0}
    for i, gl in gold.items():
        if i not in by_id:
            continue
        gf = next(g["condition_flag"] for g in scored if g["id"] == i)
        for k, f in (("model", by_id[i]["condition_flag_model"]), ("checked", by_id[i]["condition_flag"])):
            flags[k][f"{gf}→{f}"] += 1
            flag_hit[k] += int(gf == f)
    asked = [k for k in kinds.values() if not k["machine"]]
    return {"scored": len(gold), "excluded": sorted(ex & {g["id"] for g in gold_pairs}),
            "exclude_not_found": sorted(ex - {g["id"] for g in gold_pairs}), "missing": sorted(i for i in gold if i not in by_id),
            "gold_counts": dict(sorted(Counter(gold.values()).items())),
            "table_raw": _table(gold, raw), "table_checked": _table(gold, chk),
            "metrics_raw": _metrics(gold, raw), "metrics_checked": _metrics(gold, chk),
            "need_kind": {"needs": len(kinds), "machine": sum(1 for k in kinds.values() if k["machine"]),
                          "asked": len(asked), "raw_hit": sum(1 for k in asked if k["raw"] == k["gold"]),
                          "checked_hit": sum(1 for k in asked if k["checked"] == k["gold"]),
                          "machine_hit": sum(1 for k in kinds.values() if k["machine"] and k["raw"] == k["gold"]),
                          "by_need": {n: {kk: vv for kk, vv in k.items()} for n, k in sorted(kinds.items())}},
            "condition_flag": {"hit_model": flag_hit["model"], "hit_checked": flag_hit["checked"], "of": sum(1 for i in gold if i in by_id),
                               "model": dict(sorted(flags["model"].items())), "checked": dict(sorted(flags["checked"].items()))}}


def aside_ids(arg, gold_path=None):
    """参考にする組。指定が無ければ、練習用（--gold なし）は PRACTICE_ASIDE、ほかは無し。none で無し。"""
    if arg is None:
        return PRACTICE_ASIDE if gold_path is None else ()
    if arg in ("", "none"):
        return ()
    return tuple(x.strip() for x in arg.split(",") if x.strip())


def score(run_dir, gold_path=None, exclude=(), price=PRICE_DEFAULT, aside=None):
    """reference は外す id と参考の組を除いた数、reference_all は外す id だけを除いた数（参考の組も入れた全部）。"""
    pairs, needs, calls, rec = load_run(run_dir)
    gold_pairs = R3.load(gold_path)
    aside = aside_ids(aside, gold_path) if (aside is None or isinstance(aside, str)) else tuple(aside)
    ref = reference(gold_pairs, pairs, needs, tuple(exclude) + tuple(aside))
    ref["aside"] = sorted(set(aside) & {g["id"] for g in gold_pairs})
    return {"summary": summary(pairs, needs, calls, rec, price), "reference": ref,
            "reference_all": reference(gold_pairs, pairs, needs, exclude), "aside": sorted(aside),
            "version_key": rec.get("version_key"), "state": rec.get("state"), "pairs_done": len(pairs)}


def _show_metrics(r, label, say):
    for k in ("raw", "checked"):
        m = r[f"metrics_{k}"]
        o = m["overclaim"]["by_gold"]
        say(f"参考・{label}（{'AI の答えのまま' if k == 'raw' else '確かめの後'}・{r['scored']} 組）：言い過ぎ {m['overclaim']['n']}/{m['overclaim']['of']}"
            f"（関係なし {o['関係なし']['n']}/{o['関係なし']['of']}・わからない {o['わからない']['n']}/{o['わからない']['of']}）・"
            f"見つける力 {m['find']['n']}/{m['find']['of']}（そのまま応える {m['find_direct']['n']}/{m['find_direct']['of']}・"
            f"ほか {m['find_other']['n']}/{m['find_other']['of']}）・強めすぎた {m['strengthened']['n']}・札が同じ {m['exact']['n']}/{m['exact']['of']}")


def show(res, say=print):
    s, r = res["summary"], res["reference"]
    say(f"状態 {res['state']}・組 {res['pairs_done']}・呼び出し {s['calls']}（求め {s['calls_need']}・組 {s['calls_pair']}）")
    say(f"形の失敗 {s['form_fail']['n']}（{s['form_fail']['share']}）{json.dumps(s['form_fail']['by'], ensure_ascii=False)}・上限で止まった {s['finish_length']}")
    say(f"語句の確かめで落ちた「はい」 {s['yes_demoted']['n']}/{s['yes_demoted']['of']}（{s['yes_demoted']['share']}）"
        f"{json.dumps(s['yes_demoted']['by'], ensure_ascii=False)}")
    say(f"出力 token 中央 {s['completion_tokens']['median']}・最大 {s['completion_tokens']['max']}／1 回の秒 中央 {s['seconds_per_call']['median']}・"
        f"最大 {s['seconds_per_call']['max']}／起動 {s['startup_seconds']} 秒・流した {s['run_seconds']} 秒・費用の見積もり {s['usd_est']} ドル")
    if s["kaoru_pa_estimate"]:
        e = s["kaoru_pa_estimate"]
        say(f"KAORU×PA {e['calls']} 回の見込み：{e['seconds_median']}〜{e['seconds_max']} 秒（起動を除く）・{e['usd_median']}〜{e['usd_max']} ドル")
    if res.get("aside"):
        _show_metrics(r, f"参考の組 {'・'.join(res['aside'])} を除いた数", say)
        _show_metrics(res["reference_all"], "全部の数", say)
    else:
        _show_metrics(r, "全部の数", say)
    nk, cf = r["need_kind"], r["condition_flag"]
    say(f"求めの種類（AI に聞いた {nk['asked']}）：答えのまま {nk['raw_hit']}・確かめの後 {nk['checked_hit']}／機械 {nk['machine_hit']}/{nk['machine']}")
    say(f"条件の印：答えのまま {cf['hit_model']}/{cf['of']}・確かめの後 {cf['hit_checked']}/{cf['of']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--gold", default=None, help="組の一覧（無ければ練習用 50 組）")
    ap.add_argument("--exclude", default="", help="外す id（, で区切る。stage4 は段階 4 の 11 組）")
    ap.add_argument("--aside", default=None, help="参考にする組（, で区切る。指定なしなら練習用は T006・T012・T045。none で無し）")
    ap.add_argument("--price", type=float, default=PRICE_DEFAULT)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    res = score(a.run, a.gold, exclude_ids(a.exclude), a.price, aside=aside_ids(a.aside, a.gold))
    show(res)
    if a.json:
        json.dump(res, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
