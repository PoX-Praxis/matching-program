"""指示書107 — 受信箱のお知らせと印（テスト 796〜820）。架空の人だけ。費用 0（AI は動かさない）。

成立の根拠（`_conn_ref_resolver`）と登録の判定は本物のまま使う。お知らせは通常DBの表 notices だけ（台帳に書かない）。
Postgres の同時押し（799 の後半）は、POX_TEST_PG_DSN があるときだけ（tests/t107_pg.py を別のプロセスで動かす）。
本物のブラウザ（815・816）は、playwright（node）があるときだけ（CI では飛ぶ）。
"""
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")]

import pytest  # noqa: E402

import app as appmod  # noqa: E402
import display_names  # noqa: E402
import explanation_store as XS  # noqa: E402
import ledger  # noqa: E402
import ledger_events as le  # noqa: E402
import messages  # noqa: E402
import notices as N  # noqa: E402
import subject_ledger as SL  # noqa: E402

TPL = lambda name: open(os.path.join(ROOT, "templates", name), encoding="utf-8").read()  # noqa: E731
T, L = N.TEXT, N.LINES
NAMES = {"n_a": "アオイ", "n_b": "ハル", "n_c": "ミナト", "n_d": "ソラ"}
SECRET_OFFER, SECRET_MSG, SECRET_EX = "架空の申し出の文・もも", "架空のメッセージ・すもも", "架空のやり取り・かりん"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("POX_DEBUG", raising=False)
    monkeypatch.delenv("POX_EXPLANATION", raising=False)
    monkeypatch.delenv("POX_EXPLANATION_ALLOWLIST", raising=False)
    appmod.DB = os.path.join(tempfile.mkdtemp(), "t107.db")
    appmod.app.config["TESTING"] = True
    _people(NAMES)
    return appmod.DB


def _people(names):
    """架空の人：表示名・公開のプロフィール（画面が出るように）・いまのポリシーへの同意（同意の画面を出さない）。登録はしない。"""
    from db import save_profile
    for sid, name in names.items():
        display_names.set_display_name(sid, name, db_path=appmod.DB)
        save_profile(sid, {"schema_version": "v4", "headline": f"{sid} の架空の一行紹介", "pursuing": "架空の意志"},
                     db_path=appmod.DB)
        assert _cli(sid).post("/api/my/policy_consent", json={"agree": True}).get_json()["consented"] is True


def _cli(sid=None):
    c = appmod.app.test_client()
    if sid:
        with c.session_transaction() as s:
            s["subject_id"] = sid
    return c


def _register(*sids):
    for s in sids:
        SL.publish_profile_structured(s, {"will_text": f"{s} の架空の意志 {time.time_ns()}"}, actor=s, db_path=appmod.DB)


def _offer(frm, to, **body):
    return _cli(frm).post("/approve", json={"to_id": to, **body})


def _connect(a, b, register=True):
    """a が申請し、b が承認して成立（最後のひと押しは b。お知らせは a に）。"""
    if register:
        _register(a, b)
    assert _offer(a, b).status_code == 200
    r = _offer(b, a)
    assert r.get_json()["established"] is True
    return r


def _close(sid, other, block=False):
    return _cli(sid).post("/api/connections/close", json={"to_id": other, "block": block})


def _dot(sid):
    r = _cli(sid).get("/api/my/notice_dot")
    assert r.status_code == 200 and r.headers.get("Cache-Control") == "no-store"
    return r.get_json()


def _items(sid):
    r = _cli(sid).get("/api/my/notices")
    assert r.status_code == 200 and r.headers.get("Cache-Control") == "no-store"
    return r.get_json()["items"]


def _open(sid, other, page):
    r = _cli(sid).post("/api/my/notices/opened", json={"with": other, "page": page})
    assert r.status_code == 204
    return r


def _rows(where="1=1", args=()):
    with N._connect(appmod.DB) as con:
        return sorted(tuple(r) for r in con.execute(
            f"SELECT subject_id, other_id, kind FROM notices WHERE {where}", args).fetchall())


def _line(kind, other):
    return N.fill(L[kind], NAMES[other] + " さん")


def _conv(me, other):
    return f"/conversation?me={me}&with={other}"


NONE = {"dot": False, "line": False}
DOT_ONLY = {"dot": True, "line": False}
BOTH = {"dot": True, "line": True}


# ── 796 §8-1 承認したら、申請した人だけに知らせる（承認した人・ほかの人・ログインしていない人には出さない）────────────
def test_t796_approve_notifies_applicant_only(db):
    _register("n_a", "n_b", "n_c")
    assert _offer("n_a", "n_b").get_json()["established"] is False
    assert _dot("n_b") == DOT_ONLY and _items("n_b") == []                       # 届いた申請は点だけ（お知らせ欄に出さない）
    assert _dot("n_a") == NONE and _dot("n_c") == NONE
    r = _offer("n_b", "n_a")
    assert r.get_json() == {"vessel_id": r.get_json()["vessel_id"], "established": True, "other_name": NAMES["n_a"]}
    assert _dot("n_a") == BOTH
    assert _items("n_a") == [{"text": _line("connected", "n_b"), "href": _conv("n_a", "n_b"),
                              "date": appmod._month_day(N.live("n_a", db_path=db)[0]["created_at"])}]
    assert _dot("n_b") == NONE and _items("n_b") == []                           # 承認した人には出さない（申請の印も消える）
    assert _dot("n_c") == NONE and _items("n_c") == []
    anon = appmod.app.test_client()
    assert anon.get("/api/my/notice_dot").status_code == 401 and anon.get("/api/my/notices").status_code == 401
    assert anon.post("/api/my/notices/opened", json={"with": "n_b", "page": "conversation"}).status_code == 401
    assert _rows() == [("n_a", "n_b", "connected")]


