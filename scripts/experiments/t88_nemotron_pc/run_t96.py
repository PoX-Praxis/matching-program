"""7 回目（指示書96【実験】）：explain-v13（質問 v0.3・規則 q95-v2＝explain-v12 から聞き直しの質問 R を外しただけ）で、選んだ組を
PC の llama-server（Nemotron 9B）に 1 回ずつ流す。本番を通さない・本番に保存しない。本番の流れからは呼ばれない。

- 組（--set）：practice＝リポジトリの練習用 50 組（採点 47）／r3old＝前の試験用 local/t94/r3_test.json（100 組・採点 89。指示書96 §1 で
  練習用に回した）／r4＝本試験 local/t96/r4_test.json（120 組・採点 102。KAORU が置く。Code は受け取らない）
- 流し方は scripts/explain_pipeline/r3.py の run と同じ（求めの質問は need_id ごとに 1 回・組は 1 回に 1 組・AI に送るのは need と offer だけ）。
  規則 q95-v2：組の質問の後、機械の決まり M1〜M4・判定表の直しを当てる。R は聞かない
- モデル・入れ物・起動の設定（主メモリの設定 [t95] server_extra を含む。start_server.py --t95 で起動する）・生成の設定・1 回の上限は 6 回目と同じ
- 流す前に止める確かめ（--check も同じ。AI には何も聞かない）
  - 前の組の線：r3old は practice の答えが 6 回目と違う組が 3 組未満のとき、r4 は r3old が §3 の線に届いたときだけ（どちらも、採点の記録
    local/t96/score_<組>.json と、その場で数え直した結果が同じであること）。届いた記録が無ければ、組のファイルも開かずに止まる
  - 組のファイル：sha256・組の数・欄が練習用と同じ 13 個・id が重ならない・外す組・数える組（言い過ぎ・見つける力の分母）
  - サーバー：返事・モデルのファイル・起動に主メモリの設定があるか（docker inspect）
  - 6 回目（local/t95/run/record.json）と同じ AI・同じ設定か：モデル・入れ物・起動の設定・主メモリの設定・生成の設定・送る設定・
    質問のファイル・チャットの型とサーバー（規則の版は違う：q95-v1 → q95-v2）
- 記録（6 回目と同じ）：呼び出しごとに、サーバーの timings と GPU（nvidia-smi）。[t96] mem_every 回ごとに入れ物の主メモリ（docker stats）
- 画面に出すもの：practice・r3old は数・id・札の名前。**r4 は数と札の名前だけ（id も出さない）**。文は、どの組でも出さない
出力: local/t96/<組>/（記録の形は 6 回目と同じ。R の欄は無い）
1 組につき 1 回だけ。途中で止まったとき（停電・スリープ・Ctrl+C など）は --resume で、まだ答えていない求め・組だけを続きから流す
（答えがある求め・組は聞き直さない。形の失敗も答えとみなす）。サーバーが落ちた・返事をしない（呼び出しの記録に error）ときは、
その呼び出しを calls.jsonl に残した後、その求め・組の答えを記録せずに止まる（状態 error）。--resume で、その求め・組から聞き直す。
同じ求め・組で 2 回続けて止まったら、--resume をくり返さずに Claude に伝える。AI が返した答えの失敗（上限・JSON など）は答えとみなす
使い方:  py run_t96.py --set practice --check   （確かめだけ）
         py run_t96.py --set practice           （流す）
         py run_t96.py --set practice --resume  （途中で止まったときだけ）
         --url http://127.0.0.1:8080 で口を替えられる"""
import hashlib
import json
import os
import re
import shutil
import sys
import time

from t88_common import CONFIG, ROOT, die, load_config, load_env, pipeline_path, say
from t88_endpoint import NemotronQuestionsEndpoint

