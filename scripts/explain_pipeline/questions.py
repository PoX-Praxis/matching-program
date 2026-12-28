"""質問の方式（指示書91・段階 3・explain-v10）。ラベルの段の代わりに、AI に「はい・いいえ・わからない」で答える質問をし、
ラベルは機械の判定表で決める。本文は docs/prompts/explanation_questions_v0.1.txt（指示書91 の文のまま。sha256 を固定）。
質問 v0.2（指示書92・explain-v11）は docs/prompts/explanation_questions_v0.2.txt（指示書92 の文のまま。書いていない所は v0.1 と一字同じ）。
どの質問のファイルを使うかは、版の設定のラベルの段の sha256（sha）で選ぶ。無ければ v0.1（explain-v10 は前のまま）。
v0.2 の求めの例（節「EX 求め」）は、N1〜N3 をすべて聞くときだけ質問の後に足す（N3 だけのときは足さない。指示書92 §2-1）。

- 求めの質問（§2）：求めの部品ごとに 1 回。N1・N2 で種類（行い・物など・両方）を決め、N3 で条件があるかを聞く。
  補完の目的の文は行い、共鳴の目的の文と「〜に関心（興味）がある人」は関心と機械が決め、N3 だけを聞く。
  否定の句だけの部品は、今の C4（guards.negation_only）と同じに外す
- 組の質問（§3）：候補 A（求めの部品 × 相手の力・関心）を 1 回に 1 組。種類の質問（行い A1〜A3・物など B1・B2・関心 I1〜I3・
  両方 A1〜B2）と、N3 が「はい」「わからない」のときだけ条件 C。答えの形は種類・C の有り無しごとの JSON スキーマで縛る
- 先に外す（§4-1）：相手の部品が「関心がある」で終わり、求めが関心でない組は、聞かずに関係なし（irrelevant）
- 写した語句の確かめ（§4-2）：落ちた質問の「はい」だけを「わからない」に下げる。need_quote が落ちたら、その組の「はい」をすべて下げる（C は除く）
- 判定表（§4-3）：はじめに「はい」になった質問のラベル。ラベルは 2 つ残す：AI の答えのまま（確かめの前）と確かめの後
- 条件の印（追補1・q91-v2）：条件 C はラベルを下げない。印 condition_flag を付ける（C「いいえ」→ 違う・「わからない」→ 分からない・
  「はい」と C を聞かないとき → なし。今の機械の条件の確かめ cond_clash が当たれば 違う）。印はつながりのあるラベルのときだけ。
  印が「違う」「分からない」の組は記録だけして、選ぶ段に渡さず、状態にも数えない（held）
- 形の失敗（§4-4）：その組だけ「わからない（形の失敗）」。向きの中で形の失敗が送った回数の 1 割を超えたら、その向きを止める
- 組の質問は、AI の答えのままの種類で選ぶ（確かめで種類が狭まっても、狭まった種類の質問は聞いた中にある）

記録（数・番号・答えの語だけ）と、文（プロンプト・写した語句）は分けて返す。文は outputs にだけ入れる。

指示書95（規則の版 q95-v1・質問 v0.3・explain-v12）：規則の版は質問のファイルで決まる（rules_of。v0.1・v0.2 は q91-v2 のまま）。
q95-v1 のときだけ、組の質問の答えを読んだ後・判定表の前に、次を当てる（どれも札を弱くするほうにだけ。AI の答えも残す）
- 機械の決まり M1〜M4（machine_rules）：答えを「いいえ」にする。変えた答えと決まりは組の記録の ruled に残す
- 判定表の直し（decide95）：求めが行いのとき、A3 が「はい」なら、A1・A2 が「はい」でも 補う
- 聞き直しの質問 R（ask_r）：上の後の札が 同じ の組にだけ、別の 1 回で聞く（節 R・EX R を、R 専用の頭の節 PAIR R に入れる。指示書95 追補1）。
  いいえ → 同じ／はい・わからない・形の失敗 → 一部（理由 R）。写した語句は求めの文にあるかを確かめて記録だけ（同じには戻さない）
- 組の記録に、決まりを入れない札（label_model_norules：q91-v2 の判定表・AI の答えのまま）と、R の前の札（label_model_pre_r・
  label_pre_r）も残す。q91-v2 の記録は前と一字同じ（足す欄は q95-v1 のときだけ）

指示書96（規則の版 q95-v2・explain-v13）：q95-v1 から聞き直しの質問 R を外しただけ（M1〜M4・判定表の直しは同じ）。質問のファイルは v0.3 のまま
（節 PAIR R・R・EX R は使わない）。一つの質問のファイルに規則の版が 2 つあるので、版の設定の規則の版（rules）を渡す（ALLOWED で確かめる）。
渡さなければ、前のとおり質問のファイルで決まる（rules_of：v0.3 → q95-v1）。q95-v2 の組の記録は、決まりを入れない札・変えた答え・判定表の直しを足し、
R の欄（label_model_pre_r・label_pre_r・r）は足さない。q91-v2・q95-v1 の記録・数は前と一字同じ

指示書97（規則の版 q95-v3・explain-v14）：q95-v2 に機械の決まりを 2 つ足し、判定表の直しを 1 つ直す。質問のファイル・送る中身は v0.3 のまま（一字も変えない）
- M5（machine_rules97）：求めが関心で、見る部分に「好き」「趣味」「得意」「詳し」「くわし」があり「関心」「興味」が無いとき、I1・I2 を「いいえ」にする。
  AI が I1・I2・I3 のどれかを「はい」としていたら I3 を「はい」にする（札は わからない）。どれも「はい」でなければ I3 は変えない
- M6（machine_rules97）：見る部分に広すぎる語（BROAD_WORDS）があるとき、A1・A2・B1・B2・I2 の「はい」を「わからない」にする（A3・I1 はそのまま）
- 判定表の直し（decide97）：求めが行いで A3 が「はい」のとき 補う にするのは、見る部分に渡す言葉（GIVE_WORDS）があるときだけ。
  渡す言葉が無ければ q91-v2 の判定表（A1・A2 が「はい」でなければ、どちらでも 補う）
- 当てる順：M1〜M4 → M5 → M6 → 判定表。語の一覧は指示書97 §1 の文に書いたものだけ。組の記録に、見る部分に渡す言葉があるか（give）を足す。
  q91-v2・q95-v1・q95-v2 の記録・数は前と一字同じ"""
import hashlib
import json
import os
import re
import unicodedata

