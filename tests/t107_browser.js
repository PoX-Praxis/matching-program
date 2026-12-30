// 指示書107（テスト 815・816）：本物のブラウザ（Chromium・幅 390px）で、点・お知らせ・メッセージの行・マイページの 1 行・
// 承認した直後の画面・取り下げの確認が見えるか（外の枠も含めて）、横にはみ出さないか、押す所の高さを測る。
// playwright が無い所では、テストが飛ばす。架空の人だけ。
// 入力（stdin の JSON）：{ base, cookie_name, cases: [{name, cookie, path, dark?, fail?: [url の一部], steps?: [{click}|{wait}],
//                       check: [selector]}], shots }
// 出力：{ <name>: { els: {selector: {visible, h, w}}, text, overflow, focus, dot: {color, bg}, label } }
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
      if (c.dark) await ctx.addInitScript(() => { try { localStorage.setItem("pox_theme", "dark"); } catch (e) {} });
      const pg = await ctx.newPage();
      for (const f of c.fail || []) {
        await pg.route(u => u.href.includes(f), route => route.fulfill({ status: 500, body: "{}", contentType: "application/json" }));
      }
      await pg.goto(inp.base + c.path, { waitUntil: "networkidle" });
      await pg.waitForTimeout(300);
      for (const s of c.steps || []) {
        if (s.click) await pg.locator(s.click).first().click();
        await pg.waitForLoadState("networkidle");
        await pg.waitForTimeout(s.wait || 300);
      }
      out[c.name] = await pg.evaluate(sels => {
        const els = {};
        for (const s of sels) {
          const e = document.querySelector(s);
          const r = e && e.getBoundingClientRect();
          // 押せる所：真ん中から上下左右に 21px の点が、その要素（か中の要素）に当たるか（見た目より広い押す所も数える）
          const cx = r ? r.left + r.width / 2 : 0, cy = r ? r.top + r.height / 2 : 0;
          const hit = e ? [[cx, cy - 21], [cx, cy + 21], [cx - 21, cy], [cx + 21, cy]].every(([x, y]) => {
            const t = document.elementFromPoint(x, y); return !!t && (t === e || e.contains(t)); }) : false;
          els[s] = e ? { visible: e.checkVisibility({ visibilityProperty: true, opacityProperty: true }),
                         h: Math.round(r.height), w: Math.round(r.width), hit44: hit } : null;
        }
        const dot = document.getElementById("navDot");
        const st = dot && getComputedStyle(dot);
        const nav = document.getElementById("poxNav");
        return { els, text: document.body.innerText,
                 overflow: document.documentElement.scrollWidth > window.innerWidth,
                 focus: document.activeElement ? document.activeElement.id : "",
                 dot: st ? { color: st.backgroundColor, bg: nav ? getComputedStyle(nav).backgroundColor : "" } : null,
                 label: (document.getElementById("navMenuBtn") || {}).ariaLabel || "" };
      }, c.check);
      if (inp.shots) await pg.screenshot({ path: path.join(inp.shots, c.name + ".png"), fullPage: !c.top });
      await ctx.close();
    }
  } finally { await br.close(); }
  process.stdout.write(JSON.stringify(out));
});