import run_t93 as T93
from run_t94 import ServerStopped, _append, _jsonl, _now, _repair, _show, gpu_sample
from run_t95 import _pair_of, container_args, decoding, mem_sample, memory_flags_ok

pipeline_path()
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import r3 as R3  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import t91_r3_score as SC  # noqa: E402

EXPERIMENT = "t96-nemotron-9b-ja-pc-q95v2"
LOCAL = os.path.join(ROOT, "local")
T95_RUN = ("t95", "run")                                   # 6 回目の記録（読むだけ。書き換えない）
JSONL = ("calls.jsonl", "needs.jsonl", "pairs.jsonl")
RECORD_FILES = T93.RECORD_FILES
# 組（指示書96 §2 の表）。file が None ならリポジトリの練習用。ids：画面に id を出してよいか
SETS = {
    "practice": {"file": None, "sha256": R3.SHA256, "pairs": 50, "scored": 47, "of": {"overclaim": 17, "find": 30},
                 "exclude": "aside", "ids": True, "before": None, "minutes": 3},
    "r3old": {"file": ("t94", "r3_test.json"), "sha256": "b943fbf30547e0d1df7f48026db570b39593f204d0bfb80525aae0fcc9de6e5f",
              "pairs": 100, "scored": 89, "of": {"overclaim": 28, "find": 61}, "exclude": "stage4", "ids": True, "before": "practice",
              "minutes": 5},
    "r4": {"file": ("t96", "r4_test.json"), "sha256": "455206044818d30a924f90a1f3798aa1119b1814aad3e3e3509947d7317f1d84",
           "pairs": 120, "scored": 102, "of": {"overclaim": 42, "find": 60}, "exclude": "reference", "ids": False, "before": "r3old",
           "reference": 18, "id_re": r"R\d{3}", "id_range": (1, 120), "need_re": r"Q\d{2}", "need_range": (1, 24), "minutes": 6},
}
SERVER_DOWN = ("サーバーが返事をしませんでした。start_server.py --t95 で起動し直し、--resume で続けてください"
               "（この呼び出しの答えは記録していません。続きから、この求め・組から聞き直します）")
TWICE = "続きから流しても、同じ求め・組で 2 回続けて止まったら、--resume をくり返さずに、この画面を Claude に伝えてください"


def load_t96(env):
    """6 回目と同じモデル・入れ物・起動の設定（主メモリの設定は [t95] のまま）・生成の設定に、explain-v13 の質問の設定を足す。"""
    cfg = load_config(env)
    t = cfg["t96"]
    q = RT.load(version=t["questions_version"], env={})
    if RT.questions(q) != QS.RULES_V96:
        die("規則 q95-v2 の版ではありません")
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


def rel(path):
    r = os.path.relpath(path, LOCAL)
    if not r.startswith(".."):
        return ("local/" + r).replace(os.sep, "/")
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def out_dir(name, cfg=None):
    return os.path.join(LOCAL, *(cfg or {"t96": {"out": "t96"}})["t96"]["out"].split("/"), name)


def score_path(name):
    return os.path.join(LOCAL, "t96", f"score_{name}.json")


def t95_dir():
    return os.path.join(LOCAL, *T95_RUN)


def set_path(name):
    f = SETS[name]["file"]
    return R3.FILE if f is None else os.path.join(LOCAL, *f)


def excluded(name, pairs):
    """数えない組の id（practice：参考の 3 組・r3old：段階 4 で外す 11 組・r4：reference が true の組）。"""
    ex = SETS[name]["exclude"]
    if ex == "aside":
        return tuple(SC.PRACTICE_ASIDE)
    if ex == "stage4":
        return tuple(SC.STAGE4_EXCLUDE)
    return tuple(p["id"] for p in pairs if p.get("reference") is True)


def ids_text(name, ids):
    """画面に出す id。r4 は数だけ。"""
    ids = list(ids)
    if not SETS[name]["ids"]:
        return f"{len(ids)} 組"
    return "・".join(ids) if ids else "なし"


