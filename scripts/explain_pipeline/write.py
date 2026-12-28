"""文を書く段（指示書99・explain-v15・規則の版 WRITE_VERSION）。段5 だけを小さくする：選ぶのは機械、AI には選んだ組の二つの文だけ、
文の骨組みは機械。段4（質問・機械の決まり・判定表）は explain-v14 のまま（このファイルは使わない）。

- 1-1 根拠の組を選ぶ（機械）：目的ごとに、確かめの後のラベル（条件の印が違う・分からないの組と、否定の句だけの求めの組は、
  もう外してある）から候補を作り、決まった順に並べて 2 組まで取る（choose）
- 1-2 目的の状態（機械）：選んだ組があれば explained か open（欠かせない要素に候補の組が無い）。分からないことは、求める相手の要素の
  うち候補の組が 1 つも無いもの（根拠に出た要素は並べない）。選んだ組が無ければ not_covered（今までどおり「分かりません」）
- 1-3 AI に聞くこと：1 回に 1 組。選んだ組の求めと相手の「元の一文」と「見る部分」だけを渡す（prompt）。答えは who・need の 2 欄だけの
  JSON スキーマで縛る。1 回の上限は MAX_TOKENS。送り直さない
- 1-4 文を組み立てる（機械）：形 A（AI が整えた言い方）を確かめ 1〜6 と C1・C2・C2b に通るときだけ使い、外れたら形 B（AI を使わない
  決まった形）、形 B も今の確かめ（6・C1・C2）に外れたら最後の文（FALLBACK）。文の確かめだけを理由に目的の説明を消さない（assemble）。
  C2 はカードでも今のまま当たる（guards.guard_card）。カードで当たると ① がまるごと落ちるので、組ごとに先に当てて形 B に替える
- C1（この版）：① を書いた段の型の言い回しで見る（v0.3・v0.4 は選ぶ段の型、この版は 1-4 の表の型。C1_ENDS）。
  1-4 の表の「共鳴・ほか」と最後の文は「関われる可能性があります」で終わる（補完と共鳴の両方の型）ので、共鳴の目的でも C1 に当たらない
- 記録（count）には数だけ。文（一文・見る部分・AI の答え・組み立てた文）は outputs にだけ入れる

規則の版 w100-v1（指示書100 §1-1・explain-v16）＝ w99-v1 ＋ 次の a〜d（rules を渡したときだけ。w99-v1 の動きは前と同じ）：
- a 求めの見る部分が「人」で終わるときは、AI の need を使わず見る部分のまま（need の確かめ＝終わりの形・元の一文に無い語・見る部分の語・
  否定・長さ・空はしない。who の確かめは今のまま）
- b「役立つものを提供できる」は根拠の種類が資源のときだけ（補う・同じ のどちらも、資源でなければ「関われる」）
- c 共鳴の目的の「という［求め／関心］に」は、求めが関心のときだけ「関心」（目的の文と、「関心」「興味」がある求める相手の文）。ほかは「求め」
- d 形 B の句が一文の途中で切れていれば（見る部分の終わりが、句点と空白を除いた一文の終わりと違えば）元の一文を入れる（相手・求めとも。
  一文が 80 字を超えるときだけ見る部分のまま）。形 B の確かめ（6・C1・C2）は入れた一文で当て、外れたら見る部分の形 B、それも外れたら最後の文"""
import hashlib
import json
import re
from collections import Counter

from . import card as CD
from . import guards as GD
from . import prompts as PR
from . import questions as QS
from .card import X

WRITE_VERSION = "w99-v1"
W100 = "w100-v1"                  # 指示書100 §1-1（explain-v16）
WRITE_VERSIONS = (WRITE_VERSION, W100)
FILE = PR.WRITE_FILE
SHA256 = PR.WRITE_SHA256          # 指示書99 §1-3 の文（一字もこのまま。直さない）
PLACES = ("OFFER_SENTENCE", "OFFER_PART", "NEED_SENTENCE", "NEED_PART")
SCHEMA_NAME = "write"
SCHEMA = {"type": "object", "properties": {"who": {"type": "string"}, "need": {"type": "string"}},
          "required": ["who", "need"], "additionalProperties": False}
