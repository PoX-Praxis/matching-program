"""5 回目（指示書94【実験】段階 4）：試験用 100 組を、4 回目（指示書93）と同じ AI・同じ設定で PC の llama-server（Nemotron 9B）に
1 回だけ流す。本番を通さない・本番に保存しない。本番の流れからは呼ばれない。

- 試験用のファイルは KAORU の手元だけにある。KAORU が local/t94/r3_test.json に置く（local/ は git に入らない）。
  このプログラムは、中身の文・札を画面に出さない（出すのは数・id・欄の名前・状態だけ）
- 流し方は scripts/explain_pipeline/r3.py の run と同じ（求めの質問は need_id ごとに 1 回・組は 1 回に 1 組・AI に送るのは need と offer だけ）
- 質問の版・1 回の上限・モデル・入れ物・起動の設定・生成の設定は 4 回目と同じ（run_t93.load_t93。config.toml は変えていない）
- 流す前に止める確かめ（--check も同じ。AI には何も聞かない）
  - ファイル：sha256・100 組・欄が練習用と同じ・id が重ならない・外す 11 組がある・数える 89 組（言い過ぎの分母 28・見つける力の分母 61）
  - local/t93/run/record.json と同じこと：モデルの sha256・入れ物・起動の設定・生成の設定・送る設定・質問の sha256・規則の版・
    質問の版の設定・チャットの型とサーバー（いまのサーバーが返す値）・4 回目の版の鍵（config.toml の sha256 は記録だけ）
- 遅くなった原因を見る記録（設定は変えない。記録だけ）：呼び出しごとに、サーバーの timings（読む・出すの時間）と、
  GPU のメモリ・温度・使用率・クロック（nvidia-smi が無ければ空）を calls.jsonl に足す
出力: local/t94/run/（記録の形は 4 回目と同じ。calls.jsonl に timings・gpu・segment を足す。record.json に segments を足す）
1 回だけ。途中で止まったとき（停電・スリープ・Ctrl+C など）は --resume で、まだ答えていない求め・組だけを続きから流す
（答えがある求め・組は聞き直さない。形の失敗も答えとみなす）。続きから流した回数と時刻は record.json の resumes・segments に残す
追補1：サーバーが落ちた・返事をしない（呼び出しの記録に error：接続できない・切れた・時間切れ・HTTP の誤り）ときは、その呼び出しを
calls.jsonl に残した後、その求め・組の答えを記録せずに、すぐ止まる（状態 error）。--resume で、その呼び出しから聞き直す。
AI が返した答えの失敗（上限で止まった・JSON が読めない・欄の欠け・値が違う）は、今のまま答えとみなす（聞き直さない）
使い方:  py run_t94.py --check     （確かめだけ）
         py run_t94.py             （流す）
         py run_t94.py --resume    （途中で止まったときだけ）
         --url http://127.0.0.1:8080 で口を替えられる"""
import datetime
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time

from t88_common import CONFIG, ROOT, die, load_env, pipeline_path, say
from t88_endpoint import NemotronQuestionsEndpoint

import run_t93 as T93

pipeline_path()
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import t91_r3_score as SC  # noqa: E402

EXPERIMENT = "t94-nemotron-9b-ja-pc-r3-test"
LOCAL = os.path.join(ROOT, "local")
TEST_FILE = ("t94", "r3_test.json")                      # KAORU が置く（local/ の下）
TEST_SHA256 = "b943fbf30547e0d1df7f48026db570b39593f204d0bfb80525aae0fcc9de6e5f"   # 指示書94 §1
TEST_PAIRS = 100
SCORED, OF = 89, {"overclaim": 28, "find": 61}           # 指示書94 §3 の 2・§4
OUT = ("t94", "run")
T93_RUN = ("t93", "run")                                  # 読むだけ（書き換えない）
RECORD_FILES = T93.RECORD_FILES
JSONL = ("calls.jsonl", "needs.jsonl", "pairs.jsonl")
SMI_FULL = ("memory.used", "memory.total", "temperature.gpu", "utilization.gpu", "clocks.sm", "clocks.mem", "power.draw", "pstate",
            "clocks_throttle_reasons.active")
