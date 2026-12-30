// 指示書109（テスト 794）：本物のブラウザ（Chromium・幅 390px）で、接続を終える確認・終わった後の両側・見送りの確認・
// 受けない相手の一覧が、横にはみ出さないかと、押す所の高さを測る。playwright が無い所では、テストが飛ばす。
// 入力（stdin の JSON）：{ base, cookie_name, cases: [{name, cookie, path, click?, check: [selector]}], shots }
// 出力：{ <name>: { els: {selector: {visible, h}}, text, overflow } }。shots があれば、そこに画面の写し（架空の人だけ）。
const { chromium } = require("playwright");
const path = require("path");

let buf = "";
process.stdin.on("data", d => { buf += d; });
process.stdin.on("end", async () => {
  const inp = JSON.parse(buf);
  const br = await chromium.launch();
  const out = {};
  try {
    for (const c of inp.cases) {
      const ctx = await br.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: inp.shots ? 2 : 1 });
      await ctx.addCookies([{ name: inp.cookie_name, value: c.cookie, url: inp.base }]);
      const pg = await ctx.newPage();
      await pg.goto(inp.base + c.path, { waitUntil: "networkidle" });
      await pg.waitForTimeout(300);
      if (c.click) {
        await pg.locator(c.click).first().click();
        await pg.waitForTimeout(300);
      }
      out[c.name] = await pg.evaluate(sels => {
        const els = {};
        for (const s of sels) {
          const e = document.querySelector(s);
          els[s] = e ? { visible: e.checkVisibility(), h: Math.round(e.getBoundingClientRect().height) } : null;
        }
        return { els, text: document.body.innerText,
                 overflow: document.documentElement.scrollWidth > window.innerWidth };
      }, c.check);
      if (inp.shots) await pg.screenshot({ path: path.join(inp.shots, c.name + ".png"), fullPage: true });
      await ctx.close();
    }
  } finally { await br.close(); }
  process.stdout.write(JSON.stringify(out));
});
