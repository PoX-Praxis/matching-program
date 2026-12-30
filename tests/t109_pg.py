"""指示書109（テスト 782）：Postgres で、二人同時に押しても connection.closed が 1 件か・受けないにした直後の申請と承認が
通らないか。テストのファイルではない（test_t109 が DATABASE_URL を付けて別のプロセスで動かす）。架空の人だけ。

表は schema._PG_DDL のうち、台帳・申請・印・旧接続の 4 つだけを作る（手元の Postgres に pgvector が無くてもよい）。
押すのは別々のプロセス（それぞれの接続）。結果は数だけを JSON で 1 行。
引数 approve のときは、承認で成立を書くときの同時押しだけ（テスト 795）：同じ承認が 2 つ同時に届く／二人が同時に申請する。"""
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src")]

import db_connect  # noqa: E402

assert db_connect.is_postgres(), "DATABASE_URL が要る"
import ledger  # noqa: E402
import ledger_events as le  # noqa: E402
import schema  # noqa: E402
import subject_ledger as SL  # noqa: E402

DB = "pg"
TABLES = ("ledger_events", "connection_requests", "connection_marks", "vessels")


def _setup():
    with db_connect.get_connection(DB) as con:
        for t in TABLES:
            con.execute(f"DROP TABLE IF EXISTS {t}")
    for ddl in schema._PG_DDL:
        head = ddl.split("(")[0]
        if any(f"EXISTS {t}" in head for t in TABLES):
            with db_connect.get_connection(DB) as con:
                con.execute(ddl)
    with db_connect.get_connection(DB) as con:
        for col in ("predicted_role", "channel", "match_run_id", "offer_message", "purpose_id", "necessity_ref",
                    "offer_ref", "element_ref"):
            con.execute(f"ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS {col} TEXT")


def _register(*sids):
    for s in sids:
        SL.publish_profile_structured(s, {"will_text": f"{s} の架空の意志 {time.time_ns()}"}, actor=s, db_path=DB)


def _pair(type_, a, b):
    return [e for e in le.get_events(type_=type_, db_path=DB) if {e["payload"].get("a"), e["payload"].get("b")} == {a, b}]


def _pending(frm, to):
    with db_connect.get_connection(DB) as con:
        return con.execute("SELECT COUNT(*) FROM connection_requests WHERE from_subject=%s AND to_subject=%s "
                           "AND status='pending'", (frm, to)).fetchone()[0]


def _blocked(a, b):
    with db_connect.get_connection(DB) as con:
        return con.execute("SELECT COUNT(*) FROM connection_marks WHERE subject_id=%s AND other_id=%s AND kind='blocked'",
                           (a, b)).fetchone()[0] == 1


def _press_close(args):
    who, other, go = args
    go.wait()
    return ledger.close_connection(who, other, by=who, db_path=DB)["closed"]


def _close_worker(who, other, go, q):
    go.wait()
    q.put(ledger.close_connection(who, other, by=who, db_path=DB)["closed"])


def _decline_block_worker(go):
    go.wait()
    ledger.decline_request("pg_ra", "pg_rb", db_path=DB, block=True)


def _close_block_worker(go):
    go.wait()
    ledger.close_connection("pg_sa", "pg_sb", by="pg_sa", db_path=DB, block=True)


def _b_worker(frm, to, recreate, go):
    go.wait()
    if recreate:
        _register(frm)
    for _ in range(5):
        ledger.approve(frm, to, db_path=DB)


def _approve_worker(frm, to, go):
    go.wait()
    ledger.approve(frm, to, db_path=DB)


def _connected(a, b):
    return ledger.is_connected(a, b, db_path=DB) and ledger.is_connected(b, a, db_path=DB)