SMI_BASIC = SMI_FULL[:6]                                  # 古いドライバで足した項目が読めないとき
SMI_NAMES = {"memory.used": "mem_used_mib", "memory.total": "mem_total_mib", "temperature.gpu": "temp_c", "utilization.gpu": "util_pct",
             "clocks.sm": "sm_mhz", "clocks.mem": "mem_mhz", "power.draw": "power_w", "pstate": "pstate",
             "clocks_throttle_reasons.active": "throttle"}
_SMI = {}
SERVER_DOWN = ("サーバーが返事をしませんでした。start_server.py で起動し直し、--resume で続けてください"
               "（この呼び出しの答えは記録していません。続きから、この呼び出しから聞き直します）")
TWICE = "続きから流しても、同じ求め・組で 2 回続けて止まったら、--resume をくり返さずに、この画面を Claude に伝えてください"


class ServerStopped(Exception):
    """推論先の呼び出しが失敗した（追補1）。その求め・組の答えは記録しない（on_need・on_pair の前に止める）。"""

    def __init__(self, call, error):
        super().__init__(f"{call}: {error}")
        self.call, self.error = call, error


def rel(path):
    """画面に出す置き場所（local/ の下なら local/…）。"""
    r = os.path.relpath(path, LOCAL)
    if not r.startswith(".."):
        return ("local/" + r).replace(os.sep, "/")
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def test_path():
    return os.path.join(LOCAL, *TEST_FILE)


def out_dir():
    return os.path.join(LOCAL, *OUT)


def t93_dir():
    return os.path.join(LOCAL, *T93_RUN)


def practice_fields():
    return set().union(*(set(p) for p in R3.load()))


def read_test(path):
    """試験用のファイルの確かめ。返り値: (組の一覧 か None, [(名前, 合っているか, 数・欄の名前・状態だけの説明)], 数)。文・札は出さない。"""
    if not os.path.exists(path):
        return None, [("ファイル", False, f"{rel(path)} がありません（KAORU が置く）")], {}
    raw = open(path, "rb").read()
    sha = hashlib.sha256(raw).hexdigest()
    rows = [("sha256", sha == TEST_SHA256, f"{sha[:12]}…（決めた値 {TEST_SHA256[:12]}…）")]
    try:
        pairs = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return None, rows + [("JSON", False, f"JSON として読めません（{type(e).__name__}・{getattr(e, 'lineno', '?')} 行目）")], {}
    if not isinstance(pairs, list) or not all(isinstance(p, dict) for p in pairs):
        return None, rows + [("形", False, "組の一覧（配列）ではありません")], {}
    rows.append(("組の数", len(pairs) == TEST_PAIRS, f"{len(pairs)} 組（決めた数 {TEST_PAIRS}）"))
    want = practice_fields()
    missing = sorted({k for p in pairs for k in want - set(p)})
    extra = sorted({k for p in pairs for k in set(p) - want})
    rows.append(("欄", not missing and not extra, f"足りない欄 {'・'.join(missing) or 'なし'}・練習用に無い欄 {'・'.join(extra) or 'なし'}"))
    if missing:
        return None, rows, {}
    ids = [p["id"] for p in pairs]
    rows.append(("id", len(ids) == len(set(ids)), f"重なり {len(ids) - len(set(ids))}"))
    ex = set(SC.STAGE4_EXCLUDE)
    lost = sorted(ex - set(ids))
    rows.append(("外す組", not lost, f"{len(ex) - len(lost)}/{len(ex)} がある" + (f"（無い id {'・'.join(lost)}）" if lost else "")))
    scored = [p for p in pairs if p["id"] not in ex]
    neg = sum(1 for p in scored if p["label"] in SC.NOT_RELATED)
    pos = sum(1 for p in scored if p["label"] in SC.RELATED)
    other = len(scored) - neg - pos
    rows.append(("数える組", (len(scored), neg, pos, other) == (SCORED, OF["overclaim"], OF["find"], 0),
                 f"{len(scored)} 組・言い過ぎの分母 {neg}・見つける力の分母 {pos}" + (f"・知らない札 {other}" if other else "")))
    needs = len({p["need_id"] for p in pairs})
    info = {"pairs": len(pairs), "needs": needs, "max_calls": needs + len(pairs)}
    return (pairs if all(r[1] for r in rows) else None), rows, info


