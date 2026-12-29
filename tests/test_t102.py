"""指示書102 順1：本番の流れが PC の AI（explain-v18）に頼む道（設定・送る中身・入口の守り・止まり方・古い説明を消す・PC の道具）。
架空の文だけ（synthetic_v1 の組と、このファイルで書いた架空の文）。偽の PC の AI は tests/t102_fake.py。モデルは動かさない。"""
import copy
import hashlib
import json
import os
import sys
import tempfile
import tomllib

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
T88 = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
LOCAL_EXPLAIN = os.path.join(ROOT, "deploy", "local_explain")
for _p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), HERE, T88, LOCAL_EXPLAIN):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import explain_queue as Q  # noqa: E402
import explain_service as XSV  # noqa: E402
import explanation as X  # noqa: E402
import explanation_store as S  # noqa: E402
import t102_fake as F  # noqa: E402
from explain_pipeline import pc_endpoint as PE  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from explain_pipeline import write as WR  # noqa: E402
from test_t95 import KEYS_MAIN  # noqa: E402
from test_t96 import KEY_V12, KEY_V13  # noqa: E402
from test_t97 import KEY_V14  # noqa: E402
from test_t99 import KEY_V15  # noqa: E402
from test_t100 import BEHAVIOR_MAIN, DISPLAY_MAIN, KEY_V16, _behavior_digest, _display_digest  # noqa: E402
from test_t101 import KEY_V17  # noqa: E402

KEY_V18 = "explain-v18:fe029f73b3c384d238"            # 頭だけ（全部は test_t733 で数える）
ENVS = ("POX_EXPLAIN_BACKEND", "POX_EXPLAIN_VERSION", "POX_EXPLAIN_ENDPOINT", "POX_EXPLAIN_ENDPOINT_KEY", "POX_EXPLAIN_ACCESS_ID",
        "POX_EXPLAIN_ACCESS_SECRET", "POX_EXPLANATION_ALLOWLIST", "POX_EXPLANATION", "POX_EXPLAIN_JOBS_PERMITTED",
        "POX_EXPLAIN_JOBS_PER_MONTH", RT.CELLS_ENV, RT.BOUND_ENV, RT.STRIP_ENV, *RT.PLACEMENT_ENV.values())
# 架空の、渡さない欄の文（このファイルで書いた。経験・意志（なぜ）・背景）
SUPPORT = {"経験": "架空の経験として青い灯台の模型を三年作った", "意志_なぜ": "架空の理由として緑の風車を残したい",
           "背景": "架空の背景として紫の港町で育った"}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for n in ENVS:
        monkeypatch.delenv(n, raising=False)
    XSV._CFG = None
    yield
    XSV._CFG = None


@pytest.fixture
def db():
    p = os.path.join(tempfile.mkdtemp(), "t.db")
    import schema
    schema.init(p)
    return p


def _people(pid="synS", support=False):
    sp = copy.deepcopy(SY.all_pairs()[pid])
    if support:
        for s in ("a", "b"):
            if sp[s].get("schema_version") == "v5":
                sp[s]["supporting_material"] = dict(SUPPORT)
    return {"u1": sp["a"], "u2": sp["b"]}


def _ctx(people, hook=None):
    def name(s):
        if hook:
            hook()
        return {"u1": "架空一", "u2": "架空二"}.get(s)
    return XSV.Context(lambda s: people.get(s), name)


def _env(monkeypatch, srv=None, url=None, key=F.KEY, access=F.ACCESS, version="explain-v18", allow="u1+u2"):
    monkeypatch.setenv("POX_EXPLAIN_BACKEND", "local_http")
    monkeypatch.setenv("POX_EXPLAIN_VERSION", version)
    monkeypatch.setenv("POX_EXPLANATION_ALLOWLIST", allow)
    monkeypatch.setenv("POX_EXPLANATION", "allowlist")
    monkeypatch.setenv("POX_DEBUG", "1")
    u = url or (srv.url if srv else "http://127.0.0.1:9")
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT", u)
    if key:
        monkeypatch.setenv("POX_EXPLAIN_ENDPOINT_KEY", key)
    if access and access[0]:
        monkeypatch.setenv("POX_EXPLAIN_ACCESS_ID", access[0])
    if access and access[1]:
        monkeypatch.setenv("POX_EXPLAIN_ACCESS_SECRET", access[1])
    XSV._CFG = None


def _rows(db, sql, args=()):
    from db_connect import get_connection
    with get_connection(db) as con:
        return con.execute(sql, args).fetchall()


def _generated(db):
    return _rows(db, "SELECT need_subject, offer_subject, as_of_digest, direction_json, meta_json FROM explanation_directions "
                     "WHERE source='generated'")


def _records(db):
    """記録（予定の行・回の記録・向きの meta）の文字。説明そのもの（direction_json）は保存するものなので数えない。"""
    out = [str(x or "") for r in _rows(db, "SELECT record_json, reason FROM explanation_queue") for x in r]
    out += [str(r[0] or "") for r in _rows(db, "SELECT record_json FROM explanation_batches")]
    out += [str(r[0] or "") for r in _rows(db, "SELECT meta_json FROM explanation_directions")]
    return "\n".join(out)


def _pieces(people, n=8):
    out = set()

    def walk(o):
        if isinstance(o, str):
            t = "".join(o.split())
            if len(t) >= n and not t.isascii():
                out.update(t[i:i + n] for i in range(0, len(t) - n + 1, 3))
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(people)
    return out


def _no_text(db, people):
    rec = _records(db)
    return sum(1 for p in _pieces(people) if p in rec) == 0


