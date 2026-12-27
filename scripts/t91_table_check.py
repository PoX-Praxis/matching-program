"""指示書91 §7 順1：判定表（questions.decide）を、判定表とは別に書いたこのプログラムで、全組み合わせについて確かめる。
モデルは走らせない（費用 0）。数だけを出す。

- 組み合わせ：行い（A1・A2・A3・C）81・物など（B1・B2・C）27・関心（I1・I2・I3・C）81・両方（A1・A2・A3・B1・B2・C）729
  （答えはどれも「はい」「いいえ」「わからない」の 3 つ。C を聞かないときは機械が「はい」とするので、C も 3 つに数える）
- ここでの書き方は、指示書91 §4-3 の文を、条件ごとに上から読む形で書き直したもの（questions.py のコードは読まない・使わない）
  1. はじめに「はい」になった質問のラベル（両方は、A1 と B1 が両方はい → 同じ、A1・A2・B1・B2 のどれか → 一部、A3 → 補う）
  2. 「はい」が無く、C を除く質問に「わからない」があれば、わからない
  3. C を除く質問がすべて「いいえ」なら、関係なし
  4. 追補1（q91-v2）：C はラベルを下げない（関心の I3 は、はじめから「わからない」）。印を付ける：C が「いいえ」→ 違う、
     「わからない」→ 分からない、「はい」と C を聞かないとき → なし。今の機械の条件の確かめが当たれば 違う。
     印は同じ・一部・補う・同じ関心・同じ領域のときだけ、ほかは なし
- 追補1 §2 の確かめ：C 以外の答えが同じなら、C を変えても（聞かないときも）ラベルが同じこと
使い方:  python scripts/t91_table_check.py   （違いが 1 つでもあれば終わりの値 1）"""
import itertools
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

V = ("はい", "いいえ", "わからない")
NOT_ASKED = None                  # C を聞かないとき
FLAGGED = ("same_kind", "partial", "relational", "same_interest", "same_field")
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
    # 4. 条件はラベルを下げない（追補1）
    return hit


def expected_flag(label, c, clash=False):
    """条件の印（追補1 §2）。"""
    if label not in FLAGGED:
        return "なし"
    if clash or c == "いいえ":
        return "違う"
    return "分からない" if c == "わからない" else "なし"


def check(decide, flag=None):
    """decide（questions.decide）と flag（questions.condition_flag）を全組み合わせで比べる。
    返り値: {種類: {"n", "diff", "flag_diff", "c_dependent", "labels", "flags"}}。c_dependent は、C 以外の答えが同じで、
    C（聞かないときを含む）を変えるとラベルが変わる組み合わせの数（追補1 では 0）。flag_diff は機械の条件の確かめの当たり・外れの両方で数える。"""
    out = {}
    for kind, qs in QUESTIONS.items():
        res = {"n": 0, "diff": 0, "flag_diff": 0, "c_dependent": 0, "labels": {}, "flags": {}}
        for rest in itertools.product(V, repeat=len(qs)):
            got_by_c = set()
            for c in V + (NOT_ASKED,):
                a = dict(zip(qs, rest), **({"C": c} if c is not NOT_ASKED else {}))
                got = decide(kind, a)[0]
                got_by_c.add(got)
                if flag is not None:
                    for clash in (False, True):
                        res["flag_diff"] += int(flag(got, c, clash) != expected_flag(got, c, clash))
                if c is NOT_ASKED:
                    continue
                want = expected(kind, a)
                res["n"] += 1
                res["diff"] += int(want != got)
                res["labels"][want] = res["labels"].get(want, 0) + 1
                f = expected_flag(want, c)
                res["flags"][f] = res["flags"].get(f, 0) + 1
            res["c_dependent"] += int(len(got_by_c) > 1)
        res["labels"] = dict(sorted(res["labels"].items()))
        res["flags"] = dict(sorted(res["flags"].items()))
        out[kind] = res
    return out


def main():
    sys.path[:0] = [os.path.join(os.path.dirname(HERE), "src"), HERE]
    from explain_pipeline import questions as QS
    res = check(QS.decide, QS.condition_flag)
    bad = 0
    for kind, r in res.items():
        ok = r["n"] == WANT_COUNTS[kind] and r["diff"] == 0 and r["flag_diff"] == 0 and r["c_dependent"] == 0
        bad += int(not ok)
        print(f"{kind}: 組み合わせ {r['n']}（指示書 {WANT_COUNTS[kind]}）・違い {r['diff']}・印の違い {r['flag_diff']}・"
              f"C でラベルが変わる {r['c_dependent']}・ラベル {json.dumps(r['labels'], ensure_ascii=False)}・"
              f"印 {json.dumps(r['flags'], ensure_ascii=False)}")
    print("すべて同じ" if not bad else "違いがある")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
