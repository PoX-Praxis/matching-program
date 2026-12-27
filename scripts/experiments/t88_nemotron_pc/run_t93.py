"""4 回目（指示書93【実験】）：r3 の練習用 50 組（架空の文）を、explain-v11 の質問（質問 v0.2）で PC の llama-server（Nemotron 9B）に流す。
本番を通さない・本番に保存しない。本番の流れからは呼ばれない。

- 流し方は scripts/explain_pipeline/r3.py をそのまま使う（一文のまま・求めの質問は need_id ごとに 1 回・組は 1 回に 1 組・
  種類を機械で決める求めは N3 だけ・先に外す・語句の確かめ・判定表・条件の印は explain-v11 と同じ）
- 質問のファイル・規則の版・答えの形は explain-v11 の設定から（config/explain_v11.toml）。答えの形は質問ごとの JSON スキーマで縛る
- モデル・入れ物・起動の設定・生成の設定は 1〜3 回目と同じ（config.toml。考える機能を切る・温度 0・top-k 1・seed 0・同時 1・
  cache_prompt false）。1 回の出力の上限は [t93] max_tokens（1,000）。上限で止まれば形の失敗
- 入力 local/t88/input.json と鍵は使わない（KAORU×PA は流さない）
出力: local/t93/run/（記録があれば流さない。1 回だけ。途中で止まっても、そこまでの記録を残す）
  calls.jsonl（呼び出しごと：送った文・その sha256・答え・止まり方・token・時刻）・needs.jsonl（求めごと）・pairs.jsonl（組ごと：答え・
  写した語句・2 つのラベル・条件の印・理由・token・時間）・results.json（終わったときの全体）・record.json（版・モデルの sha256・
  エンジン・起動の設定・生成の設定・質問のプロンプトの sha256・時刻・状態）・config.toml と questions_config.toml（使った設定の写し）
画面に出すのは数と状態だけ。1 回で判断する：質問・判定表・線を、このモデルに合わせて直して流し直さない
使い方:  py run_t93.py                          （サーバーは start_server.py で起動し、check_server.py --t93 で確かめておく）
         py run_t93.py --url http://127.0.0.1:8080"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

from t88_common import CONFIG, ROOT, die, load_config, load_env, pipeline_path, say
from t88_endpoint import NemotronQuestionsEndpoint

pipeline_path()
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402

EXPERIMENT = "t93-nemotron-9b-ja-pc-r3"
LOCAL = os.path.join(ROOT, "local")
RECORD_FILES = ("record.json", "calls.jsonl", "needs.jsonl", "pairs.jsonl", "results.json")


def load_t93(env):
    """1〜3 回目と同じモデル・入れ物・起動の設定・生成の設定（config.toml）に、explain-v11 の質問の設定を足す。"""
    cfg = load_config(env)
    t = cfg["t93"]
    q = RT.load(version=t["questions_version"], env={})
    if RT.questions(q) != QS.RULES_VERSION:
        die("質問の方式の版ではありません")
    if RT.question_reasoning_effort(q):
        die("考える深さを替える版は使いません（考える機能を切っている）")
    cfg["experiment"]["version"] = t["questions_version"]
    cfg["prompts"] = {"label_sha256": q["prompts"]["label_sha256"]}
    cfg["pipeline"] = {"questions": RT.questions(q), "cells": q["pipeline"]["cells"]}
    cfg["questions_config"] = {"path": RT.VERSIONS[t["questions_version"]], "sha256": q.get("_path_sha256"),
                               "record": {**RT.version_record(q, "local_http")["questions"], "max_tokens": int(t["max_tokens"])}}
    cfg["generation"] = {**cfg["generation"], "max_tokens": int(t["max_tokens"])}
    return cfg


def out_dir(cfg):
    return os.path.join(LOCAL, *cfg["t93"]["out"].split("/"))


def key(cfg, props):
    """この回の版の鍵（モデル・エンジン・起動・生成・質問・組）。置き場所と口は入れない。"""
    m, e = cfg["model"], cfg["engine"]
    mat = {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
           "engine": {k: e[k] for k in ("name", "commit", "build", "image")},
           "server": {k: v for k, v in cfg["server"].items() if k != "n_gpu_layers"}, "generation": cfg["generation"],
           "questions": cfg["questions_config"]["record"], "pairs_sha256": R3.SHA256, "chat_template_sha256": props.get("chat_template_sha256")}
    return "t93:" + hashlib.sha256(json.dumps(mat, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _append(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _dump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _git_commit():
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, cwd=ROOT)
        return r.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def main(argv=None):
    from run_t88 import gpu_info, props
    argv = sys.argv[1:] if argv is None else argv
    env = load_env()
    cfg = load_t93(env)
    base = (argv[argv.index("--url") + 1] if "--url" in argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    out = out_dir(cfg)
    if any(os.path.exists(os.path.join(out, n)) for n in RECORD_FILES):
        die(f"{os.path.relpath(out, ROOT)} には、もう記録があります（1 回だけ。前の記録は消さない）")
    ep = NemotronQuestionsEndpoint(base, cfg)
    if not ep.healthy():
        die("サーバーが返事をしません（start_server.py で起動し、check_server.py --t93 で確かめてから）")
    pr = props(base)
    if pr.get("model_path") != cfg["model"]["file"]:
        die(f"サーバーが読んだモデルのファイルが {cfg['model']['file']} ではありません（start_server.py で起動し直す）")
    pairs = R3.load()                                              # 練習用 50 組（sha256 を確かめる。試験用は読まない）
    mt = int(cfg["generation"]["max_tokens"])
    os.makedirs(out, exist_ok=True)
    shutil.copyfile(CONFIG, os.path.join(out, "config.toml"))
    shutil.copyfile(cfg["questions_config"]["path"], os.path.join(out, "questions_config.toml"))
    origin = time.time()
    m, e = cfg["model"], cfg["engine"]
    rec = {"experiment": EXPERIMENT, "version": "t93", "version_key": key(cfg, pr), "questions_version": cfg["experiment"]["version"],
           "questions": cfg["questions_config"]["record"], "questions_config_sha256": cfg["questions_config"]["sha256"],
           "questions_prompt_sha256": cfg["prompts"]["label_sha256"], "config_sha256": _sha(CONFIG),
           "versions": {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
                        "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": cfg["server"], "server_props": pr,
                        "generation": cfg["generation"], "gpu": gpu_info(), "code_commit": _git_commit()},
           "decoding": {k: cfg["generation"][k] for k in ("temperature", "top_k", "top_p", "min_p", "seed", "repeat_penalty", "enable_thinking")}
           | {"max_tokens_questions": mt, "cache_prompt": False},
           "pairs_file": os.path.relpath(R3.FILE, ROOT).replace(os.sep, "/"), "pairs_sha256": R3.SHA256, "pairs": len(pairs),
           "origin": origin, "t_start": 0.0, "state": "running"}
    _dump(os.path.join(out, "record.json"), rec)
    say(f"流します（r3 の練習用 {len(pairs)} 組・質問 {cfg['experiment']['version']}・1 回の上限 {mt} token・最大 約 59 回）。数十分かかることがあります")
    n = {"calls": 0}

    def on_call(c):
        n["calls"] += 1
        _append(os.path.join(out, "calls.jsonl"), {**c, "t_send": None if c["t_send"] is None else round(c["t_send"], 3),
                                                   "t_end": None if c["t_end"] is None else round(c["t_end"], 3)})
        u = c.get("usage") or {}
        sec = None if c["t_send"] is None or c["t_end"] is None else round(c["t_end"] - c["t_send"], 1)
        say(f"  {n['calls']} {c['schema']}: {sec} 秒・入力 {u.get('prompt_tokens')}・出力 {u.get('completion_tokens')} token・"
            f"止まり方 {c['finish_reason']}・誤り {c.get('error') or 'なし'}")

    res = None
    try:
        res = R3.run(pairs, ep, mt, origin=origin, clock=time.time, on_call=on_call,
                     on_pair=lambda p: _append(os.path.join(out, "pairs.jsonl"), p),
                     on_need=lambda d: _append(os.path.join(out, "needs.jsonl"), d), sha=cfg["prompts"]["label_sha256"])
        res = {k: v for k, v in res.items() if k != "calls"}
        _dump(os.path.join(out, "results.json"), res)
        rec["state"], rec["counts"] = "done", res["counts"]
    except BaseException as ex:  # noqa: BLE001 — 止まっても（Ctrl+C を含む）、そこまでの記録は残す
        rec["state"], rec["error"] = ("stopped" if isinstance(ex, KeyboardInterrupt) else "error"), type(ex).__name__
        raise
    finally:
        rec["t_end"], rec["calls"] = round(time.time() - origin, 3), n["calls"]
        _dump(os.path.join(out, "record.json"), rec)
        say(f"終わりました（状態 {rec['state']}・呼び出し {n['calls']}・{round(rec['t_end'], 1)} 秒）")
    labels = {}
    for p in res["pairs"]:
        labels[p["label_model"]] = labels.get(p["label_model"], 0) + 1
    c = res["counts"]
    say(f"  AI の答えのままの札 {json.dumps(labels, ensure_ascii=False)}・形の失敗 {c['form_fail']}/{c['sent']}")
    say("次に py score_t93.py で採点してください（出るのは数・id・札の名前だけ）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