# ── 733：explain-v18 の設定・版の鍵（既定ではない・v17 と違うのはモデル・エンジン・生成・入力・表示・PC の設定だけ）──
def test_t733_v18_version():
    cfg = RT.load(env={}, version="explain-v18")
    assert RT.load(env={})["version"]["id"] == "explain-v07" and cfg["version"]["id"] == "explain-v18"      # 既定ではない
    key = RT.version_key(cfg, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    assert key.startswith(KEY_V18) and len(key) == len("explain-v18:") + 64
    assert RT.is_pc(cfg) and not RT.is_pc(RT.load(env={}, version="explain-v17"))
    assert RT.display(cfg) == X.D102_VERSION == "d102-v1" and RT.DISPLAYS == ("d100-v1", "d101-v1", "d102-v1")
    assert RT.write(cfg) == "w100-v1" and RT.write_max_tokens(cfg) == 300 and RT.question_max_tokens(cfg) == 1000
    assert RT.questions(cfg) == "q95-v3" and RT.pc(cfg) == {"call_timeout_seconds": 90, "stale_minutes": 30, "max_failures": 5}
    rec = RT.version_record(cfg, "local_http")
    assert rec["display"] == "d102-v1" and rec["inputs"] == "i102-v1" and RT.INPUT_RULES["i102-v1"] == ("supporting_material",)
    v17 = RT.load(env={}, version="explain-v17")
    for part in ("prompts",):                                                     # 質問・書く段のプロンプトは v17 と同じ
        assert cfg[part] == v17[part]
    same = ("cells", "bound_for_no_purpose", "strip_label_words", "guards", "questions", "write", "write_max_tokens")
    assert {k: cfg["pipeline"][k] for k in same} == {k: v17["pipeline"][k] for k in same}
    assert set(cfg["pipeline"]) - set(v17["pipeline"]) == {"inputs"}
    assert {k for k in cfg["pipeline"] if cfg["pipeline"][k] != v17["pipeline"].get(k)} == {"question_max_tokens", "display", "inputs"}
    # 版の鍵に入る：モデル・エンジン・生成の設定・入力の規則・表示の規則（一つずつ変えると鍵が変わる）
    for (sec, k), val in {("model", "sha256"): "0" * 64, ("model", "revision"): "x", ("model", "file"): "x.gguf",
                          ("engine", "commit"): "x", ("engine", "image"): "x", ("engine", "build"): 1, ("generation", "top_k"): 2,
                          ("generation", "seed"): 1, ("generation", "temperature"): 0.1, ("pipeline", "display"): "d101-v1",
                          ("pipeline", "question_max_tokens"): 4000}.items():
        c = copy.deepcopy(cfg)
        c[sec][k] = val
        assert RT.version_key(c, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) != key, (sec, k)
    c = copy.deepcopy(cfg)
    c["pipeline"].pop("inputs")                                                   # 入力の規則も鍵に入る（無い形は load で断る：test_t745）
    with pytest.raises(ValueError):
        RT.version_key(c, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    # 置き場所（GPU に載せる層の数）は鍵に入らない
    c = copy.deepcopy(cfg)
    c["server"]["n_gpu_layers"] = 56
    assert RT.version_key(c, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == key


# ── 734：送る中身は、PC の試しの推論先（NemotronWriteEndpoint）と一字同じ ─────────────────────────────────────
def test_t734_body_same_as_nemotron_write_endpoint():
    from t88_endpoint import NemotronWriteEndpoint
    t88 = tomllib.load(open(os.path.join(T88, "config.toml"), "rb"))
    cfg = RT.load(env={}, version="explain-v18")
    # モデル・エンジン・生成の値は試し（8〜12 回目）と同じ
    for k in ("name", "revision", "file", "sha256", "bytes", "quant"):
        assert cfg["model"][k] == t88["model"][k], k
    assert cfg["model"]["repo"] == t88["model"]["official"]
    for k in ("name", "commit", "build", "image", "port"):
        assert cfg["engine"][k] == t88["engine"][k], k
    for k in ("temperature", "top_k", "top_p", "min_p", "seed", "repeat_penalty", "enable_thinking"):
        assert cfg["generation"][k] == t88["generation"][k] and type(cfg["generation"][k]) is type(t88["generation"][k]), k
    assert cfg["generation"]["ctx_size"] == t88["server"]["ctx_size"] and cfg["generation"]["parallel"] == t88["server"]["parallel"]
    old = NemotronWriteEndpoint("http://127.0.0.1:9", {"model": t88["model"], "generation": t88["generation"]})
    new = PE.PcHttp(cfg, "http://127.0.0.1:9", F.KEY)
    head = WR.template().split("@@")[0]
    cases = [("架空の質問の文", name, {"name": name, "schema": s}) for name, s in sorted(QS.SCHEMAS.items())]
    cases.append((head + "架空の書く段の文", WR.SCHEMA_NAME, {"name": WR.SCHEMA_NAME, "schema": WR.SCHEMA}))
    for prompt, name, schema in cases:
        for mt in (1000, 300):
            a, b = old.body(prompt, mt, schema), new.body(prompt, mt, schema)
            assert json.dumps(a, ensure_ascii=False, sort_keys=False) == json.dumps(b, ensure_ascii=False, sort_keys=False), name
    # 送らないもの：選ぶ段（スキーマ無し）・考える深さ・書く段のスキーマで別のプロンプト・知らない形
    for args in (("x", 10, None), ("x", 10, cases[0][2], "low"), ("x", 10, cases[-1][2]), ("x", 10, {"name": "other", "schema": {}})):
        with pytest.raises(ValueError):
            new.body(*args)


# ── 735：入口の守り（鍵・通行証がそろわないと起動しない・1 回も送らない）──────────────────────────────────────
def test_t735_startup_stops_and_zero_sends(monkeypatch, db):
    srv = F.serve()
    people = _people()
    bad = [dict(url="https://pc.example.invalid", access=None),                     # 通行証なし
           dict(url="https://pc.example.invalid", access=(F.ACCESS[0], None)),      # 片方だけ
           dict(url="https://pc.example.invalid", access=(None, F.ACCESS[1])),
           dict(url="https://pc.example.invalid", key=None),                        # 鍵なし
           dict(url="https://pc.example.invalid", key="k" * 31),                    # 鍵が短い
           dict(url="http://pc.example.invalid"),                                   # http の外の口
           dict(url="https://user:pw@pc.example.invalid"),                          # URL に秘密
           dict(srv=srv, key=None)]                                                 # 手元でも鍵は要る
    for kw in bad:
        for n in ENVS:
            monkeypatch.delenv(n, raising=False)
        _env(monkeypatch, **kw)
        with pytest.raises(SystemExit) as e:
            XSV.startup_check()
        assert F.KEY not in str(e.value) and F.ACCESS[1] not in str(e.value) and "example" not in str(e.value)
        if kw.get("key", F.KEY):                                                     # 鍵がある形は、作る口でも送らない
            Q.enqueue("u1", "u2", db_path=db)
            r = XSV.drain(_ctx(people), db_path=db)
            assert r["made"] == 0 and r["reason"] in ("endpoint_url", "endpoint_http", "access_token", "endpoint_key")
    assert srv.posts == 0 and srv.paths == []
    assert Q.row("u1|u2", db)["status"] == "pending" and _generated(db) == []
    # hf_jobs に v18 は使えない
    for n in ENVS:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("POX_EXPLAIN_BACKEND", "hf_jobs")
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v18")
    monkeypatch.setenv(XSV.HF_TOKEN_ENV, "hf_" + "x" * 30)
    XSV._CFG = None
    with pytest.raises(SystemExit):
        XSV.startup_check()
    # v15〜v17 は前のまま本番の流れでは起動しない（書く段のプロンプトを選ぶ段に探して断る）
    for v in ("explain-v15", "explain-v16", "explain-v17"):
        for n in ENVS:
            monkeypatch.delenv(n, raising=False)
        _env(monkeypatch, srv=srv, version=v)
        with pytest.raises(SystemExit):
            XSV.startup_check()
    # よい形：外の https は鍵と通行証の両方・手元は鍵だけ
    assert PE.endpoint_problem("https://pc.example.invalid", F.KEY, *F.ACCESS) is None
    assert PE.endpoint_problem(srv.url, F.KEY, None, None) is None
    for n in ENVS:
        monkeypatch.delenv(n, raising=False)
    _env(monkeypatch, url="https://pc.example.invalid")
    st = XSV.startup_check()
    assert st["backend"] == "local_http" and st["version"].startswith("explain-v18:")
    assert srv.posts == 0
    srv.shutdown()


def test_t735b_endpoint_problem_table():
    k = F.KEY
    table = [("https://h.invalid", k, "i", "s", None), ("https://h.invalid", k, None, "s", "access_token"),
             ("https://h.invalid", k, "i", None, "access_token"), ("https://h.invalid", None, "i", "s", "endpoint_key"),
             ("https://h.invalid", "k" * 31, "i", "s", "endpoint_key"), ("http://h.invalid", k, "i", "s", "endpoint_http"),
             ("http://127.0.0.1:8090", k, None, None, None), ("http://localhost:8090", k, None, None, None),
             ("http://127.0.0.1:8090", None, None, None, "endpoint_key"), ("ftp://h.invalid", k, "i", "s", "endpoint_url"),
             ("", k, "i", "s", "endpoint_url"), ("https://h.invalid/?q=1", k, "i", "s", "endpoint_url"),
             ("https://a:b@h.invalid", k, "i", "s", "endpoint_url")]
    for url, key, aid, sec, want in table:
        assert PE.endpoint_problem(url, key, aid, sec) == want, (url, key and len(key), aid, sec)


# ── 736：送るヘッダ（鍵と通行証の両方・片方なら通行証を付けない）・使う口は 4 つだけ・転送に従わない ─────────────────
def test_t736_headers_paths_no_redirect():
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg)
    ep = PE.PcHttp(cfg, srv.url, F.KEY, *F.ACCESS)
    assert ep.healthy() and PE.check_engine(ep, cfg) is None
    names = lambda i: {h.lower() for h in srv.header_names[i]}                     # noqa: E731
    assert {"cf-access-client-id", "cf-access-client-secret", "x-api-key", "authorization"} <= names(-1)
    half = PE.PcHttp(cfg, srv.url, F.KEY, F.ACCESS[0], None)
    assert half.props() is None                                                      # 片方だけなら付けない（偽の Access が 403）
    assert "cf-access-client-id" not in names(-1) and "x-api-key" in names(-1)
    with pytest.raises(ValueError):
        ep._request("/v1/models")
    with pytest.raises(ValueError):
        ep._request("/completion", {})
    assert ep.timeout == 90                                                          # 1 回の待ち時間の上限
    # 転送：行き先（別の偽の AI）には何も届かない
    other = F.serve(cfg)
    srv.redirect = other.url + "/props"
    assert ep.props() is None and PE.check_engine(ep, cfg) == ["props"]
    with pytest.raises(PE.Unreachable) as e:
        ep.complete("架空の質問の文", 10, {"name": sorted(QS.SCHEMAS)[0], "schema": QS.SCHEMAS[sorted(QS.SCHEMAS)[0]]})
    assert str(e.value) == "http_302" and other.paths == [] and other.posts == 0
    srv.shutdown()
    other.shutdown()


# ── 737：止まり方（AI が途中で落ちる・遅い・鍵が違う・通行証が違う・モデルが違う）：保存しない・予定に残す・記録に文が無い ──
@pytest.mark.parametrize("case", ["drop", "late", "wrong_key", "wrong_access", "wrong_model", "wrong_ctx", "wrong_engine", "down"])
def test_t737_failures_keep_queue_and_no_text(monkeypatch, db, case):
    cfg = RT.load(env={}, version="explain-v18")
    props = F.props_of(cfg)
    if case == "wrong_model":
        props["model_path"] = "/models/other-model-Q4_K_M.gguf"
    if case == "wrong_ctx":
        props["default_generation_settings"]["n_ctx"] = 8192
    if case == "wrong_engine":
        props["build_info"] = "b9999-0123abcd"
    srv = F.serve(cfg, drop={5} if case == "drop" else (), slow={3: 1.5} if case == "late" else None, props=props)
    srv.down = case == "down"
    people = _people("synL")
    key = "z" * 40 if case == "wrong_key" else F.KEY
    access = (F.ACCESS[0], "e" * 64) if case == "wrong_access" else F.ACCESS
    _env(monkeypatch, srv=srv, key=key, access=access)
    XSV.startup_check()
    assert XSV.enqueue_for("u1", db_path=db) == 1
    ep = PE.PcHttp(cfg, srv.url, key, *access, timeout=0.5 if case == "late" else None)
    r = XSV.drain(_ctx(people), db_path=db, endpoint=ep)
    row = Q.row("u1|u2", db)
    assert r["made"] == 0 and _generated(db) == [] and row["status"] == "pending"
    if case in ("drop", "late"):
        assert r["results"][0]["status"] == "pending" and r["results"][0]["reason"].startswith("Unreachable")
        assert srv.posts > 0
    elif case == "down":
        assert r["reason"] == "endpoint_down" and srv.posts == 0
    else:
        assert r["reason"] == "engine_mismatch" and srv.posts == 0
        assert r["mismatch"] == {"wrong_key": ["props"], "wrong_access": ["props"], "wrong_model": ["model"],
                                 "wrong_ctx": ["n_ctx"], "wrong_engine": ["engine"]}[case]
    assert _no_text(db, people)
    assert F.KEY not in _records(db) and F.ACCESS[1] not in _records(db)
    # 戻ったら作る（同じ予定の行から）
    srv.drop, srv.slow, srv.down, srv.props = set(), {}, False, F.props_of(cfg)
    ep2 = PE.PcHttp(cfg, srv.url, F.KEY, *F.ACCESS)
    r2 = XSV.drain(_ctx(people), db_path=db, endpoint=ep2)
    assert r2["made"] == 1 and Q.row("u1|u2", db)["status"] == "done" and len(_generated(db)) == 2
    assert _no_text(db, people)
    srv.shutdown()


# ── 738：続けて 5 回失敗したら自動のくり返しを止める・運営の口に数を出す・運営の口で積み直す ──────────────────────────
def test_t738_five_failures_hold_and_ops_status(monkeypatch, db):
    import app as appmod
    monkeypatch.setattr(appmod, "DB", db)
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg, drop=set(range(10000)))
    people = _people("synL")
    _env(monkeypatch, srv=srv)
    token = "d" * 40
    monkeypatch.setenv(XSV.DRAIN_TOKEN_ENV, token)
    assert XSV.enqueue_pair("u1", "u2", db_path=db) == "queued"
    ctx = _ctx(people)
    for i in range(5):
        r = XSV.drain(ctx, db_path=db)
        assert r["made"] == 0
    row = Q.row("u1|u2", db)
    assert row["status"] == "failed" and row["reason"] == Q.HELD and row["record"][Q.FAILS_KEY] == 5
    n_posts = srv.posts
    assert XSV.enqueue_for("u1", db_path=db) == 0 and XSV.enqueue_pair("u1", "u2", db_path=db) is None   # 自動では積まない
    XSV.drain(ctx, db_path=db)
    assert srv.posts == n_posts                                                     # 止めた組には送らない
    st = appmod.app.test_client().get("/ops/explanations/status", headers={XSV.DRAIN_HEADER: token}).get_json()
    assert st["failures"] == {"held": 1, "failing": 0, "max_consecutive_failures": 5, "max_failures": 5}
    assert "u1" not in json.dumps(st["failures"])
    # 運営の口（enqueue）で積み直す
    assert XSV.enqueue_allowlist(db_path=db) == 1 and Q.row("u1|u2", db)["status"] == "pending"
    srv.drop = set()
    assert XSV.drain(ctx, db_path=db)["made"] == 1 and Q.row("u1|u2", db)["status"] == "done"
    assert XSV.failure_status(db)["held"] == 0
    # v17 の運営の口は前のまま（failures の欄が無い）
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v17")
    XSV._CFG = None
    assert XSV.failure_status(db) is None
    st = appmod.app.test_client().get("/ops/explanations/status", headers={XSV.DRAIN_HEADER: token}).get_json()
    assert "failures" not in st
    srv.shutdown()


def test_t738b_failure_count_resets_after_success(db):
    Q.enqueue("u1", "u2", db_path=db)
    for i in range(3):
        Q.claim("u1|u2", db_path=db)
        assert Q.finish_failed("u1|u2", "pending", "Unreachable:x", 5, db_path=db) == "pending"
    assert Q.row("u1|u2", db)["record"][Q.FAILS_KEY] == 3
    Q.claim("u1|u2", db_path=db)
    Q.finish("u1|u2", "done", record={"counts": {}}, db_path=db)                       # 作れた回の記録には数が無い
    Q.enqueue("u1", "u2", db_path=db)
    Q.claim("u1|u2", db_path=db)
    Q.finish_failed("u1|u2", "failed", "questions", 5, db_path=db)
    assert Q.row("u1|u2", db)["record"][Q.FAILS_KEY] == 1 and Q.row("u1|u2", db)["status"] == "failed"


# ── 739：途中で止まった組は 30 分で予定に戻す（ほかの版は 90 分のまま）──────────────────────────────────────────
def test_t739_stale_30_minutes(monkeypatch, db):
    seen = []
    monkeypatch.setattr(Q, "reset_stale", lambda minutes=90, db_path="pox.db": seen.append(minutes) or 0)
    _env(monkeypatch)
    assert XSV._stale_minutes() == 30
    XSV.drain(_ctx({}), db_path=db)
    for v in ("explain-v17", "explain-v07"):
        monkeypatch.setenv("POX_EXPLAIN_VERSION", v)
        XSV._CFG = None
        assert XSV._stale_minutes() == 90
        XSV.drain(_ctx({}), db_path=db)
    assert seen == [30, 90, 90]


# ── 740：二重に保存しない・作っている途中に更新したら 1 回だけ作り直す ─────────────────────────────────────────
def test_t740_no_double_save_and_again_once(monkeypatch, db):
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg)
    people = _people("synS")
    _env(monkeypatch, srv=srv)
    fired = []

    def hook():
        if not fired and Q.row("u1|u2", db)["status"] == "running":
            fired.append(XSV.enqueue_pair("u1", "u2", db_path=db))                  # 作っている途中に、どちらかが更新した
    ctx = _ctx(people, hook)
    assert XSV.enqueue_for("u1", db_path=db) == 1 and XSV.enqueue_pair("u2", "u1", db_path=db) == "same"   # 同じ組は 1 行
    assert Q.counts(db) == {"pending": 1}
    r = XSV.drain(ctx, db_path=db)
    assert fired == ["again"] and r["made"] == 1 and Q.row("u1|u2", db)["status"] == "pending"
    first = srv.posts
    r = XSV.drain(ctx, db_path=db)
    assert r["made"] == 1 and Q.row("u1|u2", db)["status"] == "done" and srv.posts == 2 * first
    r = XSV.drain(ctx, db_path=db)
    assert r["pairs"] == 0 and srv.posts == 2 * first                                 # もう作らない
    rows = _generated(db)
    assert sorted((a, b) for a, b, *_ in rows) == [("u1", "u2"), ("u2", "u1")]        # 向きごとに 1 行
    assert XSV.enqueue_for("u1", db_path=db, ctx=ctx) == 0                            # いまの入力・いまの版はもうある
    srv.shutdown()


