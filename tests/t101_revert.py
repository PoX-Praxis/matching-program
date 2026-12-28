"""指示書101 で templates/ に足したもの（保存した表示が d101-v1 のときだけ当たる CSS と、画面3 の形）の一覧。テスト用（テストのファイルではない）。

足した塊は「/* d101-v1 { */」〜「/* } d101-v1 */」で囲んである。塊を外し、下の行の置き換えを元に戻すと、main（指示書100 の後）と
1 バイトも同じ（テスト 728・test_t98 の 698）。d101-v1 でない申請の受信箱の画面が前のままであることの確かめ。"""
import hashlib
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_SHA256 = {"templates/inbox.html": "e509ab3907564defc72f7b837faab11feb1ce25fce1d84b795fee7fb4ef305f9",
               "templates/_explanation.html": "41ad68ede2ce3e38a386fc569f0f4aa2fa4a358a0fc7983dd617f6fe83c8cb43"}
BLOCK = re.compile(r"[ \t]*/\* d101-v1 \{ \*/\n.*?/\* \} d101-v1 \*/\n(?:\n(?=function syncApprove))?", re.S)
# （いまの文, main の文）。それぞれ 1 回だけ出る
LINES = {
    "templates/inbox.html": [
        ("    if (await loadIncomingExplanation(card, from, o)) return;", "    if (await loadIncomingExplanation(card, from)) return;"),
        ("async function loadIncomingExplanation(card, other, o) {", "async function loadIncomingExplanation(card, other) {"),
        ('    if (d.layout === "d101-v1" && d.screen3 && o) return await renderD101(card, other, o, d);   // 指示書101 §3\n', ""),
    ],
    "templates/_explanation.html": [
        ("  async function loadExchange(root, other, opts) {", "  async function loadExchange(root, other) {"),
        ("    const msgs = (opts && opts.skipOffer ? [] : (d.offer_messages || []).map(o => li(\" ex-x-offer\", `${o.name}`, "
         "`${o.at}（申請の文）`, o.text)))\n",
         "    const msgs = (d.offer_messages || []).map(o => li(\" ex-x-offer\", `${o.name}`, `${o.at}（申請の文）`, o.text))\n"),
        ("""    root.innerHTML = opts
      ? `<div class="ex-x ex-x-d101"><div class="ex-x-h">${esc(opts.head)}</div>
      ${open ? `<p class="ex-x-note">${esc(opts.note)}<br>${EXCHANGE_NOTE}</p>` : ""}
      ${msgs.length ? `<ul class="ex-x-list">${msgs.join("")}</ul>` : ""}${form}</div>`
      : `<div class="ex-x">""", """    root.innerHTML = `<div class="ex-x">"""),
        ("        if (r.ok) { await loadExchange(root, other, opts); return; }", "        if (r.ok) { await loadExchange(root, other); return; }"),
    ],
}


def reverted(path):
    """いまのファイルから、指示書101 で足したものを外した文（main と同じはず）。置き換える文が 1 回ずつ無ければ ValueError。"""
    text = open(os.path.join(ROOT, path), encoding="utf-8").read()
    text, n = BLOCK.subn("", text)
    if not n:
        raise ValueError(f"{path}: d101-v1 の塊が無い")
    for now, main in LINES[path]:
        if text.count(now) != 1:
            raise ValueError(f"{path}: 置き換える文が 1 回ではない：{now[:40]}")
        text = text.replace(now, main)
    return text


def reverted_sha256(path):
    return hashlib.sha256(reverted(path).encode("utf-8")).hexdigest()
