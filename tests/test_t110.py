"""指示書110 — 失敗したときの画面（テスト 821〜837）。架空の人だけ。費用 0（AI は動かさない）。

確定（v4 の下書き）は Postgres が要るので、test_t61 と同じく is_postgres を真にし、受付（_ingest_v4_from_flat）と
文ごとのジョブ（_v5_sentence_job）を置き換える。台帳・下書き・ハンドル・成立の根拠は本物のまま。
Postgres の同時の確定（823 の後半）は、POX_TEST_PG_DSN があるときだけ（tests/t110_pg.py を別のプロセスで動かす）。
本物のブラウザ（831〜837）は、playwright（node）があるときだけ（CI では飛ぶ）。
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")]

import pytest  # noqa: E402

import app as appmod  # noqa: E402
import display_names  # noqa: E402
import drafts  # noqa: E402
import explanation_store as XS  # noqa: E402
import failure_text as FT  # noqa: E402
import handles  # noqa: E402
import jst_date  # noqa: E402
import ledger  # noqa: E402
import ledger_events as le  # noqa: E402
import messages  # noqa: E402
import notices as N  # noqa: E402
import subject_ledger as SL  # noqa: E402
from test_t61_resonance_gate import _doc  # noqa: E402
from test_t65b2_two_layer import world2  # noqa: E402,F401
from test_t68_screens import _offer as _x_offer, xs  # noqa: E402,F401

TPL = lambda name: open(os.path.join(ROOT, "templates", name), encoding="utf-8").read()  # noqa: E731
T = FT.TEXT
NAMES = {"f_a": "アオイ", "f_b": "ハル", "f_c": "ミナト", "f_d": "ソラ", "f_e": "ユキ", "f_f": "カイ", "f_g": "リン",
         "f_h": "トワ", "f_i": "ナギ", "f_j": "ヒナ", "f_k": "ルイ", "f_l": "サク"}
# 書いた文（架空）。端末・URL・ログに残らないことを確かめる（§8-12）
SECRET_MSG, SECRET_SUPP, SECRET_OFFER = "架空の書いた文・ざくろ", "架空の見送りの補足・あんず", "架空の申し出の文・びわ"
SECRET_JSON_WORD = "架空の向かう先・いちじく"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("POX_DEBUG", raising=False)
    monkeypatch.delenv("POX_EXPLANATION", raising=False)
    monkeypatch.delenv("POX_EXPLANATION_ALLOWLIST", raising=False)
    appmod.DB = os.path.join(tempfile.mkdtemp(), "t110.db")
    appmod.app.config["TESTING"] = True
    _people(NAMES)
    return appmod.DB


@pytest.fixture
def v4(db, monkeypatch):
    """確定（v4）の道：Postgres の確かめと、外の計算だけを置き換える（test_t61 と同じ）。"""
    monkeypatch.setattr(appmod, "is_postgres", lambda: True)
    monkeypatch.setattr(appmod, "_v5_sentence_job", lambda *a, **k: None)
    monkeypatch.setattr(appmod, "_ingest_v4_from_flat",
                        lambda flat, profile_id=None, publish_ledger=True:
                        (profile_id, {"necessity_text": flat.get("necessity_text")}, False))
    return db


def _people(names):
    """架空の人：表示名・公開のプロフィール・いまのポリシーへの同意。登録（profile.structured）はしない。"""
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
        SL.publish_profile_structured(s, {"will_text": f"{s} の架空の意志"}, actor=s, db_path=appmod.DB)


def _offer(frm, to, **body):
    return _cli(frm).post("/approve", json={"to_id": to, **body})


def _connect(a, b, register=True):
    if register:
        _register(a, b)
    assert _offer(a, b).status_code == 200
    r = _offer(b, a)
    assert r.get_json()["established"] is True
    return r


def _count(type_, actor=None):
    return len(le.get_events(type_=type_, actor=actor, db_path=appmod.DB))


def _msgs(a, b):
    return messages.get_conversation(a, b, db_path=appmod.DB)


def _send(frm, to, body, key=None):
    j = {"from_id": frm, "to_id": to, "body": body}
    if key is not None:
        j["client_key"] = key
    return _cli(frm).post("/messages", json=j)


def _v5doc(word="架空の向かう先"):
    d = _doc(id=f"fic_{abs(hash(word)) % 10**6}")
    d["purposes"][0]["向かう先"] = f"{word}を実現したい。"
    return d


def _draft(sid, doc):
    r = _cli(sid).post("/v4/drafts", json={"raw_text": json.dumps(doc, ensure_ascii=False)})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["draft_id"]


def _confirm(sid, draft_id, handle):
    return _cli(sid).post(f"/v4/drafts/{draft_id}/confirm", json={"handle": handle, "privacy_policy_agreed": True})


def _structured(sid):
    return len([e for e in le.get_events(type_="profile.structured", actor=sid, db_path=appmod.DB)
                if (e.get("payload") or {}).get("subject_id") == sid])


# ── 821 §8-2 メッセージ：同じ鍵の押し直しは 1 通・わざと 2 回は 2 通・鍵が無くても送れる・ほかの人の同じ鍵は混ざらない ──────
def test_t821_message_key_retry_is_one(db):
    _connect("f_a", "f_b")
    _connect("f_c", "f_b")
    r1 = _send("f_a", "f_b", SECRET_MSG, key="k_retry_000001")
    r2 = _send("f_a", "f_b", SECRET_MSG, key="k_retry_000001")                   # 返事が届かずに押し直した
    assert r1.status_code == 201 and r2.status_code == 200 and r2.get_json()["replay"] is True
    assert r2.get_json()["id"] == r1.get_json()["id"] and len(_msgs("f_a", "f_b")) == 1
    assert _send("f_a", "f_b", SECRET_MSG, key="k_second_00001").status_code == 201   # わざと同じ文をもう一度：鍵が違う
    assert len(_msgs("f_a", "f_b")) == 2
    assert _send("f_a", "f_b", "鍵の無い送り方").status_code == 201                  # 鍵が無くても送れる（前の画面・ほかの道）
    assert _send("f_a", "f_b", "鍵の無い送り方").status_code == 201                  # 鍵が無ければ、いまのまま 2 通
    assert len(_msgs("f_a", "f_b")) == 4
    r3 = _send("f_c", "f_b", "ほかの人の文", key="k_retry_000001")                   # ほかの人の同じ鍵は、別のメッセージ
    assert r3.status_code == 201 and r3.get_json()["id"] != r1.get_json()["id"] and len(_msgs("f_c", "f_b")) == 1
    assert _send("f_a", "f_b", "x", key="短い").status_code == 400                   # 鍵の形が違う
    assert _send("f_a", "f_b", "x", key="k/../bad_key").status_code == 400
    r4 = _send("f_a", "f_c", "宛先を変えた", key="k_retry_000001")                   # 同じ鍵でほかの宛先：返さない・書かない
    assert r4.status_code == 409 and SECRET_MSG not in r4.get_data(as_text=True) and _msgs("f_a", "f_c") == []


# ── 822 §4 接続が終わった後の押し直し：前のメッセージがあれば成功／新しい鍵は今のまま断る・同時の同じ鍵は 1 通 ─────────
def test_t822_message_retry_after_close_and_concurrent(db):
    _connect("f_a", "f_b")
    r1 = _send("f_a", "f_b", SECRET_MSG, key="k_close_000001")
    assert r1.status_code == 201
    assert _cli("f_b").post("/api/connections/close", json={"to_id": "f_a"}).get_json()["closed"] is True
    r2 = _send("f_a", "f_b", SECRET_MSG, key="k_close_000001")
    assert r2.status_code == 200 and r2.get_json()["id"] == r1.get_json()["id"]
    r3 = _send("f_a", "f_b", "終わった後の新しい文", key="k_close_000002")
    assert r3.status_code == 403 and r3.get_json()["error"] == "closed"
    assert len(_msgs("f_a", "f_b")) == 1
    # 同じ鍵が同時に来ても 1 通（DB の一意の決まり。後のものは書かずに前のものを返す）
    _connect("f_c", "f_d")
    codes, ids = [], []
    barrier = threading.Barrier(6)

    def go():
        barrier.wait()
        r = _send("f_c", "f_d", "同時の文", key="k_same_time_01")
        codes.append(r.status_code)
        ids.append(r.get_json()["id"])
    ths = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert sorted(codes).count(201) == 1 and len(set(ids)) == 1 and len(_msgs("f_c", "f_d")) == 1
    with messages._connect(appmod.DB) as con:                                       # 一意の決まりが表にある
        assert con.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='messages_client_key'").fetchone()[0] == 1


# ── 823 §8-3 確定を 2 回・同時に：profile.structured は 1 つ。2 回目は何も書かずに「確定しました」──────────────────────
def test_t823_confirm_twice_and_concurrent(v4):
    db = v4
    d1 = _draft("f_a", _v5doc("一回目"))
    r1 = _confirm("f_a", d1, "fic_aoi")
    assert r1.status_code == 202 and r1.get_json()["confirmed"] is True and r1.get_json()["handle"] == "fic_aoi"
    before = {t: _count(t) for t in ("profile.structured", "necessity.published", "terms.accepted")}
    r2 = _confirm("f_a", d1, "fic_aoi")                                            # 返事が届かずに押し直した
    assert r2.status_code == 202 and r2.get_json()["confirmed"] is True and r2.get_json()["already_confirmed"] is True
    assert r2.get_json()["handle"] == "fic_aoi" and r2.get_json()["handle_lost"] is False
    assert {t: _count(t) for t in before} == before and _structured("f_a") == 1
    # 二つが同時に来ても 1 回だけ効く
    d2 = _draft("f_b", _v5doc("同時"))
    codes = []
    barrier = threading.Barrier(4)

    def go():
        barrier.wait()
        codes.append(_confirm("f_b", d2, "fic_haru").get_json())
    ths = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert all(c["confirmed"] is True for c in codes) and sum(1 for c in codes if not c.get("already_confirmed")) == 1
    assert _structured("f_b") == 1 and handles.get_handle("f_b", db_path=db) == "fic_haru"
    nec_a = len([e for e in le.get_events(type_="necessity.published", actor="f_a", db_path=db)])
    nec_b = len([e for e in le.get_events(type_="necessity.published", actor="f_b", db_path=db)])
    assert nec_a == nec_b                                                          # 同時でも、1 回の確定と同じ数
    # ほかの人の確定は待たない（人ごとの鍵）：f_z の鍵を持ったまま、f_c は確定できる
    d3 = _draft("f_c", _v5doc("ほかの人"))
    with drafts.confirm_lock("f_z", db_path=db):
        assert _confirm("f_c", d3, "fic_minato").status_code == 202
    # 鍵の中で読み直す。Postgres の鍵は 823 の後半（t110_pg）
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    body = src[src.index("def confirm_draft("):src.index("def _confirm_already(")]
    assert body.index("with drafts.confirm_lock(") < body.index('if d["status"] == "confirmed":')


def test_t823_pg_concurrent_confirm():
    dsn = os.environ.get("POX_TEST_PG_DSN")
    if not dsn:
        pytest.skip("POX_TEST_PG_DSN が無い（Postgres の同時の確定は手元で）")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "t110_pg.py")], capture_output=True, text=True,
                       timeout=300, env={**os.environ, "DATABASE_URL": dsn})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PG-OK" in r.stdout


# ── 824 §3 途中で止まった確定は、次の確定で残りを終える（二重に書かない）─────────────────────────────────────────
def test_t824_stopped_confirm_is_finished(v4, monkeypatch):
    db = v4
    once = _draft("f_c", _v5doc("ふつう"))                                          # 比べるための、ふつうの 1 回
    assert _confirm("f_c", once, "fic_minato").status_code == 202
    normal = len(le.get_events(type_="necessity.published", actor="f_c", db_path=db))
    d = _draft("f_d", _v5doc("止まる"))
    keep = drafts.set_status

    def stop(*a, **k):
        raise RuntimeError("架空の停止")                                           # 台帳に書いた後・下書きを確定にする前に止まる
    monkeypatch.setattr(drafts, "set_status", stop)
    with pytest.raises(RuntimeError):
        _confirm("f_d", d, "fic_sora")
    assert drafts.get_draft(d, db_path=db)["status"] != "confirmed" and _structured("f_d") == 1
    monkeypatch.setattr(drafts, "set_status", keep)
    r = _confirm("f_d", d, "fic_sora")                                             # 次の確定
    j = r.get_json()
    assert r.status_code == 202 and j["confirmed"] is True and not j.get("already_confirmed")
    assert j["unchanged"] is False and j["history_added"] is True                 # 止まる前に履歴に足されている
    assert drafts.get_draft(d, db_path=db)["status"] == "confirmed" and handles.get_handle("f_d", db_path=db) == "fic_sora"
    assert _structured("f_d") == 1 and len(le.get_events(type_="necessity.published", actor="f_d", db_path=db)) == normal
    assert _confirm("f_d", d, "fic_sora").get_json()["already_confirmed"] is True


# ── 825 §8-4 ハンドルが使われていた：欄の横に理由・画面はそのまま・直して確定／確定の途中で取られた：付いていないと伝える ──
def test_t825_handle_taken_and_lost(v4, monkeypatch):
    db = v4
    assert _confirm("f_e", _draft("f_e", _v5doc("先の人")), "fic_taken").status_code == 202
    d = _draft("f_f", _v5doc("後の人"))
    r = _confirm("f_f", d, "fic_taken")
    assert r.status_code == 409 and r.get_json()["field"] == "handle" and r.get_json()["error"].startswith("ハンドル:")
    assert drafts.get_draft(d, db_path=db)["status"] != "confirmed" and _structured("f_f") == 0   # 何も書かない
    assert _confirm("f_f", d, "fic_kai").status_code == 202 and handles.get_handle("f_f", db_path=db) == "fic_kai"
    # 確かめた後・書く前に取られた（ここでは書き込みで断られるようにする）
    d2 = _draft("f_g", _v5doc("取られる"))

    def taken(*a, **k):
        raise handles.HandleTaken("架空")
    monkeypatch.setattr(handles, "set_handle", taken)
    j = _confirm("f_g", d2, "fic_rin").get_json()
    assert j["confirmed"] is True and j["handle"] is None and j["handle_lost"] is True
    j2 = _confirm("f_g", d2, "fic_rin").get_json()                                 # 押し直しても、付いていないと伝える
    assert j2["already_confirmed"] is True and j2["handle_lost"] is True
    reg = TPL("register.html")
    assert "data.handle_lost" in reg and "PoX.T.confirm_handle_lost" in reg
    assert T["confirm_handle_lost"] == "ハンドルは、ほかの人が先に使ったため、付いていません。マイページで決めてください。"
    seg = reg[reg.index("async function confirmDraft("):]
    assert 'data.field === "handle"' in seg and "hNote.textContent" in seg and "hi.focus()" in seg
    assert "alert(" not in seg and "PoX.T.confirm_unknown" in seg


# ── 826 §8-5 見送り：2 回目は成功・受けないのやり直しが効く・補足は 1 つ・取り下げられた・もうつながっている ──────────
def test_t826_decline_retry(db, monkeypatch):
    monkeypatch.setenv("POX_EXPLANATION", "on")                                     # 補足を届ける（説明の機能が入っているとき）
    _register("f_a", "f_b", "f_c", "f_d")
    assert _offer("f_a", "f_b").status_code == 200
    seen = _cli("f_a").get("/api/connections/state?with=f_b").get_json()
    dec = lambda block=False: _cli("f_b").post("/api/connections/decline",                       # noqa: E731
                                               json={"to_id": "f_a", "supplement": SECRET_SUPP, "block": block})
    assert dec().get_json() == {"declined": True}
    r2 = dec()                                                                     # 返事が届かずに押し直した
    assert r2.status_code == 200 and r2.get_json() == {"declined": True, "already": True}
    r3 = dec(block=True)                                                           # 「今後は受けない」に印を入れて押し直した
    assert r3.status_code == 200 and ledger.restricted_pair("f_a", "f_b", db_path=db)
    with XS._connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM explanation_supplements WHERE kind='decline'").fetchone()[0] == 1
    # 見送られた人の返事は、受けないの有無で変わらない（指示書109 §5。この押し直しも相手には届かない）
    after = _cli("f_a").get("/api/connections/state?with=f_b").get_json()
    assert {k: after[k] for k in ("state",)} == {"state": "declined" if seen["state"] == "requested" else after["state"]}
    assert "blocking" not in after or after["blocking"] is False
    # 取り下げられた申請
    assert _offer("f_c", "f_b").status_code == 200
    assert _cli("f_c").post("/api/connections/withdraw", json={"to_id": "f_b"}).get_json()["withdrawn"] is True
    g = _cli("f_b").post("/api/connections/decline", json={"to_id": "f_c"})
    assert g.status_code == 404 and g.get_json() == {"error": "gone", "message": T["decline_gone"]}
    # もうつながっている
    _connect("f_d", "f_b", register=False)
    c = _cli("f_b").post("/api/connections/decline", json={"to_id": "f_d"})
    assert c.status_code == 409 and c.get_json() == {"error": "connected", "message": T["decline_connected"]}
    assert T["decline_gone"] == "この申請は、取り下げられたか、もう終わっています。" and T["back_inbox"] == "受信箱に戻る"
    assert T["decline_connected"] == "もうつながっています。"


# ── 827 §8-6 承認の押し直し：成立は 1 回・二度目も「つながりました」の画面に要るものを返す ─────────────────────────
def test_t827_approve_retry_one_establishment(db):
    _register("f_a", "f_b")
    assert _offer("f_a", "f_b").get_json()["established"] is False
    r1, r2 = _offer("f_b", "f_a"), _offer("f_b", "f_a")
    assert r1.get_json()["established"] is True and r2.status_code == 200 and r2.get_json()["established"] is True
    assert r2.get_json()["other_name"] == NAMES["f_a"] and _count("connection.established") == 1
    inbox = TPL("inbox.html")
    seg = inbox[inbox.index("async function doApprove("):inbox.index("/* 指示書107 §4: 承認して成立したときだけ")]
    assert "showConnected(data.other_name" in seg and "PoX.T.approve_unknown" in seg and "alert(" not in seg
    assert T["approve_unknown"] == "つながったか分かりません。もう一度押してください。"


# ── 828 §8-10 日付は日本の時刻：0〜9 時の出来事が 1 日早く出ない（サーバーの部品）──────────────────────────────────
def test_t828_jst_dates_server(db):
    assert jst_date.month_day("2026-12-29T16:30:00.000Z") == "12月30日"
    assert jst_date.month_day("2026-12-29T14:59:59+00:00") == "12月29日"
    assert jst_date.month_day("2026-12-29T15:00:00") == "12月30日"                  # 時差の無い時刻は UTC と見る
    assert jst_date.month_day("") == "" and jst_date.month_day("読めない") == ""
    assert appmod._month_day("2026-12-31T23:10:00Z") == "1月1日"
    for name, needle in (("inbox.html", "return PoX.jstMd(at);"), ("mypage.html", "PoX.jstYmd(j.established_at)"),
                         ("mypage.html", "PoX.jstYmd(j.closed_at)"), ("_trajectory.html", 'timeZone: "Asia/Tokyo"')):
        assert needle in TPL(name), (name, needle)
    nav = TPL("_nav.html")
    assert 'timeZone: "Asia/Tokyo"' in nav and "function jstMd(at)" in nav


# ── 829 §1〜§6 の文は 1 か所（src/failure_text.py）。画面はそこから読む・小窓は使わない ─────────────────────────────
def test_t829_texts_in_one_place_and_no_popups(db):
    assert T["reg_gate_head"] == "貼り付けるのは、ログインの後です。"
    assert T["reg_gate_text"] == "AI との対話は、先に始められます。できた文は、ログインしてから、この画面に貼ってください。"
    assert T["reg_gate_login"] == "ログイン / 新規登録"
    assert T["expired_head"] == "ログインが切れました。書いた文は、この画面に残っています。"
    assert T["expired_text"] == "別のタブでログインしてから、ここに戻って、もう一度押してください。念のため、先に文を写しておくと安心です。"
    assert T["expired_login"] == "別のタブでログインする"
    assert T["login_check_failed"] == "通信できませんでした。書いた文は残っています。もう一度押してください。"
    assert T["confirm_unknown"] == "確定できたか分かりません。もう一度［確定する］を押してください。二重には登録されません。"
    assert T["msg_unknown"] == "送れたか分かりません。もう一度押してください。同じ文が二重に届くことはありません。"
    assert T["decline_unknown"] == "見送れたか分かりません。もう一度押してください。"
    assert T["withdraw_unknown"] == "取り下げられたか分かりません。画面を読み直して、確かめてください。"
    assert T["state_failed"] == "読み込めませんでした。" and T["state_retry"] == "もう一度読み込む"
    assert T["join_unknown"] == "申請できたか分かりません。画面を読み直して、確かめてください。"
    assert T["msg_sending"] == "送信中"
    nav = TPL("_nav.html")
    assert "const FT = {{ FAIL_TEXT|tojson }};" in nav
    html = _cli("f_a").get("/register").get_data(as_text=True)
    assert json.dumps(T["expired_head"])[1:-1] in html                             # 画面に渡っている（テンプレートには書かない）
    for name in ("register.html", "conversation.html", "inbox.html", "profile.html", "mypage.html", "community.html",
                 "_explanation.html"):
        t = TPL(name)
        for v in T.values():
            if len(v) > 8:
                assert v not in t, (name, v)                                       # 文はテンプレートに直書きしない
    # 直した所に小窓は残っていない
    inbox = TPL("inbox.html")
    for fn in ("async function doDecline(", "async function doApprove("):
        seg = inbox[inbox.index(fn):inbox.index("\n}\n", inbox.index(fn))]
        assert "alert(" not in seg, fn
    conv = TPL("conversation.html")
    seg = conv[conv.index("async function sendMsg("):conv.index("\n}\n", conv.index("async function sendMsg("))]
    assert "alert(" not in seg and "エラー: " not in seg


# ── 830 §8-12 書いた文を端末・URL・ログに残さない（画面のコード）───────────────────────────────────────────────
def test_t830_text_not_kept_in_code(db):
    for name in ("register.html", "conversation.html", "inbox.html", "profile.html", "_explanation.html", "_nav.html"):
        t = TPL(name)
        for m in re.finditer(r"(localStorage|sessionStorage)\.setItem\(([^)]*)\)", t):
            assert m.group(2).startswith('"pox_my_id"') or m.group(2).startswith('"pox_theme"'), (name, m.group(0))
        assert "console.log" not in t, name
    nav = TPL("_nav.html")
    seg = nav[nav.index("function expired(box)"):nav.index("async function beforeSend(")]
    assert "location.pathname + location.search" in seg and "value" not in seg     # ログインの口には場所だけ
    # サーバーは鍵の形だけ見る・文を記録に書かない
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    seg = src[src.index("def post_message("):src.index("# ── 表示名の解決")]
    assert "logger" not in seg


def _browser(cases, tz=None):
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("playwright（node）が無い環境")
    import test_t106 as P
    for c in cases:
        for k in ("sid",):
            if k in c:
                c["cookie"] = P._cookie(c.pop(k)) if c[k] else None
        for s in c.get("steps", []):
            if "as" in s:
                s["cookie"] = P._cookie(s.pop("as")) if s["as"] else None
            if "api" in s and "api_as" in s:
                s["api"]["cookie"] = P._cookie(s.pop("api_as"))
    with P._live_server() as base:
        inp = {"base": base, "cookie_name": appmod.app.config["SESSION_COOKIE_NAME"], "cases": cases,
               "shots": os.environ.get("T110_SHOTS") or ""}
        r = subprocess.run(["node", os.path.join(ROOT, "tests", "t110_browser.js")], input=json.dumps(inp),
                           capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout)


def _no_secret(rec, *secrets):
    """端末（localStorage・sessionStorage）・URL・ブラウザのログに、書いた文が無い（§8-12）。"""
    for s in secrets:
        for snap in rec["snaps"].values():
            assert s not in snap["storage"] and s not in snap["url"]
        assert not any(s in u for u in rec["urls"]) and not any(s in m for m in rec["console"])
        assert not any(s in u for u in rec["popups"])
    assert rec["dialogs"] == 0                                                     # ブラウザの小窓は出さない


def _seen(snap, sel, text=None):
    e = snap["els"][sel]
    assert e and e["visible"], (sel, e)
    if text is not None:
        assert text in e["text"], (sel, e["text"][:200])
    return e


def _good(snap, *sels):
    """見える・幅 390px からはみ出さない・押せる所は 44px（§8-13）。"""
    assert snap["overflow"] is False
    for s in sels:
        e = _seen(snap, s)
        assert e["h"] >= 44 and e["hit44"], (s, e)
        assert e["right"] <= 390, (s, e)


def _seed_browser(db):
    _register("f_a", "f_b", "f_c", "f_d", "f_e", "f_h", "f_i", "f_j", "f_k")
    _connect("f_a", "f_b", register=False)                                         # 会話
    _offer("f_c", "f_d", message=SECRET_OFFER)                                     # f_d に届いた申請（見送り）
    _offer("f_e", "f_d")                                                           # f_d に届いた申請（承認）
    _offer("f_h", "f_i")                                                           # f_h → f_i（取り下げ・プロフィール）
    _offer("f_j", "f_i")                                                           # f_j → f_i（取り下げ・マイページ）
    _offer("f_k", "f_d")                                                           # f_d に届いた申請（取り下げられる）
    _offer("f_b", "f_d")                                                           # f_d に届いた申請（見送り・届かない）
    _offer("f_a", "f_d")                                                           # f_d に届いた申請（ログインが切れる）
    _offer("f_h", "f_d")                                                           # f_d に届いた申請（承認・届かない）
    _offer("f_k", "f_i")                                                           # f_k → f_i（取り下げ・マイページ・届かない）


# ── 831 §8-1・§8-7 ログイン前の登録：貼る欄は無い・プロンプトは写せる・ログインの後に貼る欄 ────────────────────────
# ── 832 §8-1・§8-8・§8-9 ログインが切れた・別の人・確かめに失敗：書いた文は残る・送らない・飛ばない ────────────────
# ── 833 §8-1・§8-3・§8-4 確定：返事が届かない／届かなかった・ハンドルが使われていた ──────────────────────────────
def test_t831_833_browser_register(v4, caplog):
    db = v4
    caplog.set_level(logging.INFO)
    assert _confirm("f_l", _draft("f_l", _v5doc("ハンドルの先の人")), "fic_taken").status_code == 202
    raw = json.dumps(_v5doc(SECRET_JSON_WORD), ensure_ascii=False)
    raw2 = json.dumps(_v5doc(SECRET_JSON_WORD + "2"), ensure_ascii=False)
    els_gate = ["#regGate", "#regGateLogin", "#promptA", "#regPaste"]
    cases = [
        {"name": "out", "sid": None, "path": "/register",
         "steps": [{"snap": "gate", "els": els_gate + [".copy-btn"]}, {"shot": "1_register_logged_out", "at": "#regGate"},
                   {"click": "#regGateLogin"}, {"snap": "after"}]},
        {"name": "out_dark", "sid": None, "path": "/register", "dark": True, "steps": [{"snap": "gate", "els": els_gate}]},
        {"name": "in", "sid": "f_g", "path": "/register", "steps": [{"snap": "in", "els": ["#regPaste", "#regGate", "#seekerJson"]}]},
        {"name": "expired", "sid": "f_g", "path": "/register",
         "steps": [{"fill": "#seekerJson", "text": raw}, {"check": "#policyAgree"}, {"cookie": None},
                   {"click": "#regPaste button.submit-btn"}, {"snap": "lost", "els": ["#regFail", "#regFail .pox-relogin"],
                                                                  "values": ["#seekerJson"]},
                   {"shot": "2_login_expired", "at": "#regFail"},
                   {"as": "f_f"}, {"click": "#regPaste button.submit-btn"},                    # 別の人でログインした
                   {"snap": "other", "els": ["#regFail"], "values": ["#seekerJson"]},
                   {"as": "f_g"}, {"route": "/api/me", "mode": "down"},                           # 確かめに失敗
                   {"click": "#regPaste button.submit-btn"}, {"snap": "unknown", "els": ["#regFail"], "values": ["#seekerJson"]},
                   {"unroute": "/api/me"}, {"click": "#regPaste button.submit-btn", "wait": 800},   # 戻ってきた
                   {"snap": "sent", "els": ["#confirmBtn"]}]},
        {"name": "expired_dark", "sid": "f_g", "path": "/register", "dark": True,
         "steps": [{"fill": "#seekerJson", "text": raw}, {"check": "#policyAgree"}, {"cookie": None},
                   {"click": "#regPaste button.submit-btn"}, {"snap": "lost", "els": ["#regFail", "#regFail .pox-relogin"]}]},
        {"name": "confirm", "sid": "f_h", "path": "/register",
         "steps": [{"fill": "#seekerJson", "text": raw2}, {"check": "#policyAgree"},
                   {"click": "#regPaste button.submit-btn", "wait": 800}, {"fill": "#handleInput", "text": "fic_taken"},
                   {"click": "#confirmBtn", "wait": 600},
                   {"snap": "taken", "els": ["#handleTakenNote", "#confirmBtn", "#handleInput"], "values": ["#handleInput"]},
                   {"shot": "3_handle_taken", "at": "#handleInput"},
                   {"fill": "#handleInput", "text": "fic_towa"},
                   {"route": "/confirm", "mode": "lost"}, {"click": "#confirmBtn", "wait": 600},       # 届いたが返事が失われた
                   {"snap": "lost", "els": ["#confirmFail", "#confirmBtn"]},
                   {"unroute": "/confirm"}, {"click": "#confirmBtn", "wait": 600}, {"snap": "done", "els": ["#msg"]}]},
        {"name": "confirm_down", "sid": "f_i", "path": "/register",
         "steps": [{"fill": "#seekerJson", "text": json.dumps(_v5doc("届かない"), ensure_ascii=False)}, {"check": "#policyAgree"},
                   {"click": "#regPaste button.submit-btn", "wait": 800}, {"fill": "#handleInput", "text": "fic_nagi"},
                   {"route": "/confirm", "mode": "down"}, {"click": "#confirmBtn", "wait": 600},       # 届かなかった
                   {"snap": "down", "els": ["#confirmFail", "#confirmBtn"]},
                   {"unroute": "/confirm"}, {"click": "#confirmBtn", "wait": 600}, {"snap": "done", "els": ["#msg"]}]},
    ]
    out = _browser(cases)
    g = out["out"]["snaps"]["gate"]
    _seen(g, "#regGate", T["reg_gate_head"])
    assert T["reg_gate_text"] in g["els"]["#regGate"]["text"] and g["els"]["#regPaste"]["visible"] is False
    _seen(g, "#promptA")
    _good(g, "#regGateLogin")
    _seen(g, ".copy-btn")                                                          # プロンプトは写せる（前からのボタン）
    assert "/login?next=%2Fregister" in out["out"]["snaps"]["after"]["url"]        # ログインの後、この画面に戻る
    _good(out["out_dark"]["snaps"]["gate"], "#regGateLogin")
    i = out["in"]["snaps"]["in"]
    assert i["els"]["#regGate"]["visible"] is False and _seen(i, "#regPaste") and _seen(i, "#seekerJson")
    e = out["expired"]["snaps"]
    _seen(e["lost"], "#regFail", T["expired_head"])
    assert T["expired_text"] in e["lost"]["els"]["#regFail"]["text"] and e["lost"]["values"]["#seekerJson"] == raw
    a = _seen(e["lost"], "#regFail .pox-relogin")
    assert a["href"] == "/login?next=%2Fregister" and a["target"] == "_blank" and "/login" not in e["lost"]["url"]
    _good(e["lost"], "#regFail .pox-relogin")
    _seen(e["other"], "#regFail", T["other_account"])
    assert e["other"]["values"]["#seekerJson"] == raw
    _seen(e["unknown"], "#regFail", T["login_check_failed"])
    assert e["unknown"]["values"]["#seekerJson"] == raw and "/login" not in e["unknown"]["url"]
    _seen(e["sent"], "#confirmBtn")                                                # 戻ってきたら、そのまま進める
    assert e["lost"]["els"]["#regFail"]["role"] == "alert"
    _good(out["expired_dark"]["snaps"]["lost"], "#regFail .pox-relogin")
    # 別の人のときは送っていない（f_f の下書きは無い）・送ったのは本人の 1 つ
    with drafts.get_connection(db) as con:
        assert con.execute("SELECT COUNT(*) FROM declaration_drafts WHERE subject_id='f_f'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM declaration_drafts WHERE subject_id='f_g'").fetchone()[0] == 1
    c = out["confirm"]["snaps"]
    _seen(c["taken"], "#handleTakenNote", "使われています")                        # 欄のすぐ下に理由
    _seen(c["taken"], "#confirmBtn")
    assert c["taken"]["values"]["#handleInput"] == "fic_taken" and c["taken"]["focus"] == "handleInput"
    _seen(c["lost"], "#confirmFail", T["confirm_unknown"])
    _good(c["lost"], "#confirmBtn")
    _seen(c["done"], "#msg", "確定しました")
    assert _structured("f_h") == 1 and handles.get_handle("f_h", db_path=db) == "fic_towa"
    d = out["confirm_down"]["snaps"]
    _seen(d["down"], "#confirmFail", T["confirm_unknown"])
    _seen(d["done"], "#msg", "確定しました")
    assert _structured("f_i") == 1
    for rec in out.values():
        _no_secret(rec, SECRET_JSON_WORD)
    assert SECRET_JSON_WORD not in caplog.text


# ── 834 §8-1・§8-2 メッセージ：返事が届かない／届かなかった・Enter を続けて押す・ログインが切れた ─────────────────────
def test_t834_browser_message(db, caplog):
    caplog.set_level(logging.INFO)
    _seed_browser(db)
    conv = "/conversation?me=f_a&with=f_b"
    cases = [
        {"name": "lost", "sid": "f_a", "path": conv,
         "steps": [{"fill": "#msgInput", "text": SECRET_MSG}, {"route": "/messages", "mode": "lost", "method": "POST"},
                   {"click": "#sendBtn", "wait": 500}, {"snap": "fail", "els": ["#sendFail", "#sendBtn"], "values": ["#msgInput"]},
                   {"shot": "4_message_failed", "at": "#sendFail"},
                   {"unroute": "/messages"}, {"click": "#sendBtn", "wait": 800}, {"snap": "done", "els": ["#sendFail"],
                                                                                   "values": ["#msgInput"]}]},
        {"name": "down", "sid": "f_a", "path": conv,
         "steps": [{"fill": "#msgInput", "text": SECRET_MSG + "2"}, {"route": "/messages", "mode": "down", "method": "POST"},
                   {"click": "#sendBtn", "wait": 500}, {"snap": "fail", "els": ["#sendFail"], "values": ["#msgInput"]},
                   {"unroute": "/messages"}, {"click": "#sendBtn", "wait": 800}, {"snap": "done", "values": ["#msgInput"]}]},
        {"name": "enter", "sid": "f_a", "path": conv,
         "steps": [{"fill": "#msgInput", "text": SECRET_MSG + "3"}, {"route": "/messages", "mode": "slow", "method": "POST", "times": 5},
                   {"press": "#msgInput", "key": "Enter", "wait": 50}, {"snap": "sending", "els": ["#sendBtn"]},
                   {"press": "#msgInput", "key": "Enter", "wait": 50}, {"click": "#sendBtn", "force": True, "wait": 1500}]},
        {"name": "expired", "sid": "f_a", "path": conv,
         "steps": [{"fill": "#msgInput", "text": SECRET_MSG + "4"}, {"cookie": None}, {"click": "#sendBtn", "wait": 500},
                   {"snap": "lost", "els": ["#sendFail", "#sendFail .pox-relogin"], "values": ["#msgInput"]},
                   {"as": "f_a"}, {"click": "#sendBtn", "wait": 800}, {"snap": "done", "values": ["#msgInput"]}]},
        {"name": "dark", "sid": "f_a", "path": conv, "dark": True,
         "steps": [{"fill": "#msgInput", "text": "暗い色"}, {"route": "/messages", "mode": "down", "method": "POST"},
                   {"click": "#sendBtn", "wait": 500}, {"snap": "fail", "els": ["#sendFail", "#sendBtn"]}]},
    ]
    out = _browser(cases)
    bodies = [m["body"] for m in _msgs("f_a", "f_b")]
    assert bodies.count(SECRET_MSG) == 1 and bodies.count(SECRET_MSG + "2") == 1     # 押し直しても 1 通
    assert bodies.count(SECRET_MSG + "3") == 1 and bodies.count(SECRET_MSG + "4") == 1 and "暗い色" not in bodies
    f = out["lost"]["snaps"]
    _seen(f["fail"], "#sendFail", T["msg_unknown"])
    assert f["fail"]["values"]["#msgInput"] == SECRET_MSG and f["fail"]["els"]["#sendFail"]["role"] == "alert"
    _good(f["fail"], "#sendBtn")
    assert f["done"]["values"]["#msgInput"] == "" and f["done"]["els"]["#sendFail"]["visible"] is False
    _seen(out["down"]["snaps"]["fail"], "#sendFail", T["msg_unknown"])
    assert out["down"]["snaps"]["fail"]["values"]["#msgInput"] == SECRET_MSG + "2"
    s = out["enter"]["snaps"]["sending"]["els"]["#sendBtn"]
    assert s["disabled"] is True and T["msg_sending"] in s["text"]
    x = out["expired"]["snaps"]
    _seen(x["lost"], "#sendFail", T["expired_head"])
    assert x["lost"]["values"]["#msgInput"] == SECRET_MSG + "4" and "/login" not in x["lost"]["url"]
    _good(x["lost"], "#sendFail .pox-relogin")
    assert x["done"]["values"]["#msgInput"] == ""
    _seen(out["dark"]["snaps"]["fail"], "#sendFail", T["msg_unknown"])
    for rec in out.values():
        _no_secret(rec, SECRET_MSG)
    assert SECRET_MSG not in caplog.text


# ── 835 §8-1・§8-5・§8-6 受信箱：見送り・承認の返事が届かない／届かなかった・取り下げられた・ログインが切れた ─────────────
def test_t835_browser_inbox(db, monkeypatch):
    _seed_browser(db)
    go_decline = [{"click": ".ib-card .ib-actions .ib-decline", "wait": 300}]
    cases = [
        {"name": "decline_lost", "sid": "f_d", "path": "/inbox?from=f_c",
         "steps": go_decline + [{"route": "/api/connections/decline", "mode": "lost"},
                                {"click": ".ib-decline-go", "wait": 500},
                                {"snap": "fail", "els": [".ib-confirm .ib-fail", ".ib-decline-go"]},
                                {"unroute": "/api/connections/decline"}, {"click": ".ib-decline-go", "wait": 800},
                                {"snap": "done"}]},
        {"name": "decline_down", "sid": "f_d", "path": "/inbox?from=f_b", "dark": True,
         "steps": go_decline + [{"route": "/api/connections/decline", "mode": "down"},
                                {"click": ".ib-decline-go", "wait": 500},
                                {"snap": "fail", "els": [".ib-confirm .ib-fail", ".ib-decline-go"]}]},
        {"name": "approve_lost", "sid": "f_d", "path": "/inbox?from=f_e",
         "steps": [{"route": "/approve", "mode": "lost"}, {"click": ".ib-approve", "wait": 500},
                   {"snap": "fail", "els": [".ib-card > .ib-fail", ".ib-approve"]},
                   {"unroute": "/approve"}, {"click": ".ib-approve", "wait": 800}, {"snap": "done", "els": ["#doneHead"]}]},
        {"name": "approve_down", "sid": "f_d", "path": "/inbox?from=f_h",
         "steps": [{"route": "/approve", "mode": "down"}, {"click": ".ib-approve", "wait": 500},
                   {"snap": "fail", "els": [".ib-card > .ib-fail", ".ib-approve"]},
                   {"unroute": "/approve"}, {"click": ".ib-approve", "wait": 800}, {"snap": "done", "els": ["#doneHead"]}]},
        {"name": "gone", "sid": "f_d", "path": "/inbox?from=f_k",
         "steps": go_decline + [{"api": {"method": "POST", "path": "/api/connections/withdraw", "body": {"to_id": "f_d"}},
                                 "api_as": "f_k"},
                                {"click": ".ib-decline-go", "wait": 600},
                                {"snap": "gone", "els": [".ib-confirm .ib-fail", ".ib-confirm .ib-fail .pox-fail-act"]}]},
        {"name": "expired", "sid": "f_d", "path": "/inbox?from=f_a",
         "steps": [{"cookie": None}, {"click": ".ib-approve", "wait": 500},
                   {"snap": "lost", "els": [".ib-card > .ib-fail .pox-relogin"]}]},
    ]
    out = _browser(cases)
    f = out["decline_lost"]["snaps"]
    _seen(f["fail"], ".ib-confirm .ib-fail", T["decline_unknown"])
    _good(f["fail"], ".ib-decline-go")
    assert re.search(r"/inbox(\?id=f_d)?$", f["done"]["url"])                     # 2 回目の見送りは成功：受信箱（一覧）に戻る
    _seen(out["decline_down"]["snaps"]["fail"], ".ib-confirm .ib-fail", T["decline_unknown"])
    _good(out["decline_down"]["snaps"]["fail"], ".ib-decline-go")
    a = out["approve_lost"]["snaps"]
    _seen(a["fail"], ".ib-card > .ib-fail", T["approve_unknown"])
    _seen(a["done"], "#doneHead", NAMES["f_e"])
    d = out["approve_down"]["snaps"]
    _seen(d["fail"], ".ib-card > .ib-fail", T["approve_unknown"])
    _good(d["fail"], ".ib-approve")
    _seen(d["done"], "#doneHead", NAMES["f_h"])
    assert _count("connection.established") == 3                                   # f_a×f_b・f_d×f_e・f_d×f_h。押し直しても 1 回ずつ
    g = out["gone"]["snaps"]["gone"]
    _seen(g, ".ib-confirm .ib-fail", T["decline_gone"])
    btn = _good(g, ".ib-confirm .ib-fail .pox-fail-act") or g["els"][".ib-confirm .ib-fail .pox-fail-act"]
    assert btn["href"] == "/inbox" and T["back_inbox"] in btn["text"]
    x = out["expired"]["snaps"]["lost"]
    _good(x, ".ib-card > .ib-fail .pox-relogin")
    assert "/login" not in x["url"]
    for rec in out.values():
        _no_secret(rec, SECRET_OFFER)


# ── 836 §8-10・§8-11・§6 プロフィールの状態の失敗・取り下げ・参加の申請・日本の時刻の日付（画面）──────────────────────
def test_t836_browser_profile_mypage_dates(db, monkeypatch):
    _seed_browser(db)
    # 日本の朝（UTC の前の日）につながった：受信箱のお知らせ・マイページ・軌跡が同じ日（12 月 30 日）
    with monkeypatch.context() as m:
        m.setattr(le, "_now_ms", lambda: "2026-12-29T16:30:00.000Z")
        m.setattr(N, "_now", lambda: "2026-12-29T16:30:00+00:00")
        m.setattr(ledger, "_now", lambda: "2026-12-29T16:30:00+00:00")
        _connect("f_g", "f_l")
        assert _cli("f_l").post("/api/connections/close", json={"to_id": "f_g"}).get_json()["closed"] is True
    assert [r["kind"] for r in N.live("f_g", db_path=db)] == ["closed"]          # f_g に「終わりました」（相手のページで消える）
    from community import create_community
    cid = create_community("f_a", "架空の集まり", "架空の説明", db_path=db)["id"]
    cases = [
        {"name": "dates_inbox", "sid": "f_g", "path": "/inbox", "tz": "America/Los_Angeles",
         "steps": [{"snap": "s", "els": ["#noticeRows .ib-nrow"]}]},
        {"name": "dates_mypage", "sid": "f_g", "path": "/mypage", "tz": "America/Los_Angeles",
         "steps": [{"snap": "s"}]},
        {"name": "state_fail_dark", "sid": "f_g", "path": "/profile/f_l", "dark": True,
         "before": [{"route": "/api/connections/state", "mode": "down", "times": 1}],
         "steps": [{"snap": "fail", "els": ["#stateFail", "#btnStateRetry"]}]},
        {"name": "state_fail", "sid": "f_g", "path": "/profile/f_l",
         "before": [{"route": "/api/connections/state", "mode": "500", "times": 1}],
         "steps": [{"snap": "fail", "els": ["#stateFail", "#btnStateRetry", "#btnDm", "#btnConnect", "#btnWithdraw", "#closeRow",
                                            "#offerBox", "#explainBox"]},
                   {"api": {"method": "GET", "path": "/api/my/notices"}, "api_as": "f_g"},
                   {"click": "#btnStateRetry", "wait": 800}, {"snap": "after", "els": ["#stateFail", "#notice"]},
                   {"api": {"method": "GET", "path": "/api/my/notices"}, "api_as": "f_g"}]},
        {"name": "withdraw", "sid": "f_h", "path": "/profile/f_i",
         "steps": [{"click": "#btnWithdraw", "wait": 300}, {"route": "/api/connections/withdraw", "mode": "down"},
                   {"click": "#btnWithdrawGo", "wait": 500}, {"snap": "fail", "els": ["#withdrawFail", "#withdrawBox", "#btnWithdrawGo"]}]},
        {"name": "withdraw_lost", "sid": "f_h", "path": "/profile/f_i",
         "steps": [{"click": "#btnWithdraw", "wait": 300}, {"route": "/api/connections/withdraw", "mode": "lost"},
                   {"click": "#btnWithdrawGo", "wait": 500}, {"snap": "fail", "els": ["#withdrawFail", "#withdrawBox"]},
                   {"reload": True}, {"snap": "reloaded", "els": ["#btnWithdraw", "#notice"]}]},
        {"name": "withdraw_mypage_down", "sid": "f_k", "path": "/mypage",
         "steps": [{"click": "button[onclick^='withdrawReq']", "wait": 300}, {"route": "/api/connections/withdraw", "mode": "down"},
                   {"click": ".mp-wd-go", "wait": 500}, {"snap": "fail", "els": [".mp-wd-fail", ".mp-wd-go"]}]},
        {"name": "withdraw_mypage", "sid": "f_j", "path": "/mypage",
         "steps": [{"click": "button[onclick^='withdrawReq']", "wait": 300}, {"route": "/api/connections/withdraw", "mode": "lost"},
                   {"click": ".mp-wd-go", "wait": 500}, {"snap": "fail", "els": [".mp-wd-fail", ".mp-wd-box", ".mp-wd-go"]}]},
    ]
    if True:
        cases.append({"name": "join", "sid": "f_b", "path": f"/community/{cid}",
                      "steps": [{"route": "/join", "mode": "down", "method": "POST"},
                                {"click": "button[onclick^='applyJoin']", "wait": 500},
                                {"snap": "fail", "els": [".cm-join-fail", "button[onclick^='applyJoin']"]}]})
    out = _browser(cases)
    s = out["state_fail"]["snaps"]
    _seen(s["fail"], "#stateFail", T["state_failed"])
    _good(s["fail"], "#btnStateRetry")
    for sel in ("#btnDm", "#btnConnect", "#btnWithdraw", "#closeRow"):
        assert not (s["fail"]["els"][sel] or {}).get("visible"), sel                # 申請・取り下げ・メッセージ・終えるは出さない
    for sel in ("#offerBox", "#explainBox"):
        assert not (s["fail"]["els"][sel] or {}).get("visible"), sel
    notes = [x["body"]["items"] for x in out["state_fail"]["api"]]
    assert len(notes[0]) == 1 and notes[1] == []                                   # 状態を出せるまで、お知らせは消さない
    assert s["after"]["els"]["#stateFail"]["visible"] is False and _seen(s["after"], "#notice", "終")
    _good(out["state_fail_dark"]["snaps"]["fail"], "#btnStateRetry")
    w = out["withdraw"]["snaps"]["fail"]
    _seen(w, "#withdrawFail", T["withdraw_unknown"])
    _seen(w, "#withdrawBox")
    assert w["els"]["#btnWithdrawGo"]["disabled"] is False
    wl = out["withdraw_lost"]["snaps"]
    _seen(wl["fail"], "#withdrawFail", T["withdraw_unknown"])                     # 届いていても、分からないと言う
    assert not (wl["reloaded"]["els"]["#btnWithdraw"] or {}).get("visible")        # 読み直すと、取り下げてある
    assert ledger.pair_view("f_h", "f_i", db_path=db)["state"] == "none"
    md = out["withdraw_mypage_down"]["snaps"]["fail"]
    _seen(md, ".mp-wd-fail", T["withdraw_unknown"])
    _good(md, ".mp-wd-go")
    assert ledger.pair_view("f_k", "f_i", db_path=db)["state"] == "pending_out"     # 届かなかった：まだ申請中
    m = out["withdraw_mypage"]["snaps"]["fail"]
    _seen(m, ".mp-wd-fail", T["withdraw_unknown"])
    assert m["els"][".mp-wd-go"]["disabled"] is False
    _seen(out["dates_inbox"]["snaps"]["s"], "#noticeRows .ib-nrow", "12月30日")
    mp = out["dates_mypage"]["snaps"]["s"]["text"]
    assert "2026-12-30 〜 2026-12-30" in mp and "2026-12-29" not in mp           # マイページの接続の日（成立・終わり）
    assert "2026/12/30" in mp and "2026/12/29" not in mp                         # 軌跡の日（同じ日）
    if True:
        j = out["join"]["snaps"]["fail"]
        _seen(j, ".cm-join-fail", T["join_unknown"])
        assert j["els"]["button[onclick^='applyJoin']"]["disabled"] is False


# ── 837 §8-1・§8-5・§8-12 説明の添えられた申請：見送りの補足と承認までのやり取りは、失敗しても画面に残る・補足は 1 つ ───────
def test_t837_browser_decline_note_and_exchange(xs, monkeypatch):
    db = appmod.DB
    assert _x_offer().status_code == 200                                           # me → c_full（説明を添えた申請）
    assert _cli("c_full").post("/api/my/policy_consent", json={"agree": True}).status_code == 200
    det = "/inbox?from=me"
    cases = [
        {"name": "note", "sid": "c_full", "path": det,
         "steps": [{"fill": ".ib-exchange textarea", "text": SECRET_MSG}, {"cookie": None},
                   {"click": ".ex-x-send", "wait": 500},
                   {"snap": "ex_lost", "els": [".ex-x-fail", ".ex-x-fail .pox-relogin"], "values": [".ib-exchange textarea"]},
                   {"as": "c_full"},
                   {"click": ".ib-card .ib-actions .ib-decline", "wait": 300},
                   {"fill": ".ib-decline-note textarea", "text": SECRET_SUPP},
                   {"route": "/api/connections/decline", "mode": "lost"}, {"click": ".ib-decline-go", "wait": 500},
                   {"snap": "fail", "els": [".ib-confirm .ib-fail", ".ib-decline-go"], "values": [".ib-decline-note textarea"]},
                   {"shot": "5_decline_failed", "at": ".ib-confirm .ib-fail"},
                   {"unroute": "/api/connections/decline"}, {"click": ".ib-decline-go", "wait": 800}, {"snap": "done"}]},
    ]
    out = _browser(cases)
    s = out["note"]["snaps"]
    _seen(s["ex_lost"], ".ex-x-fail", T["expired_head"])
    assert s["ex_lost"]["values"][".ib-exchange textarea"] == SECRET_MSG and "/login" not in s["ex_lost"]["url"]
    _good(s["ex_lost"], ".ex-x-fail .pox-relogin")
    _seen(s["fail"], ".ib-confirm .ib-fail", T["decline_unknown"])
    assert s["fail"]["values"][".ib-decline-note textarea"] == SECRET_SUPP
    _good(s["fail"], ".ib-decline-go")
    assert re.search(r"/inbox(\?id=c_full)?$", s["done"]["url"])                  # 2 回目は成功：受信箱（一覧）に戻る
    with XS._connect(db) as con:                                                   # 補足は 1 つだけ届ける
        assert con.execute("SELECT COUNT(*) FROM explanation_supplements WHERE kind='decline'").fetchone()[0] == 1
    _no_secret(out["note"], SECRET_MSG, SECRET_SUPP)
