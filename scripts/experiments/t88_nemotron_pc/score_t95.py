"""6 回目（指示書95）の採点：local/t95/run/ の記録を、§7 の決め方（流す前に固定。結果を見て変えない）に当てはめる。
モデルは動かさない（費用 0）。本番の流れからは呼ばれない。出すのは数・id・札の名前だけ（文は出さない）。試験用（local/t94/）は読まない。

- 数えるのは、参考の 3 組（T006・T012・T045）を除いた 47 組。「AI の答えのまま」＝語句の確かめで下げる前の札（label_model）。
  §2〜§4 の機械の決まり（M1〜M4・判定表の直し・R）は入れる。指示書93・94 の数え方と違うので、決まりを入れない札
  （label_model_norules）と、R の前の札（label_model_pre_r）の数も並べる
- §7 の決め方（テスト 668 で値を確かめる）
  - 調整はうまくいった：言い過ぎ 2/17 まで・見つける力 22/30 から・形の失敗 1 割以下（すべて）
  - R を使う：札まで合った数が R の前より減らない・かつ、正解が 同じ の組を R で 一部 に下げたのが 9 組のうち 2 組まで
  - 遅さが直った：最後の 10 回の中央（1 回の秒）が、はじめの 10 回の中央の 2 倍以内
  - 50 組を流し終えていない（止まった）ときは、どれも当てはめない（決めない）
- 細かいところ（指示書に無いので、こう決めた。報告 95 に書く）
  - 形の失敗の分母は、答えを記録した呼び出し（求め・組・R）。サーバーが返事をせずに聞き直した呼び出しは入れない（指示書94 と同じ）
  - 1 回の秒は、calls.jsonl の並び（続きから流したときも、そのまま）で、誤り（サーバーが返事をしない）の呼び出しを除いて並べる
- --reread-t93（費用 0 の確かめ・指示書95 §6 の 4）：local/t93/run/ の練習用の答え（4 回目の記録。書き換えない）に、§2・§3 だけを
  当て直す（R は 4 回目に聞いていないので当てない）。指示書の表の値（Claude が KAORU の貼った答えで計算した）と並べる
使い方:  py score_t95.py                 （書き出すのは local/t95/score_t95.json）
         py score_t95.py --reread-t93    （書き出すのは local/t95/reread_t93.json）
         py score_t95.py --run <記録のフォルダ>"""
import argparse
import json
import os
import statistics
import sys

from t88_common import ROOT, pipeline_path, say

pipeline_path()
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import t91_r3_score as SC  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from score_t94 import blocks, split  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
RUN = ("t95", "run")
T93_RUN = ("t93", "run")                                   # 読むだけ（書き換えない）
ASIDE = SC.PRACTICE_ASIDE
PAIRS, SCORED = 50, 47
OF = {"overclaim": 17, "find": 30, "same": 9}              # 47 組の分母（言い過ぎ・見つける力・正解が 同じ）
LINES = {"overclaim_max": 2, "find_min": 22, "form_fail_max": 0.1,       # 指示書95 §7（流す前に固定）
         "r_same_to_partial_max": 2, "slow_ratio_max": 2.0, "slow_n": 10}
NEXT = {"うまくいった": "新しい組（r4）で本試験を 1 回（別の指示書。KAORU が決める）",
        "うまくいかなかった": "もう一度調整せずに止まる。どうするかは KAORU が決める",
        "決めない": "50 組を流し終えていないので、§7 に当てはめない（KAORU と Claude が見る）"}
LABELS = (("norules", "label_model_norules", "決まりを入れない（指示書93 の数え方）"),
          ("pre_r", "label_model_pre_r", "§2・§3 の後・R の前"),
          ("post", "label_model", "R の後（§7 で数える）"))
# 費用 0 の確かめ（指示書95 §6 の 4 の表。Claude が KAORU の貼った答えで計算した値）
REREAD_WANT = {"before": {"overclaim": 2, "overclaim_ids": ["T009", "T030"], "find": 24, "exact": 30, "strengthened": 4},
               "after": {"overclaim": 1, "overclaim_ids": ["T030"], "find": 24, "exact": 36, "strengthened": 2,
                         "strengthened_ids": ["T022", "T024"]}}


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def _gold():
    return {g["id"]: g for g in R3.load() if g["id"] not in ASIDE}