# ── 741：保存した後、同じ組の前の説明を消す・申請と承認の写しは残す ─────────────────────────────────────────────
def test_t741_old_explanations_deleted_renders_kept(monkeypatch, db):
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg)
    people = _people("synL")
    _env(monkeypatch, srv=srv)
    ctx = _ctx(people)
    XSV.enqueue_for("u1", db_path=db)
    assert XSV.drain(ctx, db_path=db)["made"] == 1
    before = {(a, b): d for a, b, d, *_ in _generated(db)}
    rid = S.save_offer_render("u1", "u2", "<p>架空の写し</p>", "<p>架空の写し</p>", "dg", db_path=db)
    with S._connect(db) as con:                                                      # 取り込んだ説明（generated でない）
        con.execute("INSERT INTO explanation_directions (need_subject, offer_subject, as_of_digest, direction_json, need_has_purposes, "
                    "source, created_at, updated_at, superseded) VALUES ('u1','u2','imported-1','{}',1,'imported','x','x',0)")
    people["u1"]["関心"] = list(people["u1"].get("関心") or []) + [{"文": "架空の関心として銀色の自転車を直したい"}]
    assert XSV.enqueue_for("u1", db_path=db, ctx=ctx) == 1
    assert XSV.drain(ctx, db_path=db)["made"] == 1
    after = {(a, b): d for a, b, d, *_ in _generated(db)}
    assert set(after) == set(before) and all(after[k] != before[k] for k in after)   # 向きごとに新しい 1 行だけ
    assert len(_rows(db, "SELECT 1 FROM explanation_renders WHERE id=%s", (rid,))) == 1
    assert len(_rows(db, "SELECT 1 FROM explanation_directions WHERE source='imported'")) == 1
    srv.shutdown()


