"""7 回目（指示書96）の採点：local/t96/<組>/ の記録を、§3 の線（流す前に固定。結果を見て変えない）に当てはめる。
モデルは動かさない（費用 0）。本番の流れからは呼ばれない。

- 数え方（§1 の 4）：機械の決まり（M1〜M4・判定表の直し）を入れた札（label_model＝語句の確かめで下げる前）。参考に、決まりを入れない札
  （label_model_norules＝指示書93・94 の数え方）と、語句の確かめの後の札（label）の数も並べる
- §3 の線（テスト 680 で値を確かめる）
  - practice（47 組）：線は無い。6 回目（local/t95/run/）と質問ごとの答えを比べ、違った組が 3 組以上なら 届かなかった（止まって Claude に伝える）
  - r3old（89 組）：言い過ぎ 28 組のうち 2 組まで・見つける力 61 組のうち 31 組から（両方）で 届いた → r4 へ。届かなければ r4 を流さずに止まる
  - r4（102 組・本試験）：言い過ぎ 42 組のうち 4 組まで・見つける力 60 組のうち 30 組から（両方）で 届いた → KAORU×PA の画面へ。届かなければ追加学習の案へ
  - 組を流し終えていないときは、当てはめない（決めない）
- 出すもの：正解 × 答えの表・言い過ぎの内訳（関係なし・わからない）・「一部・補う」を「同じ」と言った数・求めの種類・条件の印・形の失敗・
  落ちた「はい」・時間。practice・r3old は数・id・札の名前、**r4 は数と札の名前だけ（id も出さない。書き出す JSON にも入れない）**
- 比べ（記録だけ）：practice は 6 回目の記録と質問ごとの答え（違った組の数と id）。r3old は 5 回目（指示書94・local/t94/run/）の札と、
  決まりを入れない札（変わった組の数。起動の設定の違いによるぶれを見る）。どちらの記録も書き換えない
- 細かいところ（指示書に無いので、こう決めた。報告 96 に書く）
  - 「質問ごとの答え」は、求めと組の質問の答え（はい・いいえ・わからない）・形の失敗・聞いたか。求めの答えが違えば、その求めの組はすべて違うと数える。
    答えの文（AI が返した文字）が違う呼び出しの数も記録だけ出す
  - 形の失敗の分母は、答えを記録した呼び出し（求め・組）。サーバーが返事をせずに聞き直した呼び出しは入れない（指示書94・95 と同じ）
使い方:  py score_t96.py --set practice      （書き出すのは local/t96/score_practice.json）
         py score_t96.py --set r3old
         py score_t96.py --set r4
         --run <記録のフォルダ> --gold <組のファイル> --json <書き出すファイル> で替えられる"""
import argparse
import hashlib
import json
import os
import sys

from t88_common import ROOT, pipeline_path, say

pipeline_path()
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import t91_r3_score as SC  # noqa: E402

import run_t96 as T96  # noqa: E402
from score_t94 import _kind_table, blocks  # noqa: E402
from score_t95 import form_fails, memory  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
T94_RUN = ("t94", "run")                                   # 5 回目の記録（読むだけ。書き換えない）
LINES = {"practice": {"diff_max": 2},                      # 指示書96 §3（流す前に固定）。practice は違う組が 3 組以上で止まる
         "r3old": {"overclaim_max": 2, "find_min": 31},
         "r4": {"overclaim_max": 4, "find_min": 30}}
NEXT = {("practice", "届いた"): "py run_t96.py --set r3old へ（前の試験用で確かめる）",
        ("practice", "届かなかった"): "止まって、この画面を Claude に伝える（6 回目と答えが違う組が 3 組以上）",
        ("practice", "比べられない"): "6 回目の記録が無い・流し終えていないので比べられない。止まって、この画面を Claude に伝える",
        ("r3old", "届いた"): "py run_t96.py --set r4 へ（本試験。r3old は結果の数を見て決まりを考えた組なので、良く出ることがある。証明は r4 で行う）",
        ("r3old", "届かなかった"): "r4 は流さずに止まる（r4 は取っておく）。外れた文を見て、直し方を考える",
        ("r4", "届いた"): "KAORU×PA の画面へ（別の指示書。KAORU が決める）",
        ("r4", "届かなかった"): "追加学習の案へ（別の指示書。KAORU が決める）"}
UNFINISHED = "組を流し終えていないので、§3 に当てはめない。py run_t96.py --set {name} --resume で続ける"


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.exists(path) else None


