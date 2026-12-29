"""指示書103（と追補1）— ポリシーの版 2026-12・押したときだけ同意・同意するまで PC に送らない・外の AI を呼ばない・
説明は PC の explain-v18 だけ・§1 の文・noindex（テスト 751〜765）。

751 リンクを開いても同意を記録しない（subject.created だけ）。初めての人の確認が出る。「同意する」を押すと 1 回だけ記録する
752 前の版だけに同意した人には更新のお知らせが出る。「あとで」でも先へ進める。押すと 2026-12 を 1 回だけ記録する
753 登録（v5）：同意しないで確定すると、その人の文を PC に 1 回も送らない。同意すると待っていた計算をする
754 登録（v5）：登録の画面で同意して確定すると、照合の計算より先に同意を記録し、その場で計算する
755 編集（v4）：前の版だけに同意した人の編集は保存するが、計算は待つ（前の数値のまま）。同意すると計算し直す
756 計算のやり直し・欄のベクトルの後追い（backfill）も同じ門を通る。必要像の無い再試行は登録のやり直しへ（ジョブを起こさない）
757 説明（v18・PC）：前の版だけに同意した人がいる組は 1 回も送らない。同意すると作る
758 同意していなくても、照合（前に計算した数値）・申し出・承認はこれまでどおり動く
759 外の AI の道を閉じた：鍵を置いても、登録・編集・照合・再試行・移行の人・説明で、外へ 1 回も送らない
760 app が読み込むコードに外の AI の URL が無い。render.yaml に ANTHROPIC_API_KEY が無い
761 説明の版の門：v07・v17・hf_jobs（ジョブの許可 1 でも）は積まず・送らず、理由の種類を運営の口に出す。v18（local_http）は作る
762 /u/・/profile/・/api/profile/ に noindex の印
763 §1 の文（追補1 §3 で替えた所は追補1 の文）が、画面ごとに一字も変えずに入っている
764 ポリシーの本文で、103 の直しの組の外は 2026-11b のまま（組を戻すと main と同じ）
765 門は 1 つ（_pc_send_allowed）で、PC に文を送る 3 つのジョブがみな通る。説明の入力も同意で止まる

架空の文だけを使う。
"""
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import pytest  # noqa: E402

import app as appmod  # noqa: E402
import auth  # noqa: E402
import embedding_service as ES  # noqa: E402
import explain_queue as Q  # noqa: E402
import explain_service as XSV  # noqa: E402
import ledger_events as le  # noqa: E402
import pc_wait  # noqa: E402
import t102_fake as F  # noqa: E402
import v5  # noqa: E402
from db_v4 import MemoryStore  # noqa: E402
from embedding_config import MODEL_TAG  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from t103_policy import PRIVACY_EDITS, SENTENCES, plain, revert_103  # noqa: E402
from test_t61_resonance_gate import db  # noqa: E402,F401
from test_t65b2_two_layer import world2  # noqa: E402,F401

OLD = "2026-11b"
ENVS = ("POX_EXPLAIN_BACKEND", "POX_EXPLAIN_VERSION", "POX_EXPLAIN_ENDPOINT", "POX_EXPLAIN_ENDPOINT_KEY", "POX_EXPLAIN_ACCESS_ID",
        "POX_EXPLAIN_ACCESS_SECRET", "POX_EXPLANATION_ALLOWLIST", "POX_EXPLANATION", "POX_EXPLAIN_JOBS_PERMITTED",
        "POX_EXPLAIN_JOBS_PER_MONTH", "POX_EXPLAIN_DRAIN_TOKEN", "HF_TOKEN", "POX_DEBUG")
DRAIN = "d" * 40
# 架空の人（このファイルで書いた文）。PC に送られたかを、この文の切れ端で数える
WILL = "架空の灯台守として、夜の海に青い灯りを絶やさずにいたい"
NEED = "架空の灯台の模型を、潮風に負けない木で一緒に組み立ててくれる人"
OFFER = "架空の港の倉庫と、そこに集まる舟大工の手を貸せる"
STATE = "架空の小さな工房と、古い帆布"