SCHEMA_SHA256 = hashlib.sha256(json.dumps(SCHEMA, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
MAX_TOKENS = 300
FIELD_MAX = 80                     # 確かめ 1：who・need は、それぞれ 80 字以内
SENTENCE_MAX = 80                  # d（w100-v1）：一文がこれを超えるときだけ、形 B は見る部分のまま
INTEREST_WORDS = ("関心", "興味")   # c（w100-v1）：この語がある求める相手の文は、関心とみる

# 1-1 の表：目的の種類ごとの候補のラベル（並べる順）。一部は、求めの側が求める相手の文（necessity）のときだけ
ORDER = {"補完": ("same_kind", "partial", "relational", "same_interest"),
         "共鳴": ("same_interest", "same_field", "same_kind", "partial", "relational")}
BASIS_ORDER = ("経験", "資源", "能力", "申告", "関心")
# 1-4 の表：(目的の種類, ラベル, 根拠が資源か) → (［求め／関心］, ［終わり］)
END_RELATE = "関われる可能性があります"
END_PROVIDE = "役立つものを提供できる可能性があります"
END_PART = "一部に関われる可能性があります"
END_SAME_INTEREST = "同じ関心を持つ相手になれる可能性があります"
END_SAME_FIELD = "同じことに取り組む相手になれる可能性があります"
FALLBACK = "{O}は、{N}のこの目的に、関われる可能性があります。"
# C1（この版）：その種類の目的の ① に、あってはいけない語尾（もう一方の種類だけの語尾。「関われる」は両方の型）
C1_ENDS = {"補完": (END_SAME_INTEREST, END_SAME_FIELD),
           "共鳴": ("補える可能性があります", "提供できる可能性があります", END_PART)}
# 確かめの理由（数えるときの名前）
FAILS = {"1": "読めない・空・80 字より長い", "2": "終わりの形", "3": "元の一文に無い語", "4": "見る部分の語が無い",
         "5": "否定が消えた・増えた", "6": "禁止の語・連絡先・名前・「あなた」・数字", "C1": "目的の種類と文の終わり",
         "C2": "相手の求めの語の並び", "C2b": "相手の側の語"}
NEG_LEMMAS = ("ない", "無い", "無し", "ず", "ぬ")
_EDGE_END = re.compile(r"[。．.\s　]+$")
_DIGITS = re.compile(r"[0-9０-９]+")
_PH = re.compile(r"@@([A-Z_]+)@@")


# ── プロンプト（1-3） ────────────────────────────────────────────────────────────
_TPL = None


def template():
    global _TPL
    if _TPL is None:
        _TPL = PR.template(FILE, SHA256)
        if sorted(set(_PH.findall(_TPL))) != sorted(PLACES):
            raise ValueError("書く段のプロンプトの置き場所が違う")
    return _TPL


def prompt(nu, ou):
    """1 組のプロンプト。nu・ou：求め・相手の一文と見る部分（questions.unit の形）。置き場所は 1 回だけ置き換える
    （人の文に @@…@@ があっても読み直さない）。渡すのは二つの一文と見る部分だけ（名前・番号・見出し・ラベルは渡さない）。"""
    v = {"OFFER_SENTENCE": ou["sentence"], "OFFER_PART": ou["part"], "NEED_SENTENCE": nu["sentence"], "NEED_PART": nu["part"]}
    return _PH.sub(lambda m: v[m.group(1)], template())


def _parse(r):
    s = str((r or {}).get("text") or "")
    i, j = s.find("{"), s.rfind("}")
    try:
        return json.loads(s[i:j + 1]) if i >= 0 and j > i else None
    except ValueError:
        return None


def read(r, need_part=None):
    """1 回の答え → (読めない理由 か None, who, need)。理由：error・length・json・empty・too_long。
    need_part（w100-v1 の a）：渡せば AI の need を読まず、need はこの見る部分のまま（need の空・長さは見ない）。"""
    if r is None or r.get("text") is None:
        return "error", None, None
    if r.get("finish_reason") == "length":
        return "length", None, None
    d = _parse(r)
    if not isinstance(d, dict):
        return "json", None, None
    who, need = d.get("who"), (d.get("need") if need_part is None else need_part)
    if not isinstance(who, str) or not isinstance(need, str) or not who.strip() or not need.strip():
        return "empty", None, None
    who, need = who.strip(), need.strip()
    if len(who) > FIELD_MAX or (need_part is None and len(need) > FIELD_MAX):
        return "too_long", who, need
    return None, who, need


# ── 1-1・1-2（機械） ─────────────────────────────────────────────────────────────
def _field(a):
    return a["field"].split("#")[0]


def _rel(label, R):
    """カードの関係（R1〜R4）。今の決まりのまま（card.base_purposes と同じ）：同じ関心は R4、ほかは根拠の種類、
    同じ領域の行いで根拠が無く相手が関心の部品なら R4。決まらなければ None。"""
    rel = "R4" if label == "same_interest" else CD.REL5.get(R.get("basis"))
    if label == "same_field" and not rel and R["kind"] == "関心":
        rel = "R4"
    return rel


def candidates(p, ldir, labels, A, F, META):
    """目的 p（prompts.purposes の 1 つ）の候補の組（1-1）。並べた順の [{cand, need, offer, field, label, label_model, basis, rel,
    necessity, must}]。外すもの：表に無いラベル・目的の文の「一部」・関係の名前が決まらない組・引用が原文に無い組・
    句に連絡先がある組・否定の句だけの求め（もう外してあるが、念のため）。"""
    allowed = ORDER.get(p["kind"], ())
    pos = {aid: i for i, aid in enumerate(A)}
    out = []
    for v in labels.values():
        c = v["cand"]
        if c["dir"] != ldir or c["cell"] != "A" or c["left"] not in p["side_ids"]:
            continue
        lab = v["final"]
        if lab not in allowed:
            continue
        L, R = A[c["left"]], A[c["right"]]
        nec = _field(L).split(".")[1] == "necessity"
        if lab == "partial" and not nec:                                  # 目的の文の部品の「一部」は候補にしない
            continue
        rel = _rel(lab, R)
        if not rel or X.relation_group(p["kind"], {"offer_ref": CD.card_ref(R["field"], R["who"])}) is None:
            continue                                                      # 関係の名前が決まらない
        if GD.negation_only(L["text"], F.get(_field(L), "")):
            continue
        if any(q["text"] not in F.get(_field(q), "") or X.CONTACT.search(q["text"]) for q in (L, R)):
            continue                                                      # 根拠の組そのものが今の確かめに落ちる
        basis = R.get("basis") or ("関心" if R["kind"] == "関心" else "")
        out.append({"cand": c["pair"], "need": L["id"], "offer": R["id"], "field": _field(L), "label": lab, "label_model": v.get("link"),
                    "basis": basis, "rel": rel, "necessity": nec, "must": bool(META.get(_field(L), {}).get("必須"))})
    out.sort(key=lambda x: (not x["necessity"], not x["must"], allowed.index(x["label"]),
                            BASIS_ORDER.index(x["basis"]) if x["basis"] in BASIS_ORDER else len(BASIS_ORDER),
                            pos[x["need"]], pos[x["offer"]]))
    return out


def choose(kind, cands):
    """上から 2 組まで（1-1）。2 組目は、求めの要素（欄）も相手の部品も 1 組目と違うもの。補完の目的は、同じ関心だけでは説明を出さない
    （1 組目は同じ関心でない組の一番上。同じ関心は 2 組目にだけなれる。同じ関心の組しか無ければ選ばない）。"""
    if kind == "補完":                                                     # 1 組目は同じ関心でない組の一番上（同じ関心だけなら選ばない）
        first = next((c for c in cands if c["label"] != "same_interest"), None)
    else:
        first = cands[0] if cands else None
    if first is None:
        return []
    second = next((c for c in cands if c is not first and c["field"] != first["field"] and c["offer"] != first["offer"]), None)
    return [first] + ([second] if second else [])


def plan(sel_pid, need_who, ldir, labels, atoms, F, META, bound_for=()):
    """1 つの向き（need_who の目的 × 相手）の、目的ごとの選び（1-1）と状態（1-2）。AI には聞かない。
    返り値: [{pid, n, field, title, kind, candidates, chosen, status, missing, unknown}]（missing は欄、unknown は部品の id）。"""
    if bound_for:
        raise ValueError("書く段は、縛りの目的（bound_for）を扱わない")
    A = {a["id"]: a for a in atoms}
    out = []
    for p in PR.purposes(atoms, F, META, need_who):
        cs = candidates(p, ldir, labels, A, F, META)
        chosen = choose(p["kind"], cs)
        covered = {c["field"] for c in cs}
        musts = [f for f in p["needs"] if META.get(f, {}).get("必須")]
        missing = [f for f in musts if f not in covered]
        status = ("open" if missing else "explained") if chosen else "not_covered"
        shown = {c["field"] for c in chosen}
        unknown = [aid for aid in p["side_ids"] if _field(A[aid]).startswith(f"{need_who}.necessity.")
                   and _field(A[aid]) not in covered and _field(A[aid]) not in shown
                   and not GD.negation_only(A[aid]["text"], F.get(_field(A[aid]), ""))]
        title = p["title"] if p["field"] else CD.need_title(F, META, need_who)
        out.append({"pid": p["pid"], "n": p["n"], "field": p["field"], "title": title, "kind": p["kind"], "dir": sel_pid,
                    "need_who": need_who, "candidates": [c["cand"] for c in cs], "chosen": [dict(c) for c in chosen],
                    "status": status, "missing": missing, "unknown": unknown})
    return out


# ── 1-4（機械） ──────────────────────────────────────────────────────────────────
def ending(kind, label, basis, rules=WRITE_VERSION, interest=True):
    """1-4 の表：(［求め／関心］, ［終わり］)。補完の同じ関心（2 組目）は［求め］・［関われる］。
    w100-v1：b 補う（relational）も資源のときだけ「役立つものを提供できる」・c 共鳴の［関心］は interest（求めが関心）のときだけ。"""
    if kind == "共鳴":
        noun = "関心" if (rules != W100 or interest) else "求め"
        return noun, {"same_interest": END_SAME_INTEREST, "same_field": END_SAME_FIELD}.get(label, END_RELATE)
    if label == "same_kind":
        return "求め", END_PROVIDE if basis == "資源" else END_RELATE
    if rules == W100 and label == "relational":
        return "求め", END_PROVIDE if basis == "資源" else END_RELATE
    return "求め", {"partial": END_PART, "relational": END_PROVIDE}.get(label, END_RELATE)


def is_interest(c, F):
    """c（w100-v1）：求めが関心か。目的の文（共鳴の目的の見出しの文）と、「関心」「興味」がある求める相手の文（必要像の文）。"""
    kind = c["field"].split(".")[1]
    return kind == "purpose" or (kind == "necessity" and any(w in str(F.get(c["field"]) or "") for w in INTEREST_WORDS))


def whole(u):
    """d（w100-v1）：形 B に入れる句。見る部分の終わりが、句点と空白を除いた一文の終わりと違えば（途中で切れていれば）元の一文。
    一文が 80 字を超えるときは見る部分のまま。返り値: (句, 一文に替えたか)。"""
    body = _EDGE_END.sub("", u["sentence"])
    if u["end"] < len(body) and len(clean(u["sentence"])) <= SENTENCE_MAX:
        return u["sentence"], True
    return u["part"], False


def clean(t):
    """見る部分（と AI の言い方）の終わりの句点・空白を除き、中の「」を『』に替える。"""
    t = _EDGE_END.sub("", str(t or "").strip())
    return t.replace("「", "『").replace("」", "』")


def form_a(kind, label, basis, who, need, rules=WRITE_VERSION, interest=True):
    noun, end = ending(kind, label, basis, rules, interest)
    return f"{{O}}は、{clean(who)}で、{{N}}の「{clean(need)}」という{noun}に、{end}。"


def form_b(kind, label, basis, offer_part, need_part, rules=WRITE_VERSION, interest=True):
    noun, end = ending(kind, label, basis, rules, interest)
    return f"{{O}}は「{clean(offer_part)}」と書いていて、{{N}}の「{clean(need_part)}」という{noun}に、{end}。"


def words(text):
    """内容語の辞書形（guards.content。型の言い回しの語も残す。形のための「人」「こと」は guards の _STOP で、
    「する」は非自立の動詞として、もう除かれている）。"""
    return GD.content(text, keep_template=True)


def negated(text):
    """否定（〜ない・〜ず・〜ぬ・無い・無し）があるか（形態素の辞書形で見る）。"""
    return any(t.lemma in NEG_LEMMAS and t.pos1 in ("助動詞", "形容詞") for t in GD._tok(text))


def safe(text, quotes, names):
    """確かめ 6：今の禁止の語・連絡先・「満たせる」・名前・「あなた」（card.bad_text）と、組の句に無い数字。返り値: 外れた理由の一覧。"""
    why = CD.bad_text(text, [n for n in names if n])
    body = text.replace("{N}", "").replace("{O}", "")
    if any(d not in quotes for d in _DIGITS.findall(body)):
        why.append("組の句に無い数字")
    return why


def c1_hit(kind, text):
    return any(e in text for e in C1_ENDS.get(kind, ()))


def c2_hit(text, quotes, ctx):
    """C2（guards.guard_card と同じ決まり）を 1 組の文に当てる：相手自身の求めの部品の並びが文にあり、見る人自身の文・この組の句・
    目的の見出しのどこにも無い。カードで当たると ① がまるごと落ちるので、組み立てる前に当て、当たる組は形 B（形 B も当たれば最後の文）にする。"""
    allowed = list(ctx.get("own") or []) + list(quotes) + [ctx.get("title") or ""]
    return any(GD.shared(text, a, allowed) for a in ctx.get("other_needs") or [])


def c2b_hit(text, offer_sentence):
    """C2b（この版だけ）：文の相手の側（「{O}は」から「{N}の」の前まで）の内容語が、相手の元の一文に無い。"""
    i, j = text.find("{O}は"), text.find("{N}の")
    if i < 0 or j < i:
        return True
    have = set(words(offer_sentence))
    return any(w not in have for w in words(text[i + len("{O}は"):j]))


def need_is_part(nu, rules=WRITE_VERSION):
    """a（w100-v1）：求めの見る部分が「人」で終わるか（終わるときは AI の need を使わず見る部分のまま）。"""
    return rules == W100 and clean(nu["part"]).endswith("人")


def check_a(kind, c, nu, ou, r, names, ctx=None, rules=WRITE_VERSION, interest=True):
    """形 A を使ってよいか（確かめ 1〜6・C1・C2・C2b）。返り値: (形 A の文 か None, 外れた理由の一覧, 読めない理由, who, need)。
    ctx：C2 の材料 {own（見る人＝求める側の文）, other_needs（相手の求めの部品）, title（目的の見出し）}。無ければ C2 は当てない。
    w100-v1 の a：求めの見る部分が「人」で終われば need は見る部分のまま（need の確かめはしない。who の確かめは今のまま）。"""
    a = need_is_part(nu, rules)
    why_read, who, need = read(r, nu["part"] if a else None)
    if why_read:
        return None, ["1"], why_read, who, need
    fails = []
    if not who.endswith("人") or not (a or need.endswith(("こと", "人"))):
        fails.append("2")
    ow, nw = set(words(ou["sentence"])), set(words(nu["sentence"]))
    if any(w not in ow for w in words(who)) or (not a and any(w not in nw for w in words(need))):
        fails.append("3")
    if not (set(words(who)) & set(words(ou["part"]))) or not (a or set(words(need)) & set(words(nu["part"]))):
        fails.append("4")
    if negated(who) != negated(ou["sentence"]) or (not a and negated(need) != negated(nu["sentence"])):
        fails.append("5")
    text = form_a(kind, c["label"], c["basis"], who, need, rules, interest)
    if safe(text, ou["part"] + nu["part"], names):
        fails.append("6")
    if c1_hit(kind, text):
        fails.append("C1")
    if ctx is not None and c2_hit(text, (ou["part"], nu["part"]), ctx):
        fails.append("C2")
    if not fails and c2b_hit(text, ou["sentence"]):
        fails.append("C2b")
    return (None if fails else text), fails, None, who, need


def _b_fails(kind, b, offer, need, names, ctx):
    """形 B の確かめ（6・C1・C2）。offer・need は「　」に入れた句（d では元の一文）。"""
    return (safe(b, offer + need, names) + (["C1"] if c1_hit(kind, b) else [])
            + (["C2"] if ctx is not None and c2_hit(b, (offer, need), ctx) else []))


def assemble(kind, c, nu, ou, r, names, ctx=None, rules=WRITE_VERSION, F=None):
    """1 組の文（1-4）。返り値: {a, a_fail, a_read, ai_who, ai_need, b, b_fail, used, sentence}（ai_who・ai_need は AI の答えのまま）。
    w100-v1：c の［求め／関心］・d の形 B（元の一文の形 B → 見る部分の形 B → 最後の文）。返り値に hits（当たった決まり a〜d）・
    b_whole（元の一文の形 B）・b_whole_fail を足す（w99-v1 の返り値は前のまま）。"""
    interest = is_interest(c, F or {}) if rules == W100 and kind == "共鳴" else True
    a, a_fail, a_read, who, need = check_a(kind, c, nu, ou, r, names, ctx, rules, interest)
    if need_is_part(nu, rules):                                     # a：AI の need は使っていない（記録は AI の答えのまま）
        d = _parse(r) if not a_read else None
        need = d.get("need") if isinstance(d, dict) else None
    b = form_b(kind, c["label"], c["basis"], ou["part"], nu["part"], rules, interest)
    b_fail = _b_fails(kind, b, ou["part"], nu["part"], names, ctx)
    out = {"a": a, "a_fail": a_fail, "a_read": a_read, "ai_who": who, "ai_need": need, "b": b, "b_fail": b_fail}
    if rules != W100:
        used = "A" if a else ("B" if not b_fail else "fallback")
        return {**out, "used": used, "sentence": a or (b if not b_fail else FALLBACK)}
    (op, oc), (np_, nc) = whole(ou), whole(nu)
    bw = form_b(kind, c["label"], c["basis"], op, np_, rules, interest) if (oc or nc) else None
    bw_fail = _b_fails(kind, bw, op, np_, names, ctx) if bw else None
    if a:
        used, sentence = "A", a
    elif bw and not bw_fail:
        used, sentence = "B", bw
    elif not b_fail:
        used, sentence = "B", b
    else:
        used, sentence = "fallback", FALLBACK
    end_w99 = ending(kind, c["label"], c["basis"])[1]
    hits = [h for h, on in (("a", need_is_part(nu, rules)),
                            ("b", ending(kind, c["label"], c["basis"], rules, interest)[1] != end_w99),
                            ("c", kind == "共鳴" and not interest),
                            ("d", bool(bw) and used == "B" and sentence == bw)) if on]
    return {**out, "b_whole": bw, "b_whole_fail": bw_fail, "used": used, "sentence": sentence, "hits": hits}


def meaning(sentences):
    """組ごとの文 → ① の文と根拠の印（文ごとの組を順に）。同じ最後の文が続くときは 1 つにまとめ、その組の印を全部付ける。"""
    text, cites = [], []
    for i, s in enumerate(sentences):
        if s == FALLBACK and FALLBACK in text:
            cites.append(i)
            continue
        text.append(s)
        cites.append(i)
    return "".join(text), cites


# ── 1 つの向き ────────────────────────────────────────────────────────────────────
def direction(send, sel_pid, need_who, ldir, labels, atoms, F, META, names=(), bound_for=(), rules=WRITE_VERSION):
    """1 つの向きの書く段。send(呼び出しの番号, プロンプト) → (答え, 記録の 1 行)。rules：規則の版（w99-v1・w100-v1。AI に送る中身は同じ）。
    返り値: 目的ごとの [plan の形 ＋ meaning・cites、chosen の各組に sentence の形・nu・ou・call]。"""
    A = {a["id"]: a for a in atoms}
    res = plan(sel_pid, need_who, ldir, labels, atoms, F, META, bound_for)
    offer_who = "B" if need_who == "A" else "A"
    own = [t for f, t in F.items() if f.startswith(need_who + ".") and str(t or "").strip()]
    other_needs = [a["text"] for a in atoms if a["who"] == offer_who and a["kind"] == "側"]
    k = 0
    for p in res:
        ctx = {"own": own, "other_needs": other_needs, "title": p["title"]}
        sents = []
        for c in p["chosen"]:
            k += 1
            nu, ou = QS.unit(A[c["need"]], F), QS.unit(A[c["offer"]], F)
            call = f"{sel_pid}.w{k:02d}"
            r, _rr = send(call, prompt(nu, ou))
            c.update(call=call, nu=nu, ou=ou, raw=(r or {}).get("text"), finish_reason=(r or {}).get("finish_reason"),
                     **assemble(p["kind"], c, nu, ou, r, names, ctx, rules, F))
            sents.append(c["sentence"])
        p["meaning"], p["cites"] = meaning(sents) if sents else (None, [])
    return res


def count(wres, rules=WRITE_VERSION):
    """書く段の数（数だけ。文は入れない）。wres: {選ぶ向き: direction の返り値}。w100-v1 は hits（a〜d が当たった組の数）を足す。"""
    out = {"version": rules, "prompt_sha256": SHA256, "schema_sha256": SCHEMA_SHA256, "calls": 0, "form_a_ok": 0,
           "form_a_fail": Counter(), "form_a_read": Counter(), "form_b_fail": 0, "fallback": 0, "c2": 0, "c2b": 0, "used": Counter(),
           "states": {}, "candidates": {}, "chosen": {}}
    for pid, res in wres.items():
        out["states"][pid] = dict(sorted(Counter(p["status"] for p in res).items()))
        out["candidates"][pid] = sum(len(p["candidates"]) for p in res)
        out["chosen"][pid] = sum(len(p["chosen"]) for p in res)
        for p in res:
            for c in p["chosen"]:
                out["calls"] += 1
                out["used"][c["used"]] += 1
                out["form_a_ok"] += int(c["a"] is not None)
                out["form_a_fail"].update(c["a_fail"])
                if c["a_read"]:
                    out["form_a_read"][c["a_read"]] += 1
                out["form_b_fail"] += int(bool(c["b_fail"]))
                out["fallback"] += int(c["used"] == "fallback")
                out["c2b"] += int("C2b" in c["a_fail"])
                out["c2"] += int("C2" in c["a_fail"])
                if rules == W100:
                    out.setdefault("hits", Counter()).update(c.get("hits") or [])
                    out["form_b_whole"] = out.get("form_b_whole", 0) + int(c.get("b_whole") is not None)
                    out["form_b_whole_fail"] = out.get("form_b_whole_fail", 0) + int(bool(c.get("b_whole_fail")))
    if rules == W100:
        out.setdefault("hits", Counter())
        out.setdefault("form_b_whole", 0)
        out.setdefault("form_b_whole_fail", 0)
    return {k: (dict(sorted(v.items())) if isinstance(v, Counter) else v) for k, v in out.items()}


# ── カード（形は card.make_card と同じ） ───────────────────────────────────────────
def _purpose(p, viewer_who, A, order):
    side = "viewer" if p["need_who"] == viewer_who else "target"
    shown = p["status"] in X.SHOWN_STATUSES
    els = [{"need_ref": CD.card_ref(A[c["need"]]["field"], viewer_who), "must": c["must"], "need_quote": A[c["need"]]["text"],
            "offer_ref": CD.card_ref(A[c["offer"]]["field"], viewer_who), "offer_quote": A[c["offer"]]["text"], "relation": c["rel"]}
           for c in p["chosen"]]
    return {"ref": f"{side}.purpose.p{p['n']}", "order": order, "number": order + 1, "title": p["title"], "kind": p["kind"],
            "status": p["status"], "meaning": {"text": p["meaning"], "cites": list(p["cites"])} if shown and p["meaning"] else None,
            "elements": els if shown else [],
            "unknown": [{"need_ref": CD.card_ref(A[a]["field"], viewer_who), "need_quote": A[a]["text"]} for a in p["unknown"]],
            "missing_must": [CD.card_ref(f, viewer_who) for f in p["missing"]]}


def make_card(viewer_who, people, F, META, atoms, wres, label_sha, write_sha, generation=None):
    """カード 1 枚（形は card.make_card と同じ。prompt2_sha は書く段のプロンプト）。people: {"A": {"name", "tag", "has_purposes"}, …}。"""
    A = {a["id"]: a for a in atoms}
    target_who = "B" if viewer_who == "A" else "A"
    fwd = [_purpose(p, viewer_who, A, i) for i, p in enumerate(wres.get(f"{viewer_who}_need") or [])]
    rev = [_purpose(p, viewer_who, A, i) for i, p in enumerate(wres.get(f"{target_who}_need") or [])]
    tag = {w: people[w]["tag"] for w in ("A", "B")}
    nec = {w: (tag[w] if people[w]["has_purposes"] else None) for w in ("A", "B")}
    card = {"schema_version": X.SCHEMA_VERSION, "relation_rule_version": X.RELATION_RULE_VERSION,
            "status": "explained" if any(p["status"] in X.SHOWN_STATUSES for p in fwd + rev) else "not_covered", "show_reason": None,
            "as_of": {"viewer": {"profile": tag[viewer_who], "necessity": nec[viewer_who]},
                      "target": {"profile": tag[target_who], "necessity": nec[target_who]}},
            "generation": {"prompt1_sha": label_sha, "prompt2_sha": write_sha, "model": (generation or {}).get("model", CD.MODEL),
                           "revision": (generation or {}).get("revision", CD.REVISION),
                           "decoding": dict((generation or {}).get("decoding") or CD.DECODING)},
            "target_has_purposes": people[target_who]["has_purposes"], "purposes": fwd, "reverse_purposes": rev,
            "citations": CD.citations(F, viewer_who, ())}
    card["output_digest"] = X.output_digest(card)
    return card
