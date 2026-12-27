"""指示書91 §7 順1：判定表（questions.decide）を、判定表とは別に書いたこのプログラムで、全組み合わせについて確かめる。
モデルは走らせない（費用 0）。数だけを出す。

- 組み合わせ：行い（A1・A2・A3・C）81・物など（B1・B2・C）27・関心（I1・I2・I3・C）81・両方（A1・A2・A3・B1・B2・C）729
  （答えはどれも「はい」「いいえ」「わからない」の 3 つ。C を聞かないときは機械が「はい」とするので、C も 3 つに数える）
- ここでの書き方は、指示書91 §4-3 の文を、条件ごとに上から読む形で書き直したもの（questions.py のコードは読まない・使わない）
  1. はじめに「はい」になった質問のラベル（両方は、A1 と B1 が両方はい → 同じ、A1・A2・B1・B2 のどれか → 一部、A3 → 補う）
  2. 「はい」が無く、C を除く質問に「わからない」があれば、わからない
  3. C を除く質問がすべて「いいえ」なら、関係なし
  4. ラベルが付いても、C が「はい」でなければ、わからない（関心の I3 は、はじめから「わからない」）
使い方:  python scripts/t91_table_check.py   （違いが 1 つでもあれば終わりの値 1）"""
import itertools
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

V = ("はい", "いいえ", "わからない")
QUESTIONS = {"行い": ["A1", "A2", "A3"], "物など": ["B1", "B2"], "関心": ["I1", "I2", "I3"], "両方": ["A1", "A2", "A3", "B1", "B2"]}
WANT_COUNTS = {"行い": 81, "物など": 27, "関心": 81, "両方": 729}


def expected(kind, a):
    """a: {質問: 答え}（C を含む）。返り値: ラベルの名前。指示書91 §4-3 を上から読んだ形。"""
    yes = {q for q in QUESTIONS[kind] if a[q] == "はい"}
    unknown = {q for q in QUESTIONS[kind] if a[q] == "わからない"}
    # 1. はじめに「はい」になった質問
    if kind == "行い":
        hit = "same_kind" if "A1" in yes else "partial" if "A2" in yes else "relational" if "A3" in yes else None
    elif kind == "物など":
        hit = "same_kind" if "B1" in yes else "partial" if "B2" in yes else None
    elif kind == "関心":
        hit = "same_interest" if "I1" in yes else "same_field" if "I2" in yes else "わからない(I3)" if "I3" in yes else None
    else:
        if {"A1", "B1"} <= yes:
            hit = "same_kind"
        elif yes & {"A1", "A2", "B1", "B2"}:
            hit = "partial"
        elif "A3" in yes:
            hit = "relational"
        else:
            hit = None
    if hit is None:
        # 2. と 3.
        return "unclear" if unknown else "irrelevant"
    if hit == "わからない(I3)":
        return "unclear"
    # 4. 条件
    return hit if a["C"] == "はい" else "unclear"


def check(decide):
    """decide（questions.decide）を全組み合わせで比べる。返り値: {種類: {"n", "diff", "labels"}}。"""
    out = {}
    for kind, qs in QUESTIONS.items():
        res = {"n": 0, "diff": 0, "labels": {}}
        for combo in itertools.product(V, repeat=len(qs) + 1):
            a = dict(zip(qs + ["C"], combo))
            want = expected(kind, a)
            got = decide(kind, a)[0]
            res["n"] += 1
            res["diff"] += int(want != got)
            res["labels"][want] = res["labels"].get(want, 0) + 1
        res["labels"] = dict(sorted(res["labels"].items()))
        out[kind] = res
    return out


def main():
    sys.path[:0] = [os.path.join(os.path.dirname(HERE), "src"), HERE]
    from explain_pipeline import questions as QS
    res = check(QS.decide)
    bad = 0
    for kind, r in res.items():
        ok = r["n"] == WANT_COUNTS[kind] and r["diff"] == 0
        bad += int(not ok)
        print(f"{kind}: 組み合わせ {r['n']}（指示書 {WANT_COUNTS[kind]}）・違い {r['diff']}・ラベル {json.dumps(r['labels'], ensure_ascii=False)}")
    print("すべて同じ" if not bad else "違いがある")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
