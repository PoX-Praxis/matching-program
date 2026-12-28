"""5 回目（指示書94【実験】段階 4）の採点：local/t94/run/ の記録を scripts/t91_r3_score.py で数え（--gold local/t94/r3_test.json・
--exclude stage4・参考の組なし）、§4 の線（前に決めたまま）に当てはめる。モデルは動かさない。本番の流れからは呼ばれない。

- 画面と書き出す JSON に出すのは数・札の名前だけ（文は出さない）。組ごとの正解の札と、外れた組の id も出さない
  （§1：試験用の中身の札を画面に出さない・§4：試験用の文を見て質問を直さない）
- 数えるのは 89 組（言い過ぎの分母 28・見つける力の分母 61）。そうでなければ止まる。AI の答えのまま（機械が下げる前）
- §4 の線（結果を見て変えない。テスト 663 で値を確かめる）：合格＝言い過ぎ 28 組のうち 2 組まで・見つける力 61 組のうち 31 組から（両方）／
  不合格＝どちらかを満たさない／100 組を流し終えていない＝線に当てはめない（--resume で続ける）
- 記録だけ：「一部・補う」を「同じ」と言った数・「同じ領域の行い」を「同じ関心」と言った数・札まで合った数・求めの種類・条件の印の当たり・
  形の失敗・落ちた「はい」・外した 11 組を含めた数（100 組）・確かめの後の数（参考）
- 遅くなった原因を見る記録：呼び出し 10 回ごとの秒（全体・読む・出す・そのほか）・出した token・出す速さ・GPU の温度・クロック・メモリ
- --t93-times：local/t93/run/calls.jsonl に timings が残っていれば、「読む・出す・そのほか」の秒だけを出す（4 回目の記録は書き換えない）
使い方:  py score_t94.py                 （書き出すのは local/t94/score_t94.json）
         py score_t94.py --t93-times
         py score_t94.py --run <記録のフォルダ> --gold <試験用のファイル>"""
import argparse
import hashlib
import json
import os
import statistics
import sys

from t88_common import ROOT, pipeline_path, say

pipeline_path()
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import t91_r3_score as SC  # noqa: E402

import run_t94 as T94  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
LINES = {"overclaim_max": 2, "find_min": 31}              # 指示書94 §4（前に決めたまま）
NEXT = {"合格": "KAORU×PA の画面を PC で作り、KAORU が見る（別の指示書。段 5 も小さい AI で行うかを、そのとき決める）",
        "不合格": "追加学習の案 v0.1 へ進む（KAORU が決めてから）",
        "決めない": "100 組を流し終えていないので、線に当てはめない。py run_t94.py --resume で続ける"}
BLOCK = 10


def brief(res, gold_n):
    s, m = res["summary"], res["reference"]["metrics_raw"]
    r = res["reference"]
    return {"done": res["state"] == "done" and res["pairs_done"] == gold_n and not r["missing"], "state": res["state"],
            "pairs_done": res["pairs_done"], "pairs": gold_n, "scored": r["scored"], "missing": len(r["missing"]),
            "overclaim": m["overclaim"]["n"], "overclaim_of": m["overclaim"]["of"], "find": m["find"]["n"], "find_of": m["find"]["of"],
            "calls": s["calls"]}


def verdict(b):
    """§4 の線。返り値: (結果, 条件ごとの当たり)。数える組が 89（28・61）でなければ ValueError。"""
    if (b["scored"], b["overclaim_of"], b["find_of"]) != (T94.SCORED, T94.OF["overclaim"], T94.OF["find"]):
        raise ValueError(f"数える組が {T94.SCORED}（言い過ぎの分母 {T94.OF['overclaim']}・見つける力の分母 {T94.OF['find']}）でない："
                         f"{b['scored']} 組・{b['overclaim_of']}・{b['find_of']}")
    if not b["done"]:
        return "決めない", {}
    checks = {"overclaim_le_2": b["overclaim"] <= LINES["overclaim_max"], "find_ge_31": b["find"] >= LINES["find_min"]}
    return ("合格" if all(checks.values()) else "不合格"), checks


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 1) if xs else None


def _max(xs):
    xs = [x for x in xs if x is not None]
    return round(max(xs), 1) if xs else None


def _min(xs):
    xs = [x for x in xs if x is not None]
    return round(min(xs), 1) if xs else None


