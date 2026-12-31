#!/usr/bin/env python3
"""
PoX ③ 最小プラットフォーム
  POST /seekers   v3 JSON を受け取り DB に保存
  GET  /seekers   全 seeker を返す
  POST /approve   承認を記録（相互承認で接続成立）
  GET  /ledger    台帳（全 vessel）を返す
  GET  /          HTML UI

実行: python app.py
      POX_DB=/path/to/pox.db python app.py ← DB パス変更
"""
import sys, os, uuid, secrets, json
from urllib.parse import quote as _urlquote
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from flask import Flask, request, jsonify, render_template, abort, redirect, url_for, session, g, Response
from werkzeug.utils import secure_filename
from db_connect import is_postgres
import auth, mailer, anchor, drafts
from ledger_events import append_event
from canon import sha256_hex
from db import (save_seeker, load_all_seekers, save_profile, get_profile_view,
                get_profile_edit_data,
                save_view_overrides, update_seeker_core, list_directory_ids,
                record_policy_consent, set_profile_visibility, get_profile_visibility,
                get_view_overrides)
from profile_view import parse_registration_text, parse_registration_text_report, normalize_to_seeker
from ledger import approve, load_all_vessels
from messages import send_message, get_conversation, get_inbox_summary, get_unread_count
from community import (create_community, get_community, get_all_communities,
                       request_join, approve_member, get_members, is_member,
                       is_founder, get_pending_requests, update_community,
                       has_founder_rights)
from messages import get_community_messages

app = Flask(__name__)
DB = os.environ.get("POX_DB", "pox.db")


# ── 公開衛生（指示書45 A-3）─────────────────────────────────────────────────
# メンバー限定面（加入トーク・チャット・参加申請・本人面）のページと API には
# X-Robots-Tag: noindex, nofollow を付ける。/talk/<id> は公開トークと URL を共有するため
# robots.txt では分けられず、レスポンス単位のヘッダーが唯一の手段になる。
# プロフィールのページと、その中身を返す API にも付ける（指示書103 追補1 §3-3。ログインしていない人も URL を
# 開けば見られるが、検索エンジンには載せないように伝える）。軌跡のページ（/trajectory/）は前から付けている。
NOINDEX = "noindex, nofollow"
_NOINDEX_PREFIXES = ("/api/my/", "/u/", "/profile/", "/api/profile/", "/api/timeline/")


def _mark_noindex():
    g.pox_noindex = True


@app.after_request
def _apply_noindex(resp):
    if getattr(g, "pox_noindex", False) or request.path.startswith(_NOINDEX_PREFIXES):
        resp.headers["X-Robots-Tag"] = NOINDEX
    return resp


ROBOTS_TXT = """User-agent: *
# 本人・運用向けの面（公開の対象ではない）
Disallow: /api/my/
Disallow: /mypage
Disallow: /edit
Disallow: /inbox
Disallow: /conversation
Disallow: /v4/drafts/
Disallow: /dev
Disallow: /ledger
# 加入トーク・チャットは公開トークと同じ /talk/<id> を使うため、ここでは分けられない。
# それらはレスポンスの X-Robots-Tag: noindex と、第三者への 404 で扱う（指示書45 A-3）。
"""


@app.get("/robots.txt")
def robots_txt():
    return Response(ROBOTS_TXT, mimetype="text/plain")

# セッション署名鍵（指示書17 §3）。本番では POX_SECRET_KEY を必ず設定する。
app.secret_key = os.environ.get("POX_SECRET_KEY")
if not app.secret_key:
    app.secret_key = "dev-insecure-key-change-me"
    app.logger.warning("[auth] POX_SECRET_KEY 未設定。開発用の既定鍵で起動（本番では必ず設定すること）")

# ── 起動時ガード（指示書26 §1-3・§5-1）──────────────────────────────
# POX_EMAIL_SALT は email_hash のソルト。既定値で本番起動すると、後から正しい値を
# 入れた瞬間に全アカウントが到達不能になる。警告では足りないので本番では起動を止める。
_PROD = os.environ.get("POX_DEBUG", "0") != "1"
if _PROD and not os.environ.get("POX_EMAIL_SALT"):
    raise SystemExit(
        "[FATAL] POX_EMAIL_SALT 未設定。email_hash のソルトであり、既定値での本番起動は"
        "全アカウント喪失につながるため許可しません。Render の環境変数に設定してください"
        "（開発時のみ POX_DEBUG=1 で既定ソルトにフォールバックします）。"
    )
# POX_LEGACY_BOUNDARY_SEQ は削除の検証（redaction）の legacy 境界。未設定のまま動かすと
# 改ざん検出が誤検出（legacy なし）か空振り（全件 legacy）になるため、本番では起動を止める
# （指示書45C §1-1。フォールバックしない）。値は docs/ledger_limits.md の監査で確定する。
if _PROD:
    try:
        import redaction as _redaction
        _redaction.legacy_boundary_seq()
    except _redaction.BoundaryNotConfigured as _e:
        raise SystemExit(f"[FATAL] {_e} Render の環境変数に設定してください。")
# 埋め込みのバックエンド（指示書55-2 B-1）。stub は意味を持たない擬似ベクトルなので、本番では
# 起動しない（POX_DEBUG=1 のときだけ許す）。解決結果は起動ログに出す（どのモデルで動いているかを
# ログで確認できるように。値そのものは設定名とタグだけで、URL や鍵は出さない）。
import embedding_config as _ec
# POX_TEST_ALLOW_STUB はテスト（conftest）専用。Render（環境変数 RENDER が自動で立つ）で立っていたら、
# 設定ミスで本番が stub になる経路なので起動しない（指示書55-3 §3-1。LEGACY_BOUNDARY_SEQ と同じ扱い）。
if os.environ.get("RENDER") and os.environ.get("POX_TEST_ALLOW_STUB"):
    raise SystemExit(
        "[FATAL] POX_TEST_ALLOW_STUB はテスト専用です。本番（Render）で設定されているため起動しません。"
        "Render の環境変数から削除してください。"
    )
if _PROD and _ec.BACKEND == "stub" and os.environ.get("POX_TEST_ALLOW_STUB") != "1":
    raise SystemExit(
        "[FATAL] POX_EMBED_BACKEND が stub（未設定時の既定）です。本番では意味の無い擬似ベクトルで"
        "照合することになるため起動しません。Render の環境変数に実バックエンド（nomic 等）を設定してください"
        "（開発時のみ POX_DEBUG=1 で stub を使えます）。"
    )
print(f"[embedding] backend={_ec.BACKEND} backend_env_set={_ec.BACKEND_ENV_SET} "
      f"model_tag={_ec.MODEL_TAG} model_tag_env_set={_ec.MODEL_TAG_ENV_SET} dim={_ec.FULL_DIM}")
if _ec.BACKEND == "stub":
    print("[embedding] 警告: stub で動いています。照合の結果は出しません（他の画面は動きます）。")
# メール送信設定の漏れは起動を止めないが、本番で未設定なら開発モード（メール不送）に
# なるため警告する。判定は現在のバックエンド（resend_api / smtp）に応じる。
if _PROD and not mailer.is_configured():
    _mail_backend = os.environ.get("POX_MAIL_BACKEND", "resend_api")
    app.logger.warning(
        f"[mailer] メール送信バックエンド（{_mail_backend}）が未設定です。本番なのに開発モードで"
        "起動しています＝ログインメールは一通も送信されません。"
        "resend_api なら POX_RESEND_API_KEY / POX_MAIL_FROM、smtp なら POX_SMTP_HOST/USER/PASS を設定してください。"
    )

# 接続の説明（指示書68 §4・§6）。POX_EXPLANATION が allowlist・on のとき、render_digest の鍵
# （POX_EXPLANATION_DIGEST_KEY）が無ければ本番は起動しない（POX_DEBUG=1 だけ開発用の鍵）。ログには設定の有無だけを出す。
import explanation as X_explanation
import explanation_gen as _xg
import explanation_store as _xs
_xs_boot = _xs.startup_check()
_xg_boot = _xg.startup_check()        # 本番で fixed・local なら起動しない（指示書69 §1-2）
if _xg_boot["generates"]:             # 版を上げたとき: 古い版の説明に印をつけるだけ（全体を作り直さない。§3）
    _xs.mark_superseded(_xg.version_key(_xg.get_backend()), db_path=os.environ.get("POX_DB", "pox.db"))
print(f"[explanation] backend={_xg_boot['backend']} daily_limit={_xs.daily_limit()}")
# 説明の生成の流れを本番につなぐ（指示書81）。POX_EXPLAIN_BACKEND が hf_jobs・local_http のときだけ作る（未設定なら作らない）。
# 設定のファイル・プロンプトの sha256・必要な環境変数が無ければ起動しない。ログには有無と版の頭だけを出す
import explain_service as _xsv
import pc_wait as _pc_wait                   # 同意を待つ人の印（指示書103 §2-3）
_xsv_boot = _xsv.startup_check()
print(f"[explain] {' '.join(f'{k}={v}' for k, v in _xsv_boot.items())} policy={_xsv.policy_problem() or 'ok'}")
print(f"[explanation] mode={_xs_boot['mode']} digest_key={_xs_boot['key']} digest_key_prev={_xs_boot['key_prev']} "
      f"import_route={'開いている' if _xs.ops_token_ok(os.environ.get(_xs.OPS_TOKEN_ENV)) else '閉じている'}")

# ── セッションCookie設定 ─────────────────────────────────────────────
# 有効期限は 30 日（auth_verify で session.permanent=True を張る）。既定では毎リクエストで
# 期限が延びる（スライディング）。POX_SECRET_KEY を差し替えると全 Cookie の署名が無効になり
# 全員ログアウトする（＝漏洩時に即差し替えてよい根拠・docs 参照）。
from datetime import timedelta as _timedelta
app.config.update(
    PERMANENT_SESSION_LIFETIME=_timedelta(days=30),
    SESSION_COOKIE_HTTPONLY=True,          # JS から Cookie を読ませない（XSS 緩和）
    SESSION_COOKIE_SAMESITE="Lax",         # クロスサイトの誤送出を抑止（CSRF 緩和）
    SESSION_COOKIE_SECURE=_PROD,           # 本番は HTTPS 限定。開発(POX_DEBUG=1)は False
)

# 規約（プライバシーポリシー）の版。terms.accepted に記録（§3-3）。
# ポリシー本文（最終更新）と揃える。本文差し替えは terms_hash が別途検出する。
# 2026-11: 6-2（接続の説明）を含む版。説明の同意はこの版に一本化した（指示書70 §4-3。指示書69 の 2026-11-expl-v1 を置き換え。
# すでに記録した 2026-11-expl-v1 の terms.accepted は消さない）。
# 2026-12: 5（データを扱う場所と、外部サービスの利用）・6-2（作る場所と送るもの・削除の方法）を改めた版（指示書103）。
TERMS_VERSION = "2026-12"

# Postgres 接続時は起動時にスキーマを初期化（冪等・再デプロイ安全）
if is_postgres():
    import schema
    schema.init()
    # v4 スキーマも初期化（既存テーブルと並存・非破壊）
    try:
        import schema_v4
        schema_v4.init_v4()
    except SystemExit:
        pass  # init_v4 は CLI 用に sys.exit する。起動時は握りつぶす
    except Exception as e:
        print(f"[app] v4 スキーマ初期化スキップ: {e}")
    # 指示書70 の確認（2026-11-11）: v5r4-B の登録と、指示書69 の別の表の行数を、件数だけログに出す（中身は出さない）。
    # POX_OPS_CLEAR_69_TABLES=1 のときだけ、数えた後に 69 の表の行を消す（行数を報告した後に KAORU が設定する）。
    import ops70
    for _line in ops70.startup_lines(os.environ, db_path=os.environ.get("POX_DB", "pox.db")):
        print(_line)

# ── 添付ファイルのアップロード設定 ──────────────────────────────
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10MB
UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "static", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "webp", "pdf", "txt", "csv", "zip"}


def _allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# ── 既存ルート ────────────────────────────────────────────────

def _debug_enabled():
    """開発コンソール等のゲート。本番（POX_DEBUG 未設定/0）では無効。"""
    return os.environ.get("POX_DEBUG", "0") == "1"


# ── 認証ゲート（指示書22）───────────────────────────────────────
# 本人限定データは「?id= を知っていること」ではなく「セッションに紐づく本人であること」
# で守る。セッションの subject_id を唯一の身元とし、クエリ/パス/本文の id は受け取っても
# よいが、一致しなければ 403、セッションが無ければ 401（404 で隠さない）。
# POX_DEBUG=1 は /dev・/ledger と同じく開発バイパス（セッション無しでも通す）。

def current_subject_id():
    """ログイン中の本人 subject_id（マジックリンク認証で張ったセッション）。未ログインなら None。"""
    return session.get("subject_id")


def _auth_error(code, msg):
    """認証失敗の JSON 応答。フロントは 401 を見て /login へ誘導する（白画面にしない）。"""
    from flask import make_response
    return make_response(jsonify({"error": msg, "auth_required": (code == 401)}), code)


def login_required(fn):
    """認証ゲート（指示書22）。セッションが無ければ 401 を返す。POX_DEBUG=1 は開発バイパス。
    本人一致（403）の判定は各エンドポイントが require_self() で行う。"""
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if current_subject_id() is None and not _debug_enabled():
            return _auth_error(401, "ログインが必要です")
        return fn(*args, **kwargs)

    return wrapper


def require_self(claimed_id):
    """権威ある本人 id を返す。セッションの subject_id を唯一の身元とし、claimed_id
    （クエリ/パス/本文の id）がそれと食い違えば 403 で abort する。セッションが無い場合は
    POX_DEBUG のときのみ claimed_id を信頼（login_required 通過後に呼ぶ前提）。"""
    sid = current_subject_id()
    if sid is None:
        return claimed_id  # DEBUG バイパス（login_required が許可済み）
    if claimed_id is not None and str(claimed_id) != str(sid):
        abort(_auth_error(403, "本人のみアクセスできます"))
    return sid


@app.get("/")
def index():
    # トップは「PoXとは」(about) に付け替え（指示書09 §3-5）。LP 相当の原稿は about に統合済み（指示書15）。
    # 旧 index コンソールは /dev に退避。
    return redirect("/about")


@app.get("/dev")
def dev_console():
    """旧トップの開発コンソール。POX_DEBUG=1 のときのみ表示（本番は 404）。"""
    if not _debug_enabled():
        abort(404)
    return render_template("index.html")


def _terms_hash() -> str:
    """規約本文（privacy.html）の SHA-256。版番号だけでは本文差し替えを検出できない（§3-3）。"""
    try:
        path = os.path.join(os.path.dirname(__file__), "templates", "privacy.html")
        with open(path, encoding="utf-8") as f:
            return sha256_hex(f.read())
    except Exception:  # noqa: BLE001
        return ""


def _safe_next(raw):
    """オープンリダイレクト防止: 同一サイト内パス（/... かつ //・スキーム無し）のみ許可。"""
    if not raw or not raw.startswith("/") or raw.startswith("//") or "://" in raw:
        return None
    return raw


@app.get("/login")
def login_page():
    nxt = _safe_next(request.args.get("next"))
    # 既にログイン済みなら、ログインフォームを見せず next かマイページへ（同一性はセッション）。
    sid = current_subject_id()
    if sid:
        return redirect(nxt or f"/mypage?id={sid}")
    # 401 で送られてきた元画面へ、ログイン後に戻れるように next を控える（指示書25 §4-2）。
    if nxt:
        session["login_next"] = nxt
    else:
        session.pop("login_next", None)
    return render_template("login.html")


@app.post("/auth/request")
def auth_request():
    """メールアドレスを受け取り、単回・15分有効のマジックリンクを送る（§3-1）。"""
    body = request.get_json(force=True, silent=True) or request.form.to_dict()
    email = (body.get("email") or "").strip()
    if not auth.is_valid_email(email):
        return jsonify({"error": "メールアドレスの形式が正しくありません"}), 400
    token = auth.issue_token(email, db_path=DB)
    link = request.url_root.rstrip("/") + "/auth/verify?token=" + token
    result = mailer.send_magic_link(email, link)
    out = {"sent": True}
    # 開発モード（SMTP 未設定）かつ POX_DEBUG=1 のときのみリンクを返す。本番では返さない。
    if result.get("dev") and _debug_enabled():
        out["dev_link"] = result.get("dev_link")
    return jsonify(out), 200


@app.get("/auth/verify")
def auth_verify():
    """マジックリンクを検証してセッションを張る。初回のみ台帳へ subject.created（§3-1）。
    ポリシーへの同意（terms.accepted）は、リンクを開いただけでは記録しない。その後の画面で「同意する」を押したときだけ
    （指示書103 §2-2）。"""
    token = request.args.get("token", "")
    email_hash = auth.consume_token(token, db_path=DB)
    if not email_hash:
        return render_template(
            "login.html",
            error="リンクが無効か、期限切れか、使用済みです。もう一度お試しください。",
        ), 400
    # アドレスの平文は保持していない。同一性は email_hash だけで採番・照合する（指示書26 §3）。
    subject_id, created = auth.get_or_create_identity_by_hash(email_hash, db_path=DB)
    session.permanent = True   # 30日の有効期限を適用（PERMANENT_SESSION_LIFETIME）
    session["subject_id"] = subject_id
    if created:
        # 初回のみ（§3-1 step4）。best-effort: 失敗してもログインは成立させる。
        try:
            append_event(subject_id, "subject.created",
                         {"subject_id": subject_id, "kind": "individual"}, db_path=DB)
        except Exception as e:  # noqa: BLE001
            app.logger.warning(f"[auth] 台帳書き込みskip（ログインは成立）: {e}")
    # 401 から誘導された場合は元画面へ戻す（同一ブラウザのみ・§4-2）。既定はマイページ。
    nxt = _safe_next(session.pop("login_next", None)) or f"/mypage?id={subject_id}"
    # いまの版のポリシーに同意していなければ、このログインで一度だけ同意の画面を出す（指示書70 §4-3）。
    # 初めての人には確認の画面、前の版に同意した人には更新の画面（指示書103 §1-4・§1-5。同じテンプレート）。
    session.pop("policy_prompted", None)
    if not _policy_consented(subject_id):
        return redirect("/policy-update?next=" + _urlquote(nxt, safe=""))
    return redirect(nxt)


@app.post("/auth/logout")
def auth_logout():
    session.pop("subject_id", None)
    return jsonify({"ok": True}), 200


@app.get("/api/me")
def api_me():
    """現在のセッション本人。フロントが操作の身元とログイン状態の把握に使う（指示書25 §2-3）。
    ログイン済み → 200 {subject_id}／未ログイン → 401 {auth_required:true}。
    個人情報は返さない（subject_id のみ）。プロフィール本体は公開ビューから取る。"""
    sid = current_subject_id()
    if sid is None:
        return jsonify({"auth_required": True}), 401
    return jsonify({"subject_id": sid}), 200


@app.get("/ledger/verify/<date>")
def ledger_verify(date):
    """日次アンカーの検証（§6-3）。保存 root をその日のイベントから再計算して照合。"""
    return jsonify(anchor.verify_date(date, db_path=DB)), 200


@app.get("/ledger/anchor/status")
def ledger_anchor_status():
    """最終アンカーの状態（指示書20 §3-1）。認証不要（公開情報）。

    strict=1（true/yes）のとき days_behind>=2 なら 503 を返す＝外形監視で停止を検知できる
    （cron-job.org が HTTP 失敗としてメール通知できる）。days_behind が None（アンカー皆無）
    や 1 以下なら 200。
    """
    st = anchor.anchor_status(db_path=DB)
    strict = (request.args.get("strict") or "").lower() in ("1", "true", "yes")
    # 是正（指示書20 追補）: アンカー皆無でもイベントがあれば異常＝503。空の台帳のみ 200。
    if strict and anchor.is_stale(db_path=DB):
        return jsonify(st), 503
    return jsonify(st), 200


def _anchor_token_ok():
    """POX_ANCHOR_TOKEN が設定され、X-Anchor-Token ヘッダが一致するか（外部スケジューラ用）。

    タイミング攻撃を避けるため secrets.compare_digest で定数時間比較する。
    """
    tok = os.environ.get("POX_ANCHOR_TOKEN", "")
    if not tok:
        return False
    return secrets.compare_digest(request.headers.get("X-Anchor-Token", ""), tok)


@app.post("/ledger/anchor")
def ledger_anchor():
    """日次 root を計算して anchor.published を追記する（§6）。

    起動経路は2つ:
      - Render Cron（render.yaml pox-anchor）や任意ランナーが scripts/daily_anchor.py を実行。
      - 無料の外部スケジューラ（cron-job.org / GitHub Actions 等）がこの endpoint を叩く。
        その場合は X-Anchor-Token ヘッダに POX_ANCHOR_TOKEN を付ける。POX_DEBUG=1 でも可。
    date を省略すると run_daily（最後のアンカー翌日〜当日をバックフィル）。date 指定は単日。
    """
    if not (_debug_enabled() or _anchor_token_ok()):
        abort(404)
    body = request.get_json(force=True, silent=True) or {}
    if body.get("date"):
        return jsonify(anchor.publish_anchor(body["date"], db_path=DB)), 200
    return jsonify(anchor.run_daily(db_path=DB)), 200


# 一時的に開けていた /ledger/admin/purge-accounts（消去）・/ledger/audit/inventory（棚卸し）は閉じた
# （指示書58 §2-4・指示書62 §4-1）。同じ処理はリポジトリ直下から CLI で実行できる:
#   scripts/purge_accounts.py・scripts/audit_inventory.py。/ledger/audit/match は照合の検証に使うので残す
#   （X-Anchor-Token で保護。指示書61 §2-5・62 §4-1）。


@app.get("/ledger/audit/legacy-boundary")
def ledger_audit_legacy_boundary():
    """削除の検証の legacy 境界を決める監査（scripts/audit_legacy_boundary.py と同じ処理）。

    Render の Shell が使えないため HTTP から実行できるようにしたもの。読み取りのみ（DB に書かない）。
    認証は /ledger/anchor と同じ: X-Anchor-Token ヘッダが POX_ANCHOR_TOKEN と一致しなければ 404。
    ?boundary_at=<UTC ISO8601>（省略時は #101 の main 反映時刻）。
    返すのは件数・推奨 seq・境界時刻と、不一致の合意の id（event_hash）と seq まで。本文は返さない。
    """
    if not (_debug_enabled() or _anchor_token_ok()):
        abort(404)
    _root = os.path.dirname(os.path.abspath(__file__))
    if _root not in sys.path:
        sys.path.insert(0, _root)          # scripts/ をリポジトリ直下から読む（起動ディレクトリに依らない）
    from scripts.audit_legacy_boundary import run_audit
    r = run_audit(request.args.get("boundary_at") or None, db_path=DB)

    def ids(rows):
        return [{"event_hash": m.get("event_hash") or _agreement_hash_at(m["seq"]), "seq": m["seq"]}
                for m in rows]
    return jsonify({
        "boundary_at": r["boundary_at"],
        "boundary_seq": r["boundary_seq"],
        "checked": r["checked"],
        "mismatch_count": len(r["mismatches"]),
        "recommended_seq": r["boundary_seq"] if not r["mismatches"] else None,
        "mismatches": ids(r["mismatches"]),
        "unresolved_count": len(r["unresolved"]),
        "unresolved": ids(r["unresolved"]),
        "verdict": r["verdict"],
    }), 200


@app.get("/ledger/audit/match")
def ledger_audit_match():
    """指定ペアの照合の内部値（指示書55-4 §2。閾値の校正の証拠として取る）。

    認証は inventory と同じ（X-Anchor-Token が一致しなければ 404）。**指定した 2 人だけ**を返し、
    一覧・横断はしない。**本文は返さない**（類似度・ゲート・寄与・総合と入口の判定だけ）。画面と
    /v4/match には引き続き数値を出さない。照合の検証に使うので残す（指示書62 §4-1。inventory・消去は閉じた）。
    記録は校正の証拠で、指標にしない。
    ?pair=<id_a>,<id_b> → a_to_b（a が照合したときの b）と b_to_a（その逆）。
    """
    if not (_debug_enabled() or _anchor_token_ok()):
        abort(404)
    ids = [x.strip() for x in (request.args.get("pair") or "").split(",") if x.strip()]
    if len(ids) != 2 or ids[0] == ids[1]:
        return jsonify({"error": "pair=<id_a>,<id_b>（異なる 2 人）が必要です"}), 400
    if not is_postgres():
        return jsonify({"error": "v4 は Postgres（DATABASE_URL）が必要です"}), 503
    from embedding_config import MODEL_TAG
    from match_config import MATCH_ENTRY_THRESHOLD
    store = _v4_store()
    a, b = ids
    return jsonify({
        "pair": ids, "model_tag": MODEL_TAG,
        "entry_threshold": MATCH_ENTRY_THRESHOLD,
        "threshold_scale": "g(cos) = (1 + cos) / 2 の加重べき乗平均（総合）に対する閾値。cos そのものではない",
        "a_to_b": _pair_detail(store, a, b, MODEL_TAG),
        "b_to_a": _pair_detail(store, b, a, MODEL_TAG),
        "v5": _pair_detail_v5(store, a, b, MODEL_TAG,
                              sentences=(request.args.get("detail") == "sentences")),
    }), 200


def _pair_detail_v5(store, a, b, model_tag, sentences=False):
    """段3（目的ごと・文単位）と共鳴の門の内部値（指示書61 §2-5）。本文は返さない。
    a_to_b: a の各目的が b を求める方向（補完A）／b_to_a: b の各目的が a を求める方向。
    各方向: purpose_id・resonance（向かう先どうしの g(cos) の最大）・gate_strength（gate_s×(1−gate_u)）・
    gate（門を立てたか）・gate_passed（門を通ったか）・complement（必須の文の充足。門で落ちたら null）。"""
    from matcher_v5 import audit_pair
    from match_config import RES_GATE_MIN, RES_THRESHOLD
    from matcher_v5 import SENTENCE_JUDGE_THRESHOLD
    sa, sb = _side_of(store, a, model_tag), _side_of(store, b, model_tag)
    out = {"res_gate_min": RES_GATE_MIN, "res_threshold": RES_THRESHOLD,
           "sentence_threshold": SENTENCE_JUDGE_THRESHOLD,
           "has_offer": {"a": sa["has_offer"], "b": sb["has_offer"]},
           **audit_pair(sa, sb)}
    if sentences:
        out["sentences"] = _sentence_audit(sa, sb)
    return out


def _sentence_audit(sa, sb):
    """detail=sentences（指示書63 段階1 PR-B）: 目的ごと・方向ごとの文単位の対。運営者がトークンで確かめるためだけの窓口
    （利用者の画面・公開 API は変えない）。必要像・与え像・現状の文は公開の範囲なので返す。生テキスト・根拠・
    evidence_span・generator は返さない。v4 の相手（与え像なし）は判定の単位が現状の全文なので best_source は
    「現状（全文）」で、g も全文に対する値。表示用に最も近い欄があれば display_field として**別に**添える。"""
    from matcher_v5 import judge_direction, sentence_detail
    out = []
    for direction, mine, other in (("a_to_b", sa, sb), ("b_to_a", sb, sa)):
        for p in mine["purposes"]:
            ok, _, info = judge_direction(p, other)
            d = sentence_detail(p, other)
            src = "与え像" if other.get("has_offer") else "現状（全文）"
            for row in d["sentences"]:
                row["best_source"] = src if row["best"] is not None else None
                if not other.get("has_offer"):
                    n = next((x for x in p.get("needs") or [] if x.get("text") == row["need"]), None)
                    slot = _state_slot_for(n.get("vec") if n else None, other)
                    if slot:
                        row["display_field"] = {"field": slot["label"], "text": slot["text"]}
            out.append({"purpose_id": p.get("purpose_id"), "direction": direction,
                        "sentences": d["sentences"], "top3": d["top3"],
                        "must_all_paired": d["must_all_paired"],
                        "gate": {k: info[k] for k in ("resonance", "gate_strength", "gate", "gate_passed")},
                        "complement": info["complement"], "passed": ok})
    return out


def _pair_detail(store, seeker, other, model_tag):
    """seeker が照合したときの other の内部値（/v4/match と同じ経路・同じ式。台帳・ledger_v4 に書かない）。"""
    from db_v4 import match_v4
    from matcher_v4 import effective_axis, passes_entry, public_axis
    from ledger import engaged_counterparts
    nec_id = _seeker_live_necessity_id(seeker, db_path=DB)
    out, numbers = None, {}
    if nec_id:
        try:
            out = _match_by_necessity(store, nec_id, model_tag=model_tag, write_ledger=False)
            from necessities import get_necessity
            n = get_necessity(nec_id, db_path=DB) or {}
            numbers = {k: n.get(k) for k in ("gate_s", "gate_u", "p_sharpness", "alpha", "beta")}
        except LookupError:
            out = None
    if out is None:
        try:
            out = match_v4(store, seeker, model_tag=model_tag, write_ledger=False)
            out["query_unit"] = "person"
            n = (store.get_bundle(seeker, model_tag) or {}).get("necessity") or {}
            numbers = {k: n.get(k) for k in ("gate_s", "gate_u", "gamma", "p_sharpness", "alpha", "beta")}
        except ValueError:
            return {"error": "照合する側の v4 ベクトルがありません"}
    r = next((x for x in out.get("results", []) if x["candidate_id"] == other), None)
    if r is None:
        return {"query_unit": out.get("query_unit"), "numbers": numbers,
                "error": "相手が照合の母集団にいません（同じ model_tag の有効なベクトルが無い）"}
    at = r["attribution"]
    keys = ("a_sim", "b_sim", "d_sim", "ga", "gb", "gd",
            "a_log_contrib", "b_log_contrib", "limiting_axis")   # c・γ は廃止（指示書56）
    # 「照合の結果」から外れる理由（入口以外）。値は bool だけ。
    bundle = (store.get_bundles([other], model_tag) or {}).get(other) or {}
    return {
        "query_unit": out.get("query_unit"),
        "numbers": numbers,
        "channels": {k: at.get(k) for k in keys},
        "score_A": r["score"],
        "score_B": r.get("score_b"),
        "passes_entry": passes_entry(r),
        "effective_axis": effective_axis(at),
        "public_axis": public_axis(at),
        "excluded": {
            "engaged": other in engaged_counterparts(seeker, db_path=DB),
            "not_linked": other not in _linked_ids([other]),
            "no_necessity": not ((bundle.get("necessity") or {}).get("necessity_text") or "").strip(),
        },
    }


def _agreement_hash_at(seq):
    """seq の台帳イベントの event_hash（監査の不一致行は talk_id を持つため、id は台帳から引く）。"""
    import ledger_events as le
    for e in le.get_events(db_path=DB):
        if e["seq"] == seq:
            return e["event_hash"]
    return None


@app.post("/seekers")
def post_seeker():
    """【閉鎖】旧 v3 登録の入口（指示書18 作業C）。

    表示の正を profiles_v4 に切り替えたため（作業B）、profiles/seekers にだけ書く
    この経路を新規登録の入口としては閉じた。ここから登録すると v4 と食い違い、
    「記録した内容と表示した内容の不一致」を再発させるため。

    登録は ①→ `/v4/drafts`（下書き）→ `/v4/drafts/<id>/confirm`（確定）を使う。
    dual-write 関数 `_dual_write_v4` は**削除せず保持**する（既存データの整合性と
    将来の移行判断のため）。
    """
    return jsonify({
        "error": "この登録経路は終了しました。登録ページから①→下書き→確定でご登録ください。",
        "moved_to": "/register",
    }), 410


@app.get("/seekers")
def get_seekers():
    """登録者一覧（公開）。**母集団は v4（profiles_v4）**で、本人と紐づいている人だけ（指示書55 §4-4）。

    返すのは id・表示名・一行紹介・意志・公開条件を満たす必要像の本文と、目的ごとの向かう先・必要像の文
    （v5。プロフィールと同じ公開の日時の閾値。指示書63 段階1）、力になれること（v5。与え像の公開の閾値より後の版。
    指示書64）、一覧に出す目的の見出し dests（v5 の人だけ。指示書70 §4-5）だけ（seeker 原文・数値・根拠は返さない）。
    - **本文をサーバーで切り詰めない**（以前の 40 文字切断をやめた。見た目の丸めは CSS 側）
    - **generation_status を返さない**（非本人に生成状態を出さない。指示書27）
    - ログイン中なら**自分を除く**（照合の結果と同じく、一覧も他の人の面）
    - 並びは登録順（中立）。件数は出さない（画面側）
    """
    me = current_subject_id()
    ids = [i for i in list_directory_ids(db_path=DB) if i != me]
    names = _resolve_names(ids, fallback=UNNAMED_LABEL)
    import handles
    hs = handles.get_many(ids, db_path=DB)        # リンクは /u/<ハンドル>（アドレス欄に生 id を出さない）
    rows = []
    for i in ids:
        pv = get_profile_view(i, db_path=DB) or {}
        pub = get_public_necessity(i)          # 数値なし・日時閾値ゲート済み
        prof = _card_profile(i, pv)            # 目的ごと（v5）・プロフィールと同じ閾値（指示書63 段階1 §4-5）
        rows.append({
            "id": i,
            "handle": hs.get(i),
            "name": names.get(i) or UNNAMED_LABEL,
            "one_liner": prof["one_liner"],
            "will": _text_of(pv.get("pursuing")),
            "necessity": (pub or {}).get("necessity_text") or "",
            "purposes": prof["purposes"],
            "offers": prof.get("offers") or [],    # 力になれること（v5・公開の閾値より後の版だけ。指示書64）
            # 一覧に出す目的の見出し（向かう先）。目的があるのは v5 の人だけ（_card_profile が offers を返すのは v5 の枝だけ）。
            # v4 の人は空（一行紹介だけを出す。指示書70 §4-5）
            "dests": [p["dest"] for p in prof["purposes"] if p.get("dest")] if "offers" in prof else [],
        })
    return jsonify(rows)


# 旧 v3 の照合（POST /match）は閉じた（指示書103 追補1 §1。外の AI を呼ぶ道をコードごと消す。使っている画面は無い）。

# ── v4 embedding接続システム（F章 / 非破壊で並存）────────────────────────────
# 既存 /seekers（v3.1）はそのまま（/match は閉じた。指示書103 追補1 §1）。v4 は profiles_v4 系テーブルを使う。
# Postgres（DATABASE_URL）必須: vector / JSONB / HNSW は SQLite 非対応。

import threading, time as _time

# 必要像フィールド（①各自AIが構造化と同時に生成し body に同梱する正式ルートのキー）
_NECESSITY_FIELDS = ("necessity_text", "gate_s", "gate_u", "p_sharpness",
                     "alpha", "beta", "evidence_span", "generator")


