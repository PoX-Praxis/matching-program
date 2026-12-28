"""指示書97 §1：規則 q95-v3（機械の決まり M1〜M4 → M5 → M6 → 判定表。判定表の直しは渡す言葉があるときだけ）を、questions.py とは別に書いた
このプログラムで、全組み合わせについて確かめる。モデルは走らせない（費用 0）。数だけを出す。

- 組み合わせ：種類ごとの答え（行い 27・物など 9・関心 27・両方 243。答えはどれも「はい」「いいえ」「わからない」）×
  相手の見る部分の語の有り無し 6 つ（「好き」など・「関心」「興味」・広すぎる語・渡す言葉・「〜を紹介できる」で終わる・相手の部品が関心の欄）×
  求めに「紹介」などがあるか ＝ 128 通り。C は札に効かないこと（追補1）も、判定表だけで確かめる（行い 81・物など 27・関心 81・両方 729）
- ここでの書き方は、指示書91 §4-3・指示書95 §2・§3・指示書97 §1 の文を、上から読む形で書き直したもの（questions.py のコードは読まない・使わない）。
  見る部分の文は、語の有り無しから「・」でつないで作る（例：好き・関わ・貸・紹介できる）
- 確かめること（指示書97 §1）
  1. 札が一つに決まる：この書き方と questions.machine_rules97 ＋ questions.decide97 が、全組み合わせで同じ答え・同じ札
  2. M5 と M6 は札を強くしない：M1〜M4 だけを当てた札と比べて、M5・M6 を足した札が強くならない（M5 だけ・M6 だけ・両方で数える）。
     札の強さ：つながりのある札の順（同じ ＞ 一部 ＞ 補う、同じ関心 ＞ 同じ領域の行い）。わからない と 関係なし は、どちらもつながりの無い札として 0 に数え、
     その間の動き（M5 で I3 を「はい」にして 関係なし → わからない になるなど）は別に数えて出す
  3. 当てる順：M1〜M4・M5・M6 の順を入れ替えたとき、答えが変わる組み合わせの数
  4. 判定表の直し（渡す言葉）：渡す言葉の有り無しで札が変わる組み合わせ（行い・A3 が「はい」・A1 か A2 が「はい」のときだけのはず）と、C で札が変わらないこと
使い方:  python scripts/t97_table_check.py   （1 が合わない・2 で強くなる・4 が指示書の形でなければ、終わりの値 1）"""
import itertools
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
V = ("はい", "いいえ", "わからない")
YES, NO, UNK = V
QUESTIONS = {"行い": ["A1", "A2", "A3"], "物など": ["B1", "B2"], "関心": ["I1", "I2", "I3"], "両方": ["A1", "A2", "A3", "B1", "B2"]}
FLAGS = ("like", "interest", "broad", "give", "intro", "offer_interest", "need_intro")
WORD = {"like": "好き", "interest": "関心", "broad": "関わ", "give": "貸"}
STRENGTH = {"same_kind": 3, "partial": 2, "relational": 1, "same_interest": 3, "same_field": 2, "unclear": 0, "irrelevant": 0}
JA = {"same_kind": "同じ", "partial": "一部", "relational": "補う", "same_interest": "同じ関心", "same_field": "同じ領域の行い",
      "unclear": "わからない", "irrelevant": "関係なし"}


def m14(kind, a, f):
    """指示書95 §2 の M1〜M4：当たった質問を「いいえ」にする。"""
    a = dict(a)
    if kind == "関心" and not f["offer_interest"] and not f["interest"] and "I1" in a:   # M1
        a["I1"] = NO
    if f["like"] and not f["interest"] and "I1" in a:                                   # M2
        a["I1"] = NO
    if not f["like"] and "I3" in a:                                                     # M3
        a["I3"] = NO
    if f["intro"] and not f["need_intro"]:                                              # M4
        for q in ("A1", "A2", "B1", "B2"):
            if q in a:
                a[q] = NO
    return a


def m5(kind, a, f, ai):
    """指示書97 §1 の M5。ai は AI の答え（決まりの前）。"""
    a = dict(a)
    if kind == "関心" and f["like"] and not f["interest"]:
        a["I1"] = NO
        a["I2"] = NO
        if YES in (ai["I1"], ai["I2"], ai["I3"]):
            a["I3"] = YES
    return a


def m6(kind, a, f, ai):
    a = dict(a)
    if f["broad"]:
        for q in ("A1", "A2", "B1", "B2", "I2"):
            if a.get(q) == YES:
                a[q] = UNK
    return a


def table(kind, a, give):
    """指示書91 §4-3 の判定表と、指示書97 §1 の §3 の直し（行いで A3 が「はい」なら、渡す言葉があるときだけ 補う）。"""
    yes = {q for q in QUESTIONS[kind] if a[q] == YES}
    unknown = {q for q in QUESTIONS[kind] if a[q] == UNK}
    if kind == "行い" and "A3" in yes and give:
        return "relational"
    if kind == "行い":
        hit = "same_kind" if "A1" in yes else "partial" if "A2" in yes else "relational" if "A3" in yes else None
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