# ── 742：経験・意志（なぜ）・背景は送らない・出さない。「縛られているもの」は本人が選んだ人だけ ──────────────────────────
def test_t742_support_not_sent_not_shown(monkeypatch, db):
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg)
    people = _people("synL", support=True)
    _env(monkeypatch, srv=srv)
    ctx = _ctx(people)
    assert "supporting_material" not in ctx.inputs_of("u1") and "supporting_material" in people["u1"]
    XSV.enqueue_for("u1", db_path=db)
    assert XSV.drain(ctx, db_path=db)["made"] == 1
    sent = json.dumps(srv.bodies, ensure_ascii=False)
    saved = json.dumps([r[3] for r in _generated(db)], ensure_ascii=False)
    get = XSV.direction_getter(ctx, db_path=db)
    card = S.card_for("u1", "u2", db_path=db, direction_of=get)
    html = X.render_symbolic(card, names=("架空一", "架空二"))
    for t in SUPPORT.values():
        for piece in (t[:8], t[-8:]):
            assert piece not in sent and piece not in saved and piece not in html and piece not in _records(db)
    assert "日にち・場所・人数などの条件が合うかは、AI では確かめられていません。" in html and 'data-display="d102-v1"' in html
    # 規則の無い版（v17）は、渡された入力のまま（この版では経験の欄が流れに入る）
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v17")
    XSV._CFG = None
    assert ctx.inputs_of("u1") == people["u1"]
    from explain_pipeline import fields as FL
    assert SUPPORT["経験"] in json.dumps(FL.person_fields(ctx.inputs_of("u1"), "A"), ensure_ascii=False)
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v18")
    XSV._CFG = None
    got = json.dumps(FL.person_fields(ctx.inputs_of("u1"), "A"), ensure_ascii=False)
    assert all(t not in got for t in SUPPORT.values())
    srv.shutdown()