# ── 797 §8-2 接続を終えたら、終えた人ではない側だけに知らせる ─────────────────────────────────────────
def test_t797_close_notifies_other_side_only(db):
    _connect("n_a", "n_b")
    _register("n_c")
    _open("n_a", "n_b", "conversation")
    assert _close("n_a", "n_b").get_json() == {"closed": True}
    assert _dot("n_a") == NONE and _items("n_a") == []
    assert _dot("n_b") == BOTH and _items("n_b")[0]["text"] == _line("closed", "n_a")
    assert _items("n_b")[0]["href"] == "/profile/n_a"
    assert _dot("n_c") == NONE
    assert _close("n_a", "n_b").get_json() == {"closed": False} and _close("n_b", "n_a").get_json() == {"closed": False}
    assert _rows() == [("n_b", "n_a", "closed")]                                 # 二度押し・相手が後から押しても 1 件


# ── 798 §8-3 ほかの人のお知らせは、id や名前を変えても見えない・消せない ─────────────────────────────────
def test_t798_others_cannot_see_or_clear(db):
    _connect("n_a", "n_b")
    _register("n_c")
    c = _cli("n_c")
    assert c.get("/api/my/notice_dot?me=n_a").status_code == 403
    assert c.get("/api/my/notices?me=n_a").status_code == 403
    assert c.post("/api/my/notices/opened", json={"me": "n_a", "with": "n_b", "page": "conversation"}).status_code == 403
    for other in ("n_b", "n_a"):                                                # 自分の印だけを消す口（ほかの人の行には触れない）
        for page in ("conversation", "profile", "request"):
            assert c.post("/api/my/notices/opened", json={"with": other, "page": page}).status_code == 204
    display_names.set_display_name("n_c", NAMES["n_b"], db_path=db)             # 名前を同じにしても
    assert c.post("/api/my/notices/opened", json={"with": "n_b", "page": "conversation"}).status_code == 204
    assert _rows() == [("n_a", "n_b", "connected")] and _dot("n_a") == BOTH
    assert _items("n_c") == [] and _dot("n_c") == NONE
    assert c.post("/api/my/notices/opened", json={"with": "n_c", "page": "conversation"}).status_code == 204   # 自分自身は何もしない


# ── 799 §8-4 二重押し・同時に届いた承認：一つの成立に、お知らせは一つ（Postgres でも）───────────────────────────
def _at_once(*calls):
    go = threading.Barrier(len(calls))

    def run(frm, to):
        go.wait()
        _offer(frm, to)
    th = [threading.Thread(target=run, args=c) for c in calls]
    [t.start() for t in th]
    [t.join() for t in th]


def _pair_events(type_, a, b):
    return [e for e in le.get_events(type_=type_, db_path=appmod.DB) if {e["payload"].get("a"), e["payload"].get("b")} == {a, b}]


def test_t799_one_notice_per_establishment(db):
    for i in range(3):
        a, b = f"n_s{i}a", f"n_s{i}b"
        _register(a, b)
        _offer(a, b)
        _at_once((b, a), (b, a), (b, a))                                          # 同じ承認が 3 つ同時に
        assert len(_pair_events("connection.established", a, b)) == 1
        assert _rows("kind <> 'request' AND (subject_id IN (%s, %s))", (a, b)) == [(a, b, "connected")]
        a, b = f"n_m{i}a", f"n_m{i}b"
        _register(a, b)
        _at_once((a, b), (b, a))                                                 # 二人が同時に申請する
        assert len(_pair_events("connection.established", a, b)) == 1
        got = _rows("subject_id IN (%s, %s)", (a, b))
        assert len(got) == 1 and got[0][2] == "connected"                         # 最後に押した人の相手に 1 つだけ
    dsn = os.environ.get("POX_TEST_PG_DSN")
    if not dsn:
        return
    env = {**os.environ, "DATABASE_URL": dsn}
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "t107_pg.py")], env=env, capture_output=True,
                       text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["postgres"] is True and out["chain"] is True
    assert out["same_twice"] == [[1, 1, 0, 1, 0]] * 5                              # 成立 1・お知らせ 1・申請の印 0
    assert out["close_both"] == [[1, 1, 0]] * 5                                    # 終わり 1・お知らせ 1・前の「承認しました」0
    assert out["both_apply"] == [[1, 1, 0]] * 5


# ── 800 §8-5 成立しないときは、つながったお知らせを出さない ─────────────────────────────────────────────
def test_t800_no_notice_without_establishment(db):
    _register("n_a", "n_b")
    _offer("n_a", "n_b")                                                         # 片方だけ
    assert _rows("kind <> 'request'") == []
    SL.publish_profile_structured("n_c", {"will_text": "n_c の架空の意志"}, actor="n_c", db_path=db)
    with ledger._connect(db) as con:                                              # 未登録の人からの申請（指示書106 で承認は断る）
        con.execute("INSERT INTO connection_requests (id, from_subject, to_subject, status, created_at) "
                    "VALUES ('cr_t107x', 'n_x', 'n_b', 'pending', '2026-12-30T00:00:00+00:00')")
    r = _offer("n_b", "n_x")
    assert r.status_code == 409 and r.get_json()["error"] == "other_profile_required"
    assert _rows("kind <> 'request'") == []
    assert _cli("n_b").post("/api/connections/decline", json={"to_id": "n_a"}).get_json() == {"declined": True}
    r = _offer("n_a", "n_b")                                                     # 見送られた後の申請は断られる（指示書109 §3）
    assert r.get_json().get("reason") == "declined" or r.status_code != 200
    assert _rows("kind <> 'request'") == [] and _dot("n_a") == NONE              # 見送りには点を付けない


