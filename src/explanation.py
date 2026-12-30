"""接続の説明 — 段階1（固定のデータ・LLM なし）の契約と描き方（指示書68 §1・生成仕様 expl-v0.4）。

- validate(card): カードの JSON がスキーマ（schemas/explanation_card_v0.4.schema.json）に通るか
- check(card): 機械の確かめ（仕様 §6・§12-4 のうち段階1で通すもの）。落ちた部分を除いたカードと、落ちた理由を返す
  引用の実在・句の長さ・ラベル・R1／R2 の述語・① の根拠の印と閉じた語彙・禁止の語・呼び方・補充しない
- render_symbolic(card): 確かめを通った部分だけを HTML にする。呼び方は記号のまま（⟦V⟧＝見る人・⟦T⟧＝相手）
- personalize(html, reader, names): 読む人に合わせて記号を置き換える
  reader="viewer"（画面1・2）: 見る人＝「あなた」、相手＝「〇〇さん」
  reader="recipient"（画面3）: 一人称・二人称を使わない。両方ともユーザー名
  画面3 は、画面2 で保存した記号のままの HTML を、置き換えるだけで描く（再生成しない）

数値（g・gate・スコア）・生テキスト・根拠・evidence_span は扱わない。画面に例文を直接書かない（文はカードの JSON から）。
"""
import hashlib
import html
import json
import os
import re
import unicodedata

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "schemas",
                           "explanation_card_v0.7.schema.json")
SCHEMA_VERSION = "expl-v0.7"                          # 指示書73 順3: 目的の status に open を足した（v0.4 のファイルも残す）
SHOWN_STATUSES = ("explained", "open")                # ① と組を出す目的の状態（指示書73 §1）
RELATION_RULE_VERSION = "rel-v0.4"                    # 指示書72: R1・R2 の述語を広げた（仕様 §14 v0.6）
FORBIDDEN_VERSION = "forbid-v0.5"                      # 指示書81 追補1: 「同種」とラベルの英語の名前を足した
QUOTE_MAX = 40
# 説明の生成の流れ（指示書81。ラベル v0.3 → 選ぶ・まとめる v0.1）で作ったカードの印: generation.prompt1_sha がこの値。
# このカードには、仕様 v0.4 の形の決まり（句の長さ・R1／R2 の述語・① の閉じた語彙・{O} が必ずある）を当てない。
# 安全の確かめ（引用の実在・目的への所属・向き・連絡先・禁止の語・名前・「あなた」・組に無い数値・根拠の印）は当てる
PIPELINE_PROMPT1_SHA = "02ec1ca8362431e8caafd0dd59c62e461e532e53ec5632f4d16beb268c7e9f6e"
# ラベル v0.4（指示書90・explain-v09。候補を小分けにして読ませる）で作ったカードも、流れのカード
PIPELINE_PROMPT1_SHAS = (PIPELINE_PROMPT1_SHA, "a26a2aa02898c91112c21df14318b0a8cdcfb8dee78be95f37f171c7c9b5aff7",
                         # 質問の方式（指示書91・explain-v10）で作ったカードも、流れのカード
                         "acb05d68bcf5d4056123d4658198219d02bc281fa4a69e35af73fb2403a1b153",
                         # 質問 v0.2（指示書92・explain-v11・explain-v11-low）で作ったカードも、流れのカード
                         "9d48f1408aa80382cdf6f7d6f38ce781bf619d095d34fa10fb673dee3b2e46ed",
                         # 質問 v0.3（指示書95・explain-v12）で作ったカードも、流れのカード
                         "d0955de90721a68ba0e04b8c661fa730cdc7de4dde9d245ba092ca717d68f97d")

V, T = "⟦V⟧", "⟦T⟧"                      # 記号のままの HTML の中の呼び方（見る人・相手）

# 関係のラベル（仕様 §3-1・rel-v0.3）: (関係の名前, 裏付けの事実)
RELATIONS = {
    "R1": ("足りない役割を補える", "その役割を担ってきた（経験）"),
    "R2": ("足りない役割を補える", "その立場で関われると書いている（申告）"),
    "R3": ("必要な資源を提供できる", "その資源を持っている"),
    "R4": ("同じ関心でつながれる（補完ではない）", "関心が同じ"),
}
# 関係の名前（指示書85 §2-3・仕様 §18-3）。要素の対ごとに、上から順に決める（目的ごとに一つに丸めない）:
#   目的の種類が共鳴 → interest／種類が資源 → resource／種類が経験・申告・能力 → role／決まらない → 名前を出さない
#   （その対は check() で「組を出さない」。その対を根拠にした ① も出さない）。カードの relation（R1〜R4）は記録のまま変えない
RELATION_NAMES = {"interest": "同じ関心の組み合わせ", "resource": "資源に関わる組み合わせ", "role": "役割に関わる組み合わせ"}
RELATION_NAMES_VERSION = "relname-v1"
# 種類（経験・申告・資源・能力）は欄で決める（2026-11-21。説明の流れの部品の BASIS と同じ対応）
KIND_OF_FIELD = {"offer": "申告", "state.持っているもの": "資源", "state.できること_型": "能力", "state.経験": "経験"}
# 種類の印（指示書85 §2-2）。根拠の行にだけ出す（関係の名前には付けない）。役割の組（経験・申告・能力）だけ。
# 共鳴の目的の対と資源の対には付けない。「申告」の語は使わない。語は KAORU が画面写しで見て決める（報告85 の対応表）
KIND_MARKS = {"経験": "経験の記述", "申告": "力になれることの記述", "能力": "現状の記述"}
# 根拠の行の欄の名前（プロフィールの見出しと同じ）。指示書85 §2-1：裏付けの事実は「〔欄の名前〕に、こう書いています」＋原文
FIELD_NAMES = {"offer": "力になれること", "interest": "関心", "state.持っているもの": "持っているもの",
               "state.できること_型": "できること（型）", "state.縛られているもの": "縛られているもの", "state.未分類": "未分類",
               "state.経験": "そう考えるに至った経験", "state.なぜ": "その根にある捉え方", "state.背景": "背景"}
EVIDENCE_TEXT = "{who}の「{field}」に、こう書いています："
# R1・R2 の述語（仕様 §12-4 の 10 を §14 v0.6・rel-v0.4 で改める。指示書72・報告72 の確認 2026-11-16）
# R1（経験）: 過去の経験を表す文末。願望（〜したい）・思い（〜と思いました）・変化（〜ようになりました）・
#   続いていた状態（〜ていた・〜ていました）・関係の無い過去（〜だった・〜でした・〜かった）は通さない
R1_PRED = re.compile(
    r"(?:て|んで|いで)き(?:た|ました)"                                                  # 〜てきた・〜んできた・〜てきました
    r"|(?<!思い)(?<!願い)(?<!考え)(?<!感じ)(?<!ようになり)(?<!てい)(?<!でい)ました"       # 〜しました（除く形は上のとおり）
    r"|(?<!だっ)(?<!かっ)(?<!思っ)(?<!願っ)(?<!でし)(?<!まし)(?<!てい)(?<!でい)(?<!ようになっ)"
    r"た(?=[。、]|$)")                                                                  # 〜した・〜作った（文末・読点の前）
# R2（申告）: できる・関われる・手伝える と、その丁寧の形。願望（〜できるように）・言い切らない形（〜かも）は通さない
R2_PRED = re.compile(r"(?:でき|関われ|手伝え)(?:る|ます)(?!ように|かも)")
# 禁止の語（仕様 §6-6。版ごとに管理する）
FORBIDDEN_WORDS = ("相性", "おすすめ", "オススメ", "間違いなく", "最適", "今すぐ", "してください", "しましょう", "満たせる")
# ラベルの語（指示書81 追補1 §3-2）。英語の名前は大文字・小文字を区別しない
LABEL_WORDS = ("同種", "same_kind", "relational", "partial", "same_interest", "topic_only", "irrelevant", "unclear",
               "resolves", "eases", "worsens", "constrains")
FORBIDDEN_WORDS = FORBIDDEN_WORDS + LABEL_WORDS
# 流れのカード（指示書81 追補1 §3-2）の ① の各文の終わり（言い方を根拠より強くしない）
PIPELINE_MEANING_END = "可能性があります。"
CONTACT = re.compile(r"https?://|www\.|[\w.+-]+@[\w-]+\.[\w.-]+|\d{2,4}-\d{2,4}-\d{3,4}")
# ① の閉じた語彙（仕様 §4-3・§12-4 の 11）: どの文も「〜可能性があります。」で終わる
MEANING_END = ("になれる可能性があります。", "に関われる可能性があります。")
# ── 表示の文（指示書71・仕様 v0.5、指示書73・仕様 v0.7 の追記）。すべて決まった型で、LLM は使わない ───────────
# v0.4 の「見つかりません」の文は v0.5 で、v0.5 の「つながった後に確かめられること」は v0.7 で使わなくなった。
# 保存済みの表示（画面2・承認時）は HTML の文字列のまま読むので、古い文の定数は要らない（描き直さない）。
RENDER_VERSION = "v0.9"                                          # 指示書85：根拠の行・関係の名前・v4 の人の呼び方
FOOTER_TEXT = ("AI による説明です。並び順は近さの順ではありません。説明は、選ばれた理由ではなく、"
               "二人の公開の文から読み取った、つながる意味です。機械の確かめは正しさを保証しません。")
