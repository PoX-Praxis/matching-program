"""取り違えを止める機械の確かめ（指示書89 順2・規則の版 GUARD_VERSION）。どれも形で決まることだけを見る。
文は書き直さない。落とす（出さない）方向にだけ働く（根幹 §4-3 (h)）。

- C1 目的の種類と ① の型：補完の目的の ① に共鳴の型の決まった語尾、共鳴の目的の ① に補完の型の決まった語尾
  （選ぶ段 v0.3・v0.4 の型の言い回しだけ）→ その ① を落とす
- C2 人の取り違え：① に、相手（O）自身の求めの部品（相手の目的・求めている相手の欄から機械が切った部品）の
  内容語の並び（C2_MIN_WORDS 語以上つづく）か文字列（C2_MIN_CHARS 字以上つづく）があり、それが見る人（N）自身の文・
  選んだ組の引用・目的の見出しのどこにも無い → その ① を落とす
- C3 根拠に無い句（記録だけ）：① の内容語（名詞・動詞。型の決まった言い回しの語は除く）のうち、選んだ組の引用・
  目的の見出しに無い語の数。あわせて、同じ人の別の目的の部品の並びが ① にある数
- C4 否定の句だけの組：組の求めの側の部品が、否定の句（指示書86 の形「〜ではなく」「〜でなく」で終わる）だけ・
  その形が部品の切り方で割れた切れ端（「はなく」だけ／後ろに「はなく」が続く「〜で」）→ その組を根拠に数えない
  （ラベルの段の後で外して、目的の状態を決め直す。カードの要素からも外す）
- C5 段落の要素に「すべて」を付けない：表示の側（src/explanation.py の PARAGRAPH_PART）。ここでは数えるだけ

① を落とした目的は、今の決まり（仕様 §15-1 の 660 行：open の ① が確かめに落ちたら not_covered に戻す）と同じに、
not_covered にして ① を出さない（分からないことの文は出る）。"""
import re

from . import atoms as AT
from .card import X

GUARD_VERSION = "g89-v1"
C2_MIN_WORDS = 2         # 内容語が 2 語以上つづいて同じなら「並びが含まれる」（1 語だけの重なりはよくある。報告89 §2-2）
C2_MIN_CHARS = 8         # 型の言い回しを除いた ① に、相手の求めの部品と同じ 8 字以上の文字列（語の切れ目がずれるときの道）

# 選ぶ段 v0.3・v0.4 の型の決まった言い回し（C1 の語尾と、C3・C2 で除く語）
RESONANCE_ENDS = ("同じ関心を持つ相手になれる可能性があります",)
COMPLEMENT_ENDS = ("補える可能性があります", "関われる可能性があります", "提供できる可能性があります")
TEMPLATE_PHRASES = RESONANCE_ENDS + COMPLEMENT_ENDS + (
    "している人で", "を持っている人で", "という関心に", "することに", "の求めに", "一部", "{N}", "{O}")
NEG_FRAGMENT = re.compile(r"^はなく[、，,。．\s]*$")
_PUNCT = re.compile(r"[\s、。，．,.・「」『』（）()［］\[\]〔〕【】！？!?]")
_STOP = {"人", "事", "物", "為", "方", "様", "所"}       # 形の上の名詞（こと・もの・ため など）


def _tok(text):
    with AT.ver(AT.SPLIT_V):
        return AT.MT.tokenize(str(text or "").replace("{N}", "").replace("{O}", ""))


_TEMPLATE_LEMMAS = None


def template_lemmas():
    global _TEMPLATE_LEMMAS
    if _TEMPLATE_LEMMAS is None:
        _TEMPLATE_LEMMAS = {t.lemma for p in TEMPLATE_PHRASES for t in _tok(p)}
    return _TEMPLATE_LEMMAS


def content(text, keep_template=False):
    """内容語（名詞〔代名詞・助動詞語幹を除く〕・動詞〔非自立可能を除く〕）の辞書形の並び。型の言い回しの語は除く。"""
    tl = set() if keep_template else template_lemmas()
    out = []
    for t in _tok(text):
        if t.pos1 == "名詞" and t.pos2 not in ("代名詞", "助動詞語幹"):
            ok = True
        elif t.pos1 == "動詞" and t.pos2 != "非自立可能":
            ok = True
        else:
            ok = False
        if ok and t.lemma not in _STOP and t.lemma not in tl:
            out.append(t.lemma)
    return out