# ── 801 §8-6 成立 → 終わり → 成立：前の「承認しました」「終わりました」が残らず、新しいものが出る ─────────────────────
def test_t801_reconnect_replaces_notices(db):
    _connect("n_a", "n_b")                                                       # n_a に「承認しました」（開かないまま）
    assert _close("n_b", "n_a").get_json() == {"closed": True}                   # n_b が終える → n_a に「終わりました」
    assert [i["text"] for i in _items("n_a")] == [_line("closed", "n_b")]
    assert _offer("n_b", "n_a").get_json()["established"] is False               # 終えた側からの申請（いつでも）
    assert _offer("n_a", "n_b").get_json()["established"] is True                # n_a が承認 → n_b に「承認しました」
    assert _items("n_a") == [] and _dot("n_a") == NONE                           # 前の「終わりました」は残らない
    assert [i["text"] for i in _items("n_b")] == [_line("connected", "n_a")]
    assert _rows() == [("n_b", "n_a", "connected")]
    # 消し損ねた古い行があっても、出すときの確かめで外して消す（その接続の後に二人の成立・終わりがある）
    old = min(e["seq"] for e in _pair_events("connection.established", "n_a", "n_b"))
    with N._connect(db) as con:
        con.execute("INSERT INTO notices VALUES ('n_a', 'n_b', 'connected', %s, '2026-12-01T00:00:00+00:00')", (str(old),))
    assert _items("n_a") == [] and _dot("n_a") == NONE and _rows() == [("n_b", "n_a", "connected")]