def rules(kind, ai, f, order=("m14", "m5", "m6"), use=("m14", "m5", "m6")):
    a = dict(ai)
    for step in order:
        if step not in use:
            continue
        a = m14(kind, a, f) if step == "m14" else (m5 if step == "m5" else m6)(kind, a, f, ai)
    return a


def texts(f):
    """語の有り無しから、相手の見る部分と求めの見る部分の文を作る。"""
    words = [WORD[k] for k in ("like", "interest", "broad", "give") if f[k]]
    offer = "・".join(words + ["紹介できる" if f["intro"] else "できる"])
    need = "人を紹介してほしい" if f["need_intro"] else "相談したい"
    return need, offer


def check(QS):
    out = {}
    for kind, qs in QUESTIONS.items():
        r = {"n": 0, "diff": 0, "not_one": 0, "stronger": Counter(), "none_moves": Counter(), "order_diff": 0, "give_changes": Counter(),
             "c_dependent": 0, "labels": Counter()}
        for rest in itertools.product(V, repeat=len(qs)):
            ai = dict(zip(qs, rest))
            for bits in itertools.product((False, True), repeat=len(FLAGS)):
                f = dict(zip(FLAGS, bits))
                r["n"] += 1
                a = rules(kind, ai, f)
                want = table(kind, a, f["give"])
                need, offer = texts(f)
                got_a, _changed = QS.machine_rules97(kind, ai, need, offer, f["offer_interest"])
                got = QS.decide97(kind, got_a, QS.has_give(offer))
                r["diff"] += int(got_a != a or got[0] != want)
                r["not_one"] += int(not (isinstance(got, tuple) and got[0] in JA))
                r["labels"][want] += 1
                base = table(kind, rules(kind, ai, f, use=("m14",)), f["give"])          # M1〜M4 だけ
                for name, use in (("M5", ("m14", "m5")), ("M6", ("m14", "m6")), ("M5・M6", ("m14", "m5", "m6"))):
                    lab = table(kind, rules(kind, ai, f, use=use), f["give"])
                    if STRENGTH[lab] > STRENGTH[base]:
                        r["stronger"][f"{name}：{JA[base]}→{JA[lab]}"] += 1
                    elif lab != base and STRENGTH[lab] == STRENGTH[base] == 0:
                        r["none_moves"][f"{name}：{JA[base]}→{JA[lab]}"] += 1
                if any(rules(kind, ai, f, order=o) != a for o in itertools.permutations(("m14", "m5", "m6"))):
                    r["order_diff"] += 1
                g = table(kind, a, True), table(kind, a, False)
                if g[0] != g[1]:
                    r["give_changes"][f"渡す言葉 あり {JA[g[0]]}・なし {JA[g[1]]}"] += 1
        for rest in itertools.product(V, repeat=len(qs)):                     # C は札に効かない（判定表だけ）
            base = dict(zip(qs, rest))
            for give in (False, True):
                if len({QS.decide97(kind, dict(base, **({"C": c} if c else {})), give)[0] for c in V + (None,)}) > 1:
                    r["c_dependent"] += 1
        r["labels"] = {JA[k]: v for k, v in sorted(r["labels"].items(), key=lambda kv: (-STRENGTH[kv[0]], kv[0]))}
        for k in ("stronger", "none_moves", "give_changes"):
            r[k] = dict(sorted(r[k].items()))
        out[kind] = r
    return out


def give_ok(kind, a_changes):
    """渡す言葉で札が変わるのは、行いで A3 が「はい」・A1 か A2 が「はい」のときだけ（同じ・一部 → 補う）。"""
    if kind != "行い":
        return not a_changes
    return set(a_changes) <= {"渡す言葉 あり 補う・なし 同じ", "渡す言葉 あり 補う・なし 一部"}


def main():
    sys.path[:0] = [os.path.join(os.path.dirname(HERE), "src"), HERE]
    from explain_pipeline import questions as QS
    res = check(QS)
    bad = 0
    for kind, r in res.items():
        ok = r["diff"] == 0 and r["not_one"] == 0 and not r["stronger"] and r["c_dependent"] == 0 and give_ok(kind, r["give_changes"])
        bad += int(not ok)
        print(f"{kind}: 組み合わせ {r['n']}・違い {r['diff']}・一つに決まらない {r['not_one']}・C で札が変わる {r['c_dependent']}・"
              f"当てる順で答えが変わる {r['order_diff']}・札 {json.dumps(r['labels'], ensure_ascii=False)}")
        print(f"  M5・M6 で強くなる：{sum(r['stronger'].values())}" + (f"　{json.dumps(r['stronger'], ensure_ascii=False)}" if r["stronger"] else ""))
        print(f"  つながりの無い札の間の動き：{sum(r['none_moves'].values())}"
              + (f"　{json.dumps(r['none_moves'], ensure_ascii=False)}" if r["none_moves"] else ""))
        print(f"  渡す言葉で札が変わる：{sum(r['give_changes'].values())}"
              + (f"　{json.dumps(r['give_changes'], ensure_ascii=False)}" if r["give_changes"] else ""))
    print("すべて合う（M5・M6 は札を強くしない）" if not bad else "合わないところがある")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