def TPL(name):
    return open(os.path.join(ROOT, "templates", name), encoding="utf-8").read()


class SyncThread:
    """裏のスレッドを同じスレッドで動かす（テストで、待っていた計算の数を確かめるため）。"""
    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self.target, self.args, self.kwargs = target, args, kwargs or {}

    def start(self):
        self.target(*self.args, **self.kwargs)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for n in ENVS:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    XSV._CFG = None
    yield
    XSV._CFG = None


@pytest.fixture
def world(monkeypatch):
    """SQLite の台帳 ＋ 記憶の中の v4 の表（Postgres の代わり）。裏の計算は同じスレッドで。"""
    appmod.DB = os.path.join(tempfile.mkdtemp(), "t.db")
    import schema
    schema.init(appmod.DB)
    appmod.app.config["TESTING"] = True
    store = MemoryStore()
    monkeypatch.setattr(appmod, "is_postgres", lambda: True)
    monkeypatch.setattr(appmod, "_v4_store", lambda: store)
    monkeypatch.setattr(appmod, "threading", types.SimpleNamespace(Thread=SyncThread, Lock=appmod.threading.Lock))
    monkeypatch.setattr(appmod, "_conn_ref_resolver",
                        lambda s, purpose_id=None: {"profile_snapshot_hash": f"h_{s}", "necessity_hash": None})
    return store


@pytest.fixture
def sends(monkeypatch):
    """埋め込み（照合の計算。本番は PC の AI）に渡した文。stub の計算はそのまま使う。"""
    got = []
    real = ES._encode

    def enc(text):
        got.append(text)
        return real(text)
    monkeypatch.setattr(ES, "_encode", enc)
    return got


def _mine(got):
    """渡した文のうち、架空の人の文の切れ端を含むもの。"""
    keys = [s[:8] for s in (WILL, NEED, OFFER, STATE)]
    return [t for t in got if any(k in t for k in keys)]


def _cli(sid=None):
    c = appmod.app.test_client()
    if sid:
        with c.session_transaction() as s:
            s["subject_id"] = sid
    return c


def _login(c, email):
    return c.get(f"/auth/verify?token={auth.issue_token(email, db_path=appmod.DB)}", follow_redirects=False)


def _sid(c):
    with c.session_transaction() as s:
        return s["subject_id"]


def _terms(sid):
    return [e["payload"]["terms_version"] for e in le.get_events(type_="terms.accepted", actor=sid, db_path=appmod.DB)]


def _old_consent(sid):
    appmod.append_event(sid, "terms.accepted", {"subject_id": sid, "terms_version": OLD, "terms_hash": "x"}, db_path=appmod.DB)


def _doc():
    return {
        "id": "kaoru_2026", "schema_version": "v5", "generator": "Claude Opus 4.8", "_meta": {"source": "v5r5-A"},
        "purposes": [{"purpose_id": "p1", "向かう先": WILL + "。", "手段": "架空の灯台の手入れを続ける。", "種類": "補完",
                      "必要像": [{"文": NEED + "。", "必須": True, "型": "関わり方"}],
                      "数値": {"gate_s": 0.0, "gate_u": 0.3}, "根拠": "架空の語り。"}],
        "与え像": [{"文": OFFER + "。", "型": "資源"}],
        "関心": [],
        "現状": {"持っているもの": STATE, "できること_型": "", "縛られているもの": "", "未分類": ""},
        "説明への使用": {"縛られているもの": False},
        "supporting_material": {"一行紹介": "架空", "要約文": "架空の人。", "生テキスト": ["架空の語り。"]},
    }


def _register(sid, agreed):
    c = _cli(sid)
    r = c.post("/v4/drafts", json={"raw_text": json.dumps(_doc(), ensure_ascii=False)})
    assert r.status_code == 201, r.get_json()
    body = {"handle": f"h_{sid}"}
    if agreed:
        body.update(privacy_policy_agreed=True, privacy_policy_version=appmod.TERMS_VERSION)
    r2 = c.post(f"/v4/drafts/{r.get_json()['draft_id']}/confirm", json=body)
    assert r2.status_code in (200, 202) and r2.get_json()["confirmed"] is True, r2.get_json()


