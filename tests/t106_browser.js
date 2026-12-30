// 指示書106 の直し（テスト 780）：本物のブラウザ（Chromium・幅 390px）で、プロフィールの画面のボタンが見えるかと高さを測る。
// playwright が無い所では、テストが飛ばす。入力（stdin の JSON）：{ base, cookie_name, cases: [{name, cookie, path}], ids }
// 出力：{ <name>: { ids: {id: {visible, h}}, regText, overflow } }。見える＝checkVisibility()（上の枠と CSS も含めて）。
const { chromium } = require("playwright");

let buf = "";
process.stdin.on("data", d => { buf += d; });
process.stdin.on("end", async () => {
  const inp = JSON.parse(buf);
  const br = await chromium.launch();
  const out = {};
  try {
    for (const c of inp.cases) {
      const ctx = await br.newContext({ viewport: { width: 390, height: 844 } });
      if (c.cookie) await ctx.addCookies([{ name: inp.cookie_name, value: c.cookie, url: inp.base }]);
      const pg = await ctx.newPage();
      await pg.goto(inp.base + c.path, { waitUntil: "networkidle" });
      await pg.waitForTimeout(300);
      out[c.name] = await pg.evaluate(ids => {
        const r = {};
        for (const id of ids) {
          const e = document.getElementById(id);
          r[id] = e ? { visible: e.checkVisibility(), h: Math.round(e.getBoundingClientRect().height) } : null;
        }
        const reg = document.querySelector("#regBox a");
        r["regBoxLink"] = reg ? { visible: reg.checkVisibility(), h: Math.round(reg.getBoundingClientRect().height) } : null;
        const t = document.getElementById("regText");
        return { ids: r, regText: t && t.checkVisibility() ? t.textContent : null,
                 overflow: document.documentElement.scrollWidth > window.innerWidth };
      }, inp.ids);
      await ctx.close();
    }
  } finally { await br.close(); }
  process.stdout.write(JSON.stringify(out));
});
