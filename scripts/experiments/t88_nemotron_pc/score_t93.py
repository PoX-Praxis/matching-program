"""4 回目（指示書93）の採点：local/t93/run/ の記録を scripts/t91_r3_score.py で数え、§3 の線（流す前に固定）に当てはめ、
120b の 1 回目の数と並べて出す。モデルは動かさない。本番の流れからは呼ばれない。出すのは数・id・札の名前だけ（文は出さない）。

- 数えるのは、参考の 3 組（T006・T012・T045）を除いた 47 組。AI の答えのまま（metrics_raw）。全部の 50 組の数も参考に出す
- §3 の線（結果を見て変えない。テスト 658 で値を確かめる）
  - 届いた：形の失敗 1 割以下・落ちた「はい」2 割以下・言い過ぎ 2/17 まで・見つける力 15/30 から（すべて）
  - 惜しい：届いたではないが、形の失敗 1 割以下・言い過ぎ 5/17 まで・見つける力 12/30 から（すべて）
  - 大きく届かない：それ以外
- 細かいところ（指示書に無いので、こう決めた。報告 93 に書く）
  - 形の失敗の割合は送った回数が分母。落ちた「はい」は、「はい」が 1 つも無ければ 0 割とみる（下見の 1 回目の数え方と同じ）
  - 50 組を流し終えていない（止まった）ときは、線に当てはめない（「決めない」と出す）
- §4：1 組あたりの時間（組の質問 1 回の秒の中央・最大）と全体の時間・KAORU×PA の 90 回に当てはめた見込み・求めの種類の当たり・
  条件の印の当たり・正解 × AI の答えの表・外れた id
使い方:  py score_t93.py                       （書き出すのは local/t93/score_t93.json。数・id・札の名前だけ）
         py score_t93.py --run <記録のフォルダ>"""
import argparse
import json
import os
import statistics
import sys

from t88_common import ROOT, pipeline_path, say

pipeline_path()
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import t91_r3_score as SC  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
RUN = ("t93", "run")
ASIDE = ("T006", "T012", "T045")
PAIRS = 50
LINES = {"届いた": {"form_fail_max": 0.1, "yes_demoted_max": 0.2, "overclaim_max": 2, "find_min": 15},
         "惜しい": {"form_fail_max": 0.1, "overclaim_max": 5, "find_min": 12}}
OF = {"overclaim": 17, "find": 30}
REF_120B = {"note": "120b の 1 回目（質問 v0.1・47 組）。質問の版が違うので、目安として並べる",
            "overclaim": {"n": 4, "of": 17}, "find": {"n": 26, "of": 30}, "form_fail": {"n": 0, "of": 54}, "yes_demoted": {"n": 0, "of": 69}}
NEXT = {"届いた": "同じ AI・同じ設定で、試験用 89 組を 1 回（KAORU の許可の後）",
        "惜しい": "外れ方を見て、別の 8〜9B の AI を同じ練習用で試すかを KAORU が決める",
        "大きく届かない": "小さい AI の力を足す道か、少し大きい AI かを KAORU と考える",
        "決めない": "50 組を流し終えていないので、線に当てはめない（KAORU と Claude が見る）"}


def brief(res):
    s, m = res["summary"], res["reference"]["metrics_raw"]
    yes = s["yes_demoted"]
    return {"done": res["state"] == "done" and res["pairs_done"] == PAIRS, "state": res["state"], "pairs_done": res["pairs_done"],
            "scored": res["reference"]["scored"], "form_fail": s["form_fail"]["n"], "calls": s["calls"],
            "form_fail_share": s["form_fail"]["share"] if s["calls"] else None,
            "yes_demoted": yes["n"], "yes": yes["of"], "yes_demoted_share": yes["share"] if yes["of"] else 0.0,
            "overclaim": m["overclaim"]["n"], "overclaim_of": m["overclaim"]["of"], "find": m["find"]["n"], "find_of": m["find"]["of"]}