# ── 802 §8-7 お知らせの記録に失敗しても、成立する（接続を終えるのも止めない）。ログに中身を書かない ───────────────────
def test_t802_notice_failure_does_not_stop(db, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("架空の失敗 " + SECRET_OFFER)
    monkeypatch.setattr(N, "add_connected", boom)
    monkeypatch.setattr(N, "add_closed", boom)
    monkeypatch.setattr(N, "add_request", boom)
    _register("n_a", "n_b")
    caplog.set_level(logging.WARNING)
    assert _offer("n_a", "n_b", message=SECRET_OFFER).status_code == 200
    r = _offer("n_b", "n_a")
    assert r.status_code == 200 and r.get_json()["established"] is True
    assert len(_pair_events("connection.established", "n_a", "n_b")) == 1 and ledger.is_connected("n_a", "n_b", db_path=db)
    assert _close("n_a", "n_b").get_json() == {"closed": True}
    assert len(_pair_events("connection.closed", "n_a", "n_b")) == 1
    logs = [m for m in caplog.messages if "[notice]" in m]
    assert len(logs) == 3 and all(m.endswith("RuntimeError") for m in logs)
    assert not any(SECRET_OFFER in m or "架空の失敗" in m for m in caplog.messages)
    assert _rows() == []


# ── 803 §8-8 受信箱を見ただけでは消えない・行き先を開けば消える（点も）。どの道から開いても同じ ─────────────────────
def test_t803_inbox_view_keeps_destination_clears(db):
    _connect("n_a", "n_b")
    c = _cli("n_a")
    for path in ("/inbox", "/api/inbox?id=n_a", "/api/my/notices", "/mypage", "/api/my/offers?id=n_a", _conv("n_a", "n_b"),
                 "/api/conversation?me=n_a&with=n_b", "/profile/n_b"):
        assert c.get(path).status_code == 200, path                               # 画面を出しただけでは消さない（中身の表示の後に画面が呼ぶ）
    assert _dot("n_a") == BOTH
    _open("n_a", "n_b", "profile")                                               # ほかの行き先では消えない
    _open("n_a", "n_b", "request")
    assert _dot("n_a") == BOTH
    _open("n_a", "n_b", "conversation")
    assert _dot("n_a") == NONE and _items("n_a") == []
    # 行き先の画面が、中身の表示の後に自分の印を消す（どの道から来ても同じ画面の同じ所）
    conv, prof, inbox = TPL("conversation.html"), TPL("profile.html"), TPL("inbox.html")
    assert conv.count('PoX.opened(otherId, "conversation")') == 1 and prof.count('PoX.opened(profileId, "profile")') == 1
    assert inbox.count('PoX.opened(from, "request")') == 1
    for t in (conv, prof):
        assert "window.POX_DOT_LATER = true;" in t
    assert 'window.POX_DOT_LATER = new URLSearchParams(location.search).has("from");' in inbox
    assert "if (!window.POX_DOT_LATER) PoX.notices();" in TPL("_nav.html")


# ── 804 §8-9 申請の詳細を開くと点が消える。申請は一覧に残る ─────────────────────────────────────────────
def test_t804_open_request_detail_clears_dot_keeps_request(db):
    _register("n_a", "n_b")
    _offer("n_a", "n_b", message=SECRET_OFFER)
    assert _dot("n_b") == DOT_ONLY
    _open("n_b", "n_a", "request")
    assert _dot("n_b") == NONE
    offers = _cli("n_b").get("/api/my/offers").get_json()
    assert [o["from"] for o in offers] == ["n_a"]
    assert ledger.connection_state("n_b", "n_a", db_path=db) == "pending_in"


# ── 805 §8-10 取り下げ・見送りの後に、点が残らない（見送りには点を付けない）──────────────────────────────────
def test_t805_no_dot_after_withdraw_or_decline(db):
    _register("n_a", "n_b")
    _offer("n_a", "n_b")
    assert _dot("n_b") == DOT_ONLY
    assert _cli("n_a").post("/api/connections/withdraw", json={"to_id": "n_b"}).get_json() == {"withdrawn": True}
    assert _dot("n_b") == NONE and _rows() == []
    _offer("n_a", "n_b")
    assert _dot("n_b") == DOT_ONLY
    assert _cli("n_b").post("/api/connections/decline", json={"to_id": "n_a"}).get_json() == {"declined": True}
    assert _dot("n_b") == NONE and _dot("n_a") == NONE and _rows() == []
    # 行が消し損なわれていても、出すときに申請が待っていなければ外す
    with N._connect(db) as con:
        con.execute("INSERT INTO notices VALUES ('n_b', 'n_a', 'request', 'cr_gone', '2026-12-01T00:00:00+00:00')")
    assert _dot("n_b") == NONE and _rows() == []


# ── 806 §8-10-2 新しいものが同時にいくつか：一つを開いても点は残る・全部を開くと消える ─────────────────────────────
def test_t806_several_sources_at_once(db):
    _register("n_a", "n_b", "n_c", "n_d")
    _offer("n_a", "n_b")                                                         # n_b：届いた申請
    _connect("n_b", "n_c", register=False)                                       # n_b：「承認しました」
    _connect("n_d", "n_b", register=False)
    _open("n_d", "n_b", "conversation")
    messages.send_message("n_d", "n_b", SECRET_MSG, db_path=db)                  # n_b：まだ読んでいないメッセージ
    assert _dot("n_b") == BOTH
    _open("n_b", "n_a", "request")
    assert _dot("n_b") == BOTH
    _open("n_b", "n_c", "conversation")
    assert _dot("n_b") == BOTH                                                   # メッセージがまだ
    assert _cli("n_b").get("/api/conversation?me=n_b&with=n_d").status_code == 200   # 会話を読むと「読んだ」
    assert _dot("n_b") == NONE


# ── 807 §8-10-3 読み込みに失敗したら残る・開き直すと消える（画面は、表示できた後にだけ消す）─────────────────────────
def test_t807_failed_load_keeps_notice(db):
    conv = TPL("conversation.html")
    body = conv[conv.index("async function loadConversation()"):conv.index("async function loadEnded")] \
        if "async function loadEnded" in conv else conv[conv.index("async function loadConversation()"):]
    assert body.rindex("noticeOnce(true)") > body.index("box.scrollTop = box.scrollHeight;")   # 描いた後
    assert body.count("noticeOnce(false)") >= 3                                   # 失敗の道は、消さずに点だけ聞く
    assert "if (shown) await PoX.opened(otherId, \"conversation\");" in conv
    prof = TPL("profile.html")
    head = prof[prof.index("  if (!res.ok) {"):prof.index("  const data = await res.json();")] if "  const data = await res.json();" in prof else ""
    assert "PoX.notices();" in prof[prof.index("プロフィールが見つかりません"):prof.index("プロフィールが見つかりません") + 300]
    assert "PoX.opened" not in head
    inbox = TPL("inbox.html")
    assert "})().then(() => detailShown(from), () => PoX.notices());" in inbox
    # サーバー側：画面が呼ばない限り消えない（失敗した後に開き直して、そこで初めて消える）
    _connect("n_a", "n_b")
    assert _cli("n_a").get(_conv("n_a", "n_b")).status_code == 200 and _dot("n_a") == BOTH
    _open("n_a", "n_b", "conversation")
    assert _dot("n_a") == NONE


# ── 808 §8-10-4 行き先の画面では、いま開いたものの点を残さない（印を消した後に点を聞く）──────────────────────────
def test_t808_destination_asks_after_clearing(db):
    conv, prof, inbox = TPL("conversation.html"), TPL("profile.html"), TPL("inbox.html")
    assert re.search(r"await PoX\.opened\(otherId, \"conversation\"\);\n  PoX\.notices\(\);", conv)
    assert re.search(r"await PoX\.opened\(profileId, \"profile\"\);\n  PoX\.notices\(true\);", prof)   # 指示書110 §6: 聞き直す
    assert re.search(r"await PoX\.opened\(from, \"request\"\);\n  PoX\.notices\(\);", inbox)
    nav = TPL("_nav.html")
    assert nav.count("/api/my/notice_dot") == 1 and "if (_dot && !force) return _dot;" in nav    # 1 ページに 1 回だけ聞く（指示書110 §6 の聞き直しのときだけ 2 回）
    assert "setInterval" not in nav[nav.index("function notices(force)"):nav.index("async function opened")]


# ── 809 §8-10-5 申請の後に説明が出なくなっても、返事は読めて点が消える ─────────────────────────────────────
def _with_exchange(monkeypatch, db, writer="n_b"):
    monkeypatch.setenv("POX_EXPLANATION", "on")
    monkeypatch.setenv("POX_EXPLANATION_DIGEST_KEY", "t107-架空の鍵-" + "x" * 40)
    _register("n_a", "n_b")
    _offer("n_a", "n_b", message=SECRET_OFFER)
    rid = XS.save_offer_render("n_a", "n_b", "<p>架空</p>", "<p>架空</p>", "d" * 64, db_path=db)
    other = "n_a" if writer == "n_b" else "n_b"
    XS.add_exchange(rid, writer, other, SECRET_EX, db_path=db)
    return rid


def test_t809_reply_readable_without_explanation(db, monkeypatch):
    _with_exchange(monkeypatch, db)
    _open("n_b", "n_a", "request")
    assert _dot("n_a") == BOTH
    assert _items("n_a") == [{"text": _line("reply", "n_b"), "href": "/profile/n_b",
                              "date": _items("n_a")[0]["date"]}]
    # 説明が出なくなった（いまのカードが無い）：プロフィールの画面は、申請中ならやり取りを読む（説明を出すかとは別）
    prof = TPL("profile.html")
    assert 'if (state === "pending_out" || (state === "connected" && explainShown)) await PoXExplain.loadExchange(' in prof
    d = _cli("n_a").get("/api/explanations/exchange?with=n_b").get_json()
    assert d["status"] == "open" and [x["text"] for x in d["items"]] == [SECRET_EX]
    assert _dot("n_a") == NONE and _items("n_a") == []
    # 表示のフラグを切ったら、読めないやり取りの点は出さない（残らない）
    XS.add_exchange(XS.pending_render("n_a", "n_b", db_path=db)["id"], "n_b", "n_a", SECRET_EX + "2", db_path=db)
    assert _dot("n_a") == BOTH
    monkeypatch.setenv("POX_EXPLANATION", "off")
    assert _dot("n_a") == NONE and _items("n_a") == []


# ── 810 §8-10-6 同じ人から目的ちがいの申請が 2 つ：詳細を開けば消える・後の申請でまた出る ─────────────────────────
def test_t810_two_purposes_same_person(db):
    _register("n_a", "n_b")
    for p in ("p_one", "p_two"):
        assert ledger.approve("n_a", "n_b", purpose_id=p, db_path=db, **appmod._notice_hooks("n_a", "n_b"))["established"] is False
    assert set(_rows("kind='request'")) == {("n_b", "n_a", "request")}
    with N._connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM notices WHERE kind='request'").fetchone()[0] == 2   # 申請ごとに 1 行
    assert _dot("n_b") == DOT_ONLY
    _open("n_b", "n_a", "request")
    assert _dot("n_b") == NONE and _rows() == []
    ledger.approve("n_a", "n_b", purpose_id="p_three", db_path=db, **appmod._notice_hooks("n_a", "n_b"))
    assert _dot("n_b") == DOT_ONLY
    ledger.approve("n_a", "n_b", purpose_id="p_three", db_path=db, **appmod._notice_hooks("n_a", "n_b"))   # 同じ申請の押し直し
    with N._connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM notices WHERE kind='request'").fetchone()[0] == 1


# ── 811 §8-11 「今後は受けない」があってもなくても、相手の側に見えるものは同じ ──────────────────────────────────
def _world(block):
    appmod.DB = os.path.join(tempfile.mkdtemp(), "t107w.db")
    _people(NAMES)
    _connect("n_a", "n_b")
    _open("n_a", "n_b", "conversation")
    _close("n_b", "n_a", block=block)                                            # n_b が終える（受けないの印は、ある／ない）
    seen = [_dot("n_a"), _norm(_items("n_a"))]
    seen.append(_offer("n_a", "n_b").get_json())                                 # 終えられた側から申請（どちらも断られる）
    seen += [_dot("n_a"), _norm(_items("n_a"))]
    _open("n_a", "n_b", "profile")
    seen += [_dot("n_a"), _items("n_a"), _cli("n_a").get("/api/connections/state?with=n_b").get_json()]
    return seen


def _norm(items):
    return [{**i, "date": "@"} for i in items]


def test_t811_block_invisible_to_other_side(db):
    assert _world(True) == _world(False)


# ── 812 §8-12 お知らせと点の返事に、申し出の文・説明・メッセージの中身・数を入れない ─────────────────────────────
def test_t812_no_content_or_counts(db, monkeypatch):
    _with_exchange(monkeypatch, db)
    _register("n_c")
    _connect("n_a", "n_c", register=False)                                       # n_a に「承認しました」
    messages.send_message("n_c", "n_a", SECRET_MSG, db_path=db)
    messages.send_message("n_c", "n_a", SECRET_MSG + "2", db_path=db)
    dot = _cli("n_a").get("/api/my/notice_dot")
    assert set(dot.get_json()) == {"dot", "line"} and all(v is True for v in dot.get_json().values())
    items = _items("n_a")
    assert len(items) == 2 and all(set(i) == {"text", "href", "date"} for i in items)
    raw = dot.get_data(as_text=True) + _cli("n_a").get("/api/my/notices").get_data(as_text=True)
    for secret in (SECRET_OFFER, SECRET_MSG, SECRET_EX, "架空"):
        assert secret not in raw
    for i in items:
        assert not re.search(r"[0-9０-９]", i["text"]) and re.fullmatch(r"\d{1,2}月\d{1,2}日", i["date"])
    with N._connect(db) as con:                                                   # 表には、だれに・だれのこと・種類・参照・日時だけ
        cols = [c[1] for c in con.execute("PRAGMA table_info(notices)").fetchall()]
    assert cols == ["subject_id", "other_id", "kind", "ref", "created_at"]
    nav = TPL("_nav.html")                                                        # 点は、出す・出さないだけ（数を描かない）
    assert ".length" not in nav[nav.index("let _dot = null;"):nav.index("async function opened")]
    for text in list(T.values()) + list(L.values()):
        assert not re.search(r"[0-9０-９]", text)


# ── 813 §8-13 5 つの出どころのどれでも点が出る・どれも無ければ出ない・点の口が落ちても画面は出る ─────────────────────
def test_t813_each_source_and_failure(db, monkeypatch):
    _register("n_a", "n_b", "n_c")
    assert _dot("n_a") == NONE
    _offer("n_b", "n_a")                                                         # 1 届いた申請（開いていない）
    assert _dot("n_a") == DOT_ONLY
    _open("n_a", "n_b", "request")
    assert _dot("n_a") == NONE
    _connect("n_a", "n_c", register=False)                                       # 2 お知らせ（承認しました）
    assert _dot("n_a") == BOTH
    _open("n_a", "n_c", "conversation")
    messages.send_message("n_c", "n_a", SECRET_MSG, db_path=db)                  # 5 まだ読んでいないメッセージ
    assert _dot("n_a") == BOTH
    messages.get_conversation("n_a", "n_c", db_path=db)
    assert _dot("n_a") == NONE
    monkeypatch.setenv("POX_EXPLANATION", "on")
    monkeypatch.setenv("POX_EXPLANATION_DIGEST_KEY", "t107-架空の鍵-" + "x" * 40)
    rid = XS.save_offer_render("n_b", "n_a", "<p>架空</p>", "<p>架空</p>", "d" * 64, db_path=db)
    XS.add_exchange(rid, "n_b", "n_a", SECRET_EX, db_path=db)                     # 3 受け取った申請の、読んでいないやり取り
    assert _dot("n_a") == BOTH and _items("n_a") == []                           # お知らせ欄には出さない（申請の詳細で読む）
    XS.mark_exchange_read(rid, "n_a", db_path=db)
    assert _dot("n_a") == NONE
    rid2 = XS.save_offer_render("n_a", "n_b", "<p>架空</p>", "<p>架空</p>", "d" * 64, db_path=db)
    with ledger._connect(db) as con:                                              # n_a からも n_b へ（申請中にする）
        con.execute("INSERT INTO connection_requests (id, from_subject, to_subject, status, created_at) "
                    "VALUES ('cr_t107y', 'n_a', 'n_b', 'pending', '2026-12-30T00:00:00+00:00')")
    XS.add_exchange(rid2, "n_b", "n_a", SECRET_EX, db_path=db)                    # 4 自分が出した申請への、読んでいないやり取り
    assert _dot("n_a") == BOTH and [i["text"] for i in _items("n_a")] == [_line("reply", "n_b")]
    XS.mark_exchange_read(rid2, "n_a", db_path=db)
    assert _dot("n_a") == NONE
    # 点の口が落ちても：点を出さないだけ（200・はい／いいえ だけ）。画面は出る
    monkeypatch.setattr(N, "live", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("架空")))
    r = _cli("n_a").get("/api/my/notice_dot")
    assert r.status_code == 200 and r.get_json() == NONE
    for path in ("/inbox", "/mypage", "/profile/n_b", _conv("n_a", "n_c")):
        assert _cli("n_a").get(path).status_code == 200
    nav = TPL("_nav.html")
    seg = nav[nav.index("function notices(force)"):nav.index("async function opened")]   # 指示書110 §6: force を足した
    assert "if (!r.ok) return null;" in seg and "} catch (e) { return null; }" in seg and "var on = d.dot === true;" in nav   # 指示書110 §6: 消すこともある


