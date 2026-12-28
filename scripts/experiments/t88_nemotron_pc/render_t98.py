"""9 回目（指示書98【実験】）：run_t98.py で作ったカードを、手元の画面にする。本番を通さない・本番の部品（src/explanation.py・templates/）は変えない。
サーバーは要らない。ブラウザで local/t98/index.html を開く。

- 画面 1・画面 3：render_t88.py と同じ描き方（本番と同じ部品・確かめ）。組ごとに 4 枚（画面 1 を 2 つ・画面 3 を 2 つ）
- 条件の行（手元の画面だけ）：画面に出た根拠の組のうち、求めの N3 が「はい」「わからない」、または機械の条件の確かめ（cond_clash）が
  当たった組の根拠の下に、二人の文をそのまま並べる（要約しない。「条件が合っている」「違う」とは書かない）。この行がある目的では、
  「この目的の要素のすべてに、…」を「この目的の要素に、つながる意味があります。条件は確かめてください。」に替える。
  見せてよい文の決まりは今の画面と同じ（カードの引用の欄の文だけ）。今の画面で見せない文が要る組は、行の 1 行目だけを出す
- 条件を確かめたいつながり：条件の印で選ぶ段に渡さなかった組を、画面 1 の下に別の枠で出す（① は作らない。無ければ枠ごと出さない）
- 裏側の一覧 behind.html（組ごとに 1 つ）：求めごとに、相手の文と札。つながりの札の組だけを開き、M5・M6 で「わからない」・
  ほかの理由で「わからない」・「関係なし」は折りたたむ
- 入口 index.html：KAORU×PA の画面 → 裏側の一覧 → 架空の組
- Claude に渡せるページ fictional_for_claude.html：架空の 2 組の画面と裏側の一覧だけ。架空の組のフォルダだけを読む（KAORU×PA のフォルダは開かない）
画面には数値（点数・割合・件数）を出さない。
入力:  local/t98/<組>/（cards.json・record.json・behind.json）
出力:  local/t98/index.html・local/t98/fictional_for_claude.html・local/t98/screens/<組>/（.gitignore 済み。コミットしない）
使い方:  py render_t98.py"""
import html
import json
import os
import re
import sys

from t88_common import ROOT, die, pipeline_path, say
from render_t88 import styles

pipeline_path()
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
import t91_r3_score as SC  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
KAORU_PA = "kaoru_pa"
FICTIONAL = ("synS", "synL")
PAIRS = FICTIONAL + (KAORU_PA,)
LABEL = {"synS": "架空 synS", "synL": "架空 synL", KAORU_PA: "KAORU×PA"}
COND_HEAD = "求めには条件が書かれているかもしれません。合うかどうかは、二人で確かめてください。"
COND_NEED = "　求めの文：「{s}」"
COND_OFFER = "　相手の文：「{s}」"
STATE_ALL_COND = "この目的の要素に、つながる意味があります。条件は確かめてください。"
HELD_HEAD = "条件を確かめたいつながり"
HELD_SIDE = "── {who}の求め ──"
N3_ASK = (QS.YES, QS.UNK)
LINKED = tuple(QS.PASS_LINKS)
GROUPS = (("m56", "M5・M6 で「わからない」になった組"), ("unclear", "ほかの理由で「わからない」になった組"), ("none", "「関係なし」の組"))
CSS = (".t98-cond{margin:8px 0 2px;padding:6px 10px;border-left:3px solid #c9a227;background:rgba(201,162,39,.08)}"
       ".t98-cond p{margin:2px 0}.t98-held{margin:20px 0;padding:10px 14px;border:1px solid #c9a227;border-radius:8px}"
       ".t98-held h3{margin:0 0 8px;font-size:16px}.t98-need{margin:14px 0;padding:8px 12px;border:1px solid rgba(128,128,128,.35);border-radius:8px}"
       ".t98-need h4{margin:0 0 4px}.t98-small{font-size:12px;color:#888;margin:2px 0}.t98-note{font-size:12px;color:#888}"
       ".t98-shot{margin:18px 0 30px;padding-top:8px;border-top:2px solid rgba(128,128,128,.4)}")