def decoding(cfg):
    g = cfg["generation"]
    return {k: g[k] for k in ("temperature", "top_k", "top_p", "min_p", "seed", "repeat_penalty", "enable_thinking")} \
        | {"max_tokens_questions": int(g["max_tokens"]), "cache_prompt": False}


def _short(v):
    s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    return s if len(s) <= 24 else s[:12] + "…"


def _diff(now, then):
    if now == then:
        return "同じ"
    if isinstance(now, dict) and isinstance(then, dict):
        ks = sorted(k for k in set(now) | set(then) if now.get(k) != then.get(k))
        return "違う：" + "・".join(f"{k}（4 回目 {_short(then.get(k))}・今 {_short(now.get(k))}）" for k in ks)
    return f"違う（4 回目 {_short(then)}・今 {_short(now)}）"


def compare_t93(cfg, pr, rec93):
    """4 回目の記録と同じか（指示書94 §3 の 1）。返り値: [(名前, 同じか, 説明)]。値は設定だけ（文は無い）。"""
    m, e = cfg["model"], cfg["engine"]
    v = rec93.get("versions") or {}
    sp = v.get("server_props") or {}
    srv = ("build_info", "n_ctx", "model_path", "chat_template_has_date")
    items = [("モデル（sha256 を含む）", {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")}, v.get("model")),
             ("入れ物", {k: e[k] for k in ("name", "commit", "build", "image")}, v.get("engine")),
             ("起動の設定", cfg["server"], v.get("server")),
             ("生成の設定", cfg["generation"], v.get("generation")),
             ("送る設定", decoding(cfg), rec93.get("decoding")),
             ("質問の sha256", cfg["prompts"]["label_sha256"], rec93.get("questions_prompt_sha256")),
             ("規則の版・質問の設定", cfg["questions_config"]["record"], rec93.get("questions")),
             ("質問の版の設定ファイル", cfg["questions_config"]["sha256"], rec93.get("questions_config_sha256")),
             ("チャットの型", pr.get("chat_template_sha256"), sp.get("chat_template_sha256")),
             ("サーバー", {k: pr.get(k) for k in srv}, {k: sp.get(k) for k in srv}),
             ("4 回目の版の鍵", T93.key(cfg, pr), rec93.get("version_key"))]
    return [(n, now == then, _diff(now, then)) for n, now, then in items]


def key(cfg, pr):
    """この回の版の鍵：4 回目の版の鍵（モデル・エンジン・起動・生成・質問・チャットの型）と、試験用の sha256。"""
    return "t94:" + hashlib.sha256(f"{T93.key(cfg, pr)}:{TEST_SHA256}".encode("utf-8")).hexdigest()[:16]


def _num(v):
    v = v.strip()
    if v in ("", "[N/A]", "N/A", "[Not Supported]"):
        return None
    for f in (int, float):
        try:
            return f(v)
        except ValueError:
            pass
    return v


def gpu_sample(run=subprocess.run, cache=None):
    """呼び出しの後の GPU（nvidia-smi）：メモリ・温度・使用率・クロック（読めれば電力・状態・クロックを下げた理由も）。無ければ {}。"""
    cache = _SMI if cache is None else cache
    if cache.get("missing"):
        return {}
    for q in ([cache["q"]] if cache.get("q") else [SMI_FULL, SMI_BASIC]):
        try:
            r = run(["nvidia-smi", "--query-gpu=" + ",".join(q), "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        except FileNotFoundError:
            cache["missing"] = True
            return {}
        except Exception:  # noqa: BLE001
            return {}
        lines = (r.stdout or "").strip().splitlines()
        if r.returncode == 0 and lines:
            vals = lines[0].split(",")
            if len(vals) == len(q):
                cache["q"] = q
                return {SMI_NAMES[n]: _num(x) for n, x in zip(q, vals)}
    return {}


def _append(path, obj):
    """1 行足して、すぐディスクに書く（停電でも、そこまでが残るように）。"""
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _repair(path):
    """終わりが切れた 1 行（停電など）を path + ".partial" に移して、ファイルを最後の改行までにする。返り値: 移したバイト数。"""
    if not os.path.exists(path):
        return 0
    raw = open(path, "rb").read()
    if not raw or raw.endswith(b"\n"):
        return 0
    cut = raw.rfind(b"\n") + 1
    with open(path + ".partial", "ab") as f:
        f.write(raw[cut:])
    with open(path, "r+b") as f:
        f.truncate(cut)
    return len(raw) - cut


def _jsonl(path):
    out = []
    if os.path.exists(path):
        for i, x in enumerate(open(path, encoding="utf-8"), 1):
            if x.strip():
                try:
                    out.append(json.loads(x))
                except ValueError:
                    die(f"{rel(path)} の {i} 行目が読めません（続きから流せません。Claude に伝える）")
    return out


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _show(rows):
    for name, ok, note in rows:
        say(f"  {'合う ' if ok else '合わない'}  {name}：{note}")


def _t93_seconds():
    xs = [c["t_end"] - c["t_send"] for c in SC._read_jsonl(os.path.join(t93_dir(), "calls.jsonl"))
          if c.get("t_end") is not None and c.get("t_send") is not None]
    return (statistics.median(xs), max(xs)) if xs else None


def main(argv=None):
    from run_t88 import gpu_info, props
    argv = sys.argv[1:] if argv is None else argv
    check_only, resume = "--check" in argv, "--resume" in argv
    if check_only and resume:
        die("--check と --resume は一緒に使いません")
    env = load_env()
    cfg = T93.load_t93(env)
    base = (argv[argv.index("--url") + 1] if "--url" in argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    out = out_dir()
    rec = json.load(open(os.path.join(out, "record.json"), encoding="utf-8")) if os.path.exists(os.path.join(out, "record.json")) else None
    has = any(os.path.exists(os.path.join(out, n)) for n in RECORD_FILES)

    say("1. 試験用のファイル（中身の文・札は出しません）")
    pairs, rows, info = read_test(test_path())
    _show(rows)
    say("2. サーバー（AI には何も聞きません）")
    ep = NemotronQuestionsEndpoint(base, cfg)
    healthy = ep.healthy()
    pr = props(base) if healthy else {}
    srows = [("返事", healthy, "ある" if healthy else "ありません（start_server.py で起動し、check_server.py --t93 で確かめてから）")]
    if healthy:
        srows.append(("モデルのファイル", pr.get("model_path") == cfg["model"]["file"], pr.get("model_path") or "分からない"))
    _show(srows)
    say("3. 4 回目（指示書93）と同じ AI・同じ設定か（local/t93/run/record.json と比べる。4 回目の記録は書き換えない）")
    p93 = os.path.join(t93_dir(), "record.json")
    rec93 = json.load(open(p93, encoding="utf-8")) if os.path.exists(p93) else None
    if rec93 is None:
        trows = [("4 回目の記録", False, f"{rel(p93)} がありません")]
    elif not healthy:
        trows = [("4 回目の記録", False, "サーバーが返事をしないので、チャットの型とサーバーを比べられません")]
    else:
        trows = compare_t93(cfg, pr, rec93)
    _show(trows)
    say(f"4. 出力 {rel(out)}：" + ("記録なし" if not has else f"記録あり（状態 {(rec or {}).get('state')}・組 "
                                                              f"{len(_jsonl(os.path.join(out, 'pairs.jsonl')))}）"))
    if not all(r[1] for r in rows + srows + trows):
        die("合わない確かめがあります（AI には何も聞いていません。文は出していません）")
    if check_only:
        say(f"確かめはすべて合いました。求め {info['needs']}・組 {info['pairs']}（呼び出しは最大 {info['max_calls']} 回）。AI には何も聞いていません")
        t = _t93_seconds()
        if t:
            say(f"見込み：最大 {info['max_calls']} 回 × 4 回目の 1 回の秒（中央 {round(t[0], 1)}・最大 {round(t[1], 1)}）"
                f"＝ 約 {round(info['max_calls'] * t[0] / 60)}〜{round(info['max_calls'] * t[1] / 60)} 分")
        if not has:
            say("次に py run_t94.py で流してください（1 回だけ）")
        elif (rec or {}).get("state") == "done":
            say("もう 100 組を流し終えています。次は py score_t94.py")
        else:
            say("途中で止まった記録があります。続きは py run_t94.py --resume")
        return 0
    if has and not resume:
        if (rec or {}).get("state") == "done":
            die(f"{rel(out)} には、もう流し終えた記録があります（1 回だけ。やり直さない）")
        die(f"{rel(out)} には、もう記録があります（1 回だけ。前の記録は消さない）。途中で止まったなら py run_t94.py --resume")
    vkey = key(cfg, pr)
    prior_needs, prior_pairs, prior_calls, repaired, orphan = {}, [], [], {}, []
    if resume:
        if rec is None:
            die("続きから流す記録がありません（はじめは py run_t94.py）")
        if rec.get("state") == "done":
            die("もう 100 組を流し終えています（やり直さない）。次は py score_t94.py")
        if rec.get("version_key") != vkey or rec.get("pairs_sha256") != TEST_SHA256:
            die("前の記録と版の鍵が違います（設定・サーバー・ファイルが変わった。続きから流せません。Claude に伝える）")
        repaired = {n: _repair(os.path.join(out, n)) for n in JSONL}
        prior_calls = _jsonl(os.path.join(out, "calls.jsonl"))
        prior_needs = {d["need_id"]: d for d in _jsonl(os.path.join(out, "needs.jsonl"))}
        prior_pairs = _jsonl(os.path.join(out, "pairs.jsonl"))
        ids = [p["id"] for p in prior_pairs]
        if len(ids) != len(set(ids)) or not set(ids) <= {p["id"] for p in pairs} \
                or not set(prior_needs) <= {p["need_id"] for p in pairs}:
            die("前の記録の組が試験用の組と合いません（続きから流せません。Claude に伝える）")
        done = set(ids)
        orphan = [c["call"] for c in prior_calls if (c["call"].endswith(".need") and c["call"][:-5] not in prior_needs)
                  or (c["call"].endswith(".pair") and c["call"][:-5] not in done)]
        origin = rec["origin"]
    else:
        os.makedirs(out, exist_ok=True)
        shutil.copyfile(CONFIG, os.path.join(out, "config.toml"))
        shutil.copyfile(cfg["questions_config"]["path"], os.path.join(out, "questions_config.toml"))
        origin = time.time()
        m, e = cfg["model"], cfg["engine"]
        rec = {"experiment": EXPERIMENT, "version": "t94", "version_key": vkey, "t93_version_key": rec93.get("version_key"),
               "t93_state": rec93.get("state"), "same_as_t93": {n: ok for n, ok, _ in trows},
               "questions_version": cfg["experiment"]["version"], "questions": cfg["questions_config"]["record"],
               "questions_config_sha256": cfg["questions_config"]["sha256"], "questions_prompt_sha256": cfg["prompts"]["label_sha256"],
               "config_sha256": T93._sha(CONFIG),
               "versions": {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
                            "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": cfg["server"], "server_props": pr,
                            "generation": cfg["generation"], "gpu": gpu_info(), "code_commit": T93._git_commit()},
               "decoding": decoding(cfg), "pairs_file": rel(test_path()), "pairs_sha256": TEST_SHA256, "pairs": len(pairs),
               "needs": info["needs"], "excluded": list(SC.STAGE4_EXCLUDE), "origin": origin, "t_start": 0.0, "state": "running",
               "resumes": 0, "segments": []}
    done = {p["id"] for p in prior_pairs}
    left = [p for p in pairs if p["id"] not in done]
    seg = {"n": len(rec["segments"]) + 1, "kind": "resume" if resume else "start", "at": _now(), "t_start": round(time.time() - origin, 3),
           "code_commit": T93._git_commit(), "gpu_start": gpu_sample(), "needs_before": len(prior_needs), "pairs_before": len(done),
           "calls_before": len(prior_calls)}
    if resume:
        seg.update(repaired={k: v for k, v in repaired.items() if v}, orphan_calls=orphan)
    rec["segments"].append(seg)
    rec["resumes"] = sum(1 for s in rec["segments"] if s["kind"] == "resume")
    rec["state"] = "running"
    rec.pop("error", None)
    T93._dump(os.path.join(out, "record.json"), rec)
    mt = int(cfg["generation"]["max_tokens"])
    if resume:
        down = len({c["call"] for c in prior_calls if c.get("error") and c["call"] in orphan})
        say(f"続きから流します（{rec['resumes']} 回目の続き・答えのある求め {len(prior_needs)}・組 {len(done)}/{len(pairs)}・"
            f"残りの組 {len(left)}・答えの記録が無かった呼び出し {len(set(orphan))}（そのうちサーバーが返事をしなかった {down}））")
    else:
        say(f"流します（試験用 {len(pairs)} 組・求め {info['needs']}・質問 {cfg['experiment']['version']}・1 回の上限 {mt} token・"
            f"最大 {info['max_calls']} 回）。40〜50 分ほどかかる見込みです。途中で止まったら py run_t94.py --resume")
    n = {"calls": len(prior_calls)}

    def on_call(c):
        n["calls"] += 1
        tm, g = ep.last_timings, gpu_sample()
        _append(os.path.join(out, "calls.jsonl"), {**c, "t_send": None if c["t_send"] is None else round(c["t_send"], 3),
                                                   "t_end": None if c["t_end"] is None else round(c["t_end"], 3),
                                                   "timings": tm, "gpu": g, "segment": seg["n"]})
        u, tm = c.get("usage") or {}, tm or {}
        sec = None if c["t_send"] is None or c["t_end"] is None else round(c["t_end"] - c["t_send"], 1)
        rd = None if tm.get("prompt_ms") is None else round(tm["prompt_ms"] / 1000, 1)
        gn = None if tm.get("predicted_ms") is None else round(tm["predicted_ms"] / 1000, 1)
        say(f"  {n['calls']} {c['schema']}: {sec} 秒（読む {rd}・出す {gn}）・入力 {u.get('prompt_tokens')}・出力 {u.get('completion_tokens')} token・"
            f"止まり方 {c['finish_reason']}・誤り {c.get('error') or 'なし'}・GPU {g.get('temp_c')}℃ {g.get('sm_mhz')} MHz {g.get('mem_used_mib')} MiB")
        if c.get("error"):                                       # 追補1：推論先の失敗は答えにしない（記録を書いた後、答えの記録の前に止める）
            raise ServerStopped(c["call"], c["error"])

    down = None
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
        rec["t_end"], rec["calls"] = seg["t_end"], n["calls"]
        rec["active_seconds"] = round(sum(s["t_end"] - s["t_start"] for s in rec["segments"] if s.get("t_end") is not None), 3)
        T93._dump(os.path.join(out, "record.json"), rec)
        say(f"終わりました（状態 {rec['state']}・呼び出し {n['calls']}・この区切り {round(seg['t_end'] - seg['t_start'], 1)} 秒）")
        if rec["state"] != "done" and down is None:
            say("続きは py run_t94.py --resume（答えのある求め・組は聞き直しません）")
    if down is not None:
        prev = rec["segments"][-2] if len(rec["segments"]) >= 2 else {}
        say(SERVER_DOWN)
        if seg["kind"] == "resume" and (prev.get("server_error") or {}).get("call") == down.call:
            rec["server_error_twice"] = down.call
            T93._dump(os.path.join(out, "record.json"), rec)
            say(f"同じ呼び出し（{down.call}）が、続きから流しても 2 回続けて返事をしませんでした。"
                "--resume をくり返さずに、この画面を Claude に伝えてください")
        else:
            say(TWICE)
        sys.exit(1)
    c = rec["counts"]
    say(f"  組 {len(all_pairs)}/{len(pairs)}・形の失敗 {c['form_fail']}/{c['sent']}・続きから流した {rec['resumes']} 回")
    say("次に py score_t94.py で採点してください（出るのは数・札の名前だけ）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