def _vec_counts(sid):
    nec = v5.live_necessities_v5(sid, db_path=appmod.DB)
    off = v5.latest_offer(sid, db_path=appmod.DB)
    return ([len(v5.get_sentence_vectors("necessity", n["necessity_id"], MODEL_TAG, db_path=appmod.DB)) for n in nec],
            len(v5.get_sentence_vectors("offer", off["offer_id"], MODEL_TAG, db_path=appmod.DB)))


# ── 751 リンクを開いても同意を記録しない・押したときだけ 1 回 ──────────────────────────────────────────────
def test_t751_link_open_does_not_consent(world):
    assert appmod.TERMS_VERSION == "2026-12"
    c = appmod.app.test_client()
    r = _login(c, "new103@example.com")
    sid = _sid(c)
    evs = [e["type"] for e in le.get_events(actor=sid, db_path=appmod.DB)]
    assert evs == ["subject.created"] and _terms(sid) == []                         # 初回のログインは subject.created だけ
    assert r.status_code == 302 and r.headers["Location"].startswith("/policy-update?next=")
    page = c.get(r.headers["Location"])
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and "<h1>プライバシーポリシーの確認</h1>" in html and 'id="later" href="/mypage?id=' in html
    assert _terms(sid) == [] and not appmod._policy_consented(sid) and not appmod._pc_send_allowed(sid)   # 画面を開いても記録しない
    assert c.get("/mypage").status_code == 200                                     # 「あとで」でも先へ（同じセッションでは、もう出さない）
    assert c.post("/api/my/policy_consent", json={}).status_code == 400              # 押す操作が無ければ記録しない
    assert _terms(sid) == []
    d = c.post("/api/my/policy_consent", json={"agree": True}).get_json()
    assert d == {"consented": True, "recorded": True, "terms_version": "2026-12"}
    assert c.post("/api/my/policy_consent", json={"agree": True}).get_json()["recorded"] is False
    assert _terms(sid) == ["2026-12"]                                              # 1 回だけ
    c2 = appmod.app.test_client()
    assert _login(c2, "new103@example.com").headers["Location"].startswith("/mypage")   # もう出さない
    assert [e["type"] for e in le.get_events(actor=sid, db_path=appmod.DB)] == ["subject.created", "terms.accepted"]
    assert "id=\"policyAgree\"" in TPL("register.html")                              # 登録のときに、もう一度確かめる


# ── 752 前の版だけの人には更新のお知らせ ─────────────────────────────────────────────────────────────────
def test_t752_old_version_sees_update(world):
    c = appmod.app.test_client()
    _login(c, "old103@example.com")
    sid = _sid(c)
    _old_consent(sid)
    c = appmod.app.test_client()
    r = _login(c, "old103@example.com")
    assert r.headers["Location"].startswith("/policy-update?next=")
    html = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "<h1>プライバシーポリシーが更新されました。</h1>" in html and "プライバシーポリシーの確認" not in html
    assert not appmod._pc_send_allowed(sid)                                         # 前の版だけでは送らない
    c.post("/api/my/policy_consent", json={"agree": True})
    c.post("/api/my/policy_consent", json={"agree": True})
    assert _terms(sid) == [OLD, "2026-12"] and appmod._pc_send_allowed(sid)


