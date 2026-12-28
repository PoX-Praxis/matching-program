"""r3 の練習用 50 組を、ジョブの中（127.0.0.1 の vLLM）か偽のサーバーで流し、記録を書く（指示書91 追補2 §3 の 1・2・§4）。

  python3 scripts/explain_pipeline/r3_main.py --out OUTDIR --base-url http://127.0.0.1:8000 [--version explain-v11] [--origin エポック秒] [--vllm-log ログ]

版（--version）：explain-v10（下見の 1 回目・既定）・explain-v11・explain-v11-low（指示書92 の下見の 2 回目）。質問のファイルと、
質問の段だけの考える深さは版の設定から（explain-v11-low だけ low）。

書くもの（OUTDIR。r3 は架空の文なので、文も残す）：
- calls.jsonl：呼び出しごと（送った文・その sha256・答えの文・考えた文・止まった理由・token・時刻）。1 回ごとに足す
- needs.jsonl：求めごと（答え・写した語句・考えた文・種類・token・時間）。1 回ごとに足す
- pairs.jsonl：組ごと（答え・写した語句・考えた文・2 つのラベル・条件の印・理由・token・時間）。1 組ごとに足す
- results.json：終わったときの全体（求め・組・数）
- record.json：版の名前と鍵・版の記録・設定ファイルの sha256・入れ物（digest つき）・vLLM の起動の引数・送る生成の設定・時刻・状態
- config.toml：使った設定ファイルの写し
- vllm_log.json：vLLM のログから取り出した数（起動の内訳・速さ）。ログそのものはジョブの bash が vllm.log に写す
標準出力（ジョブのログ）には数だけを出す。"""
import argparse
import json
import os
import shutil
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from explain_pipeline import card as CD  # noqa: E402,F401  （src を探す道を足す）
from explain_pipeline import endpoint as EP  # noqa: E402
from explain_pipeline import hfjobs as HJ  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import vllm_log as VL  # noqa: E402

import explanation as X  # noqa: E402

VERSION = "explain-v10"
VERSIONS = ("explain-v10", "explain-v11", "explain-v11-low")      # r3 で流せる版（質問の方式の版だけ）


def log(*a):
    print("[kp]", *a, flush=True)


def _append(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _dump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--origin", type=float, default=None, help="ジョブの始まり（エポック秒）。記録の時刻はここからの秒")
    ap.add_argument("--pairs", default=None, help="組の一覧（無ければ練習用 50 組。sha256 を確かめる）")
    ap.add_argument("--vllm-log", default="")
    ap.add_argument("--timeout", type=int, default=1800, help="1 回の呼び出しの上限（秒）")
    ap.add_argument("--version", default=VERSION, choices=VERSIONS)
    a = ap.parse_args(argv)
    origin = a.origin if a.origin is not None else time.time()
    os.makedirs(a.out, exist_ok=True)
    for name in ("calls.jsonl", "needs.jsonl", "pairs.jsonl"):
        if os.path.exists(os.path.join(a.out, name)):
            raise SystemExit("止めました: もう書いた記録がある（作り直さない）")
    cfg = RT.load(env={}, version=a.version)
    if not RT.questions(cfg):
        raise SystemExit("質問の方式の版ではない")
    mt = RT.question_max_tokens(cfg) or int(cfg["generation"]["max_tokens"])
    effort = RT.question_reasoning_effort(cfg)
    sha = cfg["prompts"]["label_sha256"]
    pairs = R3.load(a.pairs)
    shutil.copyfile(RT.VERSIONS[a.version], os.path.join(a.out, "config.toml"))
    rec = {"version": RT.version_id(cfg), "version_key": RT.version_key(cfg, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION),
           "versions": RT.version_record(cfg, "hf_jobs"), "config_sha256": cfg.get("_path_sha256"), "image": cfg["engine"]["image"],
           "serve_args": HJ.vllm_serve_args(cfg), "batch_invariant": bool(cfg["engine"]["batch_invariant"]),
           "decoding": {**EP.from_runtime(cfg, a.base_url, None).decoding, "max_tokens_questions": mt,
                        **({"reasoning_effort_questions": effort} if effort else {})},
           "questions_prompt_sha256": sha,
           "pairs_file": a.pairs or os.path.relpath(R3.FILE, R3._ROOT), "pairs_sha256": R3.SHA256 if a.pairs is None else None,
           "pairs": len(pairs), "origin": origin, "t_start": round(time.time() - origin, 3), "state": "running"}
    _dump(os.path.join(a.out, "record.json"), rec)
    log("r3 start", rec["version"], "pairs", len(pairs), "max_tokens", mt, "effort", effort or rec["decoding"]["reasoning_effort"])
    ep = EP.from_runtime(cfg, a.base_url, None, timeout=a.timeout)
    n = {"calls": 0}

    def on_call(c):
        n["calls"] += 1
        _append(os.path.join(a.out, "calls.jsonl"), {**c, "t_send": None if c["t_send"] is None else round(c["t_send"], 3),
                                                     "t_end": None if c["t_end"] is None else round(c["t_end"], 3)})
        u = c.get("usage") or {}
        log("call", n["calls"], c["schema"], "finish", c["finish_reason"], "out_tokens", u.get("completion_tokens"), "error", c.get("error"))

    def on_pair(pr):
        _append(os.path.join(a.out, "pairs.jsonl"), pr)

    def on_need(nd):
        _append(os.path.join(a.out, "needs.jsonl"), nd)

    try:
        res = R3.run(pairs, ep, mt, origin=origin, clock=time.time, on_call=on_call, on_pair=on_pair, on_need=on_need, sha=sha, effort=effort,
                     rules=RT.questions(cfg))
        res = {k: v for k, v in res.items() if k != "calls"}
        _dump(os.path.join(a.out, "results.json"), res)
        rec["state"] = "done"
        rec["counts"] = res["counts"]
    except BaseException as e:  # noqa: BLE001 — 止まっても、そこまでの記録は残す
        rec["state"], rec["error"] = "error", type(e).__name__
        raise
    finally:
        rec["t_end"] = round(time.time() - origin, 3)
        rec["calls"] = n["calls"]
        if a.vllm_log and os.path.exists(a.vllm_log):
            parsed = VL.parse(open(a.vllm_log, encoding="utf-8", errors="replace"), origin)
            _dump(os.path.join(a.out, "vllm_log.json"), VL.summary(parsed, [("r3", rec["t_start"], rec["t_end"])]))
        _dump(os.path.join(a.out, "record.json"), rec)
        log("r3 end", rec["state"], "calls", n["calls"], "seconds", round(rec["t_end"] - rec["t_start"], 1))
    labels = {}
    for pr in res["pairs"]:
        labels[pr["label"]] = labels.get(pr["label"], 0) + 1
    log("labels", json.dumps(labels, ensure_ascii=False), "form_fail", res["counts"]["form_fail"], "sent", res["counts"]["sent"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
