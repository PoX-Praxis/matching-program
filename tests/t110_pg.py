"""指示書110（テスト 823 の Postgres の分）：同じ下書きの確定が別々のプロセスから同時に届いても、効くのは 1 回だけか。
同じ送り手・同じ鍵のメッセージが同時に届いても 1 通だけか。テストのファイルではない（test_t110 が DATABASE_URL を付けて
別のプロセスで動かす）。架空の人だけ。

表は schema._PG_DDL のうち、下書き・台帳・メッセージ（一意の決まり messages_client_key も）だけを作る。
確定は app.py の confirm_draft と同じ形（人ごとの鍵 → 下書きを読み直す → 確定していれば何も書かない → 台帳 → 確定にする）。
結果は数だけ。"""
import multiprocessing as mp
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src")]

import db_connect  # noqa: E402

assert db_connect.is_postgres(), "DATABASE_URL が要る"
import drafts  # noqa: E402
import ledger_events as le  # noqa: E402
import messages  # noqa: E402
import schema  # noqa: E402
import subject_ledger as SL  # noqa: E402

DB = "pg"
TABLES = ("ledger_events", "declaration_drafts", "messages")
N_PROC = 6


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
        con.execute(schema.MESSAGES_KEY_INDEX)


def _confirm(draft_id, sid):
    """app.py の confirm_draft の骨組み（同じ鍵・同じ順）。"""
    with drafts.confirm_lock(sid, db_path=DB):
        d = drafts.get_draft(draft_id, db_path=DB)
        if d["status"] == "confirmed":
            return "already"
        SL.publish_profile_structured(sid, {"will_text": f"{sid} の架空の意志"}, actor=sid, db_path=DB)
        time.sleep(0.3)                                    # 台帳を書いてから確定にするまでの間（ほかの確定はここで待つ）
        drafts.set_status(draft_id, "confirmed", db_path=DB)
        return "done"


def _confirm_worker(draft_id, sid, go, q):
    go.wait()
    q.put(_confirm(draft_id, sid))


def _send_worker(go, q):
    go.wait()
    q.put(messages.send_message("p_a", "p_b", "架空の同時の文", db_path=DB, client_key="k_pg_same_000001")["id"])


def _run(target, args):
    go, q = mp.Event(), mp.Queue()
    ps = [mp.Process(target=target, args=args + (go, q)) for _ in range(N_PROC)]
    [p.start() for p in ps]
    time.sleep(0.5)
    go.set()
    [p.join(60) for p in ps]
    assert all(p.exitcode == 0 for p in ps), [p.exitcode for p in ps]
    return [q.get(timeout=5) for _ in ps]


def main():
    _setup()
    d = drafts.save_draft("p_a", {"will_text": "架空"}, db_path=DB)
    draft_id = d["draft_id"] if isinstance(d, dict) else d
    got = _run(_confirm_worker, (draft_id, "p_a"))
    structured = [e for e in le.get_events(type_="profile.structured", actor="p_a", db_path=DB)]
    assert sorted(got) == ["already"] * (N_PROC - 1) + ["done"], got
    assert len(structured) == 1, len(structured)
    assert drafts.get_draft(draft_id, db_path=DB)["status"] == "confirmed"
    # ほかの人の確定は待たない（人ごとの鍵）：p_a の鍵を持ったまま、p_b は確定できる
    d2 = drafts.save_draft("p_b", {"will_text": "架空"}, db_path=DB)
    d2 = d2["draft_id"] if isinstance(d2, dict) else d2
    with drafts.confirm_lock("p_a", db_path=DB):
        t0 = time.time()
        assert _confirm(d2, "p_b") == "done" and time.time() - t0 < 5
    ids = _run(_send_worker, ())
    with db_connect.get_connection(DB) as con:
        n = con.execute("SELECT COUNT(*) FROM messages WHERE from_id='p_a' AND client_key='k_pg_same_000001'").fetchone()[0]
    assert n == 1 and len(set(ids)) == 1, (n, ids)
    print(f"PG-OK confirm={len(structured)} already={got.count('already')} messages={n}")


if __name__ == "__main__":
    mp.set_start_method("fork")
    main()
