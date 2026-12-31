#!/usr/bin/env python3
"""
PoX 台帳 — 接続の記録（指示書17 §4-5 で RMW を解体）。

旧実装は vessels.vessel_json を丸ごと読み書き（read-modify-write）しており、
これが追記専用化の唯一かつ中心の障害だった。本実装では:

  - 片方向の承認（成立の前段）は通常DB connection_requests に置く（削除自由・§1-3/§5-7）。
  - 二方向が揃った瞬間だけ、追記専用イベント connection.established を台帳に載せる。
  - 接続の終了は connection.closed を載せる。
  - 接続状態（成立・終了・承認集合・スナップショット結合）は **イベント列から導出** する。
    vessel_json への書き込みは全廃（§4-5）。

closed_at の是正（§4-6）: 成立時に closed_at を埋めない。closed_at は
connection.closed が確定した時にのみ入る。

指示書109: 接続を終えるのは片方だけでできる（connection.closed の中身は a・b・by。理由は書かない）。同じ二人が
もう一度つながったときも、前の成立と終わりを残す（期間ごとに 1 つの vessel）。「今後は受けない」と、終えた人の印
（§3 の決まりに使う）は通常DBの connection_marks（だれが・だれを・種類・日時だけ）。台帳には書かない。

導出結果はフロントエンドが従来使ってきた vessel 形（vessel_id / founder /
is_connected / joins[0]{joiner, approvals, established_at, terminal_state,
closed_at} / snapshots）に合わせて返す（契約は不変）。移行前の旧 vessels 行は
読み取り専用でフォールバック表示する（データを失わない・§3-4 の移行は別途）。
"""
import hashlib
import json
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from db_connect import get_connection, is_postgres
import ledger_events as le


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _vessel_id(a: str, b: str) -> str:
    return "v_" + "_".join(sorted([a, b]))


def _is_grounded(payload: dict) -> bool:
    """接続の根拠が内容で固定されているか（指示書18 §1-4）。

    是正後（新形）: 両者の a_ref/b_ref.profile_snapshot_hash が非 null（＝profile.structured の
    content_hash）。necessity_hash は null 可（必要像が無い主体もあるため）。
    是正前（旧形）: necessity_hash が空文字 "" という sentinel を持つ（新形は "" を書かない）。
    """
    a_ref = payload.get("a_ref") or {}
    b_ref = payload.get("b_ref") or {}
    if a_ref.get("necessity_hash") == "" or b_ref.get("necessity_hash") == "":
        return False   # 旧形（是正前）＝根拠が固定されていない
    return bool(a_ref.get("profile_snapshot_hash")) and bool(b_ref.get("profile_snapshot_hash"))


def grounding_report(db_path: str = "pox.db") -> dict:
    """connection.established の件数と、根拠あり/なしの内訳（指示書18 §9-3）。"""
    total = grounded = ungrounded = 0
    for e in le.get_events(type_="connection.established", db_path=db_path):
        total += 1
        if _is_grounded(e["payload"]):
            grounded += 1
        else:
            ungrounded += 1
    return {"total": total, "grounded": grounded, "ungrounded": ungrounded}


def _connect(db_path: str = "pox.db"):
    con = get_connection(db_path)
    if not is_postgres():
        con.execute(
            "CREATE TABLE IF NOT EXISTS connection_requests ("
            "id TEXT PRIMARY KEY, from_subject TEXT NOT NULL, to_subject TEXT NOT NULL, "
            "necessity_id TEXT, status TEXT NOT NULL DEFAULT 'pending', "
            "created_at TEXT NOT NULL, responded_at TEXT)"
        )
        # チャネル来歴（指示書18 §3）。台帳に載せず通常DBに保持（照合の内部値・削除可能）。
        # offer_message: 申し出の文（指示書55 §3-5。受けた本人だけが読む・取り下げで消える）。
        # purpose_id・necessity_ref・offer_ref: 指示書57（どの目的の申し出か・申し出た時点の版の参照）
        for col in ("predicted_role", "channel", "match_run_id", "offer_message",
                    "purpose_id", "necessity_ref", "offer_ref", "element_ref"):
            try:
                con.execute(f"ALTER TABLE connection_requests ADD COLUMN {col} TEXT")
            except Exception:  # noqa: BLE001（既存なら無視）
                pass
        # 旧接続データの読み取り互換のため（書き込みはしない）。
        con.execute(
            "CREATE TABLE IF NOT EXISTS vessels "
            "(vessel_id TEXT PRIMARY KEY, vessel_json TEXT NOT NULL)"
        )
        con.execute(MARKS_DDL)
        con.commit()
    return con


# ── 二人の間の印（指示書109 §1・§3。通常DB。台帳に書かない）───────────────────────────────
# だれが（subject_id）・だれを（other_id）・種類（kind）・日時（created_at）だけ。理由・文は持たない。
#   closed  … subject_id が接続を終えた（§3 の「接続を終えただけ」の行。other_id からの申請を、作り直すまで止める）
#   blocked … subject_id が「今後は受けない」にした（解除するまで、other_id からの申請を止める）
MARK_CLOSED, MARK_BLOCKED = "closed", "blocked"
MARKS_DDL = ("CREATE TABLE IF NOT EXISTS connection_marks ("
             "subject_id TEXT NOT NULL, other_id TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, "
             "PRIMARY KEY (subject_id, other_id, kind))")


def _set_mark(subject, other, kind, at, db_path="pox.db"):
    with _connect(db_path) as con:
        con.execute("INSERT INTO connection_marks (subject_id, other_id, kind, created_at) VALUES (%s,%s,%s,%s) "
                    "ON CONFLICT (subject_id, other_id, kind) DO UPDATE SET created_at=excluded.created_at",
                    (subject, other, kind, at))


def _clear_marks(subject, other, db_path="pox.db"):
    """subject の、other についての印（終えた印・受けない印）を外す（subject の申請が通ったとき。指示書109 §3）。"""
    with _connect(db_path) as con:
        con.execute("DELETE FROM connection_marks WHERE subject_id=%s AND other_id=%s", (subject, other))


def _marks_between(a, b, db_path="pox.db"):
    """{(だれが, 種類): 日時}（二人の間の印。どちら向きでも）。"""
    with _connect(db_path) as con:
        rows = con.execute("SELECT subject_id, kind, created_at FROM connection_marks WHERE "
                           "(subject_id=%s AND other_id=%s) OR (subject_id=%s AND other_id=%s)", (a, b, b, a)).fetchall()
    return {(r[0], r[1]): r[2] for r in rows}