def _v4_store():
    """v4 用 PostgresStore を返す。Postgres でなければ 503 を投げる。"""
    from db_v4 import PostgresStore
    return PostgresStore(db_path=DB)


# ── 必要像の公開露出（指示書11）───────────────────────────────────────────────
# 公開してよいのは necessity_text と evidence_span のみ。数値（gate/gamma/p/α/β）は
# 公開しない。「今後の登録から」を generated_at の日時閾値で判定（既存分は非公開）。
# evidence_span は seeker 原文の引用のため、他人向けには出さず本人表示のみ（KH 判断・§7-3）。
_NECESSITY_PUBLIC_SINCE_DEFAULT = "2026-07-25T00:00:00+00:00"


def _necessity_public_since():
    from datetime import datetime, timezone
    raw = os.environ.get("POX_NECESSITY_PUBLIC_SINCE", _NECESSITY_PUBLIC_SINCE_DEFAULT)
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = datetime.fromisoformat(_NECESSITY_PUBLIC_SINCE_DEFAULT)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _fetch_necessity_public_cols(user_id):
    """store から公開列（necessity_text/evidence_span/generated_at）のみ取得。数値は取らない。"""
    if not is_postgres():
        return None
    try:
        from db_v4 import MODEL_TAG
        n = _v4_store().get_necessity_public(user_id, MODEL_TAG)
    except Exception:  # noqa: BLE001（表示は best-effort・照合や保存には影響させない）
        return None
    if not n or not (n.get("necessity_text") or "").strip():
        return None
    return n


def get_public_necessity(user_id):
    """他人向け公開版: 日時閾値を満たすときだけ necessity_text のみ返す（数値・根拠は返さない）。"""
    from datetime import timezone
    n = _fetch_necessity_public_cols(user_id)
    if n is None:
        return None
    gen = n.get("generated_at")
    if gen is None:
        return None
    if getattr(gen, "tzinfo", None) is None:
        gen = gen.replace(tzinfo=timezone.utc)
    if gen < _necessity_public_since():
        return None   # 「今後の登録から」＝閾値より前に生成された既存分は非公開
    return {"necessity_text": n["necessity_text"]}


def get_owner_necessity(user_id):
    """本人向け: 公開条件に関わらず necessity_text＋evidence_span（数値は出さない・§4-4）。"""
    n = _fetch_necessity_public_cols(user_id)
    if n is None:
        return None
    return {"necessity_text": n["necessity_text"], "evidence_span": n.get("evidence_span") or ""}


# ── プロフィールの v5 の本文（指示書63 段階1 PR-C）─────────────────────────────────
# 第三者に出す: 一行紹介・目的ごとの向かう先・手段・必要像（文・欠かせない要素）・関心。
# 目的ごとの必要像は、必要像と同じ公開の日時の閾値に従う（閾値より前の版は第三者に出さない。本人には出す）。
# 根拠・数値・生テキスト・generator は返さない。与え像（画面名「力になれること」）は、ポリシーに書き足した後
# （指示書64）、与え像の公開の閾値より後の版だけを第三者に出す（前の版は本人だけ）。
def _public_since_passed(ts) -> bool:
    from datetime import datetime, timezone
    if not ts:
        return False
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt >= _necessity_public_since()


# 力になれること（与え像）の公開（指示書64 §1-2）。ポリシーに書き足した時点（PR-64A のデプロイ）より後に作られた
# 版だけを第三者に出す（さかのぼって公開しない）。必要像の閾値とは別の値で、設定値として持ち、以後変えない。
_OFFER_PUBLIC_SINCE_DEFAULT = "2026-10-13T05:00:00+00:00"


def _offer_public_since():
    from datetime import datetime, timezone
    raw = os.environ.get("POX_OFFER_PUBLIC_SINCE", _OFFER_PUBLIC_SINCE_DEFAULT)
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        dt = datetime.fromisoformat(_OFFER_PUBLIC_SINCE_DEFAULT)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _offer_public(ts) -> bool:
    """この時刻に作られた与え像の版を第三者に出してよいか（閾値より後なら出す）。時刻が読めなければ出さない。"""
    from datetime import datetime, timezone
    if not ts:
        return False
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt >= _offer_public_since()


def _texts(items):
    out = []
    for x in items or []:
        t = str((x.get("文") if isinstance(x, dict) else x) or "").strip()
        if t:
            out.append(t)
    return out


def _v5_profile_block(user_id, owner=False):
    """v5 の人のプロフィールの本文。v5 でなければ None。
    owner=True は本人用（閾値に関わらず必要像・目的ごとの根拠・力になれること。数値は出さない）。
    第三者用は、必要像・力になれることをそれぞれの公開の閾値に従わせる（offers は閾値より後の版のときだけ）。"""
    try:
        import v5
        import necessities as _nec
        doc = v5.get_doc(user_id, db_path=DB)
        if not doc:
            return None
        live = {n["purpose_id"]: n for n in v5.live_necessities_v5(user_id, db_path=DB)}
    except Exception:  # noqa: BLE001（表示は best-effort・照合や保存には影響させない）
        return None
    purposes = []
    for p in doc.get("purposes") or []:
        n = live.get(p.get("purpose_id"))
        if n is None:
            continue                                   # 取り下げた目的は出さない
        needs = [{"text": str(x.get("文") or "").strip(), "must": bool(x.get("必須"))}
                 for x in (n.get("sentences") or []) if str(x.get("文") or "").strip()]
        public = _public_since_passed(n.get("created_at"))
        item = {"dest": str(p.get("向かう先") or ""), "means": str(p.get("手段") or "")}
        if owner:
            item.update(needs=needs, needs_public=public,
                        evidence=_nec.open_evidence(n["necessity_id"], db_path=DB) or "")
        else:
            item["needs"] = needs if public else None
        purposes.append(item)
    sm = doc.get("supporting_material") or {}
    out = {"one_liner": str(sm.get("一行紹介") or ""), "purposes": purposes, "interests": _texts(doc.get("関心"))}
    off = v5.latest_offer(user_id, db_path=DB) or {}
    offers, offers_public = _texts(off.get("sentences")), _offer_public(off.get("created_at"))
    if owner:
        out.update(offers=offers, offers_public=offers_public)
    elif offers_public and offers:
        out["offers"] = offers                     # 与え像の公開の閾値より後の版だけ（指示書64 §1-3）
    return out


def _v4_profile_input(body):
    """body から profiles_v4 の flat フィールド＋supporting_raw を組む。"""
    return {
        "will_text":      body.get("will_text", ""),
        "state_have":     body.get("state_have", ""),
        "state_can_type": body.get("state_can_type", ""),
        "state_bound":    body.get("state_bound", ""),
        "state_unsorted": body.get("state_unsorted", ""),
        "supporting_raw": body.get("supporting_raw") or {},
        **({"v5": body["v5"]} if body.get("v5") else {}),   # ①v5 の本文（宣言のハッシュ p2 に使う）
    }


# ①構造化プロンプト（v4.2 統合版）が出すネストJSONの現状スロット対応（src/db.py と一致）
_V4_STATE_MAP = {
    "state_have":     "持っているもの",
    "state_can_type": "できること_型",
    "state_bound":    "縛られているもの",
    "state_unsorted": "未分類",
}


def _normalize_v4_body(body):
    """
    ①v4.2 プロンプトのネストJSON（seeker/現状/supporting_material/necessity）を、
    /v4/seekers が期待するフラット body へ機械的に変換する（アダプタ）。

    - 既にフラットな body（seeker も necessity も無い＝curl テスト等）はそのまま返す（後方互換）。
    - 変換は「形を整えるだけ」。値の検証・クランプ（gate_s/u→[0,1] 等）・γ算出は
      下流の build_user_necessity / compute_gamma が従来どおり行う（無検証で信頼しない原則は不変）。
    - necessity ブロックが無ければ necessity_text も出ない → フォールバック経路に落ちる（従来通り）。
    """
    if not isinstance(body, dict):
        return body
    if "seeker" not in body and "necessity" not in body:
        return body  # 既にフラット

    seeker = body.get("seeker") or {}
    state = seeker.get("現状") or {}
    nec = body.get("necessity") or {}

    flat = {
        "user_id":        body.get("user_id") or body.get("id"),
        "will_text":      seeker.get("意志", ""),
        "supporting_raw": body.get("supporting_material") or body.get("supporting_raw") or {},
    }
    for eng, jp in _V4_STATE_MAP.items():
        flat[eng] = state.get(jp, "")
    # necessity ブロックをトップレベルへ展開（build_user_necessity は body 直下を読む）
    for k in _NECESSITY_FIELDS:
        if k in nec:
            flat[k] = nec[k]
    return flat


def _run_with_retry(fn, *, tries=3, base_delay=2.0):
    """指数バックオフ付きリトライ（2s→4s→8s）。最後の例外を送出する。"""
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001（生成/埋め込みの一過性障害を吸収）
            last = e
            if i < tries - 1:
                _time.sleep(base_delay * (2 ** i))
    raise last


# ── v5 の人を v4 の編集経路から守る（指示書63 段階1 PR-A）────────────────────────────
# v5 のプロフィールは「AI で作り直した JSON を貼る（新しい版になる）」でだけ変える。v4 の編集・再試行は、v5 の本文を
# 持たない入力で宣言（c1）と目的の無い必要像を書き、最後の目的の必要像を置き換えて照合から消していた（段階0 §0-1）。
V5_EDIT_BLOCKED = {"error": "v5_profile",
                   "message": "このプロフィールは、AI で作り直した JSON を貼ると新しい版になります。"}


def _is_v5_subject(sid) -> bool:
    """いまのプロフィールが v5 か（v5 の本文があるか、目的の付いた生きている必要像があるか）。"""
    try:
        import v5
        return bool(v5.get_doc(sid, db_path=DB)) or bool(v5.live_necessities_v5(sid, db_path=DB))
    except Exception:  # noqa: BLE001（判定できなければ v4 として扱う＝従来どおり）
        return False


def _v4_async_job(profile_id, profile_input, necessity, *, is_fallback,
                  final_status=None, publish_ledger=True):
    """
    非同期ジョブ（daemon スレッド）: 4ベクトル生成（＝照合の準備。外部依存＝埋め込みモデル）。
    生成状態は generation_status（preparing→ready / error）で追跡する。
    - user-supplied 経路: necessity は受付時に検証・保存済み → ベクトル化のみ。
    - final_status を渡すと、ベクトル化成功後に status を ready ではなくその値へ上書きする
      （編集再ベクトル化: 新ベクトル＋旧必要像＝needs_regeneration を維持。指示書08 §3-3）。

    スナップショット（本文の記録）は**このジョブでは作らない**（指示書35）。確定の事実として
    _ingest_v4_from_flat が同期・必須で保存済み。ベクトル化の失敗は本文の記録に影響しない。
    """
    from db_v4 import vectorize_profile_v4, GEN_ERROR
    if publish_ledger and _is_v5_subject(profile_id):
        # 防壁: v4 の編集・再試行の経路（台帳に書く）が v5 の人に届いたら、何も書かずに終える。
        # v5 の確定（publish_ledger=False）は全文ベクトルを作るためにこの処理を使うので通す。
        app.logger.warning(f"[v4-job] v5 のプロフィールには v4 の経路で書かない: {profile_id}")
        return
    store = _v4_store()
    try:
        if is_fallback or necessity is None:
            # fallback B は廃止（指示書28 §6-1）。サーバー側の必要像生成はしない。
            # 必要像は①が必ず出す前提。無い入力は受理側で弾くので、ここに来たら異常。
            store.set_generation_status(
                profile_id, GEN_ERROR,
                error="必要像がありません。①をやり直して必要像を含めて再送してください。")
            return
        if not _pc_send_allowed(profile_id):
            # いまの版のポリシーに同意するまで、文を PC に新しく送らない（指示書103 §2-3）。台帳の記録は前と同じに書き、
            # 計算（ベクトル）だけを待つ。同意したら _pc_catch_up が待っていた計算をする。
            _pc_wait.mark(profile_id, "v4", db_path=DB)
            if publish_ledger:
                _publish_profile_structured_best_effort(profile_id, profile_input)
                nid = _publish_necessity_best_effort(profile_id, profile_input, necessity, vectorize=False)
                if nid:
                    _pc_wait.mark(profile_id, f"nec:{nid}", db_path=DB)
            return
        _run_with_retry(
            lambda: vectorize_profile_v4(
                store, profile_id, profile_input, necessity["necessity_text"]))
        _state_slot_job(profile_id)      # 現状の欄ごと（表示で該当する欄を選ぶ。指示書61 §3-1）
        if final_status is not None:  # 編集経路: ready を上書きして needs_regeneration を維持
            store.set_generation_status(profile_id, final_status, error=None)
        # 下書き→確定の経路では台帳は confirm が同期で書き済み（生成元ピン留め等の付帯情報つき）。
        # その場合 publish_ledger=False で二重書きを避ける。旧 /v4/seekers 経路は従来どおり best-effort。
        if publish_ledger:
            # 主体の構造化時点を台帳へ（指示書17 §5-2/§5-3・best-effort・churn は関数側で防止）。
            _publish_profile_structured_best_effort(profile_id, profile_input)
            # 必要像を 1:N 台帳へ記録＋ベクトル化（指示書17 §7・best-effort・churn は関数側で防止）。
            _publish_necessity_best_effort(profile_id, profile_input, necessity)
    except Exception as e:  # noqa: BLE001
        try:
            store.set_generation_status(profile_id, GEN_ERROR, error=str(e)[:500])
        except Exception:
            pass
    # v4 の人の登録・編集でも、許可リストの組を積む（指示書84 §1-5。前は v5 の確定のときだけ積んでいた）。
    # v5 の人（全文ベクトルのためにここを通る）は _v5_sentence_job が積む
    if not _is_v5_subject(profile_id):
        _explanation_trigger(profile_id)


SNAPSHOT_SCHEMA_VERSION = "v4.3"   # スナップショットに記録するスキーマ版（指示書12改訂 §3-1）


def _save_snapshot(profile_id, profile_input, necessity):
    """再構造化の時点スナップショット（本文の記録）を**同期・必須**で保存する（指示書35 §2-2）。

    これは「照合の準備」ではなく「本文の記録」であり、確定の事実の側に属する。台帳の書き込みと
    同じ扱いにする＝**best-effort にしない**。DB 障害等で失敗したら例外を送出し、確定自体を
    失敗させる（本文なきハッシュを作らないため）。churn（前回と content_hash 同一）は
    save_snapshot が None を返すだけで例外ではない（呼び出し側は成功として扱う）。

    保存範囲（指示書35 §4）: 意志・現状4スロット・supporting_raw・必要像・各ハッシュに加えて
    view_overrides（「本人より」）も含める。ただし churn 判定（content_hash）の範囲は変えない
    ＝「本人より」だけの変更は新スナップショットを作らない（非対称・§4 で報告）。
    戻り値: 保存した snapshot_id（churn スキップなら None）。
    """
    from snapshots import save_snapshot
    from subject_ledger import profile_content_hash
    nec = necessity or {}
    doc5 = profile_input.get("v5")
    if doc5:
        # ①v5（指示書57）: 版のノードに目的ごとの必要像と与え像が並ぶように、本文の記録に載せる。
        nec = {**nec,
               "purposes": [{"purpose_id": p.get("purpose_id"), "向かう先": p.get("向かう先"),
                             "手段": p.get("手段"), "必要像": p.get("必要像") or []}
                            for p in (doc5.get("purposes") or [])],
               "与え像": doc5.get("与え像") or []}
    # churn 判定は content_hash に統一（指示書18 §2）。台帳 publish_profile_structured と
    # 同一の profile_content_hash を同じ profile_input から算出 → 計算範囲が完全に一致する。
    content_hash = profile_content_hash(profile_input)
    view_overrides = get_view_overrides(profile_id, db_path=DB)
    return save_snapshot(
        profile_id,
        will_text=profile_input.get("will_text", ""),
        state={k: profile_input.get(k, "") for k in
               ("state_have", "state_can_type", "state_bound", "state_unsorted")},
        supporting=profile_input.get("supporting_raw") or {},
        necessity=nec,
        content_hash=content_hash,
        src_input_hash=nec.get("src_input_hash"),   # 保持のみ（判定には使わない）
        view_overrides=view_overrides,
        schema_version=SNAPSHOT_SCHEMA_VERSION,
        db_path=DB,
    )


def _publish_profile_structured_best_effort(profile_id, profile_input):
    """構造化プロフィールの時点を台帳へ記録（指示書17 §5-2/§5-3・best-effort）。

    失敗しても登録・照合・ベクトル化本体に影響させない。churn は関数側で防止。
    individual のため members_after_hash は None。
    """
    try:
        from subject_ledger import publish_profile_structured
        publish_profile_structured(profile_id, profile_input, actor=profile_id, db_path=DB)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[profile.structured] 記録skip（本体は成功）: {e}")


def _publish_necessity_best_effort(profile_id, profile_input, necessity, vectorize=True):
    """必要像を 1:N 台帳（necessities）へ記録し、必要像ベクトルを実体化する（指示書17 §7）。

    失敗しても登録・照合・ベクトル化本体には一切影響させない（best-effort）。
    - origin='generated'（①プロンプト由来／サーバー②生成のいずれも差分導出）。
    - content_hash が直前と同一なら関数側で churn スキップ（編集の再ベクトル化で本文が
      変わらないケースを弾く）。
    - vectorize_necessity は build_vectors と同一の embed() を通す（本番 nomic／ローカル stub）。
    - vectorize=False（同意を待つ人。指示書103 §2-3）: 記録だけして、ベクトルを作らずに必要像の id を返す。
    """
    try:
        if not necessity:
            return None
        import necessities as _nec
        nec_in = {**necessity, "will_text": profile_input.get("will_text", "")}
        r = _nec.publish_necessity(
            profile_id, "subject", nec_in,
            origin="generated", generator=necessity.get("generator_name") or "",
            actor=profile_id, db_path=DB,
        )
        if not r.get("skipped"):
            if not vectorize:
                return r["necessity_id"]
            _nec.vectorize_necessity(r["necessity_id"], db_path=DB)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[necessity-1:N] 記録skip（本体は成功）: {e}")
    return None


def _spawn_v4_job(profile_id, profile_input, necessity, *, is_fallback,
                  final_status=None, publish_ledger=True):
    t = threading.Thread(
        target=_v4_async_job, args=(profile_id, profile_input, necessity),
        kwargs={"is_fallback": is_fallback, "final_status": final_status,
                "publish_ledger": publish_ledger}, daemon=True)
    t.start()


def _ingest_v4_from_flat(body, *, profile_id=None, publish_ledger=True):
    """
    フラット化済み body から v4 受付＋非同期ベクトル化を起動する共通処理
    （/v4/seekers と /seekers の dual-write が共有）。

    必要像フィールドがあれば正式ルート（build_user_necessity で検証・クランプ、
    γ は compute_gamma 算出）、無ければフォールバック（サーバー生成）。
    build_user_necessity の ValueError/TypeError は呼び出し側で 400 等に写す。
    戻り値: (profile_id, necessity or None, is_fallback)。
    """
    from db_v4 import receive_profile_v4, GEN_PREPARING
    from necessity_gen import build_user_necessity
    from pii_redaction import redact_for_storage

    pid = profile_id or body.get("user_id") or f"u_{uuid.uuid4().hex[:8]}"
    profile_input = _v4_profile_input(body)
    store = _v4_store()

    supplied = (body.get("necessity_text") or "").strip()
    is_fallback = not supplied

    necessity = None
    if not is_fallback:
        # 各自AI出力を無検証で信頼せず検証・クランプ。src_input_hash は保存後の
        # 再生成判定（get_profile 経由）と一致させるため同じ supporting_redacted を渡す。
        supporting_redacted, _ = redact_for_storage(profile_input.get("supporting_raw") or {})
        hash_profile = {**profile_input, "supporting_redacted": supporting_redacted}
        necessity = build_user_necessity(hash_profile, body)

    # 1) profiles_v4 に保存（同期）。
    receive_profile_v4(store, pid, profile_input, necessity,
                       generation_status=GEN_PREPARING)
    # 2) 時点スナップショット（本文の記録）を**同期・必須**で保存する（指示書35）。
    #    確定の事実であり、埋め込みモデル（外部依存）の稼働とは無関係。ベクトル化の前・かつ
    #    追記専用の台帳に content_hash を刻む前に本文を確定させる（本文なきハッシュを作らない）。
    #    失敗したら例外を送出＝確定自体を失敗させる（best-effort にしない）。churn（同一内容）は
    #    None を返すだけで例外ではない（下書き→確定・登録経路のみ。編集/retry は snapshot=False）。
    _save_snapshot(pid, profile_input, necessity)
    # 3) ベクトル化は非同期（失敗してよい。1〜2 は既に残っている）。snapshot はもう作らない。
    _spawn_v4_job(pid, profile_input, necessity, is_fallback=is_fallback,
                  publish_ledger=publish_ledger)
    return pid, necessity, is_fallback


def _dual_write_v4(profile_id, raw):
    """
    v3 登録（/seekers）と同時に、貼り付けJSONから v4(Nomic) 取り込みを非同期起動する。
    非破壊・ベストエフォート: v4 側の失敗は v3 登録に影響させない（呼び出し側で握る）。
    v4 形（seeker/necessity ネスト）でなく意志が空なら何もしない（旧v3.1 等はv4化しない）。
    v3 と同じ profile_id で揃える（二層が同一キーで対応）。
    """
    if not is_postgres():
        return False
    flat = _normalize_v4_body(raw)
    if not isinstance(flat, dict) or not (flat.get("will_text") or "").strip():
        return False  # v4 化する意志テキストが無い → v3 のみ
    # fallback B 廃止（§6-1）: 必要像が無ければ v4 化しない（サーバー生成しない）。
    if not (flat.get("necessity_text") or "").strip():
        return False
    _ingest_v4_from_flat(flat, profile_id=profile_id)
    return True


@app.post("/v4/seekers")
@login_required
def post_v4_seeker():
    """
    ①v4 の構造化出力を取り込む（F章 登録/更新）。二経路:

      A. 必要像フィールド同梱（各自AI生成・正式ルート）:
         build_user_necessity で **無検証で信頼せず** 範囲検証・クランプし、
         γ は compute_gamma で算出（供給 gamma は使わない）。受付で profile+necessity
         を同期保存（status=preparing）→ 202。ベクトル化は非同期。
      B. 必要像フィールド無し: 受け付けない（400。サーバーでは必要像を作らない。指示書28 §6-1・103 追補1 §1）。

    supporting_raw は保存するが embedding/② には redacted のみ渡す（I章）。
    s,u,γ,p,α,β は ② が所有。生ベクトルはレスポンスに含めない。
    """
    if not is_postgres():
        return jsonify({"error": "v4 は Postgres（DATABASE_URL）が必要です"}), 503
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "JSON が読めません"}), 400
    # ①v4.2 プロンプトのネストJSON（seeker/現状/necessity）も受理する（アダプタで平坦化）
    body = _normalize_v4_body(body)
    if not (body.get("will_text") or "").strip():
        return jsonify({"error": "will_text が必要です（意志が空です）"}), 400
    # fallback B 廃止（指示書28 §6-1）: 必要像フィールドが無い JSON は受理しない。
    if not (body.get("necessity_text") or "").strip():
        return jsonify({"error": "必要像がありません。①をやり直して必要像を含めて再送してください。"}), 400

    from db_v4 import GEN_PREPARING

    # id はセッション本人に束縛（選択肢1）。body の user_id は一致必須・不一致は 403。
    # DEBUG バイパス時のみ body / 新規採番にフォールバック。
    profile_id = require_self(body.get("user_id")) or f"u_{uuid.uuid4().hex[:8]}"
    try:
        profile_id, necessity, is_fallback = _ingest_v4_from_flat(body, profile_id=profile_id)
    except (ValueError, TypeError) as e:
        return jsonify({"error": f"必要像フィールド不正: {e}"}), 400
    except Exception as e:
        return jsonify({"error": f"受付失敗: {e}"}), 500

    resp = {
        "id": profile_id,
        "generation_status": GEN_PREPARING,
        "route": "fallback" if is_fallback else "user-supplied",
        "status_url": f"/v4/seekers/{profile_id}/status",
    }
    if necessity is not None:  # 正式ルートは受付時点で数値が確定（②所有分のみ返す）
        resp.update({
            "necessity_text": necessity["necessity_text"],
            "gate_s": necessity["gate_s"], "gate_u": necessity["gate_u"],
            "gamma": necessity["gamma"],
        })
    return jsonify(resp), 202


@app.get("/v4/seekers/<profile_id>/status")
@login_required
def get_v4_seeker_status(profile_id):
    """非同期生成の進捗（preparing / ready / error / needs_regeneration）を返す。

    本人限定（指示書22 / 27 §2-4）: セッション本人のみ自分の状態を見られる。
    generation_error は技術文字列なので利用者には返さない（§2-3。POX_DEBUG=1 のみ）。
    """
    require_self(profile_id)   # セッション本人と不一致は 403（401 は login_required が担保）
    if not is_postgres():
        return jsonify({"error": "v4 は Postgres（DATABASE_URL）が必要です"}), 503
    st = _v4_store().get_profile_status(profile_id)
    if st is None:
        return jsonify({"error": "プロフィールが見つかりません"}), 404
    out = {"id": profile_id, "generation_status": st.get("generation_status")}
    if _debug_enabled() and st.get("generation_error"):
        out["generation_error"] = st["generation_error"]
    return jsonify(out)


def _v4_input_of(profile):
    """保存してある v4 の行から、ベクトル化の入力を組み立てる（再試行と、同意の後の計算が使う）。"""
    return {
        "will_text":      profile.get("will_text", ""),
        "state_have":     profile.get("state_have", ""),
        "state_can_type": profile.get("state_can_type", ""),
        "state_bound":    profile.get("state_bound", ""),
        "state_unsorted": profile.get("state_unsorted", ""),
        "supporting_raw": profile.get("supporting_raw") or {},
    }


NO_NECESSITY_RETRY = "必要像がありません。サーバーでは必要像を作りません。登録をやり直してください（構造化のプロンプトで必要像を含めて作り、貼り付けてください）。"


@app.post("/v4/seekers/<profile_id>/retry")
@login_required
def retry_v4_seeker(profile_id):
    """
    失敗した非同期生成を再試行する。保存済み necessity があれば再ベクトル化のみ。
    無ければ、サーバーで必要像を作らず、登録のやり直しを案内する（指示書103 追補1 §1。ジョブは起こさない）。

    本人限定（指示書22 / 27 §2-4）: 他人の id で再試行を起動できないようゲートする。
    """
    require_self(profile_id)   # セッション本人と不一致は 403（401 は login_required が担保）
    if _is_v5_subject(profile_id):
        return jsonify(V5_EDIT_BLOCKED), 409
    if not is_postgres():
        return jsonify({"error": "v4 は Postgres（DATABASE_URL）が必要です"}), 503
    store = _v4_store()
    from db_v4 import GEN_PREPARING, MODEL_TAG

    profile = store.get_profile(profile_id)
    if profile is None:
        return jsonify({"error": "プロフィールが見つかりません"}), 404

    profile_input = _v4_input_of(profile)
    necessity = store.get_necessity(profile_id, MODEL_TAG)
    if necessity is None:            # サーバーで必要像を作らない（指示書103 追補1 §1）。登録のやり直しへ
        return jsonify({"error": NO_NECESSITY_RETRY, "register_url": "/register"}), 409

    store.set_generation_status(profile_id, GEN_PREPARING, error=None)
    _spawn_v4_job(profile_id, profile_input, necessity, is_fallback=False)
    return jsonify({
        "id": profile_id, "generation_status": GEN_PREPARING,
        "route": "user-supplied",
        "status_url": f"/v4/seekers/{profile_id}/status",
    }), 202


# ── 下書きと承認の動線（指示書28 段階1）─────────────────────────────────────────
# ①の出力JSONは貼った瞬間には台帳に載せず、まず下書き（通常DB・第三者非公開・削除自由）へ。
# 「確定」で初めて台帳へ profile.structured + necessity.published を書き、その後にベクトル化。
# 台帳が先・外部依存（埋め込み）が後（§1-2）。

def _draft_preview(draft):
    """下書きの表示用サマリ（本人が確認する材料）。生の payload も返す（本人限定）。"""
    return {
        "draft_id": draft["draft_id"],
        "subject_id": draft["subject_id"],
        "owner_kind": draft["owner_kind"],
        "target_intent_id": draft.get("target_intent_id"),
        "attempt_n": draft["attempt_n"],
        "status": draft["status"],
        "payload": draft["payload"],
        "rejections": draft.get("rejections", []),
        "updated_at": draft["updated_at"],
        **_handle_hint(draft),
        **_purpose_hint(draft),
    }


def _v5_numbers(nums):
    """①v5 の目的ごとの数値 {gate_s, gate_u}（c4）。範囲と型は v5.validate（規則 15）が確かめ済みで、範囲外・数値で
    ない値は登録できない（**丸めない**。指示書62-b §1-1 で、以前の範囲合わせを拒否に変えた）。ここでは float に
    そろえるだけ（int の 0 と float の 0.0 で内容ハッシュの正準形が変わるため）。alpha・beta は使わない（指示書61）。"""
    import v5
    nums = nums if isinstance(nums, dict) else {}
    for key in v5.GATE_KEYS:
        err = v5._gate_error(0, key, nums.get(key, v5._MISSING))
        if err:                                              # 検証をすり抜けた場合の防壁（丸めずに止める）
            raise ValueError(err)
    return {"gate_s": float(nums["gate_s"]), "gate_u": float(nums["gate_u"])}


def _confirm_v5_ledger(pid, doc, assigned, prof, draft):
    """①v5 の確定（指示書57 段2）: 与え像の版 → 目的ごとの necessity.published（c3・purpose_id・offer_hash）
    → 消えた目的の必要像を necessity.retired → 本文の保存 → 文単位ベクトル（非同期）。"""
    import v5
    import necessities as _nec
    offer = v5.save_offer(pid, doc.get("与え像") or [], db_path=DB)
    # 生成元の記録（穴A・指示書61 §4-3）: generator はモデルの系統に丸めた値、generator_tag は <source>/<系統>。
    # どちらも payload の値で、内容ハッシュの対象ではない。
    family = _nec.normalize_generator(str(doc.get("generator") or ""))
    generator_tag = f"{v5.source_of(doc)}/{family}" if family else v5.source_of(doc)
    published = []
    for purpose_id, p in assigned:
        nec_in = {**_v5_numbers(p.get("数値")), "will_text": str(p.get("向かう先") or ""),
                  "evidence_span": str(p.get("根拠") or "")}
        r = _nec.publish_necessity(
            pid, "subject", nec_in, origin="generated", generator=family,
            source_snapshot_hash=prof.get("content_hash"), generator_tag=generator_tag,
            attempt_n=draft["attempt_n"], actor=pid, db_path=DB,
            purpose_id=purpose_id, sentences=p.get("必要像") or [], offer_hash=offer["offer_hash"],
            purpose_kind=v5.purpose_kind_of(p))           # c5（指示書70）: 本人が選んだ目的の種類（無ければ null）
        if not r.get("skipped") and r.get("prev_necessity"):
            # 必要像の文の配列（文・順）が同じ目的の前の版と同じなら、前の版のベクトルを紐づけ直す（埋め込みを呼ばない。
            # 種類・必須・数値だけが変わった版。指示書70 §3-5）。文が 1 つでも違えば、文単位ベクトルの作業が作り直す
            prev = v5.necessity_body(r["prev_necessity"], db_path=DB) or {}
            if [str(x.get("文") or "") for x in prev.get("sentences") or []] == \
                    [str(x.get("文") or "") for x in p.get("必要像") or []]:
                v5.copy_sentence_vectors("necessity", r["prev_necessity"], r["necessity_id"], db_path=DB)
        published.append(r)
    keep = {purpose_id for purpose_id, _ in assigned}
    for n in v5.live_necessities_v5(pid, db_path=DB):
        if n["purpose_id"] not in keep:                     # 目的が消えた（対応が取れなかった）
            _nec.retire_necessity(n["necessity_id"], actor=pid, db_path=DB)
    v5.save_doc(pid, doc, db_path=DB)
    threading.Thread(target=_v5_sentence_job, args=(pid, offer), daemon=True).start()
    return published


def _v5_sentence_job(pid, offer):
    """文単位ベクトル（必要像の文＝query／与え像の文＝passage）を作る。失敗しても確定は成立済み。
    いまの版のポリシーに同意するまで作らない（文を PC に送らない。指示書103 §2-3。同意したら _pc_catch_up が作る）。"""
    if not _pc_send_allowed(pid):
        _pc_wait.mark(pid, "v5", db_path=DB)
        return
    try:
        import v5
        import necessities as _nec
        from embedding_config import MODEL_TAG
        for n in v5.live_necessities_v5(pid, db_path=DB):
            if not v5.get_sentence_vectors("necessity", n["necessity_id"], MODEL_TAG, db_path=DB):
                v5.save_sentence_vectors("necessity", n["necessity_id"], [x["文"] for x in n["sentences"]],
                                         MODEL_TAG, _nec._default_embed, db_path=DB)
        if not v5.get_sentence_vectors("offer", offer["offer_id"], MODEL_TAG, db_path=DB):
            o = v5.get_offer(offer["offer_id"], db_path=DB) or {"sentences": []}
            v5.save_sentence_vectors("offer", offer["offer_id"], [x["文"] for x in o["sentences"]],
                                     MODEL_TAG, _nec._default_embed, db_path=DB)
        # 共鳴の門（指示書61）: 目的ごとの向かう先。与え像が 0 文なら現状の欄も（表示で該当する欄を選ぶ）。
        v5.save_dest_vectors(pid, MODEL_TAG, _nec._default_embed, db_path=DB)
        # 関心の文（指示書65-B §3・追補 §2）。照合にも表示にも使わない（将来の計測用）
        v5.save_interest_vectors(pid, MODEL_TAG, _nec._default_embed, db_path=DB)
        _state_slot_job(pid)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[v5-sentences] 文単位ベクトルの作成に失敗（確定は成立済み）: {e}")
    # 接続の説明（指示書69 §3。off なら何もしない）。説明の入力はベクトルを使わないので、ベクトルの作成に失敗しても積む（指示書84 §1-5）
    _explanation_trigger(pid)


def _state_slot_job(sid):
    """現状の欄ごとのベクトル（表示用。判定には使わない）。公開プロフィールの欄の文で作る。失敗しても何も壊さない。
    いまの版のポリシーに同意するまで作らない（文を PC に送らない。指示書103 §2-3）。"""
    try:
        if not _pc_send_allowed(sid):
            _pc_wait.mark(sid, "slots", db_path=DB)
            return
        import v5
        import necessities as _nec
        from embedding_config import MODEL_TAG
        pv = get_profile_view(sid, db_path=DB) or {}
        v5.save_state_slot_vectors(sid, [_text_of(pv.get(k)) for k, _ in STATE_SLOTS], MODEL_TAG,
                                   _nec._default_embed, db_path=DB)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[state-slots] 現状の欄のベクトルの作成に失敗（照合には影響しない）: {e}")