def _m(m, ids):
    """数（r4 は id を入れない）。"""
    o = m["overclaim"]
    out = {"overclaim": o["n"], "overclaim_of": o["of"], "overclaim_by_gold": o["by_gold"], "find": m["find"]["n"], "find_of": m["find"]["of"],
           "find_direct": m["find_direct"], "find_other": m["find_other"], "exact": m["exact"]["n"], "exact_of": m["exact"]["of"],
           "strengthened": m["strengthened"]["n"], "strengthened_field_to_interest": m["strengthened_field_to_interest"]["n"]}
    if ids:
        out.update(overclaim_ids=o["ids"], strengthened_ids=m["strengthened"]["ids"])
    return out


def _answers(p, nd):
    """組の「質問ごとの答え」：求めの答え・形の失敗と、組の質問の答え・形の失敗・聞いたか。"""
    nd = nd or {}
    return {"need_fail": nd.get("fail"), "need": dict(nd.get("answers") or {}), "asked": bool(p.get("asked")), "fail": p.get("fail"),
            "pair": dict(p.get("answers") or {})}


def _qdiff(a, b):
    """違った質問の名前（求め N1〜N3・組 A1〜I3・C・形の失敗・聞いたか）。"""
    out = set()
    for k, name in (("need_fail", "求めの形の失敗"), ("fail", "組の形の失敗"), ("asked", "聞いたか")):
        if a[k] != b[k]:
            out.add(name)
    for k in ("need", "pair"):
        for q in set(a[k]) | set(b[k]):
            if a[k].get(q) != b[k].get(q):
                out.add(q)
    return out


def _texts(calls, skip_r=True):
    return {c["call"]: c.get("text") for c in calls if not c.get("error") and not (skip_r and c["call"].endswith(".r"))}


def compare_t95(run_dir, t95_dir, ids):
    """practice：6 回目（explain-v12）と質問ごとの答えを比べる（R は比べない）。返り値: 違った組の数と id・違った質問の名前ごとの数など。"""
    if not os.path.exists(os.path.join(t95_dir, "record.json")):
        return {"ok": False, "note": "6 回目の記録 local/t95/run/ がありません"}
    p95, n95, c95, r95 = SC.load_run(t95_dir)
    if r95.get("state") != "done":
        return {"ok": False, "note": f"6 回目を流し終えていません（状態 {r95.get('state')}）"}
    p96, n96, c96, _ = SC.load_run(run_dir)
    a95, a96 = {p["id"]: p for p in p95}, {p["id"]: p for p in p96}
    diff, byq, labels = [], {}, 0
    for i in ids:
        x, y = a96.get(i), a95.get(i)
        if x is None or y is None:
            diff.append(i)
            byq["組の記録が無い"] = byq.get("組の記録が無い", 0) + 1
            continue
        d = _qdiff(_answers(x, n96.get(x["need_id"])), _answers(y, n95.get(y["need_id"])))
        if d:
            diff.append(i)
            for q in d:
                byq[q] = byq.get(q, 0) + 1
        labels += int(x.get("label_model") != y.get("label_model_pre_r", y.get("label_model")))
    t96, t95 = _texts(c96), _texts(c95)
    both = set(t96) & set(t95)
    return {"ok": True, "n": len(diff), "of": len(ids), "ids": sorted(diff), "by_question": dict(sorted(byq.items())),
            "calls_compared": len(both), "text_diff_calls": sum(1 for c in both if t96[c] != t95[c]),
            "calls_only_t96": len(set(t96) - set(t95)), "calls_only_t95": len(set(t95) - set(t96)),
            "label_model_diff": labels, "t95_version_key": r95.get("version_key")}


def compare_t94(run_dir, t94_dir, ids, scored):
    """r3old：5 回目（explain-v11・規則 q91-v2・AI の答えのまま）の札と、今の決まりを入れない札を比べる（起動の設定の違いによるぶれ）。"""
    if not os.path.exists(os.path.join(t94_dir, "record.json")):
        return {"ok": False, "note": "5 回目の記録 local/t94/run/ がありません"}
    p94, n94, _c94, r94 = SC.load_run(t94_dir)
    p96, n96, _c96, _ = SC.load_run(run_dir)
    a94, a96 = {p["id"]: p for p in p94}, {p["id"]: p for p in p96}
    changed, answers = [], []
    for i in ids:
        x, y = a96.get(i), a94.get(i)
        if x is None or y is None:
            changed.append(i)
            answers.append(i)
            continue
        if x.get("label_model_norules") != y.get("label_model"):
            changed.append(i)
        if _qdiff(_answers(x, n96.get(x["need_id"])), _answers(y, n94.get(y["need_id"]))):
            answers.append(i)
    sc = set(scored)
    return {"ok": True, "t94_state": r94.get("state"), "n": len(changed), "of": len(ids), "ids": sorted(changed),
            "n_scored": sum(1 for i in changed if i in sc), "of_scored": len(sc), "answers_diff": len(answers),
            "answers_diff_scored": sum(1 for i in answers if i in sc), "t94_version_key": r94.get("version_key")}


