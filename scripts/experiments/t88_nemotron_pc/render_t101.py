"""12 回目（指示書101【実験】）：11 回目（local/t100/）の 6 組のカードを、表示の規則 d101-v1（explain-v17）で描き直す。本番を通さない。
サーバーは要らない・AI には聞かない・前の記録（local/t100/ など）は書き換えない。ブラウザで local/t101/index.html を開く。

- 描く前に止める確かめ：11 回目の記録が終わっている・版の鍵が explain-v16 のまま・explain-v17 の設定は explain-v16 と版の名前と
  表示の規則の版のほか同じ（カードの中身・選んだ組・説明の文が 11 回目と同じになる）・カードが 11 回目の出力と同じ・目的ごとの状態と
  選んだ組の数と ① の文が 11 回目の書く段の答えと同じ。どれかが違えば、何も書かずに止まる
- 画面 1・画面 3：組ごとに 4 枚。スマホの幅（390px）。本番と同じ部品（src/explanation.py の d101-v1・templates/ の色と形）。
  画面 3 は、書く欄とボタンも含めて形だけ出す（押しても何も起きない）
- 条件の行は本番には出さない。手元の画面だけ、枠の「間」の文の下に出す（9 回目の決まりのまま）。条件を確かめたいつながり（画面 1 の下の
  別の枠）も 9 回目のまま
- Claude に渡せるページ fictional_for_claude.html：架空の 5 組の画面だけ。架空の組のフォルダだけを読む（KAORU×PA のフォルダは開かない）
- kaoru_pa_screens.html：KAORU×PA の画面 4 枚だけを 1 つのページにしたもの（KAORU が見るため。local/ の中だけ・コミットしない・渡さない）
画面には数値（点数・割合・件数）を出さない。届いた日と「あと何通」は、形だけ（数を入れない）。
入力:  local/t100/<組>/（cards.json・outputs.json・record.json・behind.json）・local/t100/record.json
出力:  local/t101/index.html・fictional_for_claude.html・kaoru_pa_screens.html・record.json・screens/<組>/（.gitignore 済み。コミットしない）
使い方:  py render_t101.py --check（確かめだけ。何も書かない）／ py render_t101.py"""
import copy
import hashlib
import html
import json
import os
import re
import shutil
import sys

from t88_common import ROOT, die, load_config, pipeline_path, say

import render_t98 as R98
from render_t98 import entries, held_box, load_pair, matches, needs_line, cond_html

pipeline_path()
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
KAORU_PA = R98.KAORU_PA
FICTIONAL = ("synS", "synL", "synM", "synS10", "synM_kyomei")
PAIRS = FICTIONAL + (KAORU_PA,)
LABEL = {**{p: f"架空 {p}" for p in FICTIONAL}, KAORU_PA: "KAORU×PA"}
SCREENS = R98.SCREENS
STYLE_FILES = ("_theme.html", "_base.html", "_explanation.html", "inbox.html")
WIDTH = 390                                                  # スマホの幅（指示書101 §3）
CSS = (".t101-cond{margin:0 14px 8px;padding:6px 10px;border-left:3px solid #c9a227;background:rgba(201,162,39,.08);font-size:13px}"
       ".t101-cond p{margin:2px 0}.t98-note{font-size:12px;color:#888}"
       ".t98-shot{margin:18px 0 30px;padding-top:8px;border-top:2px solid rgba(128,128,128,.4)}"
       ".t98-held{margin:20px 0;padding:10px 14px;border:1px solid #c9a227;border-radius:8px}.t98-held h3{margin:0 0 8px;font-size:16px}"
       ".t98-cond{margin:8px 0 2px;padding:6px 10px;border-left:3px solid #c9a227;background:rgba(201,162,39,.08)}.t98-cond p{margin:2px 0}"
       f"body{{max-width:{WIDTH}px;margin:16px auto;padding:0 16px;box-sizing:border-box}}")
REPLAY_NG = "11 回目の記録と違います。描かずに止まりました（何も書いていません）。Claude に伝えてください"


def out_root():
    return os.path.join(LOCAL, load_config({})["t101"]["out"])


def src_root():
    return os.path.join(LOCAL, load_config({})["t101"]["t100"])


def _e(s):
    return html.escape(str(s or ""), quote=True)