# ── 二人の間の鍵（指示書109 §2-2・§3-「A が受けないにした直後に…」）──────────────────────────────
# 申請・承認・見送り・接続の終わり・受けない印を、二人ごとに一つずつ行う（「続いているか」「申請できるか」の確かめと書き込みを
# 同じ鍵の中で）。プロセスの中は threading の鍵、Postgres（本番・複数のワーカー）は二人ごとの pg_advisory_xact_lock。
# 台帳の鍵（ledger_events の 906734・1 つの bigint）とは別の形（2 つの int）。順はいつも 二人の鍵 → 台帳の鍵。
_PAIR_ADVISORY = 906735
_pair_tlock = threading.RLock()
_pair_held = threading.local()


def _pair_key32(a, b):
    return int.from_bytes(hashlib.sha256("|".join(sorted((a, b))).encode("utf-8")).digest()[:4], "big", signed=True)


@contextmanager
def pair_lock(a, b, db_path="pox.db"):
    """二人の間の操作を一つずつにする鍵。同じスレッドで重ねて取っても、鍵は 1 回だけ（Postgres の鍵を二重に待たない）。"""
    if getattr(_pair_held, "n", 0):
        _pair_held.n += 1
        try:
            yield
        finally:
            _pair_held.n -= 1
        return
    with _pair_tlock:
        _pair_held.n = 1
        try:
            if is_postgres():
                with get_connection(db_path) as con:
                    con.execute("SELECT pg_advisory_xact_lock(%s, %s)", (_PAIR_ADVISORY, _pair_key32(a, b)))
                    yield
            else:
                yield
        finally:
            _pair_held.n = 0


# ── 承認 → 成立 ────────────────────────────────────────────────────────────

def approve(
    from_id: str,
    to_id: str,
    match_run_id: str = None,
    predicted_role: str = None,
    channel: str = None,
    phase: str = None,
    db_path: str = "pox.db",
    establish_hook=None,
    ref_resolver=None,
    require_grounding: bool = False,
    message: str = None,
    purpose_id: str = None,
    necessity_ref: str = None,
    offer_ref: str = None,
    element_ref: str = None,
    on_requested=None,
    on_established=None,
) -> dict:
    """
    from_id が to_id を承認する（成立の前段は connection_requests）。
    双方向が揃うと connection.established を台帳へ追記して成立させる。

    指示書18 §1: 接続の根拠を内容で固定する。
      - ref_resolver(subject) -> {"profile_snapshot_hash", "necessity_hash"} を渡すと、
        a_ref/b_ref をその値（profile.structured の content_hash / necessity.published の
        event_hash・無ければ None）で埋める。未指定なら両方 None（テスト/レガシー）。
      - require_grounding=True かつ、いずれかの profile_snapshot_hash が None なら
        **成立させない**（根拠のない接続を作らない・§1-3）。申請は pending のまま残り、
        両者に profile.structured が揃った後の再承認で成立する。

    §3: predicted_role / channel / match_run_id は台帳に載せず connection_requests に保持。
    message（申し出の文・指示書55 §3-5）も通常DBだけに置く。**1 人 1 通**: 既に申し出中なら
    上書きしない（書き直すには取り下げてから送り直す）。
    指示書57: purpose_id（どの目的の申し出か）と、申し出た時点の版の参照（自分の必要像 necessity_ref・
    与え像 offer_ref）を保存する。指示書65B-5 §7-2: element_ref（どの要素についての申し出か＝「必要像の版:文の番号」）。
    **冪等は「相手 × 目的」**。成立時の根拠 a_ref/b_ref の necessity_hash は、
    各自の申し出の目的の最新の必要像（ref_resolver(subject, purpose_id)）。
    戻り値: {"vessel_id", "established": bool[, "reason"]}。

    指示書109 §3: 二人の鍵の中で行う。申請できない組（見送り・相手が終えた・相手が受けない）は何も書かずに
    reason（"declined" か "closed"。受けないのときも、その前の見送り・終わりと同じ値）を返す。申請が通ったら、
    申請した人の、相手についての印（終えた印・受けない印）を外す。断られたときは外さない。

    指示書107（受信箱のお知らせ）: 同じ鍵の中で、この呼び出しが書いたものだけを知らせる。成立も申請の記録も変えない。
      - on_requested(申請の id) … この呼び出しで新しい申請を書き、成立しなかったとき
      - on_established(台帳の出来事) … この呼び出しで connection.established を書いたとき（最後のひと押し）
    どちらも失敗しても承認は止めない（例外は受けて捨てる。呼んだ側がログに種類だけ残す）。
    """
    with pair_lock(from_id, to_id, db_path):
        return _approve_locked(from_id, to_id, match_run_id=match_run_id, predicted_role=predicted_role,
                               channel=channel, db_path=db_path, establish_hook=establish_hook,
                               ref_resolver=ref_resolver, require_grounding=require_grounding, message=message,
                               purpose_id=purpose_id, necessity_ref=necessity_ref, offer_ref=offer_ref,
                               element_ref=element_ref, on_requested=on_requested, on_established=on_established)


def _notify(cb, arg):
    """お知らせの記録（指示書107）。失敗しても承認・接続の終わりを止めない。"""
    if cb is None or arg is None:
        return
    try:
        cb(arg)
    except Exception:  # noqa: BLE001
        pass