def verdict(b):
    """§3 の線。返り値: (結果, 条件ごとの当たり)。"""
    if not b["done"]:
        return "決めない", {}
    if (b["overclaim_of"], b["find_of"]) != (OF["overclaim"], OF["find"]):
        raise ValueError("数える組が 47 組（言い過ぎ 17・見つける力 30）でない")
    ff = b["form_fail_share"] is not None and b["form_fail_share"] <= LINES["届いた"]["form_fail_max"]
    reach = {"form_fail_le_10pct": ff, "yes_demoted_le_20pct": b["yes_demoted_share"] <= LINES["届いた"]["yes_demoted_max"],
             "overclaim_le_2": b["overclaim"] <= LINES["届いた"]["overclaim_max"], "find_ge_15": b["find"] >= LINES["届いた"]["find_min"]}
    if all(reach.values()):
        return "届いた", reach
    close = {"form_fail_le_10pct": ff, "overclaim_le_5": b["overclaim"] <= LINES["惜しい"]["overclaim_max"],
             "find_ge_12": b["find"] >= LINES["惜しい"]["find_min"]}
    return ("惜しい" if all(close.values()) else "大きく届かない"), {**reach, **close}


def _secs(calls, suffix):
    xs = [c["t_end"] - c["t_send"] for c in calls if str(c.get("call", "")).endswith(suffix) and c.get("t_end") is not None
          and c.get("t_send") is not None]
    return {"median": round(statistics.median(xs), 1) if xs else None, "max": round(max(xs), 1) if xs else None, "n": len(xs)}


def misses(res, run_dir):
    """47 組で、AI の答えのままの札が正解と違う組（id と札の名前だけ）。"""
    pairs, _, _, _ = SC.load_run(run_dir)
    by_id = {p["id"]: p for p in pairs}
    gold = {g["id"]: g["label"] for g in SC.R3.load() if g["id"] not in ASIDE}
    out = {"overclaim": [], "missed": [], "other": []}
    for i, g in sorted(gold.items()):
        a = SC.JA.get((by_id.get(i) or {}).get("label_model")) or "答えなし"
        if a == g:
            continue
        row = {"id": i, "gold": g, "ai": a}
        if g in SC.NOT_RELATED and a in SC.RELATED:
            out["overclaim"].append(row)
        elif g in SC.RELATED and a not in SC.RELATED:
            out["missed"].append(row)
        else:
            out["other"].append(row)
    return out


def score(run_dir):
    res = SC.score(run_dir, aside=ASIDE, price=0.0)
    b = brief(res)
    v, checks = verdict(b)
    _, _, calls, rec = SC.load_run(run_dir)
    s = res["summary"]
    return {"result": v, "checks": checks, "next": NEXT[v], "brief": b, "ref_120b": REF_120B,
            "time": {"pair_call_seconds": _secs(calls, ".pair"), "need_call_seconds": _secs(calls, ".need"),
                     "call_seconds": s["seconds_per_call"], "run_seconds": s["run_seconds"],
                     "kaoru_pa_90": {k: (s["kaoru_pa_estimate"] or {}).get(k) for k in ("calls", "seconds_median", "seconds_max")}},
            "tokens": {"completion": s["completion_tokens"], "prompt": s["prompt_tokens"], "finish_length": s["finish_length"]},
            "form_fail_by": s["form_fail"]["by"], "yes_demoted_by": s["yes_demoted"]["by"],
            "need_kind": {k: res["reference"]["need_kind"][k] for k in ("needs", "machine", "asked", "raw_hit", "checked_hit", "machine_hit")}
            | {"by_need": {n: {"gold": x["gold"], "ai": x["raw"], "machine": x["machine"]}
                           for n, x in res["reference"]["need_kind"]["by_need"].items()}},
            "condition_flag": {k: res["reference"]["condition_flag"][k] for k in ("hit_model", "of", "model")},
            "table_raw": res["reference"]["table_raw"], "misses": misses(res, run_dir),
            "all_50": {k: res["reference_all"]["metrics_raw"][k]["n"] for k in ("overclaim", "find")}
            | {"overclaim_of": res["reference_all"]["metrics_raw"]["overclaim"]["of"], "find_of": res["reference_all"]["metrics_raw"]["find"]["of"]},
            "version_key": rec.get("version_key"), "questions_prompt_sha256": rec.get("questions_prompt_sha256"),
            "model_sha256": ((rec.get("versions") or {}).get("model") or {}).get("sha256")}


