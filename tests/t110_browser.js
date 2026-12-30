// 指示書110（テスト 821〜838 の画面の部分）：本物のブラウザ（Chromium・幅 390px）で、画面を操作して失敗を起こす。
// 「届いたが返事が失われた」（lost：サーバーに届けてから、返事をブラウザに渡さない）と「届かなかった」（down）の両方を作る。
// playwright が無い所では、テストが飛ばす。架空の人だけ。
// 入力（stdin の JSON）：{ base, cookie_name, cases: [{ name, cookie?, path, dark?, tz?, before?: [route…], steps: [...] }], shots }
//   steps：{fill, text} | {click} | {press, key} | {check, on} | {wait} | {waitFor} |
//          {route, mode: "lost"|"down"|"slow"|"500", method?, times?} | {unroute} | {cookie: 値 | null} | {goto} | {reload} |
//          {api: {method, path, body, cookie}}（ほかの人として口を呼ぶ。画面を開いたまま、相手が何かしたとき） |
//          {snap: 名前, els?: [selector], values?: [selector]} | {shot: 名前, top?, at?: selector}
// 出力：{ <name>: { snaps: { <名前>: { text, url, storage, values, els, overflow, focus } }, console: [...], urls: [...],
//                   popups: [...], dialogs: n } }
const { chromium, request } = require("playwright");
const path = require("path");