SUMMARY_MEANING = "{list}に、つながる意味があります。"           # 要旨（v0.7 §15-2）。つながる意味がある目的だけ
NEED_HEAD = "{n}が求めている相手"                                 # 目的の欄が無い人（v4）の側の呼び方（指示書85 §2-4。「目的1」を使わない）
STATE_TEXT = {                                                   # 目的ごとの状態の 1 行（v0.7 §15-1。数値・割合は出さない）
    "all": "この目的の要素のすべてに、つながる意味があります。",
    "part": "この目的の要素の一部に、つながる意味があります。",
    "unknown": "この目的については、公開の文からは分かりません。",
}
BASIS_SUMMARY = "根拠を見る ›"                                   # 根拠・分からないこと・問いを畳む（v0.5 §13-3）
FACT_HEAD = "文からは分からないこと"                             # 分からないこと（事実だけ。v0.7 §15-3）
FACT_TEXT = "「{quote}」について、{who}の経験は公開の文からは分かりません。"
MUST_PREFIX = "欠かせない要素："
ASK_HEAD = "つながった後に尋ねること"                            # 問い（事実と混ぜない。v0.7 §15-4）
ASK_TEXT = "「{quote}」について、経験はありますか。いまは、関われる状況ですか。"
BASIS_HEAD = "根拠"                                             # 根拠の節の見出し（v0.8 §16-3。v0.7 までは「その根拠として」）
# 画面3 の組み直し（v0.8 §16-4）の印と見出し。見出しは決まった型で、LLM は使わない
MAIN_OPEN, MAIN_CLOSE = "<!--ex:main-->", "<!--/ex:main-->"
REV_OPEN, REV_CLOSE = "<!--ex:rev:{kind}-->", "<!--/ex:rev-->"   # kind: p＝相手に目的がある／s＝求めている相手（v4）
SIDE_HEAD_REV = {"p": "{t}（受けた人）の目的から見た、{v}", "s": "{t}（受けた人）が求めている相手から見た、{v}"}
SIDE_HEAD_MAIN = "{v}（申請した人）の目的から見た、{t}"
SIDE_HEAD_MAIN_NEED = "{v}（申請した人）が求めている相手から見た、{t}"      # 申請した人が v4（指示書85 §2-4）
DELETED_TEXT = "本文は削除されました"
SUPPLEMENT_BUTTON = '<button type="button" class="ex-supp-btn">補足する ›</button>'
HIDDEN_STATUSES = ("pending",)


# ── 契約 ─────────────────────────────────────────────────────────────────────────
SCHEMA_FILES = {"expl-v0.4": "explanation_card_v0.4.schema.json", "expl-v0.7": "explanation_card_v0.7.schema.json"}


def schema(version=None):
    """カードのスキーマ。版を渡せば、その版のファイル（前の版のカードは前の版のスキーマで確かめる）。無ければいまの版。"""
    name = SCHEMA_FILES.get(version or SCHEMA_VERSION, os.path.basename(SCHEMA_PATH))
    with open(os.path.join(os.path.dirname(SCHEMA_PATH), name), encoding="utf-8") as f:
        return json.load(f)


def validate(card):
    """スキーマに通るか（カードの schema_version の版のスキーマで）。戻り値: (通ったか, 理由の一覧)。"""
    from jsonschema import Draft202012Validator
    version = card.get("schema_version") if isinstance(card, dict) else None
    errs = sorted(Draft202012Validator(schema(version)).iter_errors(card), key=lambda e: list(e.path))
    return (not errs), [f"{'/'.join(str(p) for p in e.path) or '(全体)'}: {e.message}" for e in errs]


def output_digest(card):
    """output_digest を除いたカードを正準化した JSON（キーの順・区切りを固定・NFC）の sha256。"""
    body = {k: v for k, v in card.items() if k != "output_digest"}
    s = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(unicodedata.normalize("NFC", s).encode("utf-8")).hexdigest()


# ── 機械の確かめ（仕様 §6・§12-4）────────────────────────────────────────────────────
def _side_parts(ref):
    side, kind, rest = ref.split(".", 2)
    return side, kind, rest


def _purpose_key(purpose_ref):
    return purpose_ref.split(".", 2)[2]                 # "viewer.purpose.p1" → "p1"


def _field_key(ref):
    """参照 → 欄の名前の鍵（offer・interest・state.持っているもの など）。"""
    side, kind, rest = _side_parts(ref)
    return kind if kind in ("offer", "interest") else f"{kind}.{rest}"


def offer_kind(offer_ref):
    """相手の文の種類（経験・申告・資源・能力）。欄で決まる（2026-11-21）。決まらなければ None。"""
    return KIND_OF_FIELD.get(_field_key(offer_ref))


def relation_group(purpose_kind, element):
    """関係の名前の鍵（指示書85 §2-3）。上から順に：共鳴の目的 → interest／資源 → resource／経験・申告・能力 → role／
    決まらない → None（名前を出さない）。"""
    if purpose_kind == "共鳴":
        return "interest"
    k = offer_kind(element["offer_ref"])
    if k == "資源":
        return "resource"
    if k in ("経験", "申告", "能力"):
        return "role"
    return None


def kind_mark(purpose_kind, element):
    """種類の印（指示書85 §2-2）：役割の組（経験・申告・能力）だけ。共鳴の目的・資源・決まらない対には付けない。"""
    if relation_group(purpose_kind, element) != "role":
        return None
    return KIND_MARKS.get(offer_kind(element["offer_ref"]))


# 否定の句の見分け（指示書85 §2-7）。今ある機械の否定の検出（照合の表 v0.3.2-dev §1 の関門「否定」。説明の流れの部品が
# 「外すもの」を決めるのと同じ）を、説明の流れの入口（src/explain_service.py）が入れる。入っていなければ見分けない（並べたまま）
NEGATION_CHECK = None
_NEG_CACHE = {}
# 段落の要素に「すべて」を付けない（指示書89 の C5）：目的の欄が無い人（v4）の求めは段落のまま 1 つの要素なので、組が覆っても
# 「この目的の要素のすべてに」と言わず「一部に」の言い方にする。状態の言い方を弱める方向にだけ働く。説明の流れの入口
# （src/explain_service.py）が、いまの版に確かめ（`[pipeline] guards`）があるときだけ入れる。無ければ前のまま
PARAGRAPH_PART = None


def _paragraph_part():
    f = PARAGRAPH_PART
    if f is None:
        return False
    try:
        return bool(f())
    except Exception:  # noqa: BLE001 — 版が読めないときは前のまま
        return False


# 表示の規則 d100-v1（指示書100 §1-2 の e〜g）。PARAGRAPH_PART と同じ形の切り替え：説明の流れの入口（src/explain_service.py）が、
# いまの版の設定に `[pipeline] display = "d100-v1"` があるときだけ入れる。無ければ前のまま（表示は 1 バイトも変わらない）
#   e：欠かせない要素が無く、組も無い目的でも、分からないことがあれば隠さず出す（状態は「分からない」。見出し・1 行・
#      「根拠を見る」の中の「文からは分からないこと」は今ある形のまま）
#   f：目的の欄が無い人（v4）の側の「分からない」の 1 行を「この求めについては、…」にする
#   g：「この目的の要素のすべてに、…」を「この目的に、つながる意味があります。」にする
DISPLAY_D100 = None
D100_VERSION = "d100-v1"
D100_TEXT = {"all": "この目的に、つながる意味があります。", "unknown_need": "この求めについては、公開の文からは分かりません。"}


def _d100():
    f = DISPLAY_D100
    if f is None:
        return False
    try:
        return bool(f())
    except Exception:  # noqa: BLE001 — 版が読めないときは前のまま
        return False