def test_t742b_bound_only_when_chosen(monkeypatch):
    import app as appmod
    import v5
    doc = {"purposes": [], "supporting_material": dict(SUPPORT), "関心": []}
    monkeypatch.setattr(appmod, "_explanation_consented", lambda sid: True)
    monkeypatch.setattr(v5, "get_doc", lambda sid, db_path=None: doc)
    monkeypatch.setattr(v5, "live_necessities_v5", lambda sid, db_path=None: [])
    monkeypatch.setattr(v5, "latest_offer", lambda sid, db_path=None: {})
    monkeypatch.setattr(appmod, "get_profile_view", lambda sid, db_path=None: {"state_bound": "架空の縛りとして夜は灯台の番をする",
                                                                               "state_have": "架空の持ち物として古い望遠鏡"})
    _env(monkeypatch)
    ctx = appmod._explain_ctx()
    for allowed in (False, True):
        monkeypatch.setattr(appmod, "_explanation_bound_allowed", lambda sid, a=allowed: a)
        person = ctx.inputs_of("u1")
        assert "supporting_material" not in person and person["現状"]["持っているもの"]
        assert bool(person["現状"]["縛られているもの"]) is allowed
        full = appmod._explain_input("u1")
        assert full["supporting_material"]["経験"] == SUPPORT["経験"]               # 本番の入力の形は前のまま（外すのは v18 の流れの入口）
        assert XSV.tag(person) in XSV.tags(full) and XSV.tag(full) in XSV.tags(full)  # 承認時の写しはどちらの形でも比べられる


