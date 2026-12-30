"""接続の説明 — 段階1 の本番の側（指示書68 §2〜§6）。フラグ・許可リスト・鍵付きのハッシュ・固定のデータ・保存。

- フラグ `POX_EXPLANATION`: off（既定）／allowlist／on。知らない値は off（閉じる側に倒す）
- 許可リスト `POX_EXPLANATION_ALLOWLIST`: 「a+b,c+d」。a・b は subject_id か @ハンドル。どちら向きでも、その組の二人の間だけ
  空・形の違う組・解決できないハンドルは、その組を誰にも出さない（閉じる側に倒す）
- 鍵 `POX_EXPLANATION_DIGEST_KEY`（32 バイト以上）: render_digest＝HMAC-SHA256(鍵, その人が見た表示の HTML)
  記録ごとに鍵の識別子（鍵で固定の文字列の HMAC を取った先頭 8 桁）を添える。古い記録は `POX_EXPLANATION_DIGEST_KEY_PREV` で確かめる
  鍵はコードにもログにも出さない。開発（POX_DEBUG=1）だけ固定の開発用の鍵
- 説明の向きのレコード（誰の目的 × 誰の文）は本体の DB の表 explanation_directions に置く（§1-2・KAORU 2026-11-10）
  段階1 は運営用の取り込みのルート（POST /ops/explanations/import）で入れる。段階2 で生成した説明も同じ表に入れる
  取り込みでは、スキーマと機械の確かめに落ちた向き・人が解決できない向きを保存しない。同じ向き・同じ as-of は上書き
  画面では、向き 2 つから見る人 × 相手のカードを組み立てる。本人たちの文はリポジトリに入れない
- 保存（本体の DB。台帳には書かない）: 申請に添えた表示・承認の時に二人が見た表示のハッシュ・補足
  取り下げ・見送りで、保存した表示を消す。見送りの補足は、申請した人に届けた後に消す

数値（g・gate・スコア）・生テキスト・根拠は扱わない。
"""
import hashlib
import hmac
import json
import re
import os
import unicodedata
import uuid
from datetime import datetime, timezone

from db_connect import get_connection, is_postgres

import explanation as X

MODES = ("off", "allowlist", "on")
KEY_ENV, KEY_PREV_ENV = "POX_EXPLANATION_DIGEST_KEY", "POX_EXPLANATION_DIGEST_KEY_PREV"
KEY_MIN_BYTES = 32
_DEV_KEY = b"pox-dev-only-explanation-digest-key-0000"        # 開発（POX_DEBUG=1）だけ。本番では使わない
_KEY_ID_LABEL = b"pox-explanation-key-id"
FILE_FORMAT = "pox-explanation-directions-v1"
SUPPLEMENT_MAX = 400
SUPPLEMENT_KINDS = ("self", "approve", "decline")
EXCHANGE_MAX = 400                                         # 承認までのやり取り（指示書74 §3）: 1 通の字数
EXCHANGE_PER_PERSON = 10                                   # 1 つの申請で、1 人が書ける数（報告74 の確認 3）


def _now():
    return datetime.now(timezone.utc).isoformat()


def _debug():
    return os.environ.get("POX_DEBUG", "0") == "1"


# ── フラグ ───────────────────────────────────────────────────────────────────────
def mode():
    v = (os.environ.get("POX_EXPLANATION") or "off").strip().lower()
    return v if v in MODES else "off"


# ── 鍵付きのハッシュ（§4）───────────────────────────────────────────────────────────
class KeyMissing(RuntimeError):
    pass


def _env_key(name):
    raw = (os.environ.get(name) or "").encode("utf-8")
    return raw if len(raw) >= KEY_MIN_BYTES else None


def digest_key():
    k = _env_key(KEY_ENV)
    if k:
        return k
    if _debug():
        return _DEV_KEY
    raise KeyMissing(f"{KEY_ENV} が未設定か短すぎます（{KEY_MIN_BYTES} バイト以上）")


def key_id(key):
    """鍵の識別子: 鍵で固定の文字列の HMAC を取った先頭 8 桁（鍵そのものは分からない）。"""
    return hmac.new(key, _KEY_ID_LABEL, hashlib.sha256).hexdigest()[:8]


def render_digest(html_text):
    """(render_digest, digest_key_id)。"""
    k = digest_key()
    return hmac.new(k, html_text.encode("utf-8"), hashlib.sha256).hexdigest(), key_id(k)


def verify_digest(html_text, digest, kid):
    """保存した表示が、記録のハッシュと合うか（いまの鍵か、ひとつ前の鍵で）。"""
    keys = [k for k in (_env_key(KEY_ENV), _env_key(KEY_PREV_ENV)) if k] + ([_DEV_KEY] if _debug() else [])
    for k in keys:
        if key_id(k) == kid:
            want = hmac.new(k, html_text.encode("utf-8"), hashlib.sha256).hexdigest()
            return hmac.compare_digest(want, digest or "")
    return False


