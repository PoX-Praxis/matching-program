"""8 回目（指示書97）の採点。モデルは動かさない（費用 0）。本番の流れからは呼ばれない。

- --reread（指示書97 §2 の 1）：7 回目の答え（local/t96/practice/・local/t96/r3old/。読むだけ。書き換えない）に、規則 q95-v3（M1〜M4 → M5 → M6 →
  判定表。判定表の直しは、相手の見る部分に渡す言葉があるときだけ）を当て直して数える。AI には何も聞かない。書き出すのは local/t97/reread.json
  - 当て直すのは、組の質問を聞いて答えが読めた組だけ（聞かなかった組・形の失敗の組の札は前のまま。決まりが当たらないので）
  - はじめに、記録の答えに q95-v2（7 回目の規則）を当てて、記録の札が出るかを確かめる（出ない組の数を「注意」に出す）
  - 線（流す前に固定・テスト 688）：practice（47 組）は 言い過ぎ 17 組のうち 1 組まで・見つける力 30 組のうち 15 組から、
    r3old（89 組）は 言い過ぎ 28 組のうち 2 組まで・見つける力 61 組のうち 31 組から。**両方に届いたときだけ** r4 へ（run_t97.py の関門）
  - 指示書の見込み（Claude の計算）も並べるが、決めるのは線（見込みと違っても線で決める。指示書97 §2 の 1）
- --set r4（§2 の 3）：local/t97/r4/ の記録を §3 の線（言い過ぎ 42 組のうち 4 組まで・見つける力 60 組のうち 30 組から。指示書96 のまま）に当てはめる。
  出し方は score_t96.py と同じ（**数と札の名前だけ。id も出さない。書き出す JSON にも入れない**）。書き出すのは local/t97/score_r4.json
- 数えるのは、機械の決まりを入れた札（label_model＝語句の確かめで下げる前）。指示書96 §1 の 4 と同じ
使い方:  py score_t97.py --reread
         py score_t97.py --set r4
         --run <記録のフォルダ> --gold <組のファイル> --json <書き出すファイル> で替えられる（--set r4 のとき）"""
import argparse
import hashlib
import json
import os
import sys

from t88_common import ROOT, pipeline_path, say

pipeline_path()
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from explain_pipeline import questions as QS  # noqa: E402

import t91_r3_score as SC  # noqa: E402

import run_t96 as T96  # noqa: E402
import score_t96 as S96  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
RULES = QS.RULES_V97
REREAD_SETS = ("practice", "r3old")
LINES = {"practice": {"overclaim_max": 1, "find_min": 15},  # 指示書97 §2 の 2（流す前に固定）：r4 の前の関門
         "r3old": {"overclaim_max": 2, "find_min": 31},
         "r4": {"overclaim_max": 4, "find_min": 30}}       # 指示書97 §3（指示書96 §3 のまま。結果を見て変えない）
EXPECT = {"practice": {"overclaim": 0, "find": 25, "exact": 39},   # 指示書97 §2 の 1：Claude の計算での見込み（決めるのは線）
          "r3old": {"overclaim": 0, "find": 48, "exact": 68}}
NEXT = {"届いた": "py run_t97.py --set r4 --check へ（本試験。practice・r3old は外れ方を見て決まりを作った組なので、良く出る。証明は r4 で行う）",
        "届かなかった": "r4 は流さずに止まる（r4 は取っておく）。この画面を Claude に伝える",
        "決めない": "7 回目の記録が無い・流し終えていない組があるので、当てはめない。この画面を Claude に伝える"}
NEXT_R4 = {"届いた": "KAORU×PA の画面を PC で作り、KAORU が見る（別の指示書）",
           "届かなかった": "追加学習の案へ（KAORU が決める）。r4 の文は、KAORU が決めるまで見ない",
           "決めない": "r4 を流し終えていないので、§3 に当てはめない。py run_t97.py --set r4 --resume で続ける"}
