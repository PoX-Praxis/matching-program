// 指示書106 の直し（テスト 779）：プロフィールの画面の本物の script を、本物の HTML の木（親子と style の display）の上で動かす。
// 「見える」＝その要素と、上の枠（親・祖先）のどれも display が none でないこと。ブラウザが無い所（CI）でも動く。
// fetch は本物のサーバー（テストが立てる 127.0.0.1）へ送る。画面の部品（PoX・PoXProfileView など）は何もしない置き物。
// 入力（stdin の JSON）：{ tree, script, base, cookie, sid, ids }。出力：{ ids: {id: {visible, own, hidden_by}}, text, login }
const vm = require("vm");

function main(inp) {
  const els = inp.tree.map(o => makeEl(o));
  inp.tree.forEach((o, i) => { els[i].parent = o.parent == null ? null : els[o.parent]; });
  const byId = {};
  els.forEach(e => { if (e.id && !byId[e.id]) byId[e.id] = e; });
  const loose = {};                                   // 木に無い id（script が innerHTML で作るものなど）は木の外の置き物
  const doc = {
    getElementById: id => byId[id] || (loose[id] = loose[id] || makeEl({ tag: "div", id })),
    querySelector: () => makeEl({}), querySelectorAll: () => [], createElement: t => makeEl({ tag: t }),
    addEventListener() {}, body: makeEl({ tag: "body" }),
  };
  let pending = 0, login = false;
  const ctx = {
    document: doc, console, setTimeout, clearTimeout, URLSearchParams,
    location: { replace() {}, href: "", pathname: "/", search: "" },
    alert() {}, confirm: () => true,
    PoX: { me: async () => inp.sid, loginRedirect() { login = true; }, handle: () => false,
           opened: async () => {}, notices: async () => null },   // 指示書107 の点とお知らせ（何もしない）
    PoXProfileView: { render() {}, renderNecessity() {}, esc: s => String(s == null ? "" : s) },
    PoXTrajectory: { load() {} }, PoXReason: { previewHtml: () => "", offerHtml: () => "" },
    PoXExplain: { loadExchange: async () => {}, wireSupplement() {} },
    fetch: async (u, o = {}) => {
      pending++;
      try {
        const headers = Object.assign({}, o.headers || {});
        if (inp.cookie) headers.Cookie = inp.cookie;
        const r = await fetch(inp.base + u, Object.assign({}, o, { headers, redirect: "manual" }));
        const body = await r.text();
        return { ok: r.ok, status: r.status, json: async () => JSON.parse(body || "null"), text: async () => body };
      } finally { pending--; }
    },
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(inp.script, ctx);
  const wait = ms => new Promise(r => setTimeout(r, ms));
  return (async () => {
    for (let quiet = 0, n = 0; quiet < 4 && n < 200; n++) { await wait(25); quiet = pending ? 0 : quiet + 1; }
    const out = {};
    for (const id of inp.ids) {
      const e = byId[id];
      if (!e) { out[id] = { visible: false, own: null, hidden_by: "木に無い" }; continue; }
      let hid = null;
      for (let p = e; p; p = p.parent) if (p.style.display === "none") { hid = p; break; }
      out[id] = { visible: !hid, own: e.style.display,
                  hidden_by: hid ? (hid === e ? "自分" : `<${hid.tag} id=${hid.id || ""} class=${hid.cls}>`) : null };
    }
    const text = {};
    for (const id of ["regText", "notice"]) text[id] = byId[id] ? byId[id].textContent : null;
    return { ids: out, text, login };
  })();
}

function makeEl(o) {
  let html = "";
  return {
    id: o.id || null, tag: o.tag || "div", cls: o.cls || "", parent: null,
    style: { display: o.display || "" }, textContent: "", className: o.cls || "", disabled: false, dataset: {}, value: "",
    get innerHTML() { return html; }, set innerHTML(v) { html = String(v); },
    querySelector: () => makeEl({}), querySelectorAll: () => [], addEventListener() {}, setAttribute() {},
    getAttribute: () => null, appendChild: c => c, remove() {}, focus() {}, scrollIntoView() {},
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
  };
}

let buf = "";
process.stdin.on("data", d => { buf += d; });
process.stdin.on("end", () => {
  main(JSON.parse(buf)).then(r => { process.stdout.write(JSON.stringify(r)); })
    .catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
});