# ── 814 §8-14 取り下げは確認の後だけ・確認の間に相手が承認していたら「もうつながっています」────────────────────────
def test_t814_withdraw_confirm_and_late_approval(db):
    prof, mp = TPL("profile.html"), TPL("mypage.html")
    ask = prof[prof.index("function askWithdraw()"):prof.index("function cancelWithdraw()")]
    assert "fetch(" not in ask and 'onclick="askWithdraw()"' in prof and 'onclick="doWithdraw(this)"' in prof
    ask = mp[mp.index("function withdrawReq(otherId, btn)"):mp.index("function cancelWithdrawReq(btn)")]
    assert "fetch(" not in ask and "doWithdrawReq(this)" in mp
    segs = (prof[prof.index("function askWithdraw()"):prof.index("async function doWithdraw(btn)") + 1500],
            mp[mp.index("function withdrawReq(otherId, btn)"):mp.index("async function doWithdrawReq(btn)") + 1500])
    for t, seg in zip((prof, mp), segs):
        assert "confirm(" not in seg                                             # ブラウザの確認の窓は使わない
        assert "withdraw_late" in seg and "withdraw_head" in t and "withdraw_text" in t
    _register("n_a", "n_b")
    _offer("n_a", "n_b", message=SECRET_OFFER)
    assert _offer("n_b", "n_a").get_json()["established"] is True               # 確認の間に、相手が承認した
    assert _cli("n_a").post("/api/connections/withdraw", json={"to_id": "n_b"}).get_json() == {"withdrawn": False}
    assert ledger.is_connected("n_a", "n_b", db_path=db)
    assert _cli("n_a").get("/api/connections/state?with=n_b").get_json()["state"] == "connected"
    assert T["withdraw_late"] == "もうつながっています。取り下げる前に、{name}が承認していました。"


