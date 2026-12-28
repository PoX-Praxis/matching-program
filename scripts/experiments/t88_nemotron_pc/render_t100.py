"""11 回目（指示書100【実験】）：reapply_t100.py で当て直したカードを、実際の画面に近い形の手元の画面にする。本番を通さない・
本番の部品（src/explanation.py・templates/）は変えない（表示の規則 d100-v1 は、記録の版の決まりで入れて描き、描き終えたら元に戻す）。
サーバーは要らない。ブラウザで local/t100/index.html を開く。

- 画面 1・画面 3：組ごとに 4 枚。本番と同じ部品・確かめ（10 回目の形 A・形 B の並べ書きは外した）。画面 3 は受けた人の側が先
- 条件の行・条件を確かめたいつながり（別の枠）・裏側の一覧は 9 回目（render_t98.py）のまま。条件の行がある目的の状態の 1 行は、
  g の言い方に合わせて「この目的に、つながる意味があります。条件は確かめてください。」
- Claude に渡せるページ fictional_for_claude.html：架空の 5 組の画面と裏側の一覧だけ。架空の組のフォルダだけを読む（KAORU×PA のフォルダは開かない）
- kaoru_pa_screens.html：KAORU×PA の画面 4 枚だけを 1 つのページにしたもの（KAORU が見るため。local/ の中だけ・コミットしない・渡さない）
画面には数値（点数・割合・件数）を出さない。
入力:  local/t100/<組>/（cards.json・record.json・behind.json）
出力:  local/t100/index.html・fictional_for_claude.html・kaoru_pa_screens.html・screens/<組>/（.gitignore 済み。コミットしない）
使い方:  py render_t100.py"""
import os
import sys

from t88_common import ROOT, die, pipeline_path, say
from render_t88 import styles

import render_t98 as R98
from render_t98 import _e, annotate, behind_body, entries, held_box, load_pair

pipeline_path()
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
KAORU_PA = R98.KAORU_PA
FICTIONAL = ("synS", "synL", "synM", "synS10", "synM_kyomei")
PAIRS = FICTIONAL + (KAORU_PA,)
LABEL = {**{p: f"架空 {p}" for p in FICTIONAL}, KAORU_PA: "KAORU×PA"}
STATE_ALL_COND = "この目的に、つながる意味があります。条件は確かめてください。"   # g の言い方の条件の行（9 回目は「この目的の要素に、…」）
SCREENS = R98.SCREENS


def out_root():
    return os.path.join(LOCAL, "t100")


def page(title, body, css):
    return R98.page(title, body, css)


def _rules(rec):
    p = (rec.get("versions") or {}).get("pipeline") or {}
    return bool(p.get("guards")), p.get("display") == X.D100_VERSION


def screens(data, css, label):
    """組 1 つの画面 4 枚（形 A・形 B の並べ書きは無し）。返り値: [(ファイル, 題, 本文 か None)]。
    記録の版の決まり（確かめ C5・表示の規則 d100-v1）で描き、描き終えたら本番の部品の切り替えを元に戻す。"""
    guards, d100 = _rules(data["record"])
    keep = (X.PARAGRAPH_PART, X.DISPLAY_D100)
    ents = entries(data["behind"])
    made = []
    try:
        X.PARAGRAPH_PART = (lambda: True) if guards else (lambda: False)
        X.DISPLAY_D100 = (lambda: True) if d100 else (lambda: False)
        for fname, me, other, kind in SCREENS:
            nm = {"viewer": data["names"][me] or me, "target": data["names"][other] or other}
            card = data["cards"][me]
            checked, _ = X.check(card, names=tuple(nm.values()))
            src = {c["ref"]: c["text"] for c in checked.get("citations") or []}
            sym = X.render_symbolic(card, names=tuple(nm.values()))
            sym2 = (annotate(sym, checked, ents, me, X.D100_TEXT["all"], STATE_ALL_COND) if d100 else annotate(sym, checked, ents, me))[0] \
                if sym else None
            if kind == 1:
                box = held_box(ents, me, src)
                body = X.personalize((sym2 or "") + box, "viewer", nm) if (sym2 or box) else None
                title = f"{label}画面1 {nm['viewer']} → {nm['target']}"
            else:
                body = X.incoming_html(sym2, nm) if sym2 else None
                title = f"{label}画面3 {nm['target']} が {nm['viewer']} の申請を受けた"
            made.append((fname, title, body))
    finally:
        X.PARAGRAPH_PART, X.DISPLAY_D100 = keep
    return made


