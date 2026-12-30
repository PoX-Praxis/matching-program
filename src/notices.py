"""受信箱のお知らせと印（指示書107 §1・§2）。通常DBの小さな表 notices だけ。**台帳に書かない**。

表の 1 行は、だれに（subject_id）・だれのこと（other_id）・種類（kind）・どの接続や申請のことか（ref）・日時（created_at）だけ。
説明・申し出の文・メッセージの中身・名前は入れない（名前は出すときに引く）。開いたら消す（残さない。KAORU 2026-12-31）。

- request   … 届いた申請で、まだ詳細を開いていないもの（§1 の 1）。申請ごとに 1 行（ref＝申請の id）
- connected … 申請が承認され、つながった（§2 の 1 行目）。最後のひと押しで成立させた人の相手に（ref＝成立の出来事の seq）
- closed    … 相手が接続を終えた（§2 の 2 行目）。終えた人ではない側に（ref＝終わりの出来事の seq）
- 「自分が出した申請に、新しいやり取りが来た」（§2 の 3 行目）は、いまある「まだ読んでいない」の印から出す（この表に書かない）

同じ人に、同じ相手・同じ種類は 1 行だけ（request のほか。DB の一意の決まり notices_one）。新しいものが来たら ref と日時を
置き換える。一つの成立・一つの終わりには一つだけ（notices_event。お知らせの側でも、台帳の 1 件とは別に守る）。
出すときに、いまの状態を確かめる（申請がまだ待っているか・その接続のあとに二人の成立・終わりが無いか）。確かめに外れた行は消す。

後から種類を足せる（指示書104 の三つ・105 の「相手が退会しました」は、ここに kind を足して同じ欄を使う。いまは作らない）。
"""
import json
from datetime import datetime, timezone

from db_connect import get_connection, is_postgres

KIND_REQUEST, KIND_CONNECTED, KIND_CLOSED = "request", "connected", "closed"
EVENT_KINDS = (KIND_CONNECTED, KIND_CLOSED)

DDL = (
    "CREATE TABLE IF NOT EXISTS notices ("
    "subject_id TEXT NOT NULL, other_id TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, created_at TEXT NOT NULL, "
    "PRIMARY KEY (subject_id, other_id, kind, ref))",
    "CREATE UNIQUE INDEX IF NOT EXISTS notices_one ON notices (subject_id, other_id, kind) WHERE kind <> 'request'",
    "CREATE UNIQUE INDEX IF NOT EXISTS notices_event ON notices (kind, ref) WHERE kind IN ('connected', 'closed')",
)

# 画面の文（指示書107。仮の文。直すときは、ここだけを直す）。{name} は「名前 さん」で置き換える（指示書109 の CONN_TEXT と同じ形）。
# テンプレートには TEXT だけを NOTICE_TEXT として渡す。お知らせの 3 つの文（LINES）は、サーバーが受信箱の口で組み立てて返す
# （成立したときだけ出す文を、テンプレートに置かない。指示書106 の 775）
TEXT = {
    # §1 印
    "menu": "メニュー",
    "menu_new": "メニュー（新しいお知らせがあります）",
    "inbox_new": "（新しいお知らせがあります）",
    "mypage_line": "新しいお知らせがあります。",
    "mypage_go": "受信箱を見る ›",
    # §2・§3 受信箱
    "inbox": "受信箱",
    "notices_head": "お知らせ",
    "messages_head": "メッセージ",
    "messages_none": "メッセージはありません",
    "message_new": "新しいメッセージ",
    # §4 承認した直後
    "connected_head": "{name}とつながりました。",
    "connected_dm": "メッセージを送る",
    "connected_back": "受信箱に戻る",
    # §5 申請した後と、取り下げ
    "applied_wait": "申請済みです。{name}が承認すると、受信箱にお知らせが出ます。",
    "withdraw_head": "この申請を取り下げますか",
    "withdraw_text": "申請に添えた文と、承認までのやり取りは消えます。元に戻せません。",
    "withdraw_go": "取り下げる",
    "withdraw_cancel": "やめる",
    "withdraw_late": "もうつながっています。取り下げる前に、{name}が承認していました。",
}
LINES = {
    KIND_CONNECTED: "{name}が承認しました。メッセージを送り合えます。",
    KIND_CLOSED: "{name}との接続が終わりました。",
    "reply": "{name}から、申請についての返事があります。",
}


def fill(text, name=""):
    return text.replace("{name}", name)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _connect(db_path="pox.db"):
    con = get_connection(db_path)
    if not is_postgres():
        for ddl in DDL:
            con.execute(ddl)
        con.commit()
    return con


# ── 書く（承認・接続を終える。失敗しても呼んだ側を止めない：呼んだ側が例外を受けてログに種類だけ残す）──────────────
def add_request(recipient, applicant, request_id, at=None, db_path="pox.db"):
    """届いた申請（§1 の 1）。申請ごとに 1 行。"""
    with _connect(db_path) as con:
        con.execute("INSERT INTO notices (subject_id, other_id, kind, ref, created_at) VALUES (%s,%s,%s,%s,%s) "
                    "ON CONFLICT (subject_id, other_id, kind, ref) DO NOTHING",
                    (recipient, applicant, KIND_REQUEST, str(request_id), at or _now()))