_STATE_SLOT_PENDING = set()


def _backfill_state_slots(sid):
    """欄ごとのベクトルがまだ無い v4 の人の分を、裏で一度だけ作る（照合の応答は待たせない）。
    テスト（TESTING）では動かさない（合成ベクトルを上書きしないため）。"""
    if app.config.get("TESTING") or sid in _STATE_SLOT_PENDING:
        return
    _STATE_SLOT_PENDING.add(sid)

    def run():
        try:
            _state_slot_job(sid)
        finally:
            _STATE_SLOT_PENDING.discard(sid)
    threading.Thread(target=run, daemon=True).start()


def _purpose_hint(draft):
    """①v5 の再構造化: 前の目的との対応の提案（本人が確認する。指示書57 §1-2）。"""
    import v5
    if draft.get("owner_kind") != "subject" or not v5.is_v5(draft.get("payload")):
        return {}
    sid = draft["subject_id"]
    prev = v5.get_doc(sid, db_path=DB) or {}
    labels = {p.get("purpose_id"): p.get("向かう先") for p in (prev.get("purposes") or [])}
    existing = [{"purpose_id": p, "label": labels.get(p) or ""}
                for p in v5.list_purposes(sid, db_path=DB) if v5.is_live_purpose(sid, p, db_path=DB)]
    return {"v5": True, "existing_purposes": existing,
            "purpose_mapping": v5.suggest_mapping(sid, draft["payload"], db_path=DB)}


def _handle_hint(draft):
    """確定の前に見せるハンドルの材料（指示書55-2 PR-D）。個人の下書きで、まだハンドルが無い人だけ。
    初期値は①の出力の "id"（英数字のハンドルネーム。指示書30 で宙に浮いていた値）を使う。"""
    if draft.get("owner_kind") != "subject":
        return {}
    import handles
    if handles.get_handle(draft["subject_id"], db_path=DB):
        return {"needs_handle": False}
    raw = str((draft.get("payload") or {}).get("id") or "")
    try:
        suggestion = handles.normalize(raw)
    except handles.HandleError:
        suggestion = ""
    # 初期値が既に使われていれば、確認画面を開いた時点で知らせる（指示書62-b §1-4）。出すのは使われているか否かだけ。
    taken = False
    if suggestion:
        try:
            handles.check(suggestion, draft["subject_id"], db_path=DB)
        except handles.HandleTaken:
            taken = True
        except handles.HandleError:
            pass
    return {"needs_handle": True, "handle_suggestion": suggestion, "handle_taken": taken}


@app.post("/v4/drafts")
@login_required
def post_draft():
    """①の出力JSON（または raw_text）を下書きに保存する（貼るたびに attempt_n +1・§3-2）。
    台帳には書かない。raw_text は ``` 除去・スマートクォート正規化・JSON パースをサーバ側で行う。"""
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "JSON が読めません"}), 400
    raw_text = body.get("raw_text")
    repairs = []
    if raw_text is not None:
        try:
            parsed, repairs = parse_registration_text_report(raw_text)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
    else:
        parsed = {k: v for k, v in body.items() if k != "user_id"}
    import v5
    if v5.is_v5(parsed):
        # ①v5: 受信の検証規則（改訂2 §3・指示書60）。通らなければ保存せず、理由を 1 行で返す。
        # 根拠の検査は JSON の supporting_material.生テキストで行う（「本人の語り」の別欄は廃止）。
        ok, why = v5.validate(parsed)
        if not ok:
            return jsonify({"error": why}), 400
    else:
        flat = _normalize_v4_body(parsed)
        if not (flat.get("will_text") or "").strip():
            return jsonify({"error": "will_text が必要です（意志が空です）"}), 400
    subject_id = require_self(body.get("user_id"))
    if not subject_id:
        return jsonify({"error": "ログインが必要です"}), 401
    draft = drafts.save_draft(subject_id, parsed, owner_kind="subject", db_path=DB)
    out = _draft_preview(draft)
    if repairs:
        # 形式を自動で補正したことを本人に見せる（指示書62 §1-2。黙って直さない）。補正の有無は下書き・台帳に
        # 残さない（この応答にだけ載せる）。配列の [ ] を補ったときは要素の区切りを推測しているので、要素数も見せる。
        out["repairs"] = repairs
        out["array_counts"] = _array_counts(parsed)
    return jsonify(out), 201


def _array_counts(doc):
    """確認画面で見せる配列の要素数（補正したときの確かめ用）。"""
    sm = doc.get("supporting_material") if isinstance(doc.get("supporting_material"), dict) else {}
    purposes = doc.get("purposes") if isinstance(doc.get("purposes"), list) else []

    def n(x):
        return len(x) if isinstance(x, list) else None
    return {"purposes": n(purposes),
            "必要像": [n((p or {}).get("必要像")) if isinstance(p, dict) else None for p in purposes],
            "与え像": n(doc.get("与え像")), "関心": n(doc.get("関心")), "生テキスト": n(sm.get("生テキスト"))}


@app.get("/v4/drafts/mine")
@login_required
def get_my_drafts():
    """本人の下書き一覧（確定前も確定済みも含む・本人限定）。"""
    subject_id = current_subject_id() or require_self(request.args.get("id"))
    return jsonify({"drafts": [_draft_preview(d) for d in drafts.list_drafts(subject_id, db_path=DB)]})


@app.get("/v4/drafts/<draft_id>")
@login_required
def get_draft_by_id(draft_id):
    d = drafts.get_draft(draft_id, db_path=DB)
    if d is None:
        return jsonify({"error": "下書きが見つかりません"}), 404
    require_self(d["subject_id"])   # 他人の下書きは 403
    return jsonify(_draft_preview(d))


@app.delete("/v4/drafts/<draft_id>")
@login_required
def delete_draft_by_id(draft_id):
    d = drafts.get_draft(draft_id, db_path=DB)
    if d is None:
        return jsonify({"deleted": True}), 200   # 冪等
    require_self(d["subject_id"])
    drafts.delete_draft(draft_id, db_path=DB)
    return jsonify({"deleted": True}), 200


def _can_touch_draft(d):
    """下書きを操作できるか（本人 or コミュニティメンバー）。403 のとき False。"""
    if d["owner_kind"] == "intent":
        from member_ledger import active_members_from_events
        me = current_subject_id()
        if _debug_enabled():
            return True
        return me is not None and me in active_members_from_events(d["subject_id"], db_path=DB)
    # 個人の下書きは本人のみ（require_self は不一致で 403 abort する）
    require_self(d["subject_id"])
    return True


@app.post("/v4/drafts/<draft_id>/reject")
@login_required
def reject_draft(draft_id):
    """拒否理由を下書きに記録する（台帳には載せない・§5-2）。
    種別: fact_error（事実誤認→再生成の入力）/ discomfort（違和感→gate_u 引き上げ）。
    個人の下書きは本人、コミュニティの下書きはメンバーが記録できる。"""
    d = drafts.get_draft(draft_id, db_path=DB)
    if d is None:
        return jsonify({"error": "下書きが見つかりません"}), 404
    if not _can_touch_draft(d):
        return jsonify({"error": "この下書きを操作する権限がありません"}), 403
    body = request.get_json(force=True, silent=True) or {}
    kind = (body.get("kind") or "").strip()
    if kind not in ("fact_error", "discomfort"):
        return jsonify({"error": "kind は fact_error または discomfort"}), 400
    try:
        drafts.add_rejection(draft_id, kind, body.get("note") or "",
                             by=current_subject_id() or "", db_path=DB)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    d2 = drafts.get_draft(draft_id, db_path=DB)
    return jsonify(_draft_preview(d2)), 200


@app.post("/v4/drafts/<draft_id>/confirm")
@login_required
def confirm_draft(draft_id):
    """個人の「確定」（§2-2）。台帳に profile.structured + necessity.published を **同期で**
    書き（台帳が先）、その後にベクトル化を非同期で回す（外部依存が後・§1-2）。
    ベクトル化の成否は台帳に影響しない。"""
    d = drafts.get_draft(draft_id, db_path=DB)
    if d is None:
        return jsonify({"error": "下書きが見つかりません"}), 404
    require_self(d["subject_id"])
    if d["owner_kind"] != "subject":
        return jsonify({"error": "この下書きは個人の確定対象ではありません"}), 400
    if not is_postgres():
        return jsonify({"error": "v4 は Postgres（DATABASE_URL）が必要です"}), 503
    # 同じ下書きの確定は 1 回だけ効く（指示書110 §3）。同じ人の確定を一つずつにし、鍵の中で下書きを読み直す。
    # すでに確定していれば、何も書かずに「確定しました」を返す（返事が届かずに押し直したとき・二つが同時に来たとき）。
    # 前の確定が途中で止まっていたら（下書きは確定の最後に confirmed にする）、ここで残りを終える
    cbody = request.get_json(force=True, silent=True) or {}
    with drafts.confirm_lock(d["subject_id"], db_path=DB):
        d = drafts.get_draft(draft_id, db_path=DB)
        if d is None:
            return jsonify({"error": "下書きが見つかりません"}), 404
        if d["status"] == "confirmed":
            return _confirm_already(d, cbody)
        return _confirm_draft_locked(draft_id, d, cbody)


def _confirm_already(d, cbody):
    """すでに確定した下書き（指示書110 §3）。何も書かない。ハンドルが付いていなければ、付いていないと伝える。"""
    import handles
    pid = d["subject_id"]
    h = handles.get_handle(pid, db_path=DB)
    return jsonify({
        "id": pid, "draft_id": d["draft_id"], "confirmed": True, "already_confirmed": True,
        "handle": h, "handle_lost": bool(not h and (cbody.get("handle") or "").strip()),
        "attempt_n": d["attempt_n"], "route": None, "unchanged": False, "history_added": None,
        "status_url": f"/v4/seekers/{pid}/status",
    }), 202


def _confirm_draft_locked(draft_id, d, cbody):
    import v5
    v5_doc = None
    if v5.is_v5(d["payload"]):
        v5_doc = {k: v for k, v in d["payload"].items() if k != "_narrative"}
        # 与え像の確認（指示書60 §3）: 本人が外した文を除く（外すだけ。足す・書き換えは受け付けない）。
        # 外すのは再生成ではないので attempt_n は変えない（下書きはそのまま）。0 文でも確定できる。
        keep = cbody.get("offer_keep")
        v5_doc = v5.keep_offers(v5_doc, keep if isinstance(keep, list) else None)
        ok, why = v5.validate(v5_doc)
        if not ok:
            return jsonify({"error": why}), 400
        flat = v5.to_flat(v5_doc)
    else:
        if _is_v5_subject(d["subject_id"]):
            # v5 の人が v4 の JSON で作り直すと、目的の無い必要像が目的の必要像を置き換えてしまう（PR-A の防壁）。
            return jsonify({"error": "v5_profile",
                            "message": "このプロフィールは v5 です。AI で作り直した v5 の JSON を貼ってください。"}), 409
        flat = _normalize_v4_body(d["payload"])
    if not (flat.get("will_text") or "").strip():
        return jsonify({"error": "will_text が空です。①をやり直してください"}), 400
    # fallback B 廃止（§6-1）: 必要像が無ければ確定させない（①をやり直す）。
    if not (flat.get("necessity_text") or "").strip():
        return jsonify({"error": "必要像がありません。①をやり直して必要像を含めて再送してください。"}), 400

    # ハンドル（指示書55-2 PR-D）: 登録時に確定（必須）。未設定の人は確定の本文で受け取り、書式と
    # 重複をここで確かめる（書き込みは確定の最後）。設定済みの人には求めない（不変）。
    import handles
    new_handle = None
    if handles.get_handle(d["subject_id"], db_path=DB) is None:
        try:
            new_handle = handles.check(cbody.get("handle") or "", d["subject_id"], db_path=DB)
        except handles.HandleError as e:
            return jsonify({"error": f"ハンドル: {e}", "field": "handle"}), 400
        except handles.HandleTaken as e:
            return jsonify({"error": f"ハンドル: {e}", "field": "handle"}), 409

    # 違和感(discomfort)の拒否があれば gate_u を引き上げる（§5-1）。ingest より前に反映し、
    # 照合に使う v4 ストア側の必要像にも同じ値が入るようにする（fact_error はここでは動かさない）。
    n_discomfort = drafts.count_rejections(d, "discomfort")
    if n_discomfort and flat.get("gate_u") is not None:
        flat["gate_u"] = drafts.gate_u_after_discomfort(flat["gate_u"], n_discomfort)

    # ①v5: 目的にサーバーの不変 id を振る（本人が確かめた対応 purpose_map。無ければ提案どおり）。
    assigned = []
    if v5_doc is not None:
        mapping = cbody.get("purpose_map")
        if not isinstance(mapping, dict):
            mapping = v5.suggest_mapping(d["subject_id"], v5_doc, db_path=DB)
        assigned = v5.assign_purposes(d["subject_id"], v5_doc, mapping, db_path=DB)
        flat["v5"] = {**v5_doc, "purposes": [{**p, "purpose_id": pid} for pid, p in assigned]}

    # プライバシーポリシー同意の証跡（確定時に記録・best-effort。従来 /seekers で記録していた分）。
    # 照合の計算（PC に文を送るジョブ）より先に記録する（指示書103 §2-3。同意した人の文だけを送る門を、このジョブも通る）。
    pid0 = d["subject_id"]
    if cbody.get("privacy_policy_agreed"):
        try:
            record_policy_consent(pid0, str(cbody.get("privacy_policy_version") or ""), db_path=DB)
        except Exception as e:  # noqa: BLE001
            app.logger.warning(f"[policy-consent] 記録skip（確定は成功）: {e}")

    # 登録時の同意は 1 つ（利用規約・プライバシーポリシー。接続の説明を含む。指示書70 §4-1・§4-3）。
    # いまの版を terms.accepted に記録する（すでに記録していれば書かない）。この確定のジョブが全部を作り直すので、
    # 前に待っていた計算はしない（印は消す。指示書103 §2-3）。
    if cbody.get("privacy_policy_agreed"):
        try:
            _record_policy_consent(pid0, catch_up=False)
            _pc_wait.clear(pid0, db_path=DB)
        except Exception as e:  # noqa: BLE001
            app.logger.warning(f"[policy-consent] terms.accepted 記録skip（確定は成功）: {e}")

    # 受付（profiles_v4 / derived_necessity へ）＋ベクトル化ジョブ起動（非同期）。
    # 台帳は confirm が同期で書くので、ジョブ側の台帳書き込みは抑止（publish_ledger=False）。
    try:
        pid, necessity, is_fallback = _ingest_v4_from_flat(
            flat, profile_id=d["subject_id"], publish_ledger=False)
    except (ValueError, TypeError) as e:
        return jsonify({"error": f"必要像フィールド不正: {e}"}), 400

    # ── 台帳が先（同期・確定イベント）──────────────────────────────
    from subject_ledger import publish_profile_structured
    import necessities as _nec
    profile_input = _v4_profile_input(flat)
    # profile.structured（生成元）を書き、その content_hash を必要像のピン留めに使う（§3-1）。
    prof = publish_profile_structured(pid, profile_input, actor=pid, db_path=DB)
    if v5_doc is not None:
        _confirm_v5_ledger(pid, flat["v5"], assigned, prof, d)
    elif necessity is not None:
        sm = profile_input.get("supporting_raw") or {}
        seeking = sm.get("求めている") or ""                       # §3-3: content_hash に含める
        prompt_ver = ((d["payload"].get("_meta") or {}).get("source")) or ""
        model_fam = _nec.normalize_generator(necessity.get("generator_name") or "")
        generator_tag = f"{prompt_ver}/{model_fam}" if prompt_ver else model_fam
        nec_in = {**necessity, "will_text": profile_input.get("will_text", ""), "seeking": seeking}
        _nec.publish_necessity(
            pid, "subject", nec_in, origin="generated",
            generator=necessity.get("generator_name") or "",
            seeking=seeking, source_snapshot_hash=prof.get("content_hash"),
            generator_tag=generator_tag, attempt_n=d["attempt_n"],
            actor=pid, db_path=DB)

    handle_lost = False
    if new_handle:
        try:
            handles.set_handle(d["subject_id"], new_handle, db_path=DB)
        except (handles.HandleTaken, handles.HandleImmutable) as e:   # 確認と書き込みの間に取られた
            app.logger.warning(f"[handle] 設定できませんでした（確定は成功・後から設定可）: {type(e).__name__}")
            handle_lost = handles.get_handle(d["subject_id"], db_path=DB) is None   # 画面で伝える（指示書110 §3）
    drafts.set_status(draft_id, "confirmed", db_path=DB)
    # churn（指示書35 §3）: 内容が前回と同一なら台帳もスナップショットも記録されない（仕様どおり）。
    # 「何も起きなかった」ように見えないよう、確定時に利用者へ伝える材料を返す。
    # 指示書110 §3: 前の確定が途中で止まっていて、その時に書いた時点だった（下書きを貼った後の記録）なら、
    # 「変更がない」とは言わない（履歴には、その時に足されている）
    unchanged = bool(prof.get("skipped")) and not _structured_after(pid, d.get("updated_at"))
    return jsonify({
        "id": pid, "draft_id": draft_id, "confirmed": True, "handle_lost": handle_lost,
        "handle": handles.get_handle(pid, db_path=DB),
        "attempt_n": d["attempt_n"],
        "route": "fallback" if is_fallback else "user-supplied",
        "unchanged": unchanged,
        "history_added": not unchanged,
        "status_url": f"/v4/seekers/{pid}/status",
    }), 202


def _structured_after(subject_id, since):
    """subject の最後の profile.structured が since（下書きを最後に貼った時）より後か（指示書110 §3）。分からなければ False。"""
    from ledger import _at
    import ledger_events as le
    t = _at(since)
    if t is None:
        return False
    evs = [e for e in le.get_events(type_="profile.structured", actor=subject_id, db_path=DB)
           if (e.get("payload") or {}).get("subject_id") == subject_id]
    last = _at(evs[-1].get("at")) if evs else None
    return bool(last and last >= t)


def _seeker_live_necessity_id(seeker_id, *, db_path=None):
    """seeker 本人の、ベクトル化済みで生きている最新の必要像 id（無ければ None・§7-5）。"""
    dbp = db_path or DB
    try:
        from necessities import get_live_necessities, query_vectors
        live = [n for n in get_live_necessities(seeker_id, db_path=dbp)
                if query_vectors(n["necessity_id"], db_path=dbp)]
        if not live:
            return None
        return max(live, key=lambda n: n["n"])["necessity_id"]
    except Exception:  # noqa: BLE001
        return None


def _match_by_necessity(store, necessity_id, *, model_tag, top_k=None, write_ledger=True,
                        db_path=None):
    """必要像を query 単位として候補をランキング（§7-5）。matcher 内部は不変（rank_candidates）。

    必要像レコード（query 側2本＋数値）＋ owner 主体の will_passage（1:1）で seeker 束を組む。
    未ベクトル化・owner 束欠落など前提が欠ければ LookupError（呼び出し側が人起点へフォールバック）。
    """
    dbp = db_path or DB
    from necessities import get_necessity, query_vectors
    from matching_necessity import rank_for_necessity

    nec = get_necessity(necessity_id, db_path=dbp)
    if not nec:
        raise LookupError("necessity が見つかりません")
    qv = query_vectors(necessity_id, db_path=dbp)
    if not qv:
        raise LookupError("necessity が未ベクトル化です")
    owner = nec["owner_ref"]
    owner_bundle = store.get_bundle(owner, model_tag)
    if not owner_bundle or "will_passage" not in (owner_bundle.get("vectors") or {}):
        raise LookupError("owner の主体ベクトルがありません")
    owner_wp = owner_bundle["vectors"]["will_passage"]
    owner_sp = owner_bundle["vectors"].get("state_passage")      # 方向 B（指示書55 §4-3）

    cand_ids = store.candidate_ids(owner, model_tag)
    cand_bundles = store.get_bundles(cand_ids, model_tag)
    cand_list = [(cid, b["vectors"]) for cid, b in cand_bundles.items()]

    numbers = {k: nec.get(k) for k in ("gate_s", "gate_u", "p_sharpness", "alpha", "beta")}
    results = rank_for_necessity(numbers, qv, owner_wp, cand_list, top_k=top_k,
                                 owner_state_passage=owner_sp)

    if write_ledger:
        for r in results:
            attr = r["attribution"]
            try:
                store.write_ledger(owner, r["candidate_id"], "match_ranked", {
                    "score": r["score"], "limiting_axis": attr["limiting_axis"],
                    "a_sim": attr["a_sim"], "b_sim": attr["b_sim"], "d_sim": attr.get("d_sim"),
                    "model_tag": model_tag, "necessity_id": necessity_id,
                    "query_unit": "necessity",
                })
            except Exception:  # noqa: BLE001
                pass

    return {"seeker_id": owner, "necessity_id": necessity_id, "query_unit": "necessity",
            "model_tag": model_tag, "results": results, "pool_size": len(cand_list),
            "numbers": numbers}


@app.post("/v4/match")
@login_required
def post_v4_match():
    """
    本人を起点に v4 エンジンで照合する（E章）。ledger_v4 に監査記録。
    **本人のみ**（指示書55 PR-A: 以前は未認証で body の seeker_id を信じていた）。
    **応答に `score`・`attribution`（チャネル別の値）を入れない**。返すのは候補の id と
    「最も効いた軸」の名前だけで、**並びは中立（id 順）**。数値は内部でのみ使う。
    """
    if not is_postgres():
        return jsonify({"error": "v4 は Postgres（DATABASE_URL）が必要です"}), 503
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "JSON が読めません"}), 400
    seeker_id = require_self((body.get("seeker_id") or "").strip() or None)
    if not seeker_id:
        return jsonify({"error": "seeker_id が必要です"}), 400
    top_k = body.get("top_k")

    from db_v4 import match_v4
    from embedding_config import MODEL_TAG
    store = _v4_store()

    # §7-5: query 単位を必要像へ。明示 necessity_id か、seeker 本人の生きた必要像があれば
    # 必要像起点で照合し、無い/未ベクトル化なら人起点へフォールバック（個人は同一結果）。
    nec_id = body.get("necessity_id") or _seeker_live_necessity_id(seeker_id, db_path=DB)
    if body.get("necessity_id") and not _can_use_necessity(body["necessity_id"], seeker_id):
        return jsonify({"error": "この必要像で照合する権限がありません"}), 403
    # stub（意味を持たない擬似ベクトル）の間は照合の結果を出さない（指示書55-2 B-1-2）。
    if not _matching_available():
        return jsonify({"status": "unavailable", "results": [],
                        "reason": "照合の準備中です（埋め込みのモデルが設定されていません）"}), 200
    # 照合の中で移行しない（指示書103 追補1 §1。移行には必要像が要り、サーバーでは必要像を作らない）。
    # v3 だけの人は v4 の必要像が無いので、下の no_necessity（言語化への案内）を返す。

    # 現行タグのベクトルを持たない人（モデルの切替の途中）は、**その人だけ**照合から外す（指示書65B-1。以前は 1 人でも
    # いると全員の照合を止めていた＝自分の判定が他人の登録で変わる）。候補は現行タグの行だけから取るので、他の人は
    # もともと候補に入らない。外したことはシステムの状態として伝える（その人の情報は出さない）。
    stale = store.missing_tag_ids(MODEL_TAG)
    if seeker_id in stale:
        return jsonify({"status": "unavailable", "results": [],
                        "reason": "照合の準備中です（あなたの登録の埋め込みを作り直しています）"}), 200
    # 必要像が無い人は照合しない（言語化への導線を出す。指示書55 §2-2）。
    if not nec_id and not ((store.get_necessity(seeker_id, MODEL_TAG) or {}).get("necessity_text") or "").strip():
        return jsonify({"status": "no_necessity", "results": []}), 200
    try:
        out = _v5_match_response(store, seeker_id, MODEL_TAG)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": f"照合失敗: {e}"}), 500
    if stale - {seeker_id}:
        out["partial_pool"] = True          # 照合の準備が済んでいない登録者がいる（人数・誰かは出さない）
    return jsonify(out)


def _matching_available():
    """照合の結果を出せるか。stub のときは出さない（POX_DEBUG=1 の開発時だけ出す）。"""
    import embedding_config
    return embedding_config.BACKEND != "stub" or _debug_enabled()


def _linked_ids(ids):
    """ids のうち auth_identities に行がある（＝本人と紐づいている）もの（指示書55 §0-3）。"""
    ids = list(ids)
    if not ids:
        return set()
    from db_connect import get_connection
    ph = ",".join(["%s"] * len(ids))
    try:
        with auth._connect(DB) as con:
            rows = con.execute(f"SELECT subject_id FROM auth_identities WHERE subject_id IN ({ph})",
                               tuple(ids)).fetchall()
    except Exception:  # noqa: BLE001
        return set()
    return {r[0] for r in rows}


def _text_of(v):
    if isinstance(v, (list, tuple)):
        return " / ".join(str(x) for x in v if str(x).strip())
    return str(v or "").strip()


def _state_text(pv):
    """公開プロフィールの現状（4 スロット）を 1 つの本文にする。切り詰めない。"""
    pv = pv or {}
    return " / ".join(t for t in (_text_of(pv.get(k)) for k in
                                  ("state_have", "state_can_type", "state_bound", "state_unsorted")) if t)


@app.get("/api/connections/reason")
@login_required
def connection_reason():
    """承認の場面で見せる「なぜこの人か」（指示書55-5 §1・指示書57 §2-3）。照合の結果と同じ根拠
    （軸の名前＋引用の対。数値なし）。

    - **申し出に保存した版の参照から再計算**する（根拠のコピーは保存しない）。申し出た側の必要像・
      与え像は申し出た時点の版（necessity_ref・offer_ref）、受けた側は現在の版を使う。
    - 申し出・承認待ち・接続中の相手に限る（任意の人の照合を引けると除外や横断禁止を迂回できる）。
    - 判定の入口では切らない（説明のため）。照合できない（stub・切替中・ベクトルなし）ときは reason なし。
    """
    me = require_self(request.args.get("me"))
    other = (request.args.get("with") or "").strip()
    if not other or other == me:
        return jsonify({"error": "with が必要です"}), 400
    from ledger import connection_state, request_refs
    if connection_state(me, other, db_path=DB) not in ("pending_out", "pending_in", "connected"):
        return jsonify({"error": "申し出・接続の相手についてだけ見られます"}), 403   # 見送った・見送られた相手も不可
    # 照合できない（可用性）ときは、根拠が無いのとは別に伝える（指示書65B-6・65-B §5「いま照合できません」）
    if not is_postgres() or not _matching_available():
        return jsonify({"reason": None, "status": "unavailable"}), 200
    from embedding_config import MODEL_TAG
    store = _v4_store()
    # 2 人のどちらかが現行タグのベクトルを持たないときだけ根拠を出さない（他の人の切替で止めない。指示書65B-1）
    if store.missing_tag_ids(MODEL_TAG) & {me, other}:
        return jsonify({"reason": None, "status": "unavailable"}), 200
    mine = _side_of(store, me, MODEL_TAG)
    theirs = _side_of(store, other, MODEL_TAG)
    # 申し出た側の版の参照（その目的・その時点の与え像）で上書きする。参照が今の版と違えば「申し出の時点」の照合。
    current = True
    for who, side in ((me, mine), (other, theirs)):
        ref = request_refs(who, me if who == other else other, db_path=DB)
        if ref:
            _apply_refs(side, ref, MODEL_TAG)
            current = current and _ref_is_current(who, ref)
    # 照合と同じ判定（共鳴の門 → 必須の文の充足）。成立していない方向は出さない（指示書61 §3-2）。
    from matcher_v5 import judge_direction
    a = b = None                                   # 通った目的と引用の対（方向ごとに最初に通った目的）
    for p in mine["purposes"]:
        ok, prs, _ = judge_direction(p, theirs)
        if ok:
            a = (p, prs)
            break
    for q in theirs["purposes"]:
        ok, prs, _ = judge_direction(q, mine)
        if ok:
            b = (q, prs)
            break
    element = False
    if not a and not b:
        # 関わっている組（申し出中・承認待ち・接続中）は、上層が不成立でも要素の対を「要素で応える」として出す
        # （指示書65-B §1-3。下層の表示のフラグによらない）。判定は下層と同じ 1 組ごと・現行の閾値。数値なし・g の順にしない。
        a, b = _element_pairs(mine, theirs, own=True), _element_pairs(theirs, mine)
        element = True
        if not a and not b:
            return jsonify({"reason": None}), 200
    a_pairs = [{"kind": "fill_mine", "mine": x["need"], "theirs": x["offer"]} for x in (a[1] if a else [])]
    b_pairs = [{"kind": "fill_theirs", "mine": x["offer"], "theirs": x["need"]} for x in (b[1] if b else [])]
    axis = "element" if element else ("mutual" if (a_pairs and b_pairs) else "fill")
    # 承認は自分の引き受けの判断なので、補完B（相手が求めていること）を先に出す。
    own_gate_closed = bool(element and a and a[0].get("_own_gate_closed"))
    if element:
        chosen = b_pairs + a_pairs
    else:
        chosen = (b_pairs[:1] + a_pairs[:1]) if axis == "mutual" else (b_pairs or a_pairs)
    items = _reason_items(chosen, mine, theirs, context="approval")
    # 受信箱のカード（指示書63 段階1 §4-2）: 方向ごとの目的（v4 は意志）と、必要像の文の「欠かせない要素」の印。
    for it in items:
        if it["kind"] == "fill_theirs":
            q = b[0]
            it["purpose_label"] = "相手の目的" if q.get("purpose_id") else "相手の意志"
            it["purpose_text"] = _purpose_text(other, q)
            it["must"] = _need_required(q, it["need"])
        else:
            p = a[0]
            it["purpose_label"] = _my_purpose_label(me, p)
            it["purpose_text"] = _purpose_text(me, p)
            it["must"] = _need_required(p, it["need"])
            if own_gate_closed:
                from match_config import OWN_GATE_LABEL
                it["label"] = OWN_GATE_LABEL           # 自分の目的の門の結果だけをラベルに（指示書65B-3）
    _mark_noindex()
    # basis: current＝両者とも現在の版で照合した／offer_time＝申し出の時点の版を含む（申し出の後に作り直した）。
    return jsonify({"reason": {"axis": axis, "reasons": items, "current_profile": current,
                               "basis": "current" if current else "offer_time"}}), 200


# ── 申し出る前の根拠（指示書65B-4）────────────────────────────────────────────────────
PREVIEW_RATE = (30, 600)          # 閲覧者ごとに 600 秒で 30 回まで（一覧の総なめを防ぐ）
_PREVIEW_HITS = {}
_PREVIEW_LOCK = threading.Lock()
# 関わっている組（申し出中・承認待ち・接続中）。上層の印は、この組にだけ出す（指示書67）。
ENGAGED_STATES = ("pending_out", "pending_in", "connected")


def _engaged(me, other):
    from ledger import connection_state
    return connection_state(me, other, db_path=DB) in ENGAGED_STATES


PREVIEW_PREPARING = "要素単位の照合は準備中です"
PREVIEW_NONE = "あなたの必要に応える文は見つかりませんでした"
PREVIEW_UNAVAILABLE = "いま照合できません"


def _preview_allowed(me):
    """閲覧者ごとの回数の上限（直近 PREVIEW_RATE[1] 秒で PREVIEW_RATE[0] 回まで）。"""
    import time
    limit, window = PREVIEW_RATE
    now = time.time()
    with _PREVIEW_LOCK:
        hits = [t for t in _PREVIEW_HITS.get(me, []) if now - t < window]
        if len(hits) >= limit:
            _PREVIEW_HITS[me] = hits
            return False
        hits.append(now)
        _PREVIEW_HITS[me] = hits
    return True


@app.get("/api/connections/preview")
@login_required
def connection_preview():
    """申し出る前の根拠（指示書65B-4）。**常に「自分 × 相手」**（自分はセッションの本人。任意の 2 人は引けない）。

    返すのは、閲覧者自身の必要像の文 × 相手の公開の文のうち、判定を通った対だけ（数値なし）。
    - 2 人の版だけで決まる（母集団に依存しない）。見送りが効いている相手には出さない（403）
    - 閲覧者に目的（必要像）が無ければ返さない（no_profile）
    - 下層の表示が閉じている間は、上層（欠かせない要素をすべて覆う）で通った対だけ。無ければ「要素単位の照合は準備中です」
    - 上層の印の保留（指示書67。`POX_UPPER_BADGE_SCOPE=related`・既定）: 下層が閉じている間、関わっていない組
      （申し出中・承認待ち・接続中でない）には、上層の成否によらず「要素単位の照合は準備中です」を返す
      （成立しないことも読み取られないよう、上層が通らなかったときと同じ応答にする）
    - 下層の表示が開いているときは要素の対（自分の目的の門が閉じた要素一致はラベルつき）。無ければ
      「あなたの必要に応える文は見つかりませんでした」
    - 相手の文は公開の日時の閾値に従う（与え像の版が閾値より前なら、文を出さない。つながるのカードと同じ）
    - レート制限（閲覧者ごと）
    """
    me = require_self(request.args.get("me"))
    other = (request.args.get("with") or "").strip()
    if not other or other == me:
        return jsonify({"error": "with が必要です"}), 400
    from ledger import connection_state, restricted_pair
    state = connection_state(me, other, db_path=DB)
    if restricted_pair(me, other, db_path=DB):         # 見送り・接続の終わり・受けない（指示書109 §2-3・§3）
        return jsonify({"error": "この相手の根拠は出せません"}), 403
    if not _preview_allowed(me):
        return jsonify({"error": "しばらくしてからもう一度お試しください"}), 429
    _mark_noindex()
    if not is_postgres() or not _matching_available():
        return jsonify({"status": "unavailable", "message": PREVIEW_UNAVAILABLE, "reasons": []}), 200
    from embedding_config import MODEL_TAG
    from match_config import OWN_GATE_LABEL, lower_layer_open, upper_badge_scope
    from matcher_v5 import elements, judge_direction
    store = _v4_store()
    if store.missing_tag_ids(MODEL_TAG) & {me, other}:
        return jsonify({"status": "unavailable", "message": PREVIEW_UNAVAILABLE, "reasons": []}), 200
    mine = _side_of(store, me, MODEL_TAG)
    if not mine["purposes"]:
        return jsonify({"status": "no_profile", "message": None, "reasons": []}), 200
    lower_open = lower_layer_open()
    if not lower_open and upper_badge_scope() == "related" and state not in ENGAGED_STATES:
        # 上層の印の保留（指示書67）: 関わっていない組には上層の成否を出さない。上層が通らなかったときと同じ応答。
        return jsonify({"status": "none", "message": PREVIEW_PREPARING, "reasons": []}), 200
    theirs = _side_of(store, other, MODEL_TAG)
    items = []
    for p in mine["purposes"]:
        ok, prs, info = judge_direction(p, theirs)
        if lower_open:
            closed = not info["gate_passed"]
            pairs = [{"need": r["text"], "offer": r["offers"][0]} for r in elements(p, theirs) if r["offers"]]
        else:
            closed, pairs = False, (prs if ok else [])            # 閉じている間は上層で通った対だけ
        cards = [{"kind": "fill_mine", "mine": x["need"], "theirs": x["offer"]} for x in pairs]
        for it in _reason_items(cards, mine, theirs, context="card"):
            it["purpose_label"] = _my_purpose_label(me, p)
            it["purpose_text"] = _purpose_text(me, p)
            it["must"] = _need_required(p, it["need"])
            if closed:
                it["label"] = OWN_GATE_LABEL
            items.append(it)
    if not items:
        return jsonify({"status": "none", "message": PREVIEW_NONE if lower_open else PREVIEW_PREPARING,
                        "reasons": []}), 200
    return jsonify({"status": "ok", "message": None, "reasons": items,
                    "layer": "element" if lower_open else "upper"}), 200


