"""指示書106 で、前のテストの準備に足した登録（テスト用・テストのファイルではない）。

未登録の人の申請・承認は記録の前に断るようになったので、未登録のまま /approve を呼んでいたテストの準備に、
架空の人の登録（台帳の profile.structured）を足す。確かめている中身は変えない。"""
import app as appmod
import subject_ledger as SL


def register(*sids):
    for s in sids:
        SL.publish_profile_structured(s, {"will_text": f"{s} の架空の意志"}, actor=s, db_path=appmod.DB)
