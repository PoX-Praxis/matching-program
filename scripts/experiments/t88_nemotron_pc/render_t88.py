"""作ったカードを画面にする（指示書88 順2 の 5）。本番と同じ描き方・確かめ（src/explanation.py。指示書85 の後段）で、
画面1（見る人 × 相手）を 2 つ、画面3（申請を受けた人が見る表示）を 2 つ、手元の HTML にする。サーバーは要らない。
ブラウザで開いて、画面写しを local/t88/screens/ に取る（「根拠を見る」は開いた形と閉じた形の両方）。
入力:  local/t88/out/cards.json   出力:  local/t88/screens/*.html（.gitignore 済み。コミットしない）
使い方:  py render_t88.py"""
import html
import json
import os
import re

from t88_common import LOCAL, ROOT, die, pipeline_path, say

pipeline_path()
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402


def styles():
    out = []
    for name in ("_base.html", "_explanation.html"):
        s = open(os.path.join(ROOT, "templates", name), encoding="utf-8").read()
        out += re.findall(r"<style[^>]*>(.*?)</style>", s, flags=re.S)
    return "\n".join(out)


def page(title, body, css):
    return (f'<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{html.escape(title)}</title><style>{css}\nbody{{max-width:760px;margin:24px auto;padding:0 16px}}</style></head>"
            f'<body><p style="font-size:12px;color:#888">指示書88【実験】手元の画面（本番ではない）：{html.escape(title)}</p>'
            f"{body or '<p>（出せるカードがありません）</p>'}</body></html>")


def main():
    path = os.path.join(LOCAL, "out", "cards.json")
    if not os.path.exists(path):
        die("local/t88/out/cards.json がありません。先に run_t88.py を動かしてください")
    doc = json.load(open(path, encoding="utf-8"))
    cards, names = doc["cards"], doc["names"]
    css = styles()
    outdir = os.path.join(LOCAL, "screens")
    os.makedirs(outdir, exist_ok=True)
    made = []
    for me, other in (("A", "B"), ("B", "A")):
        nm = {"viewer": names[me] or me, "target": names[other] or other}
        card = cards[me]
        body1 = X.render(card, "viewer", nm)                                  # 画面1：me が other のプロフィールを開いたとき
        f1 = f"screen1_{me}_sees_{other}.html"
        open(os.path.join(outdir, f1), "w", encoding="utf-8").write(page(f"画面1 {nm['viewer']} → {nm['target']}", body1, css))
        sym = X.render_symbolic(card, names=tuple(nm.values()))               # 画面3：me が申請し、other が受けた表示
        body3 = X.incoming_html(sym, nm) if sym else None
        f3 = f"screen3_{other}_receives_from_{me}.html"
        open(os.path.join(outdir, f3), "w", encoding="utf-8").write(page(f"画面3 {nm['target']} が {nm['viewer']} の申請を受けた", body3, css))
        made += [(f1, bool(body1)), (f3, bool(body3))]
    links = "".join(f'<li><a href="{f}">{f}</a>（{"カードあり" if ok else "カードなし"}）</li>' for f, ok in made)
    open(os.path.join(outdir, "index.html"), "w", encoding="utf-8").write(page("一覧", f"<ul>{links}</ul>", css))
    say(f"できました: {len(made)} 画面（カードあり {sum(1 for _, ok in made if ok)}）。local/t88/screens/index.html をブラウザで開いてください")


if __name__ == "__main__":
    main()