# 表示の規則 d101-v1（指示書101）。二人の文を枠の中で上下に並べて見せる。切り替えの形は d100-v1 と同じ：説明の流れの入口
# （src/explain_service.py）が、いまの版の設定に `[pipeline] display = "d101-v1"` があるときだけ入れる。無ければ前のまま。
# 保存する記号のままの HTML には印 D101_MARK を付け、並べ直す道（side_layout・incoming_html・承認の後の表示）は、いまの切り替えでは
# なくこの印で見分ける（前に保存した表示は前の形のまま・描き直さない）。d100-v1 の e（出なかった側も隠さない）を含む
DISPLAY_D101 = None
D101_VERSION = "d101-v1"
D101_MARK = "<!--ex:d101-->"
D101_READ = "<!--ex:d101:read-->"          # 画面3 だけ、注意の一文の後に「〇〇さんも、申請の前に…」を入れる所
D101_BELOW = "<!--ex:d101:below-->"        # 画面3 だけ「気になることは、下の欄で尋ねられます。」を入れる所（説明の全体で一度）
D101_ABOUT = '<details class="ex-about">'  # 「この説明について」の始まり（承認の後の補足は、この前に入れる）
D101_YOU, D101_THEM = "ex-you", "ex-them"  # 色を人で決める（あなた＝--band-main・相手＝--band-rev）。記号 ⟦cV⟧・⟦cT⟧ を置き換える
_CV, _CT = "⟦cV⟧", "⟦cT⟧"
_BELOW_SLOT = "⟦below⟧"                     # 描く途中の印（利用者の文の ⟦ は文字の参照にするので、当たらない）
_D101_SYM = re.compile("⟦(c?)([VT])⟧")
D101_TEXT = {
    "note": "AI が、二人のプロフィールを読み比べた結果です。まちがえることがあります。",
    "read": "{v}も、申請の前にこの内容を読んでいます。",
    "side": "{n}の求めと、{o}",
    "goal": "目的：{title}",
    "label": "{who}の「{field}」",
    "mid": {"role": "AI は、近い内容と読みました", "resource": "AI は、求めに役立つものと読みました",
            "interest": "AI は、関心が近いと読みました"},
    "full": "全文を見る",
    "none_frame": "{o}のプロフィールには、近い内容を見つけられませんでした。",
    "none_line": "近い内容を見つけられませんでした。",
    "more_frame": "ほかの相手像も見る",
    "more_line": "必要としている相手を見る",
    "not_mismatch": "合わないという意味ではありません。書いていないだけかもしれません。",
    "below": "気になることは、下の欄で尋ねられます。",
    "about": "この説明について",
    "about_lead": "「必要としている相手」と「力になれること」は、それぞれの話をもとに AI がまとめ、プロフィールに載っている文です。",
    "about_meaning": "AI が書いた説明",
    "about_unknown": "分からないこと",
    "about_ask": "つながった後に尋ねること",
    "about_last": "並び順は近さの順ではありません。機械の確かめは正しさを保証しません。",
}
D101_NEED_FIELD, D101_PURPOSE_FIELD = "必要としている相手", "目的"
# 画面3（申請を受けた人の詳細の画面）の、説明のほかの部分（指示書101 §3）。保存した表示が d101-v1 のときだけ使う
D101_SCREEN3 = {
    "title": "{v}から、つながりの申請が届きました",
    "profile": "{v}のプロフィール",
    "ask_head": "{v}に尋ねる・伝える",
    "ask_note": "二人だけが読めます。送っても、承認したことにはなりません。",
    "ask_placeholder": "違っている点や、聞きたいこと",
    "decide_head": "どうするかは、あなたが決めてください",
    "approve_label": "承認すると",
    "approve_text": "接続が成立し、メッセージを送り合えるようになります。つながったことは、ほかの人にも公開され、記録に残ります。",
    "decline_label": "見送ると",
    # 指示書109 §5（src/connection_text.py の decline_note と同じ文。{v} は「名前 さん」）
    "decline_text": "{v}に伝わり、ここでのやり取りは消えます。どちらかがプロフィールを作り直すと、また申請できるようになります。続けて断りたいときは、次の確認で「今後は受けない」を選べます。",
    "check": "AI の読み比べと、分からない所を読みました",
    "approve": "承認する",
    "decline": "見送る",
    # 見送りの確認（1 回）と任意の補足（400 字）は、今の受信箱の文のまま
    "decline_confirm": "見送ると相手に伝わります。元に戻せません",
    "decline_note": "見送りに添える補足（任意・400 字まで）。申請した人に一度だけ届けて、消します。承認までのやり取りは消えます。",
    "decline_go": "見送る",
    "decline_cancel": "やめる",
}


def _d101():
    f = DISPLAY_D101
    if f is None:
        return False
    try:
        return bool(f())
    except Exception:  # noqa: BLE001 — 版が読めないときは前のまま
        return False


# 表示の規則 d102-v1（指示書102 §1-4）＝ d101-v1 ＋「この説明について」の中の一文。切り替えの形は d101-v1 と同じ
# （説明の流れの入口が、いまの版の設定に `[pipeline] display = "d102-v1"` があるときだけ入れる）。描き方・印（D101_MARK）・
# 並べ直す道は d101-v1 のまま（受信箱と承認の後の表示は、保存した表示の印で見分ける）。足すのは一文だけ
DISPLAY_D102 = None
D102_VERSION = "d102-v1"
D102_TEXT = {"about_conditions": "日にち・場所・人数などの条件が合うかは、AI では確かめられていません。"}


def _d102():
    f = DISPLAY_D102
    if f is None:
        return False
    try:
        return bool(f())
    except Exception:  # noqa: BLE001 — 版が読めないときは前のまま
        return False


def is_d101(symbolic_html):
    """保存した記号のままの HTML が d101-v1 の形か（印で見分ける。いまの切り替えには依らない）。"""
    return bool(symbolic_html) and D101_MARK in symbolic_html


def screen3_texts(names):
    """画面3 の説明のほかの文（指示書101 §3）。申請した人の名前（names["viewer"]）を入れた、ただの文（HTML ではない。画面がエスケープする）。"""
    v = f"{names['viewer']} さん"
    return {k: t.format(v=v) for k, t in D101_SCREEN3.items()}


# 決まった表層の形（指示書86 §2-5）：「〜ではなく」「〜でなく」で終わる句。意味の判断はせず、形だけで見る
# （今ある機械の検出は節の述語の否定だけを見るので、この形を外せなかった。報告85）
NEG_SURFACE = re.compile(r"(?:ではなく|でなく)[、，,。．\s]*$")


def negated_phrase(text):
    """求めの句が否定の句か（指示書85 §2-7・指示書86 §2-5）。「〜ではなく」「〜でなく」で終わる句（形だけ）と、
    今ある機械の否定の検出（説明の流れの入口が入れる）。新しい判断は足さない。検出が無い・使えないときは形だけで見る。"""
    t = str(text or "")
    if NEG_SURFACE.search(t):
        return True
    f = NEGATION_CHECK
    if f is None:
        return False
    if t not in _NEG_CACHE:
        try:
            _NEG_CACHE[t] = bool(f(t))
        except Exception:  # noqa: BLE001
            _NEG_CACHE[t] = False
    return _NEG_CACHE[t]


def _belongs(need_ref, purpose_ref):
    """必要の参照が、その目的のものか（補充しない。仕様 §12-4 の 14）。need の参照は <側>.need.<目的>.<要素>。"""
    side, kind, rest = _side_parts(need_ref)
    return kind == "need" and side == purpose_ref.split(".")[0] and rest.split(".")[0] == _purpose_key(purpose_ref)


def _forbidden(text):
    low = text.lower()
    return [w for w in FORBIDDEN_WORDS if w in text or (w.isascii() and w in low)] + (["連絡先・URL"] if CONTACT.search(text) else [])


def is_pipeline(card):
    """説明の生成の流れ（指示書81）で作ったカードか。"""
    return ((card or {}).get("generation") or {}).get("prompt1_sha") in PIPELINE_PROMPT1_SHAS


def _check_meaning(meaning, kept, purpose, pipeline=False):
    """① の確かめ（仕様 §6 の 4・5・6・7・8・§12-4 の 11）。戻り値: 理由の一覧（空なら通る）。
    pipeline=True（指示書81 のカード）: 形の決まり（{O} が必ずある・閉じた語彙）は当てない。安全の確かめは当てる。"""
    why = []
    text, cites = meaning["text"], meaning["cites"]
    if not cites or any(c not in kept for c in cites):
        why.append("① の根拠の印が、確かめ済みの組を指していない")
    if "あなた" in text:
        why.append("① に「あなた」がある（呼び方は {N}・{O} だけ）")
    if "{O}" not in text and not pipeline:
        why.append("① に {O} が無い")
    bad = _forbidden(text)
    if bad:
        why.append(f"① に禁止の語がある（{'・'.join(bad)}）")
    sentences = [s for s in re.split(r"(?<=。)", text) if s.strip()]
    if not sentences or (not pipeline and any(not s.endswith(MEANING_END) for s in sentences)):
        why.append("① の文の終わりが閉じた語彙に無い")
    elif pipeline and any(not s.strip().endswith(PIPELINE_MEANING_END) for s in sentences):
        why.append("① の文の終わりが「可能性があります。」でない")
    quotes = "".join(e["need_quote"] + e["offer_quote"] for i, e in enumerate(purpose["elements"]) if i in cites)
    digits = set(re.findall(r"[0-9０-９]+", text.replace("{N}", "").replace("{O}", "")))
    if any(d not in quotes and d not in purpose["title"] for d in digits):
        why.append("① に、組の句・見出しに無い数値がある")
    return why


