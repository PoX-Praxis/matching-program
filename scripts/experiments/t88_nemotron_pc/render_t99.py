"""10 回目（指示書99【実験】）：run_t99.py で作ったカードを、手元の画面にする。本番を通さない・本番の部品（src/explanation.py・templates/）は変えない。
サーバーは要らない。ブラウザで local/t99/index.html を開く。

- 画面は 9 回目（render_t98.py）と同じ：画面 1・画面 3（本番と同じ部品・確かめ）、条件の行、条件を確かめたいつながり（別の枠）、裏側の一覧
- 足すのは 1 つだけ（手元の画面だけ）：目的ごとに、① の下に「形 A」「形 B」の文を上下に並べる（選んだ組の順）。形 A が確かめに外れた組は
  「形 A は使えませんでした」と出す。外れた理由（確かめの名前）は、架空の組だけに出す（KAORU×PA の画面には出さない）
- Claude に渡せるページ fictional_for_claude.html：架空の 5 組の画面と裏側の一覧だけ。架空の組のフォルダだけを読む（KAORU×PA のフォルダは開かない）
画面には数値（点数・割合・件数）を出さない。
入力:  local/t99/<組>/（cards.json・record.json・behind.json）
出力:  local/t99/index.html・local/t99/fictional_for_claude.html・local/t99/screens/<組>/（.gitignore 済み。コミットしない）
使い方:  py render_t99.py"""
import os
import re
import sys

from t88_common import ROOT, die, pipeline_path, say
from render_t88 import styles

import render_t98 as R98
from render_t98 import _div_end, _e, annotate, behind_body, entries, held_box, load_pair

pipeline_path()
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402
from explain_pipeline import write as WR  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
KAORU_PA = R98.KAORU_PA
FICTIONAL = ("synS", "synL", "synM", "synS10", "synM_kyomei")
PAIRS = FICTIONAL + (KAORU_PA,)
LABEL = {**{p: f"架空 {p}" for p in FICTIONAL}, KAORU_PA: "KAORU×PA"}
HEAD_A, HEAD_B = "形 A", "形 B"
A_NG = "形 A は使えませんでした"
WHY = "外れた確かめ：{w}"
CSS = (R98.CSS + ".t99-forms{margin:6px 0 10px;padding:6px 10px;border:1px dashed rgba(128,128,128,.6);border-radius:6px}"
       ".t99-forms p{margin:2px 0}.t99-h{font-size:12px;font-weight:bold;color:#888;margin-top:6px!important}.t99-ng{color:#a33}")
SCREENS = R98.SCREENS


def out_root():
    return os.path.join(LOCAL, "t99")


def page(title, body, css):
    return R98.page(title, body, css).replace(R98.CSS, CSS, 1)


# ── 形 A・形 B ───────────────────────────────────────────────────────────────────
def write_of(data, viewer, ref):
    """カードの目的の参照（viewer.purpose.pN・target.purpose.pN）→ 書く段の結果（behind.json の write の 1 つ）。無ければ None。"""
    m = re.fullmatch(r"(viewer|target)\.purpose\.p(\d+)", ref or "")
    if not m:
        return None
    need_who = viewer if m.group(1) == "viewer" else ("B" if viewer == "A" else "A")
    rows = ((data["behind"].get("write") or {}).get(f"{need_who}_need")) or []
    return next((p for p in rows if str(p["n"]) == m.group(2)), None)


def forms_html(w, side, reasons):
    """形 A・形 B の文（記号のまま）。side：viewer（{N}＝見る人）か target（{N}＝相手）。reasons：外れた理由を出すか（架空の組だけ）。"""
    n, o = (X.V, X.T) if side == "viewer" else (X.T, X.V)
    a_rows, b_rows = [], []
    for c in w["chosen"]:
        if c.get("a"):
            a_rows.append(f"<p>{X._sym(c['a'], n, o)}</p>")
        else:
            why = "・".join(WR.FAILS.get(f, f) for f in c.get("a_fail") or [])
            a_rows.append(f'<p class="t99-ng">{A_NG}' + (f'<span class="t98-note">（{_e(WHY.format(w=why))}）</span>' if reasons and why else "")
                          + "</p>")
        b_rows.append(f"<p>{X._sym(c['b'], n, o)}</p>")
    return (f'<div class="t99-forms"><p class="t99-h">{HEAD_A}</p>{"".join(a_rows)}'
            f'<p class="t99-h">{HEAD_B}</p>{"".join(b_rows)}</div>')


def add_forms(sym, card, data, viewer, reasons):
    """記号のままの HTML（render_symbolic）の目的ごとに、① の下（① が無ければ目的の見出しの下）へ形 A・形 B を足す。返り値: (HTML, 足した数)。"""
    added = 0
    for p in (card.get("purposes") or []) + (card.get("reverse_purposes") or []):
        w = write_of(data, viewer, p.get("ref"))
        if not w or not w.get("chosen"):
            continue
        k = sym.find(f'data-ref="{_e(p["ref"])}"')
        if k < 0:
            continue
        start = sym.rfind("<div ", 0, k)
        end = _div_end(sym, start)
        block = sym[start:end]
        box = forms_html(w, p["ref"].split(".")[0], reasons)
        m = re.search(r'<p class="ex-meaning">.*?</p>', block, re.S) or re.search(r'<h4 class="ex-ph">.*?</h4>', block, re.S)
        if not m:
            continue
        block = block[:m.end()] + box + block[m.end():]
        sym = sym[:start] + block + sym[end:]
        added += 1
    return sym, added


