"""指示書109 — 「今後は受けない」と、接続を終えるボタン（テスト 781〜794）。架空の人だけ。費用 0（AI は動かさない）。

成立の根拠（`_conn_ref_resolver`）と登録の判定は本物のまま使う。説明の表示・生成の口は、置き物に替えて数だけ見る。
Postgres の二人同時（782）は、POX_TEST_PG_DSN があるときだけ（tests/t109_pg.py を別のプロセスで動かす）。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import pytest  # noqa: E402

import anchor  # noqa: E402
import app as appmod  # noqa: E402
import connection_text as CT  # noqa: E402
import explain_queue as Q  # noqa: E402
import explain_service as XSV  # noqa: E402
import explanation_store as XS  # noqa: E402
import ledger  # noqa: E402
import ledger_events as le  # noqa: E402
import subject_ledger as SL  # noqa: E402

T = CT.TEXT
TPL = lambda name: open(os.path.join(ROOT, "templates", name), encoding="utf-8").read()  # noqa: E731
HEX = re.compile(r"\b[0-9a-f]{64}\b")
TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("POX_DEBUG", raising=False)
    appmod.DB = os.path.join(tempfile.mkdtemp(), "t109.db")
    appmod.app.config["TESTING"] = True
    return appmod.DB


def _cli(sid=None):
    c = appmod.app.test_client()
    if sid:
        with c.session_transaction() as s:
            s["subject_id"] = sid
    return c


def _register(*sids):
    for s in sids:
        SL.publish_profile_structured(s, {"will_text": f"{s} の架空の意志"}, actor=s, db_path=appmod.DB)


def _recreate(sid):
    """プロフィールを作り直す（新しい profile.structured。見送りと同じ数え方）。"""
    time.sleep(0.01)
    SL.publish_profile_structured(sid, {"will_text": f"{sid} の架空の意志（作り直し {time.time_ns()}）"}, actor=sid,
                                  db_path=appmod.DB)
    time.sleep(0.01)


def _offer(frm, to, **body):
    return _cli(frm).post("/approve", json={"to_id": to, **body})


def _connect(a, b, register=True):
    if register:                               # 登録し直しは「作り直し」に数えるので、印のある人を登録し直さない
        _register(a, b)
    assert _offer(a, b).status_code == 200
    assert _offer(b, a).get_json()["established"] is True


def _close(sid, other, block=False):
    return _cli(sid).post("/api/connections/close", json={"to_id": other, "block": block})


def _decline(sid, other, block=False):
    return _cli(sid).post("/api/connections/decline", json={"to_id": other, "block": block})


def _events(type_=None):
    return le.get_events(type_=type_, db_path=appmod.DB)


def _pair_events(type_, a, b):
    return [e for e in _events(type_) if {e["payload"].get("a"), e["payload"].get("b")} == {a, b}]


def _pending(frm, to):
    with ledger._connect(appmod.DB) as con:
        return con.execute("SELECT COUNT(*) FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
                           "AND status='pending'", (frm, to)).fetchone()[0]


def _marks():
    with ledger._connect(appmod.DB) as con:
        return sorted(tuple(r) for r in con.execute("SELECT subject_id, other_id, kind FROM connection_marks").fetchall())


def _state(me, other):
    return _cli(me).get(f"/api/connections/state?with={other}").get_json()


def _norm(x, hashes=False):
    """日時を伏せる（二つの世界の返事を比べる）。hashes なら、その日の root などのハッシュも伏せる（中身が違えば必ず違う値）。"""
    s = TS.sub("@", json.dumps(x, ensure_ascii=False, sort_keys=True))
    return json.loads(HEX.sub("#", s) if hashes else s)


# ── 781 接続を終える：一人・二重押し・二人同時で 1 件。鎖・アンカー・再計算。by は押した本人・reason の欄は無い ────────────
def test_t781_close_once_and_chain(db):
    _connect("u_a", "u_b")
    r = _close("u_a", "u_b")
    assert r.status_code == 200 and r.get_json() == {"closed": True}
    assert _close("u_a", "u_b").get_json() == {"closed": False}                  # 二重押し
    assert _close("u_b", "u_a").get_json() == {"closed": False}                  # 相手が後から押しても
    ev = _pair_events("connection.closed", "u_a", "u_b")
    assert len(ev) == 1 and ev[0]["payload"] == {"a": "u_a", "b": "u_b", "by": "u_a"} and ev[0]["actor"] == "u_a"
    assert "reason" not in ev[0]["payload"]
    # 二人が同時に、それぞれ何回も押す（ブラウザの口から）
    _connect("u_c", "u_d")
    go = threading.Barrier(8)
    out = []

    def press(sid, other):
        go.wait()
        out.append(_close(sid, other).get_json()["closed"])
    th = [threading.Thread(target=press, args=(("u_c", "u_d") if i % 2 else ("u_d", "u_c"))) for i in range(8)]
    [t.start() for t in th]
    [t.join() for t in th]
    ev = _pair_events("connection.closed", "u_c", "u_d")
    assert out.count(True) == 1 and len(ev) == 1 and ev[0]["payload"]["by"] == ev[0]["actor"] in ("u_c", "u_d")
    assert set(ev[0]["payload"]) == {"a", "b", "by"}
    # 鎖・アンカー・再計算
    assert le.verify_chain(db_path=db)["ok"] is True
    day = ev[0]["at"][:10]
    assert anchor.publish_anchor(day, db_path=db)["skipped"] is False
    assert anchor.verify_date(day, db_path=db)["match"] is True
    assert le.verify_chain(db_path=db)["ok"] is True


# ── 782 Postgres でも、二人同時で 1 件・受けないにした直後の申請と承認が通らない（POX_TEST_PG_DSN があるときだけ）─────────
def test_t782_postgres_concurrency():
    dsn = os.environ.get("POX_TEST_PG_DSN")
    if not dsn:
        pytest.skip("POX_TEST_PG_DSN が無い環境（手元の Postgres で動かす）")
    env = {**os.environ, "DATABASE_URL": dsn}
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "t109_pg.py")], env=env, capture_output=True,
                       text=True, timeout=300, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["postgres"] is True
    assert out["close"] == {"events": 1, "true": 1, "by_is_actor": True, "keys": ["a", "b", "by"], "chain": True}
    assert out["block_race"] == {"pending": 0, "established": 0, "blocked": True, "chain": True}
    assert out["close_block_race"] == {"pending": 0, "established": 1, "closed": 1, "blocked": True, "chain": True}


# ── 783 ほかの人・ログインしていない人は、終える・受けない・解除・一覧を使えない。つながっていなければ何も書かない ─────────
def test_t783_only_self(db):
    _connect("u_a", "u_b")
    _register("u_x")
    n = len(_events())
    anon = _cli()
    for path, body in (("/api/connections/close", {"to_id": "u_b"}), ("/api/connections/block", {"to_id": "u_b"}),
                       ("/api/connections/unblock", {"to_id": "u_b"})):
        assert anon.post(path, json=body).status_code == 401
    assert anon.get("/api/my/blocks").status_code == 401
    # ほかの人：u_a と u_b の接続を終えられない（自分の接続ではない）・人を名乗れない
    assert _close("u_x", "u_b").get_json() == {"closed": False}
    assert _cli("u_x").post("/api/connections/close", json={"me": "u_a", "to_id": "u_b"}).status_code == 403
    assert _cli("u_x").post("/api/connections/block", json={"me": "u_a", "to_id": "u_b"}).status_code == 403
    assert _cli("u_x").post("/api/connections/unblock", json={"me": "u_a", "to_id": "u_b"}).status_code == 403
    assert _cli("u_x").get("/api/my/blocks?id=u_a").status_code == 403
    assert len(_events()) == n and ledger.is_connected("u_a", "u_b", db_path=db)
    # 受けない：申請が来ていない相手は選べない
    assert _cli("u_x").post("/api/connections/block", json={"to_id": "u_a"}).get_json() == {"blocked": False}
    assert _marks() == []
    # u_a が受けないにした印を、ほかの人は外せない
    _close("u_a", "u_b", block=True)
    assert ("u_a", "u_b", "blocked") in _marks()
    assert _cli("u_x").post("/api/connections/unblock", json={"to_id": "u_b"}).get_json() == {"unblocked": False}
    assert _cli("u_b").post("/api/connections/unblock", json={"to_id": "u_a"}).get_json() == {"unblocked": False}
    assert ("u_a", "u_b", "blocked") in _marks()
    assert _cli("u_b").get("/api/my/blocks").get_json() == [] and len(_cli("u_a").get("/api/my/blocks").get_json()) == 1
    # つながっていない相手を終えても、何も書かない
    n = len(_events())
    assert _close("u_x", "u_a").get_json() == {"closed": False} and len(_events()) == n


# ── 784 §3 の表の全部のマス（作り直しの前と後）・互いに受けない・断られた申請で印が外れない・見送ると自分の申請も取り下げる ──
def _declined_world(a, b, block=False):
    _register(a, b)
    assert _offer(b, a).status_code == 200
    assert _decline(a, b, block=block).status_code == 200


def _closed_world(a, b, block=False, register=True):
    _connect(a, b, register=register)
    assert _close(a, b, block=block).get_json() == {"closed": True}


def _refused(frm, to, reason):
    r = _offer(frm, to)
    return r.status_code == 409 and r.get_json()["error"] == reason and _pending(frm, to) == 0


def _passes(frm, to):
    r = _offer(frm, to)
    return r.status_code == 200 and (_pending(frm, to) == 1 or ledger.is_connected(frm, to, db_path=appmod.DB))


def test_t784_rules_table(db):
    # 見送っただけ：どちら向きも、作り直すまでできない
    _declined_world("d_a", "d_b")
    assert _refused("d_b", "d_a", "declined") and _refused("d_a", "d_b", "declined")
    _recreate("d_b")
    assert _passes("d_b", "d_a")
    _declined_world("d2_a", "d2_b")
    _recreate("d2_a")
    assert _passes("d2_a", "d2_b")
    # 接続を終えただけ：B→A は作り直すまでできない・A→B はいつでも
    _closed_world("c_a", "c_b")
    assert _refused("c_b", "c_a", "closed")
    assert _offer("c_b", "c_a").get_json()["message"] == T["closed_in"]
    assert _passes("c_a", "c_b") and ("c_a", "c_b", "closed") not in _marks()    # 申請が通ったら終えた印は外れる
    assert _offer("c_b", "c_a").get_json()["established"] is True                  # B は普通に承認できる
    _closed_world("c2_a", "c2_b")
    _recreate("c2_a")
    assert _passes("c2_b", "c2_a")
    _closed_world("c3_a", "c3_b")
    _recreate("c3_b")
    assert _passes("c3_b", "c3_a")
    # 受けない（見送りの後）：A が解除するまで B→A はできない（どちらが作り直しても）
    _declined_world("b_a", "b_b", block=True)
    assert _refused("b_b", "b_a", "declined") and _refused("b_a", "b_b", "declined")
    assert ("b_a", "b_b", "blocked") in _marks()                                   # 断られた申請で印は外れない
    _recreate("b_b")
    assert _refused("b_b", "b_a", "declined")
    assert _offer("b_b", "b_a").get_json()["message"] == T["declined_out"]
    _recreate("b_a")
    assert _refused("b_b", "b_a", "declined")
    assert _passes("b_a", "b_b") and [m for m in _marks() if m[0] == "b_a"] == []  # A の申請が通ったら印は自動で外れる
    assert _offer("b_b", "b_a").get_json()["established"] is True
    # 受けない（終えた後）：B→A は作り直してもできない・A→B はいつでも
    _closed_world("k_a", "k_b", block=True)
    assert sorted(m for m in _marks() if m[0] == "k_a") == [("k_a", "k_b", "blocked"), ("k_a", "k_b", "closed")]
    assert _refused("k_b", "k_a", "closed")
    _recreate("k_b")
    _recreate("k_a")
    assert _refused("k_b", "k_a", "closed") and _offer("k_b", "k_a").get_json()["message"] == T["closed_in"]
    assert _passes("k_a", "k_b") and [m for m in _marks() if m[0] == "k_a"] == []
    # 解除すると、上の二つの行に戻る
    _declined_world("u1_a", "u1_b", block=True)
    _recreate("u1_b")
    assert _refused("u1_b", "u1_a", "declined")
    assert _cli("u1_a").post("/api/connections/unblock", json={"to_id": "u1_b"}).get_json() == {"unblocked": True}
    assert _passes("u1_b", "u1_a")
    _closed_world("u2_a", "u2_b", block=True)
    assert _cli("u2_a").post("/api/connections/unblock", json={"to_id": "u2_b"}).get_json() == {"unblocked": True}
    assert _refused("u2_b", "u2_a", "closed")                                     # 終えただけの行に戻る
    _recreate("u2_b")
    assert _passes("u2_b", "u2_a")
    # 互いに受けない（画面からは片方ずつしか入らないので、二人目は印を直に置く）。A の申請は通らず、B の印は外れない
    _closed_world("m_a", "m_b", block=True)
    ledger._set_mark("m_b", "m_a", ledger.MARK_BLOCKED, ledger._now(), db_path=db)
    before = _marks()
    assert _refused("m_a", "m_b", "declined") and _refused("m_b", "m_a", "closed")
    assert _marks() == before
    # 見送るとき、見送った人の申請が残っていれば、それも取り下げる（前の仕組みで残る、互いの申請）
    _register("w_a", "w_b")
    with ledger._connect(db) as con:
        for i, (f, t) in enumerate((("w_b", "w_a"), ("w_a", "w_b"))):
            con.execute("INSERT INTO connection_requests (id, from_subject, to_subject, status, created_at) "
                        "VALUES (%s,%s,%s,'pending',%s)", (f"cr_w{i}", f, t, ledger._now()))
    assert _decline("w_a", "w_b").status_code == 200
    assert _pending("w_b", "w_a") == 0 and _pending("w_a", "w_b") == 0
    assert ledger.connection_state("w_a", "w_b", db_path=db) == "declined_in"


# ── 785 B が受け取る返事は、受けないの有無で変わらない（状態・申請・カード・一覧・マイページ）────────────────────────
def _b_view(monkeypatch, a="v_a", b="v_b"):
    """B（申請した人・終えられた人）が受け取る返事。説明の口は、この中だけ置き物に替える。"""
    with monkeypatch.context() as m:
        m.setattr(XS, "enabled_for", lambda *x, **k: True)
        m.setattr(XS, "mode", lambda: "on")
        m.setattr(XS, "partners_of", lambda me, db_path=None, include_generated=False: [a] if me == b else [b])
        m.setattr(XS, "card_for", lambda *x, **k: {"架空": True})
        m.setattr(appmod.X_explanation, "short_form", lambda card, names=None: [{"head": "h", "meaning": "m"}])
        m.setattr(appmod, "_explanation_view", lambda me, other: {"html": "<p>架空</p>",
                  "card": {"output_digest": "dg", "as_of": {}}, "names": {"target": "架空", "viewer": "架空"}})
        c = _cli(b)
        out = {"state": c.get(f"/api/connections/state?with={a}").get_json(),
               "approve": [c.post("/approve", json={"to_id": a}).status_code, c.post("/approve", json={"to_id": a}).get_json()],
               "card": c.get(f"/api/explanations/card?with={a}").get_json(),
               "list": c.get("/api/explanations/list").get_json(),
               "preview": c.get(f"/api/connections/preview?with={a}").status_code,
               "declined": c.get("/api/my/declined").get_json(),
               "vessels": c.get(f"/api/my/vessels?id={b}").get_json(),
               "blocks": c.get("/api/my/blocks").get_json(),
               "inbox": c.get(f"/api/inbox?id={b}").get_json()}
    return _norm(out)


def test_t785_blocked_side_sees_the_same(db, monkeypatch):
    worlds = {}
    for kind, block in (("decline", False), ("decline", True), ("close", False), ("close", True)):
        appmod.DB = os.path.join(tempfile.mkdtemp(), f"t109_{kind}_{block}.db")
        (_declined_world if kind == "decline" else _closed_world)("v_a", "v_b", block=block)
        worlds[(kind, block, "before")] = _b_view(monkeypatch)
        _recreate("v_b")                                                           # B が作り直す
        worlds[(kind, block, "after")] = _b_view(monkeypatch)
    for kind in ("decline", "close"):
        assert worlds[(kind, True, "before")] == worlds[(kind, False, "before")]   # 受けないの有無で同じ
        assert worlds[(kind, True, "after")] == worlds[(kind, False, "before")]    # 作り直しても、見送り・終わりがまだ効いている形
        assert worlds[(kind, False, "after")] != worlds[(kind, False, "before")]   # 受けないが無ければ、作り直すとボタンが戻る
    d, c = worlds[("decline", True, "after")], worlds[("close", True, "after")]
    assert d["state"]["state"] == "declined_out" and d["approve"][1]["message"] == T["declined_out"]
    assert c["state"]["state"] == "closed_in" and c["approve"][1]["message"] == T["closed_in"]
    for w in (d, c):
        assert w["card"] == {"status": "none"} and w["list"]["items"] == [] and w["preview"] == 403
        assert w["state"]["blocking"] is False and w["state"]["can_block"] is False and w["blocks"] == []
    assert [x["to"] for x in d["declined"]] == ["v_a"]                             # マイページの「今回は見送られました」も同じ


# ── 786 A が受けないにした直後に、B の申請・承認が同時に来ても、申請や接続ができない ────────────────────────────────
def test_t786_block_race(db):
    _register("r_a", "r_b")
    assert _offer("r_b", "r_a").status_code == 200
    go = threading.Barrier(5)

    def a_side():
        go.wait()
        _decline("r_a", "r_b", block=True)

    def b_side():
        go.wait()
        _recreate("r_b")                       # 見送りは作り直しで効かなくなるが、受けないは残る
        for _ in range(5):
            _offer("r_b", "r_a")
    th = [threading.Thread(target=a_side)] + [threading.Thread(target=b_side) for _ in range(4)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert _pending("r_b", "r_a") == 0 and not _pair_events("connection.established", "r_a", "r_b")
    assert ("r_a", "r_b", "blocked") in _marks()
    # つながっている二人で、A が受けないにして終えるのと、B の承認・申請が同時に来る
    _connect("s_a", "s_b")
    go2 = threading.Barrier(5)

    def a2():
        go2.wait()
        _close("s_a", "s_b", block=True)

    def b2():
        go2.wait()
        for _ in range(5):
            _offer("s_b", "s_a")
    th = [threading.Thread(target=a2)] + [threading.Thread(target=b2) for _ in range(4)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert _pending("s_b", "s_a") == 0 and len(_pair_events("connection.established", "s_a", "s_b")) == 1
    assert len(_pair_events("connection.closed", "s_a", "s_b")) == 1 and ("s_a", "s_b", "blocked") in _marks()
    assert le.verify_chain(db_path=db)["ok"] is True


def test_t786b_recreate_between_decline_and_block(db, monkeypatch):
    """二人の鍵の外で B がプロフィールを作り直す（登録は鍵を取らない）。A の見送り・終わりが保存された直後、欄の印の前に
    作り直しが入っても、A の「今後は受けない」は効く（Postgres の 782 で見つけた順番を、決まった順で起こす）。"""
    _register("y_a", "y_b")
    assert _offer("y_b", "y_a").status_code == 200
    orig, fired = ledger._connect, []

    class _Hook:
        def __init__(self, con):
            self.con, self.hit = con, False

        def execute(self, sql, *a):
            self.hit = self.hit or "SET status='declined'" in sql
            return self.con.execute(sql, *a)

        def __enter__(self):
            self.con.__enter__()
            return self

        def __exit__(self, *e):
            r = self.con.__exit__(*e)
            if self.hit and not fired:
                fired.append(1)
                _recreate("y_b")                   # 見送りが保存された直後に、B が作り直す
            return r

        def __getattr__(self, k):
            return getattr(self.con, k)
    monkeypatch.setattr(ledger, "_connect", lambda db_path="pox.db": _Hook(orig(db_path)))
    assert _decline("y_a", "y_b", block=True).get_json() == {"declined": True}
    monkeypatch.setattr(ledger, "_connect", orig)
    assert fired and ("y_a", "y_b", "blocked") in _marks()
    assert _refused("y_b", "y_a", "declined")
    # 終えるときも同じ（connection.closed を書いた直後、欄の印の前に B が作り直す）
    _connect("z_a", "z_b")
    orig_if = le.append_event_if

    def hooked(actor, type_, *a, **k):
        res = orig_if(actor, type_, *a, **k)
        if res is not None and type_ == "connection.closed":
            _recreate("z_b")                       # 終わりを書いた直後に、B が作り直す
        return res
    monkeypatch.setattr(le, "append_event_if", hooked)
    assert _close("z_a", "z_b", block=True).get_json() == {"closed": True}
    monkeypatch.setattr(le, "append_event_if", orig_if)
    assert ("z_a", "z_b", "blocked") in _marks() and _refused("z_b", "z_a", "closed")


# ── 787 成立 → 終わり → 申請 → 成立 → 終わり：軌跡に 4 つの事実・マイページと受信箱・前の承認の説明・合意の記録 ──────────
def test_t787_two_periods(db, monkeypatch):
    import explanation_agreement as EA
    monkeypatch.setenv("POX_EXPLANATION_DIGEST_KEY", "t109-架空の鍵-" + "x" * 40)
    _connect("p_a", "p_b")
    # 1 回目の接続で承認した説明（架空の表示）
    rid = XS.save_offer_render("p_a", "p_b", "<p>架空の申請の表示</p>", "<p>架空の申請の表示</p>", "dg1", db_path=db,
                               card_as_of={}, card={})
    XS.approve_render(rid, "<p>架空の承認の表示</p>", db_path=db)
    assert _close("p_a", "p_b").get_json() == {"closed": True}
    assert _offer("p_a", "p_b").status_code == 200                                   # 終わった後の新しい申請
    assert _cli("p_b").get("/api/inbox?id=p_b").get_json()["pending_approvals"] == 1  # 受信箱に出る
    vs = _cli("p_a").get("/api/my/vessels?id=p_a").get_json()
    mine = [v for v in vs if {v["founder"], v["joins"][0]["joiner"]} == {"p_a", "p_b"}]
    assert len(mine) == 2 and mine[0]["joins"][0]["closed_at"] and not mine[1]["is_connected"]   # 終わった期間と申請済み
    assert {a["from"] for a in mine[1]["joins"][0]["approvals"]} == {"p_a"}
    assert _offer("p_b", "p_a").get_json()["established"] is True
    # 前の接続の「承認の時の説明」を、新しい接続のものとして出さない
    since = ledger.current_period("p_a", "p_b", db_path=db)["established_at"]
    assert XS.approved_render("p_a", "p_b", db_path=db) and XS.approved_render("p_a", "p_b", db_path=db, since=since) is None
    monkeypatch.setattr(XS, "enabled_for", lambda *x, **k: True)
    monkeypatch.setattr(appmod, "_explanation_view", lambda me, other: None)
    assert _cli("p_a").get("/api/explanations/card?with=p_b").get_json()["status"] != "approved"
    assert appmod._exchange_render("p_a", "p_b")[0] is None
    # 合意の記録は、新しいほうの成立に結びつける
    est = _pair_events("connection.established", "p_a", "p_b")
    assert len(est) == 2 and EA.connection_event_hash("p_a", "p_b", db_path=db) == est[-1]["event_hash"]
    assert _close("p_b", "p_a").get_json() == {"closed": True}
    # 軌跡（公開）：成立 2・終わり 2。だれが終えたかは無い
    for viewer in (None, "p_b", "p_x"):
        tl = _cli(viewer).get("/api/timeline/p_a").get_json()
        items = [(i["event"], i["other"]) for i in tl["items"] if i.get("kind") == "connection"]
        assert items == [("established", "p_b"), ("ended", "p_b"), ("established", "p_b"), ("ended", "p_b")], viewer
        br = [b["kind"] for b in tl["before_first_version"] + [x for v in tl["versions"] for x in v.get("branches", [])]
              if b["kind"] in ("connection", "connection_ended")]
        assert sorted(br) == ["connection", "connection", "connection_ended", "connection_ended"]
        assert '"by"' not in json.dumps(tl) and "closed_by" not in json.dumps(tl)
    vs = _cli("p_a").get("/api/my/vessels?id=p_a").get_json()
    mine = [v for v in vs if {v["founder"], v["joins"][0]["joiner"]} == {"p_a", "p_b"}]
    assert len(mine) == 2 and all(v["joins"][0]["closed_at"] for v in mine)
    assert len({v["joins"][0]["join_id"] for v in mine}) == 2
    assert _cli("p_b").get("/api/inbox?id=p_b").get_json()["pending_approvals"] == 0
    assert le.verify_chain(db_path=db)["ok"] is True


# ── 788 終わった後：二人の照合と説明の一覧に互いが出ない・説明の予定が増えない・PC に 1 回も送らない ───────────────────────
def test_t788_after_end_no_match_no_queue(db, monkeypatch):
    _connect("q_a", "q_b")
    _connect("q_c", "q_d")
    pair = frozenset(("q_a", "q_b"))
    monkeypatch.setattr(XS, "allowlist", lambda db_path=None: {pair})
    assert XSV.enqueue_pair("q_a", "q_b", db_path=db) == "queued"                    # 終わる前は積める
    k = Q.pair_key("q_a", "q_b")
    assert Q.row(k, db_path=db)["status"] == "pending"
    assert _close("q_b", "q_a").get_json() == {"closed": True}
    assert Q.row(k, db_path=db)["status"] == "skipped"                              # その組の予定を外した
    sent = []
    monkeypatch.setattr(XSV, "make_pair", lambda *a, **k: sent.append(a) or {"status": "done"})
    assert XSV.enqueue_pair("q_a", "q_b", db_path=db) is None
    assert XSV.enqueue_pair("q_a", "q_b", db_path=db, release=True) is None        # 運営の口からも積まない
    assert XSV.enqueue_allowlist(db_path=db) == 0
    assert XSV._items(False, db) == [] and XSV._items(True, db) == []
    made, res = XSV._run_items([{"pair_key": k, "a": "q_a", "b": "q_b"}], None, None, {}, None, None, None, False, db)
    assert made == 0 and sent == []
    assert XSV.replay("q_a", "q_b", None, {}, {}, store_it=True, db_path=db)["stored"] is False and sent == []
    assert Q.counts(db_path=db).get("pending", 0) == 0
    # 照合の結果から外す（どちらの側からも）
    for me, other in (("q_a", "q_b"), ("q_b", "q_a")):
        assert other in ledger.engaged_counterparts(me, db_path=db)
        assert other in ledger.engaged_by_purpose(me, db_path=db)[0]
    # 説明の一覧・根拠のプレビュー
    monkeypatch.setattr(XS, "mode", lambda: "on")
    monkeypatch.setattr(XS, "partners_of", lambda me, db_path=None, include_generated=False: ["q_b" if me == "q_a" else "q_a"])
    monkeypatch.setattr(XS, "card_for", lambda *x, **k: {"架空": True})
    monkeypatch.setattr(appmod.X_explanation, "short_form", lambda card, names=None: [{"head": "h", "meaning": "m"}])
    for me, other in (("q_a", "q_b"), ("q_b", "q_a")):
        assert _cli(me).get("/api/explanations/list").get_json()["items"] == []
        assert _cli(me).get(f"/api/connections/preview?with={other}").status_code == 403
    # 作っている途中に終わった組は、作り終えても保存しない
    monkeypatch.setattr(XS, "allowlist", lambda db_path=None: {frozenset(("q_c", "q_d"))})
    XSV.enqueue_pair("q_c", "q_d", db_path=db)
    k2 = Q.pair_key("q_c", "q_d")
    stored = []
    monkeypatch.setattr(XSV, "store", lambda *a, **kw: stored.append(1))

    def make_then_close(a, b, *x, **kw):
        ledger.close_connection(a, b, by=a, db_path=db)
        return {"status": "done", "people": {}, "record": {}}
    monkeypatch.setattr(XSV, "make_pair", make_then_close)
    made, res = XSV._run_items([{"pair_key": k2, "a": "q_c", "b": "q_d"}], None, None, {}, None, None, None, False, db)
    assert made == 0 and stored == [] and Q.row(k2, db_path=db)["status"] == "skipped"


# ── 789 コミュニティの参加・合意の人数が、終わりの前後で変わらない ─────────────────────────────────────────────
def test_t789_community_counts_unchanged(db):
    import governance as gov
    _connect("g_a", "g_b")
    cid = _cli("g_a").post("/api/communities", json={"name": "架空の会", "founder_id": "g_a"}).get_json()["id"]
    assert _cli("g_b").post(f"/api/community/{cid}/join", json={"member_id": "g_b"}).status_code == 200
    assert _cli("g_a").post(f"/api/community/{cid}/approve", json={"member_id": "g_b", "approver_id": "g_a"}).status_code == 200
    tk = _cli("g_a").post(f"/api/community/{cid}/talks", json={"kind": "proposal", "title": "架空の提議", "target": {}}).get_json()["talk_id"]
    _cli("g_a").post(f"/api/talks/{tk}/vote", json={"stance": "approve"})

    def counts():
        seq = le.get_last_event(db_path=db)["seq"]
        talk = _cli("g_a").get(f"/api/talks/{tk}").get_json()
        return (sorted(gov.members_at(cid, seq, db_path=db)), json.dumps(_norm(talk.get("tally") or talk.get("votes") or {}),
                                                                          sort_keys=True), talk.get("status"))
    before = counts()
    assert before[0] == ["g_a", "g_b"]
    assert _close("g_a", "g_b").get_json() == {"closed": True}
    assert counts() == before


# ── 790 終えた人は、公開の API・画面・ログに出ない ───────────────────────────────────────────────────────
def test_t790_closer_not_public(db, capsys, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    seen = {}
    for closer in ("o_a", "o_b"):
        appmod.DB = os.path.join(tempfile.mkdtemp(), f"t109_{closer}.db")
        _connect("o_a", "o_b")
        capsys.readouterr()
        caplog.clear()
        other = "o_b" if closer == "o_a" else "o_a"
        assert _close(closer, other).get_json() == {"closed": True}
        logs = capsys.readouterr()
        assert closer not in logs.out + logs.err and "connection.closed" not in logs.out + logs.err
        assert all(closer not in r.getMessage() for r in caplog.records)
        day = _events("connection.closed")[0]["at"][:10]
        anchor.publish_anchor(day, db_path=appmod.DB)
        v = {}
        for viewer in (None, "o_x"):                                                 # ほかの人・ログインしていない人
            c = _cli(viewer)
            for path in ("/api/timeline/o_a", "/api/timeline/o_b", "/api/profile/o_a", "/api/profile/o_b",
                         f"/ledger/verify/{day}", "/ledger/anchor/status"):
                r = c.get(path)
                v[(viewer, path)] = (r.status_code, _norm(r.get_json(silent=True), hashes=True))
            for path in ("/profile/o_a", "/profile/o_b"):
                v[(viewer, path)] = TS.sub("@", c.get(path).get_data(as_text=True))
        seen[closer] = v
        blob = json.dumps({str(k): x for k, x in v.items()}, ensure_ascii=False)
        assert '"by"' not in blob and "closed_by" not in blob
    assert seen["o_a"] == seen["o_b"]                                                # だれが終えても、公開の面は同じ


# ── 791 接続を終える確認（ページの中・1 回・最初は入っていない）と、§5 の文が 1 か所から来ること ───────────────────────────
def test_t791_texts_and_confirm_shape(db):
    prof, inbox, my, conv = TPL("profile.html"), TPL("inbox.html"), TPL("mypage.html"), TPL("conversation.html")
    assert T["close_head"] == "{name}との接続を終えますか" and len(T["close_points"]) == 3
    assert T["close_points"][0] == "メッセージを送り合えなくなります。これまでのメッセージは、二人とも読めます。"
    assert T["close_points"][1] == ("終わったことは、{name}に分かります。ほかの人にも公開され、記録に残ります。"
                                    "だれが終えたかも記録に残りますが、ほかの人には公開しません。")
    assert T["close_points"][2] == "取り消せません。もう一度つながるには、申請からやり直します。"
    assert CT.fill("close_head", "架空 さん") == "架空 さんとの接続を終えますか"
    assert T["declined_out"] == "今回は見送られました。また申請できるようになると、このページにボタンが戻ります。"
    assert T["declined_in"] == "この人からの申請を見送りました。"
    assert T["closed_in"] == "この接続は終わりました。また申請できるようになると、このページにボタンが戻ります。"
    assert T["closed_out"] == "この接続を終えました。"
    assert T["blocking"] == "この人からの申請は受けません。" and T["unblock"] == "解除する"
    assert T["blocking_apply"] == "この人に申請すると、「受けない」は解除されます。"
    assert T["messages_closed"] == "この接続は終わったので、メッセージは送れません。"
    assert T["conversation_ended"] == "この接続は終わりました。これまでのメッセージは読めます。"
    assert T["decline_note"].replace("{name}", "架空 さん") == (
        "架空 さんに伝わり、ここでのやり取りは消えます。どちらかがプロフィールを作り直すと、また申請できるようになります。"
        "続けて断りたいときは、次の確認で「今後は受けない」を選べます。")
    assert T["blocks_head"] == "申請を受けない相手" and T["blocks_note"] == "ここにいる人からは、申請を受けません。相手には知らせていません。"
    import explanation as X
    assert X.D101_SCREEN3["decline_text"] == T["decline_note"].replace("{name}", "{v}")
    # 確認はページの中（ブラウザの確認の窓は使わない）・欄は最初は入っていない・押せる所は 44px 以上
    fn = prof[prof.index("function askClose()"):prof.index("async function doBlock(")]
    assert "confirm(" not in fn and 'getElementById("closeBlock").checked = false' in fn
    assert '<input type="checkbox" id="closeBlock">' in prof and 'id="closeBlock" checked' not in prof
    assert 'class="btn-quiet btn-tap" id="btnClose"' in prof and ".btn-tap { min-height: 44px;" in prof
    assert re.search(r"#closeBox label \{[^}]*min-height: 44px", prof)
    assert prof.index('id="btnDm"') < prof.index('id="closeRow"') < prof.index('id="closeBox"')   # ［メッセージを送る］の下
    # 受信箱：前の形・未登録の人・d101-v1 の三つの見送りの確認に欄（最初は入っていない）。補足の「今回は見送りました」は前のまま
    assert inbox.count("${blockCheckHtml()}") == 3 and 'class="ib-block-check"' in inbox and "ib-block-check\" checked" not in inbox
    assert re.search(r"\.ib-confirm \.ib-block \{[^}]*min-height: 44px", inbox)
    assert "見送ると相手に伝わります。元に戻せません" in inbox
    assert "今回は見送られました" in my and 'escHtml(CONN_TEXT.blocks_head)' in my
    assert re.search(r"\.mp-blocks \.mp-bl-row button\{min-height:44px\}", my)
    assert "{{ CONN_TEXT.conversation_ended }}" in conv
    # 画面の文は 1 か所（テンプレートに §5 の文を直に書かない）
    for t in (prof, inbox, my, conv):
        for key in ("declined_out", "closed_in", "closed_out", "blocking_apply", "conversation_ended"):
            assert T[key] not in t, key


# ── 792 終わった接続の会話・マイページ・/messages の返事 ──────────────────────────────────────────────────────
def test_t792_messages_after_end(db):
    _connect("e_a", "e_b")
    assert _cli("e_a").post("/messages", json={"from_id": "e_a", "to_id": "e_b", "body": "架空のメッセージ"}).status_code == 201
    _offer("e_a", "e_b")
    with ledger._connect(db) as con:                                             # 申し出の文（成立の前の文。架空）
        con.execute("UPDATE connection_requests SET offer_message=%s WHERE from_subject=%s", ("架空の申し出", "e_a"))
    assert _close("e_b", "e_a").get_json() == {"closed": True}
    for me, other in (("e_a", "e_b"), ("e_b", "e_a")):
        r = _cli(me).post("/messages", json={"from_id": me, "to_id": other, "body": "架空"})
        assert r.status_code == 403 and r.get_json()["message"] == T["messages_closed"]
        conv = _cli(me).get(f"/api/conversation?me={me}&with={other}").get_json()
        assert [m.get("body") for m in conv] == ["架空の申し出", "架空のメッセージ"]       # 申し出の文は冒頭に残る・前の分は読める
        st = _state(me, other)
        assert st["ended"] is True and st["state"] != "connected"
    assert _state("e_a", "e_b")["state"] == "closed_in" and _state("e_b", "e_a")["state"] == "closed_out"
    # つながる前の人には、前の文のまま
    _register("e_x")
    r = _cli("e_x").post("/messages", json={"from_id": "e_x", "to_id": "e_a", "body": "架空"})
    assert r.status_code == 403 and "接続が成立してから" in r.get_json()["error"]
    assert _state("e_x", "e_a")["ended"] is False


# ── 793 プロフィールの画面：状態ごとに見えるもの（本物の HTML の木の上で本物の script。CI でも動く）─────────────────────
_IDS = ["closeRow", "closeBox", "btnDm", "btnOffer", "offerBox", "blockLine", "btnBlock", "btnUnblock", "blockApplyNote",
        "btnWithdraw", "inboxLink", "stateActions", "connectActions"]


_NAMES = {"h_b": "架空のハル", "h_conn": "架空のミナ", "h_out": "架空のソラ", "h_in": "架空のリク", "h_blk": "架空のユイ",
          "h_decl": "架空のケン", "h_req": "架空のアオ"}


def _profile_states():
    import display_names
    from db import save_profile
    people = tuple(_NAMES)
    _register(*people)                                                              # 登録は最初に 1 回だけ
    for s in people:
        display_names.set_display_name(s, _NAMES[s], db_path=appmod.DB)
        save_profile(s, {"schema_version": "v4", "headline": f"{s} の架空の一行紹介", "pursuing": "架空の意志"}, db_path=appmod.DB)
        assert _cli(s).post("/api/my/policy_consent", json={"agree": True}).get_json()["consented"] is True   # 同意の画面を出さない
    _connect("h_b", "h_conn", register=False)                                       # つながっている
    _closed_world("h_out", "h_b", register=False)                                   # h_out が終えた
    _closed_world("h_b", "h_in", register=False)                                    # h_b が h_in との接続を終えた
    _closed_world("h_blk", "h_b", block=True, register=False)                       # h_blk が終えて受けない
    assert _offer("h_b", "h_decl").status_code == 200
    assert _decline("h_decl", "h_b").status_code == 200                             # h_decl が見送った（後から受けないを選べる）


_EXPECT = {   # 見る人 → (見えるもの, notice の文)
    "h_conn": ({"closeRow", "btnDm"}, "つながっています。"),
    "h_out": ({"btnOffer", "offerBox", "blockLine", "btnBlock"}, T["closed_out"]),   # 終えた人も、後から受けないを選べる
    "h_in": (set(), T["closed_in"]),
    "h_blk": ({"btnOffer", "offerBox", "blockLine", "btnUnblock", "blockApplyNote"}, T["closed_out"]),
    "h_decl": ({"blockLine", "btnBlock"}, T["declined_in"]),
}


def test_t793_profile_states_dom(db):
    if not shutil.which("node"):
        pytest.skip("node が無い環境")
    import test_t106 as P
    _profile_states()
    html = _cli().get("/profile/h_b").get_data(as_text=True)
    tree = P._Tree()
    tree.feed(html)
    script = next(m.group(1) for m in re.finditer(r"<script>(.*?)</script>", html, re.S) if "async function init()" in m.group(1))
    with P._live_server() as base:
        for viewer, (want, text) in _EXPECT.items():
            inp = {"tree": tree.els, "script": script, "base": base, "cookie": f"session={P._cookie(viewer)}", "sid": viewer,
                   "ids": _IDS}
            r = subprocess.run(["node", os.path.join(ROOT, "tests", "t106_dom.js")], input=json.dumps(inp),
                               capture_output=True, text=True, timeout=60)
            assert r.returncode == 0, r.stderr
            out = json.loads(r.stdout)
            seen = {i for i in _IDS if out["ids"][i]["visible"]} - {"stateActions", "connectActions"}
            assert seen == want, (viewer, seen)
            assert out["text"]["notice"] == text, viewer
    ids = {e["id"]: e for e in tree.els if e["id"]}
    assert tree.els[ids["btnClose"]["parent"]]["id"] == "closeRow" and "btn-tap" in ids["btnClose"]["cls"].split()


# ── 794 スマホの幅（390px）：はみ出さない・押す所は 44px 以上（本物のブラウザ。playwright が無い所では飛ばす）────────────────
def test_t794_phone_width(db):
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("playwright（node）が無い環境")
    import test_t106 as P
    _profile_states()
    assert _offer("h_req", "h_b", message="架空の申し出の文").status_code == 200       # h_b の受信箱に 1 件
    shots = os.environ.get("T109_SHOTS") or ""
    cases = [
        {"name": "0_connected", "sid": "h_conn", "path": "/profile/h_b", "check": ["#btnDm", "#btnClose"]},
        {"name": "1_close_confirm", "sid": "h_conn", "path": "/profile/h_b", "click": "#btnClose",
         "check": ["#btnCloseGo", "#closeBox .cl-actions button:nth-child(2)", "#closeBox label"]},
        {"name": "2_after_end_closer", "sid": "h_out", "path": "/profile/h_b", "check": ["#btnBlock"]},   # ［申請する］は前のまま
        {"name": "3_after_end_other", "sid": "h_b", "path": "/profile/h_out", "check": []},
        {"name": "4_after_end_closer_blocking", "sid": "h_blk", "path": "/profile/h_b", "check": ["#btnUnblock"]},
        {"name": "5_after_decline_decliner", "sid": "h_decl", "path": "/profile/h_b", "check": ["#btnBlock"]},
        {"name": "6_decline_confirm", "sid": "h_b", "path": "/inbox?from=h_req", "click": ".ib-decline",
         "check": [".ib-confirm .ib-block"]},                                         # ［見送る］の確定は前のまま
        {"name": "7_mypage_blocks", "sid": "h_blk", "path": "/mypage", "check": [".mp-bl-row button"]},
        {"name": "8_conversation_ended", "sid": "h_b", "path": "/conversation?me=h_b&with=h_out", "check": []},
    ]
    for c in cases:
        c["cookie"] = P._cookie(c.pop("sid"))
    with P._live_server() as base:
        inp = {"base": base, "cookie_name": appmod.app.config["SESSION_COOKIE_NAME"], "cases": cases, "shots": shots}
        r = subprocess.run(["node", os.path.join(ROOT, "tests", "t109_browser.js")], input=json.dumps(inp),
                           capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    for c in cases:
        o = out[c["name"]]
        assert o["overflow"] is False, c["name"]
        for sel in c["check"]:
            assert o["els"][sel] and o["els"][sel]["visible"] and o["els"][sel]["h"] >= 44, (c["name"], sel, o["els"][sel])
    assert T["close_head"].replace("{name}", "") in out["1_close_confirm"]["text"]
    assert T["closed_out"] in out["2_after_end_closer"]["text"] and T["closed_in"] in out["3_after_end_other"]["text"]
    assert T["blocking"] in out["4_after_end_closer_blocking"]["text"] and T["blocking_apply"] in out["4_after_end_closer_blocking"]["text"]
    assert T["block_check"] in out["6_decline_confirm"]["text"] and T["blocks_head"] in out["7_mypage_blocks"]["text"]
    assert T["conversation_ended"] in out["8_conversation_ended"]["text"]


# ── 795 承認で成立を書くときの同時押し：同じ承認が 2 つ同時に届く・二人が同時に申請する → 成立はちょうど 1 件 ──────────────
def _at_once(*calls):
    go = threading.Barrier(len(calls))

    def run(frm, to):
        go.wait()
        _offer(frm, to)
    th = [threading.Thread(target=run, args=c) for c in calls]
    [t.start() for t in th]
    [t.join() for t in th]


def _one_connection(a, b):
    return (len(_pair_events("connection.established", a, b)) == 1 and ledger.is_connected(a, b, db_path=appmod.DB)
            and ledger.is_connected(b, a, db_path=appmod.DB) and _state(a, b)["state"] == _state(b, a)["state"] == "connected")


def test_t795_establish_at_once(db):
    """main 1d792ab では、二重の承認で成立が 2 件書かれた。いまは二人の鍵（pair_lock）で一つずつ。
    SQLite はブラウザの口（/approve）から、Postgres は別々のプロセスから（POX_TEST_PG_DSN があるときだけ）。"""
    for i in range(5):
        a, b = f"w{i}_a", f"w{i}_b"
        _register(a, b)
        assert _offer(a, b).status_code == 200                                        # a の申請
        _at_once((b, a), (b, a))                                                      # b の同じ承認が 2 つ同時に
        assert _one_connection(a, b), ("同じ承認", i)
        a, b = f"m{i}_a", f"m{i}_b"
        _register(a, b)
        _at_once((a, b), (b, a))                                                      # 二人が同時に申請する
        assert _one_connection(a, b), ("同時の申請", i)
    assert le.verify_chain(db_path=db)["ok"] is True
    dsn = os.environ.get("POX_TEST_PG_DSN")
    if not dsn:
        return
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "t109_pg.py"), "approve"],
                       env={**os.environ, "DATABASE_URL": dsn}, capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["postgres"] is True and out["chain"] is True
    assert out["same_twice"] == [[1, True]] * 5 and out["both_apply"] == [[1, True]] * 5, out