def _add_event(kind, recipient, other, seq, at, db_path):
    """つながった・終わった。同じ人・同じ相手・同じ種類は 1 行（新しいものが来たら置き換える）。二人の間の前の種類は消す
    （つながった → 前の「終わりました」を、終わった → 前の「承認しました」を。どちら向きでも）。"""
    a, b = recipient, other
    gone = KIND_CLOSED if kind == KIND_CONNECTED else KIND_CONNECTED
    with _connect(db_path) as con:
        con.execute("DELETE FROM notices WHERE kind IN (%s, %s) AND ((subject_id=%s AND other_id=%s) OR (subject_id=%s AND other_id=%s))",
                    (gone, KIND_REQUEST, a, b, b, a))
        con.execute("INSERT INTO notices (subject_id, other_id, kind, ref, created_at) VALUES (%s,%s,%s,%s,%s) "
                    "ON CONFLICT (subject_id, other_id, kind) WHERE kind <> 'request' "
                    "DO UPDATE SET ref=excluded.ref, created_at=excluded.created_at",
                    (recipient, other, kind, str(int(seq)), at or _now()))


def add_connected(recipient, other, seq, at=None, db_path="pox.db"):
    """申請が承認され、つながった（recipient＝最後のひと押しで成立させた人の相手）。二人の間の申請の印も消す。"""
    _add_event(KIND_CONNECTED, recipient, other, seq, at, db_path)


def add_closed(recipient, other, seq, at=None, db_path="pox.db"):
    """other が接続を終えた（recipient＝終えた人ではない側）。"""
    _add_event(KIND_CLOSED, recipient, other, seq, at, db_path)


def drop_requests(recipient, applicant, db_path="pox.db"):
    """applicant から recipient に届いた申請の印を消す（取り下げ・見送り。どの目的のものも）。"""
    with _connect(db_path) as con:
        con.execute("DELETE FROM notices WHERE subject_id=%s AND other_id=%s AND kind=%s", (recipient, applicant, KIND_REQUEST))


# ── 消す（本人が行き先を開いた）──────────────────────────────────────────────────────
# 行き先（画面）ごとに、消す種類。会話 → つながった／相手のページ → 終わった／申請の詳細 → その人からの申請（目的ちがいも全部）
OPENED = {"conversation": (KIND_CONNECTED,), "profile": (KIND_CLOSED,), "request": (KIND_REQUEST,)}


def opened(me, other, page, db_path="pox.db"):
    """me が other についての行き先を開いた。me の行だけを消す（ほかの人の行には触れない）。"""
    kinds = OPENED.get(page)
    if not kinds or not me or not other:
        return
    with _connect(db_path) as con:
        for k in kinds:
            con.execute("DELETE FROM notices WHERE subject_id=%s AND other_id=%s AND kind=%s", (me, other, k))


# ── 読む（本人の分だけ。台帳は、印の出来事より後の接続の出来事だけを読む）───────────────────────────────────
def _pair_moved_after(con, rows):
    """接続の印（connected・closed）のうち、その出来事より後に、二人の成立・終わりがあるもの（＝いまの状態ではない）。"""
    ev = [r for r in rows if r["kind"] in EVENT_KINDS]
    if not ev:
        return set()
    lo = min(int(r["ref"]) for r in ev)
    later = {}
    for seq, pj in con.execute("SELECT seq, payload_json FROM ledger_events WHERE seq > %s AND type IN "
                               "('connection.established', 'connection.closed') ORDER BY seq", (lo,)).fetchall():
        p = json.loads(pj)
        key = frozenset((p.get("a"), p.get("b")))
        later[key] = max(later.get(key, 0), int(seq))
    return {(r["other_id"], r["kind"], r["ref"]) for r in ev
            if later.get(frozenset((r["subject_id"], r["other_id"])), 0) > int(r["ref"])}


def live(me, db_path="pox.db"):
    """me のいまの印（確かめを通ったもの）。確かめに外れた行は消す（申請が待っていない・その後に接続が動いた）。
    [{"other_id", "kind", "ref", "created_at"}]。"""
    if not me:
        return []
    with _connect(db_path) as con:
        rows = [dict(zip(("subject_id", "other_id", "kind", "ref", "created_at"), r)) for r in con.execute(
            "SELECT subject_id, other_id, kind, ref, created_at FROM notices WHERE subject_id=%s", (me,)).fetchall()]
        if not rows:
            return []
        stale = _pair_moved_after(con, rows)
        req = [r["ref"] for r in rows if r["kind"] == KIND_REQUEST]
        waiting = set()
        if req:
            ph = ",".join(["%s"] * len(req))
            waiting = {(str(x[0]), x[1]) for x in con.execute(
                f"SELECT id, from_subject FROM connection_requests WHERE id IN ({ph}) AND to_subject=%s AND status='pending'",
                (*req, me)).fetchall()}
        out, gone = [], []
        for r in rows:
            k = (r["other_id"], r["kind"], r["ref"])
            ok = ((r["ref"], r["other_id"]) in waiting) if r["kind"] == KIND_REQUEST else (
                r["kind"] in EVENT_KINDS and k not in stale)
            (out if ok else gone).append(r)
        for r in gone:
            con.execute("DELETE FROM notices WHERE subject_id=%s AND other_id=%s AND kind=%s AND ref=%s",
                        (me, r["other_id"], r["kind"], r["ref"]))
    return [{k: r[k] for k in ("other_id", "kind", "ref", "created_at")} for r in out]


def has_unread_messages(me, db_path="pox.db"):
    """まだ読んでいないメッセージ（§1 の 5）があるか。数は数えない。"""
    import messages
    with messages._connect(db_path) as con:
        return con.execute("SELECT 1 FROM messages WHERE to_id=%s AND is_read=0 LIMIT 1", (me,)).fetchone() is not None
