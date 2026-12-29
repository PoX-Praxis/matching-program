"""指示書102 順2・順3 の試し（KAORU の PC・架空の 5 組だけ）。本番の流れ（src/explain_service.py）を、手元の空の DB で動かす。
Render と本番の DB は使わない（DATABASE_URL は読まない）。出力は local/t102/ だけ。画面には数だけを出す。

使い方（このフォルダで。Windows は py、Linux は python3）:
  py run_t102.py check        AI・鍵・前の記録（local/t100）があるかを見る。AI に答えを作らせない
  py run_t102.py step2        順2：この PC の中で 5 組を作る。途中で AI を 1 回止めて、起こし直す
  py run_t102.py step3b       順3-b：トンネルを通して 1 組だけ作る（通行証なし・鍵なしが断られるかも見る）
  py run_t102.py step3c       順3-c：再起動・スリープの後に、AI と照合とトンネルが戻ったかを見る。AI に答えを作らせない
  py run_t102.py count-t100   local/t100 の記録から、経験を根拠にした組の数を数える（KAORU×PA を含む。文は出さない・AI は動かさない）

- 架空の 5 組は synthetic_v1 の synS・synL・synM・synS10・synM_kyomei（指示書100 の 11 回目と同じ）。KAORU×PA の文は使わない
- 合格の見方（順2）：5 組とも保存・選んだ組と状態が 11 回目（local/t100）と同じ（経験を根拠にした組だけは違ってよい）・
  二重の保存 0・記録（予定の行・回の記録・向きの meta・入れ物の記録）に架空の文 0
- 順3-b のトンネルの行き先と通行証は .env の POX_T102_TUNNEL_URL・POX_T102_ACCESS_ID・POX_T102_ACCESS_SECRET（画面に出さない）"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

os.environ.pop("DATABASE_URL", None)          # 本番の DB にはつながない（db_connect は読み込みのときに見る）

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import explain_ai as AI  # noqa: E402

LOCAL = os.path.join(ROOT, "local", "t102")
T100 = os.path.join(ROOT, "local", "t100")
FIVE = ("synS", "synL", "synM", "synS10", "synM_kyomei")
EXPERIENCE_REF = re.compile(r"\.state\.経験$")
MAX_DRAINS = 8                                 # まとめて作る回の上限（AI が戻らないときに止まる）
HEALTH_WAIT = 600                              # 起こし直した AI の返事を待つ秒
INTERRUPT_DELAY = 3                            # 2 組ができてから AI を止めるまでの秒（次の組の呼び出しの途中で止める）
POLL = 1                                       # 様子を見る間（秒）


def say(msg):
    print(msg, flush=True)


def die(msg, code=1):
    say(f"止めました: {msg}")
    sys.exit(code)


def dump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ── 組と、作り方 ─────────────────────────────────────────────────────────────────
def subjects(pid):
    """組の二人の subject（一人目が小さい番号になる名前。11 回目の A・B と同じ順で作る）。"""
    return f"t102-{pid}-a", f"t102-{pid}-b"


def people(pids=FIVE):
    from explain_pipeline import synthetic as SY
    allp = SY.all_pairs()
    inputs, names = {}, {}
    for pid in pids:
        sp = allp[pid]
        a, b = subjects(pid)
        inputs[a], inputs[b] = sp["a"], sp["b"]
        nm = list(sp.get("names") or ["", ""]) + ["", ""]
        names[a], names[b] = nm[0], nm[1]
    return inputs, names


def setup_env(endpoint, key, access=None, pids=FIVE):
    """本番の流れの環境（この試しのプロセスの中だけ）。許可リストは架空の組だけ。"""
    os.environ.update({"POX_EXPLAIN_BACKEND": "local_http", "POX_EXPLAIN_VERSION": AI.VERSION, "POX_EXPLAIN_ENDPOINT": endpoint,
                       "POX_EXPLAIN_ENDPOINT_KEY": key, "POX_EXPLANATION": "allowlist", "POX_DEBUG": "1",   # 手元の空の DB（開発用の鍵）
                       "POX_EXPLANATION_ALLOWLIST": ",".join("+".join(subjects(p)) for p in pids)})
    for n in ("POX_EXPLAIN_ACCESS_ID", "POX_EXPLAIN_ACCESS_SECRET"):
        os.environ.pop(n, None)
    if access:
        os.environ["POX_EXPLAIN_ACCESS_ID"], os.environ["POX_EXPLAIN_ACCESS_SECRET"] = access
    import explain_service as XSV
    XSV._CFG = None
    return XSV


def new_db(folder):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "pox.db")
    if os.path.exists(path):
        os.remove(path)
    import schema
    schema.init(path)
    return path


def context(XSV, pids=FIVE):
    inputs, names = people(pids)
    return XSV.Context(lambda s: inputs.get(s), lambda s: names.get(s))


def shape(card):
    """選んだ組と状態（目的ごとの番号・状態・要素の組）。指示書100 の 11 回目と比べる形。"""
    return [[p["ref"], p["status"], sorted([e["need_ref"], e["offer_ref"], e["relation"]] for e in p["elements"])]
            for k in ("purposes", "reverse_purposes") for p in card[k]]


def experience_based(card):
    return any(EXPERIENCE_REF.search(e["need_ref"]) or EXPERIENCE_REF.search(e["offer_ref"])
               for k in ("purposes", "reverse_purposes") for p in card[k] for e in p["elements"])


def made_cards(db, ctx, XSV, pids=FIVE):
    import explanation_store as S
    get = XSV.direction_getter(ctx, db_path=db)
    out = {}
    for pid in pids:
        a, b = subjects(pid)
        out[pid] = {"A": S.card_for(a, b, db_path=db, direction_of=get), "B": S.card_for(b, a, db_path=db, direction_of=get)}
    return out


def t100_cards(pid):
    path = os.path.join(T100, pid, "cards.json")
    if not os.path.exists(path):
        return None
    return json.load(open(path, encoding="utf-8"))["cards"]


def compare_t100(cards, pids=FIVE):
    """11 回目と同じか（数だけ）：同じ組の数・違う組の数・違う組のうち経験を根拠にした組がある数・11 回目の記録が無い数。"""
    out = {"same": 0, "different": 0, "different_experience": 0, "no_t100": 0}
    for pid in pids:
        old = t100_cards(pid)
        if not old:
            out["no_t100"] += 1
            continue
        new = cards[pid]
        if all(new[w] and shape(new[w]) == shape(old[w]) for w in ("A", "B")):
            out["same"] += 1
        else:
            out["different"] += 1
            out["different_experience"] += int(any(experience_based(old[w]) for w in ("A", "B")))
    return out


# ── 記録に文が無いか ─────────────────────────────────────────────────────────────
def _texts(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _texts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _texts(v)


def pieces(pids=FIVE, n=8):
    """架空の二人の文の、8 字ずつの切れ端（記号・番号を除いた、文字の並び）。"""
    inputs, _ = people(pids)
    out = set()
    for p in inputs.values():
        for t in _texts(p):
            t = re.sub(r"\s", "", t)
            if len(t) >= n and not re.fullmatch(r"[\x00-\x7f]+", t):
                out.update(t[i:i + n] for i in range(0, len(t) - n + 1, 4))
    return out


def record_texts(db):
    """記録（予定の行・回の記録・向きの meta）の文字。説明そのもの（direction_json）は数えない（保存するもの）。"""
    from db_connect import get_connection
    rows = []
    with get_connection(db) as con:
        for sql in ("SELECT record_json, reason FROM explanation_queue", "SELECT record_json FROM explanation_batches",
                    "SELECT meta_json FROM explanation_directions"):
            rows += [str(x or "") for r in con.execute(sql).fetchall() for x in r]
    return "\n".join(rows)


def container_log():
    r = AI.run(["docker", "logs", AI.NAME], timeout=120)
    return ((r.stdout or "") + (r.stderr or "")) if r else ""


def text_hits(haystack, ps):
    return sum(1 for p in ps if p in haystack)


def double_saves(db):
    from db_connect import get_connection
    with get_connection(db) as con:
        rows = con.execute("SELECT need_subject, offer_subject, COUNT(*) FROM explanation_directions WHERE source='generated' "
                           "GROUP BY need_subject, offer_subject").fetchall()
    return {"directions": len(rows), "rows": sum(r[2] for r in rows), "double": sum(1 for r in rows if r[2] > 1)}


# ── 経験を根拠にした組（local/t100）────────────────────────────────────────────────
def count_t100():
    """local/t100 の組ごとのカードから、経験の欄を根拠にした要素の数（向きごと。文は出さない・AI は動かさない）。"""
    if not os.path.isdir(T100):
        return None
    out = {}
    for name in sorted(os.listdir(T100)):
        cards = t100_cards(name)
        if not cards:
            continue
        a = cards["A"]                                     # A のカードに二つの向きがある（求めの側と、相手の側）
        els = [e for k in ("purposes", "reverse_purposes") for p in a[k] for e in p["elements"]]
        exp = [e for e in els if EXPERIENCE_REF.search(e["need_ref"]) or EXPERIENCE_REF.search(e["offer_ref"])]
        out[name] = {"elements": len(els), "experience": len(exp),
                     "purposes_with_experience": sum(1 for k in ("purposes", "reverse_purposes") for p in a[k]
                                                     if any(EXPERIENCE_REF.search(e["need_ref"]) or EXPERIENCE_REF.search(e["offer_ref"])
                                                            for e in p["elements"]))}
    return out


# ── AI を待つ・止める ─────────────────────────────────────────────────────────────
def wait_health(base, seconds=HEALTH_WAIT):
    t = time.time()
    while time.time() - t < seconds:
        if AI.http(base + "/health")[0] == 200:
            return True
        time.sleep(POLL * 5)
    return False


def restart_ai():
    r = AI.run(["docker", "restart", AI.NAME], timeout=300)
    return bool(r and r.returncode == 0)


def drain_until_done(XSV, ctx, db, base, pids, interrupt_after=None):
    """予定の組がみな作れるまで、まとめて作る回をくり返す。interrupt_after：その数の組ができたら、AI を 1 回止めて起こし直す。"""
    import threading
    import explain_queue as Q
    stopped = {"done": False, "at": None}

    def watch():
        while not stopped["done"]:
            if (Q.counts(db).get("done") or 0) >= interrupt_after:
                time.sleep(INTERRUPT_DELAY)                  # 次の組の呼び出しの途中で止める
                stopped["at"] = Q.counts(db).get("done") or 0
                restart_ai()
                stopped["done"] = True
                return
            time.sleep(POLL)
    th = threading.Thread(target=watch, daemon=True) if interrupt_after is not None else None
    if th:
        th.start()
    runs = []
    for _ in range(MAX_DRAINS):
        res = XSV.drain(ctx, db_path=db)
        runs.append({k: res.get(k) for k in ("pairs", "made", "reason")} | {"results": [r["status"] for r in res.get("results") or []]})
        if (Q.counts(db).get("done") or 0) >= len(pids):
            break
        wait_health(base)
    stopped["done"] = True
    return runs, stopped["at"]


# ── 命令 ─────────────────────────────────────────────────────────────────────────
def check():
    cfg = AI.config()
    d = AI.status_data(cfg)
    AI.show_status(d)
    ok = d["ai"]["health"] and d["ai"]["keyless_refused"] and d["ai"]["model_ok"] and d["ai"]["n_ctx_ok"] and not d["t88_running"]
    say(f"— 11 回目の記録（local/t100）: {'ある' if os.path.isdir(T100) else '無い（比べられません）'}")
    say("準備ができています" if ok else "準備ができていません（上の いいえ を直してください）")
    return ok


def step2():
    cfg = AI.config()
    env = AI.load_env()
    key = env.get(AI.KEY_NAME) or ""
    if len(key) < AI.KEY_MIN:
        die("鍵がありません。先に explain_ai.py start を動かしてください")
    before = AI.status_data(cfg, env)
    if not before["ai"]["health"]:
        die("説明の AI が返事をしません。explain_ai.py status を見てください")
    if before["t88_running"]:
        die("試しの入れ物 pox-t88 が動いています（同時に動かさない）")
    if not before["enough"]:
        die("GPU か主メモリの空きが足りません（照合の AI と同時に動かせない）。explain_ai.py status の数を設計のトークに渡してください")
    base = f"http://127.0.0.1:{AI.port(env)}"
    XSV = setup_env(base, key)
    folder = os.path.join(LOCAL, "step2")
    db = new_db(folder)
    ctx = context(XSV)
    queued = sum(XSV.enqueue_for(subjects(p)[0], db_path=db, ctx=ctx) for p in FIVE)
    t0 = time.time()
    runs, stopped_at = drain_until_done(XSV, ctx, db, base, FIVE, interrupt_after=2)
    seconds = round(time.time() - t0, 1)
    import explain_queue as Q
    cards = made_cards(db, ctx, XSV)
    ps = pieces()
    after = AI.status_data(cfg, env)
    summary = {"queued": queued, "drains": runs, "stopped_after_done": stopped_at, "seconds": seconds,
               "queue": Q.counts(db), "saved_pairs": sum(1 for p in FIVE if cards[p]["A"] and cards[p]["B"]),
               "saves": double_saves(db), "vs_t100": compare_t100(cards),
               "text_in_records": text_hits(record_texts(db), ps), "text_in_container_log": text_hits(container_log(), ps),
               "pieces": len(ps), "t100_experience": count_t100(),
               "gpu_ram": {"before": {k: before[k] for k in ("gpu", "ram", "enough")}, "after": {k: after[k] for k in ("gpu", "ram", "enough")},
                           "match_ai": after["match_ai"]}}
    dump(os.path.join(folder, "summary.json"), summary)
    show(summary)
    return summary


def show(s):
    say("— 順2 の数 —")
    say(f"  積んだ組 {s['queued']}・保存した組 {s['saved_pairs']}/5・かかった秒 {s['seconds']}・AI を止めたのは {s['stopped_after_done']} 組の後")
    say(f"  まとめて作る回: {len(s['drains'])}（{'・'.join(str(r['made']) + ('（' + str(r['reason']) + '）' if r['reason'] else '') for r in s['drains'])}）")
    say(f"  予定の状態: {json.dumps(s['queue'], ensure_ascii=False)}")
    sv = s["saves"]
    say(f"  向きの数 {sv['directions']}・行の数 {sv['rows']}・二重の保存 {sv['double']}")
    v = s["vs_t100"]
    say(f"  11 回目と同じ組 {v['same']}・違う組 {v['different']}（うち経験を根拠にした組がある {v['different_experience']}）・11 回目の記録が無い {v['no_t100']}")
    say(f"  記録に架空の文: {s['text_in_records']}・入れ物の記録に架空の文: {s['text_in_container_log']}（切れ端 {s['pieces']} 個で数えた）")
    t = s["t100_experience"]
    if t is None:
        say("  local/t100 が無いので、経験を根拠にした組は数えていません")
    else:
        say("  local/t100 の経験を根拠にした要素: " + "・".join(f"{k} {v['experience']}/{v['elements']}" for k, v in t.items()))
    g = s["gpu_ram"]
    for when in ("before", "after"):
        x = g[when]
        say(f"  {'前' if when == 'before' else '後'}：GPU の空き {(x['gpu'] or {}).get('free_mib')} MiB・主メモリの空き {(x['ram'] or {}).get('free_mib')} MiB・"
            f"足りる {AI.mark(x['enough'])}")
    m = g["match_ai"]
    say(f"  照合の AI が返事をする: {AI.mark(m) if m is not None else '見ていない（.env の ' + AI.MATCH_HEALTH_ENV + '）'}")


def _probe(url, key=None, access=None):
    """トンネルの口に 1 回だけ聞く（転送に従わない）。返り値は HTTP の番号だけ（0 は届かない）。"""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    h = {"Accept": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    if access:
        h["CF-Access-Client-Id"], h["CF-Access-Client-Secret"] = access
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, headers=h), timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:  # noqa: BLE001
        return 0


def step3b():
    env = AI.load_env()
    key = env.get(AI.KEY_NAME) or ""
    url = (env.get("POX_T102_TUNNEL_URL") or "").rstrip("/")
    access = (env.get("POX_T102_ACCESS_ID") or "", env.get("POX_T102_ACCESS_SECRET") or "")
    if not url.startswith("https://") or not all(access) or len(key) < AI.KEY_MIN:
        die(".env の POX_T102_TUNNEL_URL（https）・POX_T102_ACCESS_ID・POX_T102_ACCESS_SECRET と鍵が要ります")
    gates = {"none": _probe(url + "/props"), "access_only": _probe(url + "/props", access=access),
             "key_only": _probe(url + "/props", key=key), "both": _probe(url + "/props", key=key, access=access),
             "other_path": _probe(url + "/v1/models", key=key, access=access), "web": _probe(url + "/", key=key, access=access)}
    say("— トンネルの口（HTTP の番号）—")
    say(f"  通行証も鍵もなし {gates['none']}・通行証だけ {gates['access_only']}・鍵だけ {gates['key_only']}・両方 {gates['both']}")
    say(f"  ほかの口（/v1/models）{gates['other_path']}・Web の画面（/）{gates['web']}（404 なら閉じている）")
    if gates["both"] != 200 or gates["none"] == 200 or gates["access_only"] == 200 or gates["key_only"] == 200:
        dump(os.path.join(LOCAL, "step3b", "summary.json"), {"gates": gates, "made": 0})
        die("通行証と鍵の両方があるときだけ通る形になっていません（上の番号を設計のトークに渡してください）")
    XSV = setup_env(url, key, access, pids=FIVE[:1])
    st = XSV.startup_check()
    folder = os.path.join(LOCAL, "step3b")
    db = new_db(folder)
    ctx = context(XSV, FIVE[:1])
    queued = XSV.enqueue_for(subjects(FIVE[0])[0], db_path=db, ctx=ctx)
    t0 = time.time()
    res = XSV.drain(ctx, db_path=db)
    cards = made_cards(db, ctx, XSV, FIVE[:1])
    prev = os.path.join(LOCAL, "step2", "pox.db")
    same2 = None
    if os.path.exists(prev):
        XSV2 = setup_env("http://127.0.0.1:1", key)            # 順2 の DB を読むだけ（送らない）
        c2 = made_cards(prev, context(XSV2), XSV2, FIVE[:1])[FIVE[0]]
        same2 = all(cards[FIVE[0]][w] and c2[w] and shape(cards[FIVE[0]][w]) == shape(c2[w]) for w in ("A", "B"))
    summary = {"gates": gates, "startup": {k: st.get(k) for k in ("backend", "version")}, "queued": queued, "made": res.get("made"),
               "reason": res.get("reason"), "seconds": round(time.time() - t0, 1), "same_as_step2": same2,
               "text_in_records": text_hits(record_texts(db), pieces(FIVE[:1]))}
    dump(os.path.join(folder, "summary.json"), summary)
    say(f"— 順3-b —  作った組 {summary['made']}（{summary['reason'] or 'ok'}）・{summary['seconds']} 秒・順2 と同じ {same2}・記録に架空の文 {summary['text_in_records']}")
    return summary


def step3c():
    d = AI.status_data()
    AI.show_status(d)
    ok = bool(d["ai"]["container"] and d["ai"]["health"] and d["match_ai"] and d["tunnel"])
    if d["match_ai"] is None:
        say(f"照合の AI を見るには、.env に {AI.MATCH_HEALTH_ENV} を入れてください")
    say("AI・照合・トンネルが戻っています" if ok else "戻っていないものがあります（上の いいえ）")
    dump(os.path.join(LOCAL, "step3c", "summary.json"), {"ai": d["ai"], "match_ai": d["match_ai"], "tunnel": d["tunnel"], "ok": ok})
    return ok


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    what = argv[0] if argv else ""
    if what == "check":
        return check()
    if what == "step2":
        return step2()
    if what == "step3b":
        return step3b()
    if what == "step3c":
        return step3c()
    if what == "count-t100":
        t = count_t100()
        if t is None:
            die("local/t100 がありません")
        for k, v in t.items():
            say(f"  {k}: 要素 {v['elements']}・経験を根拠にした要素 {v['experience']}・それがある目的 {v['purposes_with_experience']}")
        return t
    say(__doc__.split("\n\n")[1])
    return None


if __name__ == "__main__":
    main()