def check(card, names=()):
    """確かめに落ちた部分を除いたカード（コピー）と、落ちた理由の一覧を返す。

    - 組（要素の対）: 引用の実在・句の長さ・ラベル・R1／R2 の述語・向き・その目的のものか（補充しない）・連絡先
    - ①: 根拠の印・閉じた語彙・禁止の語・呼び方・名前を含まない。外れたら、その目的の説明（①と組）を出さない
    - 補完の目的で R4 だけの組なら、その目的を explained にしない（出さない）
    - not_covered の目的に ① があれば、① を出さない
    """
    src = {c["ref"]: c["text"] for c in card.get("citations", [])}
    pipe = is_pipeline(card)                     # 指示書81 のカード: 形の決まりを当てない（安全の確かめは当てる）
    problems = []
    out = json.loads(json.dumps(card))
    for key, n_side, o_side in (("purposes", "viewer", "target"), ("reverse_purposes", "target", "viewer")):
        kept_purposes = []
        for p in out[key]:
            tag = f"{key}:{p['ref']}"
            if not p["ref"].startswith(f"{n_side}.purpose."):
                problems.append(f"{tag}: 向きが違う目的")
                continue
            kept, elements = {}, []
            for i, e in enumerate(p["elements"]):
                why = []
                # 流れのカードは、目的の文そのもの・（目的の欄が無い人の）縛られているもの（指示書81 追補1 §3-3）も要素
                own_bound = pipe and e["need_ref"] == f"{p['ref'].split('.')[0]}.state.縛られているもの"
                if not (_belongs(e["need_ref"], p["ref"]) or (pipe and e["need_ref"] == p["ref"]) or own_bound):
                    why.append("ほかの目的の要素（補充しない）")
                o_side_ref, o_kind, _ = _side_parts(e["offer_ref"])
                if o_side_ref != o_side or o_kind not in ("offer", "state", "interest"):
                    why.append("相手の文の参照が違う")
                for q, ref in ((e["need_quote"], e["need_ref"]), (e["offer_quote"], e["offer_ref"])):
                    if len(q) > QUOTE_MAX and not pipe:
                        why.append(f"句が {QUOTE_MAX} 字を超える")
                    if ref not in src or q not in src[ref]:
                        why.append("引用が原文に無い")
                    if CONTACT.search(q):
                        why.append("句に連絡先・URL がある")
                if relation_group(p["kind"], e) is None:     # 関係の名前が決まらない対（指示書85 §2-3 の 4）
                    why.append("関係の名前が決まらない（種類が欄から決まらない）")
                if e["relation"] not in RELATIONS:
                    why.append("ラベルが R1〜R4 に無い")
                elif e["relation"] == "R1" and not pipe and not R1_PRED.search(e["offer_quote"]):
                    why.append("R1 なのに経験の表現が無い")
                elif e["relation"] == "R2" and not pipe and not R2_PRED.search(e["offer_quote"]):
                    why.append("R2 なのに申告の表現が無い")
                if why:
                    problems.append(f"{tag}: 組 {i} を出さない（{'・'.join(dict.fromkeys(why))}）")
                    continue
                kept[i] = len(elements)
                elements.append(e)
            unknown = [u for u in p["unknown"] if _belongs(u["need_ref"], p["ref"]) and (pipe or len(u["need_quote"]) <= QUOTE_MAX)
                       and u["need_ref"] in src and u["need_quote"] in src[u["need_ref"]]]
            if len(unknown) != len(p["unknown"]):
                problems.append(f"{tag}: 分からないことの一部を出さない（引用・目的・句の長さ）")
            neg = [u for u in unknown if negated_phrase(u["need_quote"])]
            if neg:                                     # 否定の句は「文からは分からないこと」に並べない（指示書85 §2-7）
                problems.append(f"{tag}: 否定の句を分からないことに出さない（{len(neg)}）")
                unknown = [u for u in unknown if u not in neg]
            missing = [m for m in p["missing_must"] if _belongs(m, p["ref"])]
            if len(missing) != len(p["missing_must"]):
                problems.append(f"{tag}: 欠けている要素の一部を出さない（ほかの目的の要素）")
            if p["status"] == "open" and not missing:
                p["status"] = "explained"                 # 欠けが無い open は explained と同じ（印を合わせるだけ）
            if p["status"] in SHOWN_STATUSES:             # open も explained と同じに確かめる（指示書73 §2-3）
                why = []
                if p["kind"] == "補完" and elements and all(e["relation"] == "R4" for e in elements):
                    why.append("補完の目的で R4 だけ")
                if not elements:
                    why.append("確かめを通った組が無い")
                if p["meaning"] is None:
                    why.append("① が無い")
                else:
                    why += _check_meaning(p["meaning"], kept, p, pipeline=pipe)
                    why += [f"① に名前がある（{n}）" for n in names if n and n in p["meaning"]["text"]]
                if why:
                    problems.append(f"{tag}: この目的の説明を出さない（{'・'.join(why)}）")
                    continue
                p["meaning"] = {"text": p["meaning"]["text"], "cites": [kept[c] for c in p["meaning"]["cites"]]}
            elif p["meaning"] is not None:
                problems.append(f"{tag}: {p['status']} の目的の ① を出さない")
                p["meaning"] = None
            p["elements"], p["unknown"], p["missing_must"] = elements, unknown, missing
            kept_purposes.append(p)
        out[key] = kept_purposes
    return out, problems


def showable(card):
    """表示するか（仕様 §4-1・§12-2・§15-8）: pending は出さない。どちらの向きにも explained か open が無ければ出さない。
    deleted は印だけ出す。"""
    if card["status"] in HIDDEN_STATUSES:
        return False
    if card["status"] == "deleted":
        return True
    return any(p["status"] in SHOWN_STATUSES for p in card["purposes"] + card["reverse_purposes"])


# ── 描き方 ─────────────────────────────────────────────────────────────────────────
def _e(s):
    return html.escape(str(s), quote=True)


def _sym(text, n, o):
    """生成した文の記号 {N}・{O} を、向きに合わせて ⟦V⟧・⟦T⟧ にする（エスケープの後）。"""
    return _e(text).replace("{N}", n).replace("{O}", o)


def _quote(q, ref, src):
    """引用の句と、原文を 1 回の操作で開く印（仕様 §7-1「根拠の印から、原文をいつでも開ける」）。"""
    return (f'<span class="ex-q">「{_e(q)}」</span><details class="ex-src"><summary>原文</summary>'
            f'<span class="ex-src-text">{_e(src.get(ref, ""))}</span></details>')


def _elem_key(ref):
    return ref.rsplit(".", 1)[-1]


_REF_KIND = {"need": "必要としている相手", "offer": "力になれること", "state": "現状", "interest": "関心", "purpose": "目的"}


def _ref_label(ref):
    """参照の名前を、読める形にする（例: target.offer.2 → ⟦T⟧の力になれること（2））。"""
    side, kind, rest = _side_parts(ref)
    return f"{V if side == 'viewer' else T}の{_REF_KIND.get(kind, kind)}（{_e(rest.split('.')[-1])}）"


def _is_open(p):
    """open と同じに扱う目的か（v0.7 §15-1）: 確かめ済みの組があり、欠かせない要素に覆われていないものがある。
    生成の open（指示書73 順3）と、「explained で missing_must がある」目的（取り込み分のカード）の両方。
    check() の後のカードに使う（explained・open の目的は、組と ① が確かめを通っている）。"""
    return p["status"] in SHOWN_STATUSES and bool(p["elements"]) and bool(p["missing_must"])


def _purpose_state(p, d100=False):
    """目的ごとの状態（v0.7 §15-1）。出さない目的は None。
    all＝explained で、分からないこと（unknown・missing_must）が無い／part＝explained で分からないことがある（open を含む）／
    unknown＝explained でなく（not_covered）、分からないことがある。
    d100（表示の規則 d100-v1 の e）：欠かせない要素が無く、組も無い目的でも、分からないことがあれば unknown にする（隠さない）。"""
    if p["status"] == "pending":
        return None
    has_must = any(e["must"] for e in p["elements"]) or bool(p["missing_must"])
    facts = bool(p["unknown"] or p["missing_must"])
    if not p["elements"] and not has_must:
        if d100 and facts and p["status"] not in SHOWN_STATUSES:
            return "unknown"                            # e（指示書100）：分からないことを隠さず出す
        return None                                     # 欠かせない要素が無く、組も無い目的は出さない（仕様 §4-2）
    if p["status"] in SHOWN_STATUSES:
        return "part" if facts else "all"
    return "unknown" if facts else None


def _fact_items(p, o, src, esc=None):
    """「文からは分からないこと」の行（v0.7 §15-3。事実だけ）。欠かせない要素（missing_must）を先に、頭に印を付ける。
    句は、分からないことの句があればそれ、無ければ必要の文（引用の原文）。同じ要素は 1 回だけ。
    esc：文のエスケープ（d101-v1 は ⟦ ⟧ も文字の参照にする）。無ければ前のまま。"""
    esc = esc or _e
    unk = {u["need_ref"]: u["need_quote"] for u in p["unknown"]}
    items = []
    for m in p["missing_must"]:
        q = unk.get(m) or src.get(m) or _elem_key(m)
        items.append(MUST_PREFIX + FACT_TEXT.format(quote=esc(q), who=o))
    for u in p["unknown"]:
        if u["need_ref"] not in p["missing_must"]:
            items.append(FACT_TEXT.format(quote=esc(u["need_quote"]), who=o))
    return items


def _ask_quote(p, src):
    """問いの句（v0.7 §15-4 の 3・4）。対象は missing_must のうち、必要の並び順（引用の並び）で最初の 1 つで、
    必要像の要素に実在するもの。句は、同じ要素の unknown の句（check() で原文の連続した部分・40 字以内と確かめ済み）、
    無ければ必要の文の全文が 40 字以内のときだけ全文。どちらも無ければ None（問いを出さない）。"""
    order = {ref: i for i, ref in enumerate(src)}
    must = sorted((m for m in p["missing_must"] if m in src), key=order.get)
    if not must:
        return None
    m = must[0]
    q = next((u["need_quote"] for u in p["unknown"] if u["need_ref"] == m), None)
    if q is None and len(src[m]) <= QUOTE_MAX:
        q = src[m]
    return q


def _ask_target(purposes, src):
    """カード 1 枚に 1 つまで（v0.7 §15-4 の 1・2・5）: 本体の向きで、プロフィールの順で最初の open の目的だけに問いを出す。
    戻り値: (目的の参照, 句)。その目的に句が無ければ、問いは出さない（次の目的に回さない）。"""
    first = next((p for p in sorted(purposes, key=lambda x: x["order"]) if _is_open(p)), None)
    if first is None:
        return None, None
    q = _ask_quote(first, src)
    return (first["ref"], q) if q else (None, None)


def _rank(p):
    """目的の並びの段（v0.8 §16-2）: 0＝explained（欠かせない要素がすべて覆われた）／1＝open（いまは explained で
    missing_must がある目的を含む）／2＝それ以外（not_covered など）。check() の後のカードに使う。"""
    if p["status"] in SHOWN_STATUSES:
        return 1 if _is_open(p) else 0
    return 2


def _ordered(purposes):
    """目的の並び（v0.8 §16-2）: 状態の順（explained → open → not_covered）。同じ状態の中はプロフィールの順。
    目的の番号（目的1・目的2）は変えない。人の順位ではなく、一人のカードの中の目的の並び。"""
    return sorted(purposes, key=lambda x: (_rank(x), x["order"]))