def _element_pairs(need_side, give_side, own=False):
    """要素の対（下層。指示書65-B §1-3）: need_side の目的のうち、並び順で最初に対を持つ目的と、その対。
    対は必要像の文の並び順に、相手の文は相手の並び順で最初に通るもの（g の順にしない）。
    門（65B-3）: 自分の目的（own=True）は門が閉じても比べ、閉じたことを目的に印す（ラベル用）。
    相手の目的は、門が閉じたら従来どおり使わない（相手の門の結果を出さない）。"""
    from matcher_v5 import elements, judge_direction
    for p in need_side.get("purposes") or []:
        closed = not judge_direction(p, give_side)[2]["gate_passed"]
        if closed and not own:
            continue
        rows = [r for r in elements(p, give_side) if r["offers"]]
        if rows:
            return {**p, "_own_gate_closed": closed}, [{"need": r["text"], "offer": r["offers"][0]} for r in rows]
    return None


def _ref_is_current(sid, ref):
    """申し出に保存した版の参照が、いまの版（その目的の生きている必要像・最新の与え像）と同じか。"""
    import v5
    if ref.get("necessity_ref"):
        live = {n["purpose_id"]: n["necessity_id"] for n in v5.live_necessities_v5(sid, db_path=DB)}
        if live.get(ref.get("purpose_id")) != ref["necessity_ref"]:
            return False
    if ref.get("offer_ref") and (v5.latest_offer(sid, db_path=DB) or {}).get("offer_id") != ref["offer_ref"]:
        return False
    return True


def _need_required(purpose, text):
    return any(bool(n.get("required")) for n in (purpose.get("needs") or []) if n.get("text") == text)


def _purpose_text(sid, purpose):
    """目的の向かう先（v5）。v4 の人（目的なし）は意志の文。"""
    if purpose.get("label"):
        return purpose["label"]
    if purpose.get("purpose_id"):
        import v5
        doc = v5.get_doc(sid, db_path=DB) or {}
        t = next((p.get("向かう先") for p in (doc.get("purposes") or [])
                  if p.get("purpose_id") == purpose["purpose_id"]), None)
        if t:
            return str(t)
    pv = get_profile_view(sid, db_path=DB) or {}
    return _text_of(pv.get("will_where") or pv.get("pursuing"))


def _my_purpose_label(sid, purpose):
    """「あなたの目的 N」（プロフィールの番号と同じ。目的が 1 つなら番号なし）。v4 は「あなたの意志」。"""
    pid = purpose.get("purpose_id")
    if not pid:
        return "あなたの意志"
    import v5
    doc = v5.get_doc(sid, db_path=DB) or {}
    live = {n["purpose_id"] for n in v5.live_necessities_v5(sid, db_path=DB)}
    order = [p.get("purpose_id") for p in (doc.get("purposes") or []) if p.get("purpose_id") in live]
    if len(order) <= 1 or pid not in order:
        return "あなたの目的"
    return f"あなたの目的 {order.index(pid) + 1}"


def _apply_refs(side, ref, model_tag):
    """申し出に保存した版の参照で、片側の目的と与え像を差し替える（その時点の版で再計算するため）。
    必須の印と門の値（gate_s・gate_u）はその版の必要像の行から読む（指示書61。以前は必須を落としていた）。"""
    import v5
    if ref.get("necessity_ref"):
        vecs = v5.get_sentence_vectors("necessity", ref["necessity_ref"], model_tag, db_path=DB)
        if vecs:
            row = v5.necessity_body(ref["necessity_ref"], db_path=DB) or {}
            req = [bool((x or {}).get("必須")) for x in (row.get("sentences") or [])]
            pid = ref.get("purpose_id")
            dest = v5.get_sentence_vectors("dest", pid, model_tag, db_path=DB) if pid else []
            side["purposes"] = [{
                "purpose_id": pid, "label": "", "necessity_id": ref["necessity_ref"],
                "needs": [{"text": t, "vec": v, "required": req[i] if i < len(req) else False}
                          for i, (t, v) in enumerate(vecs)],
                "dest_vec": dest[0][1] if dest else side.get("will_vec"),
                "gate_s": row.get("gate_s"), "gate_u": row.get("gate_u")}]
    if ref.get("offer_ref"):
        vecs = v5.get_sentence_vectors("offer", ref["offer_ref"], model_tag, db_path=DB)
        if vecs:
            side["offers"], side["has_offer"] = [{"text": t, "vec": v} for t, v in vecs], True


# ── 照合の段3（指示書57・61）: 目的ごと・文単位・共鳴の門 ───────────────────────────
STATE_SLOTS = (("state_have", "持っているもの"), ("state_can_type", "できること（型）"),
               ("state_bound", "縛られているもの"), ("state_unsorted", "未分類"))


def _side_of(store, sid, model_tag, bundle=None):
    """照合の片側: 目的ごとの必要像の文と、与え像の文（ベクトル付き）、向かう先と門の値。

    v5 の人は文単位ベクトル。v4 の人（または文単位ベクトルがまだ無い人）は「目的 1 つ・与え像なし」と
    して読み、必要像の全文ベクトルと、与え像の代わりに現状（state_passage）を使う（v4 互換）。
    共鳴の門（指示書61）: 目的ごとの向かう先のベクトル（"dest"）。無ければ意志の全文（will_symmetric）で代える。
    v4 の人は意志の全文を向かう先とする。現状の欄ごとのベクトル（"state"）があれば、表示で該当する欄を選ぶのに使う。
    """
    import v5
    if bundle is None:
        bundle = store.get_bundle(sid, model_tag)
    vecs4 = (bundle or {}).get("vectors") or {}
    will_vec = vecs4.get("will_symmetric")
    doc = v5.get_doc(sid, db_path=DB) or {}
    labels = {p.get("purpose_id"): str(p.get("向かう先") or "") for p in (doc.get("purposes") or [])}
    # 並びは登録した目的の順（プロフィールの番号と同じ）。必須の優先度の変更（65B-7）で版が新しくなっても動かさない。
    rank = {pid: i for i, pid in enumerate(labels)}
    purposes = []
    for n in sorted(v5.live_necessities_v5(sid, db_path=DB), key=lambda x: rank.get(x["purpose_id"], len(rank))):
        vecs = v5.get_sentence_vectors("necessity", n["necessity_id"], model_tag, db_path=DB)
        if not vecs:
            continue
        req = [bool((x or {}).get("必須")) for x in n["sentences"]]
        dest = v5.get_sentence_vectors("dest", n["purpose_id"], model_tag, db_path=DB)
        purposes.append({"purpose_id": n["purpose_id"], "label": labels.get(n["purpose_id"], ""),
                         "necessity_id": n["necessity_id"],
                         "needs": [{"text": t, "vec": v, "required": req[i] if i < len(req) else False}
                                   for i, (t, v) in enumerate(vecs)],
                         "dest_vec": dest[0][1] if dest else will_vec,
                         "gate_s": n.get("gate_s"), "gate_u": n.get("gate_u")})
    offers, offer_id = [], None
    off = v5.latest_offer(sid, db_path=DB)
    if off:
        vecs = v5.get_sentence_vectors("offer", off["offer_id"], model_tag, db_path=DB)
        if vecs:
            offers, offer_id = [{"text": t, "vec": v} for t, v in vecs], off["offer_id"]
    has_offer = bool(offers)
    # 与え像の文を第三者（つながるの根拠）に引用してよいか（指示書64 §1-3）。判定には使わない。
    offer_public = _offer_public((off or {}).get("created_at"))
    if not purposes and bundle:
        nec = bundle.get("necessity") or {}
        text = (nec.get("necessity_text") or "").strip()
        if text and vecs4.get("necessity_query"):
            purposes = [{"purpose_id": None, "label": "", "necessity_id": None,
                         "needs": [{"text": text, "vec": vecs4["necessity_query"], "required": False}],
                         "dest_vec": will_vec, "gate_s": nec.get("gate_s"), "gate_u": nec.get("gate_u")}]
    state_slots = []
    if not offers and vecs4.get("state_passage"):
        pv = get_profile_view(sid, db_path=DB) or {}
        offers = [{"text": _state_text(pv), "vec": vecs4["state_passage"]}]
        slot_vecs = dict(v5.get_sentence_vectors_indexed("state", sid, model_tag, db_path=DB))
        for i, (key, label) in enumerate(STATE_SLOTS):
            t = _text_of(pv.get(key))
            if t and i in slot_vecs and slot_vecs[i][0] == t:      # 現在の欄の文と同じものだけ使う
                state_slots.append({"label": label, "text": t, "vec": slot_vecs[i][1]})
        if not state_slots and any(_text_of(pv.get(k)) for k, _ in STATE_SLOTS):
            _backfill_state_slots(sid)
    dests = [p["dest_vec"] for p in purposes if p.get("dest_vec")] or ([will_vec] if will_vec else [])
    return {"purposes": purposes, "offers": offers, "has_offer": has_offer, "offer_id": offer_id,
            "offer_public": offer_public, "dests": dests, "will_vec": will_vec, "state_slots": state_slots}


# 根拠の見出し（指示書61 §3）。並べるのは常に「必要像の文 ↔ 与え像の文（無ければ現状の欄）」。
_LABELS = {
    "card": {"fill_mine": ("あなたが必要としていること", "相手が力になれること", "相手の現状"),
             "fill_theirs": ("相手が必要としていること", "あなたが力になれること", "あなたの現状")},
    # 受信箱（指示書63 段階1 §4-2）: 「応えるもの」で対を示す。現状と比べた方向も見出しは同じで、欄は state_slot に。
    "approval": {"fill_mine": ("あなたが求めていること", "相手が応えるもの", "相手の現状"),
                 "fill_theirs": ("相手が求めていること", "あなたが応えるもの", "あなたの現状")},
}


OFFER_HIDDEN_TEXT = "（公開前の登録のため表示しません）"


def _need_vec(side, text):
    for p in side.get("purposes") or []:
        for n in p.get("needs") or []:
            if n.get("text") == text:
                return n.get("vec")
    return None


def _state_slot_for(need_vec, side):
    """与え像が無い側の現状から、必要像の文に最も近い欄を選ぶ（表示用。判定は現状の全文で済んでいる）。"""
    from embedding_service import cosine
    slots = side.get("state_slots") or []
    if not slots or not need_vec:
        return None
    return max(slots, key=lambda x: cosine(need_vec, x["vec"]))


def _reason_items(pairs, mine_side, their_side, context="card"):
    """引用の対を表示用にする（数値なし）。与え像が無い側は現状の該当する欄（欄のベクトルが無ければ現状の全文）。"""
    out = []
    for p in pairs:
        kind = p["kind"]
        need_label, offer_label, state_label = _LABELS[context][kind]
        if kind == "fill_mine":
            need, offer, need_side, give_side = p["mine"], p["theirs"], mine_side, their_side
        else:
            need, offer, need_side, give_side = p["theirs"], p["mine"], their_side, mine_side
        item = {"kind": kind, "need_label": need_label, "need": need, "offer_label": offer_label, "offer": offer}
        if (context == "card" and kind == "fill_mine" and give_side.get("has_offer")
                and not give_side.get("offer_public", True)):
            # 相手の与え像の版が公開の閾値より前（指示書64 §1-3）。判定は変えず、文だけを出さない。
            # 受信箱（approval）は申し出た本人が相手に向けて開示したものなので、閾値によらず出す。
            item["offer"], item["offer_hidden"] = OFFER_HIDDEN_TEXT, True
        if not give_side.get("has_offer"):
            slot = _state_slot_for(_need_vec(need_side, need), give_side)
            if context == "approval":
                # 最も近い欄の文を出し、照合はその欄ではなく現状の全体で行ったことを添える（指示書63 段階1 §4-2）
                item["state_note"] = f"照合は{state_label}の全体で行っています"
                if slot:
                    item["offer"], item["state_slot"] = slot["text"], slot["label"]
            else:
                item["offer_label"] = f"{state_label}（{slot['label']}）" if slot else state_label
                if slot:
                    item["offer"] = slot["text"]
        if kind == "fill_theirs" and context == "approval":
            item["takes_on"] = True               # 承認すると、これを引き受ける（自分の引き受け）
        out.append(item)
    return out


def _v5_match_response(store, me, model_tag):
    """照合の結果（目的ごとにグループ化）。数値・順位・件数は出さない。並びは中立（id 順）。

    除外: 必要像が無い人／本人と紐づいていない id／既に接続済みの相手／相手から申し出が来ている相手／
    **その目的で**申し出中の相手（別の目的のグループには出る）。相手ごとの理由は出さない。
    """
    from matcher_v5 import match_pair, musts_of
    from ledger import engaged_by_purpose
    from match_config import OWN_GATE_LABEL, lower_layer_open, upper_badge_scope
    mine = _side_of(store, me, model_tag)
    if not mine["purposes"]:
        return {"status": "no_necessity", "groups": [], "results": []}
    ids = [i for i in store.candidate_ids(me, model_tag)]
    linked = _linked_ids(ids)
    blocked, offered = engaged_by_purpose(me, db_path=DB)
    ids = sorted(i for i in ids if i in linked and i not in blocked)
    bundles = store.get_bundles(ids, model_tag) if ids else {}
    names = _resolve_names(ids, fallback=UNNAMED_LABEL)
    import handles
    hs = handles.get_many(ids, db_path=DB)
    # 「あなたの目的 N」（プロフィールの番号と同じ。指示書63 段階1 §4-5）。v4 の人（目的なし）は付けない。
    plabel = {p["purpose_id"]: (_my_purpose_label(me, p) if p["purpose_id"] else None) for p in mine["purposes"]}
    # 目的ごとの表（指示書65B-2 §2-3）。上層＝欠かせない要素をすべて覆う人（results）。欠かせない要素が無い目的は
    # 上層が無い（no_must）。下層（要素ごとに応える人）は常に計算し、表示はフラグ（lower_layer_open）が開いたときだけ返す。
    groups = {p["purpose_id"]: {"purpose_id": p["purpose_id"], "label": p["label"],
                                "purpose_label": plabel[p["purpose_id"]], "results": [],
                                "no_must": not musts_of(p),
                                "_elements": [{"need": n["text"], "must": False, "people": []} for n in p["needs"]]}
              for p in mine["purposes"]}
    them_need_me = {"purpose_id": "_theirs", "label": "", "results": []}
    for cid in ids:
        theirs = _side_of(store, cid, model_tag, bundle=bundles.get(cid))
        if not theirs["purposes"] and not theirs["has_offer"]:
            continue                                     # 必要像も与え像も無い人は出さない
        # 与え像だけの人（必要像が無い）は供給側にだけ出る（指示書65B-6。v4 の人が求める側にだけ出るのと対）
        r = match_pair(mine, theirs)
        prof = None
        done = offered.get(cid, set())
        for pid, rows in r["elements"].items():
            if pid in done:
                continue                                 # その目的では申し出中
            closed = r["own_gate_closed"].get(pid, False)
            for i, row in enumerate(rows):
                groups[pid]["_elements"][i]["must"] = row["must"]
                if row["offers"]:
                    groups[pid]["_elements"][i]["people"].append((cid, closed))   # id 順（中立。g の順にしない）
        for pid, res in r["by_purpose"].items():
            if pid in done:
                continue                                 # その目的では申し出中
            prof = prof or _card_profile(cid)
            groups[pid]["results"].append(_card(cid, names, hs, prof, res, mine, theirs, pid,
                                                for_purpose=(f"{plabel[pid]}に" if plabel.get(pid) else None)))
        if r["theirs_need_me"] and not done:
            prof = prof or _card_profile(cid)
            them_need_me["results"].append(_card(cid, names, hs, prof, r["theirs_need_me"], mine, theirs, None))
    lower_open = lower_layer_open()
    scope = upper_badge_scope()
    if scope == "related":
        # 上層の印の保留（指示書67）: 関わっている組（申し出中・承認待ち・接続中）以外には、上層の成否（カード）を
        # 返さない。画面で隠すだけにしない。計算（match_pair）は上で行っている。監査のルートでは見える。
        engaged = {}
        for g in [*groups.values(), them_need_me]:
            kept = []
            for c in g["results"]:
                cid = c["candidate_id"]
                if cid not in engaged:
                    engaged[cid] = _engaged(me, cid)
                if engaged[cid]:
                    kept.append(c)
            g["results"] = kept
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    _record_presentations(me, run_id, mine, groups, them_need_me, lower_open)
    out_groups = []
    for g in groups.values():
        rows = g.pop("_elements")
        if lower_open:
            # 自分の目的の門が閉じた相手は、ラベルを付けて出し、申し出の候補にしない（指示書65B-3）
            g["elements"] = [{"need": e["need"], "must": e["must"],
                              "people": [{"candidate_id": c, "name": names.get(c) or UNNAMED_LABEL, "handle": hs.get(c),
                                          "offer_candidate": not closed, **({"label": OWN_GATE_LABEL} if closed else {})}
                                         for c, closed in e["people"]]} for e in rows]
        out_groups.append(g)                             # 結果が無い目的も表に出す（目的全体の文言のため）
    if them_need_me["results"]:
        out_groups.append(them_need_me)
    flat = [c for g in out_groups for c in g["results"]]
    return {"status": "ok" if flat else "none", "groups": out_groups, "results": flat,
            "has_offer": mine["has_offer"], "match_run_id": run_id, "upper_scope": scope}


def _record_presentations(me, run_id, mine, groups, them_need_me, lower_open):
    """提示の記録（指示書65B-5 §7-1）。記録の開始はフラグで閉じる（presentations.record が閉じていれば書かない）。
    上層のカード（向き a＝自分の目的・b＝あなたを必要としている相手）と、下層の表示が開いているときの要素の行。
    相手の目的（向き b）の目的 id・門の結果は記録しない。"""
    import presentations
    if not presentations.recording_open():
        return 0
    nref = {p["purpose_id"]: p.get("necessity_id") for p in mine["purposes"]}
    rows = []
    for pid, g in groups.items():
        for r in g["results"]:
            rows.append({"counterpart": r["candidate_id"], "purpose_id": pid, "necessity_ref": nref.get(pid),
                         "element_idx": None, "direction": "a", "layer": "upper"})
        if lower_open:
            for i, e in enumerate(g["_elements"]):
                for cid, _closed in e["people"]:
                    rows.append({"counterpart": cid, "purpose_id": pid, "necessity_ref": nref.get(pid),
                                 "element_idx": i, "direction": "a", "layer": "lower"})
    for r in them_need_me["results"]:
        rows.append({"counterpart": r["candidate_id"], "purpose_id": None, "necessity_ref": None,
                     "element_idx": None, "direction": "b", "layer": "upper"})
    return presentations.record(me, run_id, rows, db_path=DB)


@app.post("/api/presentations/opened")
@login_required
def presentation_opened():
    """照合の結果から相手のプロフィールを開いた（提示の記録の「開いたか」。指示書65B-5）。
    記録の開始が閉じている間は何も書かない。本人の提示だけ（閲覧者はセッションの本人）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("id"))
    import presentations
    presentations.mark_opened(me, str(body.get("run_id") or ""), str(body.get("candidate_id") or ""), db_path=DB)
    return ("", 204)


def _card(cid, names, hs, prof, res, mine, theirs, purpose_id, for_purpose=None):
    return {"candidate_id": cid, "handle": hs.get(cid), "name": names.get(cid) or UNNAMED_LABEL,
            "one_liner": prof["one_liner"], "purposes": prof["purposes"], "offers": prof.get("offers") or [],
            "purpose_id": purpose_id, "for_purpose": for_purpose,
            "axis": res["axis"], "reasons": _reason_items(res["pairs"], mine, theirs)}


def _card_profile(sid, pv=None):
    """つながるのカード・登録者一覧の段（指示書63 段階1 §4-5）。第三者向けの公開の範囲だけ:
    一行紹介（v5）／要約文（v4）、目的ごとの向かう先（v4 は意志）と必要像の文（欠かせない要素の印つき。
    プロフィールと同じ公開の日時の閾値に従う）、力になれること（v5。与え像の公開の閾値より後の版だけ。指示書64）。"""
    pv = pv if pv is not None else (get_profile_view(sid, db_path=DB) or {})
    v = _v5_profile_block(sid)
    if v:
        return {"one_liner": v["one_liner"] or _text_of(pv.get("headline")),
                "purposes": [{"dest": p["dest"], "needs": p["needs"] or []} for p in v["purposes"]],
                "offers": v.get("offers") or []}         # 与え像の公開の閾値より後の版だけ（指示書64）
    pub = get_public_necessity(sid)              # 数値なし・日時閾値ゲート済み
    return {"one_liner": _text_of(pv.get("headline")),
            "purposes": [{"dest": _text_of(pv.get("pursuing")),
                          "needs": [{"text": pub["necessity_text"], "must": False}] if pub else []}]}


def _can_use_necessity(necessity_id, sid):
    """sid がこの必要像で照合してよいか（本人の必要像、または所属コミュニティの目的別必要像）。"""
    try:
        from necessities import get_necessity
        nec = get_necessity(necessity_id, db_path=DB)
    except Exception:  # noqa: BLE001
        return False
    if not nec:
        return False
    owner = nec.get("owner_ref")
    return owner == sid or _is_ctx_member(owner, sid)


@app.post("/approve")
@login_required
def post_approve():
    """接続の承認（相互承認で connection.established を台帳へ）。承認する本人(from_id)
    セッション限定にゲート（指示書23 §4）。偽の承認で「両者が合意した」記録が残るのを防ぐ。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        abort(400, "JSON が読めません")

    from_id = require_self(body.get("from_id"))
    to_id   = body.get("to_id")
    if not from_id or not to_id:
        abort(400, "from_id と to_id が必要です")
    if from_id == to_id:
        abort(400, "自分自身は承認できません")
    refused = _registration_refusal(from_id, to_id)     # 指示書106: 未登録の人の申請・承認は、記録する前に断る
    if refused:
        return refused
    # 申し出の文（指示書55 §3-5）: 任意・上限あり。受けた本人だけが読む（通常DB。台帳に書かない）。
    message = (body.get("message") or "").strip()
    if len(message) > OFFER_MESSAGE_MAX:
        return jsonify({"error": f"申し出の文は {OFFER_MESSAGE_MAX} 字までです"}), 400
    # 承認（相手から申し出が来ている）は状態の遷移だけ。文は申し出る側の意思表示なので、承認では受け取らない
    # （DM は成立後だけ・テスト 177 との整合。指示書57 受理時の訂正）。
    from ledger import connection_state
    if message and connection_state(from_id, to_id, db_path=DB) == "pending_in":
        message = ""
    # 指示書57: どの目的の申し出か（自分の目的に限る）と、申し出た時点の自分の版の参照。
    import v5
    purpose_id = (body.get("purpose_id") or "").strip() or None
    necessity_ref = offer_ref = None
    if purpose_id:
        live = {n["purpose_id"]: n["necessity_id"] for n in v5.live_necessities_v5(from_id, db_path=DB)}
        if purpose_id not in live:
            return jsonify({"error": "この目的では申し出られません（自分の生きている目的を選んでください）"}), 400
        necessity_ref = live[purpose_id]
    # 指示書65B-5 §7-2: どの要素（必要像の文）についての申し出か。目的を指定したときだけ受け取る。
    element_ref = None
    if body.get("element_idx") is not None:
        n_sentences = len((v5.necessity_body(necessity_ref, db_path=DB) or {}).get("sentences") or []) if necessity_ref else 0
        try:
            idx = int(body.get("element_idx"))
        except (TypeError, ValueError):
            idx = -1
        if not necessity_ref or not (0 <= idx < n_sentences):
            return jsonify({"error": "この要素では申し出られません"}), 400
        element_ref = f"{necessity_ref}:{idx}"
    off = v5.latest_offer(from_id, db_path=DB)
    offer_ref = off["offer_id"] if off else None

    # 申し出の経路（指示書63 段階1 §4-4）: つながる＝"match"・プロフィール＝"profile"。通常DBに記録するだけで画面に出さない。
    channel = body.get("channel") if body.get("channel") in OFFER_CHANNELS else None
    # 接続の説明（指示書68 §2-3・§2-4）。フラグと許可リストを通った組だけ。off のときは今と同じ。
    xs_offer = xs_approve = None
    if _xs.enabled_for(from_id, to_id, db_path=DB):
        state_before = connection_state(from_id, to_id, db_path=DB)
        if state_before == "none":
            # 画面2: 「内容を確認して申請する」。読んだ説明（カードの output_digest）がいまのものと違えば申請しない
            view = _explanation_view(from_id, to_id)
            if view:
                if body.get("explanation_digest") != view["card"]["output_digest"]:
                    return jsonify({"error": "explanation_changed", "message": EXPLANATION_CHANGED_MESSAGE}), 409
                xs_offer = view
        elif state_before == "pending_in":
            # 画面3: 申請に説明が添えられていれば、確認のチェックが承認に必須。補足は 400 字まで
            pend = _xs.pending_render(to_id, from_id, db_path=DB)
            if pend:
                if body.get("explanation_confirmed") is not True:
                    return jsonify({"error": "explanation_unconfirmed", "message": EXPLANATION_UNCONFIRMED_MESSAGE}), 400
                try:
                    supp = _xs.clean_supplement(body.get("supplement"))
                except ValueError as e:
                    return jsonify({"error": str(e)}), 400
                xs_approve = (pend, supp)
    result = approve(
        from_id=from_id,
        to_id=to_id,
        match_run_id=body.get("match_run_id"),
        predicted_role=body.get("predicted_role"),
        channel=channel,
        phase=None,
        db_path=DB,
        establish_hook=_snapshot_pair_resolver,   # 成立時に両者の最新スナップショットを結合（指示書12）
        ref_resolver=_conn_ref_resolver,          # 接続の根拠（指示書18 §1）
        require_grounding=True,                    # 両者に profile.structured が無ければ成立させない（§1-3）
        message=message or None,
        purpose_id=purpose_id, necessity_ref=necessity_ref, offer_ref=offer_ref, element_ref=element_ref,
        **_notice_hooks(from_id, to_id),          # 受信箱のお知らせと印（指示書107。台帳・成立の条件は変えない）
    )
    if result.get("reason") in ("declined", "closed"):
        return _refusal_body(from_id, to_id, result["reason"])
    after = connection_state(from_id, to_id, db_path=DB) if (xs_offer or xs_approve) else None
    if xs_offer and after in ("pending_out", "connected"):
        # 見る人が読んだ表示（レンダラの出力）をそのまま、申請の記録に添えて保存する（鍵付きの render_digest）
        _xs.save_offer_render(from_id, to_id, xs_offer["symbolic"], xs_offer["html"], xs_offer["card"]["output_digest"],
                              db_path=DB, card_as_of=xs_offer["card"]["as_of"], card=_checked_card(xs_offer),
                              private=body.get("explanation_private") is True)
    if xs_approve and after == "connected":
        pend, supp = xs_approve
        names = _explanation_names(pend["from_subject"], pend["to_subject"])
        # 承認した人が画面3 で見た表示（指示書74 §1-4: 受けた人の目的の側を先に組み直し、根拠は閉じた形。
        # 指示書74 より前に保存した申請は前の形）を、その人の表示として残す。やり取り・補足の欄は含めない
        _xs.approve_render(pend["id"], X_explanation.incoming_html(pend["symbolic_html"], names),
                           supplement=supp, db_path=DB, private=body.get("explanation_private") is True)
        _record_explanation_agreement(pend["id"])
    if result.get("established"):
        result = {**result, "other_name": _plain_name(to_id)}   # 承認した直後の「〇〇さんとつながりました。」（指示書107 §4）
    return jsonify(result), 200


# ── 受信箱のお知らせと印（指示書107）。通常DBの notices だけ・台帳に書かない。本人の分だけ ──────────────────────────
def _notice_write(fn):
    """お知らせを書く・消す。失敗しても承認・接続の終わり・見送り・取り下げを止めない（中身を書かずに、種類だけをログに）。
    やり直しの仕組みは作らない（そのお知らせは届かないが、つながったこと・終わったことはマイページで分かる）。"""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[notice] お知らせの記録に失敗（操作は止めない）: {type(e).__name__}")


def _notice_hooks(from_id, to_id):
    """承認（ledger.approve）に渡す。from_id の申請が届いた → to_id に「まだ開いていない」／from_id の承認で成立した →
    to_id に「〇〇さんが承認しました」（最後のひと押しで成立させた人の相手。申請が重なっていたときも同じ）。"""
    import notices as N
    return {"on_requested": lambda rid: _notice_write(lambda: N.add_request(to_id, from_id, rid, db_path=DB)),
            "on_established": lambda ev: _notice_write(lambda: N.add_connected(to_id, from_id, ev["seq"], db_path=DB))}


def _notice_state(me):
    """点（☰・受信箱）と、マイページの 1 行。どちらも「はい・いいえ」だけ（§1）。line は「届いた申請で、まだ開いていない
    もの」だけのときは出さない。やり取りは、いま読める（説明が出ている組の、申請中の申請）ものだけ（読めない印を残さない）。"""
    import notices as N
    rows = N.live(me, db_path=DB)
    ex = [x for x in _xs.unread_exchanges(me, db_path=DB) if _xs.enabled_for(me, x["other"], db_path=DB)]
    msgs = N.has_unread_messages(me, db_path=DB)
    other = bool([r for r in rows if r["kind"] != N.KIND_REQUEST] or ex or msgs)
    return {"dot": bool(rows) or other, "line": other}, rows, ex


def _no_store(resp):
    resp.headers["Cache-Control"] = "no-store"         # ブラウザに溜めさせない（§1）
    return resp


@app.get("/api/my/notice_dot")
@login_required
def my_notice_dot():
    """点を出すか（dot）・マイページの 1 行を出すか（line）の二つだけ。種類・数・相手は返さない。ログインした本人の分だけ。"""
    me = require_self(request.args.get("me"))
    _mark_noindex()
    try:
        state, _rows, _ex = _notice_state(me)
    except Exception as e:  # noqa: BLE001 — 聞けなかったときは、点を出さないだけ（画面は止めない）
        app.logger.warning(f"[notice] 点の確かめに失敗: {type(e).__name__}")
        state = {"dot": False, "line": False}
    return _no_store(jsonify(state)), 200


@app.get("/api/my/notices")
@login_required
def my_notices():
    """受信箱の「お知らせ」（§2）。新しい順・日付だけ（時刻は出さない）。名前は出すときに引く。届いた申請は出さない
    （すぐ下の「承認が必要な案件」に出る）。説明・申し出の文・メッセージの中身・数は入れない。"""
    import notices as N
    me = require_self(request.args.get("me"))
    _mark_noindex()
    _state, rows, ex = _notice_state(me)
    items = [(r["created_at"], r["kind"], r["other_id"]) for r in rows if r["kind"] in N.EVENT_KINDS]
    items += [(x["at"], "reply", x["other"]) for x in ex if x["applicant"] == me]   # 自分が出した申請への返事
    items.sort(key=lambda t: str(t[0] or ""), reverse=True)
    out = []
    for at, kind, other in items:
        href = (f"/conversation?me={_urlquote(me, safe='')}&with={_urlquote(other, safe='')}" if kind == N.KIND_CONNECTED
                else f"/profile/{_urlquote(other, safe='')}")
        out.append({"text": N.fill(N.LINES[kind], _plain_name(other) + " さん"), "href": href, "date": _month_day(at)})
    return _no_store(jsonify({"items": out})), 200


@app.post("/api/my/notices/opened")
@login_required
def my_notices_opened():
    """本人が行き先を開いた（中身が表示できた後に画面が呼ぶ）。本人の印だけを消す。返事はいつも同じ（204）。
    page: conversation（つながった）・profile（終わった）・request（その人からの申請。目的ちがいも全部）。"""
    import notices as N
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("me"))
    other = str(body.get("with") or "").strip()
    if other and other != me:
        _notice_write(lambda: N.opened(me, other, str(body.get("page") or ""), db_path=DB))
    return ("", 204)


def _registration_refusal(me, other):
    """指示書106 §2・§3: 申請・承認の前の登録の確かめ。断るなら (応答, 409/503)、通すなら None。何も記録しない。

    - 判定は `registration`（台帳の profile.structured）。読めなければ 503 profile_check_failed（未登録と見なさない）
    - 承認＝相手からの申請（pending）があるとき。申請＝それ以外
    - 自分が未登録 → profile_required（申請は文1・承認は「承認するには…」）。相手が未登録 → other_profile_required
      （承認は文3・申請は「この人は、まだ…」）
    - 成立済み・見送りの組は前のまま（approve() が冪等に返す・declined）。見送り・取り下げの口は通らない"""
    import registration as REG
    from ledger import connection_state, pending_directions
    try:
        # 申請が通りうる状態だけ（指示書109: 自分が終えた相手へは、いつでも申請できる＝closed_out も見る）
        if connection_state(me, other, db_path=DB) not in ("none", "pending_out", "pending_in", "closed_out"):
            return None
        _out, approving = pending_directions(me, other, db_path=DB)
    except Exception:  # noqa: BLE001
        return jsonify({"error": "profile_check_failed", "message": REG.TEXT["check_failed"]}), 503
    st = REG.states([me, other], db_path=DB)
    if REG.UNKNOWN in (st.get(me), st.get(other)):
        return jsonify({"error": "profile_check_failed", "message": REG.TEXT["check_failed"]}), 503
    if st[me] == REG.UNREGISTERED:
        return jsonify({"error": "profile_required",
                        "message": REG.TEXT["approve_need" if approving else "apply_need"]}), 409
    if st[other] == REG.UNREGISTERED:
        return jsonify({"error": "other_profile_required",
                        "message": REG.TEXT["inbox_other_none" if approving else "other_none"]}), 409
    return None