LINE_TITLE = "指示書97 §3（指示書96 §3 のまま）"


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.exists(path) else None


def reread_path():
    return os.path.join(LOCAL, "t97", "reread.json")


def score_path():
    return os.path.join(LOCAL, "t97", "score_r4.json")


def out_dir():
    return os.path.join(LOCAL, "t97", "r4")


def t96_dir(name):
    return os.path.join(LOCAL, "t96", name)


def relabel(p, g):
    """1 組の札を当て直す。返り値: (q95-v2 の札, q95-v3 の札, 変えた答え, 判定表の直し, 渡す言葉)。聞かなかった・形の失敗の組は記録の札のまま。"""
    kind = p.get("kind_raw")
    if not (p.get("asked") and not p.get("fail") and kind in QS.KIND_Q):
        return p.get("label_model"), p.get("label_model"), {}, False, None
    raw = {q: p["answers"][q] for q in QS.KIND_Q[kind]}
    oi = g.get("offer_field") == "関心"
    adj2, _ = QS.machine_rules(kind, raw, g["need"], g["offer"], oi)
    adj3, ruled = QS.machine_rules97(kind, raw, g["need"], g["offer"], oi)
    give = QS.has_give(g["offer"])
    new = QS.decide97(kind, adj3, give)[0]
    return QS.decide95(kind, adj2)[0], new, ruled, QS.decide(kind, adj3)[0] != new, give


def verdict(name, b):
    """線。返り値: (結果, 条件ごとの当たり)。数える組・分母が決めた数でなければ ValueError。"""
    S = T96.SETS[name]
    if (b["scored"], b["overclaim_of"], b["find_of"]) != (S["scored"], S["of"]["overclaim"], S["of"]["find"]):
        raise ValueError(f"数える組が {S['scored']}（言い過ぎの分母 {S['of']['overclaim']}・見つける力の分母 {S['of']['find']}）でない："
                         f"{b['scored']} 組・{b['overclaim_of']}・{b['find_of']}")
    if not b["done"]:
        return "決めない", {}
    L = LINES[name]
    checks = {f"overclaim_le_{L['overclaim_max']}": b["overclaim"] <= L["overclaim_max"], f"find_ge_{L['find_min']}": b["find"] >= L["find_min"]}
    return ("届いた" if all(checks.values()) else "届かなかった"), checks


