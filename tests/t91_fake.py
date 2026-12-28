"""指示書91 の偽の推論先（テストと手元の通しで使う。モデルは走らせない）。
- 求めの質問・組の質問には、プロンプトの答えの形（最後の行）の欄だけを、同じプロンプトには同じ値で答える
  （「はい」の語句は見る部分の文をそのまま写す。それ以外は空）
- 選ぶ段のプロンプトには test_t80 の fake_answer で答える
- inject(番号, プロンプト, スキーマの名前) が返す種類の崩れを、わざと入れる：
  形の失敗 json（JSON が崩れる）・missing（欄が欠ける）・value（答えの値が違う）・length（上限で止まる）・error（推論先の誤り）
  語句の間違い q_empty（空）・q_absent（原文に無い）・q_nooverlap（見る部分と重ならない）・q_short（短すぎる）・q_need（need_quote が原文に無い）
  語句の間違いを入れる回は、答えをすべて「はい」にする（下げるのが見えるように）
  条件（追補1）c_no・c_unk：答えをすべて「はい」（語句は正しく写す）にして、C だけを「いいえ」「わからない」にする
- 指示書95 の聞き直しの質問 R：R_quote は求めの見る部分を写す（「はい」のとき）。r_no・r_yes・r_unk で R の答えを決められる"""
import hashlib
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

from explain_pipeline import questions as QS  # noqa: E402

FORM = ("json", "missing", "value", "length", "error")
QUOTE = ("q_empty", "q_absent", "q_nooverlap", "q_short", "q_need")
COND = {"c_no": QS.NO, "c_unk": QS.UNK}
R_KINDS = {"r_no": QS.NO, "r_yes": QS.YES, "r_unk": QS.UNK}    # 指示書95 の R の答えを決める
_H = (lambda s: int(hashlib.sha256(s.encode("utf-8")).hexdigest()[:8], 16))
WEIGHTS = {"N1": (6, 2, 2), "N2": (3, 6, 1), "N3": (2, 6, 2), "C": (7, 2, 1)}   # はい・いいえ・わからない の重み（十のうち）
WEIGHT_Q = (3, 5, 2)


def _pick(key, w):
    x = _H(key) % 10
    return QS.YES if x < w[0] else QS.NO if x < w[0] + w[1] else QS.UNK


def _between(prompt, a, b):
    i = prompt.find(a)
    j = prompt.find(b, i + len(a))
    return prompt[i + len(a):j] if i >= 0 and j >= 0 else ""


def parse_prompt(prompt):
    """偽の推論先が読むもの：段（need・pair・select）・答えの欄・文と見る部分。"""
    s = QS.sections()
    fields = re.findall(r'"([A-Za-z0-9_]+)": "…"', prompt.rstrip().splitlines()[-1])
    if prompt.startswith(s["NEED"].split("@@")[0]):
        sent = _between(prompt, "文の全体：「", "」\n見る部分：「")
        part = _between(prompt, "」\n見る部分：「", "」\n\n質問ごとに")
        return {"stage": "need", "fields": fields, "sentence": sent, "part": part, "need_part": part}
    if prompt.startswith(s["PAIR"].split("@@")[0]) or prompt.startswith(QS.sections(QS.SHA256_V03)["PAIR R"].split("@@")[0]):
        return {"stage": "pair", "fields": fields,
                "need_sentence": _between(prompt, "求めの文：「", "」\n　見る部分：「"),
                "need_part": _between(prompt, "」\n　見る部分：「", "」\n相手の文：「"),
                "sentence": _between(prompt, "相手の文：「", "」\n　見る部分：「"),
                "part": _between(prompt, "相手の文：「" + _between(prompt, "相手の文：「", "」\n　見る部分：「") + "」\n　見る部分：「",
                                 "」\n\n「見る部分」について")}
    return {"stage": "select", "fields": []}


