#!/usr/bin/env python3
"""
PoX スキーマ定義。

init(db_path) を呼ぶと全テーブルを CREATE TABLE IF NOT EXISTS で作成する。
Postgres の場合は pgvector 拡張と seeker_embeddings テーブルも作成する。
冪等なので何度実行しても安全（再デプロイ時も安全）。

呼び出し元:
  - app.py: 起動時（DATABASE_URL がある場合に自動実行）
  - scripts/init_schema.py: CLI から手動実行
  - scripts/migrate_sqlite_to_pg.py: 移行前の準備
"""
import os
from db_connect import get_connection, is_postgres

# ── SQLite 用 DDL（既存スキーマと完全互換）─────────────────────

_SQLITE_DDL = [
    """CREATE TABLE IF NOT EXISTS seekers (
        id          TEXT PRIMARY KEY,
        seeker_json TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS profiles (
        user_id        TEXT PRIMARY KEY,
        seeker         TEXT NOT NULL,
        profile_view   TEXT NOT NULL,
        visibility     TEXT NOT NULL DEFAULT 'public',
        view_overrides TEXT NOT NULL DEFAULT '{}',
        created_at     TEXT,
        updated_at     TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS vessels (
        vessel_id   TEXT PRIMARY KEY,
        vessel_json TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS user_snapshots (
        snapshot_id      TEXT PRIMARY KEY,
        user_id          TEXT NOT NULL,
        created_at       TEXT NOT NULL,
        schema_version   TEXT,
        will_text        TEXT,
        state_json       TEXT,
        supporting_json  TEXT,
        necessity_json   TEXT,
        src_input_hash   TEXT,
        content_hash     TEXT,
        view_overrides_json TEXT,
        vulnerable_hidden INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS policy_consents (
        user_id        TEXT NOT NULL,
        policy_version TEXT NOT NULL,
        agreed_at      TEXT NOT NULL,
        PRIMARY KEY (user_id, policy_version)
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id             TEXT PRIMARY KEY,
        from_id        TEXT NOT NULL,
        to_id          TEXT NOT NULL,
        body           TEXT NOT NULL DEFAULT '',
        created_at     TEXT NOT NULL,
        is_read        INTEGER DEFAULT 0,
        attachment_url TEXT,
        client_key     TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS communities (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        description TEXT,
        founder     TEXT NOT NULL,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS community_members (
        community_id TEXT NOT NULL,
        member_id    TEXT NOT NULL,
        status       TEXT NOT NULL DEFAULT 'pending',
        joined_at    TEXT NOT NULL,
        PRIMARY KEY (community_id, member_id)
    )""",

    # ── 台帳 v2 基盤（指示書17 §3・§4）────────────────────────────
    # マジックリンク認証。token は平文保存しない（token_hash のみ）。
    """CREATE TABLE IF NOT EXISTS auth_identities (
        subject_id  TEXT PRIMARY KEY,
        email_hash  TEXT NOT NULL UNIQUE,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS auth_tokens (
        token_hash  TEXT PRIMARY KEY,
        email_hash  TEXT NOT NULL,
        expires_at  TEXT NOT NULL,
        used_at     TEXT
    )""",
    # 追記専用イベント列。書き込みは ledger_events.append_event のみ（§4-4）。
    """CREATE TABLE IF NOT EXISTS ledger_events (
        seq           INTEGER PRIMARY KEY,
        at            TEXT NOT NULL,
        actor         TEXT NOT NULL,
        type          TEXT NOT NULL,
        prev_hash     TEXT,
        canon_version TEXT NOT NULL,
        payload_json  TEXT NOT NULL,
        event_hash    TEXT NOT NULL UNIQUE
    )""",
    # 是認ログ（署名）。本段階では空。署名の動線は後から（§2-1）。
    """CREATE TABLE IF NOT EXISTS attestations (
        event_hash    TEXT NOT NULL,
        by            TEXT NOT NULL,
        pubkey        TEXT NOT NULL,
        sig           TEXT NOT NULL,
        at            TEXT NOT NULL,
        level         TEXT NOT NULL,
        canon_version TEXT NOT NULL,
        PRIMARY KEY (event_hash, by, pubkey)
    )""",
    # 日次アンカー（root）。external_ref は段階4では null（§6）。
    """CREATE TABLE IF NOT EXISTS anchors (
        anchor_seq    INTEGER PRIMARY KEY,
        date          TEXT NOT NULL UNIQUE,
        from_seq      INTEGER NOT NULL,
        to_seq        INTEGER NOT NULL,
        root          TEXT NOT NULL,
        prev_anchor   TEXT,
        external_ref  TEXT
    )""",
    # 通常DB（削除自由・§5-7）。成立の前段（片方向の承認・招待）はここに置き、台帳に載せない。
    """CREATE TABLE IF NOT EXISTS connection_requests (
        id           TEXT PRIMARY KEY,
        from_subject TEXT NOT NULL,
        to_subject   TEXT NOT NULL,
        necessity_id TEXT,
        status       TEXT NOT NULL DEFAULT 'pending',
        created_at   TEXT NOT NULL,
        responded_at TEXT
    )""",
    # 二人の間の印（指示書109 §1・§3。src/ledger.py の MARKS_DDL と同じ定義）。だれが・だれを・種類（closed＝接続を終えた・
    # blocked＝今後は受けない）・日時だけ。理由・文は持たない。台帳には書かない
    """CREATE TABLE IF NOT EXISTS connection_marks (
        subject_id TEXT NOT NULL,
        other_id   TEXT NOT NULL,
        kind       TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (subject_id, other_id, kind)
    )""",
    # 受信箱のお知らせと印（指示書107。src/notices.py の DDL と同じ定義）。だれに・だれのこと・種類・どの接続や申請のことか・日時だけ。
    # 説明・申し出の文・メッセージの中身・名前は持たない。開いたら消す。台帳には書かない
    """CREATE TABLE IF NOT EXISTS notices (
        subject_id TEXT NOT NULL,
        other_id   TEXT NOT NULL,
        kind       TEXT NOT NULL,
        ref        TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (subject_id, other_id, kind, ref)
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS notices_one ON notices (subject_id, other_id, kind) WHERE kind <> 'request'",
    "CREATE UNIQUE INDEX IF NOT EXISTS notices_event ON notices (kind, ref) WHERE kind IN ('connected', 'closed')",
    """CREATE TABLE IF NOT EXISTS invitations (
        id           TEXT PRIMARY KEY,
        ctx          TEXT NOT NULL,
        inviter      TEXT NOT NULL,
        invitee      TEXT NOT NULL,
        status       TEXT NOT NULL DEFAULT 'pending',
        created_at   TEXT NOT NULL,
        responded_at TEXT
    )""",

    # ── 必要像の 1:N 化（指示書17 §7）────────────────────────────
    # 必要像は主体にも意志形成にも従属しない独立レコード（(C)案）。owner_ref は
    # subject_id でも intent_id でもよい（owner_kind で区別）。
    # will_vec / necessity_vec はベクトル化配線が入るまで TEXT(JSON) で保持（§9 で報告。
    # pgvector 化は照合切替＝後続段で。次元の早期固定を避ける）。
    """CREATE TABLE IF NOT EXISTS necessities (
        necessity_id    TEXT PRIMARY KEY,
        owner_ref       TEXT NOT NULL,
        owner_kind      TEXT NOT NULL,
        n               INTEGER NOT NULL,
        will_text       TEXT NOT NULL,
        will_vec        TEXT,
        necessity_text  TEXT NOT NULL,
        necessity_vec   TEXT,
        gate_s          REAL,
        gate_u          REAL,
        p_sharpness     REAL,
        alpha           REAL,
        beta            REAL,
        evidence_commit TEXT,
        content_hash    TEXT NOT NULL,
        origin          TEXT NOT NULL,
        generator       TEXT,
        prev_necessity  TEXT,
        created_at      TEXT NOT NULL,
        seeking         TEXT,
        canon_version   TEXT
    )""",
    # evidence_span の平文と salt（削除可能・§7-2）。salt を消せばコミットメントは開けなくなる。
    """CREATE TABLE IF NOT EXISTS necessity_evidence (
        necessity_id  TEXT PRIMARY KEY,
        evidence_span TEXT,
        salt          TEXT
    )""",
    # 意志形成の本文置き場（指示書23 §1-5）。台帳は content_hash のみ・本文は可読性のためここへ。
    """CREATE TABLE IF NOT EXISTS intent_content (
        intent_id        TEXT PRIMARY KEY,
        ctx              TEXT NOT NULL,
        body             TEXT,
        declaration_json TEXT,
        result           TEXT,
        updated_at       TEXT NOT NULL
    )""",
    # 宣言の下書き（指示書28 段階1）。確定するまで台帳に載せない・第三者に見えない・削除自由。
    """CREATE TABLE IF NOT EXISTS declaration_drafts (
        draft_id         TEXT PRIMARY KEY,
        subject_id       TEXT NOT NULL,
        owner_kind       TEXT NOT NULL,
        target_intent_id TEXT,
        payload_json     TEXT NOT NULL,
        attempt_n        INTEGER NOT NULL,
        status           TEXT NOT NULL,
        reject_json      TEXT,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL
    )""",
    # 表示名（指示書30）。通常DBの可変値・履歴なし・台帳/ハッシュ/三つ組には入れない。
    """CREATE TABLE IF NOT EXISTS display_names (
        subject_id TEXT PRIMARY KEY,
        name       TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    # トーク（指示書41 §3）。本文は通常DB、台帳へはハッシュのみ。
    """CREATE TABLE IF NOT EXISTS talks (
        talk_id         TEXT PRIMARY KEY,
        ctx             TEXT NOT NULL,
        kind            TEXT NOT NULL,
        title           TEXT NOT NULL,
        status          TEXT NOT NULL DEFAULT 'open',
        created_by      TEXT NOT NULL,
        created_at      TEXT NOT NULL,
        basis_seq       INTEGER NOT NULL,
        ruleset_version TEXT,
        parent_talk_id  TEXT,
        target_json     TEXT,
        result_json     TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS talk_posts (
        post_id    TEXT PRIMARY KEY,
        talk_id    TEXT NOT NULL,
        author     TEXT NOT NULL,
        body       TEXT NOT NULL,
        created_at TEXT NOT NULL,
        ins_seq    INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS talk_votes (
        talk_id    TEXT NOT NULL,
        voter      TEXT NOT NULL,
        stance     TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (talk_id, voter)
    )""",
    # ハンドル（指示書55-2 PR-D）。一意・不変。例外の変更は 1 回・旧ハンドルは退役（再利用しない）。
    """CREATE TABLE IF NOT EXISTS handles (
        subject_id TEXT PRIMARY KEY,
        handle     TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS retired_handles (
        handle     TEXT PRIMARY KEY,
        subject_id TEXT NOT NULL,
        retired_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS handle_changes (
        subject_id TEXT NOT NULL,
        old_handle TEXT NOT NULL,
        new_handle TEXT NOT NULL,
        changed_at TEXT NOT NULL,
        note       TEXT
    )""",
    # 指示書57（①v5）: 目的（サーバーが振る不変の id）・与え像（版ごと）・文単位のベクトル・v5 の本文。
    """CREATE TABLE IF NOT EXISTS purposes (
        purpose_id  TEXT PRIMARY KEY,
        subject_id  TEXT NOT NULL,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS offers (
        offer_id    TEXT PRIMARY KEY,
        subject_id  TEXT NOT NULL,
        n           INTEGER NOT NULL,
        body_json   TEXT NOT NULL,
        offer_hash  TEXT NOT NULL,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS sentence_vectors (
        ref_kind    TEXT NOT NULL,
        ref_id      TEXT NOT NULL,
        idx         INTEGER NOT NULL,
        model_tag   TEXT NOT NULL,
        text        TEXT NOT NULL,
        vec         TEXT NOT NULL,
        PRIMARY KEY (ref_kind, ref_id, idx, model_tag)
    )""",
    # 提示の記録（指示書65B-5 §7-1）。通常 DB。記録の開始はフラグで閉じる（src/presentations.py）。
    """CREATE TABLE IF NOT EXISTS presentation_log (
        id               TEXT PRIMARY KEY,
        run_id           TEXT,
        viewer           TEXT NOT NULL,
        counterpart      TEXT NOT NULL,
        purpose_id       TEXT,
        necessity_ref    TEXT,
        element_idx      INTEGER,
        direction        TEXT NOT NULL,
        layer            TEXT NOT NULL,
        judgment_version TEXT NOT NULL,
        created_at       TEXT NOT NULL,
        shown            INTEGER NOT NULL DEFAULT 1,
        opened_at        TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS profile_v5 (
        subject_id  TEXT PRIMARY KEY,
        doc_json    TEXT NOT NULL,
        narrative   TEXT,
        updated_at  TEXT NOT NULL
    )""",
    # 接続の説明（指示書68 §1-2・§4）: 説明の向きのレコード（取り込み・段階2 の生成）・申請に添えた表示・
    # 承認の時のハッシュ・補足。台帳には書かない。
    # 定義は src/explanation_store.py の _DDL と同じ（sqlite はそこでも作る）。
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
    # 説明を作る予定と、まとめて作る回（指示書81 §3。src/explain_queue.py と同じ定義。文は持たない）
    """CREATE TABLE IF NOT EXISTS explanation_queue (
        pair_key      TEXT PRIMARY KEY,
        a_subject     TEXT NOT NULL,
        b_subject     TEXT NOT NULL,
        status        TEXT NOT NULL,
        requested_at  TEXT NOT NULL,
        started_at    TEXT,
        finished_at   TEXT,
        attempts      INTEGER NOT NULL DEFAULT 0,
        again         INTEGER NOT NULL DEFAULT 0,
        reason        TEXT,
        inputs_digest TEXT,
        record_json   TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS explanation_batches (
        id          TEXT PRIMARY KEY,
        backend     TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        pairs       INTEGER NOT NULL DEFAULT 0,
        made        INTEGER NOT NULL DEFAULT 0,
        record_json TEXT
    )""",
    # PC に文を送るのを待っている人の印（指示書103 §2-3。src/pc_wait.py と同じ定義。主体の id・計算の種類・時刻だけ。文は持たない）
    """CREATE TABLE IF NOT EXISTS pc_send_waiting (
        subject_id TEXT PRIMARY KEY,
        since      TEXT NOT NULL,
        jobs       TEXT NOT NULL
    )""",
    # 費用のかかるジョブを起動した記録（指示書84 §1-3。src/explain_queue.py と同じ定義。1 日・1 か月の上限を数える。文は持たない）
    """CREATE TABLE IF NOT EXISTS explanation_job_launches (
        id          TEXT PRIMARY KEY,
        backend     TEXT NOT NULL,
        launched_at TEXT NOT NULL,
        day         TEXT NOT NULL,
        month       TEXT NOT NULL,
        batch_id    TEXT,
        job_id      TEXT,
        record_json TEXT
    )""",
    # 説明の生成の記録（指示書69 §3。1 日の上限を数える。文は残さない）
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
    # 「縛られているもの」の許可（指示書69 §4-3）と、本人が選んだ目的の種類（§4-4）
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
    # 承認までのやり取り（指示書74 §3）。申請に添えた表示（explanation_renders の行）ごと。
    # 見送り・取り下げで消す。承認されたら、承認時の説明と一緒に残す。台帳・pair_digest・render_digest には入れない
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

# ── Postgres 用 DDL（pgvector 拡張 + seeker_embeddings を追加）────

_PG_DDL = [
    # 軌跡の伏せ（vulnerable_hidden）の変更履歴。追記型・表示しない（指示書50 v3 §2-2）。
    """CREATE TABLE IF NOT EXISTS snapshot_visibility_log (
        snapshot_id TEXT NOT NULL,
        user_id     TEXT NOT NULL,
        hidden      INTEGER NOT NULL,
        changed_at  TEXT NOT NULL
    )""",
    # pgvector 拡張（Render Postgres では利用可能）
    "CREATE EXTENSION IF NOT EXISTS vector",

    """CREATE TABLE IF NOT EXISTS seekers (
        id          TEXT PRIMARY KEY,
        seeker_json TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS profiles (
        user_id        TEXT PRIMARY KEY,
        seeker         TEXT NOT NULL,
        profile_view   TEXT NOT NULL,
        visibility     TEXT NOT NULL DEFAULT 'public',
        view_overrides TEXT NOT NULL DEFAULT '{}',
        created_at     TIMESTAMPTZ,
        updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS vessels (
        vessel_id   TEXT PRIMARY KEY,
        vessel_json TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS user_snapshots (
        snapshot_id      TEXT PRIMARY KEY,
        user_id          TEXT NOT NULL,
        created_at       TEXT NOT NULL,
        schema_version   TEXT,
        will_text        TEXT,
        state_json       TEXT,
        supporting_json  TEXT,
        necessity_json   TEXT,
        src_input_hash   TEXT,
        content_hash     TEXT,
        view_overrides_json TEXT,
        vulnerable_hidden INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS policy_consents (
        user_id        TEXT NOT NULL,
        policy_version TEXT NOT NULL,
        agreed_at      TEXT NOT NULL,
        PRIMARY KEY (user_id, policy_version)
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id             TEXT PRIMARY KEY,
        from_id        TEXT NOT NULL,
        to_id          TEXT NOT NULL,
        body           TEXT NOT NULL DEFAULT '',
        created_at     TEXT NOT NULL,
        is_read        SMALLINT DEFAULT 0,
        attachment_url TEXT,
        client_key     TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS communities (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        description TEXT,
        founder     TEXT NOT NULL,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS community_members (
        community_id TEXT NOT NULL,
        member_id    TEXT NOT NULL,
        status       TEXT NOT NULL DEFAULT 'pending',
        joined_at    TEXT NOT NULL,
        PRIMARY KEY (community_id, member_id)
    )""",

    # ── 将来の embedding 格納用（§3: 器だけ用意・今は空でよい）──────
    # 仕様 spec/matching_spec_v0.6.md 5.5節: MRL で 256 次元想定。
    # 次元数はモデル確定後に変更可（別テーブルなので既存データに影響なし）。
    # ANN インデックス（ivfflat / hnsw）は実データが溜まってから追加する。
    """CREATE TABLE IF NOT EXISTS seeker_embeddings (
        id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        seeker_id  TEXT NOT NULL,
        element    TEXT NOT NULL,        -- '意志' / '求めている' / '能力' など（要素別マルチベクトル）
        embedding  vector(256),          -- MRL 256 次元想定（仕様 5.5 節）。確定前は変更しうる
        model_name TEXT,                 -- どのモデルで生成したか（再現性・移行用）
        created_at TIMESTAMPTZ DEFAULT now()
    )""",

    # ── 台帳 v2 基盤（指示書17 §3・§4）。SQLite 版と同一スキーマ（型は TEXT/INTEGER で共通）──
    """CREATE TABLE IF NOT EXISTS auth_identities (
        subject_id  TEXT PRIMARY KEY,
        email_hash  TEXT NOT NULL UNIQUE,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS auth_tokens (
        token_hash  TEXT PRIMARY KEY,
        email_hash  TEXT NOT NULL,
        expires_at  TEXT NOT NULL,
        used_at     TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS ledger_events (
        seq           INTEGER PRIMARY KEY,
        at            TEXT NOT NULL,
        actor         TEXT NOT NULL,
        type          TEXT NOT NULL,
        prev_hash     TEXT,
        canon_version TEXT NOT NULL,
        payload_json  TEXT NOT NULL,
        event_hash    TEXT NOT NULL UNIQUE
    )""",
    """CREATE TABLE IF NOT EXISTS attestations (
        event_hash    TEXT NOT NULL,
        by            TEXT NOT NULL,
        pubkey        TEXT NOT NULL,
        sig           TEXT NOT NULL,
        at            TEXT NOT NULL,
        level         TEXT NOT NULL,
        canon_version TEXT NOT NULL,
        PRIMARY KEY (event_hash, by, pubkey)
    )""",
    """CREATE TABLE IF NOT EXISTS anchors (
        anchor_seq    INTEGER PRIMARY KEY,
        date          TEXT NOT NULL UNIQUE,
        from_seq      INTEGER NOT NULL,
        to_seq        INTEGER NOT NULL,
        root          TEXT NOT NULL,
        prev_anchor   TEXT,
        external_ref  TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS connection_requests (
        id           TEXT PRIMARY KEY,
        from_subject TEXT NOT NULL,
        to_subject   TEXT NOT NULL,
        necessity_id TEXT,
        status       TEXT NOT NULL DEFAULT 'pending',
        created_at   TEXT NOT NULL,
        responded_at TEXT
    )""",
    # 二人の間の印（指示書109 §1・§3。src/ledger.py の MARKS_DDL と同じ定義）。だれが・だれを・種類（closed＝接続を終えた・
    # blocked＝今後は受けない）・日時だけ。理由・文は持たない。台帳には書かない
    """CREATE TABLE IF NOT EXISTS connection_marks (
        subject_id TEXT NOT NULL,
        other_id   TEXT NOT NULL,
        kind       TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (subject_id, other_id, kind)
    )""",
    # 受信箱のお知らせと印（指示書107。src/notices.py の DDL と同じ定義）。だれに・だれのこと・種類・どの接続や申請のことか・日時だけ。
    # 説明・申し出の文・メッセージの中身・名前は持たない。開いたら消す。台帳には書かない
    """CREATE TABLE IF NOT EXISTS notices (
        subject_id TEXT NOT NULL,
        other_id   TEXT NOT NULL,
        kind       TEXT NOT NULL,
        ref        TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (subject_id, other_id, kind, ref)
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS notices_one ON notices (subject_id, other_id, kind) WHERE kind <> 'request'",
    "CREATE UNIQUE INDEX IF NOT EXISTS notices_event ON notices (kind, ref) WHERE kind IN ('connected', 'closed')",
    """CREATE TABLE IF NOT EXISTS invitations (
        id           TEXT PRIMARY KEY,
        ctx          TEXT NOT NULL,
        inviter      TEXT NOT NULL,
        invitee      TEXT NOT NULL,
        status       TEXT NOT NULL DEFAULT 'pending',
        created_at   TEXT NOT NULL,
        responded_at TEXT
    )""",
    # ── 必要像の 1:N 化（指示書17 §7）。SQLite 版と同一（vec は TEXT/JSON で保持）──
    """CREATE TABLE IF NOT EXISTS necessities (
        necessity_id    TEXT PRIMARY KEY,
        owner_ref       TEXT NOT NULL,
        owner_kind      TEXT NOT NULL,
        n               INTEGER NOT NULL,
        will_text       TEXT NOT NULL,
        will_vec        TEXT,
        necessity_text  TEXT NOT NULL,
        necessity_vec   TEXT,
        gate_s          REAL,
        gate_u          REAL,
        p_sharpness     REAL,
        alpha           REAL,
        beta            REAL,
        evidence_commit TEXT,
        content_hash    TEXT NOT NULL,
        origin          TEXT NOT NULL,
        generator       TEXT,
        prev_necessity  TEXT,
        created_at      TEXT NOT NULL,
        seeking         TEXT,
        canon_version   TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS necessity_evidence (
        necessity_id  TEXT PRIMARY KEY,
        evidence_span TEXT,
        salt          TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS intent_content (
        intent_id        TEXT PRIMARY KEY,
        ctx              TEXT NOT NULL,
        body             TEXT,
        declaration_json TEXT,
        result           TEXT,
        updated_at       TEXT NOT NULL
    )""",
    # 宣言の下書き（指示書28 段階1）。SQLite 版と同一スキーマ。
    """CREATE TABLE IF NOT EXISTS declaration_drafts (
        draft_id         TEXT PRIMARY KEY,
        subject_id       TEXT NOT NULL,
        owner_kind       TEXT NOT NULL,
        target_intent_id TEXT,
        payload_json     TEXT NOT NULL,
        attempt_n        INTEGER NOT NULL,
        status           TEXT NOT NULL,
        reject_json      TEXT,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL
    )""",
    # 表示名（指示書30）。SQLite 版と同一スキーマ。
    """CREATE TABLE IF NOT EXISTS display_names (
        subject_id TEXT PRIMARY KEY,
        name       TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    # トーク（指示書41 §3）。SQLite 版と同一スキーマ。
    """CREATE TABLE IF NOT EXISTS talks (
        talk_id         TEXT PRIMARY KEY,
        ctx             TEXT NOT NULL,
        kind            TEXT NOT NULL,
        title           TEXT NOT NULL,
        status          TEXT NOT NULL DEFAULT 'open',
        created_by      TEXT NOT NULL,
        created_at      TEXT NOT NULL,
        basis_seq       INTEGER NOT NULL,
        ruleset_version TEXT,
        parent_talk_id  TEXT,
        target_json     TEXT,
        result_json     TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS talk_posts (
        post_id    TEXT PRIMARY KEY,
        talk_id    TEXT NOT NULL,
        author     TEXT NOT NULL,
        body       TEXT NOT NULL,
        created_at TEXT NOT NULL,
        ins_seq    INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS talk_votes (
        talk_id    TEXT NOT NULL,
        voter      TEXT NOT NULL,
        stance     TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (talk_id, voter)
    )""",
    # ハンドル（指示書55-2 PR-D）。一意・不変。例外の変更は 1 回・旧ハンドルは退役（再利用しない）。
    """CREATE TABLE IF NOT EXISTS handles (
        subject_id TEXT PRIMARY KEY,
        handle     TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS retired_handles (
        handle     TEXT PRIMARY KEY,
        subject_id TEXT NOT NULL,
        retired_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS handle_changes (
        subject_id TEXT NOT NULL,
        old_handle TEXT NOT NULL,
        new_handle TEXT NOT NULL,
        changed_at TEXT NOT NULL,
        note       TEXT
    )""",
    # 指示書57（①v5）: 目的（サーバーが振る不変の id）・与え像（版ごと）・文単位のベクトル・v5 の本文。
    """CREATE TABLE IF NOT EXISTS purposes (
        purpose_id  TEXT PRIMARY KEY,
        subject_id  TEXT NOT NULL,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS offers (
        offer_id    TEXT PRIMARY KEY,
        subject_id  TEXT NOT NULL,
        n           INTEGER NOT NULL,
        body_json   TEXT NOT NULL,
        offer_hash  TEXT NOT NULL,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS sentence_vectors (
        ref_kind    TEXT NOT NULL,
        ref_id      TEXT NOT NULL,
        idx         INTEGER NOT NULL,
        model_tag   TEXT NOT NULL,
        text        TEXT NOT NULL,
        vec         TEXT NOT NULL,
        PRIMARY KEY (ref_kind, ref_id, idx, model_tag)
    )""",
    # 提示の記録（指示書65B-5 §7-1）。通常 DB。記録の開始はフラグで閉じる（src/presentations.py）。
    """CREATE TABLE IF NOT EXISTS presentation_log (
        id               TEXT PRIMARY KEY,
        run_id           TEXT,
        viewer           TEXT NOT NULL,
        counterpart      TEXT NOT NULL,
        purpose_id       TEXT,
        necessity_ref    TEXT,
        element_idx      INTEGER,
        direction        TEXT NOT NULL,
        layer            TEXT NOT NULL,
        judgment_version TEXT NOT NULL,
        created_at       TEXT NOT NULL,
        shown            INTEGER NOT NULL DEFAULT 1,
        opened_at        TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS profile_v5 (
        subject_id  TEXT PRIMARY KEY,
        doc_json    TEXT NOT NULL,
        narrative   TEXT,
        updated_at  TEXT NOT NULL
    )""",
    # 接続の説明（指示書68 §1-2・§4）: 説明の向きのレコード（取り込み・段階2 の生成）・申請に添えた表示・
    # 承認の時のハッシュ・補足。台帳には書かない。
    # 定義は src/explanation_store.py の _DDL と同じ（sqlite はそこでも作る）。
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
    # 説明を作る予定と、まとめて作る回（指示書81 §3。src/explain_queue.py と同じ定義。文は持たない）
    """CREATE TABLE IF NOT EXISTS explanation_queue (
        pair_key      TEXT PRIMARY KEY,
        a_subject     TEXT NOT NULL,
        b_subject     TEXT NOT NULL,
        status        TEXT NOT NULL,
        requested_at  TEXT NOT NULL,
        started_at    TEXT,
        finished_at   TEXT,
        attempts      INTEGER NOT NULL DEFAULT 0,
        again         INTEGER NOT NULL DEFAULT 0,
        reason        TEXT,
        inputs_digest TEXT,
        record_json   TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS explanation_batches (
        id          TEXT PRIMARY KEY,
        backend     TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        pairs       INTEGER NOT NULL DEFAULT 0,
        made        INTEGER NOT NULL DEFAULT 0,
        record_json TEXT
    )""",
    # PC に文を送るのを待っている人の印（指示書103 §2-3。src/pc_wait.py と同じ定義。主体の id・計算の種類・時刻だけ。文は持たない）
    """CREATE TABLE IF NOT EXISTS pc_send_waiting (
        subject_id TEXT PRIMARY KEY,
        since      TEXT NOT NULL,
        jobs       TEXT NOT NULL
    )""",
    # 費用のかかるジョブを起動した記録（指示書84 §1-3。src/explain_queue.py と同じ定義。1 日・1 か月の上限を数える。文は持たない）
    """CREATE TABLE IF NOT EXISTS explanation_job_launches (
        id          TEXT PRIMARY KEY,
        backend     TEXT NOT NULL,
        launched_at TEXT NOT NULL,
        day         TEXT NOT NULL,
        month       TEXT NOT NULL,
        batch_id    TEXT,
        job_id      TEXT,
        record_json TEXT
    )""",
    # 説明の生成の記録（指示書69 §3。1 日の上限を数える。文は残さない）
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
    # 「縛られているもの」の許可（指示書69 §4-3）と、本人が選んだ目的の種類（§4-4）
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
    # 承認までのやり取り（指示書74 §3）。申請に添えた表示（explanation_renders の行）ごと。
    # 見送り・取り下げで消す。承認されたら、承認時の説明と一緒に残す。台帳・pair_digest・render_digest には入れない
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


# 指示書110 §4: 同じ送り手・同じ鍵のメッセージは 1 通だけ（鍵の無いメッセージは今のまま）。列の後付けの後に作る
MESSAGES_KEY_INDEX = ("CREATE UNIQUE INDEX IF NOT EXISTS messages_client_key ON messages (from_id, client_key) "
                      "WHERE client_key IS NOT NULL")


def init(db_path: str = "pox.db") -> None:
    """
    全テーブルを CREATE TABLE IF NOT EXISTS で作成する。
    Postgres の場合は pgvector 拡張と seeker_embeddings も作成する。
    冪等（何度呼んでも安全）。
    """
    ddl_list = _PG_DDL if is_postgres() else _SQLITE_DDL
    with get_connection(db_path) as con:
        for ddl in ddl_list:
            con.execute(ddl)
        # CREATE TABLE IF NOT EXISTS は既存テーブルには適用されない。DDL を変えても
        # 既存本番テーブルには反映されないため、ここで列の追加/削除を冪等に収束させる。
        _migrate_user_snapshots(con)   # schema_version / vulnerable_hidden を後付け（指示書12改訂）
        _migrate_columns(con)          # email_enc 削除・後付け列の補完（指示書26 / §スキーマ収束）
    print(f"[schema] init complete ({'postgres' if is_postgres() else f'sqlite:{db_path}'})")


# ── 既存テーブルへの冪等な列移行（CREATE TABLE IF NOT EXISTS の穴を塞ぐ）──────
#
# CREATE TABLE IF NOT EXISTS は「テーブルが無いとき」だけ効く。既に存在する
# 本番テーブルには DDL の変更（列の追加・削除・制約変更）が一切反映されない。
# そこで init() の最後に、意図するスキーマへ寄せる操作を冪等に実行する。
# 列名・型はコード内リテラルのみ（外部入力を SQL に埋め込まない）。


def _column_exists(con, table: str, column: str) -> bool:
    if is_postgres():
        row = con.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name = %s AND column_name = %s",
            (table, column),
        ).fetchone()
        return row is not None
    cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
    return column in cols


def _drop_column_if_exists(con, table: str, column: str) -> None:
    """列があれば落とす。無ければ何もしない（何度実行しても安全）。"""
    if not _column_exists(con, table, column):
        return
    if is_postgres():
        con.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}")
    else:
        # SQLite は 3.35.0(2021) 以降で DROP COLUMN 可。古い版では失敗するが、
        # 新規 SQLite DB には対象列が無い（CREATE 時点で無い）ので実害は限定的。
        try:
            con.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        except Exception:  # noqa: BLE001
            pass


def _add_column_if_missing(con, table: str, column: str, coltype: str) -> None:
    """列が無ければ追加。あれば何もしない（両エンジンで冪等）。"""
    if _column_exists(con, table, column):
        return
    con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype}")


def _migrate_columns(con) -> None:
    """DDL 変更を既存テーブルへ収束させる（追加は補完・削除は落とす・冪等）。"""
    # 削除: email_enc（指示書26 でアドレスの可逆暗号を廃止）。既存の NOT NULL 列が
    # 残っていると issue_token の INSERT が NotNullViolation になるため落とす。
    for table in ("auth_tokens", "auth_identities"):
        _drop_column_if_exists(con, table, "email_enc")

    # 追加: 後から DDL/コードに入ったが Postgres 側に自己修復が無かった列。
    # connection_requests のチャネル来歴（指示書18 §3。ledger.py は SQLite のみ ALTER していた）。
    # offer_message（申し出の文・指示書55 §3-5）も同じく後付け。
    for col in ("predicted_role", "channel", "match_run_id", "offer_message",
                "purpose_id", "necessity_ref", "offer_ref",       # 後ろの 3 つは指示書57
                "element_ref"):                                   # 指示書65B-5 §7-2（どの要素についての申し出か）
        _add_column_if_missing(con, "connection_requests", col, "TEXT")
    # profiles の後付け列（db.py は SQLite のみ自己修復）。
    _add_column_if_missing(con, "profiles", "view_overrides", "TEXT NOT NULL DEFAULT '{}'")
    _add_column_if_missing(con, "profiles", "created_at",
                           "TIMESTAMPTZ" if is_postgres() else "TEXT")
    # messages の添付列（messages.py は SQLite のみ自己修復）。
    _add_column_if_missing(con, "messages", "attachment_url", "TEXT")
    # 送る画面が 1 通ごとに作る鍵（指示書110 §4）。同じ送り手・同じ鍵のメッセージは 1 通だけ（押し直しで二重に届けない）
    _add_column_if_missing(con, "messages", "client_key", "TEXT")
    con.execute(MESSAGES_KEY_INDEX)
    # necessities の seeking / canon_version（指示書28 §3-3/§3-4）。
    _add_column_if_missing(con, "necessities", "seeking", "TEXT")
    _add_column_if_missing(con, "necessities", "canon_version", "TEXT")
    # necessities の model_tag（指示書55-3 §3-3）。どのモデルのタグで作ったベクトルかを残し、
    # モデルの切替で古いものだけを作り直せるようにする（必要像の再生成は LLM を呼ぶので高い）。
    _add_column_if_missing(con, "necessities", "model_tag", "TEXT")
    # 指示書57（①v5）: 目的ごとの必要像（purpose_id）・必要像の文の配列（body_json）・与え像のピン留め。
    for col in ("purpose_id", "body_json", "offer_hash"):
        _add_column_if_missing(con, "necessities", col, "TEXT")
    # 指示書70（c5）: 本人が選んだ目的の種類（"補完"／"共鳴"）。選んでいなければ NULL。
    _add_column_if_missing(con, "necessities", "purpose_kind", "TEXT")
    # 接続の説明の向きのレコードに、生成の鍵・版・superseded の印（指示書69 §3。指示書68 の表に足した列）。
    for col, typ in (("gen_key", "TEXT"), ("version_key", "TEXT"), ("superseded", "INTEGER NOT NULL DEFAULT 0"),
                     ("meta_json", "TEXT")):
        _add_column_if_missing(con, "explanation_directions", col, typ)
    # 承認時の説明が古いかを見る・合意の記録・非公開の切り替え・削除の印（指示書69 §3・§4）
    for col, typ in (("card_as_of", "TEXT"), ("card_json", "TEXT"), ("agreed_event_hash", "TEXT"),
                     ("applicant_private", "INTEGER NOT NULL DEFAULT 0"),
                     ("recipient_private", "INTEGER NOT NULL DEFAULT 0"), ("deleted_at", "TEXT"), ("a1_json", "TEXT")):
        _add_column_if_missing(con, "explanation_renders", col, typ)
    # talk_posts の挿入順（指示書45B §2: discussion_hash v1 は挿入順で連結）。既存行は created_at 順で補完。
    _add_column_if_missing(con, "talk_posts", "ins_seq", "INTEGER")
    from talks import ensure_post_order
    ensure_post_order(con)


def _migrate_user_snapshots(con) -> None:
    """user_snapshots に後付け列を idempotent に追加（PR#19 で作成済みの既存テーブル向け）。"""
    adds = [("schema_version", "TEXT"), ("vulnerable_hidden", "INTEGER NOT NULL DEFAULT 0"),
            ("content_hash", "TEXT"),          # 指示書18 §2（churn 判定の統一）で追加
            ("view_overrides_json", "TEXT")]   # 指示書35 §4（本人よりも保存範囲に含める）で追加
    if is_postgres():
        for name, typ in adds:
            con.execute(f"ALTER TABLE user_snapshots ADD COLUMN IF NOT EXISTS {name} {typ}")
    else:
        cols = {r[1] for r in con.execute("PRAGMA table_info(user_snapshots)").fetchall()}
        for name, typ in adds:
            if name not in cols:
                con.execute(f"ALTER TABLE user_snapshots ADD COLUMN {name} {typ}")