def styles():
    """本番の画面の色と形（templates/ の <style> をそのまま。色の名前・説明の部品・受信箱の画面 3）。"""
    out = []
    for name in STYLE_FILES:
        s = open(os.path.join(ROOT, "templates", name), encoding="utf-8").read()
        out += re.findall(r"<style[^>]*>(.*?)</style>", s, flags=re.S)
    return "\n".join(out)


def exchange_note():
    """承認までのやり取りの注記（templates/_explanation.html の文のまま）。"""
    s = open(os.path.join(ROOT, "templates", "_explanation.html"), encoding="utf-8").read()
    m = re.search(r'const EXCHANGE_NOTE = "(.*?)"\s*\+\s*"(.*?)";', s, re.S)
    return m.group(1) + m.group(2)


def page(title, body, css):
    return (f'<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{_e(title)}</title><style>{css}\n{CSS}</style></head>"
            f'<body><p class="t98-note">【実験】手元の画面（本番ではない）：{_e(title)}</p>'
            f"{body or '<p>（出せるカードがありません）</p>'}</body></html>")


# ── 描く前に止める確かめ ─────────────────────────────────────────────────────────
def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _strip(cfg):
    c = copy.deepcopy(cfg)
    c["version"].pop("id", None)
    c["pipeline"].pop("display", None)
    c.pop("_path_sha256", None)                              # 設定のファイルの sha256（版の名前と表示の規則の版で違う）
    return c


def version_rows():
    """版の確かめ：explain-v17 は explain-v16 と、版の名前と表示の規則の版のほか同じ。返り値: [(名前, 合うか, 値)]。"""
    v16, v17 = RT.load(version="explain-v16", env={}), RT.load(version=load_config({})["t101"]["version"], env={})
    return [("版", v17["version"]["id"] == "explain-v17", v17["version"]["id"]),
            ("表示の規則の版", RT.display(v17) == X.D101_VERSION, str(RT.display(v17))),
            ("explain-v16 と違うのは版の名前と表示の規則の版だけ", _strip(v16) == _strip(v17), ""),
            ("書く段の規則の版", RT.write(v17) == RT.write(v16) == "w100-v1", str(RT.write(v17)))]


def _by_n(purposes):
    return {int(p["ref"].rsplit(".p", 1)[1]): p for p in purposes}