# ── 743：同意していない人・許可リストに無い組には 1 回も送らない ──────────────────────────────────────────────
def test_t743_no_consent_or_not_allowlisted_zero_sends(monkeypatch, db):
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg)
    people = _people("synL")
    _env(monkeypatch, srv=srv, allow="u3+u4")
    assert XSV.enqueue_for("u1", db_path=db) == 0 and XSV.enqueue_pair("u1", "u2", db_path=db) is None
    Q.enqueue("u1", "u2", db_path=db)                                                # 許可リストに無い組の行が残っていても
    r = XSV.drain(_ctx(people), db_path=db)
    assert r["pairs"] == 0 and Q.row("u1|u2", db)["status"] == "skipped" and Q.row("u1|u2", db)["reason"] == "not_allowlisted"
    _env(monkeypatch, srv=srv, allow="u1+u2")
    no_consent = {"u1": people["u1"], "u2": None}
    assert XSV.enqueue_for("u1", db_path=db, ctx=_ctx(no_consent)) == 0
    Q.enqueue("u1", "u2", db_path=db)
    r = XSV.drain(_ctx(no_consent), db_path=db)
    assert r["pairs"] == 0 and Q.row("u1|u2", db)["reason"] == "inputs"
    assert srv.posts == 0 and srv.paths == []
    srv.shutdown()


# ── 744：POX_EXPLAIN_BACKEND を消すと 1 回も送らない（おかしいときの止め方 ①）──────────────────────────────────────
def test_t744_backend_unset_stops(monkeypatch, db):
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg)
    people = _people("synL")
    _env(monkeypatch, srv=srv)
    XSV.enqueue_for("u1", db_path=db)
    monkeypatch.delenv("POX_EXPLAIN_BACKEND")
    XSV._CFG = None
    assert XSV.startup_check() == {"backend": "off"}
    assert XSV.enqueue_for("u1", db_path=db) == 0 and XSV.drain(_ctx(people), db_path=db) == {"backend": "off"}
    assert srv.posts == 0 and srv.paths == [] and Q.row("u1|u2", db)["status"] == "pending"
    srv.shutdown()