def practice_fields():
    return set().union(*(set(p) for p in R3.load()))


def _in_range(xs, pat, lo, hi):
    bad = [x for x in xs if not (isinstance(x, str) and re.fullmatch(pat, x) and lo <= int(x[1:]) <= hi)]
    return bad


def read_set(name):
    """組のファイルの確かめ。返り値: (組の一覧 か None, [(名前, 合っているか, 数・欄の名前・状態だけの説明)], 数)。文・札は出さない（r4 は id も）。"""
    s, path = SETS[name], set_path(name)
    if not os.path.exists(path):
        return None, [("ファイル", False, f"{rel(path)} がありません" + ("（KAORU が置く）" if s["file"] else ""))], {}
    raw = open(path, "rb").read()
    sha = hashlib.sha256(raw).hexdigest()
    rows = [("sha256", sha == s["sha256"], f"{sha[:12]}…（決めた値 {s['sha256'][:12]}…）")]
    try:
        pairs = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return None, rows + [("JSON", False, f"JSON として読めません（{type(e).__name__}）")], {}
    if not isinstance(pairs, list) or not all(isinstance(p, dict) for p in pairs):
        return None, rows + [("形", False, "組の一覧（配列）ではありません")], {}
    rows.append(("組の数", len(pairs) == s["pairs"], f"{len(pairs)} 組（決めた数 {s['pairs']}）"))
    want = practice_fields()
    missing = sorted({k for p in pairs for k in want - set(p)})
    extra = sorted({k for p in pairs for k in set(p) - want})
    rows.append(("欄", not missing and not extra, f"{len(want)} 個・足りない欄 {'・'.join(missing) or 'なし'}・練習用に無い欄 {'・'.join(extra) or 'なし'}"))
    if missing:
        return None, rows, {}
    ids = [p["id"] for p in pairs]
    rows.append(("id", len(ids) == len(set(ids)), f"重なり {len(ids) - len(set(ids))}"))
    if "id_re" in s:                                             # r4：id は R001〜R120・need_id は Q01〜Q24（外れた値は数だけ。画面に id の形の文字も出さない）
        lo, hi = s["id_range"]
        bad = _in_range(ids, s["id_re"], lo, hi)
        rows.append(("id の形", not bad and len(set(ids)) == hi - lo + 1, f"R と 3 桁の数（{lo}〜{hi}）でない id {len(bad)}"))
        nl, nh = s["need_range"]
        nbad = _in_range({p["need_id"] for p in pairs}, s["need_re"], nl, nh)
        rows.append(("need_id の形", not nbad, f"Q と 2 桁の数（{nl}〜{nh}）でない need_id {len(nbad)}"))
    ex = excluded(name, pairs)
    if s["exclude"] == "stage4":
        lost = sorted(set(ex) - set(ids))
        rows.append(("外す組", not lost, f"{len(ex) - len(lost)}/{len(ex)} がある" + (f"（無い id {'・'.join(lost)}）" if lost else "")))
    elif s["exclude"] == "reference":
        rows.append(("外す組（reference が true）", len(ex) == s["reference"], f"{len(ex)} 組（決めた数 {s['reference']}）"))
    else:
        lost = sorted(set(ex) - set(ids))
        rows.append(("参考の組", not lost, f"{'・'.join(ex)}（数えない）"))
    scored = [p for p in pairs if p["id"] not in set(ex)]
    neg = sum(1 for p in scored if p["label"] in SC.NOT_RELATED)
    pos = sum(1 for p in scored if p["label"] in SC.RELATED)
    other = len(scored) - neg - pos
    rows.append(("数える組", (len(scored), neg, pos, other) == (s["scored"], s["of"]["overclaim"], s["of"]["find"], 0),
                 f"{len(scored)} 組・言い過ぎの分母 {neg}・見つける力の分母 {pos}" + (f"・知らない札 {other}" if other else "")))
    needs = len({p["need_id"] for p in pairs})
    info = {"pairs": len(pairs), "needs": needs, "max_calls": needs + len(pairs), "excluded": ex}
    return (pairs if all(r[1] for r in rows) else None), rows, info