def reread_one(name, run_dir=None, gold_path=None):
    """7 回目の 1 組（practice・r3old）に q95-v3 を当て直す。返り値: 数・id・札の名前だけ（文は入れない）。"""
    S = T96.SETS[name]
    run_dir = run_dir or t96_dir(name)
    gold_path = gold_path or T96.set_path(name)
    if not os.path.exists(os.path.join(run_dir, "record.json")):
        return {"set": name, "result": "決めない", "note": f"7 回目の記録 {T96.rel(run_dir)} がありません"}
    if not os.path.exists(gold_path):
        return {"set": name, "result": "決めない", "note": f"組のファイル {T96.rel(gold_path)} がありません"}
    raw = open(gold_path, "rb").read()
    if hashlib.sha256(raw).hexdigest() != S["sha256"]:
        raise ValueError(f"{name} の組のファイルの sha256 が決めた値と違う")
    gold_pairs = json.loads(raw.decode("utf-8"))
    pairs, _needs, _calls, rec = SC.load_run(run_dir)
    if rec.get("pairs_sha256") != S["sha256"] or rec.get("set") != name:
        raise ValueError(f"7 回目の記録の組が、{name} と違う")
    if rec.get("rules") != QS.RULES_V96:
        raise ValueError(f"7 回目の記録の規則の版が q95-v2 でない（{rec.get('rules')}）")
    allg = {g["id"]: g for g in gold_pairs}
    ex = set(T96.excluded(name, gold_pairs))
    gold = {i: g["label"] for i, g in allg.items() if i not in ex}
    before, after, changed, ruled, table_diff, fix, give = {}, {}, [], {}, 0, 0, 0
    for p in pairs:
        g = allg.get(p["id"])
        if g is None:
            continue
        v2, v3, r, f, gv = relabel(p, g)
        table_diff += int(v2 != p.get("label_model"))
        before[p["id"]], after[p["id"]] = SC.JA.get(p.get("label_model")), SC.JA.get(v3)
        for x in r.values():
            for rule in x["rules"]:
                ruled[rule] = ruled.get(rule, 0) + 1
        fix += int(f)
        give += int(bool(gv))
        if p["id"] in gold and v3 != p.get("label_model"):
            by = sorted({rule for x in r.values() for rule in x["rules"]} | ({"§3"} if f else set()))
            if not by:                                                       # 札が変わったのは、渡す言葉が無くて A3 で 補う にしなくなったから
                by = ["§3（渡す言葉なし）"]
            changed.append({"id": p["id"], "before": SC.JA.get(p.get("label_model")), "after": SC.JA.get(v3), "gold": gold[p["id"]], "by": by})
    got_b = {i: before.get(i) for i in gold}
    got_a = {i: after.get(i) for i in gold}
    mb, ma = SC._metrics(gold, got_b), SC._metrics(gold, got_a)
    done = rec.get("state") == "done" and len(pairs) == S["pairs"] and all(i in after for i in gold)
    b = {"done": done, "scored": len(gold), "overclaim": ma["overclaim"]["n"], "overclaim_of": ma["overclaim"]["of"],
         "find": ma["find"]["n"], "find_of": ma["find"]["of"]}
    v, checks = verdict(name, b)
    return {"set": name, "result": v, "checks": checks, "lines": LINES[name], "state": rec.get("state"), "pairs_done": len(pairs),
            "pairs": S["pairs"], "scored": len(gold), "table_diff": table_diff,
            "before": S96._m(mb, True), "after": S96._m(ma, True), "expect": EXPECT[name],
            "same_as_expect": all(S96._m(ma, True)[k] == EXPECT[name][k] for k in EXPECT[name]),
            "ruled": dict(sorted(ruled.items())), "table_fix": fix, "give": give, "changed": changed,
            "table_after": SC._table(gold, got_a),
            "sources": {"pairs_sha256": S["sha256"], "results_sha256": _sha(os.path.join(run_dir, "results.json")),
                        "version_key": rec.get("version_key")}}


def reread(dirs=None):
    """practice・r3old に q95-v3 を当て直す。返り値: {"rules", "sets", "result", "next"}。両方が 届いた なら 届いた。"""
    dirs = dirs or {}
    sets = {n: reread_one(n, dirs.get(n)) for n in REREAD_SETS}
    rs = [sets[n]["result"] for n in REREAD_SETS]
    result = "決めない" if "決めない" in rs else ("届いた" if all(r == "届いた" for r in rs) else "届かなかった")
    return {"rules": RULES, "sets": sets, "result": result, "next": NEXT[result],
            "sources": {n: sets[n].get("sources") for n in REREAD_SETS},
            "after": {n: {k: sets[n]["after"][k] for k in ("overclaim", "find", "exact")} if "after" in sets[n] else None for n in REREAD_SETS}}