# ── 753 同意しないで登録：送らない → 同意すると計算する ────────────────────────────────────────────────
def test_t753_register_without_consent_sends_nothing(world, sends):
    _register("u1", agreed=False)
    assert _mine(sends) == [] and len(sends) == 0
    assert _terms("u1") == []
    assert _vec_counts("u1") == ([0], 0)
    assert world.get_bundle("u1", MODEL_TAG) is None or not (world.get_bundle("u1", MODEL_TAG) or {}).get("vectors")
    assert set(pc_wait.jobs_of("u1", db_path=appmod.DB)) == {"v4", "v5"}
    assert v5.get_doc("u1", db_path=appmod.DB) is not None                          # 登録（本文・台帳）は成立している
    assert any(e["type"] == "profile.structured" for e in le.get_events(actor="u1", db_path=appmod.DB))
    # 同意する → 待っていた計算をする
    r = _cli("u1").post("/api/my/policy_consent", json={"agree": True})
    assert r.status_code == 200 and _terms("u1") == ["2026-12"]
    assert len(_mine(sends)) > 0
    assert _vec_counts("u1") == ([1], 1)
    assert world.get_bundle("u1", MODEL_TAG)["vectors"]["will_symmetric"]
    assert pc_wait.jobs_of("u1", db_path=appmod.DB) == [] and pc_wait.count(db_path=appmod.DB) == 0
    n = len(sends)
    _cli("u1").post("/api/my/policy_consent", json={"agree": True})                 # 二度目は何もしない
    assert len(sends) == n


# ── 754 登録の画面で同意して確定：先に記録し、その場で計算 ─────────────────────────────────────────────
def test_t754_register_with_consent(world, sends, monkeypatch):
    order = []
    real_ingest = appmod._ingest_v4_from_flat
    monkeypatch.setattr(appmod, "_ingest_v4_from_flat",
                        lambda *a, **k: (order.append(("ingest", list(_terms("u1")))), real_ingest(*a, **k))[1])
    _register("u1", agreed=True)
    assert order == [("ingest", ["2026-12"])]                                      # 照合の計算より先に同意を記録
    assert len(_mine(sends)) > 0 and _vec_counts("u1") == ([1], 1)
    assert pc_wait.jobs_of("u1", db_path=appmod.DB) == []
    assert _terms("u1") == ["2026-12"]


# ── 755 編集：保存はする・計算は待つ ─────────────────────────────────────────────────────────────────
def _v4_person(store, sid):
    store.save_profile(sid, fields={"will_text": WILL, "state_have": STATE}, supporting_raw={},
                       supporting_redacted={}, pii_redaction_status="none", migrated_from=None, generation_status="ready")
    store.save_necessity(sid, MODEL_TAG, {"necessity_text": NEED, "gate_s": 0, "gate_u": 0, "p_sharpness": 0,
                                          "alpha": 1, "beta": 1, "evidence_span": ""})
    store.save_vectors(sid, MODEL_TAG, {"will_symmetric": [1.0, 0.0], "will_passage": [1.0, 0.0],
                                        "state_passage": [0.0, 1.0], "necessity_query": [1.0, 0.0]})


def test_t755_edit_saved_but_computation_waits(world, sends):
    _v4_person(world, "u4")
    _old_consent("u4")
    new_will = WILL + "（架空の書き足し）"
    r = _cli("u4").post("/api/profile/u4/core", json={"意志": new_will})
    assert r.status_code == 200, r.get_json()
    assert world.get_profile("u4")["will_text"] == new_will                        # 保存はする
    assert world.get_bundle("u4", MODEL_TAG)["vectors"]["will_symmetric"] == [1.0, 0.0]   # 前の数値のまま
    assert _mine(sends) == [] and len(sends) == 0
    assert "v4" in pc_wait.jobs_of("u4", db_path=appmod.DB)
    assert any(e["type"] == "profile.structured" for e in le.get_events(actor="u4", db_path=appmod.DB))   # 台帳は前と同じに書く
    _cli("u4").post("/api/my/policy_consent", json={"agree": True})
    assert len(_mine(sends)) > 0 and world.get_bundle("u4", MODEL_TAG)["vectors"]["will_symmetric"] != [1.0, 0.0]
    assert pc_wait.jobs_of("u4", db_path=appmod.DB) == []