def startup_check():
    """起動のときに呼ぶ。allowlist・on で鍵が無ければ、本番は起動しない（§7-9）。ログに出すのは設定の有無だけ。"""
    m = mode()
    has_key = _env_key(KEY_ENV) is not None
    if m in ("allowlist", "on") and not has_key and not _debug():
        raise SystemExit(f"[FATAL] POX_EXPLANATION={m} ですが {KEY_ENV} が未設定か短すぎます（{KEY_MIN_BYTES} バイト以上）。"
                         "Render の環境変数に設定してください（開発時のみ POX_DEBUG=1 で開発用の鍵を使います）。")
    return {"mode": m, "key": "設定あり" if has_key else "なし",
            "key_prev": "設定あり" if _env_key(KEY_PREV_ENV) else "なし"}


# ── 許可リスト（§6）────────────────────────────────────────────────────────────────
def _resolve_subject(token, db_path):
    t = (token or "").strip()
    if not t:
        return None
    if t.startswith("@"):
        import handles
        return handles.subject_for(t, db_path=db_path)
    return t


def allowlist(db_path="pox.db"):
    """許可された組（frozenset の集合）。形の違う組・解決できない組は入れない（閉じる側に倒す）。"""
    out = set()
    for pair in (os.environ.get("POX_EXPLANATION_ALLOWLIST") or "").split(","):
        parts = [p.strip() for p in pair.split("+")]
        if len(parts) != 2 or not all(parts):
            continue
        a, b = (_resolve_subject(p, db_path) for p in parts)
        if a and b and a != b:
            out.add(frozenset((a, b)))
    return out


def enabled_for(a, b, db_path="pox.db"):
    m = mode()
    if m == "off" or not a or not b or a == b:
        return False
    if m == "on":
        return True
    return frozenset((a, b)) in allowlist(db_path)


# ── 説明の向きのレコード（§1-2。本体の DB）と取り込み（§5-2 案 B）──────────────────────────────────
def parse_import(doc):
    """取り込む JSON → ([(need_label, offer_label, direction)], {label: subject}, {label: has_purposes})。
    形は 2 つ受け付ける: 向きのレコード（format=pox-explanation-directions-v1）と、カードの一覧（cards）。"""
    if not isinstance(doc, dict):
        raise ValueError("JSON のオブジェクトではない")
    people = doc.get("people") or {}
    subj = {k: (v or {}).get("subject") for k, v in people.items()}
    hp = {k: bool((v or {}).get("has_purposes", True)) for k, v in people.items()}
    dirs = []
    if doc.get("format") == FILE_FORMAT:
        for d in doc.get("directions") or []:
            dirs.append((d.get("need"), d.get("offer"), {k: d.get(k) for k in X.DIRECTION_FIELDS}))
    for c in doc.get("cards") or []:                  # カードの形（見る人 × 相手）は、向き 2 つに分ける
        try:
            fwd, rev = X.split_card(c["card"])
        except Exception:  # noqa: BLE001 — 分けられないカードは、両方の向きを「スキーマに通らない」にする
            fwd = rev = None
        dirs += [(c.get("viewer"), c.get("target"), fwd), (c.get("target"), c.get("viewer"), rev)]
        if isinstance(c.get("card"), dict):
            hp.setdefault(c.get("target"), bool(c["card"].get("target_has_purposes", True)))
    return dirs, subj, hp


