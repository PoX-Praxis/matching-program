"""KAORU×PA の説明を、PC の llama-server で 1 回作る（指示書88 順2 の 5・指示書89 順5・指示書90 順3【C】）。本番を通さない・本番に保存しない。
流れ（部品・候補・ラベル・確かめ・選ぶ段・後段）は、選んだ版（explain-v07／explain-v08／explain-v09）と同じコードと設定を使う。
explain-v09 はラベル v0.4（候補を小分けにして読ませる）で、架空の組は 4 つ（config.toml の [fictional_v09]）。採点は score_t90.py。
変えるのはモデルとエンジンだけ。explain-v08 の回は、取り違えを止める確かめ（C1〜C5・g89-v1）が入り、架空の組（config.toml の
[fictional]）も同じ回・同じ条件で流す。
入力:  local/t88/input.json（fetch_input.py で取る）
出力:  版ごとのフォルダ（explain-v07 は local/t88/out/・explain-v08 は local/t88/out_v08/・explain-v09 は local/t88/out_v09/）。
       すでに記録があるフォルダには書かない
       outputs.json（モデルの答え）・cards.json（カード）・record.json（数・時刻・版の記録）・same_kind_texts.json（same_kind の組の文）
       架空の組は fictional/<組>/ の下に同じ形で
画面に出すのは数と状態だけ（二人の文は出さない）。1 回で判断する：プロンプト・後段・設定を直して作り直さない
使い方:  py run_t88.py                          （1 回目と同じ explain-v07。サーバーは start_server.py で起動しておく）
         py run_t88.py --version explain-v08     （2 回目・指示書89）
         py run_t88.py --version explain-v09     （3 回目・指示書90・診断）
         py run_t88.py --url http://127.0.0.1:8080"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time

from t88_common import LOCAL, ROOT, die, fictional, load_config, load_env, out_dir, pick_version, pipeline_path, say, schemas
import t88_record as TR
from t88_endpoint import NemotronEndpoint

pipeline_path()
import explain_queue as Q  # noqa: E402
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402
from explain_pipeline import checks as CK  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402

CLASS_WORDS = ("能力で", "行いで", "資源を", "申告")


def gpu_info():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=20)
        return r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else None
    except Exception:  # noqa: BLE001
        return None


def props(base):
    import urllib.request
    try:
        with urllib.request.urlopen(base + "/props", timeout=20) as r:
            p = json.load(r)
    except Exception:  # noqa: BLE001
        return {}
    tpl = p.get("chat_template") or ""
    gs = p.get("default_generation_settings") or {}
    return {"n_ctx": gs.get("n_ctx") or p.get("n_ctx"), "build_info": p.get("build_info"), "model_path": os.path.basename(p.get("model_path") or ""),
            "chat_template_sha256": hashlib.sha256(tpl.encode("utf-8")).hexdigest() if tpl else None,
            "chat_template_has_date": bool(re.search(r"strftime|now\(|date_string", tpl))}


def summary(cards, names):
    """カードの数と状態（文は出さない）。"""
    out = {}
    for who, card in cards.items():
        kept, problems = X.check(card, names=tuple(n for n in names if n))
        ps = []
        for key in ("purposes", "reverse_purposes"):
            for p in card.get(key) or []:
                k = next((q for q in kept.get(key) or [] if q.get("ref") == p.get("ref")), None)
                t = ((k or {}).get("meaning") or {}).get("text") or ""
                ps.append({"side": key, "kind": p.get("kind"), "status": p.get("status"), "shown": bool(k and k.get("status") in X.SHOWN_STATUSES and t),
                           "elements": len(p.get("elements") or []), "meaning_sentences": t.count("。"),
                           "class_words": sum(t.count(w) for w in CLASS_WORDS), "label_words": sum(t.lower().count(w.lower()) for w in X.LABEL_WORDS)})
        out[who] = {"showable": X.showable(kept), "check_problems": len(problems), "purposes": ps}
    return out


def run_one(ep, cfg, spec, names, folder, base):
    """1 組を作り、folder に出力・カード・記録を書く。返り値: 記録。"""
    g, m, p = cfg["generation"], cfg["model"], cfg["pipeline"]
    t0 = time.time()
    out, rec = RN.run_pair(spec, ep, direction_parallel=False, max_tokens=int(g["max_tokens"]), origin=t0, clock=time.time,
                           cells=tuple(p["cells"]), label_sha=cfg["prompts"]["label_sha256"], select_sha=cfg["prompts"]["select_sha256"],
                           bound_for_no_purpose=bool(p["bound_for_no_purpose"]), strip_label_words=bool(p["strip_label_words"]),
                           guards=p.get("guards"), label_batch=p.get("label_batch"))
    wall = round(time.time() - t0, 1)
    for q in rec["requests"]:                                  # 答えのトークン数（llama-server の /tokenize で数える）
        src = out["label" if q["stage"] == "label" else "select"][q["id"]]
        try:
            q["content_tokens"] = ep.count_tokens(src["text"]) if src.get("text") else 0
        except Exception:  # noqa: BLE001
            q["content_tokens"] = None
        q["json_ok"] = bool(CK.parse(src.get("text") or "")) if q["stage"] == "label" else X_json_ok(src.get("text"))
    cards = {"A": out["cards"]["A"], "B": out["cards"]["B"]}
    dist, same_kind, sk_texts = TR.labels(spec, out, p["cells"], p["bound_for_no_purpose"])
    record = {"experiment": cfg["experiment"]["id"], "version": cfg["experiment"]["version"], "pair": spec["id"], "wall_seconds": wall,
              "record": rec, "summary": summary(cards, names), "stages": TR.stages(rec), "labels": dist, "same_kind": same_kind,
              "label_batches": TR.batches(rec),
              "guards": TR.guards_total(rec), "adopted": TR.adopted(cards),
              "versions": {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
                           "engine": {k: cfg["engine"][k] for k in ("name", "commit", "build", "image")}, "server": cfg["server"],
                           "server_props": props(base), "generation": spec["generation"]["decoding"],
                           "prompts": cfg["prompts"], "pipeline": cfg["pipeline"],
                           "grammar": {k: {"file": v["file"], "sha256": v["sha256"]} for k, v in ep.schemas.items()},
                           "gpu": gpu_info(), "input_sha256": spec["input_sha256"], "code_commit": _git_commit()}}
    os.makedirs(folder, exist_ok=True)
    json.dump(out, open(os.path.join(folder, "outputs.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"order": spec["order"], "names": {"A": names[0], "B": names[1]}, "cards": cards},
              open(os.path.join(folder, "cards.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(sk_texts, open(os.path.join(folder, "same_kind_texts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(record, open(os.path.join(folder, "record.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return record


def report(label, record):
    rec = record["record"]
    say(f"[{label}] できました（全体 {record['wall_seconds']} 秒）。数と状態:")
    for q in rec["requests"]:
        tm = q.get("timings") or {}
        say(f"  {q['stage']} {q['id']}: {round((q.get('t_end') or 0) - (q.get('t_send') or 0), 1)} 秒・入力 {tm.get('prompt_n')}・"
            f"出力 {tm.get('predicted_n')} token（毎秒 {round(tm.get('predicted_per_second') or 0, 1)}）・止まり方 {q.get('finish_reason')}・"
            f"JSON {'読めた' if q.get('json_ok') else '崩れ'}・誤り {q.get('error') or 'なし'}")
    say("  候補 " + json.dumps(rec["counts"].get("cands"), ensure_ascii=False))
    lb = record.get("label_batches")
    if lb:                                                          # ラベル v0.4 の小分け（指示書90）
        say(f"  小分け: 回数 {lb['batches']}・候補 {lb['candidates']}・入力の合計 {lb['prompt_tokens']} token（部品の行 {lb['atom_lines']}。"
            f"繰り返しを除くと {lb['atoms_unique']}）・出力 {lb['completion_tokens']} token・区分けに合わず unclear に下げた {lb['demoted']}・"
            f"一覧に無い語 {lb['invalid']}・知らない番号 {lb['unknown']}")
        for pid, st in lb["by_dir"].items():
            say(f"    {pid}: {'通った' if st['ok'] else '失敗（' + st['fail']['batch'] + '・' + st['fail']['reason'] + '）・この向きは使わない'}・"
                f"送った {st['sent']}/{st['batches']}")
    say("  ラベル（確かめの後） " + json.dumps(record["labels"]["final"], ensure_ascii=False) + "・モデルの答え " +
        json.dumps(record["labels"]["model"], ensure_ascii=False) + f"・same_kind の組 {len(record['same_kind'])}")
    if record["guards"]:
        say("  確かめ（C1〜C5） " + json.dumps({k: v for k, v in record["guards"].items() if k != "version"}, ensure_ascii=False))
    for who, s in record["summary"].items():
        say(f"  カード {who}: 出せる {s['showable']}・機械の確かめで落ちた所 {s['check_problems']}")
        for q in s["purposes"]:
            say(f"    {q['side']} {q['kind']} {q['status']}: ① {'出た' if q['shown'] else '出ない'}（{q['meaning_sentences']} 文）・"
                f"組 {q['elements']}・分類の言葉 {q['class_words']}・ラベルの語 {q['label_words']}")


def fictional_specs(cfg):
    """架空の組（config.toml の [fictional]・[fictional_v09] のうち、この版のもの）。もとのファイルの sha256 が違えば止める（組を替えない）。"""
    fc = fictional(cfg)
    if not fc:
        return []
    raw = open(os.path.join(ROOT, fc["source"]), "rb").read()
    if hashlib.sha256(raw).hexdigest() != fc["source_sha256"]:
        die("架空の組のもとのファイルが、決めたときと違います（組を替えない）")
    by_id = SY.all_pairs()                                          # synS・synL・synM・synS10・synM_kyomei（pairs() の 3 組は前のまま）
    out = []
    for pid in fc["pairs"]:
        s = dict(by_id[pid])
        s["input_sha256"] = hashlib.sha256(raw).hexdigest()
        s["order"] = ["A", "B"]
        out.append(s)
    return out


def main():
    env = load_env()
    ver = pick_version(load_config(env), env)
    cfg = load_config(env, ver)
    base = (sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    folder = out_dir(cfg)
    if os.path.exists(os.path.join(folder, "record.json")):
        die(f"{os.path.relpath(folder, ROOT)} には、もう記録があります（1 回で判断する。前の出力は消さない）")
    path = os.path.join(LOCAL, "input.json")
    if not os.path.exists(path):
        die("local/t88/input.json がありません。先に fetch_input.py を動かしてください")
    raw = open(path, "rb").read()
    inp = json.loads(raw.decode("utf-8"))
    sc = schemas(cfg)
    ep = NemotronEndpoint(base, cfg, sc)
    if not ep.healthy():
        die("サーバーが返事をしません（start_server.py で起動し、check_server.py で確かめてから）")
    a, b = inp["order"]
    x, y = Q.ordered(a, b)
    px, py = inp["people"][x]["input"], inp["people"][y]["input"]
    if not px or not py:
        die("二人のどちらかの入力がありません")
    nx, ny = inp["people"][x].get("name") or "", inp["people"][y].get("name") or ""
    g = cfg["generation"]
    m = cfg["model"]
    gen = {"model": f"{m['official']}/{m['file']}", "revision": m["revision"],
           "decoding": {k: g[k] for k in ("temperature", "top_k", "top_p", "min_p", "seed", "repeat_penalty", "max_tokens", "enable_thinking")}}
    spec = {"id": "t88", "a": px, "b": py, "names": [n for n in (nx, ny) if n], "order": [x, y], "input_sha256": hashlib.sha256(raw).hexdigest(),
            "people": {"A": {"name": nx, "tag": XSV.tag(px)}, "B": {"name": ny, "tag": XSV.tag(py)}}, "generation": gen}
    fic = fictional_specs(cfg)
    for s in fic:
        s["generation"] = gen
    p = cfg["pipeline"]
    say(f"作ります（版 {ver}・候補 {p['cells']}・確かめ {p.get('guards') or 'なし'}・出力の上限 {g['max_tokens']}・"
        f"KAORU×PA ＋ 架空の組 {len(fic)}）。数分〜数十分かかります")
    report("KAORU×PA", run_one(ep, cfg, spec, [nx, ny], folder, base))
    for s in fic:
        report(f"架空 {s['id']}", run_one(ep, cfg, s, list(s.get("names") or ["", ""]), os.path.join(folder, "fictional", s["id"]), base))
    if fictional(cfg).get("score_table"):
        say(f"次に score_t90.py --version {ver} で架空の組を採点し、")
    say(f"次に render_t88.py{' --version ' + ver if ver != 'explain-v07' else ''} で画面を作ってください")


def X_json_ok(text):
    from explain_pipeline import card as CD
    return CD.parse_or_none(text or "") is not None


def _git_commit():
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


if __name__ == "__main__":
    main()
