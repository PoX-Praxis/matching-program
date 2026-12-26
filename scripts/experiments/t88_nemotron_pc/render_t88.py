"""作ったカードを画面にする（指示書88 順2 の 5・指示書89 順5）。本番と同じ描き方・確かめ（src/explanation.py）で、
画面1（見る人 × 相手）を 2 つ、画面3（申請を受けた人が見る表示）を 2 つ、手元の HTML にする。サーバーは要らない。
ブラウザで開いて、画面写しを screens/ に取る（「根拠を見る」は開いた形と閉じた形の両方）。
段落の要素に「すべて」を付けない表示（C5）は、記録の版に確かめ（g89-v1）があるときだけ（本番の表示と同じ決まり）。
入力:  版ごとのフォルダの cards.json（explain-v07 は local/t88/out/・explain-v08 は local/t88/out_v08/。架空の組は fictional/<組>/）
出力:  explain-v07 は local/t88/screens/、explain-v08 は local/t88/out_v08/screens/（.gitignore 済み。コミットしない）
使い方:  py render_t88.py                       （1 回目）
         py render_t88.py --version explain-v08  （2 回目）"""
import html
import json
import os
import re

from t88_common import LOCAL, ROOT, die, load_config, load_env, out_dir, pick_version, pipeline_path, say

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
            f'<body><p style="font-size:12px;color:#888">指示書88・89【実験】手元の画面（本番ではない）：{html.escape(title)}</p>'
            f"{body or '<p>（出せるカードがありません）</p>'}</body></html>")


def render_folder(folder, outdir, css, label):
    """folder の cards.json から画面 4 つを outdir に書く。返り値: [(ファイル, カードあり)]。"""
    doc = json.load(open(os.path.join(folder, "cards.json"), encoding="utf-8"))
    rec = json.load(open(os.path.join(folder, "record.json"), encoding="utf-8"))
    guards = (rec.get("versions") or {}).get("pipeline", {}).get("guards")
    X.PARAGRAPH_PART = (lambda: True) if guards else (lambda: False)          # 記録の版の決まりで描く（いまの環境変数に依らない）
    cards, names = doc["cards"], doc["names"]
    os.makedirs(outdir, exist_ok=True)
    made = []
    for me, other in (("A", "B"), ("B", "A")):
        nm = {"viewer": names[me] or me, "target": names[other] or other}
        card = cards[me]
        body1 = X.render(card, "viewer", nm)                                  # 画面1：me が other のプロフィールを開いたとき
        f1 = f"screen1_{me}_sees_{other}.html"
        open(os.path.join(outdir, f1), "w", encoding="utf-8").write(page(f"{label}画面1 {nm['viewer']} → {nm['target']}", body1, css))
        sym = X.render_symbolic(card, names=tuple(nm.values()))               # 画面3：me が申請し、other が受けた表示
        body3 = X.incoming_html(sym, nm) if sym else None
        f3 = f"screen3_{other}_receives_from_{me}.html"
        open(os.path.join(outdir, f3), "w", encoding="utf-8").write(page(f"{label}画面3 {nm['target']} が {nm['viewer']} の申請を受けた", body3, css))
        made += [(f1, bool(body1)), (f3, bool(body3))]
    return made


def main():
    env = load_env()
    cfg = load_config(env, pick_version(load_config(env), env))
    folder = out_dir(cfg)
    if not os.path.exists(os.path.join(folder, "cards.json")):
        die(f"{os.path.relpath(folder, ROOT)}/cards.json がありません。先に run_t88.py を動かしてください")
    css = styles()
    first = cfg["experiment"]["version"] == "explain-v07"
    outdir = os.path.join(LOCAL, "screens") if first else os.path.join(folder, "screens")   # 1 回目は前と同じ置き場所
    made = render_folder(folder, outdir, css, "")
    fic = os.path.join(folder, "fictional")
    for pid in sorted(os.listdir(fic)) if os.path.isdir(fic) else []:
        made += [(f"fictional/{pid}/{f}", ok) for f, ok in render_folder(os.path.join(fic, pid), os.path.join(outdir, "fictional", pid), css, f"架空 {pid} ")]
    links = "".join(f'<li><a href="{f}">{f}</a>（{"カードあり" if ok else "カードなし"}）</li>' for f, ok in made)
    open(os.path.join(outdir, "index.html"), "w", encoding="utf-8").write(page("一覧", f"<ul>{links}</ul>", css))
    say(f"できました: {len(made)} 画面（カードあり {sum(1 for _, ok in made if ok)}）。{os.path.relpath(outdir, ROOT)}/index.html をブラウザで開いてください")


if __name__ == "__main__":
    main()