def show_reread(r, say=say):
    say(f"7 回目の practice・r3old の答えに、規則 {r['rules']}（M1〜M4 → M5 → M6 → 判定表）を当て直しました（AI には何も聞いていません。"
        "7 回目の記録は書き換えていません）")
    for name in REREAD_SETS:
        x = r["sets"][name]
        if "after" not in x:
            say(f"{name}：{x['result']}（{x['note']}）")
            continue
        b, a, e, L = x["before"], x["after"], x["expect"], x["lines"]
        say(f"{name}（状態 {x['state']}・組 {x['pairs_done']}/{x['pairs']}・数える組 {x['scored']}）")
        say(f"| {x['scored']} 組 | 7 回目（q95-v2） | 当て直し（q95-v3） | 指示書の見込み |")
        say("|---|---|---|---|")
        say(f"| 言い過ぎ | {b['overclaim']}/{b['overclaim_of']} | {a['overclaim']}/{a['overclaim_of']} | {e['overclaim']} |")
        say(f"| 見つける力 | {b['find']}/{b['find_of']} | {a['find']}/{a['find_of']} | {e['find']} |")
        say(f"| 札まで合った | {b['exact']}/{b['exact_of']} | {a['exact']}/{a['exact_of']} | {e['exact']} |")
        say(f"| 「一部・補う」を「同じ」 | {b['strengthened']} | {a['strengthened']} | — |")
        say(f"  線：言い過ぎ {a['overclaim_of']} 組のうち {L['overclaim_max']} 組まで・見つける力 {a['find_of']} 組のうち {L['find_min']} 組から → "
            f"{x['result']}（{json.dumps(x['checks'], ensure_ascii=False)}）・見込みと {'同じ' if x['same_as_expect'] else '違う（線で決める）'}")
        say(f"  言い過ぎの id：{'・'.join(a['overclaim_ids']) or 'なし'}（7 回目 {'・'.join(b['overclaim_ids']) or 'なし'}）")
        say(f"  機械の決まりで変えた答え {json.dumps(x['ruled'], ensure_ascii=False)}・判定表の直し {x['table_fix']}・渡す言葉のある組 {x['give']}・"
            f"札が変わった組 {len(x['changed'])}")
        for c in x["changed"]:
            say(f"    {c['id']}：{c['before']} → {c['after']}（正解 {c['gold']}・{'・'.join(c['by'])}）")
        if x["table_diff"]:
            say(f"  注意：7 回目の規則（q95-v2）で、記録の札が出ない組が {x['table_diff']} あります。この画面を Claude に伝えてください")
    say(f"結果：{r['result']}（practice と r3old の両方が線に届いたときだけ 届いた）")
    say(f"次：{r['next']}")
    say("この画面の数を、そのまま設計のトークに貼ってください（文は出していません）")


def score_r4(run_dir=None, gold_path=None):
    """r4 の採点（score_t96.score と同じ形。id を入れない）。規則の版が q95-v3 の記録だけ。"""
    run_dir = run_dir or out_dir()
    rec = json.load(open(os.path.join(run_dir, "record.json"), encoding="utf-8"))
    if rec.get("rules") != RULES or rec.get("version") != "t97":
        raise ValueError("記録が 8 回目（規則 q95-v3）のものではない")
    if S96.LINES["r4"] != LINES["r4"]:
        raise ValueError("r4 の線が指示書96 §3 と違う")
    out = S96.score("r4", run_dir, gold_path or T96.set_path("r4"))
    out["next"] = NEXT_R4.get(out["result"], NEXT_R4["決めない"])
    out["lines"] = LINES["r4"]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--reread", action="store_true")
    g.add_argument("--set", choices=["r4"])
    ap.add_argument("--run", default=None)
    ap.add_argument("--gold", default=None)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if a.reread:
        try:
            r = reread()
        except ValueError as e:
            say(f"止めました: {e}")
            return 1
        show_reread(r)
        path = a.json or reread_path()
    else:
        run = a.run or out_dir()
        gold = a.gold or T96.set_path("r4")
        if not os.path.exists(os.path.join(run, "record.json")):
            say(f"止めました: {T96.rel(run)} に記録がありません（先に py run_t97.py --set r4）")
            return 1
        if not os.path.exists(gold):
            say(f"止めました: 組のファイル {T96.rel(gold)} がありません")
            return 1
        try:
            r = score_r4(run, gold)
        except ValueError as e:
            say(f"止めました: {e}")
            return 1
        S96.show(r, instr=LINE_TITLE)
        path = a.json or score_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(r, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