# ── 745：入力の規則・as-of・版の鍵と表示（v06〜v17 は main と同じ）─────────────────────────────────────────────
def test_t745_inputs_rule_and_main_unchanged(monkeypatch):
    cfg = RT.load(env={}, version="explain-v18")
    p = _people("synL", support=True)["u1"]
    assert RT.used_inputs(p, cfg) == {k: v for k, v in p.items() if k != "supporting_material"}
    assert RT.used_inputs(p, RT.load(env={}, version="explain-v17")) is p and RT.used_inputs(None, cfg) is None
    v4 = _people("synS")["u2"]
    assert RT.used_inputs(v4, cfg) == v4                                              # v4 の人には欄が無い
    for bad in ({"inputs": "i102-v2"}, {"inputs": None}):
        c = copy.deepcopy(cfg)
        c["pipeline"].update(bad)
        if bad["inputs"] is None:
            c["pipeline"].pop("inputs")
        with pytest.raises(ValueError):
            RT.inputs(c)
    c = copy.deepcopy(RT.load(env={}, version="explain-v17"))
    c["pipeline"]["inputs"] = "i102-v1"
    with pytest.raises(ValueError):
        RT.inputs(c)                                                                  # PC に頼む版でなければ入力の規則は付けない
    keys = {**KEYS_MAIN, "explain-v12": KEY_V12, "explain-v13": KEY_V13, "explain-v14": KEY_V14, "explain-v15": KEY_V15,
            "explain-v16": KEY_V16, "explain-v17": KEY_V17}
    for v, k in keys.items():
        c = RT.load(env={}, version=v)
        assert RT.version_key(c, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k, v
        assert RT.display(c) != "d102-v1" and not RT.is_pc(c) and "inputs" not in RT.version_record(c, "local_http") and RT.pc(c) is None
        monkeypatch.setenv("POX_EXPLAIN_VERSION", v)
        XSV._CFG = None
        assert XSV._display_d102() is False and XSV._stale_minutes() == 90
    assert set(RT.VERSIONS) == set(keys) | {"explain-v18"}
    monkeypatch.delenv("POX_EXPLAIN_VERSION")
    XSV._CFG = None
    keep = (X.DISPLAY_D101, X.DISPLAY_D102)
    X.DISPLAY_D101, X.DISPLAY_D102 = (lambda: False), (lambda: False)
    try:
        assert _display_digest() == DISPLAY_MAIN                                     # 表示の規則を切ったときは main と 1 バイトも同じ
    finally:
        X.DISPLAY_D101, X.DISPLAY_D102 = keep
    assert _behavior_digest() == BEHAVIOR_MAIN


# ── 746：表示 d102-v1 は d101-v1 に一文を足しただけ ────────────────────────────────────────────────────────────
def test_t746_d102_is_d101_plus_one_sentence(monkeypatch, db):
    cfg = RT.load(env={}, version="explain-v18")
    srv = F.serve(cfg)
    people = _people("synL")
    _env(monkeypatch, srv=srv)
    ctx = _ctx(people)
    XSV.enqueue_for("u1", db_path=db)
    XSV.drain(ctx, db_path=db)
    card = S.card_for("u1", "u2", db_path=db, direction_of=XSV.direction_getter(ctx, db_path=db))
    keep = (X.DISPLAY_D101, X.DISPLAY_D102)
    try:
        X.DISPLAY_D101, X.DISPLAY_D102 = (lambda: False), (lambda: True)
        h102 = X.render_symbolic(card, names=("架空一", "架空二"))
        X.DISPLAY_D101, X.DISPLAY_D102 = (lambda: True), (lambda: False)
        h101 = X.render_symbolic(card, names=("架空一", "架空二"))
    finally:
        X.DISPLAY_D101, X.DISPLAY_D102 = keep
    s = X.D102_TEXT["about_conditions"]
    assert h102.count(s) == 1 and s not in h101 and X.is_d101(h102) and X.is_d101(h101)
    assert h102.replace(f'<p class="ex-ab-last">{s}</p>', "").replace('data-display="d102-v1"', 'data-display="d101-v1"') == h101
    srv.shutdown()


# ── 747：PC の道具（explain_ai.py）：起動の引数・鍵は引数に入れない・127.0.0.1 だけ・説明に要らない口を閉じる ─────────────────
def test_t747_explain_ai_command_and_key(tmp_path):
    import explain_ai as AI
    import t88_common as T88C
    cfg = AI.config()
    t88 = tomllib.load(open(os.path.join(T88, "config.toml"), "rb"))
    env = {AI.KEY_NAME: F.KEY, "POX_MODEL_DIR": str(tmp_path)}
    args = AI.server_args(cfg, env)
    old = T88C.server_args(t88, f"/models/{t88['model']['file']}", int(t88["engine"]["port"])) + [str(x) for x in t88["t95"]["server_extra"]]
    assert sorted(args) == sorted(old + ["--no-slots"])                               # 試しの 6〜12 回目と同じ ＋ slots を閉じる
    assert "--no-webui" in args and "--api-key" not in args and "--metrics" not in args and "--props" not in args
    cmd, cache = AI.docker_command(cfg, env)
    joined = " ".join(cmd)
    assert F.KEY not in joined and "LLAMA_API_KEY=" not in joined
    assert ["-e", "LLAMA_API_KEY"] == cmd[cmd.index("LLAMA_API_KEY") - 1:cmd.index("LLAMA_API_KEY") + 1]
    assert "127.0.0.1:8090:8080" in cmd and "--restart" in cmd and cmd[cmd.index("--restart") + 1] == "unless-stopped"
    assert cfg["engine"]["image"] in cmd and AI.NAME == "pox-explain" and AI.T88_NAME == "pox-t88"
    assert AI.port({"POX_EXPLAIN_AI_PORT": "8123"}) == 8123
    assert AI.server_args(cfg, {"POX_EXPLAIN_N_GPU_LAYERS": "56"})[AI.server_args(cfg, {}).index("-ngl") + 1] == "56"
    # 鍵：無ければ作る（48 文字）・あればそのまま・画面に出さない
    p = str(tmp_path / ".env")
    open(p, "w").write("POX_MODEL_DIR=/x\n")
    k1, made1 = AI.ensure_key(p)
    k2, made2 = AI.ensure_key(p)
    assert made1 and not made2 and k1 == k2 and len(k1) >= 32 and AI.load_env(p)["POX_MODEL_DIR"] == "/x"
    assert open(os.path.join(LOCAL_EXPLAIN, ".gitignore")).read().split() == [".env", "cuda_cache/"]
    src = open(os.path.join(LOCAL_EXPLAIN, "explain_ai.py"), encoding="utf-8").read()
    assert "print(key" not in src and "say(key" not in src and "cloudflared tunnel" not in src
    assert "tunnel_state" in src and "POX_QWEN3" not in src and "POX_EMBED" not in src           # トンネルと照合の AI は見るだけ


def test_t747b_explain_ai_status_reads_only(monkeypatch):
    import explain_ai as AI
    cfg = AI.config()
    srv = F.serve(cfg, access=None)
    calls = []
    monkeypatch.setattr(AI, "run", lambda cmd, **kw: calls.append(cmd[:2]) or None)
    monkeypatch.setattr(AI, "port", lambda env: srv.server_port)
    d = AI.status_data(cfg, {AI.KEY_NAME: F.KEY, "POX_MATCH_AI_HEALTH": srv.url + "/health"})
    a = d["ai"]
    assert a["health"] and a["keyless_refused"] and a["props"] and a["model_ok"] and a["n_ctx_ok"] and a["engine_ok"]
    assert d["match_ai"] and d["key_in_env"] and d["gpu"] is None and d["enough"] is False
    assert AI.status_data(cfg, {AI.KEY_NAME: F.KEY})["match_ai"] is None                   # 口を書いていなければ見ない
    assert all(c[0] in ("docker", "nvidia-smi", "pgrep", "tasklist") for c in calls)
    assert not any(c[:2] in (["docker", "run"], ["docker", "stop"], ["docker", "rm"]) for c in calls)   # 見るだけ
    assert F.KEY not in json.dumps(d)
    srv.shutdown()


# ── 748：順2 の試し（run_t102.py step2）を偽の AI で通す：5 組・途中で AI を 1 回止める・二重の保存 0・記録に文 0 ────────
def test_t748_run_t102_step2_on_fake(monkeypatch, tmp_path, capsys):
    import explain_ai as AI
    import run_t102 as R
    cfg = AI.config()
    srv = F.serve(cfg, access=None, slow={i: 0.01 for i in range(2000)})
    monkeypatch.setattr(AI, "load_env", lambda path=None: {AI.KEY_NAME: F.KEY, "POX_EXPLAIN_AI_PORT": str(srv.server_port)})
    ok = {"ai": {"container": True, "health": True, "keyless_refused": True, "props": True, "model_ok": True, "n_ctx_ok": True,
                 "engine_ok": True}, "t88_running": False, "tunnel": False, "match_ai": True, "enough": True, "key_in_env": True,
          "gpu": {"name": "架空の GPU", "total_mib": 8192, "free_mib": 900}, "ram": {"total_mib": 32000, "free_mib": 9000}}
    monkeypatch.setattr(AI, "status_data", lambda cfg=None, env=None: copy.deepcopy(ok))
    monkeypatch.setattr(R, "LOCAL", str(tmp_path / "t102"))
    monkeypatch.setattr(R, "T100", str(tmp_path / "t100"))
    monkeypatch.setattr(R, "INTERRUPT_DELAY", 0)
    monkeypatch.setattr(R, "POLL", 0.01)
    monkeypatch.setattr(R, "container_log", lambda: "")
    restarted = []

    def restart():
        srv.drop.add(srv.posts + 1)                                                  # 次の呼び出しで切れる（AI を止めた代わり）
        restarted.append(srv.posts)
        return True
    monkeypatch.setattr(R, "restart_ai", restart)
    for n in (*ENVS, "POX_DEBUG"):                                                   # setup_env が書く環境変数を、テストの後に戻す
        monkeypatch.setenv(n, "x")
        monkeypatch.delenv(n)
    s = R.step2()
    assert restarted and s["stopped_after_done"] >= 2 and s["queued"] == 5 and s["saved_pairs"] == 5
    assert s["saves"] == {"directions": 10, "rows": 10, "double": 0} and s["text_in_records"] == 0
    assert s["queue"].get("done") == 5 and len(s["drains"]) >= 2 and s["vs_t100"]["no_t100"] == 5 and s["t100_experience"] is None
    assert any("pending" in d["results"] for d in s["drains"])                       # 止めた組は予定に残り、次の回で作った
    out = capsys.readouterr().out
    assert "二重の保存 0" in out and "記録に架空の文: 0" in out
    for t in _pieces(R.people()[0]):
        assert t not in out
    # 11 回目の記録（同じ形）と比べる：同じ組 5
    db = os.path.join(str(tmp_path / "t102"), "step2", "pox.db")
    XSV2 = R.setup_env("http://127.0.0.1:9", F.KEY)
    cards = R.made_cards(db, R.context(XSV2), XSV2)
    for pid in R.FIVE:
        os.makedirs(tmp_path / "t100" / pid)
        json.dump({"cards": cards[pid]}, open(tmp_path / "t100" / pid / "cards.json", "w", encoding="utf-8"), ensure_ascii=False)
    assert R.compare_t100(cards) == {"same": 5, "different": 0, "different_experience": 0, "no_t100": 0}
    t = R.count_t100()
    assert set(t) == set(R.FIVE) and all(v["experience"] == 0 for v in t.values())
    # 違う組：経験を根拠にした組がある組だけ数える
    c2 = copy.deepcopy(cards)
    p0 = next(p for p in c2["synL"]["A"]["purposes"] if p["elements"])
    p0["elements"][0]["need_ref"] = "B.state.経験"
    json.dump({"cards": c2["synL"]}, open(tmp_path / "t100" / "synL" / "cards.json", "w", encoding="utf-8"), ensure_ascii=False)
    assert R.compare_t100(cards) == {"same": 4, "different": 1, "different_experience": 1, "no_t100": 0}
    assert R.count_t100()["synL"]["experience"] == 1
    srv.shutdown()


def test_t748b_run_t102_stops_without_ai(monkeypatch, tmp_path, capsys):
    import explain_ai as AI
    import run_t102 as R
    monkeypatch.setattr(R, "LOCAL", str(tmp_path / "t102"))
    monkeypatch.setattr(AI, "load_env", lambda path=None: {})
    with pytest.raises(SystemExit):
        R.step2()                                                                    # 鍵が無い
    monkeypatch.setattr(AI, "load_env", lambda path=None: {AI.KEY_NAME: F.KEY})
    base = {"ai": {"health": False}, "t88_running": False, "enough": True}
    for patch in ({}, {"ai": {"health": True}, "t88_running": True}, {"ai": {"health": True}, "enough": False}):
        monkeypatch.setattr(AI, "status_data", lambda cfg=None, env=None, p=patch: {**base, **p})
        with pytest.raises(SystemExit):
            R.step2()
    assert not os.path.exists(tmp_path / "t102" / "step2" / "pox.db")              # 作り始めない
    out = capsys.readouterr().out
    assert F.KEY not in out


# ── 749：README は 1 枚・1 つの枠に 1 つの命令・おかしいときの 3 つ・秘密を書かない ─────────────────────────────────────
def test_t749_readme():
    t = open(os.path.join(LOCAL_EXPLAIN, "README.md"), encoding="utf-8").read()
    blocks = t.split("```")[1::2]
    assert blocks and all(len([x for x in b.strip().splitlines() if x.strip()]) == 1 for b in blocks)
    assert len(t.splitlines()) <= 80
    for s in ("POX_EXPLAIN_BACKEND", "鍵と通行証を替える", "作り直す", "docker stop pox-t88", "py explain_ai.py status",
              "py run_t102.py step2", "py run_t102.py step3b", "py run_t102.py step3c"):
        assert s in t, s
    assert "trycloudflare" not in t and "https://" not in t and "hf_" not in t
    for n in ("run_t102.py", "explain_ai.py"):
        src = open(os.path.join(LOCAL_EXPLAIN, n), encoding="utf-8").read()
        assert "DATABASE_URL" not in src or 'os.environ.pop("DATABASE_URL"' in src
        assert "local_explain" not in open(os.path.join(ROOT, "render.yaml"), encoding="utf-8").read()


# ── 750：本番の側は試しの道具を読まない・HF Jobs の道は前のまま・本番の既定は explain-v07 ────────────────────────────
def test_t750_production_untouched():
    from explain_pipeline import hf_job as HJ
    assert "pc_endpoint.py" not in " ".join(HJ.CODE) and "explain_v18.toml" not in " ".join(HJ.CODE)
    assert RT.load(env={})["version"]["id"] == "explain-v07"
    for f in ("src/explain_service.py", "scripts/explain_pipeline/pc_endpoint.py", "scripts/explain_pipeline/runtime.py", "app.py"):
        src = open(os.path.join(ROOT, f), encoding="utf-8").read()
        assert "t88_nemotron_pc" not in src and "local_explain" not in src and "run_t102" not in src, f
    assert XSV.jobs_permitted() is False
    ry = open(os.path.join(ROOT, "render.yaml"), encoding="utf-8").read()
    assert "explain-v18" not in ry and "POX_EXPLAIN_ACCESS" not in ry
    sha = hashlib.sha256(open(os.path.join(ROOT, "config", "explain_v18.toml"), "rb").read()).hexdigest()
    assert len(sha) == 64