def metrics(gold, pairs, field):
    """47 組の数（言い過ぎ・見つける力・札まで合った・一部・補うを同じ）。field: どの札で数えるか。"""
    by_id = {p["id"]: p for p in pairs}
    got = {i: SC.JA.get((by_id.get(i) or {}).get(field)) for i in gold}
    m = SC._metrics({i: g["label"] for i, g in gold.items()}, got)
    return {"overclaim": m["overclaim"]["n"], "overclaim_of": m["overclaim"]["of"], "overclaim_ids": m["overclaim"]["ids"],
            "find": m["find"]["n"], "find_of": m["find"]["of"], "exact": m["exact"]["n"], "exact_of": m["exact"]["of"],
            "strengthened": m["strengthened"]["n"], "strengthened_ids": m["strengthened"]["ids"]}


def form_fails(pairs, needs):
    """形の失敗（答えを記録した求め・組・R の呼び出しが分母）。"""
    rs = [p["r"] for p in pairs if (p.get("r") or {}).get("asked")]
    rows = list(needs.values()) + [p for p in pairs if p.get("asked")] + rs
    by = {}
    for r in rows:
        if r.get("fail"):
            by[r["fail"]] = by.get(r["fail"], 0) + 1
    n = sum(by.values())
    return {"n": n, "of": len(rows), "share": round(n / len(rows), 4) if rows else None, "by": dict(sorted(by.items())),
            "need": len(needs), "pair": sum(1 for p in pairs if p.get("asked")), "r": len(rs)}


def r_stats(gold, pairs):
    """R の記録：聞いた組・答え・正解が 同じ の組を 一部 に下げた数（9 組のうち）・語句の確かめ。"""
    by_id = {p["id"]: p for p in pairs}
    asked = [p for p in pairs if p.get("r") and p["id"] in gold]
    answers = {}
    for p in asked:
        a = p["r"]["answer"] or "形の失敗"
        answers[a] = answers.get(a, 0) + 1
    down = [i for i, g in gold.items() if g["label"] == "同じ" and (by_id.get(i) or {}).get("label_model_pre_r") == "same_kind"
            and (by_id.get(i) or {}).get("label_model") == "partial"]
    fixed = [i for i, g in gold.items() if g["label"] == "一部" and (by_id.get(i) or {}).get("label_model_pre_r") == "same_kind"
             and (by_id.get(i) or {}).get("label_model") == "partial"]
    return {"asked": len(asked), "asked_all": sum(1 for p in pairs if p.get("r")), "answers": dict(sorted(answers.items())),
            "same_to_partial": len(down), "same_to_partial_ids": sorted(down), "same_of": sum(1 for g in gold.values() if g["label"] == "同じ"),
            "partial_fixed": len(fixed), "partial_fixed_ids": sorted(fixed),
            "quote_fails": sum(1 for p in asked if p["r"].get("quote_fail"))}


def slow(calls, n=LINES["slow_n"]):
    """はじめの n 回と最後の n 回の、1 回の秒の中央（誤りの呼び出しを除く）。"""
    ok = [c for c in calls if not c.get("error") and c.get("t_end") is not None and c.get("t_send") is not None]
    secs = [c["t_end"] - c["t_send"] for c in ok]
    if len(secs) < 2 * n:
        return {"calls": len(secs), "first": None, "last": None, "ratio": None, "fixed": None}
    first, last = _med(secs[:n]), _med(secs[-n:])
    ratio = round(last / first, 2) if first else None
    return {"calls": len(secs), "first": first, "last": last, "ratio": ratio,
            "fixed": None if ratio is None else ratio <= LINES["slow_ratio_max"],
            "first_read": _med([(split(c) or {}).get("read") for c in ok[:n]]), "last_read": _med([(split(c) or {}).get("read") for c in ok[-n:]]),
            "first_gen": _med([(split(c) or {}).get("gen") for c in ok[:n]]), "last_gen": _med([(split(c) or {}).get("gen") for c in ok[-n:]])}


def memory(calls, rec):
    """入れ物の主メモリ・ディスクの書き込み（docker stats の記録から）。"""
    ms = [c["mem"] for c in calls if c.get("mem")]
    segs = rec.get("segments") or []
    used = [m.get("mem_used_mib") for m in ms if m.get("mem_used_mib") is not None]
    return {"samples": len(ms), "first": (ms[0].get("mem_usage") if ms else None), "last": (ms[-1].get("mem_usage") if ms else None),
            "max_mib": max(used) if used else None, "disk_write_last": (ms[-1].get("block_io") if ms else None),
            "end": [(s.get("mem_end") or {}).get("mem_usage") for s in segs]}