from . import atoms as AT
from . import checks as CK
from . import guards as GD

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILE = os.path.join(_ROOT, "docs", "prompts", "explanation_questions_v0.1.txt")
SHA256 = "acb05d68bcf5d4056123d4658198219d02bc281fa4a69e35af73fb2403a1b153"   # 指示書91 の質問の文（直さない）
FILE_V02 = os.path.join(_ROOT, "docs", "prompts", "explanation_questions_v0.2.txt")
SHA256_V02 = "9d48f1408aa80382cdf6f7d6f38ce781bf619d095d34fa10fb673dee3b2e46ed"   # 指示書92 の質問 v0.2（直さない）
FILE_V03 = os.path.join(_ROOT, "docs", "prompts", "explanation_questions_v0.3.txt")
SHA256_V03 = "d0955de90721a68ba0e04b8c661fa730cdc7de4dde9d245ba092ca717d68f97d"   # 指示書95 の質問 v0.3（v0.2 ＋ 節 PAIR R・R・EX R。追補1 で PAIR R を足した。直さない）
FILES = {SHA256: FILE, SHA256_V02: FILE_V02, SHA256_V03: FILE_V03}   # 質問のファイル（sha256 → ファイル）
NEED_EXAMPLES = "EX 求め"         # 求めの例の節（v0.2・v0.3。N1〜N3 をすべて聞くときだけ足す）
RULES_VERSION = "q91-v2"          # 語句の確かめ・判定表・形の確かめ・先に外す・条件の印の規則の版（版の鍵に入る。v2 は追補1）
RULES_V95 = "q95-v1"              # 指示書95：q91-v2 ＋ 機械の決まり M1〜M4・判定表の直し・聞き直しの質問 R
RULES_V96 = "q95-v2"              # 指示書96：q95-v1 から聞き直しの質問 R を外しただけ（M1〜M4・判定表の直しは同じ）
RULES_V97 = "q95-v3"              # 指示書97：q95-v2 ＋ M5・M6、判定表の直しは渡す言葉があるときだけ
RULES_OF = {SHA256: RULES_VERSION, SHA256_V02: RULES_VERSION, SHA256_V03: RULES_V95}   # 質問のファイル → 規則の版（渡さないとき）
ALLOWED = {SHA256: (RULES_VERSION,), SHA256_V02: (RULES_VERSION,), SHA256_V03: (RULES_V95, RULES_V96, RULES_V97)}   # 質問のファイルに使える規則の版
RULES = (RULES_VERSION, RULES_V95, RULES_V96, RULES_V97)
MACHINE_RULES = (RULES_V95, RULES_V96, RULES_V97)   # 機械の決まり M1〜M4・判定表の直しを当てる規則の版
R_RULES = (RULES_V95,)                  # 聞き直しの質問 R を聞く規則の版
V97_RULES = (RULES_V97,)                # M5・M6・渡す言葉の判定表を当てる規則の版（指示書97）
# 機械の決まり（指示書95 §2）。語の一覧は指示書の文に書いたものだけ（練習用に合わせて増やさない）
INTEREST_WORDS = ("関心", "興味")                               # M1・M2
LIKE_WORDS = ("好き", "趣味", "得意", "詳し", "くわし")          # M2・M3
INTRO_END = re.compile(r"紹介(?:できる|できます|する|します)[。．.！!]?$")   # M4：見る部分がこれで終わる
INTRO_NEED = ("紹介", "つなぐ", "つなげる")                       # M4：求めにこれがあれば当てない
INTRO_Q = ("A1", "A2", "B1", "B2")                               # M4 で「いいえ」にする質問（A3 はそのまま）
# 指示書97 §1。語の一覧は指示書の文に書いたものだけ（増やさない）。M5 の「好き」などは LIKE_WORDS と同じ 5 語
BROAD_WORDS = ("関わ", "かかわ", "携わ", "たずさわ", "あれこれ", "いろいろ", "色々", "ひととおり", "一通り", "何かと")   # M6
BROAD_Q = ("A1", "A2", "B1", "B2", "I2")                          # M6 で「はい」を「わからない」にする質問（A3・I1 はそのまま）
M5_Q = ("I1", "I2")                                              # M5 で「いいえ」にする質問
GIVE_WORDS = ("貸", "使って", "使え", "使わせ", "開けら", "開放", "渡せ", "渡し", "出せ", "譲", "分けて", "分けら", "許可", "許し")   # 判定表の直し
R_FIELDS = ["R_quote", "R"]                                      # 聞き直しの質問 R の答えの形（指示書95 §4）
R_SCHEMA = "q_r"
R_LABEL = {"いいえ": "same_kind", "はい": "partial", "わからない": "partial"}   # R の答え → 札（形の失敗も一部）

YES, NO, UNK = "はい", "いいえ", "わからない"
ANSWERS = (YES, NO, UNK)
KIND_Q = {"行い": ("A1", "A2", "A3"), "物など": ("B1", "B2"), "関心": ("I1", "I2", "I3"), "両方": ("A1", "A2", "A3", "B1", "B2")}
KINDS = ("行い", "物など", "両方", "関心")
KIND_UNKNOWN = "種類がわからない"
KIND_ASCII = {"行い": "act", "物など": "thing", "関心": "interest", "両方": "both"}
NEED_Q = ("N1", "N2", "N3")
QUOTE_FAILS = ("空", "原文に無い", "見る部分と重ならない", "短すぎる")
FORM_FAILS = ("error", "length", "json", "missing", "value")    # 推論先の誤り・上限・JSON が読めない・欄の欠け・答えの値が違う
REASONS = ("AI の答え", "語句の確かめ", "形の失敗", "求めの種類", "今の機械の確かめ")   # 「条件」は外した（追補1）
PASS_LINKS = ("same_kind", "partial", "relational", "same_interest", "same_field")   # 選ぶ段に渡すラベル（§5。same_field は共鳴だけ）
LINKS = ("same_kind", "partial", "relational", "same_interest", "same_field", "irrelevant", "unclear")
FLAG_NONE, FLAG_DIFF, FLAG_UNK = "なし", "違う", "分からない"
CONDITION_FLAGS = (FLAG_NONE, FLAG_DIFF, FLAG_UNK)  # 条件の印（追補1）
FLAG_LINKS = PASS_LINKS           # 印を付けるラベル（追補1 §2）。ほかのラベルの印は「なし」
HOLD = {FLAG_DIFF: "条件が違う", FLAG_UNK: "条件は分からない"}   # 印がこれらの組は選ぶ段に渡さない（追補1 §3）。値は渡さない理由
FORM_FAIL_SHARE = 0.1             # 向きの中で、形の失敗が送った回数のこの割合を超えたら、その向きを止める（§4-4）
MIN_QUOTE = 2                     # そろえた後の語句の最短の字数（§4-2）
# 先に外す（§4-1）：相手の部品が「関心がある」で終わる（「関心があります」も同じに見る。「興味がある」は指示書に無いので外さない）
OFFER_INTEREST_END = re.compile(r"関心が(?:ある|あります)[。．.！!]?$")
# 種類を機械で決める（§2）：「〜に関心（興味）がある人」
NEED_INTEREST = re.compile(r"(?:関心|興味)が(?:ある|あります)(?:人|方)")
_WS = re.compile(r"\s+")
_EDGE = "「」『』“”\"'、。，．,."          # 前後から除く：かぎかっこと句読点（§4-2 の 1）
_PH = re.compile(r"@@([A-Z_]+)@@")
_SENT = re.compile(r"[^。]+。?")             # 部品の一文（atoms.build_atoms と同じ切り方）

