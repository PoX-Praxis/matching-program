"""指示書106 — 未登録の人の申請を止める・ログインの後の画面を直す（テスト 766〜780）。架空の人だけ。

登録の判定（`src/registration.py`）は台帳の profile.structured。成立の根拠（`_conn_ref_resolver`）は本物のまま使う
（ほかのテストのように、すべての人に根拠があるふりをしない）。費用 0（AI は動かさない）。
"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts")]

import pytest  # noqa: E402

import app as appmod  # noqa: E402
import auth  # noqa: E402
import ledger  # noqa: E402
import ledger_events as le  # noqa: E402
import registration as REG  # noqa: E402
import subject_ledger as SL  # noqa: E402

TPL = lambda name: open(os.path.join(ROOT, "templates", name), encoding="utf-8").read()  # noqa: E731
T = REG.TEXT


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("POX_DEBUG", raising=False)
    appmod.DB = os.path.join(tempfile.mkdtemp(), "t106.db")
    appmod.app.config["TESTING"] = True
    return appmod.DB


def _cli(sid=None):
    c = appmod.app.test_client()
    if sid:
        with c.session_transaction() as s:
            s["subject_id"] = sid
    return c


def _register(sid, **extra):
    """架空の人の登録（profile.structured を台帳に。確定の画面と同じ記録）。"""
    return SL.publish_profile_structured(sid, {"will_text": f"{sid} の架空の意志", **extra}, actor=sid, db_path=appmod.DB)


def _rows():
    with ledger._connect(appmod.DB) as con:
        return con.execute("SELECT from_subject, to_subject, status, offer_message FROM connection_requests "
                           "ORDER BY created_at, id").fetchall()


def _events(type_=None):
    return le.get_events(type_=type_, db_path=appmod.DB)


def _offer(frm, to, **body):
    return _cli(frm).post("/approve", json={"to_id": to, **body})


# ── 766 判定の関数：profile.structured があるか・v4/v5 を分けない・読めなければ「分からない」 ──────────────────────
def test_t766_judgment(db, monkeypatch):
    _register("u_v4")
    _register("u_v5", v5={"schema_version": "v5", "purposes": []})
    assert REG.states(["u_v4", "u_v5", "u_none", "u_v4"], db_path=db) == {
        "u_v4": REG.REGISTERED, "u_v5": REG.REGISTERED, "u_none": REG.UNREGISTERED}
    assert REG.state("u_none", db_path=db) == REG.UNREGISTERED and REG.state(None, db_path=db) == REG.UNKNOWN
    # 成立の根拠と同じ見方（最新の content_hash がある人）
    for s in ("u_v4", "u_v5", "u_none"):
        assert (REG.state(s, db_path=db) == REG.REGISTERED) == (SL.latest_profile_content_hash(s, db_path=db) is not None)
    assert REG.registered_ids([{"subject_id": "a", "content_hash": "h"}, {"subject_id": "b", "content_hash": None}]) == {"a"}

    def boom(*a, **k):
        raise RuntimeError("読めない")
    monkeypatch.setattr(REG, "_payloads", boom)
    assert REG.states(["u_v4", "u_none"], db_path=db) == {"u_v4": REG.UNKNOWN, "u_none": REG.UNKNOWN}   # 未登録と見なさない


# ── 767 §7-1 未登録の人は申請できない（画面でも、/approve を直に呼んでも）。DB に何も残らない ──────────────────────
def test_t767_unregistered_cannot_apply(db):
    _register("u_b")
    n = len(_events())
    r = _offer("u_a", "u_b", message="架空の申し出の文", channel="profile")
    assert r.status_code == 409 and r.get_json() == {"error": "profile_required", "message": T["apply_need"]}
    assert _rows() == [] and len(_events()) == n                                    # 申請・申し出の文・台帳、どれも残らない
    st = _cli("u_a").get("/api/connections/state?with=u_b").get_json()
    # 指示書109 で足した欄（ended・blocking・can_block・other_name）は本人の側の事実だけ。ここでは 106 の 3 つを見る
    assert {k: st[k] for k in ("state", "me_registered", "other_registered")} == {
        "state": "none", "me_registered": False, "other_registered": True}
    assert (st["ended"], st["blocking"], st["can_block"]) == (False, False, False)
    # 画面：未登録（サーバーが false）なら申し出の欄の代わりに文1 と［登録する］
    prof = TPL("profile.html")
    assert "meRegistered === false" in prof and "REG_TEXT.apply_need" in prof and 'href="/register">{{ REG_TEXT.register }}' in prof
    assert 'if (aData.error === "profile_required") { refreshConnectState(); return; }' in prof


# ── 768 §7-2 未登録の人への新しい申請は断る ─────────────────────────────────────────────────────────────
def test_t768_offer_to_unregistered_refused(db):
    _register("u_a")
    r = _offer("u_a", "u_b")
    assert r.status_code == 409 and r.get_json() == {"error": "other_profile_required", "message": T["other_none"]}
    assert _rows() == []


# ── 769 §7-3 受けた人は、未登録の人の申請を承認できない。見送りはできる ──────────────────────────────────────────
def test_t769_cannot_approve_unregistered_but_can_decline(db):
    appmod.app.config["TESTING"] = True
    _seed_pending("u_a", "u_b", message="架空の文")                 # 前から届いている申請（u_a は未登録のまま）
    _register("u_b")
    offers = _cli("u_b").get("/api/my/offers").get_json()
    assert [(o["from"], o["from_registered"]) for o in offers] == [("u_a", False)]   # 一覧には出す・判定はサーバー
    n = len(_events())
    r = _offer("u_b", "u_a")
    assert r.status_code == 409 and r.get_json() == {"error": "other_profile_required", "message": T["inbox_other_none"]}
    assert [x[:3] for x in _rows()] == [("u_a", "u_b", "pending")] and len(_events()) == n   # 承認を記録しない
    d = _cli("u_b").post("/api/connections/decline", json={"to_id": "u_a"})
    assert d.status_code == 200 and d.get_json() == {"declined": True}            # 見送りは断らない
    assert _rows()[0][2] == "declined"
    # 画面：承認と確認のチェックを出さず文3・申し出の文と［見送る］は残す・名前にリンクを付けない
    inbox = TPL("inbox.html")
    body = inbox[inbox.index("function renderUnregisteredDetail"):inbox.index("async function loadIncomingExplanation")]
    assert "REG_TEXT.inbox_other_none" in body and "askDecline(this)" in body and "PoXReason.offerHtml" in body
    assert "ib-approve" not in body and "ex-confirm" not in body and "/profile/" not in body
    assert 'if (o.from_registered === false) { renderUnregisteredDetail(el, o); return; }' in inbox


# ── 770 自分が未登録のまま承認しようとしても断る（記録しない） ───────────────────────────────────────────────
def test_t770_unregistered_approver_refused(db):
    _register("u_a")
    assert _offer("u_a", "u_b2").status_code == 409                                # 相手が未登録なので申請も断る
    _seed_pending("u_a", "u_b")                                                     # 前から届いている申請
    r = _offer("u_b", "u_a")
    assert r.status_code == 409 and r.get_json() == {"error": "profile_required", "message": T["approve_need"]}
    assert [x[:3] for x in _rows()] == [("u_a", "u_b", "pending")]


# ── 771 §7-4 申請した人が登録すると、承認は 1 回で成立する ──────────────────────────────────────────────
def test_t771_register_then_one_approval(db):
    _register("u_b")
    _seed_pending("u_a", "u_b")
    assert _offer("u_b", "u_a").status_code == 409
    _register("u_a")
    assert _cli("u_b").get("/api/my/offers").get_json()[0]["from_registered"] is True   # いつもの承認の画面に戻る
    r = _offer("u_b", "u_a")
    assert r.status_code == 200 and r.get_json()["established"] is True
    assert len(_events("connection.established")) == 1


# ── 772 §7-5 二人とも承認済みの組は、登録で自動では成立しない。もう一度の承認で 1 回だけ成立する ─────────────────────
def test_t772_mutual_pending_no_auto_establish(db):
    _seed_pending("u_a", "u_b")
    _seed_pending("u_b", "u_a")                                                     # 前の仕組みで二人とも承認していた
    _register("u_b")
    v = _vessel("u_b", "u_a")
    assert (v["self_registered"], v["other_registered"]) == (True, False)          # 「相手のプロフィールの登録を待っています」
    _register("u_a")
    assert _events("connection.established") == []                                  # 登録しても成立しない
    v = _vessel("u_b", "u_a")
    assert (v["self_registered"], v["other_registered"]) == (True, True)           # 「まだつながっていません。受信箱で…」
    assert ledger.pending_directions("u_b", "u_a", db_path=db) == (True, True)
    r = _offer("u_b", "u_a")
    assert r.status_code == 200 and r.get_json()["established"] is True
    assert _offer("u_b", "u_a").get_json()["established"] is True and _offer("u_a", "u_b").get_json()["established"] is True
    assert len(_events("connection.established")) == 1                              # 1 回だけ
    my = TPL("mypage.html")
    assert "REG_TEXT.wait_other" in my and "REG_TEXT.approve_again" in my and 'href="/inbox?from=${encodeURIComponent(other)}"' in my


# ── 773 §7-6 登録済みの v4・v5 の人は、今までどおり申請・承認できる（説明つきも。テスト 6・7 の前のテストも通る） ─────────
def test_t773_registered_v4_v5_unchanged(db):
    _register("u_v4")
    _register("u_v5", v5={"schema_version": "v5", "purposes": []})
    r = _offer("u_v4", "u_v5", message="架空の申し出")
    assert r.status_code == 200 and r.get_json()["established"] is False
    assert _cli("u_v5").get("/api/my/offers").get_json()[0]["from_registered"] is True
    r = _offer("u_v5", "u_v4")
    assert r.status_code == 200 and r.get_json()["established"] is True
    # 説明つきの申請・承認（画面2・画面3）は前のテスト（test_t68_screens・test_t74_inbox_detail・test_t101 ほか）が、
    # 登録した人の準備で通る。門は説明の確かめより前で、登録済みの組には何もしない
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    body = src[src.index("def post_approve"):src.index("def _registration_refusal")]
    assert body.index("_registration_refusal(from_id, to_id)") < body.index("_xs.enabled_for") < body.index("result = approve(")


# ── 774 §7-7 判定を読めないときは「未登録」の文を出さず、何も記録しない ──────────────────────────────────────
def test_t774_read_failure(db, monkeypatch):
    _register("u_a")
    _register("u_b")

    def boom(*a, **k):
        raise RuntimeError("読めない")
    monkeypatch.setattr(REG, "_payloads", boom)                                      # 判定の読み取りだけを落とす
    r = _offer("u_a", "u_b", message="架空")
    assert r.status_code == 503 and r.get_json() == {"error": "profile_check_failed", "message": T["check_failed"]}
    assert _rows() == []
    st = _cli("u_a").get("/api/connections/state?with=u_b").get_json()
    assert st["me_registered"] is None and st["other_registered"] is None          # 画面は「未登録」と出さない（今のまま）
    _seed_pending("u_b", "u_a")
    assert _cli("u_a").get("/api/my/offers").get_json()[0]["from_registered"] is None
    for name in ("profile.html", "inbox.html", "mypage.html"):                     # 未登録の画面は false のときだけ
        t = TPL(name)
        assert "=== false" in t and "== false" not in t.replace("=== false", "")
    for unreg in (T["apply_need"], T["applied_wait"], T["inbox_other_none"], T["mypage_none"]):
        assert unreg != T["check_failed"]


# ── 775 §7-8 成立しないとき「承認しました」をどこにも出さない ──────────────────────────────────────────────
def test_t775_no_approved_text(db):
    out = subprocess.run(["git", "ls-files", "templates/", "static/"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    hits = [f for f in out if f.endswith((".html", ".js")) and "承認しました" in open(os.path.join(ROOT, f), encoding="utf-8").read()]
    assert hits == []
    inbox = TPL("inbox.html")
    body = inbox[inbox.index("async function doApprove"):inbox.index("function escHtml")]
    assert "if (!data.established) {" in body and "showApproveNote(card, REG_TEXT.not_yet)" in body
    assert body.index("if (!data.established) {") < body.index("showConnected(")   # 指示書107 §4: 成立したときだけ「つながりました」の画面
    assert T["not_yet"] == "まだつながっていません。時間をおいて、もう一度お試しください。"


# ── 776 §7-9 マイページ：404 のときだけ未登録の画面・500 は「読み込めませんでした…」 ─────────────────────────────
def test_t776_mypage_screens(db, monkeypatch):
    c = _cli("u_new")
    with c.session_transaction() as s:
        s["policy_prompted"] = appmod.TERMS_VERSION                                # 同意の画面はこのセッションで出した後
    html = c.get("/mypage").get_data(as_text=True)
    assert "<h1>マイページ</h1>" in html and T["mypage_none"] in html and T["see_directory"] in html
    assert 'class="mp-reg-btn" href="/register"' in html and 'class="mp-dir-link" href="/connect"' in html
    assert _cli("u_new").get("/api/profile/u_new").status_code == 404
    my = TPL("mypage.html")
    i = my.index("if (!profileRes.ok) {")
    seg = my[i:my.index("const pv = await profileRes.json();", i)]
    assert 'if (profileRes.status === 404) {' in seg and 'getElementById("noProfile").style.display = "block"' in seg
    assert "REG_TEXT.load_failed" in seg and "プロフィールが見つかりません" not in my
    # 404 の画面は赤字にしない（通常の文字の色）
    nop = my[my.index('<main id="noProfile"'):my.index('<main id="main"')]
    assert "error" not in nop and "style=" not in nop.split(">", 1)[1]
    # 500 のとき
    monkeypatch.setattr(appmod, "get_profile_view", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    appmod.app.config["PROPAGATE_EXCEPTIONS"] = False
    try:
        assert _cli("u_new").get("/api/profile/u_new").status_code == 500
    finally:
        appmod.app.config["PROPAGATE_EXCEPTIONS"] = None


# ── 777 §7-10 ログインしていない → ［ログインして伝える］→ ログインと同意 → その画面に戻る ──────────────────────────
def test_t777_login_to_offer_returns(db):
    _register("u_b")
    page = _cli().get("/profile/u_b").get_data(as_text=True)
    assert T["login_to_offer"] in page and 'id="btnLogin"' in page and 'onclick="PoX.loginRedirect()"' in page
    prof = TPL("profile.html")
    seg = prof[prof.index("  if (!sid) {"):prof.index("refreshConnectState();\n}")]
    assert '"btnOffer").style.display = "none"' in seg and '"btnLogin").style.display = ""' in seg
    assert "offerBox" not in seg and "purposeRow" not in seg and 'id="loginNote"' not in prof   # 書く欄も目的の欄も出さない
    assert 'const next = encodeURIComponent(location.pathname + location.search);' in TPL("_nav.html")
    c = appmod.app.test_client()
    assert c.get("/login?next=/profile/u_b").status_code == 200
    r = c.get(f"/auth/verify?token={auth.issue_token('fictional106@example.com', db_path=db)}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["Location"] == "/policy-update?next=%2Fprofile%2Fu_b"
    html = c.get(r.headers["Location"]).get_data(as_text=True)
    assert 'id="later" href="/profile/u_b"' in html
    assert c.post("/api/my/policy_consent", json={"agree": True}).get_json()["consented"] is True
    back = c.get(r.headers["Location"], follow_redirects=False)
    assert back.status_code == 302 and back.headers["Location"] == "/profile/u_b"


# ── 778 §7-11 新しい欄は 44px 以上・文は 1 か所・順0 の数える命令は読むだけ ──────────────────────────────────────
def test_t778_tap_targets_texts_and_count(db, tmp_path):
    assert ".btn-tap { min-height: 44px;" in TPL("profile.html")
    assert ".ib-unreg .ib-actions button { min-height: 44px; }" in TPL("inbox.html")
    my = TPL("mypage.html")
    assert re.search(r"\.mp-reg-btn\{[^}]*min-height:44px", my) and re.search(r"\.mp-dir-link\{[^}]*min-height:44px", my)
    # 文は registration.TEXT だけ（テンプレートは REG_TEXT を読む。短い語「登録する」「マイページ」はほかの所にもあるので外す）
    for k, v in T.items():
        if len(v) < 8:
            continue
        for name in ("profile.html", "inbox.html", "mypage.html"):
            assert v not in TPL(name), (k, name)
    # 順0 の命令（架空の人の SQLite）：数だけ・書かない
    import t106_count as C
    dbf = str(tmp_path / "count.db")
    appmod.DB = dbf
    _seed_pending("p3", "p1")                                         # 申請した人が未登録
    _seed_pending("p1", "p4")                                         # 受けた人が未登録
    _seed_pending("p1", "p2")
    _seed_pending("p2", "p1")                                         # 二人とも承認（その後、二人とも登録した）
    _seed_pending("p3", "p5")
    _seed_pending("p5", "p3")                                         # 二人とも承認・二人とも未登録
    _register("p1")
    _register("p2")
    import sqlite3
    con = sqlite3.connect(dbf)
    con.execute("CREATE TABLE profiles_v4 (id TEXT, created_at TEXT)")
    con.execute("CREATE TABLE auth_identities (subject_id TEXT)")
    for s in ("p1", "p2", "p3", "p6"):
        con.execute("INSERT INTO profiles_v4 VALUES (?, '2026-12-30')", (s,))
        con.execute("INSERT INTO auth_identities VALUES (?)", (s,))
    con.commit()
    before = open(dbf, "rb").read()
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "t106_count.py"), "--sqlite", dbf],
                         capture_output=True, text=True, env={**os.environ, "DATABASE_URL": ""})
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got == {"directory_listed": 4, "directory_listed_unregistered": 2, "pending_pairs": 6,
                   "pending_applicant_unregistered": 3, "pending_recipient_unregistered": 3, "pending_either_unregistered": 4,
                   "pending_unregistered_people": 3, "mutual_pending_pairs": 2, "mutual_pending_both_registered": 1,
                   "mutual_pending_some_unregistered": 1}
    assert open(dbf, "rb").read() == before                           # 書いていない
    assert not re.search(r"p[1-6]", out.stdout)                       # id を出さない
    src = open(os.path.join(ROOT, "scripts", "t106_count.py"), encoding="utf-8").read()
    assert "import app" not in src and not re.search(r"\b(INSERT|UPDATE|DELETE|CREATE|DROP|ALTER)\b", src.split('"""', 2)[2])
    assert "default_transaction_read_only=on" in src and "SHOW transaction_read_only" in src