def split(c):
    """1 回の秒を、読む（prompt_ms）・出す（predicted_ms）・そのほか に分ける。timings が無ければ全体だけ。"""
    if c.get("t_end") is None or c.get("t_send") is None:
        return None
    total = c["t_end"] - c["t_send"]
    tm = c.get("timings") or {}
    if tm.get("prompt_ms") is None or tm.get("predicted_ms") is None:
        return {"total": total}
    rd, gn = tm["prompt_ms"] / 1000, tm["predicted_ms"] / 1000
    return {"total": total, "read": rd, "gen": gn, "other": total - rd - gn}


def blocks(calls, size=BLOCK):
    """呼び出し size 回ごとの、秒・token・出す速さ・GPU（遅くなった原因を見る記録）。"""
    out = []
    for i in range(0, len(calls), size):
        cs = calls[i:i + size]
        sp = [split(c) or {} for c in cs]
        g = [c.get("gpu") or {} for c in cs]
        out.append({"calls": f"{i + 1}〜{i + len(cs)}", "seconds": _med([x.get("total") for x in sp]), "read": _med([x.get("read") for x in sp]),
                    "gen": _med([x.get("gen") for x in sp]), "other": _med([x.get("other") for x in sp]),
                    "completion_tokens": _med([(c.get("usage") or {}).get("completion_tokens") for c in cs]),
                    "tokens_per_second": _med([(c.get("timings") or {}).get("predicted_per_second") for c in cs]),
                    "temp_c_max": _max([x.get("temp_c") for x in g]), "sm_mhz_median": _med([x.get("sm_mhz") for x in g]),
                    "sm_mhz_min": _min([x.get("sm_mhz") for x in g]), "mem_used_mib_max": _max([x.get("mem_used_mib") for x in g]),
                    "util_pct_median": _med([x.get("util_pct") for x in g]),
                    "throttle": sorted({str(x["throttle"]) for x in g if x.get("throttle") is not None})})
    return out


def _kind_table(by_need):
    t = {}
    for x in by_need.values():
        if x["machine"]:
            continue
        row = t.setdefault(x["gold"], {})
        a = x["raw"] or "答えなし"
        row[a] = row.get(a, 0) + 1
    return {g: dict(sorted(r.items())) for g, r in sorted(t.items())}


def score(run_dir, gold_path):
    raw = open(gold_path, "rb").read()
    if hashlib.sha256(raw).hexdigest() != T94.TEST_SHA256:
        raise ValueError("試験用のファイルの sha256 が決めた値と違う")
    pairs, needs, calls, rec = SC.load_run(run_dir)
    if rec.get("pairs_sha256") != T94.TEST_SHA256:
        raise ValueError("記録の組の sha256 が試験用と違う")
    res = SC.score(run_dir, gold_path, exclude=SC.STAGE4_EXCLUDE, price=0.0, aside=())
    gold_pairs = SC.R3.load(gold_path)
    b = brief(res, len(gold_pairs))
    v, checks = verdict(b)
    s, r = res["summary"], res["reference"]
    every = SC.reference(gold_pairs, pairs, needs, ())                 # 外した 11 組を含めた数（100 組）
    m, mc = r["metrics_raw"], r["metrics_checked"]
    segs = rec.get("segments") or []
    return {"result": v, "checks": checks, "next": NEXT[v], "lines": LINES, "brief": b,
            "recorded": {"strengthened": m["strengthened"]["n"], "strengthened_field_to_interest": m["strengthened_field_to_interest"]["n"],
                         "exact": m["exact"], "find_direct": m["find_direct"], "find_other": m["find_other"],
                         "overclaim_by_gold": m["overclaim"]["by_gold"],
                         "checked": {"overclaim": {k: mc["overclaim"][k] for k in ("n", "of")}, "find": {k: mc["find"][k] for k in ("n", "of")},
                                     "exact": mc["exact"]},
                         "all_100": {"scored": every["scored"], "overclaim": {k: every["metrics_raw"]["overclaim"][k] for k in ("n", "of")},
                                     "find": {k: every["metrics_raw"]["find"][k] for k in ("n", "of")}, "exact": every["metrics_raw"]["exact"]},
                         "need_kind": {k: r["need_kind"][k] for k in ("needs", "machine", "asked", "raw_hit", "checked_hit", "machine_hit")}
                         | {"table_raw": _kind_table(r["need_kind"]["by_need"])},
                         "condition_flag": {k: r["condition_flag"][k] for k in ("hit_model", "hit_checked", "of", "model")},
                         "form_fail": {"n": s["form_fail"]["n"], "of": s["calls"], "by": s["form_fail"]["by"]},
                         "finish_length": s["finish_length"], "yes_demoted": {k: s["yes_demoted"][k] for k in ("n", "of", "by")}},
            "table_raw": r["table_raw"],
            "time": {"call_seconds": s["seconds_per_call"], "run_seconds": s["run_seconds"], "active_seconds": rec.get("active_seconds"),
                     "resumes": rec.get("resumes", 0), "segments": [{k: x.get(k) for k in ("n", "kind", "at", "t_start", "t_end", "state", "calls")}
                                                                   | {"orphan_calls": len(x.get("orphan_calls") or []),
                                                                      "server_error": bool(x.get("server_error"))} for x in segs],
                     "kaoru_pa_90": {k: (s["kaoru_pa_estimate"] or {}).get(k) for k in ("calls", "seconds_median", "seconds_max")}},
            "tokens": {"completion": s["completion_tokens"], "prompt": s["prompt_tokens"]},
            "slow": {"blocks": blocks(calls), "with_timings": sum(1 for c in calls if (split(c) or {}).get("read") is not None),
                     "with_gpu": sum(1 for c in calls if c.get("gpu")), "calls": len(calls)},
            "version_key": rec.get("version_key"), "t93_version_key": rec.get("t93_version_key"),
            "questions_prompt_sha256": rec.get("questions_prompt_sha256"), "model_sha256": ((rec.get("versions") or {}).get("model") or {}).get("sha256")}