def _runs(seq, k):
    return {tuple(seq[i:i + k]) for i in range(len(seq) - k + 1)} if len(seq) >= k else set()


def _plain(text, mask_template=False):
    t = str(text or "").replace("{N}", "").replace("{O}", "")
    if mask_template:
        for p in TEMPLATE_PHRASES:
            t = t.replace(p, "\0")
    return _PUNCT.sub("", t)


def _chars(text, n, mask_template=False):
    t = _plain(text, mask_template)
    return {t[i:i + n] for i in range(len(t) - n + 1) if "\0" not in t[i:i + n]}


def shared(meaning, part, allowed):
    """① と部品が共有する並び（内容語 C2_MIN_WORDS 語・文字 C2_MIN_CHARS 字）のうち、allowed（文の一覧）に無いものの数。"""
    m_c, p_c = content(meaning), content(part)
    if len(p_c) < C2_MIN_WORDS:                                    # 長さは副次の条件：内容語が 1 語以下の部品は見ない
        return 0
    al_runs = set().union(*[_runs(content(a), C2_MIN_WORDS) for a in allowed]) if allowed else set()
    al_chars = set().union(*[_chars(a, C2_MIN_CHARS) for a in allowed]) if allowed else set()
    words = (_runs(m_c, C2_MIN_WORDS) & _runs(p_c, C2_MIN_WORDS)) - al_runs
    chars = (_chars(meaning, C2_MIN_CHARS, mask_template=True) & _chars(part, C2_MIN_CHARS)) - al_chars
    return len(words) + len(chars)


def negation_only(quote, src=""):
    """求めの側の部品が否定の句だけか（形だけ）。src は部品のもとの欄の文（切れ端の「〜で」を見るため）。"""
    q = str(quote or "").strip()
    if X.NEG_SURFACE.search(q) or NEG_FRAGMENT.match(q):
        return True
    return bool(q.endswith("で") and src and (q + "はなく") in src)


def filter_labels(labels, atoms_by_id, F):
    """C4（ラベルの段の後）：求めの側の部品が否定の句だけの組を外す。返り値: (外した後のラベル, 外した数)。"""
    out, n = {}, 0
    for k, v in labels.items():
        L = atoms_by_id[v["cand"]["left"]]
        if negation_only(L["text"], F.get(L["field"].split("#")[0], "")):
            n += 1
            continue
        out[k] = v
    return out, n


def _side_letters(key, viewer_who):
    target_who = "B" if viewer_who == "A" else "A"
    return (viewer_who, target_who) if key == "purposes" else (target_who, viewer_who)


def _own_texts(F, who):
    return [t for f, t in F.items() if f.startswith(who + ".") and str(t or "").strip()]


def _purpose_side_ids(atoms, F, META, who, ref):
    n = ref.rsplit(".p", 1)[-1]
    for p in AT.purposes_of(F, META, who):
        if p["n"] == n:
            return set(AT.side_ids_of(atoms, who, p))
    return set()


def new_counts():
    return {"version": GUARD_VERSION, "c1": 0, "c2": 0, "c3_words": 0, "c3_purposes": 0, "c3_other_purpose": 0,
            "c4_labels": 0, "c4_elements": 0, "c5": 0, "dropped": 0}