def approve_main(rounds=5):
    """同じ承認が 2 つ同時に届く・二人が同時に申請する。組ごとに connection.established の数と、二人ともつながっているか。"""
    _setup()
    ctx = mp.get_context("fork")
    out = {"postgres": True, "same_twice": [], "both_apply": []}
    for i in range(rounds):
        a, b = f"pg_s{i}_a", f"pg_s{i}_b"
        _register(a, b)
        ledger.approve(a, b, db_path=DB)                          # a の申請
        go = ctx.Barrier(2)
        _run([ctx.Process(target=_approve_worker, args=(b, a, go)) for _ in range(2)])   # b の同じ承認が 2 つ同時に
        out["same_twice"].append([len(_pair("connection.established", a, b)), _connected(a, b)])
        a, b = f"pg_m{i}_a", f"pg_m{i}_b"
        _register(a, b)
        go = ctx.Barrier(2)
        _run([ctx.Process(target=_approve_worker, args=(a, b, go)),                   # 二人が同時に申請する
              ctx.Process(target=_approve_worker, args=(b, a, go))])
        out["both_apply"].append([len(_pair("connection.established", a, b)), _connected(a, b)])
    out["chain"] = le.verify_chain(db_path=DB)["ok"]
    print(json.dumps(out, sort_keys=True))


def _run(procs):
    [p.start() for p in procs]
    [p.join(60) for p in procs]
    assert all(p.exitcode == 0 for p in procs), [p.exitcode for p in procs]


def main():
    _setup()
    ctx = mp.get_context("fork")
    out = {"postgres": True}
    # 二人同時に、それぞれ何回も押す
    _register("pg_a", "pg_b")
    ledger.approve("pg_a", "pg_b", db_path=DB)
    assert ledger.approve("pg_b", "pg_a", db_path=DB)["established"] is True
    go, q = ctx.Barrier(8), ctx.Queue()
    _run([ctx.Process(target=_close_worker, args=(("pg_a", "pg_b") if i % 2 else ("pg_b", "pg_a")) + (go, q))
          for i in range(8)])
    got = [q.get(timeout=10) for _ in range(8)]
    ev = _pair("connection.closed", "pg_a", "pg_b")
    out["close"] = {"events": len(ev), "true": got.count(True),
                    "by_is_actor": bool(ev) and all(e["payload"]["by"] == e["actor"] for e in ev),
                    "keys": sorted(ev[0]["payload"]) if ev else [], "chain": le.verify_chain(db_path=DB)["ok"]}
    # 見送って受けないにするのと、作り直した B の申請が同時に
    _register("pg_ra", "pg_rb")
    ledger.approve("pg_rb", "pg_ra", db_path=DB)
    go = ctx.Barrier(5)
    _run([ctx.Process(target=_decline_block_worker, args=(go,))] +
         [ctx.Process(target=_b_worker, args=("pg_rb", "pg_ra", i == 0, go)) for i in range(4)])
    out["block_race"] = {"pending": _pending("pg_rb", "pg_ra"), "established": len(_pair("connection.established", "pg_ra", "pg_rb")),
                         "blocked": _blocked("pg_ra", "pg_rb"), "chain": le.verify_chain(db_path=DB)["ok"]}
    # 終えて受けないにするのと、B の承認・申請が同時に
    _register("pg_sa", "pg_sb")
    ledger.approve("pg_sa", "pg_sb", db_path=DB)
    ledger.approve("pg_sb", "pg_sa", db_path=DB)
    go = ctx.Barrier(5)
    _run([ctx.Process(target=_close_block_worker, args=(go,))] +
         [ctx.Process(target=_b_worker, args=("pg_sb", "pg_sa", False, go)) for _ in range(4)])
    out["close_block_race"] = {"pending": _pending("pg_sb", "pg_sa"),
                               "established": len(_pair("connection.established", "pg_sa", "pg_sb")),
                               "closed": len(_pair("connection.closed", "pg_sa", "pg_sb")),
                               "blocked": _blocked("pg_sa", "pg_sb"), "chain": le.verify_chain(db_path=DB)["ok"]}
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    approve_main() if sys.argv[1:] == ["approve"] else main()
