"""プロフィールの登録の判定と、その画面の文（指示書106 §1）。

サーバーの中で「この人はプロフィールを登録しているか」を見る所は、すべてここを呼ぶ。画面はサーバーの返す
「はい・いいえ」を読むだけで、自分では判定しない。

- 登録済み＝台帳に、その人の `profile.structured` がある（最新の content_hash がある）。v4・v5 を分けない。
  接続の成立の根拠（`subject_ledger.latest_profile_content_hash`・指示書18 §1-3）と同じ見方
- 読み取りに失敗したら UNKNOWN（分からない）。**未登録と見なさない**（画面は「時間をおいて…」・何も記録しない）
- 退会（指示書105）は、ここに状態を足して見分ける（未登録と同じ文にしない）。いまは 3 つだけ
"""
import ledger_events as le

REGISTERED = "registered"
UNREGISTERED = "unregistered"
UNKNOWN = "unknown"

# 画面の文（指示書106 §2〜§4。仮の文。直すときは、ここだけを直す）。テンプレートには REG_TEXT として渡す
TEXT = {
    # §2 プロフィールの画面（申請する側）
    "apply_need": "つながりたいと伝えるには、先にあなたのプロフィールの登録が要ります。相手が、あなたのことを読んで決められるようにするためです。",   # 文1
    "applied_wait": "申請は届いています。あなたのプロフィールの登録が済むまで、相手は承認できません。",                                         # 文2
    "other_none": "この人は、まだプロフィールを登録していません。",
    "login_to_offer": "ログインして伝える",
    "register": "登録する",
    # §3 受信箱（受けた側）
    "inbox_other_none": "この人は、まだプロフィールを登録していません。登録が済むと、承認できるようになります。",                                   # 文3
    "approve_need": "承認するには、先にあなたのプロフィールの登録が要ります。",
    "not_yet": "まだつながっていません。時間をおいて、もう一度お試しください。",
    "wait_other": "相手のプロフィールの登録を待っています",
    "approve_again": "まだつながっていません。受信箱で、もう一度承認してください",
    # §1 判定を読めないとき
    "check_failed": "時間をおいて、もう一度お試しください。",
    # §4 未登録のマイページ
    "mypage_head": "マイページ",
    "mypage_none": "まだプロフィールがありません。登録すると、ここに表示されます。",
    "see_directory": "登録している人を見る ›",
    "load_failed": "読み込めませんでした。時間をおいて、もう一度お試しください。",
}


def registered_ids(payloads) -> set:
    """`profile.structured` の payload（seq の順）から、登録済みの subject の集合（最新の content_hash がある人）。"""
    last = {}
    for p in payloads:
        sid = (p or {}).get("subject_id")
        if sid:
            last[sid] = (p or {}).get("content_hash")
    return {s for s, h in last.items() if h}


def _payloads(db_path):
    """台帳の profile.structured の payload（seq の順）。"""
    return [e.get("payload") for e in le.get_events(type_="profile.structured", db_path=db_path)]


def states(ids, *, db_path: str = "pox.db") -> dict:
    """ids の一人ひとりの状態（REGISTERED・UNREGISTERED・UNKNOWN）。台帳は 1 回だけ読む。
    読めなければ全員 UNKNOWN（未登録と見なさない）。"""
    ids = [i for i in dict.fromkeys(ids or []) if i]
    if not ids:
        return {}
    try:
        reg = registered_ids(_payloads(db_path))
    except Exception:  # noqa: BLE001（読み取りの失敗は「分からない」）
        return {i: UNKNOWN for i in ids}
    return {i: (REGISTERED if i in reg else UNREGISTERED) for i in ids}


def state(subject_id, *, db_path: str = "pox.db") -> str:
    """一人の状態。id が無ければ UNKNOWN。"""
    return states([subject_id], db_path=db_path).get(subject_id, UNKNOWN) if subject_id else UNKNOWN
