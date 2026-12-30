"""指示書107（テスト 799 の Postgres の分）：同じ承認が 2 つ同時に届く・二人が同時に申請する・二人が同時に接続を終える
ときに、一つの成立・一つの終わりに、お知らせがちょうど一つか。テストのファイルではない（test_t107 が DATABASE_URL を付けて
別のプロセスで動かす）。架空の人だけ。

表は schema._PG_DDL のうち、台帳・申請・印・旧接続と、お知らせ（notices。一意の決まり 2 つも）だけを作る。
押すのは別々のプロセス（それぞれの接続）。お知らせを書くのは app.py と同じ形（成立・終わりを書いた呼び出しだけが、同じ鍵の中で）。
結果は数だけを JSON で 1 行。"""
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
import notices as N  # noqa: E402
import schema  # noqa: E402
import subject_ledger as SL  # noqa: E402

DB = "pg"
TABLES = ("ledger_events", "connection_requests", "connection_marks", "vessels", "notices")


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


def _hooks(frm, to):
    """app.py の _notice_hooks と同じ（db_path だけ違う）。"""
    return {"on_requested": lambda rid: N.add_request(to, frm, rid, db_path=DB),
            "on_established": lambda ev: N.add_connected(to, frm, ev["seq"], db_path=DB)}


def _approve(frm, to):
    return ledger.approve(frm, to, db_path=DB, **_hooks(frm, to))


def _approve_worker(frm, to, go):
    go.wait()
    _approve(frm, to)


def _close_worker(who, other, go):
    go.wait()
    ledger.close_connection(who, other, by=who, db_path=DB,
                            on_closed=lambda ev: N.add_closed(other, who, ev["seq"], db_path=DB))


def _rows(a, b, kind):
    with db_connect.get_connection(DB) as con:
        return con.execute("SELECT COUNT(*) FROM notices WHERE kind=%s AND ((subject_id=%s AND other_id=%s) OR "
                           "(subject_id=%s AND other_id=%s))", (kind, a, b, b, a)).fetchone()[0]


def _pair(type_, a, b):
    return [e for e in le.get_events(type_=type_, db_path=DB) if {e["payload"].get("a"), e["payload"].get("b")} == {a, b}]


def _run(procs):
    [p.start() for p in procs]
    [p.join(60) for p in procs]
    assert all(p.exitcode == 0 for p in procs), [p.exitcode for p in procs]


def main(rounds=5):
    _setup()
    ctx = mp.get_context("fork")
    out = {"postgres": True, "same_twice": [], "both_apply": [], "close_both": []}
    for i in range(rounds):
        a, b = f"pg7_s{i}_a", f"pg7_s{i}_b"
        _register(a, b)
        _approve(a, b)                                                     # a の申請（b に「まだ開いていない」）
        go = ctx.Barrier(2)
        _run([ctx.Process(target=_approve_worker, args=(b, a, go)) for _ in range(2)])   # b の同じ承認が 2 つ同時に
        out["same_twice"].append([len(_pair("connection.established", a, b)), _rows(a, b, N.KIND_CONNECTED),
                                  _rows(a, b, N.KIND_REQUEST), len(N.live(a, db_path=DB)), len(N.live(b, db_path=DB))])
        go = ctx.Barrier(2)                                                # 二人が同時に終える
        _run([ctx.Process(target=_close_worker, args=(a, b, go)), ctx.Process(target=_close_worker, args=(b, a, go))])
        out["close_both"].append([len(_pair("connection.closed", a, b)), _rows(a, b, N.KIND_CLOSED),
                                  _rows(a, b, N.KIND_CONNECTED)])
        a, b = f"pg7_m{i}_a", f"pg7_m{i}_b"
        _register(a, b)
        go = ctx.Barrier(2)
        _run([ctx.Process(target=_approve_worker, args=(a, b, go)),        # 二人が同時に申請する
              ctx.Process(target=_approve_worker, args=(b, a, go))])
        out["both_apply"].append([len(_pair("connection.established", a, b)), _rows(a, b, N.KIND_CONNECTED),
                                  _rows(a, b, N.KIND_REQUEST)])
    out["chain"] = le.verify_chain(db_path=DB)["ok"]
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()