# ── 756 再試行・backfill も同じ門 ─────────────────────────────────────────────────────────────────
def test_t756_retry_and_backfill_same_gate(world, sends):
    _v4_person(world, "u5")
    world.set_generation_status("u5", "error", error="架空")
    r = _cli("u5").post("/v4/seekers/u5/retry")
    assert r.status_code == 202 and len(sends) == 0 and "v4" in pc_wait.jobs_of("u5", db_path=appmod.DB)
    appmod._state_slot_job("u5")                                                    # 欄のベクトルの後追い
    assert len(sends) == 0 and "slots" in pc_wait.jobs_of("u5", db_path=appmod.DB)
    appmod._v5_sentence_job("u5", {"offer_id": "o1"})
    assert len(sends) == 0 and "v5" in pc_wait.jobs_of("u5", db_path=appmod.DB)
    # 必要像の無い人の再試行：サーバーで必要像を作らず、登録のやり直しへ（ジョブを起こさない）
    world.save_profile("u6", fields={"will_text": WILL}, supporting_raw={}, supporting_redacted={},
                       pii_redaction_status="none", migrated_from=None, generation_status="error")
    _record = appmod._record_policy_consent
    _record("u6", catch_up=False)
    r = _cli("u6").post("/v4/seekers/u6/retry")
    assert r.status_code == 409 and r.get_json()["register_url"] == "/register" and len(sends) == 0
    assert r.get_json()["error"] == appmod.NO_NECESSITY_RETRY


# ── 757 説明（v18・PC）：前の版だけの人がいる組は送らない → 同意すると作る ───────────────────────────────────
def _v18(monkeypatch, srv, allow="u1+u2"):
    monkeypatch.setenv("POX_EXPLAIN_BACKEND", "local_http")
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v18")
    monkeypatch.setenv("POX_EXPLANATION_ALLOWLIST", allow)
    monkeypatch.setenv("POX_EXPLANATION", "off")                                     # 表示のフラグは切ったまま
    monkeypatch.setenv("POX_DEBUG", "1")
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT", srv.url)
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT_KEY", F.KEY)
    monkeypatch.setenv("POX_EXPLAIN_ACCESS_ID", F.ACCESS[0])                         # 架空の通行証（偽の PC が見る）
    monkeypatch.setenv("POX_EXPLAIN_ACCESS_SECRET", F.ACCESS[1])
    XSV._CFG = None


def _people(monkeypatch):
    sp = copy.deepcopy(SY.all_pairs()["synL"])
    people = {"u1": sp["a"], "u2": sp["b"]}
    # 同意の判定は本物（_explanation_consented）。中身だけ架空の組にする
    monkeypatch.setattr(appmod, "_explain_input", lambda s: people.get(s) if appmod._explanation_consented(s) else None)
    monkeypatch.setattr(appmod, "_plain_name", {"u1": "架空一", "u2": "架空二"}.get)
    return people


def _generated(db):
    from db_connect import get_connection
    with get_connection(db) as con:
        return con.execute("SELECT need_subject, offer_subject FROM explanation_directions WHERE source='generated'").fetchall()


def test_t757_explanation_needs_current_consent(world, monkeypatch):
    srv = F.serve(RT.load(env={}, version="explain-v18"))
    try:
        _v18(monkeypatch, srv)
        _people(monkeypatch)
        assert XSV.policy_problem() is None
        appmod._record_policy_consent("u1", catch_up=False)
        _old_consent("u2")                                                          # 前の版だけ
        appmod._explanation_trigger("u1")
        appmod._explanation_trigger("u2")
        assert srv.posts == 0 and _generated(appmod.DB) == []
        Q.enqueue("u1", "u2", db_path=appmod.DB)                                    # 予定に残っていても
        XSV.drain(appmod._explain_ctx(), db_path=appmod.DB)
        assert srv.posts == 0 and Q.row("u1|u2", appmod.DB)["reason"] == "inputs"
        _cli("u2").post("/api/my/policy_consent", json={"agree": True})             # 押すと作る（同じスレッドで）
        XSV.enqueue_allowlist(db_path=appmod.DB)
        XSV.drain(appmod._explain_ctx(), db_path=appmod.DB)
        assert srv.posts > 0 and len(_generated(appmod.DB)) == 2
    finally:
        srv.shutdown()