def _short(v):
    s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    return s if len(s) <= 24 else s[:12] + "…"


def _diff(now, then, was="6 回目"):
    if now == then:
        return "同じ"
    if isinstance(now, dict) and isinstance(then, dict):
        ks = sorted(k for k in set(now) | set(then) if now.get(k) != then.get(k))
        return "違う：" + "・".join(f"{k}（{was} {_short(then.get(k))}・今 {_short(now.get(k))}）" for k in ks)
    return f"違う（{was} {_short(then)}・今 {_short(now)}）"


def compare_t95(cfg, pr, rec95, was="6 回目"):
    """6 回目の記録と同じ AI・同じ設定か。返り値: [(名前, 同じか, 説明)]。規則の版（q95-v1 → q95-v2）は比べない（変えたところ）。
    was：画面に出す前の回の名前（8 回目の run_t97 は 7 回目の記録と比べる）。"""
    m, e = cfg["model"], cfg["engine"]
    v = rec95.get("versions") or {}
    sp = v.get("server_props") or {}
    srv = ("build_info", "n_ctx", "model_path", "chat_template_has_date")
    items = [("モデル（sha256 を含む）", {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")}, v.get("model")),
             ("入れ物", {k: e[k] for k in ("name", "commit", "build", "image")}, v.get("engine")),
             ("起動の設定", cfg["server"], v.get("server")),
             ("主メモリの設定", cfg["server_extra"], v.get("server_extra")),
             ("生成の設定", cfg["generation"], v.get("generation")),
             ("送る設定", decoding(cfg), rec95.get("decoding")),
             ("質問のファイル", cfg["prompts"]["label_sha256"], rec95.get("questions_prompt_sha256")),
             ("チャットの型", pr.get("chat_template_sha256"), sp.get("chat_template_sha256")),
             ("サーバー", {k: pr.get(k) for k in srv}, {k: sp.get(k) for k in srv})]
    return [(n, now == then, _diff(now, then, was)) for n, now, then in items]


def key(cfg, props, name):
    """この回の版の鍵（モデル・エンジン・起動の設定と主メモリの設定・生成・質問・組・チャットの型）。置き場所と口は入れない。"""
    m, e = cfg["model"], cfg["engine"]
    mat = {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
           "engine": {k: e[k] for k in ("name", "commit", "build", "image")},
           "server": {k: v for k, v in cfg["server"].items() if k != "n_gpu_layers"}, "server_extra": cfg["server_extra"],
           "generation": cfg["generation"], "questions": cfg["questions_config"]["record"], "set": name,
           "pairs_sha256": SETS[name]["sha256"], "chat_template_sha256": props.get("chat_template_sha256")}
    return "t96:" + hashlib.sha256(json.dumps(mat, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def gate(name):
    """前の組の線（指示書96 §2 の 2・§3）。返り値: (通るか, 説明)。r4 は r3old が §3 の線に届いたとき、r3old は practice の答えが
    6 回目と違う組が 3 組未満のとき。採点の記録（score_<前の組>.json）と、その場で数え直した結果が、どちらも 届いた であること。"""
    before = SETS[name]["before"]
    if before is None:
        return True, "前の組は無い"
    import score_t96 as S96
    path = score_path(before)
    if not os.path.exists(path):
        return False, f"{before} の採点の記録 {rel(path)} がありません（先に py score_t96.py --set {before}）"
    try:
        saved = json.load(open(path, encoding="utf-8"))
        now = S96.score(before)
    except (ValueError, KeyError, OSError) as e:
        return False, f"{before} を数え直せません（{type(e).__name__}）"
    if saved.get("result") != "届いた" or now["result"] != "届いた":
        return False, f"{before} は §3 の線に届いていません（採点の記録 {saved.get('result')}・数え直し {now['result']}）"
    if saved.get("results_sha256") != now["results_sha256"]:
        return False, f"{before} の採点の記録が、いまの {before} の記録と合いません（py score_t96.py --set {before} をし直す）"
    return True, f"{before} は §3 の線に届いた（採点の記録と数え直しが同じ）"


def _set_of(argv):
    if "--set" not in argv or argv.index("--set") + 1 >= len(argv):
        die("--set practice・r3old・r4 のどれかを付けてください")
    name = argv[argv.index("--set") + 1]
    if name not in SETS:
        die(f"知らない組 {name}（practice・r3old・r4 のどれか）")
    return name


def main(argv=None):
    from run_t88 import gpu_info, props
    argv = sys.argv[1:] if argv is None else argv
    name = _set_of(argv)
    check_only, resume = "--check" in argv, "--resume" in argv
    if check_only and resume:
        die("--check と --resume は一緒に使いません")
    env = load_env()
    cfg = load_t96(env)
    base = (argv[argv.index("--url") + 1] if "--url" in argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    out = out_dir(name, cfg)
    S = SETS[name]
    rec = json.load(open(os.path.join(out, "record.json"), encoding="utf-8")) if os.path.exists(os.path.join(out, "record.json")) else None
    has = any(os.path.exists(os.path.join(out, n)) for n in RECORD_FILES)

    say(f"0. 前の組（指示書96 §3）：{S['before'] or 'なし'}")
    ok, note = gate(name)
    _show([("前の組の線", ok, note)])
    if not ok:
        die("前の組が §3 の線に届いた記録がありません（AI には何も聞いていません。組のファイルも開いていません）")
    say(f"1. 組のファイル（{name}。中身の文・札は出しません" + ("・id も出しません）" if not S["ids"] else "）"))
    pairs, rows, info = read_set(name)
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
    say("3. 6 回目（指示書95）と同じ AI・同じ設定か（local/t95/run/record.json と比べる。6 回目の記録は書き換えない。規則の版だけ q95-v1 → q95-v2）")
    p95 = os.path.join(t95_dir(), "record.json")
    rec95 = json.load(open(p95, encoding="utf-8")) if os.path.exists(p95) else None
    if rec95 is None:
        trows = [("6 回目の記録", False, f"{rel(p95)} がありません")]
    elif not healthy:
        trows = [("6 回目の記録", False, "サーバーが返事をしないので、チャットの型とサーバーを比べられません")]
    else:
        trows = compare_t95(cfg, pr, rec95)
    _show(trows)
    say(f"4. 出力 {rel(out)}：" + ("記録なし" if not has else f"記録あり（状態 {(rec or {}).get('state')}・組 "
                                                              f"{len(_jsonl(os.path.join(out, 'pairs.jsonl')))}）"))
    if not all(r[1] for r in rows + srows + trows):
        die("合わない確かめがあります（AI には何も聞いていません。文は出していません）")
    if check_only:
        say(f"確かめはすべて合いました。求め {info['needs']}・組 {info['pairs']}（呼び出しは最大 {info['max_calls']} 回・R は聞かない）。"
            f"AI には何も聞いていません")
        if not has:
            say(f"次に py run_t96.py --set {name} で流してください（1 回だけ・約 {S['minutes']} 分の見込み）")
        elif (rec or {}).get("state") == "done":
            say(f"もう {name} を流し終えています。次は py score_t96.py --set {name}")
        else:
            say(f"途中で止まった記録があります。続きは py run_t96.py --set {name} --resume")
        return 0
    if has and not resume:
        if (rec or {}).get("state") == "done":
            die(f"{rel(out)} には、もう流し終えた記録があります（1 組につき 1 回だけ。やり直さない）")
        die(f"{rel(out)} には、もう記録があります（1 回だけ。前の記録は消さない）。途中で止まったなら py run_t96.py --set {name} --resume")
    vkey = key(cfg, pr, name)
    prior_needs, prior_pairs, prior_calls, repaired, orphan = {}, [], [], {}, []
    if resume:
        if rec is None:
            die(f"続きから流す記録がありません（はじめは py run_t96.py --set {name}）")
        if rec.get("state") == "done":
            die(f"もう {name} を流し終えています（やり直さない）。次は py score_t96.py --set {name}")
        if rec.get("version_key") != vkey or rec.get("pairs_sha256") != S["sha256"] or rec.get("set") != name:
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
        ex = info["excluded"]
        rec = {"experiment": EXPERIMENT, "version": "t96", "set": name, "version_key": vkey,
               "t95_version_key": rec95.get("version_key"), "t95_state": rec95.get("state"), "same_as_t95": {n: ok for n, ok, _ in trows},
               "gate": note, "questions_version": cfg["experiment"]["version"], "questions": cfg["questions_config"]["record"],
               "questions_config_sha256": cfg["questions_config"]["sha256"], "questions_prompt_sha256": cfg["prompts"]["label_sha256"],
               "rules": cfg["pipeline"]["questions"], "config_sha256": T93._sha(CONFIG),
               "versions": {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
                            "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": cfg["server"],
                            "server_extra": cfg["server_extra"], "container_args_has_extra": flags_ok, "server_props": pr,
                            "generation": cfg["generation"], "gpu": gpu_info(), "code_commit": T93._git_commit()},
               "decoding": decoding(cfg), "pairs_file": rel(set_path(name)), "pairs_sha256": S["sha256"], "pairs": len(pairs),
               "needs": info["needs"], "excluded": list(ex) if S["ids"] else len(ex), "origin": origin, "t_start": 0.0,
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
    every = int(cfg["t96"].get("mem_every") or 10)
    if resume:
        down = len({c["call"] for c in prior_calls if c.get("error") and c["call"] in orphan})
        say(f"続きから流します（{rec['resumes']} 回目の続き・答えのある求め {len(prior_needs)}・組 {len(done)}/{len(pairs)}・"
            f"残りの組 {len(left)}・答えの記録が無かった呼び出し {len(set(orphan))}（そのうちサーバーが返事をしなかった {down}））")
    else:
        say(f"流します（{name} {len(pairs)} 組・求め {info['needs']}・質問 {cfg['experiment']['version']}（規則 {cfg['pipeline']['questions']}・R なし）・"
            f"1 回の上限 {mt} token・最大 {info['max_calls']} 回・約 {S['minutes']} 分の見込み）。途中で止まったら py run_t96.py --set {name} --resume")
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
            say(f"続きは py run_t96.py --set {name} --resume（答えのある求め・組は聞き直しません）")
    if down is not None:
        prev = rec["segments"][-2] if len(rec["segments"]) >= 2 else {}
        say(SERVER_DOWN)
        if seg["kind"] == "resume" and _pair_of((prev.get("server_error") or {}).get("call") or "") == _pair_of(down.call):
            rec["server_error_twice"] = down.call
            T93._dump(os.path.join(out, "record.json"), rec)
            say(f"同じ求め・組{f'（{down.call}）' if S['ids'] else ''}が、続きから流しても 2 回続けて返事をしませんでした。"
                "--resume をくり返さずに、この画面を Claude に伝えてください")
        else:
            say(TWICE)
        sys.exit(1)
    c = rec["counts"]
    say(f"  組 {len(all_pairs)}/{len(pairs)}・形の失敗 {c['form_fail']}/{c['sent']}・続きから流した {rec['resumes']} 回")
    say(f"次に py score_t96.py --set {name} で採点してください（出るのは数・{'id・' if S['ids'] else ''}札の名前だけ）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