def verdict(name, b, diff=None):
    """§3 の線。返り値: (結果, 条件ごとの当たり)。数える組・分母が決めた数でなければ ValueError。"""
    S = T96.SETS[name]
    if (b["scored"], b["overclaim_of"], b["find_of"]) != (S["scored"], S["of"]["overclaim"], S["of"]["find"]):
        raise ValueError(f"数える組が {S['scored']}（言い過ぎの分母 {S['of']['overclaim']}・見つける力の分母 {S['of']['find']}）でない："
                         f"{b['scored']} 組・{b['overclaim_of']}・{b['find_of']}")
    if not b["done"]:
        return "決めない", {}
    L = LINES[name]
    if name == "practice":
        if not diff or not diff.get("ok"):
            return "比べられない", {}
        checks = {"diff_le_2": diff["n"] <= L["diff_max"]}
    else:
        checks = {f"overclaim_le_{L['overclaim_max']}": b["overclaim"] <= L["overclaim_max"], f"find_ge_{L['find_min']}": b["find"] >= L["find_min"]}
    return ("届いた" if all(checks.values()) else "届かなかった"), checks


def score(name, run_dir=None, gold_path=None, t95_dir=None, t94_dir=None):
    S = T96.SETS[name]
    run_dir = run_dir or T96.out_dir(name)
    gold_path = gold_path or T96.set_path(name)
    raw = open(gold_path, "rb").read()
    if hashlib.sha256(raw).hexdigest() != S["sha256"]:
        raise ValueError("組のファイルの sha256 が決めた値と違う")
    gold_pairs = json.loads(raw.decode("utf-8"))
    pairs, needs, calls, rec = SC.load_run(run_dir)
    if rec.get("pairs_sha256") != S["sha256"] or rec.get("set") != name:
        raise ValueError("記録の組が、この組と違う")
    ex = T96.excluded(name, gold_pairs)
    ref = SC.reference(gold_pairs, pairs, needs, ex)
    gold = {g["id"]: g["label"] for g in gold_pairs if g["id"] not in set(ex)}
    by_id = {p["id"]: p for p in pairs}
    norules = SC._metrics(gold, {i: SC.JA.get(by_id[i].get("label_model_norules")) for i in gold if i in by_id})
    s = SC.summary(pairs, needs, calls, rec, price=0.0)
    m = ref["metrics_raw"]
    b = {"set": name, "state": rec.get("state"), "pairs_done": len(pairs), "pairs": S["pairs"],
         "done": rec.get("state") == "done" and len(pairs) == S["pairs"] and not ref["missing"], "scored": ref["scored"],
         "missing": len(ref["missing"]), "overclaim": m["overclaim"]["n"], "overclaim_of": m["overclaim"]["of"],
         "find": m["find"]["n"], "find_of": m["find"]["of"], "calls": len(calls)}
    ids = [g["id"] for g in gold_pairs]
    if name == "practice":
        cmp = compare_t95(run_dir, t95_dir or T96.t95_dir(), ids)
    elif name == "r3old":
        cmp = compare_t94(run_dir, t94_dir or os.path.join(LOCAL, *T94_RUN), ids, list(gold))
    else:
        cmp = None                                              # r4 は比べる前の記録が無い
    v, checks = verdict(name, b, cmp)
    ruled, fix, changed = {}, 0, []
    for p in pairs:
        for x in (p.get("ruled") or {}).values():
            for rule in x["rules"]:
                ruled[rule] = ruled.get(rule, 0) + 1
        fix += int(bool(p.get("table_fix_model")))
        if p["id"] in gold and p.get("label_model_norules") != p.get("label_model"):
            changed.append({"id": p["id"], "norules": SC.JA.get(p.get("label_model_norules")), "rules": SC.JA.get(p.get("label_model")),
                            "gold": gold[p["id"]], "by": sorted({r for x in (p.get("ruled") or {}).values() for r in x["rules"]}
                                                                | ({"§3"} if p.get("table_fix_model") else set()))})
    show_ids = S["ids"]
    out = {"set": name, "result": v, "checks": checks,
           "next": NEXT.get((name, v)) or UNFINISHED.format(name=name), "lines": LINES[name], "brief": b,
           "rules": _m(m, show_ids), "norules": _m(norules, show_ids), "checked": _m(ref["metrics_checked"], show_ids),
           "table_rules": ref["table_raw"], "table_norules": SC._table(gold, {i: SC.JA.get(by_id[i].get("label_model_norules"))
                                                                              for i in gold if i in by_id}),
           "machine": {"ruled": dict(sorted(ruled.items())), "table_fix_model": fix, "changed": len(changed),
                       **({"changed_pairs": changed} if show_ids else {})},
           "need_kind": {k: ref["need_kind"][k] for k in ("needs", "machine", "asked", "raw_hit", "checked_hit", "machine_hit")}
           | {"table_raw": _kind_table(ref["need_kind"]["by_need"])},
           "condition_flag": {k: ref["condition_flag"][k] for k in ("hit_model", "hit_checked", "of", "model")},
           "form_fail": form_fails(pairs, needs), "finish_length": s["finish_length"],
           "yes_demoted": {k: s["yes_demoted"][k] for k in ("n", "of", "share", "by")},
           "time": {"call_seconds": s["seconds_per_call"], "run_seconds": s["run_seconds"], "active_seconds": rec.get("active_seconds"),
                    "resumes": rec.get("resumes", 0),
                    "segments": [{k: x.get(k) for k in ("n", "kind", "at", "state", "calls")} | {"server_error": bool(x.get("server_error"))}
                                 for x in rec.get("segments") or []], "blocks": blocks(calls)},
           "tokens": {"completion": s["completion_tokens"], "prompt": s["prompt_tokens"]}, "memory": memory(calls, rec),
           "compare": cmp, "version_key": rec.get("version_key"), "rules_version": rec.get("rules"),
           "questions_prompt_sha256": rec.get("questions_prompt_sha256"), "results_sha256": _sha(os.path.join(run_dir, "results.json"))}
    return out