# ── 758 同意していなくても、照合・申し出・承認は動く ───────────────────────────────────────────────────
def test_t758_matching_offer_approval_without_consent(world2, sends):
    n0 = len(sends)
    for sid in ("me", "c_full"):
        assert _terms(sid) == [] and not appmod._pc_send_allowed(sid)                # 誰も同意していない
    r = _cli("me").post("/v4/match", json={})
    groups = r.get_json()["groups"]
    assert r.status_code == 200 and ["c_full"] in [[x["candidate_id"] for x in g["results"]] for g in groups]   # 前に計算した数値で照合（test_t336 と同じ）
    assert len(sends) == n0                                                          # 照合は保存した数値だけを使う（送らない）
    import test_t68_screens as T68
    r = _cli("me").post("/approve", json={"to_id": "c_full", "channel": "profile"})  # 申し出
    assert r.status_code == 200 and T68._state("me", "c_full") == "pending_out"
    r = _cli("c_full").post("/approve", json={"to_id": "me"})                       # 承認
    assert r.status_code == 200 and T68._state("me", "c_full") == "connected"
    assert len(sends) == n0 and pc_wait.count(db_path=appmod.DB) == 0


# ── 759 外の AI に 1 回も送らない（鍵を置いても）─────────────────────────────────────────────────────
def test_t759_no_external_ai_even_with_key(world, monkeypatch, sends):
    import urllib.request
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-" + "x" * 40)                   # 架空の鍵
    opened = []
    real_open = urllib.request.urlopen

    def spy(req, *a, **k):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        opened.append(url)
        assert url.startswith("http://127.0.0.1"), url                              # 手元（偽の PC）のほかへは出さない
        return real_open(req, *a, **k)
    monkeypatch.setattr(urllib.request, "urlopen", spy)
    import migrate_v4
    monkeypatch.setattr(migrate_v4, "ensure_migrated", lambda *a, **k: pytest.fail("移行で必要像を作らない"))
    srv = F.serve(RT.load(env={}, version="explain-v18"))
    try:
        _v18(monkeypatch, srv)
        _people(monkeypatch)
        _register("u1", agreed=True)                                                # 登録
        _register("u2", agreed=True)
        _v4_person(world, "u4")
        appmod._record_policy_consent("u4", catch_up=False)
        assert _cli("u4").post("/api/profile/u4/core", json={"意志": WILL + "（架空）"}).status_code == 200   # 編集
        assert _cli("u1").post("/v4/match", json={}).status_code in (200, 404)        # 照合（移行はしない）
        world.save_profile("u7", fields={"will_text": WILL}, supporting_raw={}, supporting_redacted={},
                           pii_redaction_status="none", migrated_from="v3", generation_status="error")
        appmod._record_policy_consent("u7", catch_up=False)
        assert _cli("u7").post("/v4/seekers/u7/retry").status_code == 409           # 移行の人の再試行（必要像を作らない）
        assert _cli("u1").post("/match", json={"seeker_id": "u1"}).status_code in (404, 405)
        XSV.enqueue_allowlist(db_path=appmod.DB)
        XSV.drain(appmod._explain_ctx(), db_path=appmod.DB)                          # 説明（PC だけ）
        assert srv.posts > 0
    finally:
        srv.shutdown()
    assert all(u.startswith("http://127.0.0.1") for u in opened)
    import necessity_gen
    with pytest.raises(necessity_gen.ServerGenerationDisabled):
        necessity_gen.generate_necessity({"will_text": WILL})
    import connection_layer
    with pytest.raises(ValueError):
        connection_layer.run_matching({"id": "a"}, [{"id": "b"}], judge_fn=None)