# ── 779・780 直し：プロフィールの［取り下げる］［メッセージを送る］が、枠も含めて見える（#172 から枠が display:none だった）──────
# どの状態で出すかの決まりは変えていない。申請中：［取り下げる］だけ／未登録で申請中：文2・［登録する］・［取り下げる］
# ／つながっている：［メッセージを送る］だけ／未ログイン・申請前・見送り：どちらも出ない
_STATE_IDS = ["btnWithdraw", "btnDm", "btnOffer", "btnExplainOffer", "btnLogin", "regBox", "stateActions", "connectActions"]


def _profile_world():
    """架空の人：見られる人 u_b（登録済み・表示用のプロフィールもある）と、見る人 6 通り。"""
    from db import save_profile
    save_profile("u_b", {"schema_version": "v4", "headline": "架空の一行紹介", "pursuing": "架空の意志"}, db_path=appmod.DB)
    _register("u_b")
    for s in ("u_pend", "u_conn", "u_none", "u_decl"):
        _register(s)
    assert _offer("u_pend", "u_b").status_code == 200                      # 申請中
    _seed_pending("u_unreg", "u_b")                                         # 未登録で申請中（前の仕組みで残っている申請）
    assert _offer("u_conn", "u_b").status_code == 200
    assert _cli("u_b").post("/approve", json={"to_id": "u_conn"}).get_json()["established"] is True   # つながっている
    assert _offer("u_decl", "u_b").status_code == 200
    assert _cli("u_b").post("/api/connections/decline", json={"to_id": "u_decl"}).status_code == 200  # 見送り
    states = {s: ledger.connection_state(s, "u_b", db_path=appmod.DB)
              for s in ("u_pend", "u_unreg", "u_conn", "u_none", "u_decl")}
    assert states == {"u_pend": "pending_out", "u_unreg": "pending_out", "u_conn": "connected",
                      "u_none": "none", "u_decl": "declined_out"}