def pair_rows(folder):
    """組 1 つの確かめ：11 回目のカードが、11 回目の出力（書く段の答え）と同じか。返り値: [(名前, 合うか)]。"""
    try:
        rec = json.load(open(os.path.join(folder, "record.json"), encoding="utf-8"))
        cards = json.load(open(os.path.join(folder, "cards.json"), encoding="utf-8"))
        out = json.load(open(os.path.join(folder, "outputs.json"), encoding="utf-8"))
        json.load(open(os.path.join(folder, "behind.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return [("11 回目の記録がある", False)]
    rows = [("11 回目の記録が終わっている", rec.get("state") == "done"),
            ("11 回目の表示の規則の版", (rec.get("versions") or {}).get("pipeline", {}).get("display") == X.D100_VERSION),
            ("カードが 11 回目の出力と同じ", cards.get("cards") == out.get("cards"))]
    same = True
    for w, o in (("A", "B"), ("B", "A")):
        card = (cards.get("cards") or {}).get(w) or {}
        for key, pid in (("purposes", f"{w}_need"), ("reverse_purposes", f"{o}_need")):
            ps, ws = _by_n(card.get(key) or []), {int(p["n"]): p for p in (out.get("write") or {}).get(pid) or []}
            if set(ps) != set(ws):
                same = False
                continue
            for n, p in ps.items():
                wp = ws[n]
                shown = p["status"] in X.SHOWN_STATUSES
                same = same and p["status"] == wp["status"] and (not shown or len(p["elements"]) == len(wp["chosen"]))
                same = same and (p["meaning"] or {}).get("text") == (wp["meaning"] if shown and wp["meaning"] else None)
    rows.append(("目的ごとの状態・選んだ組・① の文が 11 回目の書く段の答えと同じ", same))
    return rows


def check_all():
    """描く前の確かめ。返り値: (全部合うか, 表示の行)。KAORU×PA の文は読むが、画面にも PowerShell にも文は出さない。"""
    lines, ok = [], True
    for name, good, val in version_rows():
        ok = ok and good
        lines.append(f"  {'OK' if good else 'NG'} {name}{('：' + val) if val else ''}")
    try:
        top = json.load(open(os.path.join(src_root(), "record.json"), encoding="utf-8"))
    except (OSError, ValueError):
        top = {}
    v16 = RT.version_key(RT.load(version="explain-v16", env={}), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    for name, good in (("11 回目（local/t100）が終わっている", top.get("state") == "done" and top.get("done") == list(PAIRS)),
                       ("11 回目の版の鍵が explain-v16 のまま", top.get("explain_version_key") == v16)):
        ok = ok and good
        lines.append(f"  {'OK' if good else 'NG'} {name}")
    for p in PAIRS:
        for name, good in pair_rows(os.path.join(src_root(), p)):
            ok = ok and good
            lines.append(f"  {'OK' if good else 'NG'} [{LABEL[p]}] {name}")
    return ok, lines


# ── 描く ─────────────────────────────────────────────────────────────────────────
def annotate(sym, checked, ents, viewer):
    """d101-v1 の記号のままの HTML の、枠の「間」の文の下に条件の行を足す（9 回目の決まり：求めの N3 が「はい」「わからない」か、
    機械の条件の確かめが当たった組。文は原文のまま）。返り値: (HTML, 足した行の数)。"""
    src = {c["ref"]: c["text"] for c in checked.get("citations") or []}
    added = 0
    for p in (checked.get("purposes") or []) + (checked.get("reverse_purposes") or []):
        if p.get("status") not in X.SHOWN_STATUSES:
            continue
        k = sym.find(f'data-ref="{_e(p["ref"])}"')
        if k < 0:
            continue
        start = sym.rfind("<div ", 0, k)
        end = R98._div_end(sym, start)
        block = sym[start:end]
        for i, e in enumerate(p["elements"]):
            hit = [q for q in matches(ents, viewer, e) if needs_line(q)]
            if not hit:
                continue
            f = block.find(f'<div class="ex-frame" data-i="{i}" ')
            mid = block.find('<p class="ex-fr-mid">', f) if f >= 0 else -1
            if mid < 0:
                continue
            j = block.index("</p>", mid) + len("</p>")
            line = cond_html(hit[0], viewer, src).replace('<div class="t98-cond">', '<div class="t101-cond">', 1)
            block = block[:j] + line + block[j:]
            added += 1
        sym = sym[:start] + block + sym[end:]
    return sym, added


def screen3_shell(explanation, s):
    """画面 3 の形（templates/inbox.html の renderD101 と同じ並びとクラス）。申し出の文は無い（手元の組には無い）。書く欄・ボタンは形だけ。"""
    return (f'<div class="ib-card ib-d101"><div class="ib-title" role="heading" aria-level="2">{_e(s["title"])}</div>'
            f'<p class="ib-meta">（届いた日）・<a href="#">{_e(s["profile"])}</a></p>'
            f'<div class="ib-explain">{explanation}</div>'
            f'<div class="ib-exchange"><div class="ex-x ex-x-d101"><div class="ex-x-h">{_e(s["ask_head"])}</div>'
            f'<p class="ex-x-note">{_e(s["ask_note"])}<br>{exchange_note()}</p><textarea rows="3"></textarea>'
            f'<div class="ex-x-act"><button type="button" class="ex-x-send">送る</button><span>あと（数）通（1 通（数）字まで）</span></div></div></div>'
            f'<div class="ib-decide"><div class="ib-decide-h" role="heading" aria-level="3">{_e(s["decide_head"])}</div>'
            f'<p><b>{_e(s["approve_label"])}</b>　{_e(s["approve_text"])}</p>'
            f'<p><b>{_e(s["decline_label"])}</b>　{_e(s["decline_text"])}</p></div>'
            f'<label class="ex-check"><input type="checkbox" class="ex-confirm"><span>{_e(s["check"])}</span></label>'
            f'<div class="ib-actions ib-stack"><button type="button" class="ib-approve" disabled>{_e(s["approve"])}</button>'
            f'<button type="button" class="ib-decline">{_e(s["decline"])}</button></div></div>')


def _guards(rec):
    return bool(((rec.get("versions") or {}).get("pipeline") or {}).get("guards"))


def screens(data, label):
    """組 1 つの画面 4 枚。返り値: ([(ファイル, 題, 本文 か None)], 数)。表示の規則 d101-v1 と記録の確かめ（C5）で描き、
    描き終えたら本番の部品の切り替えを元に戻す。"""
    keep = (X.PARAGRAPH_PART, X.DISPLAY_D100, X.DISPLAY_D101)
    ents = entries(data["behind"])
    made, n = [], {"frames": 0, "none_frame": 0, "none_line": 0, "full": 0, "cond": 0, "screens": 0}
    try:
        X.PARAGRAPH_PART = (lambda: True) if _guards(data["record"]) else (lambda: False)
        X.DISPLAY_D100, X.DISPLAY_D101 = (lambda: False), (lambda: True)
        for fname, me, other, kind in SCREENS:
            nm = {"viewer": data["names"][me] or me, "target": data["names"][other] or other}
            card = data["cards"][me]
            checked, _ = X.check(card, names=tuple(nm.values()))
            src = {c["ref"]: c["text"] for c in checked.get("citations") or []}
            sym = X.render_symbolic(card, names=tuple(nm.values()))
            body = None
            if sym:
                sym2, added = annotate(sym, checked, ents, me)
                n["cond"] += added
                if kind == 1:
                    body = X.personalize(sym2 + held_box(ents, me, src), "viewer", nm)
                    title = f"{label}画面1 {nm['viewer']} → {nm['target']}"
                else:
                    # 画面 3 では「補足する」を出さない（受信箱の画面が隠すのと同じ。補足は、やり取りに置き換えた）
                    body = screen3_shell(X.incoming_html(sym2, nm).replace(X.SUPPLEMENT_BUTTON, ""), X.screen3_texts(nm))
                    title = f"{label}画面3 {nm['target']} が {nm['viewer']} の申請を受けた"
                n["screens"] += 1
                n["frames"] += sym.count('<div class="ex-frame" data-i=')
                n["none_frame"] += sym.count('<div class="ex-frame ex-frame-none">')
                n["none_line"] += sym.count('<p class="ex-nf">')
                n["full"] += sym.count('<details class="ex-full">')
            else:
                title = f"{label}{'画面1' if kind == 1 else '画面3'}（出せるカードがありません）"
            made.append((fname, title, body))
    finally:
        X.PARAGRAPH_PART, X.DISPLAY_D100, X.DISPLAY_D101 = keep
    return made, n


def drawn_ok(data, made):
    """描いた画面に、カードの選んだ組の二つの一文と ① の文がそのまま入っているか（文を作り直していないこと）。"""
    allh = "".join(b or "" for _f, _t, b in made)
    for me, other in (("A", "B"), ("B", "A")):
        checked, _ = X.check(data["cards"][me], names=(data["names"][me], data["names"][other]))
        src = {c["ref"]: c["text"] for c in checked.get("citations") or []}
        for p in checked["purposes"] + checked["reverse_purposes"]:
            if p["status"] not in X.SHOWN_STATUSES:
                continue
            for e in p["elements"]:
                for ref, q in ((e["need_ref"], e["need_quote"]), (e["offer_ref"], e["offer_quote"])):
                    if X._t(X.sentence_of(src.get(ref, q), q)[0]) not in allh:
                        return False
            for s in re.split(r"(?<=。)", p["meaning"]["text"]):
                plain = [x for x in re.split(r"\{[NO]\}", s) if x.strip()]
                if any(X._t(x) not in allh for x in plain):
                    return False
    return True


def render_pair(name):
    """組 1 つの画面 4 枚を screens/<組>/ に書く。返り値: ([(ファイル, 題, カードあり)], 画面, 数)。"""
    data = load_pair(os.path.join(src_root(), name))
    shots, n = screens(data, f"{LABEL[name]} ")
    if not drawn_ok(data, shots):
        die(f"[{LABEL[name]}] 描いた画面の文が、11 回目のカードと違います。{REPLAY_NG}")
    return data, shots, n


def _shots_body(shots):
    return "".join(f'<div class="t98-shot"><p class="t98-note">{_e(title)}</p>{body or "<p>（出せるカードがありません）</p>"}</div>'
                   for _f, title, body in shots)


def index_html(made, claude, kaoru):
    def links(name):
        return "<ul>" + "".join(f'<li><a href="screens/{name}/{f}">{_e(t)}</a>{"" if ok else "（カードなし）"}</li>'
                                for f, t, ok in made[name]) + "</ul>"
    body = ["<h2>KAORU×PA の画面</h2>"]
    if kaoru:
        body.append('<p><a href="kaoru_pa_screens.html">画面をまとめたページで見る</a></p>')
    body.append(links(KAORU_PA))
    body.append("<h2>架空の組</h2>")
    for name in FICTIONAL:
        body += [f"<h3>{_e(LABEL[name])}</h3>", links(name)]
    if claude:
        body.append('<p><a href="fictional_for_claude.html">架空の組（Claude に渡せるページ）</a></p>')
    return "".join(body)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in ([], ["--check"]):
        die(f"引数は --check だけです（{' '.join(argv)}）")
    if not os.path.isdir(src_root()):
        die("local/t100 がありません。先に 11 回目（py reapply_t100.py）を動かしてください")
    ok, lines = check_all()
    say("確かめ（11 回目の記録と、版 explain-v17）：")
    for x in lines:
        say(x)
    if not ok:
        say(REPLAY_NG)
        return 1
    if argv == ["--check"]:
        say("確かめだけです。何も書いていません。描くときは py render_t101.py")
        return 0
    before = {p: {f: _sha(os.path.join(src_root(), p, f)) for f in ("cards.json", "outputs.json", "record.json", "behind.json")}
              for p in PAIRS}
    css = styles()
    made, shots, nums = {}, {}, {}
    for name in PAIRS:
        _data, sh, n = render_pair(name)
        shots[name], nums[name] = sh, n
    root = out_root()
    tmp = root + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    for name in PAIRS:
        d = os.path.join(tmp, "screens", name)
        os.makedirs(d)
        made[name] = []
        for fname, title, body in shots[name]:
            open(os.path.join(d, fname), "w", encoding="utf-8").write(page(title, body, css))
            made[name].append((fname, title, bool(body)))
    parts = [f'<p class="t98-note">架空の組（{"・".join(FICTIONAL)}）の画面だけです。KAORU×PA の画面は入っていません。</p>']
    for name in FICTIONAL:
        parts += [f"<h1>{_e(LABEL[name])}</h1>", _shots_body(shots[name])]
    open(os.path.join(tmp, "fictional_for_claude.html"), "w", encoding="utf-8").write(page("架空の組（Claude に渡せるページ）", "".join(parts), css))
    kp = ('<p class="t98-note">KAORU×PA の画面（画面1 と画面3）をまとめたページです。見るのは、本物の文でも見本と同じように読めるか'
          '（長い文・目的の欄が無い人の求めで崩れないか）です。このページは Claude にも設計のトークにも渡しません。</p>' + _shots_body(shots[KAORU_PA]))
    open(os.path.join(tmp, "kaoru_pa_screens.html"), "w", encoding="utf-8").write(page("KAORU×PA の画面（まとめ）", kp, css))
    open(os.path.join(tmp, "index.html"), "w", encoding="utf-8").write(page("一覧", index_html(made, True, True), css))
    after = {p: {f: _sha(os.path.join(src_root(), p, f)) for f in before[p]} for p in PAIRS}
    if after != before:
        shutil.rmtree(tmp, ignore_errors=True)
        die(f"描いている間に 11 回目の記録が変わりました。{REPLAY_NG}")
    v17 = RT.load(version=load_config({})["t101"]["version"], env={})
    rec = {"experiment": "t101", "version": "t101", "display": X.D101_VERSION,
           "explain_version_key": RT.version_key(v17, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION), "source": "local/t100",
           "source_sha256": before, "pairs": list(PAIRS), "numbers": nums, "calls": 0, "state": "done"}
    json.dump(rec, open(os.path.join(tmp, "record.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    shutil.rmtree(root, ignore_errors=True)
    os.replace(tmp, root)
    for name in PAIRS:
        n = nums[name]
        say(f"[{LABEL[name]}] 画面 {n['screens']}・つながりの枠 {n['frames']}・見つからなかった目的（枠）{n['none_frame']}・"
            f"見つからなかった目的（二行）{n['none_line']}・全文を見る {n['full']}・条件の行 {n['cond']}")
    say("できました。local/t101/index.html をブラウザで開いてください（11 回目の記録は書き換えていません。AI には聞いていません）")
    say("KAORU×PA の画面 4 枚は local/t101/kaoru_pa_screens.html にもまとめました（KAORU が見るだけ。渡さない）")
    say("設計のトークに渡すのは、PowerShell の数と local/t101/fictional_for_claude.html だけです")
    return 0


if __name__ == "__main__":
    sys.exit(main())