# ── 760 外の AI の URL が無い ────────────────────────────────────────────────────────────────────
AI_HOSTS = ("api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com", "api-inference.huggingface.co",
            "router.huggingface.co", "api.mistral.ai", "api.cohere", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")


def test_t760_no_external_ai_url_in_loaded_code():
    loaded = sorted({os.path.abspath(m.__file__) for m in list(sys.modules.values())
                     if getattr(m, "__file__", None) and os.path.abspath(m.__file__).startswith(ROOT)
                     and os.sep + "tests" + os.sep not in os.path.abspath(m.__file__)})
    assert os.path.join(ROOT, "app.py") in loaded and len(loaded) >= 20
    for f in loaded + [os.path.join(ROOT, "src", n) for n in ("connection_layer.py", "matching_engine_live.py",
                                                                "necessity_gen.py", "migrate_v4.py", "db_v4.py")]:
        src = open(f, encoding="utf-8").read()
        for h in AI_HOSTS:
            assert h not in src, (os.path.relpath(f, ROOT), h)
    assert "ANTHROPIC_API_KEY" not in open(os.path.join(ROOT, "render.yaml"), encoding="utf-8").read()
    assert not hasattr(appmod, "post_match") and "/match" not in {r.rule for r in appmod.app.url_map.iter_rules()}


# ── 761 説明の版の門 ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("backend,version,why", [
    ("local_http", None, "version"),                 # 既定 explain-v07
    ("local_http", "explain-v07", "version"),
    ("local_http", "explain-v17", "version"),
    ("hf_jobs", None, "version"),
    ("hf_jobs", "explain-v18", "backend"),
])
def test_t761_explain_policy_gate(world, monkeypatch, backend, version, why):
    srv = F.serve(RT.load(env={}, version="explain-v18"))
    try:
        _v18(monkeypatch, srv)
        monkeypatch.setenv("POX_EXPLAIN_BACKEND", backend)
        if version:
            monkeypatch.setenv("POX_EXPLAIN_VERSION", version)
        else:
            monkeypatch.delenv("POX_EXPLAIN_VERSION")
        monkeypatch.setenv("POX_EXPLAIN_JOBS_PERMITTED", "1")
        monkeypatch.setenv("POX_EXPLAIN_JOBS_PER_MONTH", "1")
        monkeypatch.setenv("HF_TOKEN", "hf_" + "x" * 30)
        monkeypatch.setenv(XSV.DRAIN_TOKEN_ENV, DRAIN)
        XSV._CFG = None
        monkeypatch.setattr(XSV, "drain", lambda *a, **k: pytest.fail("作らない"))
        _people(monkeypatch)
        for s in ("u1", "u2"):
            appmod._record_policy_consent(s, catch_up=False)
        assert XSV.policy_problem() == why
        appmod._explanation_trigger("u1")
        appmod._explain_kick()
        assert Q.counts(appmod.DB) == {} and srv.posts == 0
        c = appmod.app.test_client()
        r = c.post("/ops/explanations/drain", headers={XSV.DRAIN_HEADER: DRAIN}, json={"enqueue": True})
        assert r.status_code == 200 and r.get_json() == {"started": False, "policy": why}
        r = c.post("/ops/explanations/replay", headers={XSV.DRAIN_HEADER: DRAIN}, json={"a": "u1", "b": "u2"})
        assert r.status_code == 409 and r.get_json()["policy"] == why
        st = c.get("/ops/explanations/status", headers={XSV.DRAIN_HEADER: DRAIN}).get_json()
        assert st["policy"] == why and Q.counts(appmod.DB) == {} and srv.posts == 0
        assert Q.launches("hf_jobs", db_path=appmod.DB)["today"] == 0
        assert why in XSV.POLICY_REASONS
    finally:
        srv.shutdown()


def test_t761b_v18_local_http_generates(world, monkeypatch):
    srv = F.serve(RT.load(env={}, version="explain-v18"))
    try:
        _v18(monkeypatch, srv)
        monkeypatch.setenv(XSV.DRAIN_TOKEN_ENV, DRAIN)
        _people(monkeypatch)
        assert XSV.policy_problem() is None
        appmod._record_policy_consent("u1", catch_up=False)
        appmod._record_policy_consent("u2")                                         # 押すと積んで、すぐ作る（local_http）
        assert srv.posts > 0 and len(_generated(appmod.DB)) == 2
        st = appmod.app.test_client().get("/ops/explanations/status", headers={XSV.DRAIN_HEADER: DRAIN}).get_json()
        assert st["policy"] == "ok"
    finally:
        srv.shutdown()
    # 起動のときの見回りも、ポリシーと合う版のときだけ
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert "if _xsv.policy_problem() is None:" in src.split("_xsv.start_scheduler(")[0][-300:]