def _reg_flag(state):
    """登録の状態を画面に渡す形に: 登録済み True・未登録 False・分からない None（画面は自分で判定しない）。"""
    import registration as REG
    return {REG.REGISTERED: True, REG.UNREGISTERED: False}.get(state)


@app.context_processor
def _registration_text():
    """指示書106 の画面の文（`registration.TEXT` の 1 か所）を、テンプレートに REG_TEXT として渡す。"""
    import registration as REG
    import connection_text as CT
    import notices as N                                # 指示書107 の画面の文（src/notices.py の 1 か所）
    import failure_text as FT                          # 指示書110 の画面の文（src/failure_text.py の 1 か所）
    return {"REG_TEXT": REG.TEXT, "CONN_TEXT": CT.TEXT, "NOTICE_TEXT": N.TEXT, "FAIL_TEXT": FT.TEXT}


def _checked_card(view):
    """申請者が読んだカード（確かめを通った部分だけ）。合意の記録（a1）は、この組から作る。"""
    checked, _ = X_explanation.check(view["card"], names=tuple(view["names"].values()))
    return checked


def _record_explanation_agreement(render_id):
    """二人の確認がそろって接続が成立したとき、explanation.agreed を書く（指示書69 §4-1。失敗しても承認は成立済み）。"""
    import explanation_agreement as XA
    import v5
    try:
        row = _xs.render_by_id(render_id, db_path=DB)
        if not row:
            return None
        c4 = {n["purpose_id"]: n.get("content_hash") for n in v5.live_necessities_v5(row["from_subject"], db_path=DB)}
        card = json.loads(row.get("card_json") or "null") or {}
        bindings = _bind_necessities(row["from_subject"], XA.cited_needs(card))
        conn = XA.connection_event_hash(row["from_subject"], row["to_subject"], db_path=DB)
        return XA.record_agreement(row, conn, necessity_c4=c4, db_path=DB, bindings=bindings)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[explanation-agreed] 合意の記録に失敗（承認は成立済み）: {type(e).__name__}")
        return None


def _bind_necessities(subject, cited):
    """説明の目的（カードの purpose_id）を、本人の生きている必要像の版（c4）に結びつける（指示書69 順3 の確認 1）。
    取り込み分（KAORU×PA）は、目的の id がファイルのもの（p1 など）なので、引用元の必要像の文で照らし合わせる。
    - v5 の人: 目的ごとの必要像の文に、引用元の文がすべて含まれる目的（1 つに決まるときだけ）
    - v4 の人（目的が無い）: 生きている必要像の本文（必要像・seeking）に、引用元の文がすべて含まれる版
    戻り値: {カードの purpose_id: {"purpose_id", "necessity_c4"}}。結びつかない目的は入れない。"""
    import necessities as _nec
    import v5
    out = {}
    live5 = v5.live_necessities_v5(subject, db_path=DB)
    live4 = None
    for pid, texts in (cited or {}).items():
        want = [str(t).strip() for t in texts if str(t).strip()]
        if not want:
            continue
        hits = [n for n in live5 if set(want) <= {str(x.get("文") or "").strip() for x in (n.get("sentences") or [])}]
        if len(hits) == 1:
            out[pid] = {"purpose_id": hits[0]["purpose_id"], "necessity_c4": hits[0].get("content_hash")}
            continue
        if live5:
            continue
        if live4 is None:
            live4 = [n for n in _nec.get_live_necessities(subject, db_path=DB) if not n.get("purpose_id")]
        for n in reversed(live4):                       # 新しい版から
            with _nec._connect(DB) as con:
                r = con.execute("SELECT seeking FROM necessities WHERE necessity_id=%s", (n["necessity_id"],)).fetchone()
            body = str(n.get("necessity_text") or "") + "\n" + str((r or [None])[0] or "")
            if all(t in body for t in want):
                out[pid] = {"purpose_id": pid, "necessity_c4": n.get("content_hash")}
                break
    return out


def _bind_count(subject, direction):
    """取り込みの応答用: 説明のある目的のうち、本人の必要像の版に結びついた数（文は出さない）。"""
    import explanation_agreement as XA
    card = X_explanation.assemble(direction, None, True)
    cited = XA.cited_needs(card)
    return len(_bind_necessities(subject, cited)), len(cited)


def _subject_exists(sid):
    """subject が実在するか（ログインの記録・v5 の登録・v4 のプロフィールのどれかがある）。"""
    if not sid:
        return False
    try:
        import v5
        if v5.get_doc(sid, db_path=DB) or get_profile_view(sid, db_path=DB) is not None:
            return True
        with auth._connect(DB) as con:
            return con.execute("SELECT 1 FROM auth_identities WHERE subject_id=%s", (sid,)).fetchone() is not None
    except Exception:  # noqa: BLE001
        return False


OFFER_MESSAGE_MAX = 400
EXPLANATION_CHANGED_MESSAGE = "説明が新しくなりました。読み直してから申請してください。"
EXPLANATION_UNCONFIRMED_MESSAGE = "「内容を確認しました」にチェックを入れてから承認してください。"
OFFER_CHANNELS = ("match", "profile")
import connection_text as _CT  # noqa: E402 — 指示書109 §5 の文（1 か所）
DECLINED_MESSAGE = _CT.TEXT["declined_out"]
CLOSED_MESSAGE = _CT.TEXT["closed_in"]


def _refusal_body(me, other, reason):
    """断った申請・承認の返事（指示書109 §5・§4-3）。申請した人から見た状態で文を選ぶ。相手が「受けない」にしていても、
    見送っただけ・終えただけのときと同じ形・同じ文（error は "declined" か "closed"）。"""
    from ledger import connection_state
    st = connection_state(me, other, db_path=DB)
    msg = {"declined_out": DECLINED_MESSAGE, "closed_in": CLOSED_MESSAGE, "declined_in": _CT.TEXT["declined_in"]}.get(
        st, CLOSED_MESSAGE if reason == "closed" else DECLINED_MESSAGE)
    return jsonify({"error": reason, "message": msg}), 409


def _other_id(body):
    other = (body.get("to_id") or body.get("with") or "").strip()
    if not other:
        abort(400, "相手（to_id）が必要です")
    return other