def _approve_locked(from_id, to_id, *, match_run_id, predicted_role, channel, db_path, establish_hook,
                    ref_resolver, require_grounding, message, purpose_id, necessity_ref, offer_ref, element_ref,
                    on_requested=None, on_established=None):
    vid = _vessel_id(from_id, to_id)
    new_id = None

    # すでに成立済み（active）なら冪等に返す（§5-6: active な間は1件のみ）。
    if _active_established(from_id, to_id, db_path=db_path):
        return {"vessel_id": vid, "established": True}
    # 見送り（指示書63 段階1 §4-3）: どちらかが新しい版を作るまで、二人の間では申し出られない。
    # 相手が接続を終えた・相手が受けない（指示書109 §3）も、ここで断る（何も書かない）。
    refused = apply_refusal(from_id, to_id, db_path=db_path)
    if refused:
        return {"vessel_id": vid, "established": False, "reason": refused}

    with _connect(db_path) as con:
        # この向きの承認を記録（重複させない）。チャネル来歴も保持（§3）。
        row = con.execute(
            "SELECT id FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
            "AND status='pending' AND coalesce(purpose_id,'')=%s",
            (from_id, to_id, purpose_id or ""),
        ).fetchone()
        if not row:
            new_id = f"cr_{uuid.uuid4().hex[:10]}"
            con.execute(
                "INSERT INTO connection_requests "
                "(id, from_subject, to_subject, necessity_id, status, created_at, responded_at, "
                " predicted_role, channel, match_run_id, offer_message, purpose_id, necessity_ref, offer_ref, element_ref) "
                "VALUES (%s,%s,%s,%s,'pending',%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s)",
                (new_id, from_id, to_id, None, _now(),
                 predicted_role, channel, match_run_id, (message or None),
                 purpose_id, necessity_ref, offer_ref, element_ref),
            )
        # 申請が通った（指示書109 §3）: 申請した人の、相手についての印を外す
        con.execute("DELETE FROM connection_marks WHERE subject_id=%s AND other_id=%s", (from_id, to_id))
        recip = con.execute(
            "SELECT created_at, purpose_id FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
            "AND status='pending' ORDER BY created_at ASC",
            (to_id, from_id),
        ).fetchone()
        mine = con.execute(
            "SELECT created_at, purpose_id FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
            "AND status='pending' ORDER BY created_at ASC",
            (from_id, to_id),
        ).fetchone()

    if not recip:
        _notify(on_requested, new_id)
        return {"vessel_id": vid, "established": False}

    # ── 双方向が揃った ── 根拠の解決とゲート（§1）。
    a, b = sorted([from_id, to_id])
    at_from = mine[0] if mine else _now()
    at_recip = recip[0]
    founder = to_id if at_recip <= at_from else from_id   # 先に承認した側が起点
    other = b if founder == a else a

    purpose_of = {from_id: (mine[1] if mine else None), to_id: recip[1]}

    def _resolve(x):
        if ref_resolver is None:
            return {"profile_snapshot_hash": None, "necessity_hash": None}
        try:
            try:
                r = ref_resolver(x, purpose_of.get(x)) or {}
            except TypeError:                       # 目的を受け取らない resolver（旧形）
                r = ref_resolver(x) or {}
        except Exception:  # noqa: BLE001
            r = {}
        return {"profile_snapshot_hash": r.get("profile_snapshot_hash"),
                "necessity_hash": r.get("necessity_hash")}

    a_ref, b_ref = _resolve(a), _resolve(b)
    # §1-3: 新規接続は両者に profile.structured（根拠）が要る。無ければ成立させない。
    if require_grounding and (a_ref["profile_snapshot_hash"] is None
                              or b_ref["profile_snapshot_hash"] is None):
        _notify(on_requested, new_id)
        return {"vessel_id": vid, "established": False, "reason": "missing_profile_structured"}

    # スナップショット結合（指示書12・timeline 用）。a_ref/b_ref とは別の情報。
    snaps = None
    if establish_hook is not None:
        try:
            snaps = establish_hook(founder, other)
        except Exception:  # noqa: BLE001
            snaps = None
    snaps = snaps or {}

    as_of_seq = (le.get_last_event(db_path=db_path) or {}).get("seq", 0)
    payload = {
        "a": a, "b": b, "initiator": founder,
        "a_ref": a_ref, "b_ref": b_ref,           # §1: content_hash / event_hash（無ければ null）
        "as_of_seq": as_of_seq,
        "approved_at": {a: {from_id: at_from, to_id: at_recip}.get(a, ""),
                        b: {from_id: at_from, to_id: at_recip}.get(b, "")},
        "contributions": [
            {"actor": founder, "role": "founded"},
            {"actor": other, "role": "approved"},
        ],
        "snapshots": {k: v for k, v in snaps.items() if v} or None,   # timeline 用（指示書12）
    }
    ev = le.append_event(from_id, "connection.established", payload, db_path=db_path)

    # 前段の申請は成立に畳む（通常DB・削除自由）。
    with _connect(db_path) as con:
        con.execute(
            "UPDATE connection_requests SET status='established', responded_at=%s "
            "WHERE (from_subject=%s AND to_subject=%s) OR (from_subject=%s AND to_subject=%s)",
            (_now(), from_id, to_id, to_id, from_id),
        )
    _notify(on_established, ev)
    return {"vessel_id": vid, "established": True}


def _pair_active_con(con, a, b):
    """（台帳の鍵の中で・同じ接続で読む）二人の最後の接続の出来事が成立か＝接続が続いているか。"""
    last = None
    for t, pj in con.execute("SELECT type, payload_json FROM ledger_events WHERE type IN "
                             "('connection.established','connection.closed') ORDER BY seq ASC").fetchall():
        p = json.loads(pj)
        if {p.get("a"), p.get("b")} == {a, b}:
            last = t
    return last == "connection.established"


def _pair_events(a, b, db_path="pox.db"):
    """二人の間の connection.established・connection.closed（seq の順）。"""
    out = []
    for t in ("connection.established", "connection.closed"):
        out += [e for e in le.get_events(type_=t, db_path=db_path)
                if {(e["payload"] or {}).get("a"), (e["payload"] or {}).get("b")} == {a, b}]
    return sorted(out, key=lambda e: e["seq"])