def as_of_digest(direction):
    s = json.dumps(direction.get("as_of") or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def check_direction(direction, names=()):
    """向き 1 つにスキーマと機械の確かめを当てる。戻り値: 落ちた理由の種類（通れば None）。文は返さない。"""
    if not isinstance(direction, dict):
        return "スキーマに通らない"
    try:
        card = X.assemble(direction, None, True)
        ok, _why = X.validate(card)
    except Exception:  # noqa: BLE001
        return "スキーマに通らない"
    if not ok:
        return "スキーマに通らない"
    _checked, problems = X.check(card, names=names)
    if problems:
        return "機械の確かめに落ちた"
    return None


def import_doc(doc, db_path="pox.db", names_of=None, subject_exists=None, bind_of=None):
    """取り込み（§5-2 案 B）。通った向きだけを保存する（同じ向き・同じ as-of は上書き）。
    戻り値は件数と、向きごとの通過の可否だけ（文・ラベル・subject は返さない）。names_of(subject) は呼び方（① に名前が無いかの確かめ用）。
    subject_exists(subject) を渡すと、実在しない subject の向きは保存しない（指示書69 順3 の確認 4）。
    bind_of(subject, direction) → (結びついた目的の数, 説明のある目的の数) を渡すと、必要の側の版との結びつきを数えて返す。"""
    raw, subj, hp = parse_import(doc)
    results, saved = [], 0
    seen = set()
    for i, (need, offer, d) in enumerate(raw):
        a = _resolve_subject(subj.get(need) or "", db_path) if need in subj else None
        b = _resolve_subject(subj.get(offer) or "", db_path) if offer in subj else None
        if not a or not b or a == b:
            results.append({"index": i, "ok": False, "why": "人が解決できない"})
            continue
        if subject_exists is not None and not (subject_exists(a) and subject_exists(b)):
            results.append({"index": i, "ok": False, "why": "subject が存在しない"})
            continue
        if (a, b) in seen:
            results.append({"index": i, "ok": True, "why": "同じ向きの重なり（1 つとして保存）"})
            continue
        names = tuple(n for n in ((names_of(a), names_of(b)) if names_of else ()) if n)
        why = check_direction(d, names=names)
        if why:
            results.append({"index": i, "ok": False, "why": why})
            continue
        save_direction(a, b, d, need_has_purposes=hp.get(need, True), source="import", db_path=db_path)
        seen.add((a, b))
        saved += 1
        item = {"index": i, "ok": True}
        if bind_of is not None:
            k, n = bind_of(a, d)
            item["bound"] = f"{k}/{n}"                     # 必要の側の目的が、本人の必要像の版（c4）に結びついた数
        results.append(item)
    return {"received": len(raw), "saved": saved, "dropped": sum(1 for r in results if not r["ok"]), "directions": results}


def save_direction(need_subject, offer_subject, direction, need_has_purposes=True, source="import", db_path="pox.db"):
    body = json.dumps({k: direction.get(k) for k in X.DIRECTION_FIELDS}, ensure_ascii=False, sort_keys=True)
    now = _now()
    with _connect(db_path) as con:
        con.execute("INSERT INTO explanation_directions (need_subject, offer_subject, as_of_digest, direction_json, "
                    "need_has_purposes, source, created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (need_subject, offer_subject, as_of_digest) DO UPDATE SET "
                    "direction_json=EXCLUDED.direction_json, need_has_purposes=EXCLUDED.need_has_purposes, "
                    "source=EXCLUDED.source, updated_at=EXCLUDED.updated_at",
                    (need_subject, offer_subject, as_of_digest(direction), body, 1 if need_has_purposes else 0,
                     source, now, now))


def _latest_direction(con, need_subject, offer_subject, source="import"):
    """その向きの最も新しく入れたレコード（既定は取り込み分だけ。生成した分は generated_direction で引く）。"""
    r = con.execute("SELECT direction_json, need_has_purposes FROM explanation_directions "
                    "WHERE need_subject=%s AND offer_subject=%s AND source=%s ORDER BY updated_at DESC, created_at DESC",
                    (need_subject, offer_subject, source)).fetchone()
    return (json.loads(r[0]), bool(r[1])) if r else (None, None)


def imported_direction(need_subject, offer_subject, db_path="pox.db"):
    with _connect(db_path) as con:
        return _latest_direction(con, need_subject, offer_subject)


# ── 生成した向き（指示書69 §3）────────────────────────────────────────────────────────
def save_generated(need_subject, offer_subject, direction, gen_key, version_key, meta, need_has_purposes=True,
                   db_path="pox.db"):
    """生成した向きを保存する（同じ向き・同じ as-of は上書き。版を上げて作り直したときは、古いものが置き換わる）。"""
    body = json.dumps({k: direction.get(k) for k in X.DIRECTION_FIELDS}, ensure_ascii=False, sort_keys=True)
    now = _now()
    with _connect(db_path) as con:
        con.execute("INSERT INTO explanation_directions (need_subject, offer_subject, as_of_digest, direction_json, "
                    "need_has_purposes, source, created_at, updated_at, gen_key, version_key, superseded, meta_json) "
                    "VALUES (%s, %s, %s, %s, %s, 'generated', %s, %s, %s, %s, 0, %s) "
                    "ON CONFLICT (need_subject, offer_subject, as_of_digest) DO UPDATE SET "
                    "direction_json=EXCLUDED.direction_json, need_has_purposes=EXCLUDED.need_has_purposes, "
                    "source=EXCLUDED.source, updated_at=EXCLUDED.updated_at, gen_key=EXCLUDED.gen_key, "
                    "version_key=EXCLUDED.version_key, superseded=0, meta_json=EXCLUDED.meta_json",
                    (need_subject, offer_subject, as_of_digest(direction), body, 1 if need_has_purposes else 0, now, now,
                     gen_key, version_key, json.dumps(meta, ensure_ascii=False, sort_keys=True)))


def delete_older_generated(need_subject, offer_subject, keep_as_of_digest, db_path="pox.db"):
    """その向きの、生成した説明（source='generated'）のうち、いまの as-of（keep_as_of_digest）でないものを消す（指示書102 §2-7・
    explain-v18 だけが呼ぶ）。同じ as-of の行は保存で上書き済み（前の版のものも置き換わる）。申請・承認の写し
    （explanation_renders）・取り込んだ説明（source が generated でないもの）には触らない。消した数を返す。"""
    with _connect(db_path) as con:
        n = con.execute("SELECT COUNT(*) FROM explanation_directions WHERE need_subject=%s AND offer_subject=%s "
                        "AND source='generated' AND as_of_digest<>%s", (need_subject, offer_subject, keep_as_of_digest)).fetchone()[0]
        con.execute("DELETE FROM explanation_directions WHERE need_subject=%s AND offer_subject=%s AND source='generated' "
                    "AND as_of_digest<>%s", (need_subject, offer_subject, keep_as_of_digest))
    return int(n)


def generated_direction(need_subject, offer_subject, as_of_dg, db_path="pox.db"):
    """その向きの、いまの as-of の生成したレコード。{"direction", "gen_key", "version_key", "superseded", "meta"} か None。"""
    with _connect(db_path) as con:
        r = con.execute("SELECT direction_json, gen_key, version_key, superseded, meta_json, need_has_purposes "
                        "FROM explanation_directions WHERE need_subject=%s AND offer_subject=%s AND as_of_digest=%s "
                        "AND source='generated'", (need_subject, offer_subject, as_of_dg)).fetchone()
    if not r:
        return None
    return {"direction": json.loads(r[0]), "gen_key": r[1], "version_key": r[2], "superseded": bool(r[3]),
            "meta": json.loads(r[4]) if r[4] else {}, "need_has_purposes": bool(r[5])}


def has_gen_key(gen_key, db_path="pox.db"):
    with _connect(db_path) as con:
        return con.execute("SELECT 1 FROM explanation_directions WHERE gen_key=%s AND superseded=0",
                           (gen_key,)).fetchone() is not None


def mark_superseded(current_version_key, db_path="pox.db"):
    """プロンプト・モデルの版を上げたとき: 古い版で作った説明に印をつけるだけ（全体を作り直さない）。印の数を返す。"""
    # 説明の生成の流れ（指示書81）の向き（版の鍵が p81: で始まる）は、ここでは触らない（版が合うものだけを出すので、印は要らない）
    with _connect(db_path) as con:
        n = con.execute("SELECT COUNT(*) FROM explanation_directions WHERE source='generated' AND superseded=0 "
                        "AND version_key<>%s AND version_key NOT LIKE 'p81:%%'", (current_version_key,)).fetchone()[0]
        con.execute("UPDATE explanation_directions SET superseded=1 WHERE source='generated' AND version_key<>%s "
                    "AND version_key NOT LIKE 'p81:%%'", (current_version_key,))
    return n


# ── 1 日の生成の上限（指示書69 §3）──────────────────────────────────────────────────────
DAILY_LIMIT_ENV = "POX_EXPLANATION_DAILY_LIMIT"
DAILY_LIMIT_DEFAULT = 50


def daily_limit():
    try:
        return max(0, int(os.environ.get(DAILY_LIMIT_ENV) or DAILY_LIMIT_DEFAULT))
    except ValueError:
        return DAILY_LIMIT_DEFAULT


def _today():
    return datetime.now(timezone.utc).date().isoformat()


def used_today(db_path="pox.db"):
    with _connect(db_path) as con:
        return con.execute("SELECT COUNT(*) FROM explanation_generation_log WHERE day=%s", (_today(),)).fetchone()[0]


def budget_left(db_path="pox.db"):
    return max(0, daily_limit() - used_today(db_path))


def log_generation(need_subject, offer_subject, gen_key, outcome, db_path="pox.db"):
    """生成を 1 回数える（成否によらず。上限はこの数で見る）。outcome は show_reason か "explained"。文は残さない。"""
    with _connect(db_path) as con:
        con.execute("INSERT INTO explanation_generation_log (id, day, need_subject, offer_subject, gen_key, outcome, "
                    "created_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (f"eg_{uuid.uuid4().hex[:16]}", _today(), need_subject, offer_subject, gen_key, outcome, _now()))


def status(db_path="pox.db"):
    """起動のログ用: 向きのレコードの数だけ（文は出さない）。"""
    with _connect(db_path) as con:
        return {"directions": con.execute("SELECT COUNT(*) FROM explanation_directions").fetchone()[0]}


def card_for(viewer, target, db_path="pox.db", direction_of=None):
    """見る人 × 相手のカード（フラグ・許可リストを通ったときだけ）。無ければ None。
    direction_of(need, offer) → (向き, need_has_purposes) を渡せば、それで向きを引く（生成のバックエンドが動いているとき）。
    渡さなければ、取り込み分だけ（POX_EXPLANATION_BACKEND=off と同じ）。"""
    if not enabled_for(viewer, target, db_path):
        return None
    if direction_of is None:
        with _connect(db_path) as con:
            fwd, _ = _latest_direction(con, viewer, target)
            rev, rev_hp = _latest_direction(con, target, viewer)
    else:
        fwd, _ = direction_of(viewer, target)
        rev, rev_hp = direction_of(target, viewer)
    if not fwd and not rev:
        return None
    return X.assemble(fwd, rev, True if rev_hp is None else rev_hp)


def partners_of(viewer, db_path="pox.db", include_generated=False):
    """見る人と説明のある相手（どちらかの向きのレコードがある相手）。並びは取り込んだ順（中立）。"""
    if mode() == "off":
        return []
    with _connect(db_path) as con:
        rows = con.execute("SELECT need_subject, offer_subject, MIN(created_at) AS first FROM explanation_directions "
                           "WHERE (need_subject=%s OR offer_subject=%s) AND (source='import' OR %s=1) "
                           "GROUP BY need_subject, offer_subject ORDER BY first, need_subject, offer_subject",
                           (viewer, viewer, 1 if include_generated else 0)).fetchall()
    out = []
    for a, b, _first in rows:
        other = b if a == viewer else a
        if other not in out and enabled_for(viewer, other, db_path):
            out.append(other)
    return out


# ── 保存（§2-3・§2-4・§3・§4。本体の DB。台帳には書かない）──────────────────────────────────
_DDL = [
    """CREATE TABLE IF NOT EXISTS explanation_directions (
        need_subject      TEXT NOT NULL,
        offer_subject     TEXT NOT NULL,
        as_of_digest      TEXT NOT NULL,
        direction_json    TEXT NOT NULL,
        need_has_purposes INTEGER NOT NULL DEFAULT 1,
        source            TEXT NOT NULL,
        created_at        TEXT NOT NULL,
        updated_at        TEXT NOT NULL,
        gen_key           TEXT,
        version_key       TEXT,
        superseded        INTEGER NOT NULL DEFAULT 0,
        meta_json         TEXT,
        PRIMARY KEY (need_subject, offer_subject, as_of_digest)
    )""",
    """CREATE TABLE IF NOT EXISTS explanation_generation_log (
        id            TEXT PRIMARY KEY,
        day           TEXT NOT NULL,
        need_subject  TEXT NOT NULL,
        offer_subject TEXT NOT NULL,
        gen_key       TEXT NOT NULL,
        outcome       TEXT NOT NULL,
        created_at    TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS explanation_renders (
        id               TEXT PRIMARY KEY,
        from_subject     TEXT NOT NULL,
        to_subject       TEXT NOT NULL,
        symbolic_html    TEXT NOT NULL,
        viewer_html      TEXT NOT NULL,
        card_digest      TEXT NOT NULL,
        viewer_digest    TEXT NOT NULL,
        viewer_key_id    TEXT NOT NULL,
        recipient_digest TEXT,
        recipient_key_id TEXT,
        pair_digest      TEXT,
        status           TEXT NOT NULL,
        created_at       TEXT NOT NULL,
        approved_at      TEXT,
        card_as_of       TEXT,
        card_json        TEXT,
        agreed_event_hash TEXT,
        applicant_private INTEGER NOT NULL DEFAULT 0,
        recipient_private INTEGER NOT NULL DEFAULT 0,
        deleted_at       TEXT,
        a1_json          TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS explanation_settings (
        subject_id    TEXT PRIMARY KEY,
        bound_allowed INTEGER NOT NULL DEFAULT 0,
        bound_version INTEGER NOT NULL DEFAULT 0,
        updated_at    TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS purpose_kinds (
        subject_id TEXT NOT NULL,
        purpose_id TEXT NOT NULL,
        kind       TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (subject_id, purpose_id)
    )""",
    """CREATE TABLE IF NOT EXISTS explanation_supplements (
        id           TEXT PRIMARY KEY,
        render_id    TEXT,
        from_subject TEXT NOT NULL,
        to_subject   TEXT NOT NULL,
        kind         TEXT NOT NULL,
        text         TEXT NOT NULL,
        created_at   TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS explanation_exchanges (
        id           TEXT PRIMARY KEY,
        render_id    TEXT NOT NULL,
        from_subject TEXT NOT NULL,
        to_subject   TEXT NOT NULL,
        text         TEXT NOT NULL,
        created_at   TEXT NOT NULL,
        read_at      TEXT
    )""",
]


RENDER_ADDED_COLUMNS = (("card_as_of", "TEXT"), ("card_json", "TEXT"), ("agreed_event_hash", "TEXT"),
                        ("applicant_private", "INTEGER NOT NULL DEFAULT 0"),
                        ("recipient_private", "INTEGER NOT NULL DEFAULT 0"), ("deleted_at", "TEXT"), ("a1_json", "TEXT"))
GENERATED_COLUMNS = (("gen_key", "TEXT"), ("version_key", "TEXT"), ("superseded", "INTEGER NOT NULL DEFAULT 0"),
                     ("meta_json", "TEXT"))


def _connect(db_path="pox.db"):
    con = get_connection(db_path)
    if not is_postgres():
        for ddl in _DDL:
            con.execute(ddl)
        have = {r[1] for r in con.execute("PRAGMA table_info(explanation_directions)").fetchall()}
        for col, typ in GENERATED_COLUMNS:                 # 指示書69 で足した列（古い sqlite のファイルにも足す）
            if col not in have:
                con.execute(f"ALTER TABLE explanation_directions ADD COLUMN {col} {typ}")
        have_r = {r[1] for r in con.execute("PRAGMA table_info(explanation_renders)").fetchall()}
        for col, typ in RENDER_ADDED_COLUMNS:              # 指示書69 で足した列（古い sqlite のファイルにも足す）
            if col not in have_r:
                con.execute(f"ALTER TABLE explanation_renders ADD COLUMN {col} {typ}")
        con.commit()
    return con


_RENDER_COLS = ("id", "from_subject", "to_subject", "symbolic_html", "viewer_html", "card_digest", "viewer_digest",
                "viewer_key_id", "recipient_digest", "recipient_key_id", "pair_digest", "status", "created_at", "approved_at",
                "card_as_of", "card_json", "agreed_event_hash", "applicant_private", "recipient_private", "deleted_at",
                "a1_json")


def _row(r):
    return dict(zip(_RENDER_COLS, r)) if r else None


def clean_supplement(text):
    """補足の文（400 字まで）。長すぎれば ValueError。空なら None。"""
    t = (text or "").strip()
    if len(t) > SUPPLEMENT_MAX:
        raise ValueError(f"補足は {SUPPLEMENT_MAX} 字までです")
    return t or None


def save_offer_render(applicant, recipient, symbolic_html, viewer_html, card_digest, db_path="pox.db", card_as_of=None,
                      card=None, private=False):
    """申請に添えて、申請した人が読んだ表示をそのまま保存する（§2-3）。前の未承認の表示は置き換える。"""
    dg, kid = render_digest(viewer_html)
    rid = f"er_{uuid.uuid4().hex[:16]}"
    with _connect(db_path) as con:
        for (old,) in con.execute("SELECT id FROM explanation_renders WHERE from_subject=%s AND to_subject=%s "
                                  "AND status='pending'", (applicant, recipient)).fetchall():
            con.execute("DELETE FROM explanation_exchanges WHERE render_id=%s", (old,))   # 前の申請のやり取りも消す
        con.execute("DELETE FROM explanation_renders WHERE from_subject=%s AND to_subject=%s AND status='pending'",
                    (applicant, recipient))
        con.execute("INSERT INTO explanation_renders (id, from_subject, to_subject, symbolic_html, viewer_html, card_digest, "
                    "viewer_digest, viewer_key_id, recipient_digest, recipient_key_id, pair_digest, status, created_at, approved_at, "
                    "card_as_of, card_json, applicant_private) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL, NULL, NULL, 'pending', %s, NULL, %s, %s, %s)",
                    (rid, applicant, recipient, symbolic_html, viewer_html, card_digest, dg, kid, _now(),
                     json.dumps(card_as_of, ensure_ascii=False, sort_keys=True) if card_as_of else None,
                     json.dumps(card, ensure_ascii=False, sort_keys=True) if card else None, 1 if private else 0))
    return rid


def render_counts(pairs, db_path="pox.db"):
    """組（frozenset の集合）ごとの、保存した申請・承認の表示の数（状態ごと）。数だけ（運営の口 status。指示書85 §2-3：
    関係の名前を変えると pair_digest が変わるので、承認の記録が無いことを確かめる）。"""
    out = {"pending": 0, "approved": 0, "other": 0}
    with _connect(db_path) as con:
        for pair in pairs:
            a, b = sorted(pair)
            for (st,) in con.execute("SELECT status FROM explanation_renders WHERE (from_subject=%s AND to_subject=%s) "
                                     "OR (from_subject=%s AND to_subject=%s)", (a, b, b, a)).fetchall():
                out[st if st in ("pending", "approved") else "other"] += 1
    return out


def pending_render(applicant, recipient, db_path="pox.db"):
    with _connect(db_path) as con:
        r = con.execute(f"SELECT {', '.join(_RENDER_COLS)} FROM explanation_renders "
                        "WHERE from_subject=%s AND to_subject=%s AND status='pending' ORDER BY created_at DESC",
                        (applicant, recipient)).fetchone()
    return _row(r)


def approve_render(render_id, recipient_html, supplement=None, db_path="pox.db", private=False):
    """承認の時に、受けた人が見た表示のハッシュを添えて承認済みにする。補足があれば本人の言葉として保存する（§3）。"""
    dg, kid = render_digest(recipient_html)
    with _connect(db_path) as con:
        r = con.execute("SELECT from_subject, to_subject FROM explanation_renders WHERE id=%s", (render_id,)).fetchone()
        if not r:
            return False
        con.execute("UPDATE explanation_renders SET status='approved', recipient_digest=%s, recipient_key_id=%s, "
                    "approved_at=%s, recipient_private=%s WHERE id=%s", (dg, kid, _now(), 1 if private else 0, render_id))
        if supplement:
            con.execute("INSERT INTO explanation_supplements (id, render_id, from_subject, to_subject, kind, text, created_at) "
                        "VALUES (%s, %s, %s, %s, 'approve', %s, %s)",
                        (f"es_{uuid.uuid4().hex[:16]}", render_id, r[1], r[0], supplement, _now()))
    return True


def _ts(x):
    try:
        t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def approved_render(a, b, db_path="pox.db", since=None):
    """二人の間の承認済みの表示（どちら向きの申請でも）と、承認のときの補足。無ければ None。
    since（いまの接続が成立した時）を渡せば、それより前に承認した表示（前の接続のもの）は返さない（指示書109 §2-4）。"""
    with _connect(db_path) as con:
        r = con.execute(f"SELECT {', '.join(_RENDER_COLS)} FROM explanation_renders WHERE status='approved' AND "
                        "((from_subject=%s AND to_subject=%s) OR (from_subject=%s AND to_subject=%s)) "
                        "ORDER BY approved_at DESC", (a, b, b, a)).fetchone()
        row = _row(r)
        if not row:
            return None
        if since is not None and not (_ts(row.get("approved_at")) and _ts(since) and _ts(row["approved_at"]) >= _ts(since)):
            return None
        sup = con.execute("SELECT from_subject, text, created_at FROM explanation_supplements "
                          "WHERE render_id=%s AND kind='approve' ORDER BY created_at", (row["id"],)).fetchall()
    row["supplements"] = [{"from": s[0], "text": s[1], "at": s[2]} for s in sup]
    return row


def delete_pending(applicant, recipient, db_path="pox.db"):
    """取り下げ・見送りで、申請に添えた表示と、承認までのやり取りを消す（§4・指示書74 §3）。消した数。"""
    with _connect(db_path) as con:
        ids = [r[0] for r in con.execute("SELECT id FROM explanation_renders WHERE from_subject=%s AND to_subject=%s "
                                         "AND status='pending'", (applicant, recipient)).fetchall()]
        for rid in ids:
            con.execute("DELETE FROM explanation_supplements WHERE render_id=%s", (rid,))
            con.execute("DELETE FROM explanation_exchanges WHERE render_id=%s", (rid,))
            con.execute("DELETE FROM explanation_renders WHERE id=%s", (rid,))
    return len(ids)


def add_supplement(kind, from_subject, to_subject, text, render_id=None, db_path="pox.db"):
    if kind not in SUPPLEMENT_KINDS:
        raise ValueError("kind")
    sid = f"es_{uuid.uuid4().hex[:16]}"
    with _connect(db_path) as con:
        con.execute("INSERT INTO explanation_supplements (id, render_id, from_subject, to_subject, kind, text, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)", (sid, render_id, from_subject, to_subject, kind, text, _now()))
    return sid


def take_decline_notes(applicant, db_path="pox.db"):
    """見送りに添えられた補足を、申請した人に届ける（読んだら消す。§3「届けた後に残さない」）。"""
    with _connect(db_path) as con:
        rows = con.execute("SELECT id, from_subject, text, created_at FROM explanation_supplements "
                           "WHERE to_subject=%s AND kind='decline' ORDER BY created_at", (applicant,)).fetchall()
        for r in rows:
            con.execute("DELETE FROM explanation_supplements WHERE id=%s", (r[0],))
    return [{"from": r[1], "text": r[2], "at": r[3]} for r in rows]


# ── 承認までのやり取り（指示書74 §3）────────────────────────────────────────────────
# 申請に添えた表示（explanation_renders の行）ごと。申請中だけ書ける。見送り・取り下げで消す（delete_pending）。
# 承認されたら、承認時の説明と一緒に残す（読むだけ）。本文は台帳・pair_digest・render_digest・ログに入れない
_EX_ZW = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


def clean_exchange(text):
    """やり取りの 1 通: 前後の空白を除き、制御文字（改行は残す）・ゼロ幅文字を除く（報告74 の確認）。
    400 字を超えれば ValueError。空なら None。"""
    t = unicodedata.normalize("NFC", str(text or ""))
    t = "".join(ch for ch in t if ch == "\n" or unicodedata.category(ch) != "Cc")
    t = _EX_ZW.sub("", t).strip()
    if len(t) > EXCHANGE_MAX:
        raise ValueError(f"1 通は {EXCHANGE_MAX} 字までです")
    return t or None


def add_exchange(render_id, from_subject, to_subject, text, db_path="pox.db"):
    eid = f"ex_{uuid.uuid4().hex[:16]}"
    with _connect(db_path) as con:
        con.execute("INSERT INTO explanation_exchanges (id, render_id, from_subject, to_subject, text, created_at, read_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, NULL)", (eid, render_id, from_subject, to_subject, text, _now()))
    return eid


def exchange_items(render_id, db_path="pox.db"):
    with _connect(db_path) as con:
        rows = con.execute("SELECT from_subject, to_subject, text, created_at FROM explanation_exchanges WHERE render_id=%s "
                           "ORDER BY created_at, id", (render_id,)).fetchall()
    return [{"from": r[0], "to": r[1], "text": r[2], "at": r[3]} for r in rows]


def exchange_count(render_id, from_subject, db_path="pox.db"):
    with _connect(db_path) as con:
        return con.execute("SELECT COUNT(*) FROM explanation_exchanges WHERE render_id=%s AND from_subject=%s",
                           (render_id, from_subject)).fetchone()[0]


def mark_exchange_read(render_id, reader, db_path="pox.db"):
    with _connect(db_path) as con:
        con.execute("UPDATE explanation_exchanges SET read_at=%s WHERE render_id=%s AND to_subject=%s AND read_at IS NULL",
                    (_now(), render_id, reader))


def unread_exchange_senders(reader, db_path="pox.db"):
    """reader 宛ての、まだ読んでいない発言がある相手（申請中の申請だけ）。新しいやり取りの印に使う（件数は出さない）。"""
    with _connect(db_path) as con:
        rows = con.execute("SELECT DISTINCT x.from_subject FROM explanation_exchanges x JOIN explanation_renders r "
                           "ON r.id = x.render_id WHERE x.to_subject=%s AND x.read_at IS NULL AND r.status='pending'",
                           (reader,)).fetchall()
    return {r[0] for r in rows}


def unread_exchanges(reader, db_path="pox.db"):
    """reader 宛ての、まだ読んでいない発言がある申請（申請中だけ）。受信箱のお知らせと印（指示書107）に使う。
    [{"other": 発言した相手, "applicant": 申請した人, "at": いちばん新しい発言の日時}]。文も数も返さない。"""
    with _connect(db_path) as con:
        rows = con.execute("SELECT x.from_subject, r.from_subject, MAX(x.created_at) FROM explanation_exchanges x "
                           "JOIN explanation_renders r ON r.id = x.render_id WHERE x.to_subject=%s AND x.read_at IS NULL "
                           "AND r.status='pending' GROUP BY x.from_subject, r.from_subject", (reader,)).fetchall()
    return [{"other": r[0], "applicant": r[1], "at": r[2]} for r in rows]


def count_rows(db_path="pox.db"):
    """テストと運用の確かめ用: 表ごとの行の数。"""
    with _connect(db_path) as con:
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("explanation_renders", "explanation_supplements", "explanation_exchanges")}


# ── 合意の記録と削除（指示書69 §4-1・§4-2）──────────────────────────────────────────────
def render_by_id(render_id, db_path="pox.db"):
    with _connect(db_path) as con:
        return _row(con.execute(f"SELECT {', '.join(_RENDER_COLS)} FROM explanation_renders WHERE id=%s",
                                (render_id,)).fetchone())


def approve_supplements(render_id, db_path="pox.db"):
    with _connect(db_path) as con:
        return [r[0] for r in con.execute("SELECT text FROM explanation_supplements WHERE render_id=%s AND kind='approve'",
                                          (render_id,)).fetchall()]


def mark_agreed(render_id, pair_digest_value, event_hash, a1=None, db_path="pox.db"):
    """合意を書いた印。a1（参照・HMAC・ラベル・版だけ。文は入っていない）も、確かめ直せるように残す。"""
    with _connect(db_path) as con:
        con.execute("UPDATE explanation_renders SET pair_digest=%s, agreed_event_hash=%s, a1_json=%s WHERE id=%s",
                    (pair_digest_value, event_hash, json.dumps(a1, ensure_ascii=False, sort_keys=True) if a1 else None,
                     render_id))


def subject_rows(subject_id, db_path="pox.db"):
    """削除の対象（その人が関わる説明の表示・補足・向きのレコード）を数える。"""
    with _connect(db_path) as con:
        renders = [r[0] for r in con.execute("SELECT id FROM explanation_renders WHERE (from_subject=%s OR to_subject=%s) "
                                             "AND deleted_at IS NULL", (subject_id, subject_id)).fetchall()]
        sup = con.execute("SELECT COUNT(*) FROM explanation_supplements WHERE from_subject=%s OR to_subject=%s",
                          (subject_id, subject_id)).fetchone()[0]
        sup += con.execute("SELECT COUNT(*) FROM explanation_exchanges WHERE from_subject=%s OR to_subject=%s",
                           (subject_id, subject_id)).fetchone()[0]
        dirs = con.execute("SELECT COUNT(*) FROM explanation_directions WHERE need_subject=%s OR offer_subject=%s",
                           (subject_id, subject_id)).fetchone()[0]
    return {"renders": renders, "supplements": sup, "directions": dirs}


def delete_subject_texts(subject_id, db_path="pox.db"):
    """本文・①・表示・補足・向きのレコードを消す。表示の行は「削除済み」の印として残す（ハッシュ・時刻・向き）。
    合意のイベントのハッシュの一覧を返す（台帳のイベントは消さない）。"""
    now = _now()
    with _connect(db_path) as con:
        rows = con.execute("SELECT id, agreed_event_hash FROM explanation_renders WHERE (from_subject=%s OR to_subject=%s) "
                           "AND deleted_at IS NULL", (subject_id, subject_id)).fetchall()
        for rid, _ in rows:
            con.execute("DELETE FROM explanation_supplements WHERE render_id=%s", (rid,))
            con.execute("DELETE FROM explanation_exchanges WHERE render_id=%s", (rid,))   # やり取りも（いまの補足と同じ）
            con.execute("UPDATE explanation_renders SET symbolic_html='', viewer_html='', card_json=NULL, card_as_of=NULL, "
                        "deleted_at=%s WHERE id=%s", (now, rid))
        con.execute("DELETE FROM explanation_supplements WHERE from_subject=%s OR to_subject=%s", (subject_id, subject_id))
        con.execute("DELETE FROM explanation_exchanges WHERE from_subject=%s OR to_subject=%s", (subject_id, subject_id))
        con.execute("DELETE FROM explanation_directions WHERE need_subject=%s OR offer_subject=%s", (subject_id, subject_id))
    return [h for _, h in rows if h]


# 「縛られているもの」の許可（指示書69 §4-3）と目的の種類（§4-4）の別の表（explanation_settings・purpose_kinds）は、
# 指示書70 §5 で構造化の値（p4 の 説明への使用・c5 の 種類）に置き換えた。表の定義は次の整理まで残し、行は消す（ops70）。


# ── 取り込みのトークン（§5-2 案 B）────────────────────────────────────────────────────
OPS_TOKEN_ENV = "POX_OPS_IMPORT_TOKEN"
OPS_TOKEN_MIN = 32
OPS_TOKEN_HEADER = "X-Ops-Import-Token"
IMPORT_MAX_BYTES = 1_000_000


def ops_token_ok(header_value):
    """トークンが設定され（32 文字以上）、ヘッダと定数時間の比較で一致するか。未設定・短い・不一致は False（ルートは 404）。"""
    tok = os.environ.get(OPS_TOKEN_ENV) or ""
    if len(tok) < OPS_TOKEN_MIN:
        return False
    return hmac.compare_digest((header_value or "").encode("utf-8"), tok.encode("utf-8"))