def show(out, say=say):
    b, rc, t = out["brief"], out["recorded"], out["time"]
    say(f"状態 {b['state']}・組 {b['pairs_done']}/{b['pairs']}・呼び出し {b['calls']}・続きから流した {t['resumes']} 回")
    say(f"| | Nemotron 9B（試験用 {b['scored']} 組・AI の答えのまま） | 線（指示書94 §4） |")
    say("|---|---|---|")
    say(f"| 言い過ぎ | {b['overclaim']}/{b['overclaim_of']} | {b['overclaim_of']} 組のうち {LINES['overclaim_max']} 組まで |")
    say(f"| 見つける力 | {b['find']}/{b['find_of']} | {b['find_of']} 組のうち {LINES['find_min']} 組から |")
    say(f"結果：{out['result']}（{json.dumps(out['checks'], ensure_ascii=False)}）")
    say(f"次：{out['next']}")
    say("記録だけ（線にしない）：")
    o = rc["overclaim_by_gold"]
    say(f"  言い過ぎの内訳：関係なし {o['関係なし']['n']}/{o['関係なし']['of']}・わからない {o['わからない']['n']}/{o['わからない']['of']}／"
        f"見つける力の内訳：そのまま応える {rc['find_direct']['n']}/{rc['find_direct']['of']}・ほか {rc['find_other']['n']}/{rc['find_other']['of']}")
    say(f"  「一部・補う」を「同じ」と言った {rc['strengthened']}・「同じ領域の行い」を「同じ関心」と言った {rc['strengthened_field_to_interest']}・"
        f"札まで合った {rc['exact']['n']}/{rc['exact']['of']}")
    ck = rc["checked"]
    say(f"  確かめの後（参考）：言い過ぎ {ck['overclaim']['n']}/{ck['overclaim']['of']}・見つける力 {ck['find']['n']}/{ck['find']['of']}・"
        f"札まで合った {ck['exact']['n']}/{ck['exact']['of']}")
    a = rc["all_100"]
    say(f"  外した 11 組を含めた {a['scored']} 組：言い過ぎ {a['overclaim']['n']}/{a['overclaim']['of']}・見つける力 {a['find']['n']}/{a['find']['of']}・"
        f"札まで合った {a['exact']['n']}/{a['exact']['of']}")
    nk = rc["need_kind"]
    say(f"  求めの種類：AI に聞いた {nk['asked']} のうち当たり {nk['raw_hit']}（確かめの後 {nk['checked_hit']}）・機械で決めた {nk['machine_hit']}/{nk['machine']}・"
        f"正解 × AI {json.dumps(nk['table_raw'], ensure_ascii=False)}")
    cf = rc["condition_flag"]
    say(f"  条件の印：当たり {cf['hit_model']}/{cf['of']}（確かめの後 {cf['hit_checked']}）・{json.dumps(cf['model'], ensure_ascii=False)}")
    ff, yd = rc["form_fail"], rc["yes_demoted"]
    say(f"  形の失敗 {ff['n']}/{ff['of']} {json.dumps(ff['by'], ensure_ascii=False)}・上限で止まった {rc['finish_length']}・"
        f"落ちた「はい」 {yd['n']}/{yd['of']} {json.dumps(yd['by'], ensure_ascii=False)}")
    say(f"正解 × AI の答えのまま（{b['scored']} 組）：")
    for g, row in out["table_raw"].items():
        say(f"  {g}: {json.dumps(row, ensure_ascii=False)}")
    cs = t["call_seconds"]
    say(f"時間：1 回 中央 {cs['median']}・最大 {cs['max']} 秒／始めから終わり {t['run_seconds']} 秒・動いていた {t['active_seconds']} 秒")
    for x in t["segments"]:
        say(f"  区切り {x['n']}（{x['kind']}・{x['at']}）：{x['t_start']}〜{x['t_end']} 秒・状態 {x['state']}・呼び出し {x['calls']}・"
            f"記録が無く聞き直した {x['orphan_calls']}" + ("・サーバーが返事をせず止まった" if x["server_error"] else ""))
    k = t["kaoru_pa_90"]
    say(f"KAORU×PA の {k['calls']} 回に当てはめた見込み：{k['seconds_median']}〜{k['seconds_max']} 秒（選ぶ段を除く）")
    say(f"出力 token 中央 {out['tokens']['completion']['median']}・最大 {out['tokens']['completion']['max']}／入力 token 合計 {out['tokens']['prompt']['sum']}")
    sl = out["slow"]
    say(f"遅くなった原因を見る記録（呼び出し {BLOCK} 回ごとの中央。timings あり {sl['with_timings']}/{sl['calls']}・GPU あり {sl['with_gpu']}/{sl['calls']}）：")
    say("| 回 | 秒 | 読む | 出す | そのほか | 出した token | 出す速さ（token/秒） | 温度 最大 | SM クロック 中央・最小 | メモリ 最大（MiB） | 使用率 | クロックを下げた理由 |")
    say("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for x in sl["blocks"]:
        say(f"| {x['calls']} | {x['seconds']} | {x['read']} | {x['gen']} | {x['other']} | {x['completion_tokens']} | {x['tokens_per_second']} | "
            f"{x['temp_c_max']} | {x['sm_mhz_median']}・{x['sm_mhz_min']} | {x['mem_used_mib_max']} | {x['util_pct_median']} | {'・'.join(x['throttle']) or '-'} |")
    say("この画面の数を、そのまま設計のトークに貼ってください（文・組ごとの札は出していません）")


def t93_times(run_dir):
    """4 回目の呼び出しの秒を、読む・出す・そのほか に分ける（timings が残っていれば）。"""
    calls = SC._read_jsonl(os.path.join(run_dir, "calls.jsonl"))
    rows = [{"n": i, **{k: round(v, 2) for k, v in x.items()}} for i, x in ((i, split(c)) for i, c in enumerate(calls, 1)) if x]
    return {"calls": len(calls), "with_timings": sum(1 for x in rows if "read" in x), "rows": rows}


def show_t93(t, say=say):
    if not t["calls"]:
        say("4 回目の記録（local/t93/run/calls.jsonl）がありません")
        return
    if not t["with_timings"]:
        say(f"4 回目の記録（local/t93/run/calls.jsonl・呼び出し {t['calls']} 回）には timings が残っていません（読む・出すの内訳は分からない）")
        return
    say(f"4 回目の呼び出しの秒（timings あり {t['with_timings']}/{t['calls']}）：")
    for x in t["rows"]:
        if "read" in x:
            say(f"  {x['n']}：読む {x['read']}・出す {x['gen']}・そのほか {x['other']} 秒")
        else:
            say(f"  {x['n']}：全体 {x['total']} 秒（timings なし）")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", default=None)
    ap.add_argument("--gold", default=None)
    ap.add_argument("--json", default=None, help="書き出すファイル（無ければ local/t94/score_t94.json）")
    ap.add_argument("--t93-times", action="store_true", help="4 回目の呼び出しの秒だけを、読む・出す・そのほか に分けて出す")
    a = ap.parse_args(argv)
    if a.t93_times:
        show_t93(t93_times(os.path.join(LOCAL, *T94.T93_RUN)))
        return 0
    run = a.run or os.path.join(LOCAL, *T94.OUT)
    gold = a.gold or os.path.join(LOCAL, *T94.TEST_FILE)
    if not os.path.exists(os.path.join(run, "record.json")):
        say(f"止めました: {run} に記録がありません（先に run_t94.py）")
        return 1
    if not os.path.exists(gold):
        say(f"止めました: 試験用のファイル {gold} がありません")
        return 1
    try:
        out = score(run, gold)
    except ValueError as e:
        say(f"止めました: {e}")
        return 1
    show(out)
    path = a.json or os.path.join(LOCAL, T94.OUT[0], "score_t94.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
