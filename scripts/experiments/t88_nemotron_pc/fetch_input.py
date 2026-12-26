"""KAORU×PA の説明の入力を、本番の読み取りだけの口（/ops/explanations/input）から取る（指示書88 順2 の 3）。
本番に書き込まない・モデルを動かさない。鍵は環境変数 POX_EXPLAIN_DRAIN_TOKEN で渡す（画面・ファイルに出さない）。
保存先:  local/t88/input.json（.gitignore 済み。コミットしない。PC の外に出さない）
使い方:  PowerShell で  $env:POX_EXPLAIN_DRAIN_TOKEN="…"  の後に  py fetch_input.py"""
import json
import os
import urllib.request

from t88_common import LOCAL, die, load_env, say

URL = "https://pox-web.onrender.com/ops/explanations/input"


def main():
    env = load_env()
    token = (env.get("POX_EXPLAIN_DRAIN_TOKEN") or "").strip()
    if len(token) < 32:
        die("環境変数 POX_EXPLAIN_DRAIN_TOKEN が無いか短すぎます（運営の口の鍵）")
    req = urllib.request.Request(URL, data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", "X-Explain-Drain-Token": token})
    with urllib.request.urlopen(req, timeout=120) as r:
        doc = json.load(r)
    os.makedirs(LOCAL, exist_ok=True)
    path = os.path.join(LOCAL, "input.json")
    json.dump(doc, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    n = sum(1 for v in (doc.get("people") or {}).values() if v.get("input"))
    say(f"取りました: 入力のある人 {n}（local/t88/input.json）")


if __name__ == "__main__":
    main()