def screens(data, css, label, reasons):
    """組 1 つの画面 4 枚（9 回目と同じ。形 A・形 B を足す）。返り値: [(ファイル, 題, 本文 か None)]。"""
    rec = data["record"]
    guards = ((rec.get("versions") or {}).get("pipeline") or {}).get("guards")
    X.PARAGRAPH_PART = (lambda: True) if guards else (lambda: False)            # 記録の版の決まりで描く（いまの環境変数に依らない）
    ents = entries(data["behind"])
    made = []
    for fname, me, other, kind in SCREENS:
        nm = {"viewer": data["names"][me] or me, "target": data["names"][other] or other}
        card = data["cards"][me]
        checked, _ = X.check(card, names=tuple(nm.values()))
        src = {c["ref"]: c["text"] for c in checked.get("citations") or []}
        sym = X.render_symbolic(card, names=tuple(nm.values()))
        sym2 = add_forms(annotate(sym, checked, ents, me)[0], card, data, me, reasons)[0] if sym else None
        if kind == 1:
            box = held_box(ents, me, src)
            body = X.personalize((sym2 or "") + box, "viewer", nm) if (sym2 or box) else None
            title = f"{label}画面1 {nm['viewer']} → {nm['target']}"
        else:
            body = X.incoming_html(sym2, nm) if sym2 else None
            title = f"{label}画面3 {nm['target']} が {nm['viewer']} の申請を受けた"
        made.append((fname, title, body))
    return made


# ── 書き出す ─────────────────────────────────────────────────────────────────────
def render_pair(name, css):
    """組 1 つの画面 4 枚と裏側の一覧を screens/<組>/ に書く。返り値: [(ファイル, 題, カードあり)]。終わっていなければ None。"""
    data = load_pair(os.path.join(out_root(), name))
    if data is None:
        return None
    outdir = os.path.join(out_root(), "screens", name)
    os.makedirs(outdir, exist_ok=True)
    made = []
    for fname, title, body in screens(data, css, f"{LABEL[name]} ", reasons=name in FICTIONAL):
        open(os.path.join(outdir, fname), "w", encoding="utf-8").write(page(title, body, css))
        made.append((fname, title, bool(body)))
    title = f"{LABEL[name]} 裏側の一覧"
    open(os.path.join(outdir, "behind.html"), "w", encoding="utf-8").write(page(title, behind_body(data), css))
    made.append(("behind.html", title, True))
    return made


def for_claude(css):
    """Claude に渡せるページ：架空の 5 組の画面（形 A が外れた理由つき）と裏側の一覧。架空の組のフォルダだけを読む（KAORU×PA のフォルダは開かない）。
    返り値: 書いたファイル か None（架空の組が終わっていない）。"""
    parts = [f'<p class="t98-note">架空の組（{"・".join(FICTIONAL)}）の画面と裏側の一覧だけです。KAORU×PA の画面は入っていません。</p>']
    for name in FICTIONAL:
        data = load_pair(os.path.join(out_root(), name))
        if data is None:
            return None
        parts.append(f"<h1>{_e(LABEL[name])}</h1>")
        for _f, title, body in screens(data, css, f"{LABEL[name]} ", reasons=True):
            parts.append(f'<div class="t98-shot"><p class="t98-note">{_e(title)}</p>{body or "<p>（出せるカードがありません）</p>"}</div>')
        parts.append(f'<div class="t98-shot"><p class="t98-note">{_e(LABEL[name])} 裏側の一覧</p>{behind_body(data)}</div>')
    path = os.path.join(out_root(), "fictional_for_claude.html")
    open(path, "w", encoding="utf-8").write(page("架空の組（Claude に渡せるページ）", "".join(parts), css))
    return path


def index_html(made, claude):
    def links(name, only=None):
        rows = made.get(name)
        if rows is None:
            return '<p class="t98-note">（まだありません。先に run_t99.py）</p>'
        return "<ul>" + "".join(f'<li><a href="screens/{name}/{f}">{_e(t)}</a>{"" if ok else "（カードなし）"}</li>'
                                for f, t, ok in rows if only is None or (f == "behind.html") == only) + "</ul>"
    body = ["<h2>KAORU×PA の画面</h2>", '<p class="t98-note">目的ごとに、① の下に「形 A」と「形 B」の文を上下に並べています。</p>',
            links(KAORU_PA, False), "<h2>裏側の一覧</h2>", '<p class="t98-note">見たいときだけ開きます（見なくてもかまいません）。</p>',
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
        die("local/t99 がありません。先に py run_t99.py を動かしてください")
    css = styles()
    made = {name: m for name in PAIRS for m in [render_pair(name, css)] if m is not None}
    if not made:
        die("流し終えた組がありません。先に py run_t99.py を動かしてください")
    claude = for_claude(css)
    open(os.path.join(out_root(), "index.html"), "w", encoding="utf-8").write(page("一覧", index_html(made, claude), css))
    say(f"できました：組 {len(made)}（{'・'.join(LABEL[n] for n in PAIRS if n in made)}）。local/t99/index.html をブラウザで開いてください")
    if claude:
        say("設計のトークに渡すのは、PowerShell の数と local/t99/fictional_for_claude.html だけです（KAORU×PA の画面と裏側の一覧は渡さない）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
