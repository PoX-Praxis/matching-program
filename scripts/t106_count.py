"""指示書106 順0 の 1・2：本番の DB を読むだけで、人数と組の数だけを出す（名前・id・文は出さない）。

KAORU が自分の PC で 1 回だけ実行する（Code は本番の DB につながない）:

    py scripts\\t106_count.py

- 接続先（Render の External Database URL）は画面の問いに貼る。入力は表示されず、どこにも書かない
  （環境変数 DATABASE_URL があればそれを使う）
- 接続は読み取り専用（PGOPTIONS で default_transaction_read_only=on。最初に transaction_read_only が on かを確かめ、
  on でなければ何も数えずに止まる）。書き込みの SQL は 1 つも無い。app.py を import しない（起動時の表の作成を走らせない）
- 判定は本番と同じ関数（`src/registration.py` の `registered_ids`。台帳の profile.structured の最新の content_hash がある人）

出す数（JSON）:
  directory_listed                 登録者一覧に出ている人（profiles_v4 と auth_identities がある人。/seekers と同じ母集団）
  directory_listed_unregistered    そのうち profile.structured が無い人
  pending_pairs                    申請中の組（向きごと。目的ごとの行は 1 つにまとめる）
  pending_applicant_unregistered   そのうち申請した人が未登録
  pending_recipient_unregistered   そのうち申請を受けた人が未登録
  pending_either_unregistered      そのうちどちらかが未登録
  pending_unregistered_people      未登録のまま申請中の組にいる人（申請した側・受けた側の別なく、重ねない）
  mutual_pending_pairs             二人とも承認したのに成立していない組（二人の組で 1 つ）
  mutual_pending_both_registered   そのうち二人とも登録済み（いまの受信箱でもう一度承認すれば成立する）
  mutual_pending_some_unregistered そのうちどちらかが未登録

テスト（架空の人）では `--sqlite <ファイル>` で SQLite を読む。
"""
import argparse
import getpass
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))


def _rows(con, sql, args=()):
    return con.execute(sql, args).fetchall()


def count(con) -> dict:
    """読むだけで数える。con は db_connect の接続（execute(sql, args).fetchall()）。"""
    from registration import registered_ids
    reg = registered_ids(json.loads(r[0]) for r in _rows(
        con, "SELECT payload_json FROM ledger_events WHERE type = %s ORDER BY seq ASC", ("profile.structured",)))
    listed = {r[0] for r in _rows(con, "SELECT p.id FROM profiles_v4 p JOIN auth_identities a ON a.subject_id = p.id")}
    pend = {(r[0], r[1]) for r in _rows(con, "SELECT from_subject, to_subject FROM connection_requests WHERE status = 'pending'")}
    un = lambda s: s not in reg                                                  # noqa: E731
    mutual = {frozenset(p) for p in pend if (p[1], p[0]) in pend}
    return {
        "directory_listed": len(listed),
        "directory_listed_unregistered": sum(1 for s in listed if un(s)),
        "pending_pairs": len(pend),
        "pending_applicant_unregistered": sum(1 for f, _t in pend if un(f)),
        "pending_recipient_unregistered": sum(1 for _f, t in pend if un(t)),
        "pending_either_unregistered": sum(1 for f, t in pend if un(f) or un(t)),
        "pending_unregistered_people": len({s for p in pend for s in p if un(s)}),
        "mutual_pending_pairs": len(mutual),
        "mutual_pending_both_registered": sum(1 for m in mutual if not any(un(s) for s in m)),
        "mutual_pending_some_unregistered": sum(1 for m in mutual if any(un(s) for s in m)),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="指示書106 順0：人数と組の数だけを読む（書かない）")
    ap.add_argument("--sqlite", help="テスト用：SQLite のファイルを読む（本番では使わない）")
    a = ap.parse_args(argv)
    if a.sqlite:
        os.environ.pop("DATABASE_URL", None)
    else:
        url = os.environ.get("DATABASE_URL") or getpass.getpass("External Database URL（表示されません）: ").strip()
        if not url:
            print("接続先がありません。何もしていません。", file=sys.stderr)
            return 2
        os.environ["DATABASE_URL"] = url
        os.environ["PGOPTIONS"] = (os.environ.get("PGOPTIONS", "") + " -c default_transaction_read_only=on").strip()
    import db_connect
    con = db_connect.get_connection(a.sqlite or "pox.db")
    try:
        if db_connect.is_postgres():
            ro = con.execute("SHOW transaction_read_only").fetchone()
            if not ro or str(ro[0]).lower() != "on":
                print("読み取り専用になっていないので、止めました（何も数えていません）。", file=sys.stderr)
                return 3
        out = count(con)
    finally:                                       # commit しない（読んだだけ）。閉じる
        inner = getattr(con, "_conn", None) or getattr(con, "_con", None)
        try:
            inner.rollback()
        finally:
            inner.close()
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