def close_connection(a: str, b: str, by: str, db_path: str = "pox.db", block: bool = False, on_closed=None) -> dict:
    """by（a か b の本人）が、二人の接続を終える（指示書109 §2-2）。片方だけでできる。

    - connection.closed を 1 件だけ書く。中身は a・b（並べた順）と by（終えた人）。actor も by。理由は書かない（欄ごと無い）
    - 「続いているか」の確かめと追記は、二人の鍵と台帳の鍵の中で、同じ接続で行う（二重に押しても・二人同時でも 1 件）
    - 台帳に書いた後に、終えた印（§3。通常DB）を書く。前に終えた後で印の記録だけが落ちていたら、もう一度押せば直る
    - block=True なら「今後は受けない」の印も（§2-1 の確認の欄）
    - つながっていない相手なら何も書かない（closed=False）
    - on_closed(台帳の出来事)（指示書107）: この呼び出しで connection.closed を書いたときだけ、同じ鍵の中で呼ぶ。失敗しても止めない
    """
    if a == b or by not in (a, b):
        raise ValueError("終えるのは、接続の当事者の本人だけです")
    other = b if by == a else a
    aa, bb = sorted((a, b))
    with pair_lock(a, b, db_path):
        res = le.append_event_if(by, "connection.closed", {"a": aa, "b": bb, "by": by},
                                 lambda con: _pair_active_con(con, aa, bb), db_path=db_path)
        evs = _pair_events(aa, bb, db_path)
        last = evs[-1] if evs else None
        mine = bool(last and last["type"] == "connection.closed" and (last["payload"] or {}).get("by") == by)
        if mine and (res is not None or _closed_mark_missing(by, other, last["at"], db_path)):
            _set_mark(by, other, MARK_CLOSED, last["at"], db_path)
        if block and mine:
            if res is not None:      # いま自分が終えた：選べるかを見直さない（鍵の外で相手が作り直しても、欄は効く）
                _set_mark(by, other, MARK_BLOCKED, _now(), db_path)
            else:                    # 前に終えていた（二度押し）：ページの［今後は受けない］と同じ決まり
                _block_locked(by, other, db_path)
        _notify(on_closed, res)
    return {"vessel_id": _vessel_id(a, b), "closed": res is not None}


def _closed_mark_missing(by, other, closed_at, db_path):
    """終えた後に、終えた印が書けていないか（もう一度押したときに直す）。終えた人が、その後に申請していれば
    （印は申請で外れたので）直さない。"""
    if (by, MARK_CLOSED) in _marks_between(by, other, db_path):
        return False
    t = _at(closed_at)
    with _connect(db_path) as con:
        rows = con.execute("SELECT created_at FROM connection_requests WHERE from_subject=%s AND to_subject=%s",
                           (by, other)).fetchall()
    return not any(_at(r[0]) and t and _at(r[0]) > t for r in rows)


def withdraw_request(from_id: str, to_id: str, purpose_id: str = None, db_path: str = "pox.db") -> bool:
    """自分の申し出（pending）を取り下げる（指示書55 §3-4）。**台帳に書かない**。申し出の文も一緒に消える。
    purpose_id を渡すとその目的の申し出だけ（指示書57）。戻り値: 取り下げたか（無ければ False＝冪等）。"""
    with _connect(db_path) as con:
        if purpose_id:
            cur = con.execute(
                "DELETE FROM connection_requests WHERE from_subject=%s AND to_subject=%s AND status='pending' "
                "AND purpose_id=%s", (from_id, to_id, purpose_id))
        else:
            cur = con.execute(
                "DELETE FROM connection_requests WHERE from_subject=%s AND to_subject=%s AND status='pending'",
                (from_id, to_id),
            )
        return (cur.rowcount or 0) > 0


# ── 見送り（指示書63 段階1 §4-3）────────────────────────────────────────────────
# 申し出を受けた側が見送る。**通常DBの状態だけ**（status='declined'）で、台帳には書かない。理由は聞かない・記録しない。
# 見送りは「どちらかが新しい版（profile.structured）を作るまで」効く: その間は二人の間で申し出られず、
# 照合の結果からも互いに外し続ける（#129 の除外に足すだけ）。版が変われば再び申し出られる。

def _at(x):
    if not x:
        return None
    try:
        dt = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _latest_version_at(db_path: str = "pox.db") -> dict:
    """subject → 最新の版（profile.structured）の記録時刻。"""
    out = {}
    for e in le.get_events(type_="profile.structured", db_path=db_path):
        sid, at = (e.get("payload") or {}).get("subject_id"), _at(e.get("at"))
        if sid and at and (sid not in out or at > out[sid]):
            out[sid] = at
    return out


def _effective_declines(rows, db_path: str = "pox.db") -> list:
    """(from, to, responded_at) の見送りのうち、まだ効いているもの（見送りの後に、どちらも新しい版を作っていない）。"""
    if not rows:
        return []
    latest = _latest_version_at(db_path=db_path)
    out = []
    for frm, to, at in rows:
        t = _at(at)
        if t is None:
            continue
        if all((latest.get(x) is None or latest[x] <= t) for x in (frm, to)):
            out.append({"from": frm, "to": to, "at": at})
    return out


def decline_request(me: str, other: str, db_path: str = "pox.db", block: bool = False) -> bool:
    """me（申し出を受けた側）が other からの申し出（pending・目的を問わず全部）を見送る。台帳に書かない。
    申し出の文は消す（受けた本人が読むためのもので、見送った後は要らない）。戻り値: 見送ったか（無ければ False）。
    指示書109 §3: 見送るときに me 自身の申請が残っていたら、それも取り下げる。block=True なら「今後は受けない」の印も
    （§4-1 の 1。受信箱の見送りの確認の欄）。二人の鍵の中で行う。"""
    with pair_lock(me, other, db_path):
        with _connect(db_path) as con:
            cur = con.execute(
                "UPDATE connection_requests SET status='declined', responded_at=%s, offer_message=NULL "
                "WHERE from_subject=%s AND to_subject=%s AND status='pending'", (_now(), other, me))
            done = (cur.rowcount or 0) > 0
            if done:
                con.execute("DELETE FROM connection_requests WHERE from_subject=%s AND to_subject=%s AND status='pending'",
                            (me, other))
        if done and block:
            # いま自分が見送ったので、選べるかを見直さない（鍵の外で相手がプロフィールを作り直しても、欄は効く）
            _set_mark(me, other, MARK_BLOCKED, _now(), db_path)
        return done


