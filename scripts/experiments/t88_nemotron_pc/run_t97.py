"""8 回目（指示書97【実験】）：explain-v14（質問 v0.3・規則 q95-v3＝q95-v2 ＋ M5・M6・判定表の直しは渡す言葉があるときだけ）で、本試験 r4 を
PC の llama-server（Nemotron 9B）に 1 回流す。本番を通さない・本番に保存しない。本番の流れからは呼ばれない。

- 組は r4 だけ（--set r4）：local/t96/r4_test.json（120 組・採点 102。sha256 4552…。KAORU が置く。Code は受け取らない）。組の確かめは 7 回目と同じ
  （run_t96.read_set：sha256・組の数・欄 13 個・id の重なりと形・reference の数・数える組と分母）
- 流し方・記録・止まり方・--check・--resume・1 回だけは run_t96.py と同じ。違うのは規則の版（q95-v3）と出力（local/t97/r4/）だけ
  （質問の文・送る中身・起動と生成の設定は一字も変えない）
- 流す前に止める確かめ（--check も同じ。AI には何も聞かない）
  - 関門（指示書97 §2 の 2）：py score_t97.py --reread の記録 local/t97/reread.json があり、practice（言い過ぎ 1/17 まで・見つける力 15/30 から）と
    r3old（言い過ぎ 2/28 まで・見つける力 31/61 から）の両方が 届いた で、その場で当て直した結果も同じであること。無ければ、r4 のファイルも開かずに止まる
  - サーバー：返事・モデルのファイル・起動に主メモリの設定があるか（docker inspect）
  - 7 回目（local/t96/r3old/record.json）と同じ AI・同じ設定か：モデル・入れ物・起動の設定・主メモリの設定・生成の設定・送る設定・
    質問のファイル・チャットの型とサーバー（規則の版は違う：q95-v2 → q95-v3）
- 画面に出すもの：数と札の名前だけ（id も出さない）。文は出さない
出力: local/t97/r4/（記録の形は 7 回目と同じ。組の記録に、渡す言葉があるか give を足す）
1 回だけ。途中で止まったとき（停電・スリープ・Ctrl+C など）は --resume で、まだ答えていない求め・組だけを続きから流す。サーバーが落ちた・返事をしない
ときは、その呼び出しを calls.jsonl に残した後、その求め・組の答えを記録せずに止まる（状態 error）。--resume で、その求め・組から聞き直す。
同じ求め・組で 2 回続けて止まったら、--resume をくり返さずに Claude に伝える。AI が返した答えの失敗（上限・JSON など）は答えとみなす
使い方:  py run_t97.py --set r4 --check   （確かめだけ）
         py run_t97.py --set r4           （流す）
         py run_t97.py --set r4 --resume  （途中で止まったときだけ）
         --url http://127.0.0.1:8080 で口を替えられる"""
import json
import os
import shutil
import sys
import time

from t88_common import CONFIG, ROOT, die, load_config, load_env, pipeline_path, say
from t88_endpoint import NemotronQuestionsEndpoint

import run_t93 as T93
import run_t96 as T96
from run_t94 import ServerStopped, _append, _jsonl, _now, _repair, _show, gpu_sample
from run_t95 import _pair_of, container_args, decoding, mem_sample, memory_flags_ok

pipeline_path()
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402

EXPERIMENT = "t97-nemotron-9b-ja-pc-q95v3"
LOCAL = os.path.join(ROOT, "local")
NAME = "r4"
T96_RUN = ("t96", "r3old")                                 # 7 回目の記録（読むだけ。書き換えない）
JSONL = T96.JSONL
RECORD_FILES = T96.RECORD_FILES
MINUTES = 6
SERVER_DOWN = T96.SERVER_DOWN
TWICE = T96.TWICE


def load_t97(env):
    """7 回目と同じモデル・入れ物・起動の設定（主メモリの設定は [t95] のまま）・生成の設定に、explain-v14 の質問の設定を足す。"""
    cfg = load_config(env)
    t = cfg["t97"]
    q = RT.load(version=t["questions_version"], env={})
    if RT.questions(q) != QS.RULES_V97:
        die("規則 q95-v3 の版ではありません")
    if RT.question_reasoning_effort(q):
        die("考える深さを替える版は使いません（考える機能を切っている）")
    cfg["experiment"]["version"] = t["questions_version"]
    cfg["prompts"] = {"label_sha256": q["prompts"]["label_sha256"]}
    cfg["pipeline"] = {"questions": RT.questions(q), "cells": q["pipeline"]["cells"]}
    cfg["questions_config"] = {"path": RT.VERSIONS[t["questions_version"]], "sha256": q.get("_path_sha256"),
                               "record": {**RT.version_record(q, "local_http")["questions"], "max_tokens": int(t["max_tokens"])}}
    cfg["generation"] = {**cfg["generation"], "max_tokens": int(t["max_tokens"])}
    cfg["server_extra"] = [str(x) for x in cfg["t95"]["server_extra"]]
    return cfg