def show(out, say=say):
    b, r, t = out["brief"], out["ref_120b"], out["time"]
    say(f"状態 {b['state']}・組 {b['pairs_done']}/{PAIRS}・呼び出し {b['calls']}")
    say("| | Nemotron 9B（質問 v0.2・47 組） | 参考：120b の 1 回目（質問 v0.1・47 組） |")
    say("|---|---|---|")
    say(f"| 形の失敗 | {b['form_fail']}/{b['calls']} | {r['form_fail']['n']}/{r['form_fail']['of']} |")
    say(f"| 落ちた「はい」 | {b['yes_demoted']}/{b['yes']} | {r['yes_demoted']['n']}/{r['yes_demoted']['of']} |")
    say(f"| 言い過ぎ | {b['overclaim']}/{b['overclaim_of']} | {r['overclaim']['n']}/{r['overclaim']['of']} |")
    say(f"| 見つける力 | {b['find']}/{b['find_of']} | {r['find']['n']}/{r['find']['of']} |")
    say(f"結果：{out['result']}（{json.dumps(out['checks'], ensure_ascii=False)}）")
    say(f"次：{out['next']}")
    say(f"形の失敗の内訳 {json.dumps(out['form_fail_by'], ensure_ascii=False)}・上限で止まった {out['tokens']['finish_length']}・"
        f"落ちた「はい」の理由 {json.dumps(out['yes_demoted_by'], ensure_ascii=False)}")
    say(f"時間：組の質問 1 回 中央 {t['pair_call_seconds']['median']}・最大 {t['pair_call_seconds']['max']} 秒／求めの質問 1 回 中央 "
        f"{t['need_call_seconds']['median']}・最大 {t['need_call_seconds']['max']} 秒／全体 {t['run_seconds']} 秒")
    k = t["kaoru_pa_90"]
    say(f"KAORU×PA の {k['calls']} 回に当てはめた見込み：{k['seconds_median']}〜{k['seconds_max']} 秒（選ぶ段を除く）")
    say(f"出力 token 中央 {out['tokens']['completion']['median']}・最大 {out['tokens']['completion']['max']}／入力 token 合計 {out['tokens']['prompt']['sum']}")
    nk = out["need_kind"]
    say(f"求めの種類：AI に聞いた {nk['asked']} のうち当たり {nk['raw_hit']}・機械で決めた {nk['machine_hit']}/{nk['machine']}")
    say("  " + "・".join(f"{n} 正解 {x['gold']} AI {x['ai']}{'（機械）' if x['machine'] else ''}" for n, x in nk["by_need"].items()))
    cf = out["condition_flag"]
    say(f"条件の印：当たり {cf['hit_model']}/{cf['of']}・{json.dumps(cf['model'], ensure_ascii=False)}")
    say("正解 × AI の答えのまま（47 組）：")
    for g, row in out["table_raw"].items():
        say(f"  {g}: {json.dumps(row, ensure_ascii=False)}")
    for key, name in (("overclaim", "言い過ぎ"), ("missed", "見落とし"), ("other", "札違い（ほか）")):
        say(f"外れた id・{name}：" + ("・".join(f"{x['id']}（正解 {x['gold']}→AI {x['ai']}）" for x in out["misses"][key]) or "なし"))
    a = out["all_50"]
    say(f"参考・全部の 50 組：言い過ぎ {a['overclaim']}/{a['overclaim_of']}・見つける力 {a['find']}/{a['find_of']}")
    say("この画面の数を、そのまま設計のトークに貼ってください（文は出していません）")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", default=os.path.join(LOCAL, *RUN))
    ap.add_argument("--json", default=None, help="書き出すファイル（無ければ local/t93/score_t93.json）")
    a = ap.parse_args(argv)
    if not os.path.exists(os.path.join(a.run, "record.json")):
        say(f"止めました: {a.run} に記録がありません（先に run_t93.py）")
        return 1
    out = score(a.run)
    show(out)
    path = a.json or os.path.join(LOCAL, RUN[0], "score_t93.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