let buf = "";
process.stdin.on("data", d => { buf += d; });
process.stdin.on("end", async () => {
  const inp = JSON.parse(buf);
  const br = await chromium.launch();
  const out = {};
  try {
    for (const c of inp.cases) {
      const ctx = await br.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: inp.shots ? 2 : 1,
                                        timezoneId: c.tz || "UTC" });
      const setCookie = async v => {
        await ctx.clearCookies();
        if (v) await ctx.addCookies([{ name: inp.cookie_name, value: v, url: inp.base }]);
      };
      await setCookie(c.cookie || null);
      if (c.dark) await ctx.addInitScript(() => { try { localStorage.setItem("pox_theme", "dark"); } catch (e) {} });
      const pg = await ctx.newPage();
      const rec = { snaps: {}, console: [], urls: [], popups: [], dialogs: 0 };
      pg.on("console", m => rec.console.push(m.text()));
      pg.on("request", r => rec.urls.push(r.url()));
      pg.on("dialog", d => { rec.dialogs += 1; d.dismiss().catch(() => {}); });   // 小窓は使わない（出たら数える）
      ctx.on("page", p => rec.popups.push(p.url()));
      const routes = {};
      const addRoute = async s => {
        let left = s.times || 1;
        const handler = async route => {
          const req = route.request();
          if ((s.method && req.method() !== s.method) || left <= 0) { await route.continue(); return; }
          left -= 1;
          if (s.mode === "lost") { await route.fetch(); await route.abort("failed"); }   // 届けてから、返事を失う
          else if (s.mode === "down") await route.abort("failed");                       // 届かない
          else if (s.mode === "slow") { await new Promise(r => setTimeout(r, 700)); await route.continue(); }   // 遅い
          else await route.fulfill({ status: 500, body: "{}", contentType: "application/json" });
        };
        routes[s.route] = handler;
        await pg.route(u => u.href.includes(s.route), handler);
      };
      for (const s of c.before || []) await addRoute(s);          // 開く前から（最初の読み込みを失敗させる）
      await pg.goto(inp.base + c.path, { waitUntil: "networkidle" });
      await pg.waitForTimeout(300);
      for (const s of c.steps || []) {
        if (s.fill) await pg.locator(s.fill).first().fill(s.text);
        else if (s.click) await pg.locator(s.click).first().click(s.force ? { force: true, timeout: 2000 } : {}).catch(e => {
          if (!s.force) throw e; });
        else if (s.press) await pg.locator(s.press).first().press(s.key);
        else if (s.check) { const l = pg.locator(s.check).first(); if (s.on === false) await l.uncheck(); else await l.check(); }
        else if (s.waitFor) await pg.locator(s.waitFor).first().waitFor({ state: "visible", timeout: 5000 });
        else if (s.route) { await addRoute(s);        } else if (s.unroute) { await pg.unroute(u => u.href.includes(s.unroute), routes[s.unroute]); }
        else if (s.api) {
          const rq = await request.newContext({ baseURL: inp.base,
            extraHTTPHeaders: { Cookie: `${inp.cookie_name}=${s.api.cookie}`, "Content-Type": "application/json" } });
          const m = s.api.method || "POST";
          const r = await rq.fetch(s.api.path, m === "GET" ? { method: m } : { method: m, data: JSON.stringify(s.api.body || {}) });
          let j = null; try { j = await r.json(); } catch (e) { j = null; }
          rec.api = (rec.api || []).concat([{ status: r.status(), body: j }]);
          await rq.dispose();
        }
        else if ("cookie" in s) await setCookie(s.cookie);
        else if (s.goto) await pg.goto(inp.base + s.goto, { waitUntil: "networkidle" });
        else if (s.reload) await pg.reload({ waitUntil: "networkidle" });
        else if (s.snap) {
          rec.snaps[s.snap] = await pg.evaluate(([els, vals]) => {
            const m = {};
            const visibleAll = e => { for (let x = e; x && x !== document.documentElement; x = x.parentElement) {
              if (!x.checkVisibility({ visibilityProperty: true, opacityProperty: true })) return false; } return true; };
            for (const sel of els || []) {
              const e = document.querySelector(sel);
              const r = e && e.getBoundingClientRect();
              const cx = r ? r.left + r.width / 2 : 0, cy = r ? r.top + r.height / 2 : 0;
              if (e) e.scrollIntoView({ block: "center" });
              const r2 = e && e.getBoundingClientRect();
              const x2 = r2 ? r2.left + r2.width / 2 : cx, y2 = r2 ? r2.top + r2.height / 2 : cy;
              const hit = e ? [[x2, y2 - 21], [x2, y2 + 21]].every(([x, y]) => {
                const t = document.elementFromPoint(x, y); return !!t && (t === e || e.contains(t)); }) : false;
              m[sel] = e ? { visible: visibleAll(e), h: Math.round(r2.height), w: Math.round(r2.width), hit44: hit,
                             right: Math.round(r2.right), role: e.getAttribute("role") || (e.closest("[role=alert]") ? "alert-in" : ""),
                             text: e.innerText || "", href: e.getAttribute("href") || "", target: e.getAttribute("target") || "",
                             disabled: !!e.disabled } : null;
            }
            const values = {};
            for (const sel of vals || []) { const e = document.querySelector(sel); values[sel] = e ? e.value : null; }
            const st = {};
            for (const [n, s] of [["local", localStorage], ["session", sessionStorage]]) {
              for (let i = 0; i < s.length; i++) { const k = s.key(i); st[n + ":" + k] = s.getItem(k); }
            }
            return { text: document.body.innerText, url: location.href, storage: JSON.stringify(st), values, els: m,
                     overflow: document.documentElement.scrollWidth > window.innerWidth,
                     focus: document.activeElement ? (document.activeElement.id || document.activeElement.className || "") : "" };
          }, [s.els || [], s.values || []]);
        } else if (s.shot) {
          if (inp.shots) {
            if (s.at) await pg.locator(s.at).first().evaluate(e => e.scrollIntoView({ block: "center" }));   // 失敗の文を真ん中に
            await pg.screenshot({ path: path.join(inp.shots, s.shot + ".png"), fullPage: !s.top && !s.at });
          }
        }
        if (!s.snap && !s.shot && !("cookie" in s) && !s.route && !s.unroute && !s.api) {
          await pg.waitForLoadState("networkidle").catch(() => {});
          await pg.waitForTimeout(s.wait || 250);
        }
      }
      out[c.name] = rec;
      await ctx.close();
    }
  } finally { await br.close(); }
  process.stdout.write(JSON.stringify(out));
});
