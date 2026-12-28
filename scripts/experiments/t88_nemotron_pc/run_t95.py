"""6 回目（指示書95【実験】）：r3 の練習用 50 組（架空の文）を、explain-v12（質問 v0.3・規則 q95-v1）で PC の llama-server（Nemotron 9B）に
1 回だけ流す。本番を通さない・本番に保存しない。本番の流れからは呼ばれない。試験用（local/t94/）は読まない・使わない。

- 流し方は scripts/explain_pipeline/r3.py の run と同じ（求めの質問は need_id ごとに 1 回・組は 1 回に 1 組・AI に送るのは need と offer だけ）。
  規則 q95-v1：組の質問の後、機械の決まり M1〜M4・判定表の直しを当て、札が 同じ の組にだけ聞き直しの質問 R を別の 1 回で聞く
  （M1 の「相手の部品が関心の欄か」はファイルの offer_field から読む。AI には送らない）
- モデル・入れ物・生成の設定・1 回の上限（1,000）は 4 回目と同じ（config.toml）。起動の設定だけ、主メモリの設定を 2 つ足す
  （[t95] server_extra：--cache-ram 0・--ctx-checkpoints 0。start_server.py --t95 で起動する。4・5 回目の起動は変えない）
- 流す前に止める確かめ（--check も同じ。AI には何も聞かない）：練習用のファイルの sha256・50 組・数える 47 組（17・30）／
  サーバーの返事・モデルのファイル・起動に主メモリの設定が入っているか（docker inspect）
- 記録（指示書94 と同じ）：呼び出しごとに、サーバーの timings と GPU（nvidia-smi）。足すもの：入れ物の主メモリ・ディスクの読み書き
  （docker stats --no-stream。[t95] mem_every 回ごと。取れなければ空）
出力: local/t95/run/（記録の形は 5 回目と同じ。calls.jsonl に mem を足す。pairs.jsonl に R の前の札・決まりを入れない札・変えた答え・R を足す）
1 回だけ。途中で止まったとき（停電・スリープ・Ctrl+C など）は --resume で、まだ答えていない求め・組だけを続きから流す
（答えがある求め・組は聞き直さない。形の失敗も答えとみなす）。サーバーが落ちた・返事をしない（呼び出しの記録に error）ときは、
その呼び出しを calls.jsonl に残した後、その求め・組の答えを記録せずに止まる（状態 error）。--resume で、その求め・組から聞き直す
（組の R で止まったときは、その組の質問から聞き直す。組の答えは R の後に記録するため）。同じ呼び出しで 2 回続けて止まったら、
--resume をくり返さずに Claude に伝える。AI が返した答えの失敗（上限で止まった・JSON が読めない・欄の欠け・値が違う）は答えとみなす
使い方:  py run_t95.py --check     （確かめだけ）
         py run_t95.py             （流す）
         py run_t95.py --resume    （途中で止まったときだけ）
         --url http://127.0.0.1:8080 で口を替えられる"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

from t88_common import CONFIG, ROOT, die, load_config, load_env, pipeline_path, say
from t88_endpoint import NemotronQuestionsEndpoint

import run_t93 as T93
from run_t94 import ServerStopped, _append, _jsonl, _now, _repair, _show, gpu_sample

pipeline_path()
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import t91_r3_score as SC  # noqa: E402

EXPERIMENT = "t95-nemotron-9b-ja-pc-r3-q95"
LOCAL = os.path.join(ROOT, "local")
NAME = "pox-t88"                                           # start_server.py の入れ物の名前
PAIRS = 50
ASIDE = SC.PRACTICE_ASIDE                                  # 参考の 3 組（T006・T012・T045）。数えるのは 47 組
SCORED, OF = 47, {"overclaim": 17, "find": 30}             # 指示書95 §7
RECORD_FILES = T93.RECORD_FILES
JSONL = ("calls.jsonl", "needs.jsonl", "pairs.jsonl")
SERVER_DOWN = ("サーバーが返事をしませんでした。start_server.py --t95 で起動し直し、--resume で続けてください"
               "（この呼び出しの答えは記録していません。続きから、この求め・組から聞き直します）")
TWICE = "続きから流しても、同じ求め・組で 2 回続けて止まったら、--resume をくり返さずに、この画面を Claude に伝えてください"
_MEM = {}
_SIZE = re.compile(r"^\s*([0-9.]+)\s*([A-Za-z]*)\s*$")
_UNIT = {"b": 1 / 2 ** 20, "kib": 1 / 1024, "mib": 1.0, "gib": 1024.0, "tib": 1024.0 ** 2,
         "kb": 1e3 / 2 ** 20, "mb": 1e6 / 2 ** 20, "gb": 1e9 / 2 ** 20, "tb": 1e12 / 2 ** 20}


def load_t95(env):
    """4 回目と同じモデル・入れ物・起動の設定・生成の設定（config.toml）に、explain-v12 の質問の設定と主メモリの設定を足す。"""
    cfg = load_config(env)
    t = cfg["t95"]
    q = RT.load(version=t["questions_version"], env={})
    if RT.questions(q) != QS.RULES_V95:
        die("規則 q95-v1 の版ではありません")
    if RT.question_reasoning_effort(q):
        die("考える深さを替える版は使いません（考える機能を切っている）")
    cfg["experiment"]["version"] = t["questions_version"]
    cfg["prompts"] = {"label_sha256": q["prompts"]["label_sha256"]}
    cfg["pipeline"] = {"questions": RT.questions(q), "cells": q["pipeline"]["cells"]}
    cfg["questions_config"] = {"path": RT.VERSIONS[t["questions_version"]], "sha256": q.get("_path_sha256"),
                               "record": {**RT.version_record(q, "local_http")["questions"], "max_tokens": int(t["max_tokens"])}}
    cfg["generation"] = {**cfg["generation"], "max_tokens": int(t["max_tokens"])}
    cfg["server_extra"] = [str(x) for x in t["server_extra"]]
    return cfg


def rel(path):
    r = os.path.relpath(path, LOCAL)
    if not r.startswith(".."):
        return ("local/" + r).replace(os.sep, "/")
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def out_dir(cfg):
    return os.path.join(LOCAL, *cfg["t95"]["out"].split("/"))


def key(cfg, props):
    """この回の版の鍵（モデル・エンジン・起動の設定と主メモリの設定・生成・質問・組・チャットの型）。置き場所と口は入れない。"""
    m, e = cfg["model"], cfg["engine"]
    mat = {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
           "engine": {k: e[k] for k in ("name", "commit", "build", "image")},
           "server": {k: v for k, v in cfg["server"].items() if k != "n_gpu_layers"}, "server_extra": cfg["server_extra"],
           "generation": cfg["generation"], "questions": cfg["questions_config"]["record"], "pairs_sha256": R3.SHA256,
           "chat_template_sha256": props.get("chat_template_sha256")}
    return "t95:" + hashlib.sha256(json.dumps(mat, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def decoding(cfg):
    g = cfg["generation"]
    return {k: g[k] for k in ("temperature", "top_k", "top_p", "min_p", "seed", "repeat_penalty", "enable_thinking")} \
        | {"max_tokens_questions": int(g["max_tokens"]), "cache_prompt": False}


def container_args(run=subprocess.run):
    """動いている入れ物（pox-t88）の llama-server の引数（docker inspect）。読めなければ None。"""
    try:
        r = run(["docker", "inspect", "--format", "{{json .Args}}", NAME], capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001
        return None
    if r.returncode != 0:
        return None
    try:
        a = json.loads((r.stdout or "").strip())
    except ValueError:
        return None
    return [str(x) for x in a] if isinstance(a, list) else None


def memory_flags_ok(args, extra):
    """起動の引数に、主メモリの設定（名前と値の並び）がすべて入っているか。返り値: (入っているか, 説明)。"""
    if args is None:
        return False, "入れ物の引数が読めません（docker inspect pox-t88）"
    want = [(extra[i], extra[i + 1]) for i in range(0, len(extra), 2)]
    have = {(args[i], args[i + 1]) for i in range(len(args) - 1)}
    miss = [f"{k} {v}" for k, v in want if (k, v) not in have]
    return not miss, ("・".join(f"{k} {v}" for k, v in want) if not miss else "足りない：" + "・".join(miss))


def _mib(s):
    m = _SIZE.match(str(s or ""))
    if not m or m.group(2).lower() not in _UNIT:
        return None
    return round(float(m.group(1)) * _UNIT[m.group(2).lower()], 1)


def mem_sample(run=subprocess.run, cache=None):
    """入れ物の主メモリ・ディスクの読み書き（docker stats --no-stream）。取れなければ {}。"""
    cache = _MEM if cache is None else cache
    if cache.get("missing"):
        return {}
    try:
        r = run(["docker", "stats", "--no-stream", "--format", "{{json .}}", NAME], capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        cache["missing"] = True
        return {}
    except Exception:  # noqa: BLE001
        return {}
    lines = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not lines:
        return {}
    try:
        d = json.loads(lines[0])
    except ValueError:
        return {}
    used, _, total = str(d.get("MemUsage") or "").partition("/")
    read, _, write = str(d.get("BlockIO") or "").partition("/")
    return {"mem_usage": d.get("MemUsage"), "mem_perc": d.get("MemPerc"), "block_io": d.get("BlockIO"), "cpu_perc": d.get("CPUPerc"),
            "mem_used_mib": _mib(used), "mem_limit_mib": _mib(total), "disk_read_mib": _mib(read), "disk_write_mib": _mib(write)}


def check_file():
    """練習用のファイル（AI には送らない欄も、数えるだけ）。返り値: (組, [(名前, 合うか, 説明)])。"""
    try:
        pairs = R3.load()
    except ValueError as e:
        return None, [("練習用のファイル", False, str(e))]
    scored = [p for p in pairs if p["id"] not in ASIDE]
    neg = sum(1 for p in scored if p["label"] in SC.NOT_RELATED)
    pos = sum(1 for p in scored if p["label"] in SC.RELATED)
    rows = [("練習用のファイル", True, f"sha256 {R3.SHA256[:12]}…（同じ）"),
            ("組の数", len(pairs) == PAIRS, f"{len(pairs)} 組（決めた数 {PAIRS}）"),
            ("数える組", (len(scored), neg, pos) == (SCORED, OF["overclaim"], OF["find"]),
             f"{len(scored)} 組・言い過ぎの分母 {neg}・見つける力の分母 {pos}（参考の {'・'.join(ASIDE)} を除く）")]
    return (pairs if all(r[1] for r in rows) else None), rows


def _pair_of(call):
    """呼び出しの番号 → (求め か 組, その番号)。組の R は「{id}.pair.r」。"""
    for suf, kind in ((".pair.r", "pair"), (".pair", "pair"), (".need", "need")):
        if call.endswith(suf):
            return kind, call[:-len(suf)]
    return None, call


def main(argv=None):
    from run_t88 import gpu_info, props
    argv = sys.argv[1:] if argv is None else argv
    check_only, resume = "--check" in argv, "--resume" in argv
    if check_only and resume:
        die("--check と --resume は一緒に使いません")
    env = load_env()
    cfg = load_t95(env)
    base = (argv[argv.index("--url") + 1] if "--url" in argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    out = out_dir(cfg)
    rec = json.load(open(os.path.join(out, "record.json"), encoding="utf-8")) if os.path.exists(os.path.join(out, "record.json")) else None
    has = any(os.path.exists(os.path.join(out, n)) for n in RECORD_FILES)

    say("1. 練習用のファイル（架空の文。試験用は読みません）")
    pairs, rows = check_file()
    _show(rows)
    say("2. サーバー（AI には何も聞きません）")
    ep = NemotronQuestionsEndpoint(base, cfg)
    healthy = ep.healthy()
    pr = props(base) if healthy else {}
    args = container_args()
    flags_ok, flags_note = memory_flags_ok(args, cfg["server_extra"])
    srows = [("返事", healthy, "ある" if healthy else "ありません（start_server.py --t95 で起動し、check_server.py --t95 で確かめてから）")]
    if healthy:
        srows.append(("モデルのファイル", pr.get("model_path") == cfg["model"]["file"], pr.get("model_path") or "分からない"))
    srows.append(("主メモリの設定", flags_ok, flags_note + ("" if flags_ok else "（start_server.py --t95 で起動し直す）")))
    _show(srows)
    say(f"3. 出力 {rel(out)}：" + ("記録なし" if not has else f"記録あり（状態 {(rec or {}).get('state')}・組 "
                                                              f"{len(_jsonl(os.path.join(out, 'pairs.jsonl')))}）"))
    if not all(r[1] for r in rows + srows):
        die("合わない確かめがあります（AI には何も聞いていません）")
    needs_n = len({p["need_id"] for p in pairs})
    if check_only:
        say(f"確かめはすべて合いました。求め {needs_n}・組 {len(pairs)}（呼び出しは 求め {needs_n}＋組 {len(pairs)}＋R は 同じ の組だけ）。"
            f"AI には何も聞いていません")
        if has and (rec or {}).get("state") != "done":
            say("途中で止まった記録があります。続きは py run_t95.py --resume")
        return 0
    if has and not resume:
        if (rec or {}).get("state") == "done":
            die(f"{rel(out)} には、もう流し終えた記録があります（1 回だけ。やり直さない）")
        die(f"{rel(out)} には、もう記録があります（1 回だけ。前の記録は消さない）。途中で止まったなら py run_t95.py --resume")
    vkey = key(cfg, pr)
    prior_needs, prior_pairs, prior_calls, repaired, orphan = {}, [], [], {}, []
    if resume:
        if rec is None:
            die("続きから流す記録がありません（はじめは py run_t95.py）")
        if rec.get("state") == "done":
            die(f"もう {PAIRS} 組を流し終えています（やり直さない）。次は py score_t95.py")
        if rec.get("version_key") != vkey or rec.get("pairs_sha256") != R3.SHA256:
            die("前の記録と版の鍵が違います（設定・サーバーが変わった。続きから流せません。Claude に伝える）")
        repaired = {n: _repair(os.path.join(out, n)) for n in JSONL}
        prior_calls = _jsonl(os.path.join(out, "calls.jsonl"))
        prior_needs = {d["need_id"]: d for d in _jsonl(os.path.join(out, "needs.jsonl"))}
        prior_pairs = _jsonl(os.path.join(out, "pairs.jsonl"))
        ids = [p["id"] for p in prior_pairs]
        if len(ids) != len(set(ids)) or not set(ids) <= {p["id"] for p in pairs} \
                or not set(prior_needs) <= {p["need_id"] for p in pairs}:
            die("前の記録の組が練習用の組と合いません（続きから流せません。Claude に伝える）")
        done = set(ids)
        orphan = []
        for c in prior_calls:
            kind, i = _pair_of(c["call"])
            if (kind == "need" and i not in prior_needs) or (kind == "pair" and i not in done):
                orphan.append(c["call"])
        origin = rec["origin"]
    else:
        os.makedirs(out, exist_ok=True)
        shutil.copyfile(CONFIG, os.path.join(out, "config.toml"))
        shutil.copyfile(cfg["questions_config"]["path"], os.path.join(out, "questions_config.toml"))
        origin = time.time()
        m, e = cfg["model"], cfg["engine"]
        rec = {"experiment": EXPERIMENT, "version": "t95", "version_key": vkey, "questions_version": cfg["experiment"]["version"],
               "questions": cfg["questions_config"]["record"], "questions_config_sha256": cfg["questions_config"]["sha256"],
               "questions_prompt_sha256": cfg["prompts"]["label_sha256"], "rules": cfg["pipeline"]["questions"],
               "config_sha256": T93._sha(CONFIG),
               "versions": {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
                            "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": cfg["server"],
                            "server_extra": cfg["server_extra"], "container_args_has_extra": flags_ok, "server_props": pr,
                            "generation": cfg["generation"], "gpu": gpu_info(), "code_commit": T93._git_commit()},
               "decoding": decoding(cfg), "pairs_file": os.path.relpath(R3.FILE, ROOT).replace(os.sep, "/"), "pairs_sha256": R3.SHA256,
               "pairs": len(pairs), "needs": needs_n, "aside": list(ASIDE), "origin": origin, "t_start": 0.0, "state": "running",
               "resumes": 0, "segments": []}
    done = {p["id"] for p in prior_pairs}
    left = [p for p in pairs if p["id"] not in done]
    seg = {"n": len(rec["segments"]) + 1, "kind": "resume" if resume else "start", "at": _now(), "t_start": round(time.time() - origin, 3),
           "code_commit": T93._git_commit(), "gpu_start": gpu_sample(), "mem_start": mem_sample(), "needs_before": len(prior_needs),
           "pairs_before": len(done), "calls_before": len(prior_calls)}
    if resume:
        seg.update(repaired={k: v for k, v in repaired.items() if v}, orphan_calls=orphan)
    rec["segments"].append(seg)
    rec["resumes"] = sum(1 for s in rec["segments"] if s["kind"] == "resume")
    rec["state"] = "running"
    rec.pop("error", None)
    T93._dump(os.path.join(out, "record.json"), rec)
    mt = int(cfg["generation"]["max_tokens"])
    every = int(cfg["t95"].get("mem_every") or 10)
    if resume:
        down = len({c["call"] for c in prior_calls if c.get("error") and c["call"] in orphan})
        say(f"続きから流します（{rec['resumes']} 回目の続き・答えのある求め {len(prior_needs)}・組 {len(done)}/{len(pairs)}・"
            f"残りの組 {len(left)}・答えの記録が無かった呼び出し {len(set(orphan))}（そのうちサーバーが返事をしなかった {down}））")
    else:
        say(f"流します（練習用 {len(pairs)} 組・求め {needs_n}・質問 {cfg['experiment']['version']}（規則 {cfg['pipeline']['questions']}）・"
            f"1 回の上限 {mt} token）。途中で止まったら py run_t95.py --resume")
    n = {"calls": len(prior_calls)}

    def on_call(c):
        n["calls"] += 1
        tm, g = ep.last_timings, gpu_sample()
        mem = mem_sample() if (n["calls"] - 1) % every == 0 else None
        _append(os.path.join(out, "calls.jsonl"), {**c, "t_send": None if c["t_send"] is None else round(c["t_send"], 3),
                                                   "t_end": None if c["t_end"] is None else round(c["t_end"], 3),
                                                   "timings": tm, "gpu": g, "mem": mem, "segment": seg["n"]})
        u, tm = c.get("usage") or {}, tm or {}
        sec = None if c["t_send"] is None or c["t_end"] is None else round(c["t_end"] - c["t_send"], 1)
        rd = None if tm.get("prompt_ms") is None else round(tm["prompt_ms"] / 1000, 1)
        gn = None if tm.get("predicted_ms") is None else round(tm["predicted_ms"] / 1000, 1)
        say(f"  {n['calls']} {c['schema']}: {sec} 秒（読む {rd}・出す {gn}）・入力 {u.get('prompt_tokens')}・出力 {u.get('completion_tokens')} token・"
            f"止まり方 {c['finish_reason']}・誤り {c.get('error') or 'なし'}・GPU {g.get('temp_c')}℃ {g.get('sm_mhz')} MHz {g.get('mem_used_mib')} MiB"
            + (f"・入れ物の主メモリ {mem.get('mem_usage') or '取れない'}" if mem is not None else ""))
        if c.get("error"):                                       # 推論先の失敗は答えにしない（記録を書いた後、答えの記録の前に止める）
            raise ServerStopped(c["call"], c["error"])

    down = None
    all_pairs = None
    try:
        res = R3.run(left, ep, mt, origin=origin, clock=time.time, on_call=on_call,
                     on_pair=lambda p: _append(os.path.join(out, "pairs.jsonl"), p),
                     on_need=lambda d: _append(os.path.join(out, "needs.jsonl"), d), sha=cfg["prompts"]["label_sha256"],
                     needs=prior_needs)
        order = {p["id"]: i for i, p in enumerate(pairs)}
        all_pairs = sorted(prior_pairs + res["pairs"], key=lambda p: order[p["id"]])
        counts = QS.direction_counts(res["needs"], {p["id"]: p for p in all_pairs})
        T93._dump(os.path.join(out, "results.json"), {"needs": res["needs"], "pairs": all_pairs, "counts": counts})
        rec["state"], rec["counts"] = "done", counts
    except ServerStopped as ex:
        rec["state"], rec["error"] = "error", "server"
        seg["error"], seg["server_error"] = "server", {"call": ex.call, "error": ex.error}
        down = ex
    except BaseException as ex:  # noqa: BLE001 — 止まっても（Ctrl+C を含む）、そこまでの記録は残す
        rec["state"], rec["error"] = ("stopped" if isinstance(ex, KeyboardInterrupt) else "error"), type(ex).__name__
        seg["error"] = rec["error"]
        raise
    finally:
        seg["t_end"], seg["state"], seg["calls"] = round(time.time() - origin, 3), rec["state"], n["calls"] - seg["calls_before"]
        seg["mem_end"] = mem_sample()
        rec["t_end"], rec["calls"] = seg["t_end"], n["calls"]
        rec["active_seconds"] = round(sum(s["t_end"] - s["t_start"] for s in rec["segments"] if s.get("t_end") is not None), 3)
        T93._dump(os.path.join(out, "record.json"), rec)
        say(f"終わりました（状態 {rec['state']}・呼び出し {n['calls']}・この区切り {round(seg['t_end'] - seg['t_start'], 1)} 秒）")
        if rec["state"] != "done" and down is None:
            say("続きは py run_t95.py --resume（答えのある求め・組は聞き直しません）")
    if down is not None:
        prev = rec["segments"][-2] if len(rec["segments"]) >= 2 else {}
        say(SERVER_DOWN)
        if seg["kind"] == "resume" and _pair_of((prev.get("server_error") or {}).get("call") or "") == _pair_of(down.call):
            rec["server_error_twice"] = down.call
            T93._dump(os.path.join(out, "record.json"), rec)
            say(f"同じ求め・組（{down.call}）が、続きから流しても 2 回続けて返事をしませんでした。"
                "--resume をくり返さずに、この画面を Claude に伝えてください")
        else:
            say(TWICE)
        sys.exit(1)
    c = rec["counts"]
    asked_r = sum(1 for p in all_pairs if p.get("r"))
    say(f"  組 {len(all_pairs)}/{len(pairs)}・R を聞いた組 {asked_r}・形の失敗 {c['form_fail']}/{c['sent']}・続きから流した {rec['resumes']} 回")
    say("次に py score_t95.py で採点してください（出るのは数・id・札の名前だけ）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