def outside(sentence, part):
    """一文の中で、見る部分と重ならない 2 字以上の文字列（無ければ None）。"""
    i = sentence.find(part)
    for t in (sentence[:i], sentence[i + len(part):]):
        t = QS.norm_quote(t)
        if len(t) >= 2:
            return t
    return None


def answer(prompt, kind=None):
    """返り値: (考える部分, 出力の文, finish_reason)。"""
    p = parse_prompt(prompt)
    if p["stage"] == "select":
        from test_t80_explain_pipeline import fake_answer
        r, t = fake_answer(prompt)
        return r, t, "stop"
    if kind == "length":
        return "考えた。" * 5, '{"need_quote": "', "length"
    if kind == "json":
        return "考えた。", '{"N1_quote": "' + p["part"][:4] + '", "N1": はい,', "stop"
    d = {}
    for f in p["fields"]:
        if f.endswith("_quote"):
            continue
        d[f] = QS.YES if (kind in QUOTE or kind in COND) else _pick(prompt + f, WEIGHTS.get(f, WEIGHT_Q))
        if kind in COND and f == "C":
            d[f] = COND[kind]
        if kind in R_KINDS and f == "R":
            d[f] = R_KINDS[kind]
    out = {}
    for f in p["fields"]:
        if f == "need_quote":
            out[f] = "架空の語句はどこにも無い" if kind == "q_need" else p["need_part"]
        elif f == "R_quote":                                  # 指示書95：足りないものの語句は、求めの文から写す
            out[f] = p["need_part"] if d.get("R") == QS.YES else ""
        elif f.endswith("_quote"):
            q = f[:-6]
            if d.get(q) != QS.YES:
                out[f] = ""
            elif kind == "q_empty":
                out[f] = ""
            elif kind == "q_absent":
                out[f] = "架空の語句はどこにも無い"
            elif kind == "q_nooverlap":
                out[f] = outside(p["sentence"], p["part"]) or "重ならない語句が無い"
            elif kind == "q_short":
                out[f] = p["part"][:1]
            else:
                out[f] = p["part"]
        else:
            out[f] = d[f]
    if kind == "missing":
        out.pop([f for f in p["fields"] if not f.endswith("_quote")][-1])
    if kind == "value":
        out[[f for f in p["fields"] if not f.endswith("_quote")][0]] = "たぶん"
    return "質問に答えた。", json.dumps(out, ensure_ascii=False), "stop"


class FakeQ:
    """偽の推論先（runner の endpoint）。calls に段・スキーマの名前・崩れの種類を残す（文は残さない）。"""

    def __init__(self, inject=None, keep_prompts=False):
        self.inject, self.calls, self.n = inject, [], 0
        self.prompts = [] if keep_prompts else None

    def complete(self, prompt, max_tokens, schema=None, **kw):
        """kw：effort（指示書92 の explain-v11-low の質問の段だけ）。渡されたら calls に残す。"""
        i = self.n
        self.n += 1
        p = parse_prompt(prompt)
        if self.prompts is not None:
            self.prompts.append(prompt)
        kind = self.inject(i, prompt, (schema or {}).get("name")) if self.inject else None
        self.calls.append({"i": i, "stage": p["stage"], "schema": (schema or {}).get("name"), "inject": kind, "max_tokens": max_tokens,
                           **({"effort": kw["effort"]} if "effort" in kw else {})})
        if p["stage"] != "select" and schema is None:
            raise AssertionError("質問の段にスキーマが無い")
        if kind == "error":
            raise ConnectionError("偽の推論先の誤り")
        t = time.time()
        reasoning, text, finish = answer(prompt, kind)
        return {"text": text, "reasoning": reasoning, "finish_reason": finish,
                "usage": {"prompt_tokens": len(prompt), "completion_tokens": len(text) + len(reasoning)}, "timings": None,
                "t_send": t, "t_first": t, "t_first_content": t, "t_end": t + 0.001}