def verdict(b):
    """§7。b: brief。返り値: {"tune", "r", "slow"} と条件ごとの当たり。"""
    if not b["done"]:
        return {"tune": "決めない", "r": "決めない", "slow": "決めない"}, {}
    if (b["post"]["overclaim_of"], b["post"]["find_of"], b["r"]["same_of"]) != (OF["overclaim"], OF["find"], OF["same"]):
        raise ValueError("数える組が 47 組（言い過ぎ 17・見つける力 30・同じ 9）でない")
    p, f = b["post"], b["form_fail"]
    checks = {"overclaim_le_2": p["overclaim"] <= LINES["overclaim_max"], "find_ge_22": p["find"] >= LINES["find_min"],
              "form_fail_le_10pct": f["share"] is not None and f["share"] <= LINES["form_fail_max"],
              "exact_not_less_than_pre_r": p["exact"] >= b["pre_r"]["exact"],
              "same_to_partial_le_2": b["r"]["same_to_partial"] <= LINES["r_same_to_partial_max"],
              "slow_last_le_2x_first": bool(b["slow"]["fixed"])}
    tune = "うまくいった" if all(checks[k] for k in ("overclaim_le_2", "find_ge_22", "form_fail_le_10pct")) else "うまくいかなかった"
    r = "使う" if checks["exact_not_less_than_pre_r"] and checks["same_to_partial_le_2"] else "使わない"
    sl = "直った" if checks["slow_last_le_2x_first"] else ("決めない" if b["slow"]["fixed"] is None else "直っていない")
    return {"tune": tune, "r": r, "slow": sl}, checks


def score(run_dir):
    pairs, needs, calls, rec = SC.load_run(run_dir)
    gold = _gold()
    b = {"state": rec.get("state"), "pairs_done": len(pairs), "done": rec.get("state") == "done" and len(pairs) == PAIRS,
         "scored": len(gold), "form_fail": form_fails(pairs, needs), "r": r_stats(gold, pairs), "slow": slow(calls)}
    for name, field, _ in LABELS:
        b[name] = metrics(gold, pairs, field)
    b["checked"] = metrics(gold, pairs, "label")
    v, checks = verdict(b)
    by_id = {p["id"]: p for p in pairs}
    ruled = {}
    for p in pairs:
        for q, x in (p.get("ruled") or {}).items():
            for rule in x["rules"]:
                ruled[rule] = ruled.get(rule, 0) + 1
    changed = [{"id": i, "norules": SC.JA.get(by_id[i].get("label_model_norules")), "pre_r": SC.JA.get(by_id[i].get("label_model_pre_r")),
                "post": SC.JA.get(by_id[i].get("label_model")), "gold": gold[i]["label"],
                "rules": sorted({r for x in (by_id[i].get("ruled") or {}).values() for r in x["rules"]}
                                | ({"§3"} if by_id[i].get("table_fix_model") else set()) | ({"R"} if by_id[i].get("reason_model") == "R" else set()))}
               for i in sorted(gold) if i in by_id and len({by_id[i].get("label_model_norules"), by_id[i].get("label_model_pre_r"),
                                                             by_id[i].get("label_model")}) > 1]
    got = {i: SC.JA.get((by_id.get(i) or {}).get("label_model")) for i in gold}
    return {"result": v, "checks": checks, "next": NEXT[v["tune"]], "lines": LINES, "brief": b,
            "ruled": dict(sorted(ruled.items())), "changed": changed,
            "table_raw": SC._table({i: g["label"] for i, g in gold.items()}, got),
            "time": {"blocks": blocks(calls), "active_seconds": rec.get("active_seconds"), "resumes": rec.get("resumes", 0),
                     "segments": [{k: x.get(k) for k in ("n", "kind", "at", "state", "calls")} | {"server_error": bool(x.get("server_error"))}
                                  for x in rec.get("segments") or []]},
            "memory": memory(calls, rec), "version_key": rec.get("version_key"),
            "questions_prompt_sha256": rec.get("questions_prompt_sha256"), "rules": rec.get("rules")}


def _row(name, key, b, fmt):
    return f"| {name} | " + " | ".join(fmt(b[k][key] if not isinstance(key, tuple) else tuple(b[k][x] for x in key)) for k, _, _ in LABELS) + " |"