_SECTIONS = {}


def sections(sha=SHA256):
    """質問のファイルの節（=== 名前 === ごと）。sha: どの質問のファイルか（既定は v0.1）。知らない sha・sha256 が違えば ValueError。"""
    if sha not in _SECTIONS:
        if sha not in FILES:
            raise ValueError("知らない質問のプロンプト")
        t = open(FILES[sha], encoding="utf-8").read()
        if hashlib.sha256(t.encode("utf-8")).hexdigest() != sha:
            raise ValueError("質問のプロンプトの sha256 が違う")
        _SECTIONS[sha] = {k: v.rstrip("\n") for k, v in re.findall(r"^=== (.+?) ===\n(.*?)(?=^=== |\Z)", t, re.S | re.M)}
    return _SECTIONS[sha]


def _fill(tpl, values):
    """@@名前@@ を 1 回だけ置き換える（人の文に @@…@@ があっても、置き換えの後で読み直さない）。"""
    miss = set(_PH.findall(tpl)) - set(values)
    if miss:
        raise ValueError("埋めていない置き場所")
    return _PH.sub(lambda m: values[m.group(1)], tpl)


def fmt(fields):
    return "{" + ", ".join(f'"{f}": "…"' for f in fields) + "}"


def need_fields(n3_only):
    return [x for q in (("N3",) if n3_only else NEED_Q) for x in (f"{q}_quote", q)]


def pair_fields(kind, with_c):
    return ["need_quote"] + [x for q in KIND_Q[kind] for x in (f"{q}_quote", q)] + (["C"] if with_c else [])


def _schema(fields):
    props = {f: ({"type": "string"} if f.endswith("_quote") else {"type": "string", "enum": list(ANSWERS)}) for f in fields}
    return {"type": "object", "properties": props, "required": list(fields), "additionalProperties": False}


def schema_name(stage, kind=None, n3_only=False, with_c=False):
    if stage == "need":
        return "q_need_n3" if n3_only else "q_need"
    return f"q_pair_{KIND_ASCII[kind]}" + ("_c" if with_c else "")


def _all_schemas():
    out = {schema_name("need"): _schema(need_fields(False)), schema_name("need", n3_only=True): _schema(need_fields(True))}
    for k in KINDS:
        for c in (False, True):
            out[schema_name("pair", k, with_c=c)] = _schema(pair_fields(k, c))
    return out