# ── 書き出す ─────────────────────────────────────────────────────────────────────
def render_pair(name, css):
    """組 1 つの画面 4 枚と裏側の一覧を screens/<組>/ に書く。返り値: ([(ファイル, 題, カードあり)], 画面 4 枚) か None（終わっていない）。"""
    data = load_pair(os.path.join(out_root(), name))
    if data is None:
        return None
    outdir = os.path.join(out_root(), "screens", name)
    os.makedirs(outdir, exist_ok=True)
    made, shots = [], screens(data, css, f"{LABEL[name]} ")
    for fname, title, body in shots:
        open(os.path.join(outdir, fname), "w", encoding="utf-8").write(page(title, body, css))
        made.append((fname, title, bool(body)))
    title = f"{LABEL[name]} 裏側の一覧"
    open(os.path.join(outdir, "behind.html"), "w", encoding="utf-8").write(page(title, behind_body(data), css))
    made.append(("behind.html", title, True))
    return made, shots


def _shots_body(shots):
    return "".join(f'<div class="t98-shot"><p class="t98-note">{_e(title)}</p>{body or "<p>（出せるカードがありません）</p>"}</div>'
                   for _f, title, body in shots)


def for_claude(css):
    """Claude に渡せるページ：架空の 5 組の画面と裏側の一覧。架空の組のフォルダだけを読む（KAORU×PA のフォルダは開かない）。
    返り値: 書いたファイル か None（架空の組が終わっていない）。"""
    parts = [f'<p class="t98-note">架空の組（{"・".join(FICTIONAL)}）の画面と裏側の一覧だけです。KAORU×PA の画面は入っていません。</p>']
    for name in FICTIONAL:
        data = load_pair(os.path.join(out_root(), name))
        if data is None:
            return None
        parts.append(f"<h1>{_e(LABEL[name])}</h1>")
        parts.append(_shots_body(screens(data, css, f"{LABEL[name]} ")))
        parts.append(f'<div class="t98-shot"><p class="t98-note">{_e(LABEL[name])} 裏側の一覧</p>{behind_body(data)}</div>')
    path = os.path.join(out_root(), "fictional_for_claude.html")
    open(path, "w", encoding="utf-8").write(page("架空の組（Claude に渡せるページ）", "".join(parts), css))
    return path


def for_kaoru(shots, css):
    """KAORU×PA の画面（4 枚）だけを 1 つにしたページ（KAORU が見るため。local/ の中だけ・渡さない）。返り値: 書いたファイル。"""
    body = ('<p class="t98-note">KAORU×PA の画面（画面1 と画面3）をまとめたページです。見るのは、画面3 が、受けた人に分かる内容に'
            'なっているかです。このページは Claude にも設計のトークにも渡しません。</p>' + _shots_body(shots))
    path = os.path.join(out_root(), "kaoru_pa_screens.html")
    open(path, "w", encoding="utf-8").write(page("KAORU×PA の画面（まとめ）", body, css))
    return path


def index_html(made, claude, kaoru):
    def links(name, only=None):
        rows = made.get(name)
        if rows is None:
            return '<p class="t98-note">（まだありません。先に reapply_t100.py）</p>'
        return "<ul>" + "".join(f'<li><a href="screens/{name}/{f}">{_e(t)}</a>{"" if ok else "（カードなし）"}</li>'
                                for f, t, ok in rows if only is None or (f == "behind.html") == only) + "</ul>"
    body = ["<h2>KAORU×PA の画面</h2>"]
    if kaoru:
        body.append('<p><a href="kaoru_pa_screens.html">画面をまとめたページで見る</a></p>')
    body += [links(KAORU_PA, False), "<h2>裏側の一覧</h2>", '<p class="t98-note">見たいときだけ開きます（見なくてもかまいません）。</p>',
             links(KAORU_PA, True), "<h2>架空の組</h2>"]
    for name in FICTIONAL:
        body += [f"<h3>{_e(LABEL[name])}</h3>", links(name)]
    body.append('<p><a href="fictional_for_claude.html">架空の組（Claude に渡せるページ）</a></p>' if claude
                else '<p class="t98-note">（架空の組の Claude に渡せるページは、まだありません）</p>')
    return "".join(body)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        die(f"引数は要りません（{' '.join(argv)}）")
    if not os.path.isdir(out_root()):
        die("local/t100 がありません。先に py reapply_t100.py を動かしてください")
    css = styles()
    made, shots = {}, {}
    for name in PAIRS:
        m = render_pair(name, css)
        if m is not None:
            made[name], shots[name] = m
    if not made:
        die("当て直した組がありません。先に py reapply_t100.py を動かしてください")
    claude = for_claude(css)
    kaoru = for_kaoru(shots[KAORU_PA], css) if KAORU_PA in shots else None
    open(os.path.join(out_root(), "index.html"), "w", encoding="utf-8").write(page("一覧", index_html(made, claude, kaoru), css))
    say(f"できました：組 {len(made)}（{'・'.join(LABEL[n] for n in PAIRS if n in made)}）。local/t100/index.html をブラウザで開いてください")
    if kaoru:
        say("KAORU×PA の画面 4 枚は local/t100/kaoru_pa_screens.html にもまとめました（KAORU が見るだけ。渡さない）")
    if claude:
        say("設計のトークに渡すのは、PowerShell の数と local/t100/fictional_for_claude.html だけです（KAORU×PA の画面と裏側の一覧は渡さない）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