def guard_card(card, viewer_who, F, META, atoms, counts=None, details=None, c1_ends=None):
    """カード 1 枚に C1〜C4 を当てる（C5 は数えるだけ）。返り値: (新しいカード, 数)。details（任意の list）には、
    当たった目的ごとの中身（語など。手元だけ）を足す。カードの JSON の形は変えない。
    c1_ends：C1 で見る語尾（{目的の種類: その種類の ① にあってはいけない語尾}）。無ければ選ぶ段 v0.3・v0.4 の型
    （補完に RESONANCE_ENDS・共鳴に COMPLEMENT_ENDS。前のまま）。書く段（指示書99・explain-v15）は、その段の型（write.C1_ENDS）を渡す。"""
    import copy
    counts = counts if counts is not None else new_counts()
    out = copy.deepcopy(card)
    src = {c["ref"]: c["text"] for c in out.get("citations", [])}
    for key in ("purposes", "reverse_purposes"):
        owner, other = _side_letters(key, viewer_who)
        has_purposes = any(p["field"] for p in AT.purposes_of(F, META, owner))
        other_needs = [a["text"] for a in atoms if a["who"] == other and a["kind"] == "側"]
        own = _own_texts(F, owner)
        for p in out[key]:
            hit = {"ref": f"{key}:{p['ref']}"}
            # C4（カードの要素）：求めの側の部品が否定の句だけの組を外す
            drop_idx = [i for i, e in enumerate(p["elements"]) if negation_only(e["need_quote"], src.get(e["need_ref"], ""))]
            cited_drop = False
            if drop_idx:
                counts["c4_elements"] += len(drop_idx)
                hit["c4"] = len(drop_idx)
                keep = [i for i in range(len(p["elements"])) if i not in drop_idx]
                if p.get("meaning") and p["meaning"].get("cites"):
                    cites = p["meaning"]["cites"]
                    cited_drop = any(c in drop_idx for c in cites)
                    if not cited_drop:
                        p["meaning"] = {**p["meaning"], "cites": [keep.index(c) for c in cites]}
                p["elements"] = [p["elements"][i] for i in keep]
            shown = p["status"] in X.SHOWN_STATUSES
            m = p.get("meaning") if shown else None
            real = bool(m and m.get("cites") and not cited_drop)         # 選ぶ段の ①（「組を選べませんでした」でない）
            why = []
            if shown and drop_idx and (cited_drop or not p["elements"]):
                why.append("c4")
            if real:
                t = m["text"]
                if c1_ends is None:
                    ends = RESONANCE_ENDS if p["kind"] == "補完" else COMPLEMENT_ENDS if p["kind"] == "共鳴" else ()
                else:
                    ends = tuple(c1_ends.get(p["kind"], ()))
                if any(e in t for e in ends):
                    counts["c1"] += 1
                    why.append("c1")
                cited = [p["elements"][c] for c in m["cites"] if c < len(p["elements"])]
                quotes = [q for e in cited for q in (e["need_quote"], e["offer_quote"])]
                allowed_c2 = own + quotes + [p.get("title") or ""]
                n2 = sum(shared(t, a, allowed_c2) for a in other_needs)
                if n2:
                    counts["c2"] += 1
                    why.append("c2")
                    hit["c2"] = n2
                # C3（記録だけ）
                allowed_c3 = quotes + [p.get("title") or ""]
                base = set().union(*[set(content(a)) for a in allowed_c3]) if allowed_c3 else set()
                extra = [w for w in dict.fromkeys(content(t)) if w not in base]
                if extra:
                    counts["c3_words"] += len(extra)
                    counts["c3_purposes"] += 1
                    hit["c3_words"] = extra
                mine = _purpose_side_ids(atoms, F, META, owner, p["ref"]) if has_purposes else set()
                others = [a["text"] for a in atoms if a["who"] == owner and a["kind"] == "側" and a["id"] not in mine] if mine else []
                n3o = sum(shared(t, a, allowed_c3) for a in others)
                if n3o:
                    counts["c3_other_purpose"] += 1
                    hit["c3_other_purpose"] = n3o
            if why:
                counts["dropped"] += 1
                p["status"], p["meaning"] = "not_covered", None
                hit["dropped"] = why
            elif shown and not has_purposes and p["elements"] and not (p["unknown"] or p["missing_must"]):
                counts["c5"] += 1                                       # 表示で「すべて」を「一部」にする目的
                hit["c5"] = True
            if details is not None and len(hit) > 1:
                details.append(hit)
    out["status"] = "explained" if any(p["status"] in X.SHOWN_STATUSES for p in out["purposes"] + out["reverse_purposes"]) else "not_covered"
    out["output_digest"] = X.output_digest(out)
    return out, counts