def show(out, say=say):
    b = out["brief"]
    say(f"状態 {b['state']}・組 {b['pairs_done']}/{PAIRS}・規則 {out['rules']}")
    say("| 47 組（AI の答えのまま） | 決まりを入れない | R の前 | R の後（§7） |")
    say("|---|---|---|---|")
    say(_row("言い過ぎ", ("overclaim", "overclaim_of"), b, lambda x: f"{x[0]}/{x[1]}"))
    say(_row("見つける力", ("find", "find_of"), b, lambda x: f"{x[0]}/{x[1]}"))
    say(_row("札まで合った", ("exact", "exact_of"), b, lambda x: f"{x[0]}/{x[1]}"))
    say(_row("一部・補うを 同じ", "strengthened", b, str))
    f, r, s = b["form_fail"], b["r"], b["slow"]
    say(f"形の失敗 {f['n']}/{f['of']}（求め {f['need']}・組 {f['pair']}・R {f['r']}）{json.dumps(f['by'], ensure_ascii=False)}")
    say(f"R：聞いた組 {r['asked']}（47 組の中）・答え {json.dumps(r['answers'], ensure_ascii=False)}・正解が 同じ の組を 一部 に下げた "
        f"{r['same_to_partial']}/{r['same_of']}" + (f"（{'・'.join(r['same_to_partial_ids'])}）" if r["same_to_partial_ids"] else "")
        + f"・正解が 一部 の組を直した {r['partial_fixed']}" + (f"（{'・'.join(r['partial_fixed_ids'])}）" if r["partial_fixed_ids"] else "")
        + f"・写した語句が求めの文に無い {r['quote_fails']}")
    say(f"遅さ：はじめの 10 回の中央 {s['first']} 秒・最後の 10 回の中央 {s['last']} 秒（{s['ratio']} 倍）")
    v = out["result"]
    say(f"結果：調整は {v['tune']}・R を {v['r']}・遅さが {v['slow']}（{json.dumps(out['checks'], ensure_ascii=False)}）")
    say(f"次：{out['next']}")
    say(f"言い過ぎの id（R の後）：{'・'.join(b['post']['overclaim_ids']) or 'なし'}／一部・補うを 同じ：{'・'.join(b['post']['strengthened_ids']) or 'なし'}")
    say(f"参考・語句の確かめの後（R の後）：言い過ぎ {b['checked']['overclaim']}/{b['checked']['overclaim_of']}・見つける力 "
        f"{b['checked']['find']}/{b['checked']['find_of']}・札まで合った {b['checked']['exact']}/{b['checked']['exact_of']}")
    say(f"機械の決まりで変えた答え {json.dumps(out['ruled'], ensure_ascii=False)}")
    say("札が変わった組（決まりを入れない → R の前 → R の後・正解・当てた決まり）：")
    for x in out["changed"]:
        say(f"  {x['id']}：{x['norules']} → {x['pre_r']} → {x['post']}（正解 {x['gold']}・{'・'.join(x['rules']) or '—'}）")
    say("正解 × AI の答えのまま（R の後・47 組）：")
    for g, row in out["table_raw"].items():
        say(f"  {g}: {json.dumps(row, ensure_ascii=False)}")
    m = out["memory"]
    say(f"入れ物の主メモリ：はじめ {m['first']}・最後 {m['last']}・最大 {m['max_mib']} MiB・ディスクの読み書き（最後） {m['disk_write_last']}"
        f"（記録 {m['samples']} 回）")
    t = out["time"]
    say(f"続きから流した {t['resumes']} 回・流した時間の合計 {t['active_seconds']} 秒")
    say("| 呼び出し | 1 回の秒（中央） | 読む | 出す | 出力 token | GPU ℃（最大） | GPU MHz（最小） |")
    say("|---|---|---|---|---|---|---|")
    for x in t["blocks"]:
        say(f"| {x['calls']} | {x['seconds']} | {x['read']} | {x['gen']} | {x['completion_tokens']} | {x['temp_c_max']} | {x['sm_mhz_min']} |")
    say("この画面の数を、そのまま設計のトークに貼ってください（文は出していません）")