SCHEMAS = _all_schemas()          # 種類ごと・C の有り無しで別のスキーマ（§3-4）。欄の並びは、質問ごとに語句が先・答えが後
SCHEMAS_SHA256 = hashlib.sha256(json.dumps(SCHEMAS, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
# 聞き直しの質問 R（指示書95）の答えの形は別に置く（SCHEMAS と SCHEMAS_SHA256 は前のまま＝explain-v10・v11 の鍵は変わらない）
SCHEMAS_R = {R_SCHEMA: _schema(R_FIELDS)}
SCHEMAS_R_SHA256 = hashlib.sha256(json.dumps(SCHEMAS_R, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def rules_of(sha=None, rules=None):
    """規則の版。rules が無ければ質問のファイル（sha256）で決まる（None は v0.1 → q91-v2）。rules があれば、その質問のファイルに
    使える版か確かめて返す（指示書96：v0.3 は q95-v1・q95-v2）。知らない sha・使えない版なら ValueError。"""
    sha = sha or SHA256
    if sha not in RULES_OF:
        raise ValueError("知らない質問のプロンプト")
    if rules is None:
        return RULES_OF[sha]
    if rules not in ALLOWED[sha]:
        raise ValueError("質問のプロンプトと規則の版が合わない")
    return rules


def schema(name):
    """答えの形の名前 → JSON スキーマ（SCHEMAS と、q95-v1 の R）。"""
    return SCHEMAS[name] if name in SCHEMAS else SCHEMAS_R[name]


def schema_names(rules=RULES_VERSION):
    """その規則の版で使う答えの形の名前（q91-v2・q95-v2 は SCHEMAS だけ、q95-v1 は R も）。"""
    return list(SCHEMAS) + (list(SCHEMAS_R) if rules in R_RULES else [])


def schema_sha256(name):
    return hashlib.sha256(json.dumps(schema(name), ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def need_prompt(sentence, part, n3_only, sha=SHA256):
    s = sections(sha)
    qs = ("N3",) if n3_only else NEED_Q
    q = "\n".join(s[x] for x in qs)
    if not n3_only and NEED_EXAMPLES in s:              # v0.2：N1〜N3 をすべて聞くときだけ、質問の後に例を足す
        q += "\n\n" + s[NEED_EXAMPLES]
    return _fill(s["NEED"], {"SENTENCE": sentence, "PART": part, "QUESTIONS": q, "FORMAT": fmt(need_fields(n3_only))})


def pair_prompt(need_sentence, need_part, offer_sentence, offer_part, kind, with_c, sha=SHA256):
    s = sections(sha)
    qs = KIND_Q[kind] + (("C",) if with_c else ())
    return _fill(s["PAIR"], {"NEED_SENTENCE": need_sentence, "NEED_PART": need_part, "OFFER_SENTENCE": offer_sentence,
                             "OFFER_PART": offer_part, "QUESTIONS": "\n".join(s[q] for q in qs), "EXAMPLES": s["EX " + kind],
                             "FORMAT": fmt(pair_fields(kind, with_c))})


def r_prompt(need_sentence, need_part, offer_sentence, offer_part, sha=SHA256_V03):
    """聞き直しの質問 R のプロンプト（指示書95 §4・追補1）：R 専用の頭の節 PAIR R に、質問 R・例 EX R・答えの形 R_quote・R を入れる
    （PAIR の頭の need_quote・相手の文から写す指示は入れない）。"""
    s = sections(sha)
    return _fill(s["PAIR R"], {"NEED_SENTENCE": need_sentence, "NEED_PART": need_part, "OFFER_SENTENCE": offer_sentence,
                             "OFFER_PART": offer_part, "QUESTIONS": s["R"], "EXAMPLES": s["EX R"], "FORMAT": fmt(R_FIELDS)})


# ── 部品の一文 ────────────────────────────────────────────────────────────────────
def unit(atom, F):
    """部品の元の一文と、その中の見る部分の位置。返り値: {"sentence", "part", "start", "end"}（start・end は一文の中の位置）。"""
    text = F[atom["field"]]
    for m in _SENT.finditer(text):
        if m.start() <= atom["start"] < m.end():
            return {"sentence": m.group(), "part": atom["text"], "start": atom["start"] - m.start(), "end": atom["end"] - m.start()}
    raise ValueError("部品の一文が見つからない")


# ── 写した語句の確かめ（§4-2） ────────────────────────────────────────────────────
def norm(s):
    """NFC にして、空白と改行を除く。"""
    return _WS.sub("", unicodedata.normalize("NFC", str(s or "")))


def norm_quote(q):
    """norm の後、前後のかぎかっこと句読点を除く。"""
    t = norm(q)
    while t and t[0] in _EDGE:
        t = t[1:]
    while t and t[-1] in _EDGE:
        t = t[:-1]
    return t


def check_quote(q, u, overlap=True):
    """写した語句 q を、部品の一文 u（unit の返り値）で確かめる。返り値: 落ちた理由（QUOTE_FAILS のどれか）か None。
    overlap：見る部分と少しでも重なること（相手の語句・N1・N2）。need_quote は一文に含まれるだけでよい（overlap=False）。"""
    if not isinstance(q, str):
        return "空"
    t = norm_quote(q)
    if not t:
        return "空"
    if len(t) < MIN_QUOTE:
        return "短すぎる"
    pre, part, post = norm(u["sentence"][:u["start"]]), norm(u["sentence"][u["start"]:u["end"]]), norm(u["sentence"][u["end"]:])
    s = pre + part + post
    if t not in s:
        return "原文に無い"
    if not overlap:
        return None
    a, b = len(pre), len(pre) + len(part)
    i = s.find(t)
    while i >= 0:
        if i < b and i + len(t) > a:
            return None
        i = s.find(t, i + 1)
    return "見る部分と重ならない"


# ── 答えを読む（§4-4） ────────────────────────────────────────────────────────────
def read(r, fields):
    """1 回の答え → (形の失敗の理由 か None, 答え {欄: 値})。答えの欄は「はい・いいえ・わからない」だけ、語句の欄は文字列だけ。"""
    if r.get("text") is None:
        return "error", {}
    if r.get("finish_reason") == "length":
        return "length", {}
    s = str(r.get("text") or "")
    i, j = s.find("{"), s.rfind("}")
    try:
        d = json.loads(s[i:j + 1]) if i >= 0 and j > i else None
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return "json", {}
    if any(f not in d for f in fields):
        return "missing", {}
    for f in fields:
        if f.endswith("_quote") and not isinstance(d[f], str):
            return "value", {}
        if not f.endswith("_quote") and d[f] not in ANSWERS:
            return "value", {}
    return None, {f: d[f] for f in fields}


# ── 種類と判定表（§2・§4-3） ──────────────────────────────────────────────────────
def kind_from(n1, n2):
    """N1・N2 → 種類（§2 の表）。"""
    if n1 == YES and n2 == YES:
        return "両方"
    if n1 == YES:
        return "行い"
    if n2 == YES:
        return "物など"
    return KIND_UNKNOWN


def machine_kind(atom, META):
    """種類を機械で決める部品（§2）：補完の目的の文 → 行い／共鳴の目的の文・「〜に関心（興味）がある人」→ 関心。ほかは None。"""
    f = atom["field"].split(".", 1)[1]
    if f.startswith("purpose."):
        k = (META.get(atom["field"]) or {}).get("目的の種類")
        return {"補完": "行い", "共鳴": "関心"}.get(k)
    if NEED_INTEREST.search(atom["text"]):
        return "関心"
    return None


def decide(kind, ans):
    """判定表（§4-3 の 1〜3）。ans: {質問: はい・いいえ・わからない}（C があっても見ない。追補1：条件はラベルを下げず、印で残す）。
    返り値: (ラベル, わからないの理由 か None, 細かいこと)。"""
    qs = KIND_Q[kind]
    label, detail = None, None
    if kind == "両方":
        if ans["A1"] == YES and ans["B1"] == YES:
            label, detail = "same_kind", "A1・B1"
        elif any(ans[q] == YES for q in ("A1", "A2", "B1", "B2")):
            yes = [q for q in ("A1", "A2", "B1", "B2") if ans[q] == YES]
            label, detail = "partial", ("片方だけ" if (ans["A1"] == YES or ans["B1"] == YES) else "一部の作業") + "（" + "・".join(yes) + "）"
        elif ans["A3"] == YES:
            label, detail = "relational", "A3"
    else:
        first = {"行い": ("same_kind", "partial", "relational"), "物など": ("same_kind", "partial"),
                 "関心": ("same_interest", "same_field", "unclear")}[kind]
        for q, lab in zip(qs, first):
            if ans[q] == YES:
                label, detail = lab, q
                break
    if label is None:
        if any(ans[q] == UNK for q in qs):
            return "unclear", "AI の答え", None
        return "irrelevant", None, None
    if label == "unclear":                                   # 関心の I3（「好き」「趣味」などとだけ書いている）
        return "unclear", "AI の答え", detail
    return label, None, detail


def decide95(kind, ans):
    """判定表 q95-v1（指示書95 §3）：q91-v2 の判定表に 1 つ足す。求めが行いのとき、A3 が「はい」なら、A1・A2 が「はい」でも 補う
    （食い違ったら弱いほうに合わせる）。両方・ほかの順番は変えない。返り値は decide と同じ形。"""
    if kind == "行い" and ans.get("A3") == YES:
        return "relational", None, "A3"
    return decide(kind, ans)


def _m14(kind, raw, need_part, offer_part, offer_interest):
    """M1〜M4 が当たる質問（指示書95 §2）。返り値: {質問: [決まり]}（「いいえ」にする質問。聞いた質問だけ）。"""
    part, need = norm(offer_part), norm(need_part)
    has_interest = any(w in part for w in INTEREST_WORDS)
    has_like = any(w in part for w in LIKE_WORDS)
    hits = {}

    def no(q, rule):
        if q in raw:
            hits.setdefault(q, []).append(rule)

    if kind == "関心" and not offer_interest and not has_interest:      # M1
        no("I1", "M1")
    if has_like and not has_interest:                                    # M2
        no("I1", "M2")
    if not has_like:                                                     # M3
        no("I3", "M3")
    if INTRO_END.search(part) and not any(w in need for w in INTRO_NEED):   # M4
        for q in INTRO_Q:
            no(q, "M4")
    return hits


def machine_rules(kind, raw, need_part, offer_part, offer_interest):
    """機械の決まり M1〜M4（指示書95 §2・q95-v1・q95-v2）。AI の答えを読んだ後、判定表の前に当てる。答えを「いいえ」にするだけ。
    kind: 聞いた種類（AI の答えのままの種類）。raw: {質問: 答え}。need_part・offer_part: 求め・相手の見る部分。
    offer_interest: 相手の部品が関心の欄か（r3 は offer_field、本番は部品の種類。AI には送らない）。
    返り値: (決まりの後の答え, {質問: {"ai", "to", "rules"}}＝変えた質問だけ)。"""
    hits = _m14(kind, raw, need_part, offer_part, offer_interest)
    out, changed = dict(raw), {}
    for q, rules in hits.items():
        if raw[q] != NO:
            changed[q] = {"ai": raw[q], "to": NO, "rules": rules}
            out[q] = NO
    return out, changed


def machine_rules97(kind, raw, need_part, offer_part, offer_interest):
    """機械の決まり q95-v3（指示書97 §1）：M1〜M4 → M5 → M6 の順に当てる（引数と返り値は machine_rules と同じ形）。
    M5：求めが関心で、見る部分に「好き」などがあり「関心」「興味」が無いとき、I1・I2 を「いいえ」。AI が I1・I2・I3 のどれかを「はい」と
    していたら I3 を「はい」（どれも「はい」でなければ I3 は変えない）。M6：見る部分に広すぎる語があるとき、A1・A2・B1・B2・I2 の「はい」を「わからない」。
    変えた質問の rules には、その質問に当たった決まりを当てた順に並べる（答えが変わらなかった質問は残さない）。"""
    part = norm(offer_part)
    out, hit = dict(raw), {}
    for q, rules in _m14(kind, raw, need_part, offer_part, offer_interest).items():   # M1〜M4（q95-v2 と同じ）
        out[q] = NO
        hit[q] = list(rules)
    if kind == "関心" and any(w in part for w in LIKE_WORDS) and not any(w in part for w in INTEREST_WORDS):   # M5
        for q in M5_Q:
            if q in raw:
                out[q] = NO
                hit.setdefault(q, []).append("M5")
        if "I3" in raw and any(raw.get(q) == YES for q in KIND_Q["関心"]):
            out["I3"] = YES
            hit.setdefault("I3", []).append("M5")
    if any(w in part for w in BROAD_WORDS):                              # M6
        for q in BROAD_Q:
            if out.get(q) == YES:
                out[q] = UNK
                hit.setdefault(q, []).append("M6")
    return out, {q: {"ai": raw[q], "to": out[q], "rules": rules} for q, rules in hit.items() if out[q] != raw[q]}


def has_give(offer_part):
    """見る部分に渡す言葉（GIVE_WORDS）があるか（指示書97 §1 の §3 の直し）。"""
    part = norm(offer_part)
    return any(w in part for w in GIVE_WORDS)


def decide97(kind, ans, give):
    """判定表 q95-v3（指示書97 §1）：求めが行いで A3 が「はい」のとき 補う にするのは、見る部分に渡す言葉があるとき（give）だけ（decide95 と同じ）。
    渡す言葉が無ければ q91-v2 の判定表（A1・A2 が「はい」でなければ、渡す言葉が無くても 補う）。返り値は decide と同じ形。"""
    return decide95(kind, ans) if give else decide(kind, ans)


def condition_flag(label, c, clash=False):
    """条件の印（追補1 §2）。label: 判定表のラベル。c: C の答え（聞かないときは None か「はい」）。
    clash: 今の機械の条件の確かめ（cond_clash）が当たったか。印はつながりのあるラベル（FLAG_LINKS）のときだけ、ほかは「なし」。"""
    if label not in FLAG_LINKS:
        return FLAG_NONE
    if clash or c == NO:
        return FLAG_DIFF
    if c == UNK:
        return FLAG_UNK
    return FLAG_NONE


# ── 1 つの向き ────────────────────────────────────────────────────────────────────
def need_atoms(atoms, x, F):
    """x の求めの部品（側）。否定の句だけの部品（C4 と同じ形）は外す。返り値: (聞く部品, 外した部品)。"""
    keep, drop = [], []
    for a in atoms:
        if a["who"] == x and a["kind"] == "側":
            (drop if GD.negation_only(a["text"], F.get(a["field"], "")) else keep).append(a)
    return keep, drop


def ask_need(send, call, u, mk, sha=SHA256):
    """求めの質問を 1 回（§2）。u: 一文と見る部分（unit の形）。mk: 機械で決めた種類（machine_kind）か None。sha: 質問のファイル。
    返り値: (求めの記録, 写した語句 か None)。記録の kind_raw は AI の答えのままの種類、kind は確かめの後の種類（形の失敗なら None）。"""
    fields = need_fields(bool(mk))
    name = schema_name("need", n3_only=bool(mk))
    r, rr = send(call, need_prompt(u["sentence"], u["part"], bool(mk), sha), name)
    why, ans = read(r, fields)
    nd = {"call": call, "machine_kind": mk, "schema": name, "fail": why, "answers": {}, "demoted": {},
          "n3_quote_fail": None, "kind_raw": None, "kind": None, **_tokens(rr)}
    if why:
        return nd, None
    nd["answers"] = {q: ans[q] for q in NEED_Q if q in ans}
    if not mk:
        for q in ("N1", "N2"):                         # N1・N2 は相手の語句と同じに確かめる（見る部分と重なる）
            if ans[q] == YES:
                f = check_quote(ans[f"{q}_quote"], u)
                if f:
                    nd["demoted"][q] = f
    nd["n3_quote_fail"] = check_quote(ans["N3_quote"], u)   # N3 は確かめずに記録だけ
    chk = {q: (UNK if q in nd["demoted"] else v) for q, v in nd["answers"].items()}
    nd["kind_raw"] = mk or kind_from(ans["N1"], ans["N2"])
    nd["kind"] = mk or kind_from(chk["N1"], chk["N2"])
    return nd, {q: ans[f"{q}_quote"] for q in NEED_Q if f"{q}_quote" in ans}


def new_pair(**kw):
    """組の記録の空の形。"""
    return {**kw, "asked": False, "call": None, "kind_raw": None, "kind": None, "with_c": None, "fail": None, "answers": {}, "demoted": {},
            "need_quote_fail": None, "label_model": None, "label": None, "reason_model": None, "reason": None,
            "detail_model": None, "detail": None, "machine": [], "cond_clash": False,
            "condition_flag_model": FLAG_NONE, "condition_flag": FLAG_NONE,
            "prompt_tokens": 0, "completion_tokens": 0, "seconds": None}


def ask_pair(send, call, nd, nu, ou, gate=False, pr=None, sha=SHA256, offer_interest=False, rules=None):
    """組の質問を 1 回（§3・§4）。先に外す・語句の確かめ・判定表・今の機械の確かめ・条件の印（追補1）を含む。
    nd: 求めの記録（ask_need）。nu・ou: 求め・相手の一文と見る部分（unit の形）。先に外す・条件の確かめは見る部分（part）で見る。
    gate: 関門（§1）が相手の部品の引用に当たるか（当たれば、確かめの後のラベルを わからない に下げる）。
    pr: 組の記録（new_pair）。sha: 質問のファイル（規則の版も、これで決まる）。返り値: (組の記録, 写した語句 か None)。
    聞かない組では send を呼ばない。offer_interest：相手の部品が関心の欄か（q95-v1 の M1 だけが使う。AI には送らない）。
    q95-v1：判定表の後の札（AI の答えのまま・確かめの後のどちらか）が 同じ なら、聞き直しの質問 R を別の 1 回で聞く（呼び出しの番号は call＋「.r」）。
    rules：規則の版（指示書96。None なら質問のファイルで決まる）。q95-v2 は q95-v1 から R を外しただけ。"""
    rules = rules_of(sha, rules)
    pr, quotes = _ask_pair(send, call, nd, nu, ou, gate, pr, sha, offer_interest, rules)
    if rules not in MACHINE_RULES:
        return pr, quotes
    for k, v in (("label_model_norules", pr["label_model"]), ("detail_model_norules", pr["detail_model"]), ("ruled", {}),
                 ("table_fix_model", False), ("table_fix", False)):
        pr.setdefault(k, v)
    if rules not in R_RULES:
        return pr, quotes
    pr["label_model_pre_r"], pr["label_pre_r"] = pr["label_model"], pr["label"]
    pr["r"] = None
    if "same_kind" in (pr["label_model"], pr["label"]):
        rec, q = ask_r(send, call + ".r", nu, ou, sha)
        pr["r"] = rec
        lab = "partial" if rec["fail"] else R_LABEL[rec["answer"]]
        if lab == "partial":
            why = "形の失敗" if rec["fail"] else rec["answer"]
            if pr["label_model"] == "same_kind":
                pr.update(label_model="partial", reason_model="R", detail_model=f"R（{why}）")
            if pr["label"] == "same_kind":
                pr.update(label="partial", reason="R", detail=f"R（{why}）")
        if q is not None:
            quotes = {**(quotes or {}), **q}
    return pr, quotes


def ask_r(send, call, nu, ou, sha=SHA256_V03):
    """聞き直しの質問 R を 1 回（指示書95 §4）。返り値: (R の記録, 写した語句 か None)。
    記録：answer（はい・いいえ・わからない。形の失敗なら None）・fail・quote_fail（「はい」のとき、写した語句が求めの文にあるか）。"""
    r, rr = send(call, r_prompt(nu["sentence"], nu["part"], ou["sentence"], ou["part"], sha), R_SCHEMA)
    why, ans = read(r, R_FIELDS)
    rec = {"asked": True, "call": call, "schema": R_SCHEMA, "fail": why, "answer": None, "quote_fail": None, **_tokens(rr)}
    if why:
        return rec, None
    rec["answer"] = ans["R"]
    if ans["R"] == YES:
        rec["quote_fail"] = check_quote(ans["R_quote"], nu, overlap=False)
    return rec, {"R_quote": ans["R_quote"]}


def _ask_pair(send, call, nd, nu, ou, gate, pr, sha, offer_interest, rules):
    pr = pr if pr is not None else new_pair()
    pr["kind_raw"], pr["kind"] = nd["kind_raw"], nd["kind"]

    def both(label, reason, detail=None, label_c=None, reason_c=None):
        pr.update(label_model=label, reason_model=reason, detail_model=detail,
                  label=label_c or label, reason=reason_c if label_c else reason, detail=detail)

    if nd["fail"]:
        both("unclear", "形の失敗")
        return pr, None
    if nd["kind_raw"] == KIND_UNKNOWN:
        both("unclear", "求めの種類")
        return pr, None
    if nd["kind_raw"] != "関心" and OFFER_INTEREST_END.search(ou["part"]):   # 先に外す（§4-1）：聞かない
        if nd["kind"] == KIND_UNKNOWN:
            both("irrelevant", None, "先に外す（関心がある）", "unclear", "語句の確かめ")
        else:
            both("irrelevant", None, "先に外す（関心がある）")
        return pr, None
    kind = nd["kind_raw"]
    with_c = nd["answers"].get("N3") in (YES, UNK)
    fields = pair_fields(kind, with_c)
    name = schema_name("pair", kind, with_c=with_c)
    r, rr = send(call, pair_prompt(nu["sentence"], nu["part"], ou["sentence"], ou["part"], kind, with_c, sha), name)
    why, ans = read(r, fields)
    pr.update(asked=True, call=call, with_c=with_c, fail=why, schema=name, **_tokens(rr))
    if why:
        both("unclear", "形の失敗")
        return pr, None
    raw = {q: ans[q] for q in KIND_Q[kind]}
    c = ans["C"] if with_c else None                          # C を聞かないときは印が「なし」（追補1。前は機械が「はい」）
    pr["answers"] = {**raw, "C": c if with_c else "機械"}
    table = decide
    adj = raw
    if rules in MACHINE_RULES:                                # 指示書95・96・97：機械の決まり → 判定表の直し（AI の答えは answers に残す）
        table = decide95
        rule_fn = machine_rules
        if rules in V97_RULES:                                # 指示書97：M5・M6・渡す言葉があるときだけ A3 で 補う
            give = pr["give"] = has_give(ou["part"])
            table = lambda k, a: decide97(k, a, give)  # noqa: E731
            rule_fn = machine_rules97
        adj, pr["ruled"] = rule_fn(kind, raw, nu["part"], ou["part"], offer_interest)
        nm = decide(kind, raw)                               # 決まりを入れない札（q91-v2 の判定表・AI の答えのまま）
        pr["label_model_norules"], pr["detail_model_norules"] = nm[0], nm[2]
        pr["table_fix_model"] = decide(kind, adj)[0] != table(kind, adj)[0]
    lm, rm, dm = table(kind, adj)
    pr.update(label_model=lm, reason_model=rm, detail_model=dm, condition_flag_model=condition_flag(lm, c))
    # 確かめの後：語句の確かめ（§4-2）→ 判定表 → 今の機械の確かめ（§4-3 の 5）→ 条件の印（追補1）
    pr["need_quote_fail"] = check_quote(ans["need_quote"], nu, overlap=False)
    for q in KIND_Q[kind]:
        if raw[q] == YES:
            f = check_quote(ans[f"{q}_quote"], ou)
            if f or pr["need_quote_fail"]:
                pr["demoted"][q] = f or "need_quote"
    if nd["kind"] == KIND_UNKNOWN:
        pr.update(label="unclear", reason="語句の確かめ", detail="求めの種類")
    else:
        chk = {q: (UNK if q in pr["demoted"] and v == YES else v) for q, v in adj.items()}   # 「はい」のままの答えだけを下げる
        lc, rc, dc = table(nd["kind"], chk)
        if rules in MACHINE_RULES:
            pr["table_fix"] = decide(nd["kind"], chk)[0] != lc
        if lc == "unclear" and rc == "AI の答え" and any(q in pr["demoted"] for q in KIND_Q[nd["kind"]]):
            rc = "語句の確かめ"
        if lc not in ("unclear", "irrelevant"):
            if gate:
                pr["machine"].append("関門（§1）が力の側の引用に当たる")
                lc, rc, dc = "unclear", "今の機械の確かめ", lc
            pr["cond_clash"] = bool(CK.cond_clash(nu["part"], ou["part"]))   # 追補1：下げずに印を「違う」にする
        pr.update(label=lc, reason=rc, detail=dc, condition_flag=condition_flag(lc, c, pr["cond_clash"]))
    return pr, {k: ans[k] for k in fields if k.endswith("_quote")}


def held(pairs):
    """選ぶ段に渡さない組（追補1 §3）：確かめの後の印が「違う」「分からない」。返り値: {候補の番号: 渡さない理由}。"""
    return {pr["cand"]: HOLD[pr["condition_flag"]] for pr in pairs.values() if pr["condition_flag"] in HOLD}


def ask_direction(send, pid, x, order, cands, atoms, F, META, sha=SHA256, rules=None):
    """1 つの向き（x の求め × 相手）。send(呼び出しの番号, プロンプト, スキーマの名前) → (答え, 記録の 1 行)。sha: 質問のファイル。
    rules: 規則の版（指示書96。None なら質問のファイルで決まる）。
    order: この向きの候補の番号の並び（C001…）。返り値: {"labels", "needs", "pairs", "counts", "texts"}。
    labels は checks.check_labels と同じ形（cand・link＝AI の答えのまま・final＝確かめの後・why・lab）。texts は写した語句（文）。"""
    A = {a["id"]: a for a in atoms}
    keep, drop = need_atoms(atoms, x, F)
    dropped = {a["id"] for a in drop}
    needs, pairs, texts, labels = {}, {}, {"needs": {}, "pairs": {}}, {}
    for n, a in enumerate(keep, 1):
        nd, q = ask_need(send, f"{pid}.n{n:02d}", unit(a, F), machine_kind(a, META), sha)
        needs[a["id"]] = {"call": nd["call"], "atom": a["id"], **nd}
        if q is not None:
            texts["needs"][nd["call"]] = q
    for cid in order:
        c = cands[cid]
        L, R = A[c["left"]], A[c["right"]]
        pr = new_pair(cand=cid, need=L["id"], offer=R["id"])
        if L["id"] in dropped:                                 # 否定の句だけの求め（C4 と同じ）：候補に数えない
            pr.update(label_model="excluded", label="excluded", reason="否定の句だけ")
            pairs[cid] = pr
            continue
        pr, q = ask_pair(send, f"{pid}.{cid}", needs[L["id"]], unit(L, F), unit(R, F),
                         gate=bool(R["kind"] in ("力", "関心") and R["exclude"]), pr=pr, sha=sha, offer_interest=R["kind"] == "関心",
                         rules=rules)
        if q is not None:
            texts["pairs"][pr["call"]] = q
        pairs[cid] = pr
        labels[cid] = {"cand": c, "link": pr["label_model"], "final": pr["label"],
                       "why": [pr["reason"]] if pr["reason"] else [], "lab": {}}
    return {"labels": labels, "needs": needs, "pairs": pairs, "texts": texts, "counts": direction_counts(needs, pairs, len(drop))}


def direction_counts(needs, pairs, negation_only=0):
    """向きの数：送った回数・形の失敗（理由ごと）・止めるか（§4-4：形の失敗が送った回数の 1 割を超えたら止める）。"""
    fails = {k: 0 for k in FORM_FAILS}
    rs = [pr["r"] for pr in pairs.values() if (pr.get("r") or {}).get("asked")]    # 聞き直しの質問 R（q95-v1 だけ。q95-v2 は無い）
    sent = len(needs) + sum(1 for pr in pairs.values() if pr["asked"]) + len(rs)
    for r in list(needs.values()) + [pr for pr in pairs.values() if pr["asked"]] + rs:
        if r["fail"]:
            fails[r["fail"]] += 1
    nfail = sum(fails.values())
    ok = not (sent and nfail > FORM_FAIL_SHARE * sent)
    return {"ok": ok, "sent": sent, "form_fail": nfail, "form_fail_by": fails, "negation_only": negation_only}


def _tokens(rr):
    tm = (rr or {}).get("timings") or {}
    tin = int((rr or {}).get("prompt_tokens") or tm.get("prompt_n") or 0)
    tout = int((rr or {}).get("completion_tokens") or tm.get("predicted_n") or 0)
    sec = None
    if (rr or {}).get("t_send") is not None and (rr or {}).get("t_end") is not None:
        sec = round(rr["t_end"] - rr["t_send"], 3)
    return {"prompt_tokens": tin, "completion_tokens": tout, "seconds": sec}


def summarize(res_by_dir, passed_field):
    """全体の数（§6）。res_by_dir: {向き: ask_direction の返り値}。passed_field: 補完で渡さなかった same_field の数。"""
    from collections import Counter
    out = {"calls": {"need": 0, "pair": 0}, "prompt_tokens": 0, "completion_tokens": 0, "labels_model": Counter(), "labels": Counter(),
           "reasons_model": Counter(), "reasons": Counter(), "need_kinds_raw": Counter(), "need_kinds": Counter(),
           "machine_kinds": Counter(), "yes": 0, "yes_demoted": 0, "need_yes": 0, "need_yes_demoted": 0,
           "quote_fails": Counter(), "need_quote_fails": Counter(), "n3_quote_fails": Counter(), "form_fail_by": Counter(),
           "not_asked": Counter(), "same_field_not_passed": passed_field, "directions_ok": {},
           "condition_flags_model": {}, "condition_flags": {}, "condition_held": Counter(), "cond_clash": 0}
    for pid, res in res_by_dir.items():
        out["directions_ok"][pid] = res["counts"]["ok"]
        out["form_fail_by"].update({k: v for k, v in res["counts"]["form_fail_by"].items() if v})
        for nd in res["needs"].values():
            out["calls"]["need"] += 1
            out["prompt_tokens"] += nd["prompt_tokens"]
            out["completion_tokens"] += nd["completion_tokens"]
            out["need_kinds_raw"][nd["kind_raw"] or "形の失敗"] += 1
            out["need_kinds"][nd["kind"] or "形の失敗"] += 1
            if nd["machine_kind"]:
                out["machine_kinds"][nd["machine_kind"]] += 1
            for q in ("N1", "N2"):
                if nd["answers"].get(q) == YES and not nd["machine_kind"]:
                    out["need_yes"] += 1
                    if q in nd["demoted"]:
                        out["need_yes_demoted"] += 1
                        out["quote_fails"][nd["demoted"][q]] += 1
            if nd["n3_quote_fail"] and nd["answers"].get("N3") == YES:
                out["n3_quote_fails"][nd["n3_quote_fail"]] += 1
        for pr in res["pairs"].values():
            out["labels_model"][pr["label_model"]] += 1
            out["labels"][pr["label"]] += 1
            if pr["reason_model"]:
                out["reasons_model"][pr["reason_model"]] += 1
            if pr["reason"]:
                out["reasons"][pr["reason"]] += 1
            for key, lab in (("condition_flags_model", pr["label_model"]), ("condition_flags", pr["label"])):   # 印の数をラベルごとに（追補1 §2）
                f = pr["condition_flag_model" if key == "condition_flags_model" else "condition_flag"]
                out[key].setdefault(lab, Counter())[f] += 1
            if pr["condition_flag"] in HOLD:
                out["condition_held"][HOLD[pr["condition_flag"]]] += 1
            out["cond_clash"] += int(bool(pr.get("cond_clash")))
            if not pr["asked"]:
                out["not_asked"][pr["reason"] or pr["detail_model"] or "?"] += 1
                continue
            out["calls"]["pair"] += 1
            out["prompt_tokens"] += pr["prompt_tokens"]
            out["completion_tokens"] += pr["completion_tokens"]
            if pr["need_quote_fail"]:
                out["need_quote_fails"][pr["need_quote_fail"]] += 1
            for q in KIND_Q.get(pr["kind_raw"], ()):
                if pr["answers"].get(q) == YES:
                    out["yes"] += 1
                    if q in pr["demoted"]:
                        out["yes_demoted"] += 1
                        if pr["demoted"][q] != "need_quote":
                            out["quote_fails"][pr["demoted"][q]] += 1
    q95 = [pr for res in res_by_dir.values() for pr in res["pairs"].values() if "label_model_pre_r" in pr]
    if q95:                                                    # 指示書95（q95-v1）のときだけ足す（q91-v2 の数は前と同じ形）
        rs = [pr["r"] for pr in q95 if pr.get("r")]
        out["calls"]["r"] = len(rs)
        for r in rs:
            out["prompt_tokens"] += r["prompt_tokens"]
            out["completion_tokens"] += r["completion_tokens"]
        out["q95"] = {"r_asked": len(rs), "r_answers": dict(sorted(Counter(r["answer"] or "形の失敗" for r in rs).items())),
                      "r_quote_fails": dict(sorted(Counter(r["quote_fail"] for r in rs if r["quote_fail"]).items())),
                      "ruled": dict(sorted(Counter(x for pr in q95 for v in pr["ruled"].values() for x in v["rules"]).items())),
                      "table_fix_model": sum(1 for pr in q95 if pr["table_fix_model"]),
                      "labels_model_norules": dict(sorted(Counter(pr["label_model_norules"] for pr in q95).items(), key=lambda kv: str(kv[0]))),
                      "labels_model_pre_r": dict(sorted(Counter(pr["label_model_pre_r"] for pr in q95).items(), key=lambda kv: str(kv[0])))}
    q96 = [pr for res in res_by_dir.values() for pr in res["pairs"].values() if "label_model_norules" in pr and "label_model_pre_r" not in pr]
    if q96:                                                    # 指示書96（q95-v2・R なし）のときだけ足す
        out["q96"] = {"ruled": dict(sorted(Counter(x for pr in q96 for v in pr["ruled"].values() for x in v["rules"]).items())),
                      "table_fix_model": sum(1 for pr in q96 if pr["table_fix_model"]),
                      "labels_model_norules": dict(sorted(Counter(pr["label_model_norules"] for pr in q96).items(), key=lambda kv: str(kv[0])))}
    out["calls"]["total"] = out["calls"]["need"] + out["calls"]["pair"] + out["calls"].get("r", 0)
    yes_all = out["yes"] + out["need_yes"]
    out["yes_demoted_share"] = round((out["yes_demoted"] + out["need_yes_demoted"]) / yes_all, 4) if yes_all else None
    for key in ("condition_flags_model", "condition_flags"):
        out[key] = {lab: dict(sorted(c.items())) for lab, c in sorted(out[key].items(), key=lambda kv: str(kv[0]))}
    return {k: (dict(sorted(v.items())) if isinstance(v, Counter) else v) for k, v in out.items()}
