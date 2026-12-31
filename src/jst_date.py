"""日付を日本の時刻（Asia/Tokyo・+09:00）で表す（指示書110 §6）。記録の時刻は UTC のまま（変えない）。

画面の日付（受信箱のお知らせ・やり取り・マイページの接続の日）と軌跡が、同じ日になるようにする。
時刻の無い値・読めない値は None（画面は空にする）。時差の無い時刻は UTC と見る（記録はみな UTC で書いている）。
"""
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))


def to_jst(at):
    if at is None or at == "":
        return None
    if isinstance(at, datetime):
        dt = at
    else:
        try:
            dt = datetime.fromisoformat(str(at).strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(JST)


def month_day(at):
    """「11月15日」。読めなければ空。"""
    d = to_jst(at)
    return f"{d.month}月{d.day}日" if d else ""