def _purpose_head(p, n, has_purposes):
    """目的の見出し。目的の欄が無い人（v4）は、見る人でも相手でも「〇〇が求めている相手『…』」（指示書85 §2-4。目的1 と呼ばない）。"""
    if not has_purposes:
        return f'{NEED_HEAD.format(n=n)}『{_e(p["title"])}』'
    return f'{n}の目的{p["number"]}「{_e(p["title"])}」'


def _evidence_html(e, o, src, purpose_kind):
    """根拠の行（指示書85 §2-1・§2-2）：「〔欄の名前〕に、こう書いています」＋原文。種類の印はこの行にだけ付ける。"""
    field = FIELD_NAMES.get(_field_key(e["offer_ref"]), _ref_label(e["offer_ref"]))
    mark = kind_mark(purpose_kind, e)
    return (f'<div class="ex-ev">{EVIDENCE_TEXT.format(who=o, field=_e(field))}{_quote(e["offer_quote"], e["offer_ref"], src)}'
            + (f'<span class="ex-mark">〔{_e(mark)}〕</span>' if mark else "") + "</div>")


def _state_text(state, has_purposes, d100):
    """状態の 1 行。d100（表示の規則 d100-v1）の f・g だけ言い方を替える。無ければ前のまま。"""
    if d100 and state == "all":
        return D100_TEXT["all"]                                     # g（指示書100）
    if d100 and state == "unknown" and not has_purposes:
        return D100_TEXT["unknown_need"]                            # f（指示書100）
    return STATE_TEXT[state]