def redecline(me: str, other: str, db_path: str = "pox.db", block: bool = False):
    """指示書110 §5: 見送る申請が無いときに、なぜ無いかを見る（返事が届かずに押し直したとき）。二人の鍵の中で行う。
    - "declined": me が other の申請を見送っていて、まだ効いている（前の見送りが届いていた）。block=True なら「今後は受けない」も
      （いま自分が見送った後なので、選べるかを見直さない。decline_request と同じ）
    - "connected": もうつながっている ／ "gone": 取り下げられた・もう終わっている
    何も書き換えない（受けないの印のほかは）。見送られた相手の画面・返事は変えない（受けないの有無も、この返事も、相手には届かない）"""
    with pair_lock(me, other, db_path):
        if _active_established(me, other, db_path=db_path):
            return "connected"
        with _connect(db_path) as con:
            rows = con.execute(
                "SELECT from_subject, to_subject, responded_at FROM connection_requests WHERE status='declined' "
                "AND from_subject=%s AND to_subject=%s ORDER BY responded_at DESC", (other, me)).fetchall()
        if not _effective_declines(rows[:1], db_path=db_path):
            return "gone"
        if block:                                      # すでに受けないにしていれば、日時も変えない
            with _connect(db_path) as con:
                con.execute("INSERT INTO connection_marks (subject_id, other_id, kind, created_at) VALUES (%s,%s,%s,%s) "
                            "ON CONFLICT (subject_id, other_id, kind) DO NOTHING", (me, other, MARK_BLOCKED, _now()))
        return "declined"


def declined_between(a: str, b: str, db_path: str = "pox.db"):
    """a と b の間で、まだ効いている見送り（最新のもの）。{"from"（申し出た側）, "to"（見送った側）, "at"} か None。"""
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, to_subject, responded_at FROM connection_requests WHERE status='declined' "
            "AND ((from_subject=%s AND to_subject=%s) OR (from_subject=%s AND to_subject=%s)) "
            "ORDER BY responded_at DESC", (a, b, b, a)).fetchall()
    eff = _effective_declines(rows, db_path=db_path)
    return eff[0] if eff else None


def _decline_rows(a, b, db_path="pox.db"):
    with _connect(db_path) as con:
        return con.execute(
            "SELECT from_subject, to_subject, responded_at FROM connection_requests WHERE status='declined' "
            "AND ((from_subject=%s AND to_subject=%s) OR (from_subject=%s AND to_subject=%s)) "
            "ORDER BY responded_at DESC", (a, b, b, a)).fetchall()


# ── だれが、いつ申請できるか（指示書109 §3）──────────────────────────────────────────────
# 見送っただけ     : どちらかが作り直すまで、どちら向きも申請できない（いまのまま）
# 接続を終えただけ : 終えられた人から終えた人へは、どちらかが作り直すまで申請できない。終えた人からはいつでも
# 今後は受けない   : 受けないにした人が解除するまで、相手から申請できない（作り直しても）
# 「作り直す」は見送りと同じ数え方（新しい profile.structured）。相手の画面・返事は、受けないの有無で変えない
# （受けないにされた人には、その前の見送り・終わりがまだ効いているように見せる。§4-3）。

class _Facts:
    """二人の間の、§3 の決まりに使う事実（読むだけ）。"""

    def __init__(self, a, b, db_path="pox.db"):
        self.a, self.b = a, b
        self.events = _pair_events(a, b, db_path)
        self.active = bool(self.events and self.events[-1]["type"] == "connection.established")
        self.last = self.events[-1] if self.events else None
        self.marks = _marks_between(a, b, db_path)
        self.rows = _decline_rows(a, b, db_path)
        eff = _effective_declines(self.rows, db_path=db_path)
        self.decline = eff[0] if eff else None
        self._latest = None
        self._db = db_path

    def _recreated_after(self, at):
        if self._latest is None:
            self._latest = _latest_version_at(db_path=self._db)
        t = _at(at)
        return any(self._latest.get(x) and t and self._latest[x] > t for x in (self.a, self.b))

    def closed_by(self, x):
        """x が終えた印が効いているか（続いていない・最後の出来事が x の終わり・その後どちらも作り直していない）。"""
        last = self.last
        return bool((x, MARK_CLOSED) in self.marks and not self.active and last
                    and last["type"] == "connection.closed" and (last["payload"] or {}).get("by") == x
                    and not self._recreated_after(last["at"]))

    def blocks(self, x):
        return (x, MARK_BLOCKED) in self.marks

    def origin(self, x):
        """x の受けない印の、もとの出来事: ("declined" | "closed", 日時)。x が相手を見送った最後と、x が終えた最後の、新しいほう。"""
        y = self.b if x == self.a else self.a
        dec = [r[2] for r in self.rows if r[0] == y and r[1] == x and _at(r[2])]
        clo = [e["at"] for e in self.events if e["type"] == "connection.closed" and (e["payload"] or {}).get("by") == x]
        d = max(dec, key=_at) if dec else None
        c = max(clo, key=_at) if clo else None
        if c and (not d or _at(c) > _at(d)):
            return "closed", c
        return "declined", d or self.marks.get((x, MARK_BLOCKED))

    def view(self, me):
        """me から見た、申請の決まりの状態（declined_out・declined_in・closed_in・closed_out）か None。新しい出来事のほう。"""
        other = self.b if me == self.a else self.a
        if self.active:
            return None
        cands = []
        if self.decline:
            cands.append((self.decline["at"], "declined_out" if self.decline["from"] == me else "declined_in"))
        if self.closed_by(other):
            cands.append((self.last["at"], "closed_in"))
        if self.closed_by(me):
            cands.append((self.last["at"], "closed_out"))
        if self.blocks(other):                     # 受けないにされた人には、もとの出来事がまだ効いているように見せる
            kind, at = self.origin(other)
            cands.append((at, "declined_out" if kind == "declined" else "closed_in"))
        cands = [(_at(t), st) for t, st in cands]
        return max(cands, key=lambda x: (x[0] is not None, x[0] or datetime.min.replace(tzinfo=timezone.utc)))[1] \
            if cands else None

    def refusal(self, frm):
        """frm から相手への申請を断る理由（"declined" | "closed"）か None。"""
        to = self.b if frm == self.a else self.a
        if self.active:
            return None
        if self.decline:
            return "declined"
        if self.closed_by(to):
            return "closed"
        if self.blocks(to):
            return self.origin(to)[0]
        return None

    def restricted(self):
        """§3 の決まりが効いている組か（照合の結果・説明の一覧・説明の予定から外す）。"""
        if self.active:
            return False
        return bool(self.decline or self.closed_by(self.a) or self.closed_by(self.b)
                    or self.blocks(self.a) or self.blocks(self.b))

    def can_block(self, me):
        """me が「今後は受けない」を選べるか（§4-1: 見送った後・接続を終えた後だけ。申請が来ていない相手は選べない）。"""
        if self.active or self.blocks(me):
            return False
        return bool((self.decline and self.decline["to"] == me) or self.closed_by(me))

    def ended(self):
        """いまつながっていなくて、二人の最後の接続が終わっているか（会話の書く欄の代わりに出す文に使う）。"""
        return bool(self.last and self.last["type"] == "connection.closed")