@app.post("/api/connections/withdraw")
@login_required
def withdraw_connection_request():
    """自分の申し出（未成立）を取り下げる（指示書55 §3-4）。台帳に書かない。申し出の文も消える。
    申し出が無ければ withdrawn=false（冪等・200）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("from_id"))
    from ledger import withdraw_request, pair_lock
    import notices as N
    other = _other_id(body)
    with pair_lock(me, other, db_path=DB):             # 承認と入れ違いにしない（指示書107 §5：取り下げる前に承認されていたら false）
        withdrawn = withdraw_request(me, other, db_path=DB)
        _xs.delete_pending(me, other, db_path=DB)      # 申請に添えた説明の表示を消す（指示書68 §4）
        _notice_write(lambda: N.drop_requests(other, me, db_path=DB))   # 届いた申請の印（指示書107 §2）
    return jsonify({"withdrawn": withdrawn}), 200


@app.post("/api/connections/decline")
@login_required
def decline_connection_request():
    """受けた申し出を見送る（指示書63 段階1 §4-3）。**台帳に書かない**（通常DBの状態 declined だけ）。理由は受け取らない。
    受信箱から消え、照合の結果からも外し続ける。どちらかが新しい版を作るまで、二人の間では申し出られない。
    見送る申し出が無ければ 404。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("me"))
    from ledger import decline_request
    other = _other_id(body)
    try:                                               # 見送りに添える補足（指示書68 §3。400 字まで）
        supp = _xs.clean_supplement(body.get("supplement"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    block = body.get("block") is True                  # 「今後は受けない」（指示書109 §4-1 の 1。最初は入っていない）
    if not decline_request(me, other, db_path=DB, block=block):
        # 指示書110 §5: 見送る申請が無い。自分がもう見送っていれば成功（「受けない」のやり直しも効く・補足は二重に届けない）。
        # 取り下げられた・終わった／もうつながっている、は文を返す（画面はこの文を出す）
        import failure_text as FT
        from ledger import redecline
        why = redecline(me, other, db_path=DB, block=block)
        if why == "declined":
            return jsonify({"declined": True, "already": True}), 200
        if why == "connected":
            return jsonify(FT.DECLINE_CONNECTED), 409
        return jsonify(FT.DECLINE_GONE), 404
    _xs.delete_pending(other, me, db_path=DB)          # 申請に添えた説明の表示を消す（§4。見送りは残さない）
    _xs.delete_pending(me, other, db_path=DB)          # 見送った人の申請も取り下げた（指示書109 §3）ので、その表示も消す
    import notices as N                                # 申請の「まだ開いていない」の印（指示書107 §2）。見送りには点を付けない
    _notice_write(lambda: (N.drop_requests(me, other, db_path=DB), N.drop_requests(other, me, db_path=DB)))
    if supp and _xs.enabled_for(me, other, db_path=DB):
        _xs.add_supplement("decline", me, other, supp, db_path=DB)   # 申請した人に届けた後に消す
    return jsonify({"declined": True}), 200


@app.get("/api/my/declined")
@login_required
def my_declined_offers():
    """自分の申し出のうち、見送られたもの（申し出た本人だけ。マイページに「今回は見送られました」）。"""
    me = require_self(request.args.get("id"))
    from ledger import declined_offers
    rows = declined_offers(me, db_path=DB)
    names = _resolve_names([r["to"] for r in rows], fallback=UNNAMED_LABEL)
    _mark_noindex()
    return jsonify([{"to": r["to"], "to_name": names.get(r["to"], UNNAMED_LABEL), "at": r["at"]} for r in rows]), 200


# ── 接続を終える・今後は受けない（指示書109）。本人が、自分の接続・自分の印にだけ使える ─────────────────────────
@app.post("/api/connections/close")
@login_required
def close_connection_route():
    """ログインした本人が、相手との接続を終える（§2-2）。台帳に connection.closed を 1 件（a・b・by。理由は受け取らない）。
    つながっていない相手なら何も書かずに closed=false（200）。block が true なら「今後は受けない」も（§2-1 の確認の欄）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("me"))
    other = _other_id(body)
    if other == me:
        return jsonify({"error": "相手が必要です"}), 400
    from ledger import close_connection
    import notices as N                                # 指示書107 §2: 終えた人ではない側に（この呼び出しが書いたときだけ）
    res = close_connection(me, other, by=me, db_path=DB, block=body.get("block") is True,
                           on_closed=lambda ev: _notice_write(lambda: N.add_closed(other, me, ev["seq"], db_path=DB)))
    if res["closed"]:
        try:
            _xsv.unqueue(me, other, db_path=DB)        # その組の説明の予定を外す（§2-3）
        except Exception:  # noqa: BLE001 — 予定の表が無い環境
            pass
    return jsonify({"closed": res["closed"]}), 200


@app.post("/api/connections/block")
@login_required
def block_route():
    """見送った後・接続を終えた後の相手のページの［今後は受けない］（§4-1 の 3）。選べない相手なら blocked=false（200）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("me"))
    other = _other_id(body)
    from ledger import block
    return jsonify({"blocked": bool(other != me and block(me, other, db_path=DB))}), 200


@app.post("/api/connections/unblock")
@login_required
def unblock_route():
    """「受けない」を解除する（§4-2。1 回で済む・相手に知らせない）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("me"))
    other = _other_id(body)
    from ledger import unblock
    return jsonify({"unblocked": unblock(me, other, db_path=DB)}), 200


@app.get("/api/my/blocks")
@login_required
def my_blocks():
    """申請を受けない相手（本人だけ。§4-2）。人数は返さない形にはできないので、画面が数を出さない。"""
    me = require_self(request.args.get("id"))
    from ledger import blocked_list
    rows = blocked_list(me, db_path=DB)
    names = _resolve_names([r["other"] for r in rows], fallback=UNNAMED_LABEL)
    _mark_noindex()
    return jsonify([{"id": r["other"], "name": names.get(r["other"], UNNAMED_LABEL)} for r in rows]), 200


# ── 接続の説明（指示書68 段階1。固定のデータ・LLM なし）──────────────────────────────────────
# 画面1（相手のプロフィール）・画面2（申請）・画面3（受信箱）・一覧（つながる）。フラグ POX_EXPLANATION と許可リストを
# 通った組だけに出す。off のときは今と同じ（「あなたの必要から見た、この人」はいまのまま）。数値・上層の印は出さない。
EXPLANATION_PAGE_SIZE = 10


def _plain_name(sid):
    """説明の中の呼び方: 表示名、無ければ @ハンドル、どちらも無ければ「表示名未設定のアカウント」。"""
    import display_names, handles
    return display_names.get_display_name(sid, db_path=DB) or (
        f"@{h}" if (h := handles.get_many([sid], db_path=DB).get(sid)) else UNNAMED_LABEL)


def _explanation_names(viewer, target):
    return {"viewer": _plain_name(viewer), "target": _plain_name(target)}


def _explanation_view(viewer, target):
    """見る人 × 相手のカードと、確かめを通った記号のままの HTML・見る人に合わせた HTML。出すものが無ければ None。"""
    card = _xs.card_for(viewer, target, db_path=DB, direction_of=_explanation_direction_of())
    if not card:
        return None
    names = _explanation_names(viewer, target)
    sym = X_explanation.render_symbolic(card, names=tuple(names.values()))
    if sym is None:
        return None
    return {"card": card, "symbolic": sym, "names": names, "html": X_explanation.personalize(sym, "viewer", names)}


def _approved_view(me, other, row):
    """承認の時に二人が見た表示（保存したもの）と、承認のときの補足。読む人に合わせて置き換えるだけ（再生成しない）。"""
    applicant, recipient = row["from_subject"], row["to_subject"]
    if row.get("deleted_at"):                          # 本文を削除した（退会・削除の求め）。印だけ出す
        return {"status": "approved", "html": f'<section class="ex-card" data-status="deleted"><p class="ex-deleted">'
                                              f'{X_explanation.DELETED_TEXT}</p></section>',
                "approved_at": (row["approved_at"] or "")[:10], "stale": False}
    names = _explanation_names(applicant, recipient)
    sup = X_explanation.supplements_html([{"by": "viewer" if s["from"] == applicant else "target", "text": s["text"],
                                           "at": (s["at"] or "")[:10]} for s in row["supplements"]])
    reader = "viewer" if me == applicant else "recipient"
    # 見る人の側を先に（報告74 の確認 7）: 申請者には申請者の目的の側を、受けた人には受けた人の目的の側を先に。
    # 保存した表示を並べ直すだけ（文は変えない）。並べ直せない形は保存した形のまま
    body = row["symbolic_html"]
    if X_explanation.is_d101(body):
        # 指示書101 §4: d101-v1 の表示は、側の順が保存した表示で決まっている（並べ直さない）。補足は「この説明について」の前に。
        # 読む人は「あなた」（受けた人も。personalize が印で見分ける）
        sup = X_explanation.supplements_html([{"by": "viewer" if s["from"] == applicant else "target", "text": s["text"],
                                               "at": (s["at"] or "")[:10]} for s in row["supplements"]], d101=True)
        if sup:
            body = body.replace(X_explanation.D101_ABOUT, sup + X_explanation.D101_ABOUT, 1)
    else:
        body = X_explanation.side_layout(body, first="main" if reader == "viewer" else "rev") or body
    if sup and not X_explanation.is_d101(body):
        body = body.replace('<p class="ex-foot">', sup + '<p class="ex-foot">', 1)
    body = body.replace(X_explanation.SUPPLEMENT_BUTTON, "")       # 承認の後の表示に「補足する」は置かない（補足は承認・見送りのとき）
    return {"status": "approved", "html": X_explanation.personalize(body, reader, names),
            "approved_at": (row["approved_at"] or "")[:10], "stale": _approved_is_stale(row)}


def _approved_is_stale(row):
    """承認時の説明が、いまの二人の読む欄と違うか（指示書69 §3。承認済みは作り直さず「承認時の説明」として出す）。
    生成した説明（as-of が内容ハッシュ）のときだけ見る。作り直しはしない（生成を呼ばない）。"""
    try:
        saved = json.loads(row.get("card_as_of") or "null")
        if not saved or not str((saved.get("viewer") or {}).get("profile") or "").startswith("h:"):
            return False
        if X_explanation.is_pipeline(json.loads(row.get("card_json") or "null") or {}):     # 指示書81 の説明: 入力の内容ハッシュで比べる
            n_in, o_in = _explain_input(row["from_subject"]), _explain_input(row["to_subject"])
            if not n_in or not o_in:
                return True
            # 入力の規則（指示書102 の i102-v1：経験・意志（なぜ）・背景を渡さない）の版で作った写しもあるので、両方の形で比べる
            return saved["viewer"]["profile"] not in _xsv.tags(n_in) or saved["target"]["profile"] not in _xsv.tags(o_in)
        n_person, o_person = _explanation_person(row["from_subject"]), _explanation_person(row["to_subject"])
        if not n_person or not o_person:
            return True
        ns = _xg.need_side(n_person, _explanation_bound_allowed(row["from_subject"]))
        os_ = _xg.offer_side(o_person)
        if not ns:
            return True
        return saved["viewer"]["profile"] != f"h:{ns['hash']}" or saved["target"]["profile"] != f"h:{os_['hash']}"
    except Exception:  # noqa: BLE001
        return False


@app.post("/ops/explanations/import")
def ops_explanations_import():
    """運営用の取り込みのルート（指示書68 §5-2 案 B・KAORU 2026-11-10）。説明の向きのレコードを本体の DB に入れる。

    - トークン POX_OPS_IMPORT_TOKEN（32 文字以上）を X-Ops-Import-Token ヘッダで渡す。定数時間で比べる。
      未設定・短い・一致しないときは 404（取り込みが終わったら環境変数を消して閉じる）
    - スキーマと機械の確かめに落ちた向き・ハンドルを subject に直せない人の向きは保存しない
    - 同じ向き・同じ as-of は上書き（何度送っても同じ結果）
    - ログと応答には件数と通過の可否だけを出す（文・ラベル・subject は出さない）"""
    if not _xs.ops_token_ok(request.headers.get(_xs.OPS_TOKEN_HEADER)):
        abort(404)
    raw = request.get_data(cache=False)
    if len(raw) > _xs.IMPORT_MAX_BYTES:
        return jsonify({"error": "大きすぎます"}), 413
    try:
        doc = json.loads(raw.decode("utf-8-sig"))           # Windows のツールが付ける BOM を許す
    except (UnicodeDecodeError, ValueError):
        return jsonify({"error": "JSON が読めません"}), 400
    try:
        res = _xs.import_doc(doc, db_path=DB, names_of=_plain_name, subject_exists=_subject_exists, bind_of=_bind_count)
    except (ValueError, KeyError, TypeError, AttributeError):
        return jsonify({"error": "形が違います"}), 400
    app.logger.warning(f"[explanation-import] received={res['received']} saved={res['saved']} dropped={res['dropped']}")
    return jsonify(res), 200


@app.post("/ops/explanations/drain")
def ops_explanations_drain():
    """予定の組をいま作る（指示書81）。PC が戻ったとき（自動で立ち上げる設定から）や、運営が呼ぶ。
    - 鍵 POX_EXPLAIN_DRAIN_TOKEN（32 文字以上）を X-Explain-Drain-Token で渡す。無い・合わないときは 404
    - {"verify": true} は、許可リストの組を作り直して、保存してあるものと比べるだけ（保存しない。§4-1 の 7）
    - {"enqueue": true} は、許可リストの組を先に予定に積む（すでにいる人の組を、はじめて作るとき）
    - 裏で動かす。結果は /ops/explanations/status で見る（数と番号だけ）"""
    if not _xsv.drain_token_ok(request.headers.get(_xsv.DRAIN_HEADER)):
        abort(404)
    if not _xsv.backend():
        return jsonify({"started": False, "backend": "off"}), 200
    why = _xsv.policy_problem()
    if why:                              # ポリシーと合う版でなければ、積まず・送らない（指示書103 追補1 §2）
        return jsonify({"started": False, "policy": why}), 200
    body = request.get_json(force=True, silent=True) or {}
    verify = body.get("verify") is True
    queued = 0
    if body.get("enqueue") is True and not verify:
        queued = _xsv.enqueue_allowlist(db_path=DB)          # 許可リストの組だけ（指示書84 §1-2）

    def job():
        res = _xsv.drain(_explain_ctx(), db_path=DB, verify=verify, keepalive=os.environ.get("RENDER_EXTERNAL_URL"))
        if verify and not res.get("busy"):
            _explain_last_verify.clear()
            _explain_last_verify.update(res)
        app.logger.warning(f"[explain] drain verify={verify} pairs={res.get('pairs')} made={res.get('made')} reason={res.get('reason')} "
                           f"jobs_today={(res.get('jobs') or {}).get('today')} stopped={(res.get('job') or {}).get('stopped')}")
    if app.config.get("TESTING"):
        job()
    else:
        threading.Thread(target=job, daemon=True).start()
    return jsonify({"started": True, "verify": verify, "queued": queued}), 202


_explain_last_verify = {}


@app.post("/ops/explanations/input")
def ops_explanations_input():
    """本番のいまの説明の入力（生成に渡す形）を返す、読み取りだけの口（KAORU の指示・2026-11-25 の B）。鍵は drain と同じ。
    許可リストの組だけ（組を書かなければ、許可リストの組が 1 つのときその組）。縛られているものは、本人が「説明に使う」を
    選んだ分だけ（_explain_input のまま）。モデルを動かさない・本番に書き込まない。ログには数だけ。"""
    if not _xsv.drain_token_ok(request.headers.get(_xsv.DRAIN_HEADER)):
        abort(404)
    body = request.get_json(force=True, silent=True) or {}
    allow = _xs.allowlist(DB)
    if body.get("a") or body.get("b"):
        a, b = str(body.get("a")), str(body.get("b"))
    elif len(allow) == 1:
        a, b = sorted(next(iter(allow)))
    else:
        return jsonify({"error": "組を書いてください（許可リストの組が 1 つではありません）"}), 400
    if frozenset((a, b)) not in allow:
        return jsonify({"error": "許可リストの組ではありません"}), 403
    ctx = _explain_ctx()
    people = {s: {"input": ctx.inputs_of(s), "name": ctx.name_of(s)} for s in (a, b)}
    app.logger.warning(f"[explain-input] people={sum(1 for v in people.values() if v['input'])}")
    return jsonify({"order": [a, b], "people": people}), 200


@app.post("/ops/explanations/export")
def ops_explanations_export():
    """運営が手元で画面を描くための写し（KAORU の許可の 1 回の生成・2026-11-25）。鍵は drain と同じ。許可リストの組だけ。
    いまの版・いまの入力の、生成した向き 2 つと、二人の説明の入力・呼び方を返す（文を含む。運営の手元だけで使う）。
    組を書かなければ、許可リストの組が 1 つのときその組。ログには数だけ。モデルは動かさない。"""
    if not _xsv.drain_token_ok(request.headers.get(_xsv.DRAIN_HEADER)):
        abort(404)
    body = request.get_json(force=True, silent=True) or {}
    allow = _xs.allowlist(DB)
    if body.get("a") or body.get("b"):
        a, b = str(body.get("a")), str(body.get("b"))
    elif len(allow) == 1:
        a, b = sorted(next(iter(allow)))
    else:
        return jsonify({"error": "組を書いてください（許可リストの組が 1 つではありません）"}), 400
    if frozenset((a, b)) not in allow:
        return jsonify({"error": "許可リストの組ではありません"}), 403
    ctx, cfg = _explain_ctx(), _xsv.runtime()
    dirs = []
    for need, offer in ((a, b), (b, a)):
        row = _xsv.stored_meta(need, offer, ctx, cfg, DB)
        if row:
            dirs.append({"need": need, "offer": offer, "direction": row["direction"], "need_has_purposes": row["need_has_purposes"],
                         "version_key": row["version_key"], "meta": row["meta"]})
    app.logger.warning(f"[explain-export] directions={len(dirs)}")
    return jsonify({"version_key": _xsv.version_key(cfg), "directions": dirs,
                    "people": {s: {"input": ctx.inputs_of(s), "name": ctx.name_of(s)} for s in (a, b)}}), 200


@app.post("/ops/explanations/replay")
def ops_explanations_replay():
    """保存した出力を入れる（指示書81 追補3）。鍵は drain と同じ。許可リストの組だけ。モデルは動かさない。
    body: {"a", "b"（記録の一人目・二人目）, "expected"（v06 の記録：入力・部品・候補・プロンプトのハッシュ）,
           "outputs"（ラベル・選ぶ段の出力）, "source_sha256"（元の記録の sha256）, "store"（true のときだけ入れる）}
    いまの二人の入力から描いたものが記録と一つでも違えば、違う位置と種類だけを返し、入れない。応答に文は出さない。"""
    if not _xsv.drain_token_ok(request.headers.get(_xsv.DRAIN_HEADER)):
        abort(404)
    why = _xsv.policy_problem()
    if why:                              # 本番に説明を入れるのは、ポリシーと合う版だけ（指示書103 追補1 §2）
        return jsonify({"error": "ポリシーと合う版ではないため、入れません", "policy": why}), 409
    raw = request.get_data(cache=False)
    if len(raw) > 8 * 1024 * 1024:
        return jsonify({"error": "大きすぎます"}), 413
    try:
        body = json.loads(raw.decode("utf-8"))
        expected, outputs = body["expected"], body["outputs"]
        a, b = (str(body["a"]), str(body["b"])) if body.get("a") or body.get("b") else (None, None)
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return jsonify({"error": "形が違います"}), 400
    allow = _xs.allowlist(DB)
    if a is None:                                  # 組を書かないとき：許可リストの組が 1 つだけなら、その組（記録の一人目は入力のハッシュで決める）
        if len(allow) != 1:
            return jsonify({"error": "組を書いてください（許可リストの組が 1 つではありません）"}), 400
        a, b = sorted(next(iter(allow)))
        a, b = _xsv.order_by_record(a, b, _explain_ctx(), expected)
    if frozenset((a, b)) not in allow:
        return jsonify({"error": "許可リストの組ではありません"}), 403
    try:
        res = _xsv.replay(a, b, _explain_ctx(), expected, outputs, source_sha256=body.get("source_sha256"),
                          store_it=body.get("store") is True, db_path=DB)
    except (KeyError, TypeError, ValueError) as e:
        return jsonify({"error": "形が違います", "kind": type(e).__name__}), 400
    app.logger.warning(f"[explain-replay] same={res.get('same')} stored={res.get('stored')} diffs={len(res.get('diffs') or [])}")
    return jsonify(res), 200


@app.get("/ops/explanations/status")
def ops_explanations_status():
    """予定の数・最後の回・最後の確かめ（verify）の結果（数と番号だけ。文・鍵は出さない）。鍵は drain と同じ。"""
    if not _xsv.drain_token_ok(request.headers.get(_xsv.DRAIN_HEADER)):
        abort(404)
    import explain_queue as _xq
    return jsonify({"backend": _xsv.backend() or "off", "policy": _xsv.policy_problem() or "ok", "queue": _xq.counts(db_path=DB),
                    "last_batch": _xq.last_batch_started(_xsv.backend() or "", db_path=DB),
                    "jobs": _xsv.jobs_status(db_path=DB),
                    **({"failures": _xsv.failure_status(DB)} if _xsv.failure_status(DB) else {}),   # 指示書102 §2-5（explain-v18 だけ）
                    "renders": _xs.render_counts(_xs.allowlist(DB), db_path=DB),
                    "verify": {k: v for k, v in _explain_last_verify.items()}}), 200


# ── 接続の説明の生成（指示書69 段階2）──────────────────────────────────────────────────
# POX_EXPLANATION_BACKEND が off（既定・本番）なら生成しない（取り込み分だけ）。fixed（テスト）・local（開発・計測）のとき、
# 候補の線（C2+b-1）に入る向きだけを、同意した人どうしで、1 日の上限の中で作る。上層の結果は使わない。
_STATE_INDEX = {k: i for i, (k, _) in enumerate(STATE_SLOTS)}


def _policy_consented(sid):
    """いまの版のポリシー（TERMS_VERSION。6-2 接続の説明を含む）に同意しているか（指示書70 §4-3）。
    文書の種類が無い terms.accepted がポリシーの同意。指示書69 の説明だけの同意（document=explanation）は数えない。"""
    try:
        import ledger_events as le
        return any((e.get("payload") or {}).get("document") in (None, "privacy")
                   and (e.get("payload") or {}).get("terms_version") == TERMS_VERSION
                   for e in le.get_events(type_="terms.accepted", actor=sid, db_path=DB))
    except Exception:  # noqa: BLE001
        return False


def _policy_ever_consented(sid):
    """版を問わず、ポリシーに一度でも同意したか（同意の画面を、更新のお知らせにするか初めての確認にするか。指示書103 §1-4・§1-5）。"""
    try:
        import ledger_events as le
        return any((e.get("payload") or {}).get("document") in (None, "privacy")
                   for e in le.get_events(type_="terms.accepted", actor=sid, db_path=DB))
    except Exception:  # noqa: BLE001
        return False


def _explanation_consented(sid):
    """説明を作ってよいか: いまの版のポリシーに同意しているか（指示書70 §4-3。同意するまで、その人の説明は作らない）。"""
    return _policy_consented(sid)


def _record_policy_consent(sid, catch_up=True):
    """いまの版のポリシーへの同意を terms.accepted として台帳に記録する（版と本文のハッシュ。一度だけ）。
    本人が「同意する」を押したとき（または登録の画面で同意して確定したとき）だけ呼ぶ（指示書103 §2-2）。
    catch_up: 同意を待っていた計算をする（指示書103 §2-3）。登録の確定は、その後のジョブが全部を作り直すので外す。"""
    if _policy_consented(sid):
        return False
    append_event(sid, "terms.accepted", {"subject_id": sid, "terms_version": TERMS_VERSION,
                                         "terms_hash": _terms_hash()}, db_path=DB)
    _explanation_trigger(sid)          # 同意した人の説明を作れるようになる（off なら何もしない）
    if catch_up:
        _pc_catch_up(sid)
    return True


def _pc_send_allowed(sid):
    """この人の文を PC（照合の計算・接続の説明）に新しく送ってよいか（指示書103 §2-3）。
    門は 1 つ：いまの版のポリシーに同意していること。前の版だけに同意した人・同意していない人の文は送らない。
    すでに計算した照合の数値は、そのまま使う（ここは新しく送るときだけを止める）。"""
    return _policy_consented(sid)


def _pc_catch_up(sid):
    """同意の後、待っていた計算をする（指示書103 §2-3）。待っていなければ何もしない。テストでは同じスレッドで。"""
    try:
        jobs = _pc_wait.jobs_of(sid, db_path=DB)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[pc-wait] 待ちの印が読めない（同意は記録済み）: {type(e).__name__}")
        return
    if not jobs:
        return

    def job():
        try:
            if ("v4" in jobs or "v5" in jobs) and is_postgres():
                from db_v4 import MODEL_TAG
                store = _v4_store()
                prof = store.get_profile(sid)
                nec = store.get_necessity(sid, MODEL_TAG) if prof is not None else None
                if prof is not None and nec is not None:
                    # 台帳の記録は待つ前に書いてある。ここは計算（全文ベクトル・現状の欄）だけ
                    _v4_async_job(sid, _v4_input_of(prof), nec, is_fallback=False, publish_ledger=False)
            if "v5" in jobs:
                import v5
                offer = v5.latest_offer(sid, db_path=DB)
                if offer:
                    _v5_sentence_job(sid, offer)
            if "slots" in jobs and not ("v4" in jobs or "v5" in jobs):
                _state_slot_job(sid)
            import necessities as _nec
            for j in jobs:
                if j.startswith("nec:") and _nec.query_vectors(j[4:], db_path=DB) is None:
                    _nec.vectorize_necessity(j[4:], db_path=DB)
            _pc_wait.clear(sid, db_path=DB)
        except Exception as e:  # noqa: BLE001
            app.logger.warning(f"[pc-wait] 待っていた計算に失敗（同意は記録済み）: {type(e).__name__}")
    if app.config.get("TESTING"):
        job()
    else:
        threading.Thread(target=job, daemon=True).start()


def _explanation_bound_allowed(sid):
    """「縛られているもの」を説明に使ってよいか（指示書70 §5）。構造化の答え（p4 の 説明への使用）が true のときだけ。
    答えていない（rev5 A 以外で作った）ときは使わない。"""
    import v5
    return v5.bound_use_of(v5.get_doc(sid, db_path=DB))


def _explanation_person(sid):
    """説明の入力（仕様 §1）: 公開の構造化の文だけ。v5 の人だけ（v4 は作り込まない）。公開の閾値より前の版は使わない。"""
    import v5
    doc = v5.get_doc(sid, db_path=DB)
    if not doc:
        return None
    live = {n["purpose_id"]: n for n in v5.live_necessities_v5(sid, db_path=DB)}
    purposes = []
    for p in doc.get("purposes") or []:
        n = live.get(p.get("purpose_id"))
        if not n or not _public_since_passed(n.get("created_at")):
            continue
        needs = [{"text": str(x.get("文") or "").strip(), "type": str(x.get("型") or ""), "must": bool(x.get("必須"))}
                 for x in (n.get("sentences") or []) if str(x.get("文") or "").strip()]
        if needs:
            purposes.append({"purpose_id": p["purpose_id"], "title": str(p.get("向かう先") or ""),
                             "means": str(p.get("手段") or ""), "needs": needs, "necessity_id": n["necessity_id"],
                             "kind": v5.purpose_kind_of(p)})   # c5 の種類（選んでいなければ仮の規則。指示書70 §5）
    off = v5.latest_offer(sid, db_path=DB) or {}
    offers = [{"text": str(x.get("文") or "").strip(), "type": str(x.get("型") or "")}
              for x in (off.get("sentences") or []) if str(x.get("文") or "").strip()] if _offer_public(off.get("created_at")) else []
    pv = get_profile_view(sid, db_path=DB) or {}
    state = {"持っているもの": _text_of(pv.get("state_have")), "できること_型": _text_of(pv.get("state_can_type")),
             "未分類": _text_of(pv.get("state_unsorted"))}
    return {"subject": sid, "purposes": purposes, "offers": offers, "offer_id": off.get("offer_id") if offers else None,
            "state": state, "interests": _texts(doc.get("関心")), "bound": _text_of(pv.get("state_bound"))}


def _explanation_background():
    """候補の線の背景（bg-v2 の推定用。与え像の形・必要像の形）のベクトル。無ければ一度だけ作って保存する。"""
    import v5
    import necessities as _nec
    from embedding_config import MODEL_TAG
    import explanation_candidates as XC
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts", "probe_data", "background_v2.json")
    with open(path, encoding="utf-8") as f:
        bg = json.load(f)
    out = {}
    for kind, sec, role in (("bg_offer", "offer", "passage"), ("bg_need", "need", "query")):
        have = v5.get_sentence_vectors(kind, XC.BACKGROUND, MODEL_TAG, db_path=DB)
        texts = [x["text"] for x in bg["sections"][sec] if x["split"] == "est"]
        if len(have) != len(texts):
            v5.save_sentence_vectors(kind, XC.BACKGROUND, texts, MODEL_TAG, _nec._default_embed, db_path=DB, role=role)
            have = v5.get_sentence_vectors(kind, XC.BACKGROUND, MODEL_TAG, db_path=DB)
        out[kind] = [v for _, v in have]
    return XC.Background(out["bg_offer"], out["bg_need"])


def _explanation_candidate(n_person, o_person):
    """向き（N の必要像の要素 × O の文）が候補の線に入るか（§2）。上層の結果は使わない。"""
    import v5
    import explanation_candidates as XC
    from embedding_config import MODEL_TAG
    need_vecs = [v for p in n_person["purposes"]
                 for _, v in v5.get_sentence_vectors("necessity", p["necessity_id"], MODEL_TAG, db_path=DB)]
    sid = o_person["subject"]
    sent = [v for _, v in v5.get_sentence_vectors("offer", o_person["offer_id"], MODEL_TAG, db_path=DB)] \
        if o_person.get("offer_id") else []
    sent += [v for i, (_, v) in v5.get_sentence_vectors_indexed("state", sid, MODEL_TAG, db_path=DB)
             if i != _STATE_INDEX["state_bound"]]                    # 「縛られているもの」は O の側では使わない
    sent += [v for _, v in v5.get_sentence_vectors("interest_doc", sid, MODEL_TAG, db_path=DB)]
    if not need_vecs or not sent:
        return False
    return XC.is_candidate(need_vecs, sent, _explanation_background())


def _explanation_generate(need, offer, backend, n_person=None, o_person=None):
    """向き 1 つを作って保存する（同意・候補・同じ鍵・1 日の上限を確かめてから）。作れなければ None。"""
    import explanation_candidates as XC
    from embedding_config import MODEL_TAG
    if not (_explanation_consented(need) and _explanation_consented(offer)):
        return None
    n_person = n_person or _explanation_person(need)
    o_person = o_person or _explanation_person(offer)
    if not n_person or not n_person["purposes"] or not o_person:
        return None
    bound_ok = _explanation_bound_allowed(need)
    ns, os_ = _xg.need_side(n_person, bound_ok), _xg.offer_side(o_person)
    key = _xg.gen_key(need, offer, ns["hash"], os_["hash"], backend)
    if _xs.has_gen_key(key, db_path=DB):
        row = _xs.generated_direction(need, offer, _xs.as_of_digest({"as_of": _xg.as_of(ns["hash"], os_["hash"])}), db_path=DB)
        return (row["direction"], True) if row else None
    if not _explanation_candidate(n_person, o_person):
        return None
    if _xs.budget_left(db_path=DB) <= 0:
        return None                                    # 上限を超えたら作らない（順位で選ばない。作れなかった相手は出さない）
    res = _xg.generate_direction(n_person, o_person, backend, bound_allowed=bound_ok)
    _xs.log_generation(need, offer, key, res["show_reason"] or "explained", db_path=DB)
    meta = {"show_reason": res["show_reason"], "judgment_version": XC.judgment_version(MODEL_TAG),
            "versions": _xg.versions(backend), "output_digest": res["output_digest"], "bound_used": res["bound_used"],
            "problems": len(res["problems"])}
    _xs.save_generated(need, offer, res["direction"], key, _xg.version_key(backend), meta, db_path=DB)
    return res["direction"], True


def _explanation_direction(need, offer):
    """card_for の向きの引き方（生成のバックエンドが動いているとき）。いまの読む欄の as-of の生成分があればそれ。
    無いか古い版（superseded）なら、その場で作る（足りない分だけ）。作れなければ古い版、それも無ければ取り込み分。"""
    backend = _xg.get_backend()
    n_person, o_person = _explanation_person(need), _explanation_person(offer)
    if not n_person or not n_person["purposes"] or not o_person:
        return _xs.imported_direction(need, offer, db_path=DB)
    bound_ok = _explanation_bound_allowed(need)
    ns, os_ = _xg.need_side(n_person, bound_ok), _xg.offer_side(o_person)
    row = _xs.generated_direction(need, offer, _xs.as_of_digest({"as_of": _xg.as_of(ns["hash"], os_["hash"])}), db_path=DB)
    if row and row["version_key"] == _xg.version_key(backend) and not row["superseded"]:
        return row["direction"], True
    made = _explanation_generate(need, offer, backend, n_person, o_person)
    if made:
        return made
    if row:
        return row["direction"], True
    return _xs.imported_direction(need, offer, db_path=DB)


def _explanation_direction_of():
    if _xsv.backend():                     # 指示書81: 作った向きのうち、いまの入力・いまの版のものだけ（その場では作らない）
        return _xsv.direction_getter(_explain_ctx(), db_path=DB)
    return _explanation_direction if _xg.backend_name() in ("fixed", "local") else None


# ── 説明の生成の流れの入力（指示書81）──────────────────────────────────────────────────
def _explain_input(sid):
    """説明の生成の流れに渡す人の入力（指示書81。KAORU×PA の試しの欄と同じ形）。同意していない人は None。
    - v5 の人：公開の閾値を過ぎた、生きている目的ごとの必要像（文・必須・型）・目的の種類・公開の与え像・関心・現状・
      意志（なぜ）・背景・経験。「縛られているもの」は本人が説明への使用を選んだときだけ
    - v4 の人：公開の必要像（1 文・必須ではない）と現状
    数値・生テキスト・根拠・要約文・一行紹介は入れない。"""
    if not _explanation_consented(sid):
        return None
    import v5
    doc = v5.get_doc(sid, db_path=DB)
    pv = get_profile_view(sid, db_path=DB) or {}
    bound_ok = bool(doc) and _explanation_bound_allowed(sid)
    state = {"持っているもの": _text_of(pv.get("state_have")), "できること_型": _text_of(pv.get("state_can_type")),
             "未分類": _text_of(pv.get("state_unsorted")), "縛られているもの": _text_of(pv.get("state_bound")) if bound_ok else ""}
    if not doc:
        n = get_public_necessity(sid)
        text = str((n or {}).get("necessity_text") or "").strip()
        if not text and not any(state.values()):
            return None
        return {"schema_version": "v4", "必要像": [{"文": text, "必須": False}] if text else [], "現状": state}
    live = {n["purpose_id"]: n for n in v5.live_necessities_v5(sid, db_path=DB)}
    purposes = []
    for p in doc.get("purposes") or []:
        n = live.get(p.get("purpose_id"))
        if not n or not _public_since_passed(n.get("created_at")):
            continue
        needs = [{"文": str(x.get("文") or "").strip(), "必須": bool(x.get("必須")), "型": str(x.get("型") or "")}
                 for x in (n.get("sentences") or []) if str(x.get("文") or "").strip()]
        if needs:
            purposes.append({"purpose_id": p["purpose_id"], "向かう先": str(p.get("向かう先") or ""), "手段": str(p.get("手段") or ""),
                             "必要像": needs, "種類": v5.purpose_kind_of(p)})
    off = v5.latest_offer(sid, db_path=DB) or {}
    offers = [{"文": str(x.get("文") or "").strip(), "型": str(x.get("型") or "")} for x in (off.get("sentences") or [])
              if str(x.get("文") or "").strip()] if _offer_public(off.get("created_at")) else []
    sm = doc.get("supporting_material") or {}
    return {"schema_version": "v5", "purposes": purposes, "与え像": offers, "関心": [{"文": t} for t in _texts(doc.get("関心"))],
            "現状": state, "supporting_material": {k: str(sm.get(k) or "") for k in ("意志_なぜ", "背景", "経験")}}


def _explain_ctx():
    return _xsv.Context(_explain_input, _plain_name)


def _explain_kick():
    """local_http：予定が入ったら、すぐ作る（裏で。テストでは同じスレッドで）。止まっていれば予定に残る。
    ポリシーと合う版でなければ作らない（指示書103 追補1 §2）。"""
    if _xsv.backend() != "local_http" or _xsv.policy_problem():
        return

    def job():
        try:
            _xsv.drain(_explain_ctx(), db_path=DB)
        except Exception as e:  # noqa: BLE001
            app.logger.warning(f"[explain] 作れなかった（予定に残す）: {type(e).__name__}")
    if app.config.get("TESTING"):
        job()
    else:
        threading.Thread(target=job, daemon=True).start()


def _explanation_on_profile_changed(sid):
    """きっかけ（§3）: プロフィールの登録・更新・欠かせない要素の切り替えのとき、その人が関わる候補の向きを作る。
    off なら何もしない。並びは subject の順（中立。点の高い順に選ばない）。上限を超えたらやめる。"""
    if _xg.backend_name() not in ("fixed", "local"):
        return 0
    import v5
    backend = _xg.get_backend()
    with v5._connect(DB) as con:
        others = sorted(r[0] for r in con.execute("SELECT subject_id FROM profile_v5").fetchall() if r[0] != sid)
    made = 0
    for other in others:
        for need, offer in ((sid, other), (other, sid)):
            if _xs.budget_left(db_path=DB) <= 0:
                return made
            before = _xs.used_today(db_path=DB)
            _explanation_generate(need, offer, backend)
            made += _xs.used_today(db_path=DB) - before
    return made


def _explanation_trigger(sid):
    """きっかけを裏で動かす（テストでは同じスレッドで）。失敗しても登録・保存は成立済み。
    指示書81: 推論先（POX_EXPLAIN_BACKEND）があれば、その人の許可リストの組を予定に積む（local_http はすぐ作る）。"""
    if _xsv.backend():
        why = _xsv.policy_problem()
        if why:                          # ポリシーと合う版でなければ、予定にも積まない（指示書103 追補1 §2。理由の種類だけ）
            app.logger.warning(f"[explain] 作らない（{why}）")
            return
        try:
            if _xsv.enqueue_for(sid, db_path=DB, ctx=_explain_ctx()):
                _explain_kick()
        except Exception as e:  # noqa: BLE001
            app.logger.warning(f"[explain] 予定に積めなかった（登録は成立済み）: {type(e).__name__}")
        return
    if _xg.backend_name() not in ("fixed", "local"):
        return

    def job():
        try:
            _explanation_on_profile_changed(sid)
        except Exception as e:  # noqa: BLE001
            app.logger.warning(f"[explanation-gen] 説明の生成に失敗（登録は成立済み）: {type(e).__name__}")
    if app.config.get("TESTING"):
        job()
    else:
        threading.Thread(target=job, daemon=True).start()


@app.post("/api/my/policy_consent")
@login_required
def my_policy_consent():
    """ポリシーの更新への同意（指示書70 §4-3。すでに登録している人に一度だけ出す画面から）。terms.accepted に版を記録する。"""
    body = request.get_json(force=True, silent=True) or {}
    if body.get("agree") is not True:
        return jsonify({"error": "同意の操作が必要です"}), 400
    me = current_subject_id()
    recorded = _record_policy_consent(me)
    return jsonify({"consented": True, "recorded": recorded, "terms_version": TERMS_VERSION}), 200


@app.get("/api/explanations/card")
@login_required
def explanation_card_route():
    """画面1: 見る人 × 相手の説明。つながっていれば、承認の時に二人が見た表示（と補足）。
    status: off（今と同じ表示に戻す）／none（出さない。「準備中」と出さない）／ok／approved。"""
    me = require_self(request.args.get("me"))
    other = (request.args.get("with") or "").strip()
    if not other or other == me:
        return jsonify({"error": "with が必要です"}), 400
    _mark_noindex()
    if not _xs.enabled_for(me, other, db_path=DB):
        return jsonify({"status": "off"}), 200
    from ledger import connection_state, restricted_pair
    state = connection_state(me, other, db_path=DB)
    if state == "connected":
        row = _xs.approved_render(me, other, db_path=DB, since=_period_since(me, other))
        if row:
            return jsonify(_approved_view(me, other, row)), 200
    elif restricted_pair(me, other, db_path=DB):       # 見送り・接続の終わり・受けない（指示書109 §2-3・§3）
        return jsonify({"status": "none"}), 200
    view = _explanation_view(me, other)
    if not view:
        # on（全員）のとき、まだ作っていない組はプレビュー（今と同じ表示）に戻す（指示書85 §2-8）。allowlist は前のまま
        return jsonify({"status": "none", **({"preview": True} if _xs.mode() == "on" else {})}), 200
    return jsonify({"status": "ok", "html": view["html"], "card_digest": view["card"]["output_digest"],
                    "target_name": view["names"]["target"], "meaning_purposes": _meaning_purpose_ids(me, view["card"])}), 200


def _meaning_purpose_ids(me, card):
    """見る人の目的のうち、確かめを通った「つながる意味」（①）がある目的の purpose_id（指示書81 追補1 §3-4）。
    申し出の画面で、最初に選ばれた状態にする。流れのカードだけ（目的 p{n} は、説明の入力の n 番目の目的）。"""
    import re
    try:
        if not X_explanation.is_pipeline(card):
            return []
        kept, _ = X_explanation.check(card, names=())
        inp = _explain_input(me) or {}
        ids = [p.get("purpose_id") for p in inp.get("purposes") or []]
        out = []
        # explained → open の順（同じ段の中はプロフィールの順。指示書85 §2-5・追補1 §3-4）
        for p in sorted(kept.get("purposes") or [], key=lambda x: (X_explanation._rank(x), x.get("order", 0))):
            m = re.fullmatch(r"viewer\.purpose\.p([0-9]+)", p.get("ref") or "")
            if m and p.get("status") in X_explanation.SHOWN_STATUSES and p.get("meaning") and 0 < int(m.group(1)) <= len(ids):
                pid = ids[int(m.group(1)) - 1]
                if pid and pid not in out:
                    out.append(pid)
        return out
    except Exception:  # noqa: BLE001
        return []


@app.get("/api/explanations/list")
@login_required
def explanation_list_route():
    """一覧（つながる）: 説明のある相手の短い形（名前・目的の見出し・① の 1 文）。10 件ずつ。並びは中立（データの順）。
    説明が無い相手・見送りが効いている相手は出さない。件数は返さない（前後の頁があるかだけ）。"""
    me = require_self(request.args.get("me"))
    try:
        page = max(0, int(request.args.get("page") or 0))
    except ValueError:
        page = 0
    _mark_noindex()
    if _xs.mode() == "off":
        return jsonify({"status": "off", "items": [], "page": 0, "has_prev": False, "has_next": False}), 200
    from ledger import restricted_pair
    items = []
    gen = _explanation_direction_of()
    for other in _xs.partners_of(me, db_path=DB, include_generated=gen is not None):
        if restricted_pair(me, other, db_path=DB):     # 見送り・接続の終わり・受けない（指示書109 §2-3・§3）
            continue
        card = _xs.card_for(me, other, db_path=DB, direction_of=gen)
        names = _explanation_names(me, other)
        short = X_explanation.short_form(card, names=tuple(names.values())) if card else None
        if not short:
            continue
        items.append({"other": other, "name": names["target"], "href": f"/profile/{other}",
                      "items": [{"head": X_explanation.personalize(x["head"], "viewer", names),
                                 "meaning": X_explanation.personalize(x["meaning"], "viewer", names)} for x in short]})
    lo = page * EXPLANATION_PAGE_SIZE
    return jsonify({"status": "ok", "items": items[lo:lo + EXPLANATION_PAGE_SIZE], "page": page,
                    "has_prev": page > 0, "has_next": len(items) > lo + EXPLANATION_PAGE_SIZE}), 200


@app.get("/api/explanations/incoming")
@login_required
def explanation_incoming_route():
    """画面3: 申請を受けた人が見る、申請した人が申請の時に読んだ内容（保存したもの）。両方ともユーザー名で、再生成しない。"""
    me = require_self(request.args.get("me"))
    other = (request.args.get("with") or "").strip()
    if not other:
        return jsonify({"error": "with が必要です"}), 400
    _mark_noindex()
    if not _xs.enabled_for(me, other, db_path=DB):
        return jsonify({"status": "off"}), 200
    row = _xs.pending_render(other, me, db_path=DB)
    if not row:
        return jsonify({"status": "none"}), 200
    names = _explanation_names(other, me)
    # 指示書74 §1-2〜§1-4: 保存した表示を切り分けて、受けた人の目的の側を先に並べ直す（文は保存したまま・再生成しない）。
    # 根拠は閉じて出す。指示書74 より前に保存した申請は、前の形（根拠を開いた形）のまま
    out = {"status": "ok", "html": X_explanation.incoming_html(row["symbolic_html"], names), "applicant_name": names["viewer"]}
    if X_explanation.is_d101(row["symbolic_html"]):
        # 指示書101 §3: 保存した表示が d101-v1 のときだけ、画面3 を新しい形にする（説明のほかの文も返す）。ほかの申請は前のまま
        out.update({"layout": X_explanation.D101_VERSION, "screen3": X_explanation.screen3_texts(names)})
    return jsonify(out), 200


@app.post("/api/explanations/supplement")
@login_required
def explanation_supplement_route():
    """画面1の「補足する」: 自分の文の言い換えについての補足（400 字まで）。運営だけが読む（相手には出さない）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("me"))
    other = _other_id(body)
    if not _xs.enabled_for(me, other, db_path=DB):
        return jsonify({"error": "説明が出ていない相手です"}), 404
    try:
        text = _xs.clean_supplement(body.get("text"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if not text:
        return jsonify({"error": "補足が空です"}), 400
    _xs.add_supplement("self", me, other, text, db_path=DB)
    return jsonify({"saved": True}), 200


# ── 承認までのやり取り（指示書74 §3）──────────────────────────────────────────────────
# 申請から承認（または見送り・取り下げ）までの間、申請者と受けた人が、その申請について言葉を交わす。説明が添えられた申請だけ
# （報告74 の確認 1）。承認されたら、承認時の説明と一緒に読むだけで残す。見送り・取り下げで消す（delete_pending）。
# 本文は台帳・pair_digest・render_digest・ログに入れない。
EXCHANGE_CLOSED_MESSAGE = "申請中の相手とだけ、やり取りができます"


def _period_since(me, other):
    """いまの接続が成立した時（承認の時の説明を、その接続のものだけにする。指示書109 §2-4）。"""
    from ledger import current_period
    j = current_period(me, other, db_path=DB)
    return j["established_at"] if j else None


def _exchange_render(me, other):
    """me と other の間の申請（説明を添えたもの）。(行, 申請した人, 受けた人, 書けるか)。無ければ (None, ...)。"""
    from ledger import connection_state
    state = connection_state(me, other, db_path=DB)
    if state in ("pending_out", "pending_in"):
        applicant, recipient = (me, other) if state == "pending_out" else (other, me)
        row = _xs.pending_render(applicant, recipient, db_path=DB)
        if row:
            return row, applicant, recipient, True
    if state == "connected":
        row = _xs.approved_render(me, other, db_path=DB, since=_period_since(me, other))
        if row and not row.get("deleted_at"):
            return row, row["from_subject"], row["to_subject"], False
    return None, None, None, False


def _month_day(at):
    """「11月15日」（受信箱の届いた日と同じ形。指示書74 追補2）。読めなければ空。
    日本の時刻の日付（指示書110 §6。前は UTC の日付で、日本の 0〜9 時の出来事が 1 日早く出ていた）。"""
    import jst_date
    return jst_date.month_day(at)


@app.get("/api/explanations/exchange")
@login_required
def explanation_exchange_get():
    """やり取りを読む（当事者の二人だけ）。申請中なら、開いた人宛ての発言を「読んだ」にする。
    status: off／none（申請が無い・説明が添えられていない）／open（申請中。書ける）／closed（承認の後。読むだけ）。"""
    me = require_self(request.args.get("me"))
    other = (request.args.get("with") or "").strip()
    if not other or other == me:
        return jsonify({"error": "with が必要です"}), 400
    _mark_noindex()
    if not _xs.enabled_for(me, other, db_path=DB):
        return jsonify({"status": "off"}), 200
    row, applicant, recipient, open_ = _exchange_render(me, other)
    if not row:
        return jsonify({"status": "none"}), 200
    from ledger import offer_messages_from
    names = _explanation_names(applicant, recipient)
    name_of = {applicant: names["viewer"], recipient: names["target"]}
    if open_:
        _xs.mark_exchange_read(row["id"], me, db_path=DB)
    offers = offer_messages_from(applicant, recipient, ("pending",) if open_ else ("established",), db_path=DB)
    mine = _xs.exchange_count(row["id"], me, db_path=DB)
    return jsonify({
        "status": "open" if open_ else "closed",
        "offer_messages": [{"name": name_of[applicant], "text": o["message"], "at": _month_day(o["at"])} for o in offers],
        "items": [{"mine": x["from"] == me, "name": name_of.get(x["from"], UNNAMED_LABEL), "text": x["text"],
                   "at": _month_day(x["at"])} for x in _xs.exchange_items(row["id"], db_path=DB)],
        "can_post": bool(open_ and mine < _xs.EXCHANGE_PER_PERSON),
        "remaining": max(0, _xs.EXCHANGE_PER_PERSON - mine) if open_ else 0,
        "limit": _xs.EXCHANGE_PER_PERSON, "max_chars": _xs.EXCHANGE_MAX}), 200


@app.post("/api/explanations/exchange")
@login_required
def explanation_exchange_post():
    """やり取りに 1 通書く（申請中の当事者だけ・1 通 400 字・1 つの申請で 1 人 10 通まで）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("me"))
    other = _other_id(body)
    if not _xs.enabled_for(me, other, db_path=DB):
        return jsonify({"error": "説明が出ていない相手です"}), 404
    row, applicant, recipient, open_ = _exchange_render(me, other)
    if not row or not open_:
        return jsonify({"error": "exchange_closed", "message": EXCHANGE_CLOSED_MESSAGE}), 409
    try:
        text = _xs.clean_exchange(body.get("text"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if not text:
        return jsonify({"error": "空です"}), 400
    if _xs.exchange_count(row["id"], me, db_path=DB) >= _xs.EXCHANGE_PER_PERSON:
        return jsonify({"error": f"この申請で書けるのは {_xs.EXCHANGE_PER_PERSON} 通までです"}), 400
    _xs.add_exchange(row["id"], me, other, text, db_path=DB)
    return jsonify({"saved": True,
                    "remaining": _xs.EXCHANGE_PER_PERSON - _xs.exchange_count(row["id"], me, db_path=DB)}), 201


@app.get("/api/explanations/exchange_unread")
@login_required
def explanation_exchange_unread():
    """新しいやり取りが届いている相手（申請中だけ。件数は出さない）。マイページの「申請済み」の行の印に使う（本人だけ）。"""
    me = require_self(request.args.get("me"))
    _mark_noindex()
    return jsonify({"from": sorted(_xs.unread_exchange_senders(me, db_path=DB))}), 200


@app.get("/api/explanations/declined_notes")
@login_required
def explanation_declined_notes_route():
    """見送りに添えられた補足を、申請した人に届ける（受信箱）。届けた後は残さない。"""
    me = require_self(request.args.get("me"))
    _mark_noindex()
    notes = _xs.take_decline_notes(me, db_path=DB)
    names = _resolve_names([n["from"] for n in notes], fallback=UNNAMED_LABEL)
    return jsonify([{"from_name": names.get(n["from"], UNNAMED_LABEL), "text": n["text"], "at": n["at"]} for n in notes]), 200


@app.get("/api/my/purposes")
@login_required
def my_purposes():
    """本人の目的（サーバーの不変 id と向かう先）と、与え像の有無（指示書57）。本人のみ。
    与え像が無い間は「現状で照合しています」をマイページに常設する（v4 互換）。"""
    me = require_self(request.args.get("id"))
    import v5
    doc = v5.get_doc(me, db_path=DB) or {}
    labels = {p.get("purpose_id"): str(p.get("向かう先") or "") for p in (doc.get("purposes") or [])}
    live = [n["purpose_id"] for n in v5.live_necessities_v5(me, db_path=DB)]
    _mark_noindex()
    return jsonify({"purposes": [{"purpose_id": p, "label": labels.get(p, "")} for p in live],
                    "has_offer": bool((v5.latest_offer(me, db_path=DB) or {}).get("sentences")),
                    "is_v5": _is_v5_subject(me)}), 200


def _purpose_order(me):
    """プロフィールの番号と同じ並び（登録した JSON の目的の順。生きている目的だけ）。"""
    import v5
    doc = v5.get_doc(me, db_path=DB) or {}
    live = {n["purpose_id"]: n for n in v5.live_necessities_v5(me, db_path=DB)}
    order = [p.get("purpose_id") for p in (doc.get("purposes") or []) if p.get("purpose_id") in live]
    order += [pid for pid in live if pid not in order]
    labels = {p.get("purpose_id"): str(p.get("向かう先") or "") for p in (doc.get("purposes") or [])}
    return [(pid, labels.get(pid, ""), live[pid]) for pid in order]


@app.get("/api/my/musts")
@login_required
def my_musts():
    """本人の目的ごとの必要像の文と「欠かせない要素」の印（マイページの表示だけ。指示書70 §4-2: 切り替えは外した。
    変えたいときは構造化し直す）。本人のみ。v4 の人（目的が無い）は purposes が空。数値は返さない。"""
    me = require_self(request.args.get("id"))
    import necessities as _nec
    out = [{"purpose_id": pid, "label": label, "number": i + 1,
            "needs": [{"text": str(x.get("文") or ""), "must": bool(x.get("必須")), "interest": x.get("型") == "関心"}
                      for x in (n.get("sentences") or [])]}
           for i, (pid, label, n) in enumerate(_purpose_order(me))]
    _mark_noindex()
    return jsonify({"purposes": out, "max_musts": _nec.MAX_MUSTS_PER_PURPOSE}), 200


@app.get("/api/connections/state")
@login_required
def connection_state_route():
    """本人から見た相手との状態（connected / pending_out / pending_in / declined_* / closed_* / none）。画面の出し分け用。
    ended（最後の接続が終わっている）・blocking（本人が受けない）・can_block（本人が受けないを選べる）は、本人の側の事実だけ。"""
    me = require_self(request.args.get("me"))
    other = (request.args.get("with") or "").strip()
    if not other:
        return jsonify({"error": "with が必要です"}), 400
    from ledger import pair_view
    import registration as REG
    st = REG.states([me, other], db_path=DB)                # 指示書106: 画面は、この「はい・いいえ」を読むだけ
    pv = pair_view(me, other, db_path=DB)                   # 指示書109: 相手が「受けない」にしたかでは変わらない形
    return jsonify({"state": pv["state"], "ended": pv["ended"], "blocking": pv["blocking"], "can_block": pv["can_block"],
                    "other_name": _plain_name(other),        # 確認の文の「〇〇さん」（指示書109 §2-1）
                    "me_registered": _reg_flag(st.get(me)), "other_registered": _reg_flag(st.get(other))}), 200


@app.get("/api/my/offers")
@login_required
def my_received_offers():
    """自分宛ての申し出と、その文（**受けた本人だけ**。第三者・公開 API には出さない）。"""
    me = require_self(request.args.get("id"))
    from ledger import received_offers
    offers = received_offers(me, db_path=DB)
    ids = sorted({o["from"] for o in offers})
    names = _resolve_names(ids, fallback=UNNAMED_LABEL)          # 「表示名（@ハンドル）」
    ones = {i: _one_liner_of(i) for i in ids}                    # 受信箱のカードの見出し（指示書63 段階1 §4-2）
    _mark_noindex()
    unread = _xs.unread_exchange_senders(me, db_path=DB)          # 新しいやり取りの印（指示書74 §1-1。件数は出さない）
    import registration as REG
    reg = REG.states(ids, db_path=DB)                              # 申請した人が登録済みか（指示書106 §3）
    return jsonify([{**o, "from_name": names.get(o["from"], UNNAMED_LABEL),
                     "from_one_liner": ones.get(o["from"], ""), "new_exchange": o["from"] in unread,
                     "from_registered": _reg_flag(reg.get(o["from"]))} for o in offers]), 200


def _one_liner_of(sid):
    """カードの見出しの一行: v5 は一行紹介、v4 は要約文（headline）。無ければ空。"""
    v = _v5_profile_block(sid)
    if v and v.get("one_liner"):
        return v["one_liner"]
    try:
        return _text_of((get_profile_view(sid, db_path=DB) or {}).get("headline"))
    except Exception:  # noqa: BLE001
        return ""


@app.post("/api/connections/offer-message/retract")
@login_required
def retract_offer_message_route():
    """送った本人が、自分の申し出の文を取り消す（成立後の会話の冒頭からも消える）。"""
    body = request.get_json(force=True, silent=True) or {}
    me = require_self(body.get("from_id"))
    from ledger import retract_offer_message
    return jsonify({"retracted": retract_offer_message(me, _other_id(body), db_path=DB)}), 200


def _snapshot_pair_resolver(founder, joiner):
    """成立時: 両者の最新 snapshot_id を返す（未再構造化は None）。指示書12 §4-2。"""
    try:
        from snapshots import latest_snapshot_id
        return {founder: latest_snapshot_id(founder, db_path=DB),
                joiner:  latest_snapshot_id(joiner, db_path=DB)}
    except Exception:  # noqa: BLE001
        return None


def _conn_ref_resolver(subject, purpose_id=None):
    """接続の根拠（指示書18 §1-2）: profile.structured の content_hash と
    necessity.published の event_hash（無ければ None）。null と空文字を区別する。
    指示書57: 目的のある申し出は、**その目的の最新の**必要像の event_hash（別の目的を根拠にしない）。"""
    try:
        from subject_ledger import latest_profile_content_hash
        from necessities import latest_published_event_hash
        import v5
        nh = (v5.latest_event_hash_for_purpose(subject, purpose_id, db_path=DB) if purpose_id
              else latest_published_event_hash(subject, db_path=DB))
        return {"profile_snapshot_hash": latest_profile_content_hash(subject, db_path=DB),
                "necessity_hash": nh}
    except Exception:  # noqa: BLE001
        return {"profile_snapshot_hash": None, "necessity_hash": None}


_NEC_NUM_KEYS = ("gate_s", "gate_u", "gamma", "p_sharpness", "alpha", "beta")


def _timeline_is_partner(user_id, viewer, vessels):
    """viewer が user_id と成立済み接続を持つ当事者の相手か（指示書12改訂 §4-3）。"""
    if not viewer or viewer == user_id:
        return False
    for v in vessels:
        join = (v.get("joins") or [{}])[0]
        parties = {v.get("founder"), join.get("joiner")}
        if parties == {user_id, viewer} and join.get("established_at"):
            return True
    return False


@app.get("/api/timeline/<user_id>")
def api_timeline(user_id):
    """
    軌跡（指示書12改訂 §4-3）: user_snapshots と接続の履歴事実を時系列マージ。
    閲覧者3層で絞る:
      - 本人      : 全部（will/state/necessity_text/evidence_span/数値）
      - 当事者の相手: will/state/necessity_text（evidence_span・数値なし。vulnerable_hidden でも中身表示）
      - 第三者    : necessity_text のみ。vulnerable_hidden の時点は中身を出さない（存在の事実は残す）
    接続の事実（成立・離脱）は全層に公開。**理由は一切含めない**（原則3）。

    閲覧者の同一性は **セッション（subject_id）が唯一の根拠**（指示書36・25 §2-2）。
    `?viewer=` は後方互換で受け取るが**認可には使わない**（セッションと一致しなければ第三者扱い）。
    未ログインは 401 にせず**第三者**として応答する（第三者にも見せる情報があるため・§2-2）。
    """
    # ?viewer= の自己申告は使わない。本人/相手はセッションの subject_id だけで判定する。
    viewer = current_subject_id()   # 未ログインは None＝第三者
    is_owner = bool(viewer) and viewer == user_id

    try:
        vessels = load_all_vessels(db_path=DB)
    except Exception:  # noqa: BLE001
        vessels = []
    is_partner = _timeline_is_partner(user_id, viewer, vessels)
    viewer_role = "owner" if is_owner else ("partner" if is_partner else "third")

    # 第三者向け necessity_text の公開閾値（指示書11・§2-3）。/api/profile と同じ線を timeline にも
    # 適用する（閾値より前に作られた時点の必要像は第三者に出さない）。本人・相手は対象外。
    public_since = _necessity_public_since()

    def _necessity_public_for_third(created_at):
        from datetime import datetime, timezone
        if not created_at:
            return False
        try:
            dt = datetime.fromisoformat(str(created_at))
        except ValueError:
            return False
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt >= public_since

    import snapshots as _snapshots
    import trajectory as _traj

    def _snaps_of(uid):
        try:
            return _snapshots.get_snapshots(uid, db_path=DB)
        except Exception:  # noqa: BLE001
            return []
    snaps = _snaps_of(user_id)

    # 接続の相手の表示名（生 id を表示に出さない・項目114／50 v3 136）
    others = set()
    for v in vessels:
        join = (v.get("joins") or [{}])[0]
        if user_id in (v.get("founder"), join.get("joiner")):
            others.add(join.get("joiner") if user_id == v.get("founder") else v.get("founder"))
    names = _resolve_names([o for o in others if o], fallback=UNNAMED_LABEL)

    # 平坦な items（後方互換）。可視性は指示書50 v3 §1: 第三者にも本文（伏せた時点を除く）、
    # 根拠・内部数値・raw は本人のみ。
    items = []
    for s in snaps:
        c = _traj._content(s, viewer_role, _necessity_public_for_third(s.get("created_at"))
                           if viewer_role == "third" else True)
        item = {"kind": "snapshot", "at": s.get("created_at"),
                "snapshot_id": s.get("snapshot_id"),
                "schema_version": s.get("schema_version", "")}
        if c is None:
            item["hidden"] = True            # 存在の事実のみ・中身は出さない
        else:
            item.update({k: v for k, v in c.items() if k != "numbers"})
            if viewer_role == "owner":
                item["numbers"] = c["numbers"]
            if viewer_role in ("owner", "partner"):
                item["vulnerable_hidden"] = bool(s.get("vulnerable_hidden"))
        items.append(item)

    # 接続の履歴事実（全層公開・理由なし）。表示は表示名（other は URL 用の識別子）。
    for v in vessels:
        join = (v.get("joins") or [{}])[0]
        founder, joiner = v.get("founder"), join.get("joiner")
        if user_id not in (founder, joiner):
            continue
        other = joiner if user_id == founder else founder
        est = join.get("established_at")
        if est:
            items.append({"kind": "connection", "event": "established", "at": est,
                          "other": other, "other_name": names.get(other) or UNNAMED_LABEL,
                          "vessel_id": v.get("vessel_id")})
        ts = join.get("terminal_state")   # 離脱・解消は「事実」として（理由は持たない）
        if ts and ts not in ("active", None) and join.get("closed_at"):
            items.append({"kind": "connection", "event": "ended", "at": join.get("closed_at"),
                          "other": other, "other_name": names.get(other) or UNNAMED_LABEL,
                          "vessel_id": v.get("vessel_id")})

    items.sort(key=lambda x: x.get("at") or "")
    tree = _traj.build(user_id, viewer_role, snaps, vessels, names=names,
                       necessity_public_for=(_necessity_public_for_third if viewer_role == "third"
                                             else (lambda _at: True)),
                       # 与え像は与え像の公開の閾値（指示書64 §1-3）。本人・接続の相手は対象外。
                       offer_public_for=(_offer_public if viewer_role == "third" else (lambda _at: True)),
                       other_snaps_of=_snaps_of, db_path=DB)
    _mark_noindex()     # 軌跡は公開だが検索の対象にしない（切り取られた引用を招かない・50 v3 §3-5）
    return jsonify({"user_id": user_id, "is_owner": is_owner,
                    "viewer_role": viewer_role, "items": items, **tree})


@app.post("/api/snapshot/<snapshot_id>/visibility")
@login_required
def api_snapshot_visibility(snapshot_id):
    """
    本人が時点の中身を第三者に伏せる/戻す（指示書12改訂 §4-4）。所有者一致のときのみ。
    消すのではなく第三者表示を止めるだけ。接続の結末は対象外（伏せられない）。
    §4-2 の指摘: hidden=false で「公開方向」に戻せる（＝第三者へ再露出）ため、
    id を知る第三者による書き換えを防ぐ必要がある → セッション本人限定にゲート（指示書22 第1群）。
    """
    body = request.get_json(force=True, silent=True) or {}
    owner_id = require_self(body.get("id"))
    if not owner_id:
        return jsonify({"error": "id が必要です"}), 400
    hidden = bool(body.get("hidden"))
    from snapshots import set_snapshot_hidden
    ok = set_snapshot_hidden(snapshot_id, owner_id, hidden, db_path=DB)
    if not ok:
        return jsonify({"error": "対象のスナップショットが見つかりません（所有者のみ変更できます）"}), 404
    return jsonify({"ok": True, "snapshot_id": snapshot_id, "vulnerable_hidden": hidden})


_VISIBILITY_SCOPES = ("public", "private")


@app.post("/api/profile/<user_id>/visibility")
@login_required
def api_profile_visibility(user_id):
    """本人がプロフィールの公開範囲を変更（指示書17 §5: visibility.changed）。

    セッション本人限定（指示書22 第1群）。path/body の id はセッションの subject_id と
    一致必須（不一致は 403・未ログインは 401）。scope は public|private。
    profiles.visibility を更新し、visibility.changed を台帳へ（churn は関数側で防止）。
    """
    body = request.get_json(force=True, silent=True) or {}
    require_self(user_id)  # path が本人（セッション）と一致しなければ 403
    require_self((body.get("id") or "").strip() or None)  # body の id も一致必須（明示指定時）
    scope = (body.get("scope") or "").strip()
    if scope not in _VISIBILITY_SCOPES:
        return jsonify({"error": f"scope は {'/'.join(_VISIBILITY_SCOPES)}"}), 400
    if not set_profile_visibility(user_id, scope, db_path=DB):
        return jsonify({"error": "プロフィールが見つかりません"}), 404
    try:
        from subject_ledger import publish_visibility_changed
        publish_visibility_changed(user_id, scope, actor=user_id, db_path=DB)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[visibility.changed] 記録skip（変更は成功）: {e}")
    return jsonify({"ok": True, "id": user_id, "scope": scope}), 200


@app.get("/api/my/vessels")
@login_required
def api_my_vessels():
    """
    当事者本人が関わる vessel のみ返す（指示書09 §3-4）。全台帳の無認証公開を廃止し、
    mypage/inbox がクライアント側で行っていた絞り込み（founder==id または joins[0].joiner==id）
    をサーバー側に移す。返す vessel 構造は現状のまま（当事者には全情報が見えてよい）。
    本人限定の接続情報のため、セッション本人限定にゲート（指示書22 第2群）。
    """
    my_id = require_self(request.args.get("id"))
    if not my_id:
        return jsonify({"error": "id が必要です"}), 400
    mine = [
        v for v in load_all_vessels(db_path=DB)
        if v.get("founder") == my_id
        or ((v.get("joins") or [{}])[0].get("joiner") == my_id)
    ]
    # 表示名を各 vessel に付ける（指示書30）。生 id は画面に出さない（指示書55 172）。
    ids = [v.get("founder") for v in mine]
    for v in mine:
        for j in (v.get("joins") or []):
            ids.append(j.get("joiner"))
    names = _resolve_names(ids, fallback=UNNAMED_LABEL)
    for v in mine:
        v["founder_name"] = names.get(v.get("founder"), UNNAMED_LABEL)
        for j in (v.get("joins") or []):
            j["joiner_name"] = names.get(j.get("joiner"), UNNAMED_LABEL)
    # 成立していない組だけ、二人が登録済みか（指示書106 §3: 「処理中」の代わりの文を画面が選ぶ）
    open_ = [v for v in mine if not v.get("is_connected")]
    if open_:
        import registration as REG
        def _other(v):
            return (v.get("joins") or [{}])[0].get("joiner") if v.get("founder") == my_id else v.get("founder")
        reg = REG.states([my_id] + [_other(v) for v in open_], db_path=DB)
        for v in open_:
            v["self_registered"] = _reg_flag(reg.get(my_id))
            v["other_registered"] = _reg_flag(reg.get(_other(v)))
    return jsonify(mine)


@app.get("/ledger")
def get_ledger():
    """全 vessel（開発コンソール台帳用）。POX_DEBUG=1 のときのみ（本番は 404）。
    当事者向けは /api/my/vessels を使う。"""
    if not _debug_enabled():
        abort(404)
    return jsonify(load_all_vessels(db_path=DB))


# 旧 GET /seekers/<id>（単体 seeker 原文・消費者ゼロのオーファン）は指示書09 §3-1 で削除。


@app.get("/api/profile/<user_id>")
def api_profile(user_id):
    """profile_view（view_overrides 適用済み）のみ返す。seeker は絶対に返さない。
    公開条件を満たす necessity があれば necessity_text だけをマージ（数値・evidence_span は出さない・指示書11）。"""
    pv = get_profile_view(user_id, db_path=DB)
    if pv is None:
        return jsonify({"error": "プロフィールが見つかりません"}), 404
    pub_nec = get_public_necessity(user_id)   # None なら足さない（既存分・未生成は出ない）
    if pub_nec:
        pv["necessity_text"] = pub_nec["necessity_text"]
    v5_block = _v5_profile_block(user_id)      # v5 の人だけ（目的ごと・関心。力になれることは本人の API だけ）
    if v5_block:
        pv["v5"] = v5_block
    # 表示名（指示書30）。生 id は画面に出さない（指示書55 172）。未設定なら「表示名未設定」。
    # subject_id は画面の遷移用（URL）に返すだけで、表示には使わない。
    pv["subject_id"] = user_id
    import handles
    raw = _resolve_names([user_id], fallback=UNNAMED_LABEL, with_handle=False).get(user_id) or UNNAMED_LABEL
    pv["display_name_set"] = raw != UNNAMED_LABEL
    pv["display_name"] = raw                                   # 表示名だけ（編集欄の初期値）
    pv["handle"] = handles.get_handle(user_id, db_path=DB)     # 未設定なら None（本人に導線を出す）
    pv["display_label"] = _label(raw if pv["display_name_set"] else "", pv["handle"]) or UNNAMED_LABEL
    return jsonify(pv)


@app.get("/api/my/necessity")
@login_required
def api_my_necessity():
    """本人向け: 自分の必要像（necessity_text＋evidence_span）を返す。数値は出さない（§4-4）。
    evidence_span は本人限定情報のため、セッション本人限定にゲート（指示書22 第1群）。
    公開条件に関わらず本人は自分の必要像を見られる。"""
    my_id = require_self(request.args.get("id"))
    if not my_id:
        return jsonify({"error": "id が必要です"}), 400
    nec = get_owner_necessity(my_id)
    return jsonify(nec or {})


@app.get("/api/my/profile_v5")
@login_required
def api_my_profile_v5():
    """本人向けの v5 の本文（目的ごとの必要像と根拠・力になれること・関心）。数値は出さない。v5 でなければ {}。
    閾値より前の版の必要像も本人には出す（needs_public で「他の人には表示されない」と示す）。"""
    me = require_self(request.args.get("id"))
    _mark_noindex()
    return jsonify(_v5_profile_block(me, owner=True) or {}), 200


@app.get("/api/profile/<user_id>/edit")
@login_required
def api_profile_edit(user_id):
    """「見せ方を編集」用。base profile_view と現在の view_overrides を返す（seeker原文は返さない）。
    編集前の view_overrides は本人限定情報のため、セッション本人限定にゲート（指示書22 第2群）。"""
    require_self(user_id)  # path が本人（セッション）と一致しなければ 403 / 未ログインは 401
    data = get_profile_edit_data(user_id, db_path=DB)
    if data is None:
        return jsonify({"error": "プロフィールが見つかりません"}), 404
    return jsonify(data)


_CORE_STATE_KEYS = ("state_have", "state_can_type", "state_bound", "state_unsorted")


def _edit_core_v4(profile_id, fields):
    """「中身を編集」を **profiles_v4 に直接反映**する（指示書18 作業B/C）。

    表示の正が profiles_v4 のため、編集を必ず表示へ通す。v3 seeker の有無に依存せず、
    リクエストで来た項目（fields: 意志 / state_*）を既存 v4 行へ上書きする。v4 未登録の
    ユーザー（＝表示が v3 フォールバックの人）は対象外で False を返す。

    既存必要像があるときだけ登録と同じ経路で v4 ベクトルを作り直す（必要像は各自AIの
    所有物のため **サーバー生成しない**・is_fallback=False。古い必要像テキストで再ベクトル化し
    status=ready・needs_regeneration は廃止・指示書28 §6-2）。derived_necessity は触らない。

    戻り値: profiles_v4 を更新したか（v4 未登録・非Postgres・変化なしは False）。
    """
    if not is_postgres():
        return False
    from db_v4 import receive_profile_v4, GEN_READY, MODEL_TAG
    store = _v4_store()
    existing = store.get_profile(profile_id)
    if existing is None:
        return False  # v4 未登録 → 表示は v3 フォールバック。対象なし

    def _pick(key_v4, key_field):
        return str(fields[key_field]) if key_field in fields else (existing.get(key_v4) or "")

    # 意志の編集を表示にも通す（指示書18 追補）。プロフィール表示の主要行
    # 「いま目指していること」は will_where = supporting_raw['意志_どこへ'] を優先し、
    # 無いときだけ will_text にフォールバックする。①由来の意志_どこへ があると、意志欄
    # （will_text）だけ編集しても表示が変わらない。そこで意志を編集したときは、照合用の
    # will_text と、表示用の意志_どこへ の**両方**を編集値に揃える（なぜ/経験の段は①の
    # ままにして触らない）。
    supporting = dict(existing.get("supporting_raw") or {})
    if "意志" in fields and str(fields["意志"]) != (existing.get("will_text") or ""):
        # 意志を実際に変更したときだけ、表示の主要行（意志_どこへ）も追従させる。
        # 変更が無い再保存では①由来の意志_どこへ を上書きしない（churn 防止）。
        supporting["意志_どこへ"] = str(fields["意志"])

    profile_input = {
        "will_text":      _pick("will_text", "意志"),
        "state_have":     _pick("state_have", "state_have"),
        "state_can_type": _pick("state_can_type", "state_can_type"),
        "state_bound":    _pick("state_bound", "state_bound"),
        "state_unsorted": _pick("state_unsorted", "state_unsorted"),
        "supporting_raw": supporting,   # 既存 v4 素材を保持しつつ意志_どこへ のみ追従
    }
    # 実変化が無ければ何もしない（churn 防止・不用意な状態遷移を避ける）。
    unchanged = (profile_input["will_text"] == (existing.get("will_text") or "")
                 and supporting == (existing.get("supporting_raw") or {})
                 and all(profile_input[k] == (existing.get(k) or "") for k in _CORE_STATE_KEYS))
    if unchanged:
        return False

    nec = store.get_necessity(profile_id, MODEL_TAG)
    will_vectorize = bool(nec and (nec.get("necessity_text") or "").strip())
    keep_status = (store.get_profile_status(profile_id) or {}).get("generation_status") or GEN_READY
    # 表示を必ず更新（necessity=None で derived_necessity 不変）。再ベクトル化時のみ READY。
    receive_profile_v4(store, profile_id, profile_input, necessity=None,
                       generation_status=GEN_READY if will_vectorize else keep_status)
    if will_vectorize:
        _spawn_v4_job(profile_id, profile_input, nec, is_fallback=False)
    return True


@app.post("/api/profile/<user_id>/core")
@login_required
def api_profile_core(user_id):
    """「中身を編集」。v4（意志/現状4スロット）対応。profile_view を再生成する。
    **本人のみ**（指示書55 PR-A: 以前は未認証で誰のプロフィールでも書き換えられた）。"""
    user_id = require_self(user_id)
    if _is_v5_subject(user_id):
        return jsonify(V5_EDIT_BLOCKED), 409
    body = request.get_json(force=True, silent=True) or {}
    fields = {}
    if "意志" in body:
        fields["意志"] = body["意志"]
    for k in ("state_have", "state_can_type", "state_bound", "state_unsorted"):
        if k in body:
            fields[k] = body[k]
    # v3 後方互換
    for k in ("求めている", "能力", "フェーズ"):
        if k in body:
            fields[k] = body[k]
    # v3（profiles/seekers）を更新（行があれば）。v4 のみのユーザーは False になる。
    out = {}
    v3_ok = update_seeker_core(user_id, fields, db_path=DB, out=out)
    # v4（profiles_v4・表示の正）へ直接反映。v4 未登録なら False。
    v4_changed = False
    try:
        v4_changed = _edit_core_v4(user_id, fields)
    except Exception as e:  # noqa: BLE001
        app.logger.warning(f"[edit-core-v4] skip（v3編集は保存済み）: {e}")
    if not v3_ok and not v4_changed:
        return jsonify({"error": "プロフィールが見つかりません"}), 404
    changed = bool(out.get("changed_core")) or v4_changed
    return jsonify({"ok": True, "changed_core": changed})


@app.put("/api/profile/<user_id>/overrides")
@login_required
def api_profile_overrides(user_id):
    """「見せ方を編集」の保存。view_overrides のみ更新（再生成なし §5.1）。
    **本人のみ**（指示書55 PR-A: 以前は未認証で誰の見せ方でも書き換えられた）。"""
    user_id = require_self(user_id)
    body = request.get_json(force=True, silent=True) or {}
    overrides = body.get("overrides", body)
    if not save_view_overrides(user_id, overrides, db_path=DB):
        return jsonify({"error": "プロフィールが見つかりません"}), 404
    return jsonify({"ok": True})


@app.get("/mypage")
def mypage():
    # ログイン中で、いまの版のポリシーに同意していない人には、このセッションで一度だけ更新の同意を出す（指示書70 §4-3。
    # セッションが長く続いていて「次のログイン」が来ない人のため）。
    sid = current_subject_id()
    if sid and session.get("policy_prompted") != TERMS_VERSION and not _policy_consented(sid):
        return redirect("/policy-update?next=" + _urlquote(request.full_path.rstrip("?"), safe=""))
    return render_template("mypage.html")


@app.get("/policy-update")
def policy_update():
    """いまの版のプライバシーポリシーへの同意の画面。ログインで一度だけ出す（指示書70 §4-3）。
    前の版に同意した人には更新のお知らせ（指示書103 §1-4）、一度も同意していない人には確認（§1-5）。
    「あとで」でも先へ進める（同意するまで、文を新しくパソコンに送らず、その人の説明も作らない）。"""
    nxt = _safe_next(request.args.get("next")) or "/mypage"
    sid = current_subject_id()
    if not sid or _policy_consented(sid):
        return redirect(nxt)
    session["policy_prompted"] = TERMS_VERSION      # このセッションでは、もう出さない
    _mark_noindex()
    return render_template("policy_update.html", next_url=nxt, first=not _policy_ever_consented(sid))


# ── 新規ページルート ────────────────────────────────────────

@app.get("/about")
def about():
    return render_template("about.html")


@app.get("/connect")
def connect():
    """「つながる」入口（指示書10）。v4 照合のおすすめ＋登録者一覧を出す表示ページ。"""
    return render_template("connect.html")


@app.get("/privacy")
def privacy():
    """プライバシーポリシー（指示書13）。認証不要・誰でも閲覧可。"""
    return render_template("privacy.html")


# 構造化プロンプトの唯一の正（指示書60 §1）。画面はここから読み込み、本文をテンプレートに直書きしない。
PROMPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "prompts")
PROMPT_FILES = {"prompt_a": "v5_A_dialogue.txt", "prompt_b": "v5_B_selfwrite.txt"}


def _read_prompts():
    out = {}
    for key, name in PROMPT_FILES.items():
        with open(os.path.join(PROMPT_DIR, name), encoding="utf-8") as f:
            out[key] = f.read()
    return out


@app.get("/register")
def register():
    return render_template("register.html", terms_version=TERMS_VERSION, **_read_prompts())


@app.get("/profile/<seeker_id>")
def profile(seeker_id):
    """旧 URL（生 id）。ハンドルがあれば /u/<ハンドル> へ移す（アドレス欄に生 id を出さない。188）。
    ハンドル未設定の人はこの URL のまま（設定するまで表示名のみ）。"""
    import handles
    h = handles.get_handle(seeker_id, db_path=DB)
    if h:
        return redirect(f"/u/{h}", code=301)
    return render_template("profile.html", profile_subject=seeker_id)


@app.get("/u/<handle>")
def profile_by_handle(handle):
    """プロフィールの URL（指示書55 §3-7）。退役したハンドルは誰にも解決しない（404）。"""
    import handles
    sid = handles.subject_for(handle, db_path=DB)
    if sid is None:
        abort(404)
    return render_template("profile.html", profile_subject=sid)


@app.post("/api/my/handle")
@login_required
def set_my_handle():
    """ハンドルの初回設定（既存ユーザーの導線）。**一意・不変**。設定済みなら 409（変えられない）。"""
    import handles
    body = request.get_json(force=True, silent=True) or {}
    sid = require_self(body.get("id"))
    if not sid:
        return jsonify({"error": "ログインが必要です"}), 401
    try:
        h = handles.set_handle(sid, body.get("handle") or "", db_path=DB)
    except handles.HandleError as e:
        return jsonify({"error": str(e)}), 400
    except (handles.HandleTaken, handles.HandleImmutable) as e:
        return jsonify({"error": str(e)}), 409
    return jsonify({"handle": h}), 201


@app.get("/api/handle/check")
@login_required
def check_handle():
    """ハンドルが使えるか（書式・重複）。書き込まない。"""
    import handles
    try:
        h = handles.check(request.args.get("h") or "", current_subject_id(), db_path=DB)
    except handles.HandleError as e:
        return jsonify({"available": False, "error": str(e)}), 200
    except handles.HandleTaken as e:
        return jsonify({"available": False, "error": str(e)}), 200
    return jsonify({"available": True, "handle": h}), 200


@app.get("/inbox")
def inbox():
    return render_template("inbox.html")


@app.get("/edit")
def edit():
    return render_template("edit.html")


@app.get("/conversation")
def conversation():
    return render_template("conversation.html")


@app.get("/communities")
def communities():
    return render_template("communities.html")


@app.get("/community/<community_id>")
def community_page(community_id):
    return render_template("community.html")


@app.get("/trajectory/<user_id>")
def trajectory_page(user_id):
    """軌跡のページ（指示書50 v3 §3-5）。過去版は単独ページにせず #vN のアンカーで指す。
    公開（誰でも読める）だが検索の対象にしない（X-Robots-Tag: noindex）。"""
    _mark_noindex()
    return render_template("trajectory.html", user_id=user_id)


@app.get("/talk/<talk_id>")
def talk_page(talk_id):
    """トーク詳細ページ（指示書43 §2-1: モーダルを廃止し独立ページに）。

    行為の導線（参加の申し出・達成の提案・発言欄・票）と参加者の一覧は、閲覧者ごとに
    サーバー側でレンダリングする（指示書48 §4-2: 表示の可否をレンダリング結果で検証できる）。
    メンバー限定のトークを第三者が開いた場合は view=None（API と同じく存在を出さない）。"""
    import talks
    view = None
    talk = talks.get_talk(talk_id, db_path=DB)
    if talk is not None and talk["kind"] in (talks.CHAT, talks.ADMISSION):
        _mark_noindex()                                  # 加入トーク・チャットは索引させない（45 A-3）
    if talk is not None and not (talk["kind"] in (talks.CHAT, talks.ADMISSION)
                                 and not _is_ctx_member(talk["ctx"], current_subject_id())):
        view = _talk_public_view(talk)
    return render_template("talk.html", view=view)


# ── メッセージ API ────────────────────────────────────────────

@app.post("/messages")
@login_required
def post_message():
    """DM 送信。送信者(from_id)はセッション本人に束縛（指示書26）。未ログインは 401・なりすましは 403。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        return jsonify({"error": "JSON が読めません"}), 400
    from_id = require_self(body.get("from_id"))
    to_id   = body.get("to_id")
    msg_body = (body.get("body") or "").strip()
    attachment_url = body.get("attachment_url")
    if not from_id or not to_id or (not msg_body and not attachment_url):
        return jsonify({"error": "from_id, to_id, body か attachment_url が必要です"}), 400
    # 送る画面が 1 通ごとに作る鍵（指示書110 §4。無くても送れる）。同じ送り手・同じ鍵なら、前のメッセージを返す。
    # 接続が終わった後のやり直しでも、前のメッセージがあれば成功（接続の確かめより先に見る）
    import messages as _msgs
    client_key = body.get("client_key")
    if client_key is not None and not (isinstance(client_key, str) and _msgs.CLIENT_KEY_RE.match(client_key)):
        return jsonify({"error": "送る鍵の形が違います。画面を読み込み直してください。"}), 400
    if client_key:
        prev = _msgs.sent_with_key(from_id, client_key, db_path=DB)
        if prev:
            if prev["to_id"] != to_id:                             # 画面は宛先が変われば鍵を作り直す。ほかの宛先には返さない
                return jsonify({"error": "送る鍵が、ほかの宛先のメッセージと同じです。画面を読み込み直してください。"}), 409
            return jsonify({**prev, "replay": True}), 200
    # DM は接続の成立後だけ（指示書55 §0-10）。接続前は「申し出」（とその文）だけを送れる。
    from ledger import is_connected, pair_view
    if not is_connected(from_id, to_id, db_path=DB):
        if pair_view(from_id, to_id, db_path=DB)["ended"]:        # 終わった接続の二人（指示書109 §5）
            return jsonify({"error": "closed", "message": _CT.TEXT["messages_closed"]}), 403
        return jsonify({"error": "メッセージは接続が成立してから送れます。まず「つながりたいと伝える」から申し出てください。"}), 403
    msg = send_message(from_id, to_id, msg_body, attachment_url=attachment_url, db_path=DB, client_key=client_key or None)
    if msg.get("replay"):                                          # 同じ鍵が同時に来た（後のものは書かない）
        return jsonify(msg), 200
    return jsonify(msg), 201


# ── 表示名の解決（指示書30）─────────────────────────────────────────────────
# 同一性は subject_id。表示名は通常DBの可変値で、台帳/ハッシュ/三つ組には入れない。
# コミュニティは communities.name を正とし、display_names には二重に持たない（食い違い防止）。

UNNAMED_LABEL = "表示名未設定のアカウント"


def _resolve_names(subject_ids, fallback=None, with_handle=True):
    """複数 subject_id → {sid: 表示}。community は communities.name、個人は「表示名（@ハンドル）」
    （指示書55-2 PR-D。表示名が無ければ「@ハンドル」、どちらも無ければ fallback＝未指定なら subject_id）。
    参加・加入系の画面は fallback=UNNAMED_LABEL を渡し、生 id を表示に出さない（指示書48 114・テスト49）。"""
    import display_names, handles
    ids = [s for s in {s for s in subject_ids if s}]
    if not ids:
        return {}
    dn = display_names.get_many(ids, db_path=DB)
    hs = handles.get_many(ids, db_path=DB) if with_handle else {}
    out = {}
    for s in ids:
        c = get_community(s, db_path=DB)          # community_id は subject_id と同空間
        if c:
            out[s] = c["name"] or (fallback or s)
            continue
        out[s] = _label(dn.get(s), hs.get(s)) or (fallback or s)
    return out


def _label(name, handle):
    """表示は「表示名（@ハンドル）」（指示書55 §0-9）。片方しか無ければある方だけ。"""
    if name and handle:
        return f"{name}（@{handle}）"
    if handle:
        return f"@{handle}"
    return name or ""


def _resolve_name(subject_id):
    return _resolve_names([subject_id]).get(subject_id, subject_id) if subject_id else subject_id


@app.post("/api/my/display-name")
@login_required
def set_my_display_name():
    """本人の表示名を設定/変更（上書き・履歴なし）。空にすると未設定＝subject_id 表示に戻る。
    redact・30字上限・本人限定（require_self）。一意性は課さない。"""
    body = request.get_json(force=True, silent=True) or {}
    sid = require_self(body.get("id"))
    if not sid:
        return jsonify({"error": "ログインが必要です"}), 401
    import display_names
    saved = display_names.set_display_name(sid, body.get("name") or "", db_path=DB)
    return jsonify({"subject_id": sid, "display_name": saved or sid, "is_set": saved is not None})


@app.get("/api/conversation")
@login_required
def api_conversation():
    """本人が当事者の会話のみ返す。me はセッション本人限定にゲート（指示書22 第2群）。"""
    me    = require_self(request.args.get("me"))
    other = request.args.get("with")
    if not me or not other:
        return jsonify({"error": "me と with が必要です"}), 400
    msgs = get_conversation(me, other, db_path=DB)
    # 成立後は申し出の文を会話の冒頭に残す（指示書55 §3-5。送った本人が取り消したものは出ない）。
    from ledger import offer_messages_between, current_period
    offers = []
    if current_period(me, other, db_path=DB):     # 一度でもつながった二人（終わった後も冒頭に残す。指示書109 §2-3）
        offers = [{"kind": "offer", "from_id": o["from"], "to_id": o["to"], "body": o["message"],
                   "created_at": o["at"]} for o in offer_messages_between(me, other, db_path=DB)]
    msgs = offers + list(msgs)
    names = _resolve_names([m["from_id"] for m in msgs] + [me, other], fallback=UNNAMED_LABEL)
    for m in msgs:
        m["from_name"] = names.get(m["from_id"], UNNAMED_LABEL)
    return jsonify(msgs)   # 配列のまま（各要素に from_name を付与・後方互換）


# ── ファイルアップロード API ──────────────────────────────────
@app.post("/api/upload")
@login_required
def api_upload():
    """添付アップロード。メッセージ送信の一部のためログイン必須（指示書26）。未ログインは 401。"""
    if "file" not in request.files:
        return jsonify({"error": "ファイルがありません"}), 400
    f = request.files["file"]
    if not f.filename or not _allowed_file(f.filename):
        return jsonify({"error": "許可されていないファイル形式です"}), 400
    ext = secure_filename(f.filename).rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex[:12]}.{ext}"
    f.save(os.path.join(UPLOAD_DIR, unique_name))
    return jsonify({"url": f"/static/uploads/{unique_name}"}), 201


# ── インボックス API ──────────────────────────────────────────

@app.get("/api/inbox")
@login_required
def api_inbox():
    """本人の受信箱。id はセッション本人限定にゲート（指示書22 第2群）。"""
    my_id = require_self(request.args.get("id"))
    if not my_id:
        return jsonify({"error": "id が必要です"}), 400
    convs   = get_inbox_summary(my_id, db_path=DB)
    # メッセージ一覧は表示名のみでよい（指示書30）。
    names = _resolve_names([c.get("other_id") for c in convs], fallback=UNNAMED_LABEL)
    for c in convs:
        c["other_name"] = names.get(c.get("other_id"), UNNAMED_LABEL)
    unread  = get_unread_count(my_id, db_path=DB)
    vessels = load_all_vessels(db_path=DB)
    need_approval = sum(
        1 for v in vessels
        if not v["is_connected"]
        and (v["founder"] == my_id or (v["joins"][0]["joiner"] if v["joins"] else "") == my_id)
        and _needs_my_approval(v, my_id)
    )
    return jsonify({"conversations": convs, "unread_count": unread, "pending_approvals": need_approval})


def _needs_my_approval(vessel, my_id: str) -> bool:
    j = (vessel.get("joins") or [{}])[0]
    approvers = {a["from"] for a in (j.get("approvals") or [])}
    other = j.get("joiner") if vessel["founder"] == my_id else vessel["founder"]
    return bool(other) and other in approvers and my_id not in approvers


# ── コミュニティ API ──────────────────────────────────────────

@app.post("/api/communities")
@login_required
def api_create_community():
    """コミュニティ作成（創設者の member.joined を台帳へ）。台帳に書くため本人セッション限定に
    ゲート（指示書25 §3・指示書23 §4 の記述誤り訂正）。founder_id はセッションと一致必須。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        return jsonify({"error": "JSON が読めません"}), 400
    name        = body.get("name", "").strip()
    description = body.get("description", "")
    founder_id  = require_self((body.get("founder_id") or "").strip() or None) or ""
    if not name or not founder_id:
        return jsonify({"error": "name と founder_id が必要です"}), 400
    community = create_community(founder_id, name, description, db_path=DB)
    return jsonify(community), 201


@app.get("/api/communities")
def api_get_communities():
    return jsonify(get_all_communities(db_path=DB))


def _intent_public(intent):
    """指示書39（§3-1 の判断）: 合意前の提起は第三者に見せない。
      proposed（合意前）        … 非公開（メンバーのみ）
      agreed / completed        … 公開
      cancelled（合意後の取消）  … 公開（成立した事実の後の終了）
      cancelled（合意前の取消）  … 非公開（痕跡を残さない）
    判定は台帳から算出済みの status / agreed だけを使い、台帳イベントには触れない。"""
    st = (intent or {}).get("status")
    if st in ("agreed", "completed"):
        return True
    if st == "cancelled":
        return intent.get("agreed") is True     # 合意後に取り消されたものだけ公開
    return False                                # proposed（合意前）


def _is_ctx_member(ctx, viewer):
    """viewer が ctx（コミュニティ）の成立メンバーか（founder 含む）。判定はセッション基準。"""
    if not viewer or not ctx:
        return False
    return is_member(ctx, viewer, db_path=DB) or has_founder_rights(ctx, viewer, db_path=DB)


def _intent_visible(intent, is_member_viewer):
    """指示書39（§3-1）: 閲覧者ロール別の可視性。
      合意前の cancelled … 痕跡を残さない（メンバーにも第三者にも出さない。台帳だけが保持）
      proposed（合意前）  … メンバーのみ
      公開分（agreed/completed/合意後cancelled）… 誰でも
    ※台帳イベントには触れない（読み出し面の出し分けのみ）。"""
    st = (intent or {}).get("status")
    if st == "cancelled" and intent.get("agreed") is not True:
        return False                        # 合意前キャンセルは痕跡を残さない
    if is_member_viewer:
        return True                         # メンバーは proposed 含めて見える
    return _intent_public(intent)           # 第三者は公開分のみ


@app.get("/api/community/<community_id>")
def api_get_community(community_id):
    """コミュニティ詳細。公開面は API そのもの（指示書38 §1-3）なので、閲覧者の
    ロールごとに「返す項目を明示的に列挙」する allowlist にする（§2-5）。

    公開/非公開（指示書41 §3・§8-2 で更新）:
      - members（承認後＝成立した関係）・宣言・実績 … 公開
      - pending（参加申請） … 公開（加入は公開・名前付きの加入トークとして扱う・§8-2 差し戻し）
      - messages（チャット） … メンバーのみ（§2-3・§8-2 で維持）
      - intents（旧 intent.*） … 旧版の可視性ルールを維持（合意前提起はメンバーのみ・§8-2）。
        新しいトーク（proposal/project 等）は /api/community/<id>/talks で公開・名前付き（§3）。
    判定はセッションの subject_id（指示書36。クエリ引数の自己申告は使わない）。
    """
    c = get_community(community_id, db_path=DB)
    if c is None:
        return jsonify({"error": "コミュニティが見つかりません"}), 404

    viewer  = current_subject_id()                     # 未ログインは None＝第三者
    members = get_members(community_id, db_path=DB)     # status='active' のみ＝成立した関係
    member_ids = {m.get("member_id") for m in members}
    is_mem = viewer is not None and viewer in member_ids

    from intent_ledger import list_intent_details, latest_policy_declaration
    declaration = latest_policy_declaration(community_id, db_path=DB)   # agreed/completed の policy のみ＝公開安全
    intents = list_intent_details(community_id, db_path=DB)
    # 指示書39（§3-1）: 合意前の提起はメンバーのみ、合意前キャンセルは痕跡を残さない。
    intents = [it for it in intents if _intent_visible(it, is_mem)]

    # pending（参加申請）はメンバー限定（指示書43 T-8・44 §4: 加入は「人に付く棄却」であり
    # 第三者に見せない。41 §8-2 の公開を 43 が優先して非公開へ再是正。締め付け方向で安全側）。
    pending_rows = get_pending_requests(community_id, db_path=DB) if is_mem else []

    # チャット（messages）はメンバー間のやりとりで、宣言でも実績でもない → メンバーのみ（§2-3・§8-2 維持）。
    # 第三者・申請者・無関係ログインには返さない。
    messages_rows = get_community_messages(community_id, db_path=DB) if is_mem else []

    names = _resolve_names(list(member_ids)
                           + [p.get("member_id") for p in pending_rows]
                           + [m.get("from_id") for m in messages_rows]
                           + [c.get("founder")], fallback=UNNAMED_LABEL)

    # ── allowlist：返す項目を明示的に列挙（除外方式にしない・§2-5）──
    out = {
        "id":           c.get("id"),
        "name":         c.get("name"),
        "description":  c.get("description"),
        "created_at":   c.get("created_at"),
        # 成立した関係（承認後メンバー）は公開（§2-4）。表示名を主に、id を併記（指示書30）。
        "founder":      c.get("founder"),
        "founder_name": names.get(c.get("founder"), c.get("founder")),
        "members": [{"member_id":   m.get("member_id"),
                     "display_name": names.get(m.get("member_id"), m.get("member_id")),
                     "status":       m.get("status"),
                     "joined_at":    m.get("joined_at")} for m in members],
        "member_count": len(members),
        # 宣言・実績（完成条件そのもの）は公開。
        "declaration":  declaration,
        "intents":      intents,
        # 申請者自身は自分の申請状態を知れるよう viewer_role で示す（pending 本体はメンバーのみ）。
        "applied": (viewer is not None and any(p.get("member_id") == viewer
                    for p in get_pending_requests(community_id, db_path=DB))),
        "viewer_role": ("member" if is_mem
                        else "authenticated" if viewer is not None else "guest"),
    }
    # 本人面（指示書45 A-2）: 申請者本人には自分の申請の結果と要約だけを返す。審議の内容は返さない。
    if viewer is not None and not is_mem:
        import talks
        mine = talks.admission_outcome_for(community_id, viewer, db_path=DB)
        if mine:
            out["my_application"] = mine
            _mark_noindex()
    # pending（参加申請）はメンバーのみ（§43 T-8・44 §4）。キーごと出し分ける。
    if is_mem:
        _mark_noindex()                  # pending・messages を含む応答は索引させない（45 A-3）
        out["pending"] = [{"member_id":   p.get("member_id"),
                           "display_name": names.get(p.get("member_id"), p.get("member_id")),
                           "joined_at":    p.get("joined_at")} for p in pending_rows]
    # messages はメンバーのみ（§2-3・§8-2 維持）。キーごと出し分ける。
    if is_mem:
        out["messages"] = [{**m, "from_name": names.get(m.get("from_id"), m.get("from_id"))}
                           for m in messages_rows]
    return jsonify(out)


@app.post("/api/community/<community_id>/join")
@login_required
def api_join_community(community_id):
    """参加申請（承認で member.joined を台帳へ）。申請する本人セッション限定にゲート（指示書23 §4）。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        return jsonify({"error": "JSON が読めません"}), 400
    member_id = require_self((body.get("member_id") or "").strip() or None) or ""
    if not member_id:
        return jsonify({"error": "member_id が必要です"}), 400
    result = request_join(community_id, member_id, db_path=DB)
    if result.pop("duplicate", False):
        # 審議中の申請がある間は新規の申請を受け付けない（二重申請の防止・45A 追補2）
        return jsonify({"error": "pending",
                        "detail": "このコミュニティへの参加申請は審議中です。結果が出るまでお待ちください。"}), 409
    return jsonify(result), 200


@app.post("/api/community/<community_id>/approve")
@login_required
def api_approve_member(community_id):
    """承認（member.joined を台帳へ）。承認者(approver)本人セッション限定にゲート（指示書23 §4）。
    member_id は承認される相手なのでゲート対象外（approver が自分であることのみ確認）。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        return jsonify({"error": "JSON が読めません"}), 400
    member_id   = (body.get("member_id") or "").strip()
    approver_id = require_self((body.get("approver_id") or "").strip() or None) or ""
    if not member_id or not approver_id:
        return jsonify({"error": "member_id と approver_id が必要です"}), 400
    if not has_founder_rights(community_id, approver_id, db_path=DB):
        return jsonify({"error": "承認権限がありません"}), 403
    result = approve_member(community_id, member_id, db_path=DB)
    return jsonify(result), 200


# 指示書41 §4-4/§8-1: 旧 intent.* の新規書き込みは停止（凍結）。読み取り系は残す。
# 提議・合意・取消・完了・参加は、新しいトーク（/api/community/<id>/talks・投票）へ移行した。
_FROZEN_OLD_INTENT = ({
    "error": "gone",
    "detail": "この経路は凍結されました（指示書41）。提議・合意・参加・達成は "
              "/api/community/<id>/talks とその投票（/api/talks/<id>/vote）で行ってください。",
}, 410)


@app.post("/api/community/<community_id>/intent/propose")
def api_intent_propose(community_id):
    """（凍結）旧: intent.proposed を書く提議。→ 提議トーク（kind=proposal）へ（§4-4/§8-1）。"""
    return jsonify(_FROZEN_OLD_INTENT[0]), _FROZEN_OLD_INTENT[1]


def _community_declaration_from_payload(payload):
    """コミュニティ版①の出力JSON → propose 用 declaration dict（指示書28 §4）。

    2種類を判別:
      - 全体用（subject_kind="community"）→ kind="community_overall"（意志・現状＋必要像）
      - 目的別（kind="intent_necessity"）  → kind="intent_necessity"（意志・現状なし）
    第4/5条のサーバー側軽検査（§4-6）: 明らかな PII は redact_text で落とす（完全検出は目指さない）。
    """
    from pii_redaction import redact_text

    def R(x):
        return redact_text(x) if isinstance(x, str) else ""

    def _nec_block(body):
        nec = body.get("necessity") or {}
        sm = body.get("supporting_material") or {}
        seeking = sm.get("求めている") or ""
        if seeking == "未取得":
            seeking = ""
        meta = body.get("_meta") or {}
        return {
            "necessity_text": R(nec.get("necessity_text")),
            "evidence_span": R(nec.get("evidence_span")),
            "seeking": R(seeking),
            "gate_s": nec.get("gate_s"), "gate_u": nec.get("gate_u"),
            "p_sharpness": nec.get("p_sharpness"), "alpha": nec.get("alpha"), "beta": nec.get("beta"),
            "generator": str(nec.get("generator") or ""),
            "generator_tag": (str(meta.get("source") or "") + "/" if meta.get("source") else "")
                             + str(nec.get("generator") or ""),
        }

    if not isinstance(payload, dict):
        return None
    if payload.get("kind") == "intent_necessity":
        return {"kind": "intent_necessity",
                "purpose_text": R(payload.get("purpose_text")),
                "necessity": _nec_block(payload)}
    if payload.get("subject_kind") == "community":
        seeker = payload.get("seeker") or {}
        state = seeker.get("現状") or {}
        decl = {"kind": "community_overall", "will_text": R(seeker.get("意志"))}
        for eng, jp in _V4_STATE_MAP.items():
            decl[eng] = R(state.get(jp, ""))
        decl["necessity"] = _nec_block(payload)
        return decl
    return None


@app.post("/api/community/<community_id>/declare")
def api_community_declare(community_id):
    """（凍結）旧: ①JSON を提議（intent.proposed）。→ 提議トークへ（§4-4/§8-1）。"""
    return jsonify(_FROZEN_OLD_INTENT[0]), _FROZEN_OLD_INTENT[1]


@app.get("/api/community/<community_id>/completed-episodes")
@login_required
def api_community_completed_episodes(community_id):
    """コミュニティ版①（全体用）に貼る「完了した取り組み」を決定的規則で返す（§4-4）。
    0件→なし / 1〜3件→全件 / 4件以上→直近3件。提起者（メンバー）向け。"""
    from intent_ledger import completed_episodes_for_prompt
    from member_ledger import active_members_from_events
    me = current_subject_id()
    if me is not None and me not in active_members_from_events(community_id, db_path=DB) and not _debug_enabled():
        return jsonify({"error": "コミュニティのメンバーのみ"}), 403
    return jsonify(completed_episodes_for_prompt(community_id, db_path=DB))


@app.post("/api/intent/<intent_id>/agree")
def api_intent_agree(intent_id):
    """（凍結）旧: intent.agreed。→ 目的の合意は提議トークの投票（purpose.agreed）へ（§4-4）。"""
    return jsonify(_FROZEN_OLD_INTENT[0]), _FROZEN_OLD_INTENT[1]


@app.post("/api/intent/<intent_id>/complete")
def api_intent_complete(intent_id):
    """（凍結）旧: intent.completed。→ 達成は project_complete トークの投票へ（§4-4/§8-1）。"""
    return jsonify(_FROZEN_OLD_INTENT[0]), _FROZEN_OLD_INTENT[1]


@app.post("/api/intent/<intent_id>/cancel")
def api_intent_cancel(intent_id):
    """（凍結）旧: intent.cancelled。取り消しは存在しない（§3-3・§4-4）。"""
    return jsonify(_FROZEN_OLD_INTENT[0]), _FROZEN_OLD_INTENT[1]


@app.post("/api/intent/<intent_id>/participant/join")
def api_intent_participant_join(intent_id):
    """（凍結）旧: intent.participant.joined。→ 参加は project_join トークの投票へ（§4-4）。"""
    return jsonify(_FROZEN_OLD_INTENT[0]), _FROZEN_OLD_INTENT[1]


@app.get("/api/intent/<intent_id>")
def api_intent_get(intent_id):
    from intent_ledger import get_intent
    r = get_intent(intent_id, db_path=DB)
    if not r:
        return jsonify({"error": "not_found"}), 404
    # 指示書39（§3-1）: 合意前の提起はメンバー以外に、合意前キャンセルは誰にも存在を見せない
    # （not_found を返す＝痕跡を残さない）。判定はセッション基準。
    if not _intent_visible(r, _is_ctx_member(r.get("ctx"), current_subject_id())):
        return jsonify({"error": "not_found"}), 404
    return jsonify(r), 200


@app.get("/api/community/<community_id>/intents")
def api_community_intents(community_id):
    from intent_ledger import list_intents
    intents = list_intents(community_id, db_path=DB)
    is_mem = _is_ctx_member(community_id, current_subject_id())
    # 指示書39（§3-1）: 合意前の提起はメンバーのみ、合意前キャンセルは痕跡を残さない。
    intents = [it for it in intents if _intent_visible(it, is_mem)]
    return jsonify({"ctx": community_id, "intents": intents}), 200


# ══ トーク（指示書41 §3）══════════════════════════════════════════════════
def _is_participant(intent_id, sid):
    if not sid or not intent_id:
        return False
    import governance as gov
    return sid in gov.participants_at(intent_id, 10**18, db_path=DB)


def _is_join_offerer_only(talk, sid):
    """参加トークで sid が「申し出た当人」であり既存参加者ではないか。当人は分母外なので
    賛成・反対の票を持たない（指示書48 108-r）。発言（申し出の説明）はできる。"""
    import talks
    if talk["kind"] != talks.PROJECT_JOIN:
        return False
    tgt = talk.get("target") or {}
    return sid == tgt.get("participant") and not _is_participant(tgt.get("intent_id"), sid)


def _member_of_any_community(sid):
    """sid がいずれかのコミュニティのメンバー（または代表）か（指示書48 §1-2 の所属判定）。"""
    if not sid:
        return False
    from community import get_all_communities, is_member, is_founder
    return any(is_member(c["id"], sid, db_path=DB) or has_founder_rights(c["id"], sid, db_path=DB)
               for c in get_all_communities(db_path=DB))


def _project_join_offer(talk, sid):
    """実行中プロジェクトの「参加を申し出る」導線の出し分け（指示書48 §1-2）。

    返り値 None は「導線を出さない」。dict は {individual, community, affiliation}:
      - 立ち上げ者・承認済み参加者（＝当事者）: None（108-k：申し出は出さない）
      - 所属コミュニティの一般メンバー（未参加）: 個人のみ（108-p／108-m）
      - 他コミュニティメンバー・所属のある外部個人（未参加）: 個人＋コミュニティの両方
      - どのコミュニティにも所属がない（未参加）: 個人のみ＋「所属していない」旨（108-n）
      - 未ログイン: None（112：導線なし。行為は 401）
    """
    import talks
    if talk["kind"] != talks.PROJECT:
        return None
    if not sid or talks.is_closed(talk, db_path=DB):
        return None
    intent_id = (talk.get("target") or {}).get("intent_id")
    if _is_participant(intent_id, sid):
        return None                                    # 108-k: 当事者には申し出を出さない
    if _is_ctx_member(talk["ctx"], sid):
        # 108-p / 108-m: 所属コミュニティの一般メンバーは個人としてのみ
        return {"individual": True, "community": False, "affiliation": "owning_member"}
    if _member_of_any_community(sid):
        return {"individual": True, "community": True, "affiliation": "other_community"}
    # 108-n: 所属コミュニティが無い → 個人としてのみ＋「所属していない」旨
    return {"individual": True, "community": False, "affiliation": "none"}


def _talk_public_view(talk):
    """公開ビュー（allowlist）。表示名を解決して返し、生 subject id を表示の主にしない
    （指示書43 T-6/M-1・44 §2-4）。集計・順位は作らない（§3-2）が、当事者判断のため
    賛成・反対したアカウントは公開トークなので氏名で開示する（沈黙者は出さない）。"""
    import talks
    v = talks.get_votes(talk["talk_id"], db_path=DB)
    posts = talks.get_posts(talk["talk_id"], db_path=DB)
    ids = (list(v["approvals"]) + list(v["dissents"])
           + [p["author"] for p in posts] + [talk["created_by"]])
    names = _resolve_names(ids, fallback=UNNAMED_LABEL)

    def who(sid):
        return {"subject_id": sid, "display_name": names.get(sid, sid)}
    # プロジェクト（実行トーク）は現参加者を表示名つきで返す（P-1 の参加UI用）。
    participants = []
    if talk["kind"] == talks.PROJECT and (talk.get("target") or {}).get("intent_id"):
        import governance as gov
        pids = sorted(gov.participants_at(talk["target"]["intent_id"], 10**18, db_path=DB))
        pnames = _resolve_names(pids, fallback=UNNAMED_LABEL)
        participants = [{"subject_id": p, "display_name": pnames.get(p, p)} for p in pids]
    # 参加・達成の決定トークは「基準点の時点の分母（参加者頭数）」を表示名つきで返す（指示書47 §4）。
    # 分母は基準点の時点の既存参加者のみ。申し出た当人は含めない（指示書48 108-r）。
    denominator = None
    if talk["kind"] in (talks.PROJECT_JOIN, talks.PROJECT_COMPLETE):
        import governance as gov
        tgt = talk.get("target") or {}
        dset = gov.participants_at(tgt.get("intent_id"), talk["basis_seq"], db_path=DB)
        dnames = _resolve_names(sorted(dset), fallback=UNNAMED_LABEL)
        denominator = [{"subject_id": p, "display_name": dnames.get(p, p)} for p in sorted(dset)]
    # 実行中プロジェクトの参加申し出の出し分け・当事者の達成提案可否（指示書48 §1-2 / 111）。
    sid = current_subject_id()
    join_offer = _project_join_offer(talk, sid)
    closed = talks.is_closed(talk, db_path=DB)
    can_propose_complete = bool(
        talk["kind"] == talks.PROJECT and not closed
        and _is_participant((talk.get("target") or {}).get("intent_id"), sid))
    # 発言欄・投票の出し分け（指示書48 115）。権限の最終判定は API（403）。
    can_post = bool(sid and not closed and _can_participate_talk(talk, sid))
    # 離脱の導線（当事者・実行中のみ）。最後の 1 人は出すが押せない（理由を表示・51 (a)）
    leave_state = None
    if talk["kind"] == talks.PROJECT and not closed and sid:
        _iid = (talk.get("target") or {}).get("intent_id")
        if _is_participant(_iid, sid):
            import governance as _gov
            leave_state = ("last" if _gov.participants_at(_iid, 10**18, db_path=DB) == {sid}
                           else "can")
    can_vote = bool(can_post and talk["kind"] in talks.DECISION_KINDS
                    and not _is_join_offerer_only(talk, sid))
    # 加入の見送りの確定（メンバーのみ・反対が表明されているときだけ・45 A-1）
    can_decline = bool(can_post and talk["kind"] == talks.ADMISSION
                       and talks.can_decline_admission(talk, db_path=DB))
    return {**talk,
            "display_status": talks.display_status(talk, db_path=DB),
            "closed": talks.is_closed(talk, db_path=DB),
            "origin": talks.origin_of(talk, db_path=DB),            # プロジェクトの出自（親の提議）
            "child_project": talks.child_project_of(talk, db_path=DB),  # 合意済み提議の子
            "participants": participants,
            "join_offer": join_offer,            # 参加申し出の出し分け（None＝出さない・§48 §1-2）
            "can_propose_complete": can_propose_complete,   # 当事者の達成提案可否（§48 111）
            "can_post": can_post,                # 発言欄を出すか（§48 115）
            "can_vote": can_vote,
            "can_decline": can_decline,
            "leave_state": leave_state,          # 離脱の導線（None／"can"／"last"・指示書51）          # 加入の見送りを確定できるか（45 A-1）                # 賛成/反対を出すか（分母外の申し出者には出さない・108-r）
            "denominator": denominator,          # 参加・達成の分母（基準点の参加者頭数・§47 §4）
            "created_by_name": names.get(talk["created_by"], talk["created_by"]),
            "posts": [{"post_id": p["post_id"], "author": p["author"],
                       "author_name": names.get(p["author"], p["author"]),
                       "body": p["body"], "created_at": p["created_at"]} for p in posts],
            "approvals": [who(s) for s in sorted(v["approvals"])],
            "dissents": [who(s) for s in sorted(v["dissents"])]}


@app.post("/api/community/<community_id>/talks")
@login_required
def api_create_talk(community_id):
    """トークを立ち上げる（§3）。基準点と規則の版は作成時点で固定される（§5-5）。"""
    import talks
    body = request.get_json(force=True, silent=True) or {}
    sid = current_subject_id()
    kind = (body.get("kind") or "").strip()
    title = (body.get("title") or "").strip()
    target = body.get("target") or {}
    if kind not in talks.KINDS:
        return jsonify({"error": "未知の kind"}), 400
    if not title:
        return jsonify({"error": "title が必要です"}), 400
    # 認可: コミュニティ系（chat/proposal/admission/project）はメンバー。
    if kind in (talks.CHAT, talks.PROPOSAL, talks.ADMISSION, talks.PROJECT):
        if not _is_ctx_member(community_id, sid):
            return jsonify({"error": "コミュニティのメンバーのみ"}), 403
    elif kind == talks.PROJECT_JOIN:
        # 参加は本人（自分の参加）か既存参加者が起票できる。
        if not (sid == target.get("participant") or _is_participant(target.get("intent_id"), sid)):
            return jsonify({"error": "本人または参加者のみ"}), 403
    elif kind == talks.PROJECT_COMPLETE:
        if not _is_participant(target.get("intent_id"), sid):
            return jsonify({"error": "プロジェクトの参加者のみ"}), 403
    talk = talks.create_talk(community_id, kind, title, sid, target=target, db_path=DB)
    return jsonify(talk), 201


@app.post("/api/community/<community_id>/projects/launch")
@login_required
def api_launch_project(community_id):
    """合意された目的からプロジェクトを立ち上げる（§2-4）。intent.launched を台帳へ。"""
    import talks
    body = request.get_json(force=True, silent=True) or {}
    sid = current_subject_id()
    if not _is_ctx_member(community_id, sid):
        return jsonify({"error": "コミュニティのメンバーのみ"}), 403
    purpose_ref = (body.get("purpose_ref") or "").strip()
    title = (body.get("title") or "").strip()
    if not purpose_ref or not title:
        return jsonify({"error": "purpose_ref と title が必要です"}), 400
    return jsonify(talks.launch_project(community_id, sid, title, purpose_ref, db_path=DB)), 201


@app.post("/api/projects/<intent_id>/join-as-community")
@login_required
def api_join_as_community(intent_id):
    """コミュニティとしてプロジェクトに参加する（§6）。起票者はそのコミュニティのメンバー。"""
    import talks
    body = request.get_json(force=True, silent=True) or {}
    sid = current_subject_id()
    community_id = (body.get("community_id") or "").strip()
    consent_ref = (body.get("consent_ref") or "").strip()
    if not community_id or not consent_ref:
        return jsonify({"error": "community_id と consent_ref が必要です"}), 400
    if not _is_ctx_member(community_id, sid):
        return jsonify({"error": "参加するコミュニティのメンバーのみ起票できます"}), 403
    try:
        r = talks.open_community_join(intent_id, community_id, consent_ref, opener=sid, db_path=DB)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(r), 201


@app.get("/api/projects/<intent_id>/join-options")
@login_required
def api_project_join_options(intent_id):
    """コミュニティとして参加する際の選択肢（指示書47 §4）。ログイン中の主体が
    メンバーであるコミュニティを列挙し、各コミュニティが当該 intent への参加を合意済みなら
    その purpose.agreed の event_hash を consent_ref として返す（無ければ null＝先に合意が必要）。"""
    from community import get_all_communities, is_member, is_founder
    import ledger_events as le
    sid = current_subject_id()
    out = []
    for c in get_all_communities(db_path=DB):
        cid = c["id"]
        if not (is_member(cid, sid, db_path=DB) or has_founder_rights(cid, sid, db_path=DB)):
            continue
        consent = None
        for e in le.get_events(type_="purpose.agreed", db_path=DB):
            p = e["payload"]
            if p.get("ctx") == cid and p.get("target_intent_id") == intent_id:
                consent = e["event_hash"]
        out.append({"community_id": cid, "name": c["name"], "consent_ref": consent})
    return jsonify({"intent_id": intent_id, "communities": out})


@app.get("/api/talks/<talk_id>")
def api_get_talk(talk_id):
    """トーク詳細。提議・プロジェクトのトークは公開。チャットと加入の審議はメンバーのみ
    （指示書43 T-8・44 キャプション確定）。"""
    import talks
    talk = talks.get_talk(talk_id, db_path=DB)
    if talk is None:
        return jsonify({"error": "not_found"}), 404
    if talk["kind"] in (talks.CHAT, talks.ADMISSION):
        _mark_noindex()                                  # メンバー限定面は索引させない（45 A-3）
        if not _is_ctx_member(talk["ctx"], current_subject_id()):
            return jsonify({"error": "not_found"}), 404  # 第三者には存在ごと見せない（人に付く棄却）
    return jsonify(_talk_public_view(talk)), 200


@app.get("/api/community/<community_id>/talks")
def api_list_talks(community_id):
    """トーク一覧。提議・プロジェクトは公開・名前付き。チャットと加入の審議はメンバーのみ
    （指示書43 T-8・44）。各行に表示用の状態語彙と起票者の表示名を添える。"""
    import talks
    is_mem = _is_ctx_member(community_id, current_subject_id())
    if is_mem:
        _mark_noindex()              # 加入の審議・チャットを含む一覧は索引させない（45 A-3）
    ctx_names = _resolve_names([t["created_by"] for t in talks.list_talks(community_id, db_path=DB)],
                               fallback=UNNAMED_LABEL)
    rows = []
    for t in talks.list_talks(community_id, db_path=DB):
        if t["kind"] in (talks.CHAT, talks.ADMISSION) and not is_mem:
            continue                                     # 加入の審議・チャットは第三者に出さない
        row = {**t, "display_status": talks.display_status(t, db_path=DB),
               "closed": talks.is_closed(t, db_path=DB),
               "created_by_name": ctx_names.get(t["created_by"], t["created_by"])}
        # ルート一覧の3区分と、出自・子の導出（指示書43 §1-3・§2-2 / 42 §2）
        if t["kind"] == talks.PROJECT:
            row["section"] = "project"
            row["origin"] = talks.origin_of(t, db_path=DB)          # 出自: 提議「…」（常時1行表示）
        elif t["kind"] == talks.PROPOSAL:
            if t["status"] == "agreed":
                row["section"] = "proposal_agreed"                  # 下部の折りたたみに残す（削除しない）
                row["child_project"] = talks.child_project_of(t, db_path=DB)
            else:
                row["section"] = "proposal_live"                    # 審議中・休眠
        elif t["kind"] == talks.ADMISSION:
            row["section"] = "admission"
        elif t["kind"] == talks.CHAT:
            row["section"] = "chat"
        else:
            row["section"] = "other"                                # project_join / project_complete
        rows.append(row)
    return jsonify({"ctx": community_id, "talks": rows}), 200


@app.post("/api/talks/<talk_id>/posts")
@login_required
def api_talk_post(talk_id):
    """トークへの投稿（経緯）。チャットはメンバー、公開トークは当事者が書ける。"""
    import talks
    talk = talks.get_talk(talk_id, db_path=DB)
    if talk is None:
        return jsonify({"error": "not_found"}), 404
    sid = current_subject_id()
    body = request.get_json(force=True, silent=True) or {}
    text = (body.get("body") or "").strip()
    if not text:
        return jsonify({"error": "body が必要です"}), 400
    import redaction
    if text == redaction.REDACTED_BODY:
        # 伏せ字の定数は削除の記録にだけ使う（投稿に使えると削除済みと区別できない・すり合わせ §3-6）
        return jsonify({"error": f"「{redaction.REDACTED_BODY}」だけの発言は投稿できません"}), 400
    if not _can_participate_talk(talk, sid):
        return jsonify({"error": "このトークに投稿する権限がありません"}), 403
    # closure 済みトークへの追記は拒否（指示書43 §1-4・44 §2）。休眠・審議中は拒否しない。
    if talks.is_closed(talk, db_path=DB):
        return jsonify({"error": "closed",
                        "detail": "このトークは合意/完了により締め切られています。追記できません。"}), 409
    return jsonify(talks.add_post(talk_id, sid, text, db_path=DB)), 201


@app.post("/api/talks/<talk_id>/vote")
@login_required
def api_talk_vote(talk_id):
    """賛成・反対を明示する（沈黙は棄権・§5-1）。投票のたびに合意判定→成立なら台帳へ。"""
    import talks
    talk = talks.get_talk(talk_id, db_path=DB)
    if talk is None:
        return jsonify({"error": "not_found"}), 404
    if talk["kind"] not in talks.DECISION_KINDS:
        return jsonify({"error": "このトークは投票を受け付けません"}), 400
    sid = current_subject_id()
    if not _can_participate_talk(talk, sid):
        return jsonify({"error": "このトークで投票する権限がありません"}), 403
    if _is_join_offerer_only(talk, sid):
        return jsonify({"error": "申し出た本人は分母に含まれないため、票を投じられません"}), 403
    # closure 済みトークへの投票は拒否（closure の意味を保つ・指示書44 §2）。
    if talks.is_closed(talk, db_path=DB):
        return jsonify({"error": "closed",
                        "detail": "このトークは締め切られています。投票できません。"}), 409
    stance = (request.get_json(force=True, silent=True) or {}).get("stance")
    if stance not in ("approve", "dissent"):
        return jsonify({"error": "stance は approve か dissent"}), 400
    talks.set_vote(talk_id, sid, stance, db_path=DB)
    commit = talks.try_commit(talk_id, db_path=DB)
    return jsonify({"vote": {"voter": sid, "stance": stance}, "commit": commit,
                    "status": talks.get_talk(talk_id, db_path=DB)["status"]}), 200


@app.post("/api/talks/<talk_id>/decline")
@login_required
def api_talk_decline(talk_id):
    """加入の見送りを確定する（指示書45 A-1）。メンバーのみ。通常DBにのみ記録し台帳に書かない。
    反対が表明されていない審議中のトーク・決定済みのトークは確定できない（409）。"""
    import talks
    talk = talks.get_talk(talk_id, db_path=DB)
    if talk is None or talk["kind"] != talks.ADMISSION:
        return jsonify({"error": "not_found"}), 404
    _mark_noindex()
    sid = current_subject_id()
    if not _is_ctx_member(talk["ctx"], sid):
        return jsonify({"error": "not_found"}), 404          # 第三者には存在ごと見せない
    if talks.is_closed(talk, db_path=DB):
        return jsonify({"error": "closed", "detail": "この加入トークは決定済みです。"}), 409
    body = request.get_json(force=True, silent=True) or {}
    r = talks.decline_admission(talk_id, sid, summary=body.get("summary") or "", db_path=DB)
    if r is None:
        return jsonify({"error": "not_decidable",
                        "detail": "反対の表明が無いため、見送りを確定できません。"}), 409
    return jsonify(_talk_public_view(r)), 200


@app.get("/api/my/applications")
@login_required
def api_my_applications():
    """本人面（指示書45 A-2）: 自分のコミュニティ参加申請の状態（審議中／承認／見送り）と
    要約だけを返す。審議の内容（発言・票・誰が反対したか）は本人にも返さない。"""
    import talks
    from community import get_my_communities
    sid = current_subject_id()
    out = []
    for c in get_my_communities(sid, db_path=DB):
        o = talks.admission_outcome_for(c["id"], sid, db_path=DB)
        if o and not is_founder(c["id"], sid, db_path=DB):
            out.append({"community_id": c["id"], "community_name": c["name"], **o})
    return jsonify({"applications": out})


def _can_participate_talk(talk, sid):
    """トークの起票・投稿・投票ができる当事者か。"""
    import talks
    if not sid:
        return False
    kind = talk["kind"]
    # 提議・加入の審議・チャットの書き込みはメンバー（指示書48 §1-4 案A: 閲覧と書き込みを分ける）
    if kind in (talks.CHAT, talks.PROPOSAL, talks.ADMISSION):
        return _is_ctx_member(talk["ctx"], sid)
    # プロジェクト（実行トーク）の発言・達成提案は当事者（参加者）のみ（指示書48 §1-1 / 108-o）
    if kind == talks.PROJECT:
        return _is_participant(talk["target"].get("intent_id"), sid)
    if kind == talks.PROJECT_JOIN:
        return sid == talk["target"].get("participant") or _is_participant(talk["target"].get("intent_id"), sid)
    if kind == talks.PROJECT_COMPLETE:
        return _is_participant(talk["target"].get("intent_id"), sid)
    return False


@app.post("/api/community/<community_id>/leave")
@login_required
def api_leave_community(community_id):
    """自主離脱（member.left を台帳へ）。自分自身のみ（追い出しは不可・§2-1）。
    台帳に書くため本人セッション限定にゲート（指示書25 §3）。member_id はセッションと一致必須。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        return jsonify({"error": "JSON が読めません"}), 400
    member_id = require_self((body.get("member_id") or "").strip() or None) or ""
    if not member_id:
        return jsonify({"error": "member_id が必要です"}), 400
    from community import leave_community
    r = leave_community(community_id, member_id, db_path=DB)
    reasons = {
        "not_member": "このコミュニティのメンバーではありません（既に離脱済みの場合を含む）。",
        "last_member": "最後のメンバーは離脱できません（誰も何も合意できなくなるため）。",
        "founder_bootstrap": "コミュニティで最初のプロジェクトが完了するまでは、創設者は離脱できません。",
    }
    if r["status"] in reasons:
        return jsonify({"error": r["status"], "detail": reasons[r["status"]]}), 409
    return jsonify(r), 200


@app.post("/api/projects/<intent_id>/leave")
@login_required
def api_project_leave(intent_id):
    """プロジェクトからの離脱（指示書51）。本人のみ（除名は作らない）。個人の離脱だけを扱う
    （コミュニティとしての参加の離脱は未決・51 (b)）。発言は残り、当事者の集合から外れるだけ。
    実績・持ち分・将来の発行の権利は本人に帰属したまま（41 §7-1）。

      401 未ログイン／403 当事者でない／409 既に離脱済み・完了済み・最後の 1 人／404 不明なプロジェクト
    """
    import governance as gov
    import talks
    sid = current_subject_id()
    ctx = gov.intent_ctx(intent_id, db_path=DB)
    if ctx is None:
        return jsonify({"error": "not_found"}), 404
    if gov.has_left_project(intent_id, sid, db_path=DB):
        return jsonify({"error": "already_left", "detail": "このプロジェクトからは既に離脱しています。"}), 409
    if not _is_participant(intent_id, sid):
        return jsonify({"error": "このプロジェクトの当事者ではありません"}), 403
    proj = next((t for t in talks.list_talks(ctx, db_path=DB)
                 if t["kind"] == talks.PROJECT and (t["target"] or {}).get("intent_id") == intent_id), None)
    if proj is not None and talks.is_closed(proj, db_path=DB):
        return jsonify({"error": "completed",
                        "detail": "完了したプロジェクトからは離脱できません（離脱は実行中のみ）。"}), 409
    if gov.participants_at(intent_id, 10**18, db_path=DB) == {sid}:
        return jsonify({"error": "last_participant",
                        "detail": "最後の当事者は離脱できません（誰も何も合意できなくなるため）。"}), 409
    ref = gov.participation_ref(intent_id, sid, db_path=DB)
    ev = gov.publish_participant_left(intent_id, sid, participant_kind="individual",
                                      joined_ref=ref, db_path=DB)
    return jsonify({"intent_id": intent_id, "status": "left", "event_hash": ev["event_hash"],
                    "joined_ref": ref}), 200


@app.post("/api/community/<community_id>/message")
@login_required
def api_community_message(community_id):
    """コミュニティチャット投稿。送信者はセッション本人に束縛＋メンバー限定（指示書26）。
    未ログインは 401・なりすましは 403・非メンバーは 403。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        return jsonify({"error": "JSON が読めません"}), 400
    from_id  = require_self((body.get("from_id") or "").strip() or None) or ""
    msg_body = (body.get("body") or "").strip()
    attachment_url = body.get("attachment_url")
    if not from_id or (not msg_body and not attachment_url):
        return jsonify({"error": "from_id と body か attachment_url が必要です"}), 400
    if not is_member(community_id, from_id, db_path=DB) and not has_founder_rights(community_id, from_id, db_path=DB):
        return jsonify({"error": "メンバーではありません"}), 403
    msg = send_message(from_id, community_id, msg_body, attachment_url=attachment_url, db_path=DB)
    return jsonify(msg), 201


@app.patch("/api/community/<community_id>")
@login_required
def api_community_update(community_id):
    """コミュニティ名・説明の編集。創設者の権限（在籍中のみ・指示書51 (c)）。
    requester_id はセッション本人と一致必須（なりすまし防止。以前はログイン不要で body の自己申告を信じていた）。"""
    body = request.get_json(force=True, silent=True)
    if body is None:
        return jsonify({"error": "JSON が読めません"}), 400
    requester_id = require_self((body.get("requester_id") or "").strip() or None)
    name = (body.get("name") or "").strip()
    if not requester_id or not name:
        return jsonify({"error": "requester_id と name が必要です"}), 400
    result = update_community(community_id, name, body.get("description", ""), requester_id, db_path=DB)
    if result is None:
        return jsonify({"error": "見つからないか権限がありません"}), 403
    return jsonify(result)


def _to_profile(seeker: dict) -> str:
    return "。".join(seeker[k] for k in ("意志", "求めている", "能力") if seeker.get(k))


# 説明の予定を裏で見る（指示書81）。推論先（POX_EXPLAIN_BACKEND）が設定されているときだけ。間隔の中で、作るときに作る
if _xsv.policy_problem() is None:            # ポリシーと合う版のときだけ、裏の見回りを動かす（指示書103 追補1 §2）
    _xsv.start_scheduler(_explain_ctx(), db_path=DB, keepalive=os.environ.get("RENDER_EXTERNAL_URL"))


if __name__ == "__main__":
    # 環境変数で起動設定を変更できる:
    #   POX_HOST=0.0.0.0  ← LAN/トンネル公開時（既定は localhost のみ）
    #   POX_PORT=5000
    #   POX_DEBUG=1        ← 開発時のみ。公開時は必ず 0（debugger は遠隔実行の危険）
    host  = os.environ.get("POX_HOST", "127.0.0.1")
    port  = int(os.environ.get("POX_PORT", "5000"))
    debug = os.environ.get("POX_DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug)
