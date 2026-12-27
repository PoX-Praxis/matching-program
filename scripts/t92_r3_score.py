"""指示書92 §5：下見の 2 回目（explain-v11 medium・explain-v11-low）の記録を並べて採点し、流す前に決めた決まりで
どちらを使うか・段階 4 へ進めるかを出す（モデルは走らせない。費用 0）。本番の流れからは呼ばれない。

  python scripts/t92_r3_score.py --run local/t92_r3/run [--json 出力]

- 記録は --run の下の medium・low（hf_job.py t92-launch が引き取る形）。1 つずつの採点は t91_r3_score.score と同じ
- 流す前に決めたこと（§5。結果を見て変えない）：
  1. 数えるのは、参考の 3 組（T006・T012・T045）を除いた 47 組。AI の答えのまま（metrics_raw）
  2. low が次をすべて満たせば low、満たさなければ medium
     - 形の失敗 1 割以下・「はい」のうち語句の確かめで落ちたもの 2 割以下
     - 言い過ぎが、medium より 2 組以上多くない（low − medium ≦ 1）
     - 見つける力が、medium より 3 組以上少なくない（medium − low ≦ 2）
  3. 段階 4（試験用）へ進む条件：選んだほうの言い過ぎが 17 組のうち 2 組まで・見つける力が 30 組のうち 15 組から
- 細かいところ（指示書に無いので、こう決めた。報告 92 に書く）：
  - 「はい」が 1 つも無いときは、落ちたものも 0 として 2 割以下とみる
  - 50 組を流し終えていない版（state が done でない・組が 50 に足りない）があれば、どちらを使うかも段階 4 も決めずに止まる
- 全部の 50 組の数も並べて出す（参考）。出すのは数・番号・札の名前だけ（文は出さない）"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]
import t91_r3_score as SC  # noqa: E402

RUNS = (("medium", "explain-v11"), ("low", "explain-v11-low"))
ASIDE = ("T006", "T012", "T045")             # §5 の 1
FORM_FAIL_MAX = 0.1                          # §5 の 2：形の失敗 1 割以下
YES_DEMOTED_MAX = 0.2                        # §5 の 2：「はい」のうち語句の確かめで落ちたもの 2 割以下
OVER_MORE_MAX = 1                            # §5 の 2：言い過ぎが medium より 2 組以上多くない
FIND_LESS_MAX = 2                            # §5 の 2：見つける力が medium より 3 組以上少なくない
STAGE4_OVER_MAX, STAGE4_OVER_OF = 2, 17      # §5 の 3：言い過ぎが 17 組のうち 2 組まで
STAGE4_FIND_MIN, STAGE4_FIND_OF = 15, 30     # §5 の 3：見つける力が 30 組のうち 15 組から
PAIRS = 50


def _done(r):
    return r["state"] == "done" and r["pairs_done"] == PAIRS


def _brief(r):
    """§5 で見る数（47 組・AI の答えのまま）。"""
    s, m = r["summary"], r["reference"]["metrics_raw"]
    yes = s["yes_demoted"]
    return {"done": _done(r), "state": r["state"], "pairs_done": r["pairs_done"], "scored": r["reference"]["scored"],
            "form_fail": s["form_fail"]["n"], "calls": s["calls"], "form_fail_share": s["form_fail"]["share"],
            "yes_demoted": yes["n"], "yes": yes["of"], "yes_demoted_share": yes["share"] if yes["of"] else 0.0,
            "overclaim": m["overclaim"]["n"], "overclaim_of": m["overclaim"]["of"], "find": m["find"]["n"], "find_of": m["find"]["of"]}


def decide(med, low):
    """§5 の 2・3。med・low：_brief の形。返り値: {"use", "low_checks", "stage4", "stage4_checks", "stopped"}。"""
    if not (med["done"] and low["done"]):
        return {"use": None, "low_checks": None, "stage4": None, "stage4_checks": None,
                "stopped": "50 組を流し終えていない版がある（どちらを使うかも段階 4 も決めない）"}
    checks = {"form_fail_le_10pct": low["form_fail_share"] is not None and low["form_fail_share"] <= FORM_FAIL_MAX,
              "yes_demoted_le_20pct": low["yes_demoted_share"] <= YES_DEMOTED_MAX,
              "overclaim_not_2_more": low["overclaim"] - med["overclaim"] <= OVER_MORE_MAX,
              "find_not_3_less": med["find"] - low["find"] <= FIND_LESS_MAX}
    use = "low" if all(checks.values()) else "medium"
    ch = low if use == "low" else med
    if (ch["overclaim_of"], ch["find_of"]) != (STAGE4_OVER_OF, STAGE4_FIND_OF):
        raise ValueError("数える組が 47 組（言い過ぎ 17・見つける力 30）でない")
    s4 = {"overclaim_le_2": ch["overclaim"] <= STAGE4_OVER_MAX, "find_ge_15": ch["find"] >= STAGE4_FIND_MIN}
    return {"use": use, "low_checks": checks, "stage4": all(s4.values()), "stage4_checks": s4, "stopped": None}


def score(run_dir, price=SC.PRICE_DEFAULT):
    res = {}
    for sub, ver in RUNS:
        d = os.path.join(run_dir, sub)
        r = SC.score(d, aside=ASIDE, price=price)
        if r.get("version_key") and not str(r["version_key"]).startswith(ver + ":"):
            raise ValueError(f"{sub} の記録の版が {ver} でない")
        res[sub] = r
    briefs = {sub: _brief(res[sub]) for sub, _ in RUNS}
    lo = res["low"]["summary"]                          # 2 つは同じジョブの中で続けて流す。時刻はジョブの始まりから（low の終わり＝全体）
    job = {"startup_seconds": res["medium"]["summary"]["startup_seconds"], "job_seconds": lo["job_seconds"], "usd_est": lo["usd_est"]}
    return {"runs": res, "brief": briefs, "job": job, "decision": decide(briefs["medium"], briefs["low"]),
            "rules": {"aside": list(ASIDE), "form_fail_max": FORM_FAIL_MAX, "yes_demoted_max": YES_DEMOTED_MAX,
                      "overclaim_more_max": OVER_MORE_MAX, "find_less_max": FIND_LESS_MAX,
                      "stage4": {"overclaim_max": STAGE4_OVER_MAX, "of": STAGE4_OVER_OF, "find_min": STAGE4_FIND_MIN, "find_of": STAGE4_FIND_OF}}}


def show(out, say=print):
    rows = [("状態", lambda r, b: f"{b['state']}・{b['pairs_done']} 組"),
            ("呼び出し", lambda r, b: f"{r['summary']['calls']}（求め {r['summary']['calls_need']}・組 {r['summary']['calls_pair']}）"),
            ("形の失敗", lambda r, b: f"{b['form_fail']}/{b['calls']}"),
            ("落ちた「はい」", lambda r, b: f"{b['yes_demoted']}/{b['yes']}"),
            ("出力 token 中央・最大", lambda r, b: f"{r['summary']['completion_tokens']['median']}・{r['summary']['completion_tokens']['max']}"),
            ("1 回の秒 中央・最大", lambda r, b: f"{r['summary']['seconds_per_call']['median']}・{r['summary']['seconds_per_call']['max']}"),
            ("流した秒", lambda r, b: f"{r['summary']['run_seconds']}"),
            ("言い過ぎ（47 組）", lambda r, b: f"{b['overclaim']}/{b['overclaim_of']}"),
            ("見つける力（47 組）", lambda r, b: f"{b['find']}/{b['find_of']}"),
            ("強めすぎた（47 組）", lambda r, b: f"{r['reference']['metrics_raw']['strengthened']['n']}"),
            ("札が同じ（47 組）", lambda r, b: f"{r['reference']['metrics_raw']['exact']['n']}/{r['reference']['metrics_raw']['exact']['of']}"),
            ("参考：言い過ぎ（50 組）", lambda r, b: f"{r['reference_all']['metrics_raw']['overclaim']['n']}/{r['reference_all']['metrics_raw']['overclaim']['of']}"),
            ("参考：見つける力（50 組）", lambda r, b: f"{r['reference_all']['metrics_raw']['find']['n']}/{r['reference_all']['metrics_raw']['find']['of']}")]
    say("| | medium（explain-v11） | low（explain-v11-low） |")
    say("|---|---|---|")
    for name, f in rows:
        say(f"| {name} | {f(out['runs']['medium'], out['brief']['medium'])} | {f(out['runs']['low'], out['brief']['low'])} |")
    j = out["job"]
    say(f"ジョブ：起動 {j['startup_seconds']} 秒・全体 {j['job_seconds']} 秒・費用の見積もり {j['usd_est']} ドル")
    d = out["decision"]
    if d["stopped"]:
        say(f"止める：{d['stopped']}")
        return
    say(f"使うほう：{d['use']}（low の条件 {json.dumps(d['low_checks'], ensure_ascii=False)}）")
    say(f"段階 4 へ進む条件：{'満たす' if d['stage4'] else '満たさない'}（{json.dumps(d['stage4_checks'], ensure_ascii=False)}）")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True, help="medium・low のフォルダがあるところ（local/t92_r3/run）")
    ap.add_argument("--price", type=float, default=SC.PRICE_DEFAULT)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    out = score(a.run, a.price)
    show(out)
    if a.json:
        json.dump(out, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