def apply_refusal(frm, to, db_path="pox.db"):
    """frm から to への申請・承認を断る理由（"declined" | "closed"）か None（指示書109 §3）。読むだけ。"""
    return _Facts(frm, to, db_path).refusal(frm)


def restricted_pair(a, b, db_path="pox.db"):
    """§3 の決まりが効いている組か（見送り・終わり・受けない。どちら向きでも）。読むだけ。"""
    return _Facts(a, b, db_path).restricted()


def pair_view(me, other, db_path="pox.db"):
    """画面の出し分けに使う、本人から見た二人の状態（指示書109）。相手が受けないにしたかどうかでは変わらない形。
    {"state", "ended"（最後の接続が終わっている）, "blocking"（me が受けない）, "can_block"（me が受けないを選べる）}"""
    f = _Facts(me, other, db_path)
    return {"state": _state_from(me, other, f, db_path), "ended": (not f.active) and f.ended(),
            "blocking": f.blocks(me), "can_block": f.can_block(me)}


def _block_locked(me, other, db_path):
    f = _Facts(me, other, db_path)
    if not f.can_block(me):
        return False
    _set_mark(me, other, MARK_BLOCKED, _now(), db_path)
    return True


def block(me, other, db_path="pox.db"):
    """me が other からの申請を「今後は受けない」にする（§4-1 の 3。見送った後・接続を終えた後のページ）。台帳に書かない。
    選べない相手（見送った・終えた相手でない・申請が来ていない）なら何もしない（False）。"""
    with pair_lock(me, other, db_path):
        return _block_locked(me, other, db_path)


def unblock(me, other, db_path="pox.db"):
    """me の「受けない」を外す（§4-2。1 回で済む・相手に知らせない）。外したか。"""
    with pair_lock(me, other, db_path):
        with _connect(db_path) as con:
            cur = con.execute("DELETE FROM connection_marks WHERE subject_id=%s AND other_id=%s AND kind=%s",
                              (me, other, MARK_BLOCKED))
            return (cur.rowcount or 0) > 0


def blocked_list(me, db_path="pox.db"):
    """me が受けないにしている相手（受けないにした順）。本人だけに返す。[{"other", "at"}]"""
    with _connect(db_path) as con:
        rows = con.execute("SELECT other_id, created_at FROM connection_marks WHERE subject_id=%s AND kind=%s "
                           "ORDER BY created_at, other_id", (me, MARK_BLOCKED)).fetchall()
    return [{"other": r[0], "at": r[1]} for r in rows]


def declined_offers(me: str, db_path: str = "pox.db") -> list[dict]:
    """me の申し出のうち、見送られてまだ効いているもの（申し出た側のマイページに「今回は見送られました」）。
    相手が見送ったときに「受けない」にしていれば、作り直した後も出し続ける（受けないの有無で見え方を変えない。指示書109 §4-3）。"""
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, to_subject, responded_at FROM connection_requests "
            "WHERE status='declined' AND from_subject=%s ORDER BY responded_at DESC", (me,)).fetchall()
        blockers = [r[0] for r in con.execute(
            "SELECT subject_id FROM connection_marks WHERE other_id=%s AND kind=%s", (me, MARK_BLOCKED)).fetchall()]
    seen, out = set(), []
    for d in _effective_declines(rows, db_path=db_path):
        if d["to"] not in seen:
            seen.add(d["to"])
            out.append({"to": d["to"], "at": d["at"]})
    for x in blockers:
        if x in seen:
            continue
        f = _Facts(me, x, db_path)
        if f.view(me) == "declined_out" and not f.decline:
            kind, at = f.origin(x)
            seen.add(x)
            out.append({"to": x, "at": at})
    return out


def _declined_counterparts(subject_id: str, db_path: str = "pox.db") -> set:
    """§3 の決まりが効いている相手（見送り・終わり・受けない。どちら向きでも）。照合の結果から外し続ける。"""
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, to_subject, responded_at FROM connection_requests "
            "WHERE status='declined' AND (from_subject=%s OR to_subject=%s)", (subject_id, subject_id)).fetchall()
        marked = con.execute("SELECT subject_id, other_id FROM connection_marks WHERE subject_id=%s OR other_id=%s",
                             (subject_id, subject_id)).fetchall()
    out = {d["to"] if d["from"] == subject_id else d["from"] for d in _effective_declines(rows, db_path=db_path)}
    for x, y in marked:
        other = y if x == subject_id else x
        if other not in out and restricted_pair(subject_id, other, db_path):
            out.add(other)
    return out


def restricted_counterparts(subject_id: str, db_path: str = "pox.db") -> set:
    return _declined_counterparts(subject_id, db_path=db_path)


def _state_from(me, other, f, db_path):
    if f.active:
        return "connected"
    with _connect(db_path) as con:
        out = con.execute("SELECT 1 FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
                          "AND status='pending'", (me, other)).fetchone()
        inc = con.execute("SELECT 1 FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
                          "AND status='pending'", (other, me)).fetchone()
    if out:
        return "pending_out"
    if inc:
        return "pending_in"
    return f.view(me) or "none"


def connection_state(me: str, other: str, db_path: str = "pox.db") -> str:
    """me から見た other との状態: connected / pending_out / pending_in / declined_out / declined_in /
    closed_in / closed_out / none（画面の出し分け用）。declined_out＝自分の申し出が見送られた・declined_in＝相手の申し出を
    見送った（どちらも、どちらかが新しい版を作るまで。指示書63 段階1 §4-3）。closed_in＝相手が接続を終えた（作り直すまで
    申請できない）・closed_out＝自分が接続を終えた（申請はいつでもできる）（指示書109 §3）。相手が「受けない」にしていれば、
    その前の見送り・終わりがまだ効いているのと同じ値（§4-3）。"""
    return _state_from(me, other, _Facts(me, other, db_path), db_path)