SCREENS = (("screen1_A_sees_B.html", "A", "B", 1), ("screen3_B_receives_from_A.html", "A", "B", 3),
           ("screen1_B_sees_A.html", "B", "A", 1), ("screen3_A_receives_from_B.html", "B", "A", 3))


def out_root():
    return os.path.join(LOCAL, "t98")


def _e(s):
    return html.escape(str(s or ""), quote=True)


def page(title, body, css):
    return (f'<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{_e(title)}</title><style>{css}\n{CSS}\nbody{{max-width:760px;margin:24px auto;padding:0 16px}}</style></head>"
            f'<body><p style="font-size:12px;color:#888">【実験】手元の画面（本番ではない）：{_e(title)}</p>'
            f"{body or '<p>（出せるカードがありません）</p>'}</body></html>")


# ── 材料 ───────────────────────────────────────────────────────────────────────
def load_pair(folder):
    """組のフォルダの cards.json・record.json・behind.json。終わっていなければ None。"""
    try:
        rec = json.load(open(os.path.join(folder, "record.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if rec.get("state") != "done":
        return None
    doc = json.load(open(os.path.join(folder, "cards.json"), encoding="utf-8"))
    b = json.load(open(os.path.join(folder, "behind.json"), encoding="utf-8"))
    return {"record": rec, "cards": doc["cards"], "names": doc["names"], "behind": b}


def entries(b):
    """組の質問の一覧（求めの記録を付けて）。"""
    out = []
    for d in b["dirs"]:
        needs = {n["atom"]: n for n in d["needs"]}
        for p in d["pairs"]:
            out.append({**p, "dir": d["dir"], "need_who": d["need_who"], "offer_who": d["offer_who"], "need_info": needs.get(p["need"]) or {}})
    return out


def matches(ents, viewer, e):
    """カードの要素（根拠の組）に当たる組の質問。参照（見る人から見た欄）と部品の文で合わせる。"""
    return [p for p in ents if (p["need_info"].get("ref") or {}).get(viewer) == e["need_ref"] and p["need_info"].get("part") == e["need_quote"]
            and p["offer"]["ref"].get(viewer) == e["offer_ref"] and p["offer"]["part"] == e["offer_quote"]]


def needs_line(p):
    """条件の行を出す組：求めの N3 が「はい」「わからない」、または機械の条件の確かめが当たった。"""
    return p.get("n3") in N3_ASK or bool(p.get("cond_clash"))


def allowed(src, ref, sentence):
    """今の画面で見せてよい文か：カードの引用の欄の文の中にある（画面の「原文」で開ける文）。"""
    return bool(sentence) and ref in src and sentence in (src.get(ref) or "")


def cond_html(p, viewer, src):
    """条件の行（文は原文のまま）。今の画面で見せない文が要るときは 1 行目だけ。"""
    nref, oref = p["need_info"]["ref"][viewer], p["offer"]["ref"][viewer]
    ns, os_ = p["need_info"].get("sentence"), p["offer"].get("sentence")
    rows = [f'<p class="t98-cond-h">{COND_HEAD}</p>']
    if allowed(src, nref, ns) and allowed(src, oref, os_):
        rows += [f'<p class="t98-cond-s">{COND_NEED.format(s=_e(ns))}</p>', f'<p class="t98-cond-s">{COND_OFFER.format(s=_e(os_))}</p>']
    return '<div class="t98-cond">' + "".join(rows) + "</div>"


def _div_end(s, start):
    depth = 0
    for m in re.finditer(r"<div\b|</div>", s[start:]):
        depth += 1 if m.group(0) == "<div" else -1
        if depth == 0:
            return start + m.end()
    raise ValueError("div が閉じていない")


def annotate(sym, checked, ents, viewer, all_text=None, all_cond=None):
    """記号のままの HTML（render_symbolic）の根拠の下に条件の行を足し、行がある目的の「すべてに」を替える。返り値: (HTML, 足した行の数)。
    all_text・all_cond（11 回目・render_t100）：替える状態の 1 行と替えた後の 1 行。無ければ 9 回目のまま（X.STATE_TEXT["all"] → STATE_ALL_COND）。"""
    src = {c["ref"]: c["text"] for c in checked.get("citations") or []}
    added = 0
    for p in (checked.get("purposes") or []) + (checked.get("reverse_purposes") or []):
        if p.get("status") not in X.SHOWN_STATUSES or not p.get("elements"):
            continue
        lines = {}
        for i, e in enumerate(p["elements"]):
            hit = [q for q in matches(ents, viewer, e) if needs_line(q)]
            if hit:
                lines[i] = cond_html(hit[0], viewer, src)
        if not lines:
            continue
        key = f'data-ref="{_e(p["ref"])}"'
        k = sym.find(key)
        if k < 0:
            continue
        start = sym.rfind("<div ", 0, k)
        end = _div_end(sym, start)
        block = sym[start:end]

        def put(m):
            nonlocal added
            c = re.search(r'<sup class="ex-cite">(\d+)</sup>', m.group(2))
            i = int(c.group(1)) - 1 if c else None
            if i in lines:
                added += 1
                return m.group(1) + m.group(2) + lines[i] + m.group(3)
            return m.group(0)
        block = re.sub(r'(<li class="ex-el"[^>]*>)(.*?)(</li>)', put, block, flags=re.S)
        block = block.replace(f'<p class="ex-state">{all_text or X.STATE_TEXT["all"]}</p>', f'<p class="ex-state">{all_cond or STATE_ALL_COND}</p>')
        sym = sym[:start] + block + sym[end:]
    return sym, added


def held_box(ents, viewer, src):
    """条件の印で選ぶ段に渡さなかった組（画面 1 の下の別の枠。記号のまま）。無ければ空。見る人の求めを先に。"""
    held = [p for p in ents if p.get("condition_flag") in QS.HOLD]
    if not held:
        return ""
    parts = [f'<div class="t98-held"><h3>{HELD_HEAD}</h3>']
    for who, sym in ((viewer, X.V), ("B" if viewer == "A" else "A", X.T)):
        side = [p for p in held if p["need_who"] == who]
        if side:
            parts.append(f'<div class="ex-sub">{HELD_SIDE.format(who=sym)}</div>' + "".join(cond_html(p, viewer, src) for p in side))
    return "".join(parts) + "</div>"


def screens(data, css, label):
    """組 1 つの画面 4 枚。返り値: [(ファイル, 題, 本文 か None)]。"""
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
        sym2 = annotate(sym, checked, ents, me)[0] if sym else None
        if kind == 1:
            box = held_box(ents, me, src)
            body = X.personalize((sym2 or "") + box, "viewer", nm) if (sym2 or box) else None
            title = f"{label}画面1 {nm['viewer']} → {nm['target']}"
        else:
            body = X.incoming_html(sym2, nm) if sym2 else None
            title = f"{label}画面3 {nm['target']} が {nm['viewer']} の申請を受けた"
        made.append((fname, title, body))
    return made


def shown_pairs(data):
    """画面の根拠に出た組の質問（向き・候補の番号）。"""
    ents = entries(data["behind"])
    out = set()
    for me in ("A", "B"):
        nm = (data["names"]["A"] or "A", data["names"]["B"] or "B")
        checked, _ = X.check(data["cards"][me], names=nm)
        for p in (checked.get("purposes") or []) + (checked.get("reverse_purposes") or []):
            if p.get("status") in X.SHOWN_STATUSES:
                for e in p.get("elements") or []:
                    out |= {(q["dir"], q["cand"]) for q in matches(ents, me, e)}
    return out


def _group(p):
    if p.get("label") in LINKED:
        return "linked"
    if p.get("label") == "unclear":
        return "m56" if set(p.get("rules") or ()) & {"M5", "M6"} else "unclear"
    return "none"


def _offer_li(p, shown):
    o = p["offer"]
    lab = SC.JA.get(p.get("label"), "外した（否定の句だけの求め・聞いていない）" if p.get("label") == "excluded" else str(p.get("label")))
    notes = []
    if (p["dir"], p["cand"]) in shown:
        notes.append("画面の根拠に出た")
    if p.get("condition_flag") in QS.HOLD:
        notes.append("条件を確かめたい（説明には渡していない）")
    elif p.get("not_passed"):
        notes.append(f"説明には渡していない（{_e(p['not_passed'])}）")
    if _group(p) in ("m56", "unclear") and p.get("reason"):
        notes.append(f"理由：{_e(p['reason'])}")
    if p.get("rules"):
        notes.append("機械の決まり " + "・".join(p["rules"]))
    sent = f'<div class="t98-small">一文：「{_e(o["sentence"])}」</div>' if o.get("sentence") and o["sentence"] != o["part"] else ""
    return (f"<li>「{_e(o['part'])}」 — <b>{_e(lab)}</b>" + (f'<span class="t98-note">（{"・".join(notes)}）</span>' if notes else "")
            + sent + "</li>")


def behind_body(data):
    """裏側の一覧の本文（組 1 つ）。求めごとに、相手の文と札。つながりの札の組だけ開き、ほかは折りたたむ。数は出さない。"""
    b, names = data["behind"], data["names"]
    shown = shown_pairs(data)
    ents = entries(b)
    out = ['<p class="t98-note">説明が空だったとき・足りないと感じたときに、どこで落ちたかを見るための一覧です。札は語句の確かめの後のものです。</p>']
    for d in b["dirs"]:
        nw, ow = names[d["need_who"]] or d["need_who"], names[d["offer_who"]] or d["offer_who"]
        out.append(f"<h2>{_e(nw)} さんの求め × {_e(ow)} さんの文</h2>")
        if d.get("ok") is False:
            out.append('<p class="t98-note">この向きは、形の失敗が多くて止めました（選ぶ段に送っていません）。</p>')
        for n in d["needs"]:
            mine = [p for p in ents if p["dir"] == d["dir"] and p["need"] == n["atom"]]
            info = []
            if n.get("sentence") and n["sentence"] != n["part"]:
                info.append(f"一文：「{_e(n['sentence'])}」")
            if n.get("negation_only"):
                info.append("否定の句だけの求め（聞いていない）")
            else:
                info.append(f"求めの種類：{_e(n.get('kind') or ('形の失敗' if n.get('fail') else '分からない'))}")
                info.append(f"条件（N3）：{_e(n.get('n3') or ('形の失敗' if n.get('fail') else '聞いていない'))}")
            s = [f'<div class="t98-need"><h4>求め：「{_e(n["part"])}」</h4><p class="t98-small">{"・".join(info)}</p>']
            linked = [p for p in mine if _group(p) == "linked"]
            s.append("<ul>" + "".join(_offer_li(p, shown) for p in linked) + "</ul>" if linked
                     else '<p class="t98-note">つながりの札の付いた組はありません。</p>')
            for g, title in GROUPS:
                rows = [p for p in mine if _group(p) == g]
                if rows:
                    s.append(f"<details><summary>{title}</summary><ul>" + "".join(_offer_li(p, shown) for p in rows) + "</ul></details>")
            out.append("".join(s) + "</div>")
    return "".join(out)


# ── 書き出す ─────────────────────────────────────────────────────────────────────
def render_pair(name, css):
    """組 1 つの画面 4 枚と裏側の一覧を screens/<組>/ に書く。返り値: [(ファイル, 題, カードあり)]。終わっていなければ None。"""
    data = load_pair(os.path.join(out_root(), name))
    if data is None:
        return None
    outdir = os.path.join(out_root(), "screens", name)
    os.makedirs(outdir, exist_ok=True)
    made = []
    for fname, title, body in screens(data, css, f"{LABEL[name]} "):
        open(os.path.join(outdir, fname), "w", encoding="utf-8").write(page(title, body, css))
        made.append((fname, title, bool(body)))
    title = f"{LABEL[name]} 裏側の一覧"
    open(os.path.join(outdir, "behind.html"), "w", encoding="utf-8").write(page(title, behind_body(data), css))
    made.append(("behind.html", title, True))
    return made


def for_claude(css):
    """Claude に渡せるページ：架空の 2 組の画面と裏側の一覧。架空の組のフォルダだけを読む（KAORU×PA のフォルダは開かない）。
    返り値: 書いたファイル か None（架空の組が終わっていない）。"""
    parts = ['<p class="t98-note">架空の組（synS・synL）の画面と裏側の一覧だけです。KAORU×PA の画面は入っていません。</p>']
    for name in FICTIONAL:
        data = load_pair(os.path.join(out_root(), name))
        if data is None:
            return None
        parts.append(f"<h1>{_e(LABEL[name])}</h1>")
        for _f, title, body in screens(data, css, f"{LABEL[name]} "):
            parts.append(f'<div class="t98-shot"><p class="t98-note">{_e(title)}</p>{body or "<p>（出せるカードがありません）</p>"}</div>')
        parts.append(f'<div class="t98-shot"><p class="t98-note">{_e(LABEL[name])} 裏側の一覧</p>{behind_body(data)}</div>')
    path = os.path.join(out_root(), "fictional_for_claude.html")
    open(path, "w", encoding="utf-8").write(page("架空の組（Claude に渡せるページ）", "".join(parts), css))
    return path


def index_html(made, claude):
    def links(name, only=None):
        rows = made.get(name)
        if rows is None:
            return '<p class="t98-note">（まだありません。先に run_t98.py）</p>'
        return "<ul>" + "".join(f'<li><a href="screens/{name}/{f}">{_e(t)}</a>{"" if ok else "（カードなし）"}</li>'
                                for f, t, ok in rows if only is None or (f == "behind.html") == only) + "</ul>"
    body = ["<h2>KAORU×PA の画面</h2>", links(KAORU_PA, False), "<h2>裏側の一覧</h2>",
            '<p class="t98-note">見たいときだけ開きます（見なくてもかまいません）。</p>', links(KAORU_PA, True), "<h2>架空の組</h2>"]
    for name in FICTIONAL:
        body += [f"<h3>{_e(LABEL[name])}</h3>", links(name)]
    body.append(f'<p><a href="fictional_for_claude.html">架空の組（Claude に渡せるページ）</a></p>' if claude
                else '<p class="t98-note">（架空の組の Claude に渡せるページは、まだありません）</p>')
    return "".join(body)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        die(f"引数は要りません（{' '.join(argv)}）")
    if not os.path.isdir(out_root()):
        die("local/t98 がありません。先に py run_t98.py を動かしてください")
    css = styles()
    made = {name: m for name in PAIRS for m in [render_pair(name, css)] if m is not None}
    if not made:
        die("流し終えた組がありません。先に py run_t98.py を動かしてください")
    claude = for_claude(css)
    open(os.path.join(out_root(), "index.html"), "w", encoding="utf-8").write(page("一覧", index_html(made, claude), css))
    say(f"できました：組 {len(made)}（{'・'.join(LABEL[n] for n in PAIRS if n in made)}）。local/t98/index.html をブラウザで開いてください")
    if claude:
        say("設計のトークに渡すのは、PowerShell の数と local/t98/fictional_for_claude.html だけです（KAORU×PA の画面と裏側の一覧は渡さない）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