def reread_t93(run_dir):
    """4 回目の練習用の答えに、§2・§3 だけを当て直す（費用 0）。返り値: 前と後の数・指示書の値と同じか・札が変わった組（id と札の名前だけ）。"""
    pairs, needs, calls, rec = SC.load_run(run_dir)
    allg = {g["id"]: g for g in R3.load()}
    gold = {i: g for i, g in allg.items() if i not in ASIDE}
    after, changed, table_diff = [], [], 0
    for p in pairs:
        g = allg.get(p["id"])
        q = dict(p)
        if g is not None and p.get("asked") and not p.get("fail") and p.get("kind_raw") in QS.KIND_Q:
            raw = {k: p["answers"][k] for k in QS.KIND_Q[p["kind_raw"]]}
            table_diff += int(QS.decide(p["kind_raw"], raw)[0] != p["label_model"])      # 4 回目の判定表で、記録の札が出るか
            adj, ruled = QS.machine_rules(p["kind_raw"], raw, g["need"], g["offer"], g.get("offer_field") == "関心")
            new = QS.decide95(p["kind_raw"], adj)[0]
            fix = QS.decide(p["kind_raw"], adj)[0] != new
            q["label_model"] = new
            if new != p["label_model"] and p["id"] in gold:
                changed.append({"id": p["id"], "before": SC.JA[p["label_model"]], "after": SC.JA[new], "gold": gold[p["id"]]["label"],
                                "rules": sorted({r for x in ruled.values() for r in x["rules"]} | ({"§3"} if fix else set()))})
        after.append(q)
    out = {"state": rec.get("state"), "pairs_done": len(pairs), "version_key": rec.get("version_key"),
           "table_diff": table_diff, "before": metrics(gold, pairs, "label_model"), "after": metrics(gold, after, "label_model"),
           "changed": changed, "want": REREAD_WANT}
    keys = ("overclaim", "find", "exact", "strengthened")
    out["same_as_instruction"] = {
        "before": all(out["before"][k] == REREAD_WANT["before"][k] for k in keys)
        and out["before"]["overclaim_ids"] == REREAD_WANT["before"]["overclaim_ids"],
        "after": all(out["after"][k] == REREAD_WANT["after"][k] for k in keys)
        and out["after"]["overclaim_ids"] == REREAD_WANT["after"]["overclaim_ids"]
        and out["after"]["strengthened_ids"] == REREAD_WANT["after"]["strengthened_ids"]}
    return out


def show_reread(r, say=say):
    b, a, w = r["before"], r["after"], r["want"]
    say(f"4 回目の記録（状態 {r['state']}・組 {r['pairs_done']}）に §2・§3 だけを当て直しました（R は当てない・AI には何も聞いていない）")
    say("| 47 組 | 前 | §2・§3 の後 | 指示書の値（前 → 後） |")
    say("|---|---|---|---|")
    ids = (lambda x: f"（{'・'.join(x)}）" if x else "")
    say(f"| 言い過ぎ | {b['overclaim']}/{b['overclaim_of']}{ids(b['overclaim_ids'])} | {a['overclaim']}/{a['overclaim_of']}{ids(a['overclaim_ids'])} | "
        f"{w['before']['overclaim']}{ids(w['before']['overclaim_ids'])} → {w['after']['overclaim']}{ids(w['after']['overclaim_ids'])} |")
    say(f"| 見つける力 | {b['find']}/{b['find_of']} | {a['find']}/{a['find_of']} | {w['before']['find']} → {w['after']['find']} |")
    say(f"| 札まで合った | {b['exact']} | {a['exact']} | {w['before']['exact']} → {w['after']['exact']} |")
    say(f"| 「一部・補う」を「同じ」 | {b['strengthened']}{ids(b['strengthened_ids'])} | {a['strengthened']}{ids(a['strengthened_ids'])} | "
        f"{w['before']['strengthened']} → {w['after']['strengthened']}{ids(w['after']['strengthened_ids'])} |")
    say("札が変わった組：" + ("・".join(f"{x['id']}（{x['before']}→{x['after']}・正解 {x['gold']}・{'・'.join(x['rules'])}）" for x in r["changed"]) or "なし"))
    if r["table_diff"]:
        say(f"注意：4 回目の判定表で、記録の札が出ない組が {r['table_diff']} あります")
    s = r["same_as_instruction"]
    if s["before"] and s["after"]:
        say("指示書の値と同じでした")
    else:
        say(f"指示書の値と違います（前 {'同じ' if s['before'] else '違う'}・後 {'同じ' if s['after'] else '違う'}）。"
            "6 回目を流す前に、この画面を Claude に伝えてください")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--reread-t93", action="store_true")
    a = ap.parse_args(argv)
    if a.reread_t93:
        run = a.run or os.path.join(LOCAL, *T93_RUN)
        if not os.path.exists(os.path.join(run, "record.json")):
            say(f"止めました: 4 回目の記録 {os.path.relpath(run, ROOT)} がありません")
            return 1
        r = reread_t93(run)
        show_reread(r)
        path = a.json or os.path.join(LOCAL, RUN[0], "reread_t93.json")
    else:
        run = a.run or os.path.join(LOCAL, *RUN)
        if not os.path.exists(os.path.join(run, "record.json")):
            say(f"止めました: {os.path.relpath(run, ROOT)} に記録がありません（先に run_t95.py）")
            return 1
        r = score(run)
        show(r)
        path = a.json or os.path.join(LOCAL, RUN[0], "score_t95.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(r, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