# ── 762 noindex ─────────────────────────────────────────────────────────────────────────────
def test_t762_noindex_on_profile_pages(world):
    c = appmod.app.test_client()
    for path in ("/u/h_nobody", "/profile/nobody", "/api/profile/nobody", "/api/timeline/nobody"):
        r = c.get(path)
        assert r.headers.get("X-Robots-Tag") == appmod.NOINDEX, path
    assert c.get("/privacy").headers.get("X-Robots-Tag") is None                    # ほかのページは前のまま
    assert "Disallow: /u/" not in appmod.ROBOTS_TXT                                 # 印を読めるように robots.txt では止めない


# ── 763 §1 の文 ─────────────────────────────────────────────────────────────────────────────
def test_t763_section1_sentences_on_each_screen(world):
    privacy = plain(appmod.app.test_client().get("/privacy").get_data(as_text=True))
    for s in SENTENCES["privacy.html"]:
        assert s in privacy, s[:30]
    c = appmod.app.test_client()
    _login(c, "first103@example.com")
    first = plain(c.get("/policy-update").get_data(as_text=True))
    for s in SENTENCES["policy_update.html (初めて)"]:
        assert s in first, s[:30]
    sid = _sid(c)
    _old_consent(sid)
    c = appmod.app.test_client()
    _login(c, "first103@example.com")
    upd = plain(c.get("/policy-update").get_data(as_text=True))
    for s in SENTENCES["policy_update.html (更新)"]:
        assert s in upd, s[:30]
    login = plain(appmod.app.test_client().get("/login").get_data(as_text=True))
    for s in SENTENCES["login.html"]:
        assert s in login, s[:30]
    # 指示書103 §1-5 の 1 つ目は追補1 §3-2 で替えた（前の文は入れない）
    assert "登録したプロフィールは、ほかの利用者に公開されます。" not in first
    assert "あなたの操作で削除できます" not in privacy and "接続に結びついていない時点の記録は削除できます。" not in privacy


# ── 764 ポリシーの本文は、103 の組の外は前のまま ─────────────────────────────────────────────────────
def test_t764_privacy_edits_only(world):
    now = TPL("privacy.html")
    main = subprocess.run(["git", "show", "747b707:templates/privacy.html"], cwd=ROOT, capture_output=True, text=True)
    if main.returncode == 0:
        assert revert_103(now) == main.stdout
    assert len(PRIVACY_EDITS) == 10
    assert "2026年11月" not in now and now.count("2026年12月") == 2


# ── 765 門は 1 つ ─────────────────────────────────────────────────────────────────────────────
def test_t765_one_gate():
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    body = lambda name: src.split(f"def {name}(")[1].split("\ndef ")[0]  # noqa: E731
    for job in ("_v4_async_job", "_v5_sentence_job", "_state_slot_job"):
        assert "_pc_send_allowed(" in body(job), job
    assert "return _policy_consented(sid)" in body("_pc_send_allowed")
    assert "if not _explanation_consented(sid):\n        return None" in body("_explain_input")            # 説明の入力も同意で止まる
    assert "return _policy_consented(sid)" in body("_explanation_consented")
    # PC に送る（埋め込みの）呼び出しは、この 3 つのジョブと、同意の後の計算・必要像の記録（best-effort）の中だけ
    calls = [m.start() for m in re.finditer(r"_default_embed|vectorize_profile_v4\(|vectorize_necessity\(", src)]
    owners = set()
    for i in calls:
        owners.add(re.findall(r"\ndef (\w+)\(", src[:i])[-1])
    assert owners <= {"_v4_async_job", "_v5_sentence_job", "_state_slot_job", "_pc_catch_up",
                      "_publish_necessity_best_effort", "_explanation_background"}, owners