def pending_directions(me: str, other: str, db_path: str = "pox.db") -> tuple:
    """(me→other の申請があるか, other→me の申請があるか)。読むだけ。申請か承認かを分けるのに使う（指示書106 §2・§3。
    二人とも承認して成立していない組は (True, True)）。"""
    with _connect(db_path) as con:
        rows = con.execute("SELECT DISTINCT from_subject FROM connection_requests WHERE status='pending' AND "
                           "((from_subject=%s AND to_subject=%s) OR (from_subject=%s AND to_subject=%s))",
                           (me, other, other, me)).fetchall()
    froms = {r[0] for r in rows}
    return me in froms, other in froms


def is_connected(a: str, b: str, db_path: str = "pox.db") -> bool:
    """成立していて終了していない接続があるか（DM の可否に使う。指示書55 §0-10）。"""
    return _active_established(a, b, db_path=db_path)


def received_offers(me: str, db_path: str = "pox.db") -> list[dict]:
    """me 宛ての申し出（pending）と、その文。**受けた本人だけ**に返す（第三者・公開 API には出さない）。"""
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, offer_message, created_at FROM connection_requests "
            "WHERE to_subject=%s AND status='pending' ORDER BY created_at ASC", (me,),
        ).fetchall()
    return [{"from": r[0], "message": r[1] or "", "at": r[2]} for r in rows]


def offer_messages_from(from_id: str, to_id: str, statuses=("pending",), db_path: str = "pox.db") -> list[dict]:
    """from_id から to_id への申し出の文（指示書74 §3: やり取りの先頭に出す）。当事者の二人だけに返す。"""
    marks = ",".join(["%s"] * len(statuses))
    with _connect(db_path) as con:
        rows = con.execute(
            f"SELECT offer_message, created_at FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
            f"AND status IN ({marks}) AND offer_message IS NOT NULL AND offer_message <> '' ORDER BY created_at ASC",
            (from_id, to_id, *statuses)).fetchall()
    return [{"message": r[0], "at": r[1]} for r in rows]


def offer_messages_between(a: str, b: str, db_path: str = "pox.db") -> list[dict]:
    """成立済みの 2 人の申し出の文（会話の冒頭に残す分）。送った本人が取り消したものは含まない。"""
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, to_subject, offer_message, created_at FROM connection_requests "
            "WHERE status='established' AND offer_message IS NOT NULL AND offer_message <> '' "
            "AND ((from_subject=%s AND to_subject=%s) OR (from_subject=%s AND to_subject=%s)) "
            "ORDER BY created_at ASC", (a, b, b, a),
        ).fetchall()
    return [{"from": r[0], "to": r[1], "message": r[2], "at": r[3]} for r in rows]


def retract_offer_message(from_id: str, to_id: str, db_path: str = "pox.db") -> bool:
    """送った本人が、自分の申し出の文を取り消す（成立後の会話の冒頭からも消える）。"""
    with _connect(db_path) as con:
        cur = con.execute(
            "UPDATE connection_requests SET offer_message=NULL "
            "WHERE from_subject=%s AND to_subject=%s AND offer_message IS NOT NULL",
            (from_id, to_id),
        )
        return (cur.rowcount or 0) > 0


# ── 導出（イベント列 → vessel 形）───────────────────────────────────────────

def _derive_from_events(db_path: str = "pox.db") -> dict:
    """connection.* イベントを vessel 形へ導出。vessel_id -> いまの（最後の）期間の vessel dict。"""
    return {vid: ps[-1] for vid, ps in _derive_periods(db_path=db_path).items()}


def _derive_periods(db_path: str = "pox.db") -> dict:
    """connection.* イベントを vessel 形へ導出。vessel_id -> [期間ごとの vessel（成立の順）]（指示書109 §2-4）。
    同じ二人がもう一度つながっても、前の成立と終わりを上書きしない。終えた人（by）は vessel に入れない。"""
    out: dict[str, list] = {}
    for e in le.get_events(db_path=db_path):
        t = e["type"]
        if t not in ("connection.established", "connection.closed"):
            continue
        p = e["payload"]
        a, b = p["a"], p["b"]
        vid = _vessel_id(a, b)
        if t == "connection.established":
            founder = p.get("initiator") or a
            joiner = b if founder == a else a
            appr = p.get("approved_at") or {}
            approvals = [
                {"from": a, "to": b, "at": appr.get(a, "")},
                {"from": b, "to": a, "at": appr.get(b, "")},
            ]
            opened_candidates = [x for x in appr.values() if x] or [e["at"]]
            n = len(out.get(vid) or []) + 1          # 何回目の成立か（1 回目の join_id は前のまま）
            vessel = {
                "schema_version": "1.0",
                "vessel_id": vid,
                "founder": founder,
                "is_connected": True,
                "membership_count": 2,
                "joins": [{
                    "join_id": "j_" + vid[2:12] + ("" if n == 1 else f"_{n}"),
                    "joiner": joiner,
                    "opened_at": min(opened_candidates),
                    "approvals": approvals,
                    "established_at": e["at"],
                    "terminal_state": "active",
                    "closed_at": None,     # §4-6: 成立では閉じない
                    "contributions": p.get("contributions") or [],
                }],
            }
            # timeline 用スナップショット結合（指示書12）: 新形は payload["snapshots"]、
            # 旧形（是正前）は a_ref/b_ref に snapshot_id が入っていたのでそこから拾う。
            snaps = p.get("snapshots")
            if not snaps:
                snaps = {k: v for k, v in (
                    (a, (p.get("a_ref") or {}).get("profile_snapshot_hash")),
                    (b, (p.get("b_ref") or {}).get("profile_snapshot_hash")),
                ) if v}
            if snaps:
                vessel["snapshots"] = snaps
            vessel["grounded"] = _is_grounded(p)     # §1-4: 根拠あり/なしを識別可能に
            # 根拠の参照（ハッシュのみ）。軌跡が「どの目的の接続か」を解くのに使う（指示書57）。
            vessel["refs"] = {a: p.get("a_ref") or {}, b: p.get("b_ref") or {}}
            out.setdefault(vid, []).append(vessel)
        elif t == "connection.closed":
            v = (out.get(vid) or [None])[-1]
            if v and v["joins"][0]["closed_at"] is None:
                j = v["joins"][0]
                j["terminal_state"] = "dissolved"
                j["closed_at"] = e["at"]
    return out