def out_dir(cfg=None):
    return os.path.join(LOCAL, *(cfg or {"t97": {"out": "t97"}})["t97"]["out"].split("/"), NAME)


def t96_record():
    return os.path.join(LOCAL, *T96_RUN, "record.json")


def key(cfg, props):
    """この回の版の鍵（7 回目と同じ材料。規則の版は質問の記録に入る）。置き場所と口は入れない。"""
    return "t97:" + T96.key(cfg, props, NAME).split(":", 1)[1]


def gate():
    """関門（指示書97 §2 の 2）。返り値: (通るか, 説明)。local/t97/reread.json が 届いた で、その場で当て直した結果も 届いた・同じ数・同じ記録であること。"""
    import score_t97 as S97
    path = S97.reread_path()
    if not os.path.exists(path):
        return False, f"当て直しの記録 {T96.rel(path)} がありません（先に py score_t97.py --reread）"
    try:
        saved = json.load(open(path, encoding="utf-8"))
        now = S97.reread()
    except (ValueError, KeyError, OSError) as e:
        return False, f"practice・r3old を当て直せません（{type(e).__name__}）"
    if saved.get("result") != "届いた" or now["result"] != "届いた":
        return False, f"practice・r3old の当て直しが線に届いていません（記録 {saved.get('result')}・当て直し {now['result']}）"
    if saved.get("sources") != now["sources"] or saved.get("after") != now["after"] or saved.get("rules") != now["rules"]:
        return False, "当て直しの記録が、いまの 7 回目の記録・決まりと合いません（py score_t97.py --reread をし直す）"
    return True, "practice・r3old の当て直しが線に届いた（記録と当て直しが同じ）"


def _set_of(argv):
    if "--set" not in argv or argv.index("--set") + 1 >= len(argv):
        die("--set r4 を付けてください")
    name = argv[argv.index("--set") + 1]
    if name != NAME:
        die(f"8 回目に流す組は r4 だけです（{name} は流しません）")
    return name


