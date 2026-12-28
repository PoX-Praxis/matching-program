"""指示書95 §3：直した後の判定表（questions.decide95・規則の版 q95-v1）を、判定表とは別に書いたこのプログラムで、全組み合わせについて確かめる。
モデルは走らせない（費用 0）。数だけを出す。

- 組み合わせ：行い（A1・A2・A3・C）81・物など（B1・B2・C）27・関心（I1・I2・I3・C）81・両方（A1・A2・A3・B1・B2・C）729
  （答えはどれも「はい」「いいえ」「わからない」。C は札に効かないこと（追補1）も、聞かないときを含めて確かめる）
- ここでの書き方は、指示書91 §4-3 と指示書95 §3 の文を、上から読む形で書き直したもの（questions.py のコードは読まない・使わない）
  0. 指示書95 §3：求めが行いのとき、A3 が「はい」なら 補う（A1・A2 が「はい」でも）
  1. はじめに「はい」になった質問の札（両方は、A1 と B1 が両方はい → 同じ、A1・A2・B1・B2 のどれか → 一部、A3 → 補う）
  2. 「はい」が無く、C を除く質問に「わからない」があれば、わからない（関心の I3 が「はい」も、わからない）
  3. C を除く質問がすべて「いいえ」なら、関係なし
- 確かめること（指示書95 §3）
  - 札が一つに決まる（この書き方と questions.decide95 が、全組み合わせで同じ札）
  - どの札にも届く（種類ごとに、出るはずの札がすべて出る）
  - 「はい」を 1 つ「わからない」か「いいえ」に弱めて、札が強くなる組み合わせを数える
    （札の強さ：同じ ＞ 一部 ＞ 補う ＞ わからない ＞ 関係なし、関心は 同じ関心 ＞ 同じ領域の行い ＞ わからない ＞ 関係なし）。
    どの質問を弱めて、どの札からどの札に変わったかで分けて出す
使い方:  python scripts/t95_table_check.py   （札が一つに決まらない・届かない札がある・A3 のほかで強くなる組み合わせがあれば、終わりの値 1）"""
import itertools
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
V = ("はい", "いいえ", "わからない")
QUESTIONS = {"行い": ["A1", "A2", "A3"], "物など": ["B1", "B2"], "関心": ["I1", "I2", "I3"], "両方": ["A1", "A2", "A3", "B1", "B2"]}
WANT_COUNTS = {"行い": 81, "物など": 27, "関心": 81, "両方": 729}
REACH = {"行い": {"same_kind", "partial", "relational", "unclear", "irrelevant"},
         "物など": {"same_kind", "partial", "unclear", "irrelevant"},
         "関心": {"same_interest", "same_field", "unclear", "irrelevant"},
         "両方": {"same_kind", "partial", "relational", "unclear", "irrelevant"}}
STRENGTH = {"same_kind": 5, "partial": 4, "relational": 3, "same_interest": 5, "same_field": 4, "unclear": 1, "irrelevant": 0}
JA = {"same_kind": "同じ", "partial": "一部", "relational": "補う", "same_interest": "同じ関心", "same_field": "同じ領域の行い",
      "unclear": "わからない", "irrelevant": "関係なし"}


def expected(kind, a):
    """a: {質問: 答え}。返り値: 札。指示書91 §4-3 と指示書95 §3 を上から読んだ形。"""
    yes = {q for q in QUESTIONS[kind] if a[q] == "はい"}
    unknown = {q for q in QUESTIONS[kind] if a[q] == "わからない"}
    if kind == "行い" and "A3" in yes:                                   # 0. 指示書95 §3
        return "relational"
    if kind == "行い":
        hit = "same_kind" if "A1" in yes else "partial" if "A2" in yes else None
    elif kind == "物など":
        hit = "same_kind" if "B1" in yes else "partial" if "B2" in yes else None
    elif kind == "関心":
        hit = "same_interest" if "I1" in yes else "same_field" if "I2" in yes else "unclear" if "I3" in yes else None
    else:
        hit = ("same_kind" if {"A1", "B1"} <= yes else "partial" if yes & {"A1", "A2", "B1", "B2"} else
               "relational" if "A3" in yes else None)
    if hit is None:
        return "unclear" if unknown else "irrelevant"
    return hit


def check(decide):
    """decide（questions.decide95）を全組み合わせで比べる。返り値: {種類: 数}。"""
    out = {}
    for kind, qs in QUESTIONS.items():
        r = {"n": 0, "diff": 0, "c_dependent": 0, "not_one": 0, "labels": Counter(), "stronger": Counter()}
        for rest in itertools.product(V, repeat=len(qs)):
            base = dict(zip(qs, rest))
            got_by_c = set()
            for c in V + (None,):
                a = dict(base, **({"C": c} if c is not None else {}))
                got = decide(kind, a)
                got_by_c.add(got[0])
                if c is None:
                    continue
                r["n"] += 1
                r["not_one"] += int(not (isinstance(got, tuple) and got[0] in REACH[kind]))
                want = expected(kind, a)
                r["diff"] += int(want != got[0])
                r["labels"][want] += 1
            r["c_dependent"] += int(len(got_by_c) > 1)
            lab = expected(kind, base)
            for q in qs:                                                 # 「はい」を 1 つ弱める
                if base[q] != "はい":
                    continue
                for w in ("わからない", "いいえ"):
                    after = expected(kind, dict(base, **{q: w}))
                    if STRENGTH[after] > STRENGTH[lab]:
                        r["stronger"][f"{q} を{w}：{JA[lab]}→{JA[after]}"] += 1
        r["unreached"] = sorted(REACH[kind] - set(r["labels"]))
        r["labels"] = {JA[k]: v for k, v in sorted(r["labels"].items(), key=lambda kv: -STRENGTH[kv[0]])}
        r["stronger"] = dict(sorted(r["stronger"].items()))
        out[kind] = r
    return out


def main():
    sys.path[:0] = [os.path.join(os.path.dirname(HERE), "src"), HERE]
    from explain_pipeline import questions as QS
    res = check(QS.decide95)
    bad = 0
    for kind, r in res.items():
        other = {k: v for k, v in r["stronger"].items() if not k.startswith("A3 を")}
        ok = (r["n"] == WANT_COUNTS[kind] and r["diff"] == 0 and r["not_one"] == 0 and r["c_dependent"] == 0
              and not r["unreached"] and not other)
        bad += int(not ok)
        print(f"{kind}: 組み合わせ {r['n']}（指示書 {WANT_COUNTS[kind]}）・違い {r['diff']}・一つに決まらない {r['not_one']}・"
              f"C で札が変わる {r['c_dependent']}・届かない札 {r['unreached'] or 'なし'}・札 {json.dumps(r['labels'], ensure_ascii=False)}")
        print(f"  「はい」を弱めて強くなる：{sum(r['stronger'].values())}（A3 のほか {sum(other.values())}）"
              + (f"　{json.dumps(r['stronger'], ensure_ascii=False)}" if r["stronger"] else ""))
    print("すべて合う（強くなるのは A3 を弱めたときだけ）" if not bad else "合わないところがある")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
