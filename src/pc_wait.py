"""PC に文を送るのを待っている人の印（指示書103 §2-3）。

いまの版のポリシーに同意していない人の文は、新しく PC（照合の計算・接続の説明）に送らない。送る代わりに、ここに
「待っている」印だけを残す（主体の id・待っている計算の種類・時刻だけ。文は持たない）。同意したら、待っていた計算を
して印を消す。

待っている計算の種類（jobs。同じものは 1 つにまとめる）:
  "v4"          … 全文ベクトル（vectorize_profile_v4）と現状の欄ごとのベクトル
  "v5"          … 文単位ベクトル（必要像の文・与え像の文・向かう先・関心）と現状の欄ごとのベクトル
  "slots"       … 現状の欄ごとのベクトルだけ（照合の画面の裏の作り足し）
  "nec:<id>"    … 必要像の 1:N 台帳のベクトル（v4 の編集・再試行の経路で、記録だけ先にしたもの）
"""
import json
from datetime import datetime, timezone

from db_connect import get_connection, is_postgres

DDL = """CREATE TABLE IF NOT EXISTS pc_send_waiting (
    subject_id TEXT PRIMARY KEY,
    since      TEXT NOT NULL,
    jobs       TEXT NOT NULL
)"""


def _connect(db_path="pox.db"):
    con = get_connection(db_path)
    if not is_postgres():
        con.execute(DDL)
        con.commit()
    return con


def mark(sid, job, db_path="pox.db"):
    """待っている印を付ける（すでにあれば、計算の種類を足す。時刻は前のまま）。"""
    if not sid or not job:
        return
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connect(db_path) as con:
        r = con.execute("SELECT jobs FROM pc_send_waiting WHERE subject_id=%s", (sid,)).fetchone()
        if r is None:
            con.execute("INSERT INTO pc_send_waiting (subject_id, since, jobs) VALUES (%s, %s, %s) "
                        "ON CONFLICT (subject_id) DO NOTHING", (sid, now, json.dumps([job])))
            return
        jobs = json.loads(r[0] or "[]")
        if job not in jobs:
            con.execute("UPDATE pc_send_waiting SET jobs=%s WHERE subject_id=%s", (json.dumps(jobs + [job]), sid))


def jobs_of(sid, db_path="pox.db"):
    """待っている計算の種類（印が無ければ空）。"""
    with _connect(db_path) as con:
        r = con.execute("SELECT jobs FROM pc_send_waiting WHERE subject_id=%s", (sid,)).fetchone()
    return json.loads(r[0] or "[]") if r else []


def clear(sid, db_path="pox.db"):
    with _connect(db_path) as con:
        con.execute("DELETE FROM pc_send_waiting WHERE subject_id=%s", (sid,))


def count(db_path="pox.db"):
    with _connect(db_path) as con:
        return con.execute("SELECT COUNT(*) FROM pc_send_waiting").fetchone()[0]