def _purpose_html(p, n, o, src, reverse, has_purposes=True, ask=None, paragraph_part=False, d100=False):
    state = _purpose_state(p, d100)
    if state is None:
        return ""
    if paragraph_part and not has_purposes and state == "all":     # C5（指示書89）
        state = "part"
    head = f'<h4 class="ex-ph">■ {_purpose_head(p, n, has_purposes)}について</h4>'
    body, basis = [], []
    if p["status"] in SHOWN_STATUSES:
        marks = f'<sup class="ex-cite">{",".join(str(c + 1) for c in p["meaning"]["cites"])}</sup>'
        body.append(f'<p class="ex-meaning">{_sym(p["meaning"]["text"], n, o)}{marks}</p>')
        rows = []
        for i, e in sorted(enumerate(p["elements"]), key=lambda x: (not x[1]["must"], x[0])):   # 欠かせない要素を先に
            group = relation_group(p["kind"], e)                  # check() を通った対は必ず決まっている
            kind = "欠かせない要素" if e["must"] else "あれば嬉しい要素"
            rows.append(
                f'<li class="ex-el" data-rel="{group}"><div class="ex-k">{"●" if e["must"] else "○"} '
                f'{kind}（{_e(_elem_key(e["need_ref"]))}）<sup class="ex-cite">{i + 1}</sup></div>'
                f'<div class="ex-pair">{n}：{_quote(e["need_quote"], e["need_ref"], src)}</div>'
                + _evidence_html(e, o, src, p["kind"])
                + f'<div class="ex-rel">［{_e(RELATION_NAMES[group])}］</div></li>')
        basis.append(f'<div class="ex-sub">── {BASIS_HEAD} ──</div><ul class="ex-els">' + "".join(rows) + "</ul>")
    body.append(f'<p class="ex-state">{_state_text(state, has_purposes, d100)}</p>')
    items = _fact_items(p, o, src)
    if items:
        basis.append(f'<div class="ex-sub">── {FACT_HEAD} ──</div><ul class="ex-unk">'
                     + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
    if ask and not reverse:                             # 問いは本体の向きだけ（⑥ には出さない）。事実の節の後ろに別の節で
        basis.append(f'<div class="ex-sub">── {ASK_HEAD} ──</div><ul class="ex-ask">'
                     f"<li>{ASK_TEXT.format(quote=_e(ask))}</li></ul>")
    # 根拠・分からないこと・問いは畳む（1 回の操作で開く。JS が無くても開ける）。画面3 も閉じて出す（v0.8 §16-3）
    body.append(f'<details class="ex-basis"><summary>{BASIS_SUMMARY}</summary>{"".join(basis)}</details>')
    cls = "ex-purpose ex-rev" if reverse else "ex-purpose"
    return (f'<div class="{cls}" data-ref="{_e(p["ref"])}" data-status="{_e(p["status"])}" data-state="{state}" '
            f'data-number="{int(p["number"])}">{head}{"".join(body)}</div>')


def _summary_html(purposes, has_purposes=True):
    """要旨（v0.7 §15-2）: 見る人の目的のうち、つながる意味がある目的（all・part）だけを書く 1 行。
    「分からない」の目的・出さない目的・逆の向きは入れない。書く目的が無ければ要旨を出さない。
    目的の欄が無い人（v4）は「〇〇が求めている相手に、…」（指示書85 §2-4）。"""
    meaning = [p for p in _ordered(purposes) if _purpose_state(p) in ("all", "part")]
    if not meaning:
        return ""
    if not has_purposes:
        return f'<p class="ex-summary">{SUMMARY_MEANING.format(list=NEED_HEAD.format(n=V))}</p>'
    names = "・".join("目的" + str(p["number"]) for p in meaning)
    return f'<p class="ex-summary">{V}の{SUMMARY_MEANING.format(list=names)}</p>'


def viewer_has_purposes(card):
    """見る人に目的の欄があるか（目的の欄が無い人＝v4 なら False。指示書85 §2-4）。流れのカードは as-of で見る
    （目的の欄が無い人の as-of は necessity が None）。それ以外（取り込み分）は、目的の欄があるとみなす（前のまま）。"""
    if not is_pipeline(card):
        return True
    return ((card.get("as_of") or {}).get("viewer") or {}).get("necessity") is not None


# ── 表示の規則 d101-v1 の描き方（指示書101 §2）。画面1・画面3・承認の後の表示で同じ部品 ──────────────────────────────
# 呼び方は記号のまま（⟦V⟧＝申請した人・⟦T⟧＝受けた人）。色の印も記号（⟦cV⟧・⟦cT⟧）にして、読む人に合わせて置き換える。
# 利用者の文は ⟦ ⟧ も文字の参照にする（文の中の記号が呼び方の置き換えに当たらない）
def _t(s):
    return _e(s).replace("⟦", "&#x27E6;").replace("⟧", "&#x27E7;")


_SENT_END = "。！？!?"
_SENT_CLOSE = "」』）)】"


def sentence_of(text, quote):
    """引用の句を含む元の一文（省かない）と、原文がそれより長いか。句が見つからなければ最初の一文。
    一文の区切りは「。！？!?」と改行（区切りの後の閉じかっこは一文に入れる）。"""
    text = str(text or "")
    i = text.find(quote) if quote else -1
    if i < 0:
        i, quote = 0, ""
    s = i
    while s > 0 and text[s - 1] not in _SENT_END and text[s - 1] != "\n":
        s -= 1
    e = i + len(quote)
    if not (quote and quote[-1] in _SENT_END):
        while e < len(text) and text[e] not in _SENT_END and text[e] != "\n":
            e += 1
        if e < len(text) and text[e] in _SENT_END:
            e += 1
    while e < len(text) and text[e] in _SENT_CLOSE:
        e += 1
    one = text[s:e].strip()
    return one, one != text.strip()


def _d101_text(text, quote):
    """枠の文：引用の句を含む元の一文。原文がそれより長いときは「全文を見る」（押すと開く）。"""
    one, longer = sentence_of(text, quote)
    out = f'<p class="ex-fr-s">{_t(one)}</p>'
    if longer:
        out += (f'<details class="ex-full"><summary>{D101_TEXT["full"]}</summary>'
                f'<p class="ex-full-s">{_t(str(text).strip())}</p></details>')
    return out


def _d101_need_field(need_ref, purpose_ref):
    """求めの欄の名前。求めの元が目的の文なら「目的」、必要の欄なら「必要としている相手」、ほか（縛られているもの）は欄の名前。"""
    if need_ref == purpose_ref:
        return D101_PURPOSE_FIELD
    _side, kind, _rest = _side_parts(need_ref)
    if kind == "need":
        return D101_NEED_FIELD
    return FIELD_NAMES.get(_field_key(need_ref), _REF_KIND.get(kind, kind))


def _d101_offer_field(offer_ref):
    _side, kind, _rest = _side_parts(offer_ref)
    return FIELD_NAMES.get(_field_key(offer_ref), _REF_KIND.get(kind, kind))


def _d101_label(who, field):
    return f'<p class="ex-fr-h">{D101_TEXT["label"].format(who=who, field=field)}</p>'


def _d101_goal(p, has_purposes):
    """小さく「目的：〔目的の見出し〕」（番号は出さない）。目的の欄が無い人（v4）は出さない。"""
    return f'<p class="ex-goal">{D101_TEXT["goal"].format(title=_t(p["title"]))}</p>' if has_purposes else ""


def _d101_frame(p, i, e, n, o, cn, co, src):
    """つながりの組 1 つの枠（上＝求めの人の文・間＝AI の読み・下＝根拠の欄の文）。"""
    group = relation_group(p["kind"], e)                  # check() を通った対は必ず決まっている
    top = (f'<div class="ex-fr-top {cn}">' + _d101_label(n, _d101_need_field(e["need_ref"], p["ref"]))
           + _d101_text(src.get(e["need_ref"], e["need_quote"]), e["need_quote"]) + "</div>")
    mid = f'<p class="ex-fr-mid">{D101_TEXT["mid"][group]}</p>'
    bot = (f'<div class="ex-fr-bot {co}">' + _d101_label(o, _d101_offer_field(e["offer_ref"]))
           + _d101_text(src.get(e["offer_ref"], e["offer_quote"]), e["offer_quote"]) + "</div>")
    return (f'<div class="ex-frame" data-i="{i}" data-rel="{group}" data-need-ref="{_e(e["need_ref"])}" '
            f'data-offer-ref="{_e(e["offer_ref"])}">{top}{mid}{bot}</div>')


def _d101_needs(p, src):
    """目的の「必要としている相手」の欄（引用の原文にあるもの）。欠かせない要素が先、同じならプロフィールの順。"""
    must = set(p["missing_must"]) | {e["need_ref"] for e in p["elements"] if e["must"]}
    refs = [r for r in src if _belongs(r, p["ref"])]
    return sorted(refs, key=lambda r: r not in must)    # 安定な並べ替え（同じ段の中は引用の並び＝プロフィールの順）


def _d101_fold(summary, refs, src):
    if not refs:
        return ""
    return (f'<details class="ex-more"><summary>{summary}</summary>'
            + "".join(f'<p class="ex-more-s">{_t(src[r])}</p>' for r in refs) + "</details>")


def _d101_purpose(p, n, o, cn, co, src, has_purposes, frame_none):
    """目的 1 つ（§2-3・§2-4）。frame_none：つながりが見つからない目的を枠で出すか（その側につながりが一つも無いときの最初の目的）。"""
    state = "link" if p["status"] in SHOWN_STATUSES else "none"
    head = (f'<div class="ex-purpose ex-dp" data-ref="{_e(p["ref"])}" data-status="{_e(p["status"])}" data-state="{state}" '
            f'data-number="{int(p["number"])}">' + _d101_goal(p, has_purposes))
    if state == "link":
        frames = [_d101_frame(p, i, e, n, o, cn, co, src)
                  for i, e in sorted(enumerate(p["elements"]), key=lambda x: (not x[1]["must"], x[0]))]
        return head + "".join(frames) + "</div>"
    needs = _d101_needs(p, src)
    if frame_none and needs:
        first = needs[0]
        quote = next((u["need_quote"] for u in p["unknown"] if u["need_ref"] == first), "")
        top = (f'<div class="ex-fr-top {cn}">' + _d101_label(n, D101_NEED_FIELD) + _d101_text(src[first], quote)
               + _d101_fold(D101_TEXT["more_frame"], needs[1:], src) + "</div>")
        bot = f'<div class="ex-fr-none"><p class="ex-fr-s">{D101_TEXT["none_frame"].format(o=o)}</p></div>'
        return head + f'<div class="ex-frame ex-frame-none">{top}{bot}</div></div>'
    return head + f'<p class="ex-nf">{D101_TEXT["none_line"]}</p>' + _d101_fold(D101_TEXT["more_line"], needs, src) + "</div>"


def _d101_visible(purposes):
    """出す目的（状態の順。同じならプロフィールの順）。d100-v1 の e を含む：組も欠かせない要素も無い目的でも、分からないことが
    あれば出す。pending・何も無い目的は出さない（今のまま）。"""
    return [p for p in _ordered(purposes) if _purpose_state(p, True) is not None]


def _d101_side(purposes, n, o, cn, co, src, has_purposes, key):
    """側 1 つ（見出し「〇〇の求めと、〇〇」・目的・見つからなかった目的があれば終わりに一度だけの文）。目的が無ければ空。"""
    shown = _d101_visible(purposes)
    if not shown:
        return "", False
    linked = any(p["status"] in SHOWN_STATUSES for p in shown)
    parts, first_none = [], not linked
    for p in shown:
        none = p["status"] not in SHOWN_STATUSES
        parts.append(_d101_purpose(p, n, o, cn, co, src, has_purposes, frame_none=none and first_none))
        first_none = first_none and not none
    has_none = any(p["status"] not in SHOWN_STATUSES for p in shown)
    note = f'<p class="ex-nf-note">{D101_TEXT["not_mismatch"]}{_BELOW_SLOT}</p>' if has_none else ""
    return (f'<div class="ex-dside" data-side="{key}"><h3 class="ex-dside-h">{D101_TEXT["side"].format(n=n, o=o)}</h3>'
            + "".join(parts) + note + "</div>"), has_none


def _d101_about(checked, src, vhp, thp):
    """「この説明について」（最初は閉じている。§2-6）。"""
    groups = ((checked["purposes"], V, T, vhp), (checked["reverse_purposes"], T, V, thp))

    def tag(p, n, hp):
        return f"{n}の求め" + (f"・{D101_TEXT['goal'].format(title=_t(p['title']))}" if hp else "")
    meaning, facts = [], []
    for purposes, n, o, hp in groups:
        for p in _d101_visible(purposes):
            if p["status"] in SHOWN_STATUSES and p["meaning"]:
                text = _t(p["meaning"]["text"]).replace("{N}", n).replace("{O}", o)
                lines = [s for s in re.split(r"(?<=。)", text) if s.strip()]
                meaning.append(f'<div class="ex-ab-p"><p class="ex-ab-tag">{tag(p, n, hp)}</p>'
                               + "".join(f'<p class="ex-ab-s">{s}</p>' for s in lines) + "</div>")
            items = _fact_items(p, o, src, esc=_t)
            if items:
                facts.append(f'<div class="ex-ab-p"><p class="ex-ab-tag">{tag(p, n, hp)}</p><ul class="ex-unk">'
                             + "".join(f"<li>{x}</li>" for x in items) + "</ul></div>")
    ask_ref, ask_quote = _ask_target(checked["purposes"], src)
    parts = [f'<p class="ex-ab-lead">{D101_TEXT["about_lead"]}</p>']
    if meaning:
        parts.append(f'<div class="ex-ab"><p class="ex-ab-h">{D101_TEXT["about_meaning"]}</p>{"".join(meaning)}</div>')
    if facts:
        parts.append(f'<div class="ex-ab"><p class="ex-ab-h">{D101_TEXT["about_unknown"]}</p>{"".join(facts)}</div>')
    if ask_quote:
        parts.append(f'<div class="ex-ab"><p class="ex-ab-h">{D101_TEXT["about_ask"]}</p><ul class="ex-ask">'
                     f'<li>{ASK_TEXT.format(quote=_t(ask_quote))}</li></ul></div>')
    if _d102():                                                    # d102-v1（指示書102 §1-4）：条件は AI では確かめていない
        parts.append(f'<p class="ex-ab-last">{D102_TEXT["about_conditions"]}</p>')
    parts.append(f'<p class="ex-ab-last">{D101_TEXT["about_last"]}</p>')
    return f'{D101_ABOUT}<summary>{D101_TEXT["about"]}</summary><div class="ex-ab-b">{"".join(parts)}</div></details>'


def d101_sides(checked):
    """二人の側（§2-2 の並び）。確かめの後のカードから描く部品（showable に依らない。部品だけのテストにも使う）。
    返り値: (側の HTML の並び, 先の側の鍵 main か rev)。申請した人の求めの側（main）が先。つながりが片方の側にだけあれば、その側が先。"""
    src = {c["ref"]: c["text"] for c in checked["citations"]}
    vhp, thp = viewer_has_purposes(checked), checked.get("target_has_purposes", True)
    main, main_none = _d101_side(checked["purposes"], V, T, _CV, _CT, src, vhp, "main")
    rev, rev_none = _d101_side(checked["reverse_purposes"], T, V, _CT, _CV, src, thp, "rev")
    main_link = any(p["status"] in SHOWN_STATUSES for p in checked["purposes"])
    rev_link = any(p["status"] in SHOWN_STATUSES for p in checked["reverse_purposes"])
    first = "rev" if rev_link and not main_link else "main"
    sides = [(rev, rev_none), (main, main_none)] if first == "rev" else [(main, main_none), (rev, rev_none)]
    out, below = [], False
    for h, none in sides:
        if not h:
            continue
        out.append(h.replace(_BELOW_SLOT, "" if below or not none else D101_BELOW))
        below = below or none
    return out, first


def _render_d101(checked):
    """d101-v1 の記号のままの HTML（§2-2：注意の一文 → 二人の側 → 「この説明について」）。保存する HTML には印 D101_MARK。"""
    src = {c["ref"]: c["text"] for c in checked["citations"]}
    parts = [D101_MARK, f'<p class="ex-note">{D101_TEXT["note"]}{D101_READ}</p>']
    if checked["status"] == "stale" and checked.get("stale"):
        changed = "・".join(_ref_label(r) for r in checked["stale"]["changed_refs"]) or "—"
        parts.append(f'<p class="ex-stale">承認時の説明（{_e(checked["stale"]["approved_at"])}）。'
                     f'現在のプロフィールと違う欄: {changed}</p>')
    sides, _first = d101_sides(checked)
    parts += sides
    for s in checked.get("supplements") or []:
        parts.append(supplements_html([s], d101=True))
    parts.append(_d101_about(checked, src, viewer_has_purposes(checked), checked.get("target_has_purposes", True)))
    parts.append(SUPPLEMENT_BUTTON)
    return (f'<section class="ex-card ex-d101" data-schema="{SCHEMA_VERSION}" data-render="{RENDER_VERSION}" '
            f'data-display="{D102_VERSION if _d102() else D101_VERSION}" data-status="{_e(checked["status"])}">' + "".join(parts) + "</section>")


def render_symbolic(card, names=()):
    """確かめを通った部分だけの HTML（呼び方は記号 ⟦V⟧・⟦T⟧ のまま）。表示しないときは None。

    画面2 で保存するのはこの HTML（を見る人に合わせて置き換えたもの）。画面3 は、この HTML を置き換えるだけで描く。"""
    checked, _ = check(card, names=names)
    if not showable(checked):
        return None
    if checked["status"] == "deleted":
        return f'<section class="ex-card" data-status="deleted"><p class="ex-deleted">{DELETED_TEXT}</p></section>'
    if is_pipeline(checked) and (_d101() or _d102()):         # 表示の規則 d101-v1（指示書101）・d102-v1（指示書102）。無ければ前のまま
        return _render_d101(checked)
    src = {c["ref"]: c["text"] for c in checked["citations"]}
    # 本体の向き（見る人の目的の側）と逆の向き（⑥）を印で囲む。画面3 は、保存したこの HTML を印で切り分けて並べ直す
    # （v0.8 §16-4。文は保存したものをそのまま使う）。印は HTML の注記なので、画面には出ない
    vhp = viewer_has_purposes(checked)                           # 見る人が v4 なら「目的1」と呼ばない（指示書85 §2-4）
    parts = [MAIN_OPEN, _summary_html(checked["purposes"], vhp)]  # 先頭の 1 行（要旨。v0.5 §1）
    if checked["status"] == "stale" and checked.get("stale"):
        changed = "・".join(_ref_label(r) for r in checked["stale"]["changed_refs"]) or "—"
        parts.append(f'<p class="ex-stale">承認時の説明（{_e(checked["stale"]["approved_at"])}）。'
                     f'現在のプロフィールと違う欄: {changed}</p>')
    # 目的は状態の順（explained → open → not_covered。同じ状態の中はプロフィールの順。v0.8 §16-2）。
    # 問いはカード 1 枚に 1 つまで（v0.7 §15-4）
    ask_ref, ask_quote = _ask_target(checked["purposes"], src)
    c5 = is_pipeline(checked) and _paragraph_part()
    d100 = is_pipeline(checked) and _d100()                      # 表示の規則 d100-v1（指示書100）。無ければ前のまま
    for p in _ordered(checked["purposes"]):
        parts.append(_purpose_html(p, V, T, src, reverse=False, has_purposes=vhp, ask=ask_quote if p["ref"] == ask_ref else None,
                                   paragraph_part=c5, d100=d100))
    parts.append(MAIN_CLOSE)
    rev = [h for h in (_purpose_html(p, T, V, src, reverse=True, has_purposes=checked["target_has_purposes"], paragraph_part=c5,
                                     d100=d100)
                       for p in _ordered(checked["reverse_purposes"])) if h]
    if rev:
        head = f"{T}から見た{V}" if checked["target_has_purposes"] else f"{T}が求めている相手"
        parts.append(REV_OPEN.format(kind="p" if checked["target_has_purposes"] else "s")
                     + f'<div class="ex-sub ex-revh">── {head} ──</div>' + "".join(rev) + REV_CLOSE)
    for s in checked.get("supplements") or []:
        who = V if s["by"] == "viewer" else T
        parts.append(f'<p class="ex-supp">{who}の補足（{_e(s["at"])}）：「{_e(s["text"])}」</p>')
    parts.append(f'<p class="ex-foot">{FOOTER_TEXT}</p>' + SUPPLEMENT_BUTTON)
    return (f'<section class="ex-card" data-schema="{SCHEMA_VERSION}" data-render="{RENDER_VERSION}" '
            f'data-status="{_e(checked["status"])}">' + "".join(x for x in parts if x) + "</section>")


def personalize(symbolic_html, reader, names):
    """記号のままの HTML を、読む人に合わせて置き換える（これだけ。再生成しない）。

    reader="viewer": 見る人＝「あなた」、相手＝「〇〇さん」（画面1・2）
    reader="recipient": 両方ともユーザー名（画面3。一人称・二人称を使わない）
    names = {"viewer": 見る人の表示名, "target": 相手の表示名}

    保存した表示が d101-v1（印 D101_MARK がある）なら、読む人を「あなた」にする（指示書101 §2-1。_personalize_d101）。"""
    if symbolic_html is None:
        return None
    if is_d101(symbolic_html):
        return _personalize_d101(symbolic_html, reader, names)
    t = f"{_e(names['target'])} さん"
    v = "あなた" if reader == "viewer" else f"{_e(names['viewer'])} さん"
    if reader not in ("viewer", "recipient"):
        raise ValueError("reader は viewer か recipient")
    return symbolic_html.replace(V, v).replace(T, t)


def _personalize_d101(symbolic_html, reader, names):
    """d101-v1 の置き換え（指示書101 §2-1）。読む人は「あなた」、もう一人は「〇〇さん」。色の印も読む人で決める（あなた＝ex-you）。
    reader="viewer"：⟦V⟧（申請した人）が読む（画面1・2・申請した人の承認の後）。
    reader="target"（と "recipient"）：⟦T⟧（受けた人）が読む（画面3・受けた人の承認の後）。
    置き換えは 1 回だけ通す（名前の中の記号・HTML の文字は、エスケープして入れ、もう一度置き換えない）。画面3 だけの印は消す。"""
    if reader not in ("viewer", "target", "recipient"):
        raise ValueError("reader は viewer か target")
    you = "V" if reader == "viewer" else "T"
    name = {"V": f"{_t(names['viewer'])} さん", "T": f"{_t(names['target'])} さん"}

    def sub(m):
        if m.group(1):
            return D101_YOU if m.group(2) == you else D101_THEM
        return "あなた" if m.group(2) == you else name[m.group(2)]
    return _D101_SYM.sub(sub, symbolic_html).replace(D101_READ, "").replace(D101_BELOW, "")


_DIV_RE = re.compile(r"<div\b|</div>")
_STATUS_RE = re.compile(r'^<div [^>]*data-status="([^"]*)"')
_REV_NUM_RE = re.compile(r'<h4 class="ex-ph">■ ⟦T⟧の目的([0-9]+)「')


def _top_nodes(inner):
    """section の中身を、いちばん外側の要素（div・p・button・注記）の切れ端に分ける。分けられなければ ValueError。
    利用者の文はすべてエスケープしてあるので、切れ端の中に生の「<」は無い（タグの数え方が崩れない）。"""
    nodes, i = [], 0
    while i < len(inner):
        if inner.startswith("<!--", i):
            j = inner.index("-->", i) + 3
        elif inner.startswith("<div", i):
            depth, j = 0, None
            for m in _DIV_RE.finditer(inner, i):
                depth += 1 if m.group(0) == "<div" else -1
                if depth == 0:
                    j = m.end()
                    break
            if j is None:
                raise ValueError("div が閉じていない")
        else:
            m = re.match(r"<(p|button)\b", inner[i:])
            if not m:
                raise ValueError("知らない要素")
            j = inner.index(f"</{m.group(1)}>", i) + len(m.group(1)) + 3
        nodes.append(inner[i:j])
        i = j
    return nodes


def _node_rank(node):
    """保存した目的の枠の並びの段（v0.8 §16-2。どの版の形でも読める印だけを見る）:
    data-status が explained で、欠かせない要素の欠け（「欠かせない要素：「」の行。v0.5 以降）が無い → 0／
    explained で欠けがある（open と同じ）→ 1／それ以外 → 2。v0.4 の形は explained の目的に欠けの行を出さないので、0 になる。"""
    m = _STATUS_RE.match(node)
    if not m or m.group(1) not in SHOWN_STATUSES:
        return 2
    return 1 if (m.group(1) == "open" or MUST_PREFIX + "「" in node) else 0


def incoming_layout(symbolic_html):
    """画面3（申請を受けた人の詳細の画面）: 受けた人の目的の側（逆の向き）を先に。side_layout の first="rev"。"""
    return side_layout(symbolic_html, first="rev")


def side_layout(symbolic_html, first="rev"):
    """二つの側の並び（v0.8 §16-4・指示書74 追補1・報告74 の確認 7）。申請者が申請の時に読んだ表示（保存した記号のままの
    HTML）を、いちばん外側の要素ごとに切り分けて並べ直す。v0.4・v0.5・v0.7・v0.8 のどの形でも同じやり方。

    - first="rev": 受けた人の目的の側（逆の向き）を先に（画面3・受けた人が見る承認の後の表示）。
      first="main": 申請者の目的の側（本体）を先に（申請者が見る承認の後の表示）。それぞれの中で目的を状態の順に（同じ段の中は保存した順＝
      プロフィールの順）
    - 文は保存した HTML の切れ端をそのまま使う（作り直さない・モデルを呼ばない）。根拠は保存したまま（閉じた形）
    - 足すのは、決まった型の見出し（どちらの側か）と、受けた人の側の要旨（保存した目的の状態と見出しの番号から、要旨の型で組む。
      組めなければ出さない）だけ。⑥ の見出し（「── ⟦T⟧から見た⟦V⟧ ──」）は、側の見出しに置き換える
    - 知らない形で切り分けられなければ None（呼ぶ側が、保存した形のまま出す）
    - d101-v1 の表示（印 D101_MARK）は、側の順が保存した表示で決まっている（§2-2）ので、並べ直さずにそのまま返す"""
    if is_d101(symbolic_html):
        return symbolic_html
    if not symbolic_html or not symbolic_html.startswith("<section ") or not symbolic_html.endswith("</section>"):
        return None
    head_end = symbolic_html.index(">") + 1
    try:
        nodes = _top_nodes(symbolic_html[head_end:-len("</section>")])
    except ValueError:
        return None
    pre, main, rev, tail, kind = [], [], [], [], "p"
    for n in nodes:
        if n.startswith("<!--"):
            continue                                            # v0.8 の印（画面には出ない）
        if n.startswith('<p class="ex-summary"') or n.startswith('<p class="ex-stale"'):
            if main or rev or tail:
                return None
            pre.append(n)
        elif n.startswith('<div class="ex-purpose ex-rev"'):
            rev.append(n)
        elif n.startswith('<div class="ex-purpose"'):
            if rev:
                return None
            main.append(n)
        elif n.startswith('<div class="ex-sub ex-revh">'):
            kind = "s" if "が求めている相手 ──" in n else "p"
        elif n.startswith(('<p class="ex-supp"', '<p class="ex-foot"', "<button")):
            tail.append(n)
        else:
            return None                                         # 知らない要素（並べ直さない）
        if tail and not n.startswith(('<p class="ex-supp"', '<p class="ex-foot"', "<button")):
            return None                                         # 注記の後に目的が来る形は知らない
    if not main and not rev:
        return None
    main.sort(key=_node_rank)                                   # 安定な並べ替え（同じ段の中は保存した順）
    rev.sort(key=_node_rank)
    layout = "incoming" if first == "rev" else "applicant"
    opening = symbolic_html[:head_end].replace("<section ", f'<section data-layout="{layout}" ', 1)
    side_rev = side_main = ""
    if rev:
        side_rev = f'<div class="ex-side ex-side-rev"><div class="ex-side-h">{SIDE_HEAD_REV[kind].format(t=T, v=V)}</div>'
        nums = [m.group(1) for m in (_REV_NUM_RE.search(n) for n in rev if _node_rank(n) < 2) if m] if kind == "p" else []
        if nums:
            side_rev += f'<p class="ex-summary">{T}の{SUMMARY_MEANING.format(list="・".join(f"目的{n}" for n in nums))}</p>'
        side_rev += "".join(rev) + "</div>"
    if main or pre:
        # 申請した人が v4（目的の欄が無い）なら「〇〇（申請した人）が求めている相手から見た」（指示書85 §2-4）
        need_main = bool(main) and all(f"■ {V}が求めている相手『" in n for n in main)
        side_main = (f'<div class="ex-side ex-side-main"><div class="ex-side-h">'
                     f'{(SIDE_HEAD_MAIN_NEED if need_main else SIDE_HEAD_MAIN).format(t=T, v=V)}</div>'
                     + "".join(pre + main) + "</div>")
    sides = [side_rev, side_main] if first == "rev" else [side_main, side_rev]
    return "".join([opening] + sides + tail) + "</section>"


def incoming_html(symbolic_html, names):
    """画面3 に出す HTML（受けた人が実際に見る表示。承認のときは、これをその人の表示として残す）。
    incoming_layout で並べ直す。根拠は保存したまま閉じた形（v0.8 §16-3。指示書74 追補1 で前に保存した申請にも当てる）。
    並べ直せない形は、保存した形のまま（名前の置き換えだけ。根拠は開かない）。
    d101-v1 の表示（指示書101）：並べ直さない。注意の一文に続けて「〇〇さんも、申請の前に…」、見つからなかった目的の文に続けて
    「気になることは、下の欄で…」（説明の全体で一度だけ）を入れ、読む人（受けた人）を「あなた」にする。"""
    if is_d101(symbolic_html):
        h = symbolic_html.replace(D101_READ, D101_TEXT["read"].format(v=V), 1)
        h = h.replace(D101_BELOW, D101_TEXT["below"], 1)
        return personalize(h, "target", names)
    lay = incoming_layout(symbolic_html)
    return personalize(symbolic_html if lay is None else lay, "recipient", names)


def render(card, reader, names):
    """確かめ → 記号のままの HTML → 置き換え。"""
    return personalize(render_symbolic(card, names=tuple(names.values())), reader, names)


# ── 向きのレコード（指示書68 §1-2: 説明は向きごとに 1 つ。画面で組み立てる）──────────────────────────
# 向き＝誰の目的 × 誰の文。記号は N（必要を出した側）・O（文を出した側）。カードの viewer／target には、
# 組み立てるときに置き換える。A の目的 × B の文 の向きは、A の画面の本体と、B の画面の「A さんから見た B さん」の両方に使う。
DIRECTION_FIELDS = ("purposes", "citations", "as_of", "generation")


def _swap_ref(ref, mapping):
    side, rest = ref.split(".", 1)
    return f"{mapping[side]}.{rest}"


def _map_purposes(purposes, mapping):
    out = []
    for p in purposes:
        q = json.loads(json.dumps(p))
        q["ref"] = _swap_ref(q["ref"], mapping)
        for e in q["elements"]:
            e["need_ref"], e["offer_ref"] = _swap_ref(e["need_ref"], mapping), _swap_ref(e["offer_ref"], mapping)
        for u in q["unknown"]:
            u["need_ref"] = _swap_ref(u["need_ref"], mapping)
        q["missing_must"] = [_swap_ref(m, mapping) for m in q["missing_must"]]
        out.append(q)
    return out


def split_card(card):
    """カード（見る人 × 相手）を、向きのレコード 2 つ（見る人の目的 × 相手の文・相手の目的 × 見る人の文）に分ける。
    引用は、必要・目的の欄は N の側の向きに、文の欄（offer・state・interest）は O の側の向きに入れる。"""
    fwd = {"purposes": _map_purposes(card["purposes"], {"viewer": "N", "target": "O"}), "citations": [],
           "as_of": {"need": card["as_of"]["viewer"], "offer": card["as_of"]["target"]}, "generation": card["generation"]}
    rev = {"purposes": _map_purposes(card["reverse_purposes"], {"target": "N", "viewer": "O"}), "citations": [],
           "as_of": {"need": card["as_of"]["target"], "offer": card["as_of"]["viewer"]}, "generation": card["generation"]}
    for c in card["citations"]:
        side, kind, _ = _side_parts(c["ref"])
        need_side = kind in ("need", "purpose")
        to_fwd = (side == "viewer") == need_side
        d, m = (fwd, {"viewer": "N", "target": "O"}) if to_fwd else (rev, {"target": "N", "viewer": "O"})
        d["citations"].append({"ref": _swap_ref(c["ref"], m), "text": c["text"]})
    return fwd, rev


def assemble(fwd, rev, target_has_purposes=True):
    """向きのレコード 2 つ（fwd＝見る人の目的 × 相手の文・rev＝相手の目的 × 見る人の文。無ければ None）から、
    見る人 × 相手のカードを組み立てる。output_digest を付けて返す。どちらも無ければ None。"""
    if not fwd and not rev:
        return None
    fm, rm = {"N": "viewer", "O": "target"}, {"N": "target", "O": "viewer"}
    cites, seen = [], set()
    for d, m in ((fwd, fm), (rev, rm)):
        for c in (d or {}).get("citations") or []:
            ref = _swap_ref(c["ref"], m)
            if ref not in seen:
                seen.add(ref)
                cites.append({"ref": ref, "text": c["text"]})
    base = fwd or rev
    as_of = {"viewer": (fwd or {}).get("as_of", {}).get("need") or (rev or {}).get("as_of", {}).get("offer") or {},
             "target": (fwd or {}).get("as_of", {}).get("offer") or (rev or {}).get("as_of", {}).get("need") or {}}
    purposes = _map_purposes((fwd or {}).get("purposes") or [], fm)
    reverse = _map_purposes((rev or {}).get("purposes") or [], rm)
    status = "explained" if any(p["status"] in SHOWN_STATUSES for p in purposes + reverse) else "not_covered"
    card = {"schema_version": SCHEMA_VERSION, "relation_rule_version": RELATION_RULE_VERSION, "status": status,
            "show_reason": None, "as_of": as_of, "generation": base["generation"],
            "target_has_purposes": bool(target_has_purposes), "purposes": purposes, "reverse_purposes": reverse,
            "citations": cites}
    card["output_digest"] = output_digest(card)
    return card


def short_form(card, names=()):
    """一覧の短い形（指示書68 §2-2）: 説明のある目的の見出しと ① の 1 文（記号のまま・HTML エスケープ済み）。
    見る人の目的を先に、無ければ逆の向き。確かめを通った部分だけ。出すものが無ければ None。"""
    checked, _ = check(card, names=names)
    if not showable(checked) or checked["status"] == "deleted":
        return None
    def items_of(purposes, n, o, reverse):
        out = []
        for p in _ordered(purposes):                               # 状態の順（v0.8 §16-2）。open の ① も出す（問いは出さない）
            if p["status"] not in SHOWN_STATUSES:
                continue
            first = next((x for x in re.split(r"(?<=。)", p["meaning"]["text"]) if x.strip()), "")
            head = _purpose_head(p, n, checked["target_has_purposes"] if reverse else viewer_has_purposes(checked))
            out.append({"head": head, "meaning": _sym(first, n, o), "reverse": reverse})
        return out
    # 見る人の目的の説明を先に。無ければ、相手の目的 × 見る人の文（逆の向き）の説明を出す
    return items_of(checked["purposes"], V, T, False) or items_of(checked["reverse_purposes"], T, V, True) or None


def supplements_html(supplements, d101=False):
    """承認のときの補足（本人の言葉）を、記号のままの HTML にする（⟦V⟧＝申請した人・⟦T⟧＝承認した人）。
    d101：保存した表示が d101-v1 のとき（文の ⟦ ⟧ も文字の参照にする）。無ければ前のまま。"""
    esc = _t if d101 else _e
    out = []
    for s in supplements:
        who = V if s["by"] == "viewer" else T
        out.append(f'<p class="ex-supp">{who}の補足（{esc(s["at"])}）：「{esc(s["text"])}」</p>')
    return "".join(out)