# ── 815・816 §8-15・16 本物のブラウザ（390px）：外の枠も含めて見える・横にはみ出さない・押す所 44px・明るい／暗い ──────────
def _browser(cases):
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("playwright（node）が無い環境")
    import test_t106 as P
    for c in cases:
        c["cookie"] = P._cookie(c.pop("sid"))
    with P._live_server() as base:
        inp = {"base": base, "cookie_name": appmod.app.config["SESSION_COOKIE_NAME"], "cases": cases,
               "shots": os.environ.get("T107_SHOTS") or ""}
        r = subprocess.run(["node", os.path.join(ROOT, "tests", "t107_browser.js")], input=json.dumps(inp),
                           capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _seed_screens(db):
    _register("n_a", "n_b", "n_c", "n_d")
    _offer("n_c", "n_a", message=SECRET_OFFER)                                   # n_a に届いた申請
    _connect("n_a", "n_b", register=False)                                       # n_a に「承認しました」
    _connect("n_d", "n_a", register=False)
    _open("n_d", "n_a", "conversation")
    assert _close("n_a", "n_d").get_json()["closed"] is True                     # n_d に「終わりました」
    _connect("n_d", "n_b", register=False)
    _open("n_d", "n_b", "conversation")
    messages.send_message("n_b", "n_a", "架空のメッセージです。" * 10, db_path=db)    # 長いメッセージ（60 字で切る）
    messages.send_message("n_b", "n_d", "架空の短いメッセージ", db_path=db)


def test_t815_816_browser_visibility_and_width(db):
    _seed_screens(db)
    extra = {"n_e": "ユキ", "n_f": "カイ", "n_g": "リン", "n_h": "トワ", "n_i": "ナギ"}
    _people(extra)
    _register(*extra)
    _offer("n_e", "n_c")                                                         # n_e → n_c（取り下げの確認用）
    _offer("n_d", "n_c")                                                         # n_d → n_c（承認した直後の画面用）
    _connect("n_f", "n_g", register=False)                                       # n_f：「承認しました」とメッセージだけ
    messages.send_message("n_g", "n_f", "架空の短いメッセージ", db_path=db)
    _connect("n_h", "n_i", register=False)                                       # n_h：「承認しました」だけ（読み込みの失敗）
    cases = [
        {"name": "1_nav_dot_closed", "sid": "n_a", "path": "/mypage", "check": ["#navDot", "#navMenuBtn"], "top": True},
        {"name": "2_nav_dot_open", "sid": "n_a", "path": "/mypage", "steps": [{"click": "#navMenuBtn"}],
         "check": ["#navDot", "#menuInboxDot", "#menuInbox"], "top": True},
        {"name": "3_inbox", "sid": "n_a", "path": "/inbox",
         "check": ["#noticeBox", "#noticeRows .ib-nrow", "#msgRows .ib-mrow", ".ib-row.ib-mrow .ib-row-new"]},
        {"name": "4_mypage_line", "sid": "n_d", "path": "/mypage", "check": ["#noticeLine"], "top": True},
        {"name": "5_just_approved", "sid": "n_c", "path": "/inbox?from=n_d", "steps": [{"click": ".ib-approve", "wait": 600}],
         "check": ["#doneHead", ".ib-done-dm", ".ib-done-back"]},
        {"name": "6_withdraw_confirm", "sid": "n_e", "path": "/profile/n_c", "steps": [{"click": "#btnWithdraw"}],
         "check": ["#withdrawBox", "#btnWithdrawGo", "#withdrawBox .wd-actions button:nth-child(2)"]},
        {"name": "7_dark_dot", "sid": "n_a", "path": "/mypage", "dark": True, "check": ["#navDot"], "top": True},
        {"name": "8_no_dot", "sid": "n_e", "path": "/mypage", "check": ["#navDot"], "top": True},
        {"name": "9_dot_endpoint_fails", "sid": "n_a", "path": "/mypage", "fail": ["/api/my/notice_dot"],
         "check": ["#navDot", "#noticeLine", "#main"], "top": True},
        {"name": "10_mypage_withdraw", "sid": "n_e", "path": "/mypage",
         "steps": [{"click": "button[onclick^='withdrawReq']"}], "check": [".mp-wd-box", ".mp-wd-go"]},
        {"name": "11_conversation_clears", "sid": "n_f", "path": "/conversation?me=n_f&with=n_g", "check": ["#navDot"], "top": True},
        {"name": "12_load_fails", "sid": "n_h", "path": "/conversation?me=n_h&with=n_i", "fail": ["/api/conversation"],
         "check": ["#navDot"], "top": True},
        {"name": "13_reopen", "sid": "n_h", "path": "/conversation?me=n_h&with=n_i", "check": ["#navDot"], "top": True},
        {"name": "14_profile_clears_closed", "sid": "n_d", "path": "/profile/n_a", "check": ["#navDot"], "top": True},
        {"name": "15_request_detail", "sid": "n_a", "path": "/inbox?from=n_c", "check": ["#navDot", ".ib-approve"], "top": True},
    ]
    out = _browser(cases)
    for name, o in out.items():
        assert o["overflow"] is False, name
    big = {"1_nav_dot_closed": [], "2_nav_dot_open": [], "3_inbox": ["#noticeRows .ib-nrow", "#msgRows .ib-mrow"],
           "4_mypage_line": ["#noticeLine"], "5_just_approved": [".ib-done-dm", ".ib-done-back"],
           "6_withdraw_confirm": ["#btnWithdrawGo", "#withdrawBox .wd-actions button:nth-child(2)"],
           "10_mypage_withdraw": [".mp-wd-go"]}
    for name, sels in big.items():
        for s in sels:
            e = out[name]["els"][s]
            assert e and e["visible"] and e["h"] >= 44, (name, s, e)
    o = out["1_nav_dot_closed"]
    assert o["els"]["#navDot"]["visible"] and o["label"] == T["menu_new"]
    assert o["els"]["#navMenuBtn"]["hit44"] is True                             # ☰ の見た目は前のまま・押せる所は 44px
    o = out["2_nav_dot_open"]
    assert o["els"]["#menuInboxDot"]["visible"] and o["els"]["#menuInbox"]["visible"] and o["els"]["#menuInbox"]["h"] >= 44
    o = out["3_inbox"]
    assert o["els"]["#noticeBox"]["visible"] and _line("connected", "n_b") in o["text"]
    assert T["message_new"] in o["text"] and ("架空のメッセージです。" * 10)[:60] + "…" in o["text"]   # 60 字で切る（今のまま）
    assert out["4_mypage_line"]["els"]["#noticeLine"]["visible"] and T["mypage_line"] in out["4_mypage_line"]["text"]
    o = out["5_just_approved"]
    assert o["focus"] == "doneHead" and N.fill(T["connected_head"], NAMES["n_d"] + " さん") in o["text"]
    assert ledger.is_connected("n_c", "n_d", db_path=db)
    o = out["6_withdraw_confirm"]
    assert o["els"]["#withdrawBox"]["visible"] and T["withdraw_text"] in o["text"]
    assert ledger.connection_state("n_e", "n_c", db_path=db) == "pending_out"     # 確認を開いただけでは取り下げない
    o = out["7_dark_dot"]
    assert o["els"]["#navDot"]["visible"] and o["dot"]["color"] == "rgb(255, 201, 77)"
    assert not out["8_no_dot"]["els"]["#navDot"]["visible"] and out["8_no_dot"]["label"] == T["menu"]
    o = out["9_dot_endpoint_fails"]
    assert not o["els"]["#navDot"]["visible"] and not o["els"]["#noticeLine"]["visible"] and o["els"]["#main"]["visible"]
    assert out["10_mypage_withdraw"]["els"][".mp-wd-box"]["visible"]
    assert ledger.connection_state("n_e", "n_c", db_path=db) == "pending_out"
    o = out["11_conversation_clears"]                                            # 行き先では、いま開いたものの点を残さない（§8-10-4）
    assert not o["els"]["#navDot"]["visible"] and o["label"] == T["menu"] and _dot("n_f") == NONE
    assert out["12_load_fails"]["els"]["#navDot"]["visible"]                    # 読み込めなかった → 残る（§8-10-3）
    assert not out["13_reopen"]["els"]["#navDot"]["visible"] and _dot("n_h") == NONE   # 開き直すと消える
    assert ("n_d", "n_a", "closed") not in _rows() and out["14_profile_clears_closed"]["els"]["#navDot"]["visible"]  # メッセージが残る
    assert ("n_a", "n_c", "request") not in _rows() and out["15_request_detail"]["els"][".ib-approve"]["visible"]
    assert [o["from"] for o in _cli("n_a").get("/api/my/offers").get_json()] == ["n_c"]   # 申請は一覧に残る


# ── 817 §3・§4・§6 受信箱の名前・メッセージの行（数を出さない）・承認した直後の画面・about の段落 ─────────────────────
def test_t817_inbox_rows_approved_screen_about(db):
    inbox = TPL("inbox.html")
    assert "インボックス" not in inbox and "{{ NOTICE_TEXT.inbox }}" in inbox and T["inbox"] == "受信箱"
    assert "<table" not in inbox and "badge-unread" not in inbox and "c.unread}" not in inbox
    msg = inbox[inbox.index("function renderMessages(convs)"):inbox.index("async function doApprove")]
    assert 'class="ib-row ib-mrow" href="${href}"' in msg and "c.unread > 0 ?" in msg and ".slice(0, 60)" in msg
    appr = inbox[inbox.index("async function doApprove"):inbox.index("function showConnected(")]
    assert "alert(`接続成立！`)" not in inbox and 'location.href = "/inbox";' not in appr
    done = inbox[inbox.index("function showConnected("):inbox.index("function escHtml")]
    assert 'tabindex="-1"' in done and '.getElementById("doneHead").focus()' in done and 'href="/inbox"' in done
    about = TPL("about.html")
    assert "AI をお使いでない方は、PoX 上でも同じ質問に答えられます。" not in about
    _register("n_a", "n_b")
    assert "other_name" not in _offer("n_a", "n_b").get_json()                  # 成立しないときは前のまま（指示書106）
    r = _offer("n_b", "n_a")
    assert r.get_json()["other_name"] == NAMES["n_a"]
    assert _offer("n_b", "n_a").get_json()["established"] is True               # 二度押しも同じ画面（成立は 1 件のまま）
    assert len(_pair_events("connection.established", "n_a", "n_b")) == 1


# ── 818 §2 1 人・1 人の相手・1 つの種類は 1 行（日時を置き換える）・申請は申請ごと・デプロイの前の申請には出さない ─────────
def test_t818_one_row_rule_and_no_backfill(db):
    with ledger._connect(db) as con:                                              # デプロイの前からある申請（お知らせの行は無い）
        con.execute("INSERT INTO connection_requests (id, from_subject, to_subject, status, created_at) "
                    "VALUES ('cr_before', 'n_a', 'n_b', 'pending', '2026-12-01T00:00:00+00:00')")
    _register("n_a", "n_b")
    assert _dot("n_b") == NONE                                                   # 急に点が出ない
    N.add_connected("n_c", "n_d", 10, at="2026-12-01T00:00:00+00:00", db_path=db)
    N.add_connected("n_c", "n_d", 20, at="2026-12-02T00:00:00+00:00", db_path=db)
    with N._connect(db) as con:
        rows = con.execute("SELECT ref, created_at FROM notices WHERE subject_id='n_c'").fetchall()
        assert [tuple(r) for r in rows] == [("20", "2026-12-02T00:00:00+00:00")]
        with pytest.raises(Exception):
            con.execute("INSERT INTO notices VALUES ('n_c', 'n_d', 'connected', '30', '2026-12-03')")
        with pytest.raises(Exception):
            con.execute("INSERT INTO notices VALUES ('n_x', 'n_y', 'connected', '20', '2026-12-03')")   # 一つの成立に一つ
    assert ledger.approve("n_b", "n_a", db_path=db, **appmod._notice_hooks("n_b", "n_a"))["established"] is True
    assert [i["text"] for i in _items("n_a")] == [_line("connected", "n_b")]      # デプロイの前の申請が、後で承認された → 知らせる


# ── 819 §2 名前は出すときに引く ─────────────────────────────────────────────────────────────────
def test_t819_names_at_display_time(db):
    _connect("n_a", "n_b")
    display_names.set_display_name("n_b", "ハルカ", db_path=db)
    assert _items("n_a")[0]["text"] == N.fill(L["connected"], "ハルカ さん")
    with N._connect(db) as con:
        assert "ハル" not in json.dumps([list(r) for r in con.execute("SELECT * FROM notices").fetchall()], ensure_ascii=False)


# ── 820 §1 点はブラウザに溜めない・本人の二つの はい／いいえ だけ・台帳を全部は読まない ─────────────────────────────
def test_t820_no_browser_storage_and_small_reads(db, monkeypatch):
    nav = TPL("_nav.html")
    seg = nav[nav.index("let _dot = null;"):nav.index("return { me, handle, loginRedirect, notices, opened,")]   # 指示書110 で足した口も後ろに並ぶ
    assert "localStorage" not in seg and "sessionStorage" not in seg and 'cache: "no-store"' in seg
    for t in ("inbox.html", "mypage.html", "profile.html", "conversation.html"):
        assert "notice_dot" not in TPL(t)                                        # 聞くのはナビの 1 か所だけ
    _connect("n_a", "n_b")
    called = []
    real = le.get_events
    monkeypatch.setattr(le, "get_events", lambda *a, **k: called.append(k.get("type_")) or real(*a, **k))
    _dot("n_a")
    _items("n_a")
    assert called == []                                                          # 台帳の一覧を読まない（印の出来事より後だけを引く）
    src = open(os.path.join(ROOT, "src", "notices.py"), encoding="utf-8").read()
    assert "WHERE seq > %s AND type IN" in src
    assert "ledger_events" not in src.split("def add_request")[1].split("def _pair_moved_after")[0]   # 台帳に書かない