def main(argv=None):
    from run_t88 import gpu_info, props
    argv = sys.argv[1:] if argv is None else argv
    _set_of(argv)
    check_only, resume = "--check" in argv, "--resume" in argv
    if check_only and resume:
        die("--check と --resume は一緒に使いません")
    env = load_env()
    cfg = load_t97(env)
    base = (argv[argv.index("--url") + 1] if "--url" in argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    out = out_dir(cfg)
    S = T96.SETS[NAME]
    rec = json.load(open(os.path.join(out, "record.json"), encoding="utf-8")) if os.path.exists(os.path.join(out, "record.json")) else None
    has = any(os.path.exists(os.path.join(out, n)) for n in RECORD_FILES)

    say("0. 関門（指示書97 §2 の 2）：practice・r3old の当て直し（py score_t97.py --reread）")
    ok, note = gate()
    _show([("当て直しの線", ok, note)])
    if not ok:
        die("当て直しが線に届いた記録がありません（AI には何も聞いていません。r4 のファイルも開いていません）")
    say("1. 組のファイル（r4。中身の文・札は出しません・id も出しません）")
    pairs, rows, info = T96.read_set(NAME)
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
    say("3. 7 回目（指示書96）と同じ AI・同じ設定か（local/t96/r3old/record.json と比べる。7 回目の記録は書き換えない。規則の版だけ q95-v2 → q95-v3）")
    p96 = t96_record()
    rec96 = json.load(open(p96, encoding="utf-8")) if os.path.exists(p96) else None
    if rec96 is None:
        trows = [("7 回目の記録", False, f"{T96.rel(p96)} がありません")]
    elif not healthy:
        trows = [("7 回目の記録", False, "サーバーが返事をしないので、チャットの型とサーバーを比べられません")]
    else:
        trows = T96.compare_t95(cfg, pr, rec96, was="7 回目")
    _show(trows)
    say(f"4. 出力 {T96.rel(out)}：" + ("記録なし" if not has else f"記録あり（状態 {(rec or {}).get('state')}・組 "
                                                                  f"{len(_jsonl(os.path.join(out, 'pairs.jsonl')))}）"))
    if not all(r[1] for r in rows + srows + trows):
        die("合わない確かめがあります（AI には何も聞いていません。文は出していません）")
    if check_only:
        say(f"確かめはすべて合いました。求め {info['needs']}・組 {info['pairs']}（呼び出しは最大 {info['max_calls']} 回）。AI には何も聞いていません")
        if not has:
            say(f"次に py run_t97.py --set r4 で流してください（1 回だけ・約 {MINUTES} 分の見込み）")
        elif (rec or {}).get("state") == "done":
            say("もう r4 を流し終えています。次は py score_t97.py --set r4")
        else:
            say("途中で止まった記録があります。続きは py run_t97.py --set r4 --resume")
        return 0
    if has and not resume:
        if (rec or {}).get("state") == "done":
            die(f"{T96.rel(out)} には、もう流し終えた記録があります（1 回だけ。やり直さない）")
        die(f"{T96.rel(out)} には、もう記録があります（1 回だけ。前の記録は消さない）。途中で止まったなら py run_t97.py --set r4 --resume")
    vkey = key(cfg, pr)
    prior_needs, prior_pairs, prior_calls, repaired, orphan = {}, [], [], {}, []
    if resume:
        if rec is None:
            die("続きから流す記録がありません（はじめは py run_t97.py --set r4）")
        if rec.get("state") == "done":
            die("もう r4 を流し終えています（やり直さない）。次は py score_t97.py --set r4")
        if rec.get("version_key") != vkey or rec.get("pairs_sha256") != S["sha256"] or rec.get("set") != NAME:
            die("前の記録と版の鍵が違います（設定・サーバー・ファイルが変わった。続きから流せません。Claude に伝える）")
        repaired = {n: _repair(os.path.join(out, n)) for n in JSONL}
        prior_calls = _jsonl(os.path.join(out, "calls.jsonl"))
        prior_needs = {d["need_id"]: d for d in _jsonl(os.path.join(out, "needs.jsonl"))}
        prior_pairs = _jsonl(os.path.join(out, "pairs.jsonl"))
        ids = [p["id"] for p in prior_pairs]
        if len(ids) != len(set(ids)) or not set(ids) <= {p["id"] for p in pairs} \
                or not set(prior_needs) <= {p["need_id"] for p in pairs}:
            die("前の記録の組が、組のファイルと合いません（続きから流せません。Claude に伝える）")
        done = set(ids)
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
        rec = {"experiment": EXPERIMENT, "version": "t97", "set": NAME, "version_key": vkey,
               "t96_version_key": rec96.get("version_key"), "t96_state": rec96.get("state"), "same_as_t96": {n: ok for n, ok, _ in trows},
               "gate": note, "questions_version": cfg["experiment"]["version"], "questions": cfg["questions_config"]["record"],
               "questions_config_sha256": cfg["questions_config"]["sha256"], "questions_prompt_sha256": cfg["prompts"]["label_sha256"],
               "rules": cfg["pipeline"]["questions"], "config_sha256": T93._sha(CONFIG),
               "versions": {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
                            "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": cfg["server"],
                            "server_extra": cfg["server_extra"], "container_args_has_extra": flags_ok, "server_props": pr,
                            "generation": cfg["generation"], "gpu": gpu_info(), "code_commit": T93._git_commit()},
               "decoding": decoding(cfg), "pairs_file": T96.rel(T96.set_path(NAME)), "pairs_sha256": S["sha256"], "pairs": len(pairs),
               "needs": info["needs"], "excluded": len(info["excluded"]), "origin": origin, "t_start": 0.0,
               "state": "running", "resumes": 0, "segments": []}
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
    every = int(cfg["t97"].get("mem_every") or 10)
    if resume:
        down = len({c["call"] for c in prior_calls if c.get("error") and c["call"] in orphan})
        say(f"続きから流します（{rec['resumes']} 回目の続き・答えのある求め {len(prior_needs)}・組 {len(done)}/{len(pairs)}・"
            f"残りの組 {len(left)}・答えの記録が無かった呼び出し {len(set(orphan))}（そのうちサーバーが返事をしなかった {down}））")
    else:
        say(f"流します（r4 {len(pairs)} 組・求め {info['needs']}・質問 {cfg['experiment']['version']}（規則 {cfg['pipeline']['questions']}）・"
            f"1 回の上限 {mt} token・最大 {info['max_calls']} 回・約 {MINUTES} 分の見込み）。途中で止まったら py run_t97.py --set r4 --resume")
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
                     needs=prior_needs, rules=cfg["pipeline"]["questions"])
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
            say("続きは py run_t97.py --set r4 --resume（答えのある求め・組は聞き直しません）")
    if down is not None:
        prev = rec["segments"][-2] if len(rec["segments"]) >= 2 else {}
        say(SERVER_DOWN)
        if seg["kind"] == "resume" and _pair_of((prev.get("server_error") or {}).get("call") or "") == _pair_of(down.call):
            rec["server_error_twice"] = down.call
            T93._dump(os.path.join(out, "record.json"), rec)
            say("同じ求め・組が、続きから流しても 2 回続けて返事をしませんでした。--resume をくり返さずに、この画面を Claude に伝えてください")
        else:
            say(TWICE)
        sys.exit(1)
    c = rec["counts"]
    say(f"  組 {len(all_pairs)}/{len(pairs)}・形の失敗 {c['form_fail']}/{c['sent']}・続きから流した {rec['resumes']} 回")
    say("次に py score_t97.py --set r4 で採点してください（出るのは数と札の名前だけ）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