def _pending_from_requests(db_path: str = "pox.db") -> dict:
    """connection_requests（pending）を vessel 形（未成立）へ導出。"""
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, to_subject, created_at FROM connection_requests "
            "WHERE status='pending' ORDER BY created_at ASC"
        ).fetchall()
    by_vid: dict[str, list] = {}
    for frm, to, at in rows:
        by_vid.setdefault(_vessel_id(frm, to), []).append((frm, to, at))
    out: dict[str, dict] = {}
    for vid, reqs in by_vid.items():
        founder = reqs[0][0]                       # 最先の申請者
        other = reqs[0][1]
        approvals = [{"from": f, "to": t, "at": at} for (f, t, at) in reqs]
        out[vid] = {
            "schema_version": "1.0",
            "vessel_id": vid,
            "founder": founder,
            "is_connected": False,
            "membership_count": 1,
            "joins": [{
                "join_id": "j_" + vid[2:12],
                "joiner": other,
                "opened_at": reqs[0][2],
                "approvals": approvals,
                "established_at": None,
                "terminal_state": "active",
                "closed_at": None,
                "contributions": [{"actor": founder, "role": "founded"}],
            }],
        }
    return out


def _legacy_vessels(db_path: str = "pox.db") -> dict:
    """移行前の旧 vessels 行を読み取り専用で返す（書き込みはしない・§3-4）。"""
    try:
        with _connect(db_path) as con:
            rows = con.execute("SELECT vessel_json FROM vessels").fetchall()
        return {v["vessel_id"]: v for v in (json.loads(r[0]) for r in rows)}
    except Exception:  # noqa: BLE001
        return {}


def _active_established(a: str, b: str, db_path: str = "pox.db") -> bool:
    vid = _vessel_id(a, b)
    v = _derive_from_events(db_path=db_path).get(vid)
    return bool(v and v["is_connected"] and v["joins"][0]["closed_at"] is None)


def load_all_vessels(db_path: str = "pox.db") -> list[dict]:
    """全 vessel を vessel_id 順で返す（イベント導出 ＋ 未成立の申請 ＋ 旧行フォールバック）。
    指示書109 §2-4: 同じ二人の接続は期間ごとに 1 つ（成立の順）。最後の接続が終わった後の申請は、その後ろに並べる
    （前は終わった接続が申請を隠していた）。"""
    periods = _derive_periods(db_path=db_path)
    pending = _pending_from_requests(db_path=db_path)
    legacy = _legacy_vessels(db_path=db_path)
    out = []
    for vid in sorted(set(periods) | set(pending) | set(legacy)):
        ps = periods.get(vid)
        if ps:
            out += ps
            if ps[-1]["joins"][0]["closed_at"] is not None and vid in pending:
                out.append(pending[vid])
        elif vid in pending:
            out.append(pending[vid])
        else:
            out.append(legacy[vid])
    return out


def current_period(a, b, db_path="pox.db"):
    """二人のいまの（最後の）接続の期間の join（established_at・closed_at）か None。"""
    v = _derive_from_events(db_path=db_path).get(_vessel_id(a, b))
    return v["joins"][0] if v else None


def engaged_counterparts(subject_id: str, db_path: str = "pox.db") -> set:
    """subject_id と「既に接続済み（終了していない）」または「申し出中（どちら向きでも pending）」の相手。

    「照合の結果」は**まだ出会っていない相手**の面なので、これらを外すのに使う（指示書55 §4-1）。
    登録者一覧からは外さない。
    """
    out = set()
    for v in _derive_from_events(db_path=db_path).values():
        j = v["joins"][0]
        if j["closed_at"] is None:
            ids = {a["from"] for a in j["approvals"]} | {a["to"] for a in j["approvals"]}
            if subject_id in ids:
                out |= ids
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, to_subject FROM connection_requests "
            "WHERE status='pending' AND (from_subject=%s OR to_subject=%s)",
            (subject_id, subject_id),
        ).fetchall()
    for frm, to in rows:
        out |= {frm, to}
    out |= _declined_counterparts(subject_id, db_path=db_path)   # 見送り（指示書63 段階1 §4-3）
    out.discard(subject_id)
    return out


def engaged_by_purpose(subject_id: str, db_path: str = "pox.db"):
    """照合の結果から外す相手を目的ごとに返す（指示書57 受理時の推奨 #4）。

    戻り値: (全部の目的から外す相手 set, {相手: 自分が申し出中の purpose_id の set})
      - 全部から外す: 接続済み（終了していない）／相手から申し出が来ている／目的を指定しない申し出（v4）／
        見送りが効いている相手（どちら向きでも。指示書63 段階1）
      - 目的ごと: 自分がその目的で申し出中の相手は、**その目的のグループからだけ**外す
    """
    blocked = set()
    for v in _derive_from_events(db_path=db_path).values():
        j = v["joins"][0]
        if j["closed_at"] is None:
            ids = {a["from"] for a in j["approvals"]} | {a["to"] for a in j["approvals"]}
            if subject_id in ids:
                blocked |= ids
    out_by = {}
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT from_subject, to_subject, purpose_id FROM connection_requests "
            "WHERE status='pending' AND (from_subject=%s OR to_subject=%s)",
            (subject_id, subject_id),
        ).fetchall()
    for frm, to, pid in rows:
        if to == subject_id:
            blocked.add(frm)                       # 相手から来ている申し出は承認の面で扱う
        elif pid:
            out_by.setdefault(to, set()).add(pid)
        else:
            blocked.add(to)
    # 見送りが効いている相手は、どちら向きでも全部の目的から外し続ける（指示書63 段階1 §4-3。#129 の規則に足すだけ）
    blocked |= _declined_counterparts(subject_id, db_path=db_path)
    blocked.discard(subject_id)
    return blocked, out_by


def request_refs(from_id: str, to_id: str, db_path: str = "pox.db"):
    """from → to の申し出（pending か成立済みのうち最新）に保存した目的と版の参照（指示書57）。無ければ None。"""
    with _connect(db_path) as con:
        r = con.execute(
            "SELECT purpose_id, necessity_ref, offer_ref FROM connection_requests "
            "WHERE from_subject=%s AND to_subject=%s AND status IN ('pending','established') "
            "ORDER BY created_at DESC LIMIT 1", (from_id, to_id),
        ).fetchone()
    if not r:
        return None
    return {"purpose_id": r[0], "necessity_ref": r[1], "offer_ref": r[2]}