def _line(name):
    L = LINES[name]
    S = T96.SETS[name]
    if name == "practice":
        return f"線は無い（6 回目と答えが違う組が {L['diff_max'] + 1} 組以上なら止まる）"
    return f"言い過ぎ {S['of']['overclaim']} 組のうち {L['overclaim_max']} 組まで・見つける力 {S['of']['find']} 組のうち {L['find_min']} 組から"


def show(out, say=say, instr="指示書96 §3"):
    name, b = out["set"], out["brief"]
    ids = T96.SETS[name]["ids"]
    say(f"組 {name}・状態 {b['state']}・組 {b['pairs_done']}/{b['pairs']}・呼び出し {b['calls']}・規則 {out['rules_version']}")
    say(f"| {b['scored']} 組 | 機械の決まりを入れた札（§1 の 4・線で数える） | 決まりを入れない札（参考） | 語句の確かめの後（参考） |")
    say("|---|---|---|---|")
    r, n, c = out["rules"], out["norules"], out["checked"]
    say(f"| 言い過ぎ | {r['overclaim']}/{r['overclaim_of']} | {n['overclaim']}/{n['overclaim_of']} | {c['overclaim']}/{c['overclaim_of']} |")
    say(f"| 見つける力 | {r['find']}/{r['find_of']} | {n['find']}/{n['find_of']} | {c['find']}/{c['find_of']} |")
    say(f"| 札まで合った | {r['exact']}/{r['exact_of']} | {n['exact']}/{n['exact_of']} | {c['exact']}/{c['exact_of']} |")
    say(f"| 「一部・補う」を「同じ」 | {r['strengthened']} | {n['strengthened']} | {c['strengthened']} |")
    say(f"線（{instr}）：{_line(name)}")
    say(f"結果：{out['result']}（{json.dumps(out['checks'], ensure_ascii=False)}）")
    say(f"次：{out['next']}")
    o = r["overclaim_by_gold"]
    say(f"言い過ぎの内訳：関係なし {o['関係なし']['n']}/{o['関係なし']['of']}・わからない {o['わからない']['n']}/{o['わからない']['of']}／"
        f"見つける力の内訳：そのまま応える {r['find_direct']['n']}/{r['find_direct']['of']}・ほか {r['find_other']['n']}/{r['find_other']['of']}／"
        f"「同じ領域の行い」を「同じ関心」 {r['strengthened_field_to_interest']}")
    if ids:
        say(f"言い過ぎの id：{'・'.join(r['overclaim_ids']) or 'なし'}／「一部・補う」を「同じ」の id：{'・'.join(r['strengthened_ids']) or 'なし'}")
    mc = out["machine"]
    say(f"機械の決まりで変えた答え {json.dumps(mc['ruled'], ensure_ascii=False)}・判定表の直し {mc['table_fix_model']}・札が変わった組 {mc['changed']}")
    for x in mc.get("changed_pairs") or []:
        say(f"  {x['id']}：{x['norules']} → {x['rules']}（正解 {x['gold']}・{'・'.join(x['by']) or '—'}）")
    say(f"正解 × 機械の決まりを入れた札（{b['scored']} 組）：")
    for g, row in out["table_rules"].items():
        say(f"  {g}: {json.dumps(row, ensure_ascii=False)}")
    nk, cf = out["need_kind"], out["condition_flag"]
    say(f"求めの種類：AI に聞いた {nk['asked']} のうち当たり {nk['raw_hit']}（確かめの後 {nk['checked_hit']}）・機械で決めた {nk['machine_hit']}/{nk['machine']}・"
        f"正解 × AI {json.dumps(nk['table_raw'], ensure_ascii=False)}")
    say(f"条件の印：当たり {cf['hit_model']}/{cf['of']}（確かめの後 {cf['hit_checked']}）・{json.dumps(cf['model'], ensure_ascii=False)}")
    f, y = out["form_fail"], out["yes_demoted"]
    say(f"形の失敗 {f['n']}/{f['of']}（求め {f['need']}・組 {f['pair']}）{json.dumps(f['by'], ensure_ascii=False)}・上限で止まった {out['finish_length']}・"
        f"落ちた「はい」 {y['n']}/{y['of']} {json.dumps(y['by'], ensure_ascii=False)}")
    cmp = out["compare"]
    if name == "practice":
        if not (cmp or {}).get("ok"):
            say(f"6 回目との比べ：比べられない（{(cmp or {}).get('note')}）")
        else:
            say(f"6 回目と質問ごとの答えが違った組 {cmp['n']}/{cmp['of']}（{'・'.join(cmp['ids']) or 'なし'}）・違った質問 "
                f"{json.dumps(cmp['by_question'], ensure_ascii=False)}・答えの文が違う呼び出し {cmp['text_diff_calls']}/{cmp['calls_compared']}・"
                f"機械の決まりを入れた札が違う組 {cmp['label_model_diff']}")
    elif name == "r3old":
        if not (cmp or {}).get("ok"):
            say(f"5 回目との比べ：比べられない（{(cmp or {}).get('note')}）")
        else:
            say(f"5 回目の札と、決まりを入れない札が変わった組 {cmp['n']}/{cmp['of']}（数える組の中 {cmp['n_scored']}/{cmp['of_scored']}・"
                f"{'・'.join(cmp['ids']) or 'なし'}）・質問ごとの答えが違った組 {cmp['answers_diff']}/{cmp['of']}")
    t, mm = out["time"], out["memory"]
    cs = t["call_seconds"]
    say(f"時間：1 回 中央 {cs['median']}・最大 {cs['max']} 秒／始めから終わり {t['run_seconds']} 秒・動いていた {t['active_seconds']} 秒・"
        f"続きから流した {t['resumes']} 回")
    say(f"入れ物の主メモリ：はじめ {mm['first']}・最後 {mm['last']}・最大 {mm['max_mib']} MiB（記録 {mm['samples']} 回）")
    say("| 呼び出し | 1 回の秒（中央） | 読む | 出す | 出力 token | GPU ℃（最大） | GPU MHz（最小） |")
    say("|---|---|---|---|---|---|---|")
    for x in t["blocks"]:
        say(f"| {x['calls']} | {x['seconds']} | {x['read']} | {x['gen']} | {x['completion_tokens']} | {x['temp_c_max']} | {x['sm_mhz_min']} |")
    say("この画面の数を、そのまま設計のトークに貼ってください（文は出していません" + ("）" if ids else "・id も出していません）"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--set", required=True, choices=sorted(T96.SETS))
    ap.add_argument("--run", default=None)
    ap.add_argument("--gold", default=None)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    run = a.run or T96.out_dir(a.set)
    gold = a.gold or T96.set_path(a.set)
    if not os.path.exists(os.path.join(run, "record.json")):
        say(f"止めました: {T96.rel(run)} に記録がありません（先に py run_t96.py --set {a.set}）")
        return 1
    if not os.path.exists(gold):
        say(f"止めました: 組のファイル {T96.rel(gold)} がありません")
        return 1
    try:
        out = score(a.set, run, gold)
    except ValueError as e:
        say(f"止めました: {e}")
        return 1
    show(out)
    path = a.json or T96.score_path(a.set)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