# 見る人 → （見えるべきもの, 文）。ほかの _STATE_IDS のボタン・欄は見えない
_EXPECT = {
    "u_pend": ({"btnWithdraw"}, None),
    "u_unreg": ({"btnWithdraw", "regBox"}, "applied_wait"),
    "u_conn": ({"btnDm"}, None),
    None: ({"btnLogin"}, None),                                             # 未ログイン
    "u_none": ({"btnOffer"}, None),                                         # 申請前
    "u_decl": (set(), None),                                                # 見送られた
}
_BUTTONS = {"btnWithdraw", "btnDm", "btnOffer", "btnExplainOffer", "btnLogin", "regBox"}


@contextlib.contextmanager
def _live_server():
    from werkzeug.serving import make_server
    srv = make_server("127.0.0.1", 0, appmod.app, threaded=True)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}"
    finally:
        srv.shutdown()


def _cookie(sid):
    return appmod.app.session_interface.get_signing_serializer(appmod.app).dumps({"subject_id": sid})


class _Tree(HTMLParser):
    """描いた HTML の要素の木（親・id・class・style の display だけ）。"""
    VOID = {"input", "br", "img", "meta", "link", "hr", "source", "area", "base", "col", "embed", "param", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.els, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        m = re.search(r"display\s*:\s*([a-z-]+)", a.get("style") or "")
        self.els.append({"tag": tag, "id": a.get("id"), "cls": a.get("class") or "", "display": m.group(1) if m else "",
                         "parent": self.stack[-1] if self.stack else None})
        if tag not in self.VOID:
            self.stack.append(len(self.els) - 1)

    def handle_endtag(self, tag):
        for k in range(len(self.stack) - 1, -1, -1):
            if self.els[self.stack[k]]["tag"] == tag:
                del self.stack[k:]
                return


def test_t779_profile_buttons_visible_with_frames(db):
    """本物の HTML の木の上で、本物の script を動かす（tests/t106_dom.js。fetch は本物のサーバー）。CI でも動く。"""
    if not shutil.which("node"):
        pytest.skip("node が無い環境")
    _profile_world()
    html = _cli().get("/profile/u_b").get_data(as_text=True)
    tree = _Tree()
    tree.feed(html)
    script = next(m.group(1) for m in re.finditer(r"<script>(.*?)</script>", html, re.S) if "async function init()" in m.group(1))
    with _live_server() as base:
        for viewer, (want, text) in _EXPECT.items():
            inp = {"tree": tree.els, "script": script, "base": base, "cookie": f"session={_cookie(viewer)}" if viewer else None,
                   "sid": viewer, "ids": _STATE_IDS}
            r = subprocess.run(["node", os.path.join(ROOT, "tests", "t106_dom.js")], input=json.dumps(inp),
                               capture_output=True, text=True, timeout=60)
            assert r.returncode == 0, r.stderr
            out = json.loads(r.stdout)
            seen = {i for i in _BUTTONS if out["ids"][i]["visible"]}
            assert seen == want, (viewer, seen, {i: out["ids"][i] for i in _BUTTONS})
            if text:
                assert out["text"]["regText"] == T[text]                                               # 文2
            assert out["ids"]["stateActions"]["visible"] and out["ids"]["connectActions"]["visible"]   # 枠は隠さない
            assert out["login"] is False                                                              # 開いただけでは移らない
    # 枠：二つのボタンの親は、上の connectActions と同じ並べ方（前は display:none の枠）
    ids = {e["id"]: e for e in tree.els if e["id"]}
    for b in ("btnWithdraw", "btnDm"):
        par = tree.els[ids[b]["parent"]]
        assert par["id"] == "stateActions" and par["display"] == "flex" and "btn-tap" in ids[b]["cls"].split()
    tag = lambda i: re.search(rf'<div [^>]*id="{i}"[^>]*>', html).group(0)                                # noqa: E731
    assert tag("stateActions").replace('id="stateActions"', "") == tag("connectActions").replace('id="connectActions"', "")


def test_t780_profile_buttons_in_browser(db):
    """本物のブラウザ（幅 390px）で、見えるか（上の枠・CSS も含めて）と、高さ 44px 以上。playwright が無い所では飛ばす。"""
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("playwright（node）が無い環境")
    _profile_world()
    cases = [{"name": v or "anon", "cookie": _cookie(v) if v else None, "path": "/profile/u_b"} for v in _EXPECT]
    with _live_server() as base:
        inp = {"base": base, "cookie_name": appmod.app.config["SESSION_COOKIE_NAME"], "cases": cases, "ids": _STATE_IDS}
        r = subprocess.run(["node", os.path.join(ROOT, "tests", "t106_browser.js")], input=json.dumps(inp),
                           capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    for viewer, (want, text) in _EXPECT.items():
        o = out[viewer or "anon"]
        seen = {i for i in _BUTTONS if o["ids"][i]["visible"]}
        assert seen == want, (viewer, seen)
        for i in seen & {"btnWithdraw", "btnDm", "btnLogin"}:                  # 106 で足した・直したボタン（btnOffer は前のまま 40px）
            assert o["ids"][i]["h"] >= 44, (viewer, i, o["ids"][i])
        if "regBox" in want:
            assert o["regText"] == T[text] and o["ids"]["regBoxLink"]["visible"] and o["ids"]["regBoxLink"]["h"] >= 44
        assert o["overflow"] is False


# ── 手伝い ────────────────────────────────────────────────────────────────────────────────────
def _seed_pending(frm, to, message=None):
    """前の仕組みで残っている申請（未登録のまま出したもの）を、架空の人で作る。ledger の書き込みの口をそのまま使う。"""
    return ledger.approve(from_id=frm, to_id=to, db_path=appmod.DB, ref_resolver=appmod._conn_ref_resolver,
                          require_grounding=True, message=message)


def _vessel(me, other):
    vs = _cli(me).get(f"/api/my/vessels?id={me}").get_json()
    return next(v for v in vs if {v["founder"], (v["joins"] or [{}])[0].get("joiner")} == {me, other})
