"""9 回目（指示書98【実験】）：KAORU×PA の説明を、PC の llama-server（Nemotron 9B）で 1 回作る。本番を通さない・本番に保存しない。
本番の流れからは呼ばれない。KAORU×PA の入力・答え・画面は local/t98/ と KAORU の PC の中だけ。

- 流れは explain_pipeline.runner.run_pair を explain-v14 の設定のまま使う（質問 v0.3・規則 q95-v3・候補 A・選ぶ段 v0.5・確かめ g89-v1・
  ラベルの語を消す）。質問の文・機械の決まり・判定表・選ぶ段の文は一字も変えない
- 推論先は 1 つ（t88_endpoint.NemotronExplainEndpoint）：質問の段は 8 回目と同じ送り方（質問ごとの JSON スキーマ・1 回の上限 1,000 token）、
  選ぶ段は 1〜3 回目と同じ送り方（schemas/select_v0.3.schema.json・上限 6,144 token）。生成の設定・考える機能を切るのは同じ
- 流す組は 3 つ。この順に 1 回ずつ：synS（架空・目的の欄が無い人の形）→ synL（架空・二人とも目的がある）→ KAORU×PA（本題。
  入力は前に取った local/t88/input.json。鍵は要らない）
- 出力は local/t98/<組>/（synS・synL・kaoru_pa）。形は 1〜3 回目と同じ：outputs.json（文）・cards.json・record.json（数だけ）に、
  画面の条件の行と裏側の一覧の材料 behind.json（文。local/ だけ）を足す。組が終わるごとに書く（途中の組は何も書かない）
- サーバーが落ちた・返事をしない（呼び出しが失敗した）ときは、その組の答えを残さずに止まる（状態 error）。--resume は、終わった組を
  飛ばし、途中の組をはじめから流す（終わった組は流し直さない）。同じ組で 2 回続けて止まったら、--resume をくり返さずに Claude に伝える
- 流す前に止める確かめ（--check も同じ。AI には何も聞かない）
  - 入力 local/t88/input.json があり、二人の入力が入っている
  - 架空の組のもとのファイル（data/explanation_bench/synthetic_v1.json）の sha256
  - サーバー：返事・モデルのファイル・起動に主メモリの設定があるか（docker inspect）
  - 8 回目（local/t97/r4/record.json）と同じ AI・同じ設定か：モデル・入れ物・起動の設定・主メモリの設定・生成の設定・送る設定・
    質問のファイル・規則の版・チャットの型とサーバー（8 回目の記録は書き換えない）
  - local/t97/score_r4.json の結果が「届いた」（r4 の組のファイルは開かない・数え直さない）
- 画面（PowerShell）に出すのは数と状態だけ（文は出さない）
使い方:  py run_t98.py --check   （確かめだけ）
         py run_t98.py           （流す。1 回だけ）
         py run_t98.py --resume  （途中で止まったときだけ）
         --url http://127.0.0.1:8080 で口を替えられる
次に py render_t98.py で画面を作る"""
import hashlib
import json
import os
import shutil
import sys
import time
from collections import Counter

from t88_common import CONFIG, ROOT, die, load_config, load_env, pipeline_path, say
from t88_endpoint import NemotronExplainEndpoint

import run_t93 as T93
import run_t96 as T96
from run_t94 import _append, _jsonl, _now, _show, gpu_sample
from run_t95 import container_args, decoding, mem_sample, memory_flags_ok

pipeline_path()
import explain_queue as Q  # noqa: E402
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import card as CD  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402

EXPERIMENT = "t98-nemotron-9b-ja-pc-kaoru-pa"
LOCAL = os.path.join(ROOT, "local")
KAORU_PA = "kaoru_pa"
PAIRS = ("synS", "synL", KAORU_PA)                   # この順に 1 回ずつ（指示書98 §1-1 の 3）
LABEL = {"synS": "架空 synS", "synL": "架空 synL", KAORU_PA: "KAORU×PA"}
T97_RUN = ("t97", "r4")                              # 8 回目の記録（読むだけ。書き換えない）
PAIR_FILES = ("outputs.json", "cards.json", "record.json", "behind.json")
MINUTES = 10
SERVER_DOWN = ("サーバーが返事をしませんでした。start_server.py --t95 で起動し直し、py run_t98.py --resume で続けてください"
               "（この組の答えは残していません。終わった組は流し直さず、この組をはじめから流します）")
TWICE = "続きから流しても、同じ組で 2 回続けて止まったら、--resume をくり返さずに、この画面を Claude に伝えてください"
N3_ASK = (QS.YES, QS.UNK)                            # 条件の行を出す求め（N3 が「はい」「わからない」）


class ServerDown(BaseException):
    """推論先の呼び出しが失敗した（サーバーが落ちた・返事をしない）。runner は 1 回の失敗を Exception として拾って空の答えにするので、
    BaseException にして組の流れごと止める（その組の答えは残さない）。"""

    def __init__(self, error):
        super().__init__(error)
        self.error = error


def load_t98(env):
    """8 回目と同じモデル・入れ物・起動の設定（主メモリの設定は [t95] のまま）・生成の設定に、explain-v14 の流れの設定を足す。
    generation の max_tokens は質問の段の上限（8 回目と同じ 1,000）。選ぶ段の上限は select の max_tokens（1〜3 回目と同じ 6,144）。"""
    cfg = load_config(env)
    t = cfg["t98"]
    q = RT.load(version=t["questions_version"], env={})
    if RT.questions(q) != QS.RULES_V97:
        die("規則 q95-v3 の版ではありません")
    if RT.question_reasoning_effort(q):
        die("考える深さを替える版は使いません（考える機能を切っている）")
    if RT.label_batch(q) or tuple(RT.cells(q)) != ("A",):
        die("質問の方式の版ではありません（候補 A だけ・小分けなし）")
    cfg["experiment"]["version"] = t["questions_version"]
    cfg["prompts"] = {"label_sha256": q["prompts"]["label_sha256"], "select_sha256": q["prompts"]["select_sha256"]}
    cfg["pipeline"] = {"cells": tuple(RT.cells(q)), "questions": RT.questions(q), "strip_label_words": RT.strip_label_words(q),
                       "bound_for_no_purpose": RT.bound_for_no_purpose(q), "guards": RT.guards(q)}
    cfg["questions_config"] = {"path": RT.VERSIONS[t["questions_version"]], "sha256": q.get("_path_sha256"),
                               "record": {**RT.version_record(q, "local_http")["questions"], "max_tokens": int(t["question_max_tokens"])}}
    cfg["generation"] = {**cfg["generation"], "max_tokens": int(t["question_max_tokens"])}
    path = os.path.join(os.path.dirname(CONFIG), cfg["grammar"]["select"])
    raw = open(path, "rb").read()
    cfg["select"] = {"max_tokens": int(t["select_max_tokens"]), "file": cfg["grammar"]["select"], "schema": json.loads(raw.decode("utf-8")),
                     "sha256": hashlib.sha256(raw).hexdigest(), "prompt_sha256": q["prompts"]["select_sha256"]}
    cfg["server_extra"] = [str(x) for x in cfg["t95"]["server_extra"]]
    return cfg


def out_root(cfg=None):
    return os.path.join(LOCAL, *(cfg or {"t98": {"out": "t98"}})["t98"]["out"].split("/"))


def pair_dir(name, cfg=None):
    return os.path.join(out_root(cfg), name)


def input_path():
    return os.path.join(LOCAL, "t88", "input.json")


def t97_record():
    return os.path.join(LOCAL, *T97_RUN, "record.json")


def t97_score():
    return os.path.join(LOCAL, "t97", "score_r4.json")


def gen_of(cfg):
    """カードの generation（モデル・版・送る設定）。"""
    m = cfg["model"]
    return {"model": f"{m['official']}/{m['file']}", "revision": m["revision"],
            "decoding": {**decoding(cfg), "max_tokens_select": int(cfg["select"]["max_tokens"])}}


# ── 入力と組 ───────────────────────────────────────────────────────────────────────
def read_input():
    """KAORU×PA の入力の確かめ。返り値: (spec の材料 か None, [(名前, 合っているか, 説明)])。文は出さない。"""
    path = input_path()
    if not os.path.exists(path):
        return None, [("入力", False, f"{T96.rel(path)} がありません（前に fetch_input.py で取ったもの）")]
    raw = open(path, "rb").read()
    try:
        inp = json.loads(raw.decode("utf-8"))
        a, b = inp["order"]
        x, y = Q.ordered(a, b)
        px, py = inp["people"][x]["input"], inp["people"][y]["input"]
    except (UnicodeDecodeError, ValueError, KeyError, TypeError) as e:
        return None, [("入力", False, f"{T96.rel(path)} の形が違います（{type(e).__name__}）")]
    ok = bool(px) and bool(py) and isinstance(px, dict) and isinstance(py, dict)
    rows = [("入力", ok, f"{T96.rel(path)}・二人の入力 {'あり' if ok else 'どちらかが無い'}・sha256 {hashlib.sha256(raw).hexdigest()[:12]}…")]
    if not ok:
        return None, rows
    names = (inp["people"][x].get("name") or "", inp["people"][y].get("name") or "")
    return {"a": px, "b": py, "names": names, "order": [x, y], "input_sha256": hashlib.sha256(raw).hexdigest()}, rows


def fictional_source(cfg):
    t = cfg["t98"]
    raw = open(os.path.join(ROOT, t["source"]), "rb").read()
    sha = hashlib.sha256(raw).hexdigest()
    return sha, [("架空の組のもとのファイル", sha == t["source_sha256"], f"{t['source']}・sha256 {sha[:12]}…（決めた値 {t['source_sha256'][:12]}…）")]


def specs(cfg, inp, src_sha):
    """流す 3 組（この順）。"""
    gen = gen_of(cfg)
    out = []
    by_id = SY.all_pairs()
    for pid in cfg["t98"]["fictional"]:
        s = dict(by_id[pid])
        s.update(input_sha256=src_sha, order=["A", "B"], generation=gen, names=list(s.get("names") or ["", ""]))
        out.append(s)
    nx, ny = inp["names"]
    out.append({"id": KAORU_PA, "a": inp["a"], "b": inp["b"], "names": [n for n in (nx, ny) if n], "order": inp["order"],
                "input_sha256": inp["input_sha256"], "people": {"A": {"name": nx, "tag": XSV.tag(inp["a"])}, "B": {"name": ny, "tag": XSV.tag(inp["b"])}},
                "generation": gen, "display_names": [nx, ny]})
    return out


def max_calls(spec):
    """この組の呼び出しの最大（求め＋組（否定の句だけの求めの組を除く）＋選ぶ段 2 回）。機械だけで数える。"""
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    cands, _info, lp = PR.label_candidates(atoms, ("A",), ())
    n = 0
    for d, _n, x, _y in PR.LABEL_DIRS:
        keep, drop = QS.need_atoms(atoms, x, F)
        dropped = {a["id"] for a in drop}
        n += len(keep) + sum(1 for c in lp[d] if cands[c]["left"] not in dropped)
    return n + len(PR.SELECT_DIRS)


def names_of(spec):
    return list(spec.get("display_names") or spec.get("names") or ["", ""])


# ── 8 回目と比べる・関門 ──────────────────────────────────────────────────────────────
def compare_t97(cfg, pr, rec97):
    rows = T96.compare_t95(cfg, pr, rec97, was="8 回目")
    rows.insert(7, ("規則の版", cfg["pipeline"]["questions"] == rec97.get("rules"),
                    "同じ" if cfg["pipeline"]["questions"] == rec97.get("rules") else f"違う（8 回目 {rec97.get('rules')}・今 {cfg['pipeline']['questions']}）"))
    return rows


def score_ok():
    """8 回目の採点の記録（local/t97/score_r4.json）が「届いた」か。r4 の組のファイルは開かない（数え直さない）。"""
    path = t97_score()
    if not os.path.exists(path):
        return False, f"{T96.rel(path)} がありません（8 回目の採点の記録）"
    try:
        sc = json.load(open(path, encoding="utf-8"))
    except (ValueError, OSError) as e:
        return False, f"{T96.rel(path)} が読めません（{type(e).__name__}）"
    if sc.get("rules_version") != QS.RULES_V97:
        return False, f"8 回目の採点の規則の版が q95-v3 ではありません（{sc.get('rules_version')}）"
    if sc.get("result") != "届いた":
        return False, f"8 回目の採点の結果が「届いた」ではありません（{sc.get('result')}）"
    return True, "8 回目（r4）の採点の結果は「届いた」"


def key(cfg, props, src_sha, input_sha):
    """この回の版の鍵（モデル・エンジン・起動の設定と主メモリの設定・生成・質問・選ぶ段・流れ・チャットの型・入力）。置き場所と口は入れない。"""
    m, e = cfg["model"], cfg["engine"]
    mat = {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
           "engine": {k: e[k] for k in ("name", "commit", "build", "image")},
           "server": {k: v for k, v in cfg["server"].items() if k != "n_gpu_layers"}, "server_extra": cfg["server_extra"],
           "generation": cfg["generation"], "questions": cfg["questions_config"]["record"],
           "select": {k: cfg["select"][k] for k in ("max_tokens", "sha256", "prompt_sha256")}, "pipeline": cfg["pipeline"],
           "pairs": list(PAIRS), "fictional_sha256": src_sha, "input_sha256": input_sha, "chat_template_sha256": props.get("chat_template_sha256")}
    return "t98:" + hashlib.sha256(json.dumps(mat, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


# ── 1 組を流す ────────────────────────────────────────────────────────────────────
class Recorder:
    """推論先の前に置く記録係：呼び出しごとに数（段・秒・token・止まり方・GPU）を run_calls.jsonl に足し、画面に 1 行出す。
    呼び出しが失敗したら ServerDown で止める（その組の答えは残さない）。送る中身は推論先のまま（変えない）。"""

    def __init__(self, ep, pair, seg, path, every, n0=0):
        self.ep, self.pair, self.seg, self.path, self.every, self.n = ep, pair, seg, path, every, n0
        self.in_pair = 0

    def complete(self, prompt, max_tokens, schema=None, effort=None):
        if effort is not None:
            raise ValueError("考える深さは送らない（考える機能を切っている）")
        self.n += 1
        self.in_pair += 1
        t0, err, r = time.time(), None, None
        try:
            r = self.ep.complete(prompt, max_tokens) if schema is None else self.ep.complete(prompt, max_tokens, schema=schema)
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
        tm = (r or {}).get("timings") or {}
        g = gpu_sample()
        mem = mem_sample() if (self.n - 1) % self.every == 0 else None
        stage = "question" if schema is not None else "select"
        row = {"n": self.n, "pair": self.pair, "segment": self.seg, "stage": stage, "schema": (schema or {}).get("name") or "select",
               "max_tokens": max_tokens, "seconds": round(time.time() - t0, 3), "finish_reason": (r or {}).get("finish_reason"),
               "prompt_n": tm.get("prompt_n"), "predicted_n": tm.get("predicted_n"), "prompt_ms": tm.get("prompt_ms"),
               "predicted_ms": tm.get("predicted_ms"), "error": err, "gpu": g, "mem": mem}
        _append(self.path, row)
        say(f"  {self.n}（{LABEL[self.pair]} {self.in_pair}）{stage}: {round(row['seconds'], 1)} 秒・入力 {row['prompt_n']}・出力 {row['predicted_n']} token・"
            f"止まり方 {row['finish_reason']}・誤り {err or 'なし'}・GPU {g.get('temp_c')}℃ {g.get('sm_mhz')} MHz {g.get('mem_used_mib')} MiB"
            + (f"・入れ物の主メモリ {mem.get('mem_usage') or '取れない'}" if mem is not None else ""))
        if err:
            raise ServerDown(err)
        return r


def run_spec(ep, cfg, spec, origin):
    """1 組を explain-v14 の設定のまま流す。返り値: (outputs, record)。"""
    p = cfg["pipeline"]
    return RN.run_pair(spec, ep, direction_parallel=False, max_tokens=int(cfg["select"]["max_tokens"]), origin=origin, clock=time.time,
                       cells=p["cells"], label_sha=cfg["prompts"]["label_sha256"], select_sha=cfg["prompts"]["select_sha256"],
                       bound_for_no_purpose=p["bound_for_no_purpose"], strip_label_words=p["strip_label_words"], guards=p["guards"],
                       questions=p["questions"], question_max_tokens=int(cfg["generation"]["max_tokens"]))


def behind(spec, rec):
    """画面の条件の行と裏側の一覧の材料（文。local/ だけ）：向きごとに、求め（N3 の答え）と組（札・理由・決まり・条件の印・
    選ぶ段に渡したか）。部品の元の一文と見る部分、見る人ごとのカードの参照を付ける。"""
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    A = {a["id"]: a for a in atoms}

    def where(aid):
        a = A[aid]
        u = QS.unit(a, F)
        return {"field": a["field"], "who": a["who"], "part": a["text"], "sentence": u["sentence"],
                "ref": {w: CD.card_ref(a["field"], w) for w in ("A", "B")}}
    dirs = []
    for pid, _dname, x, y in PR.LABEL_DIRS:
        q = (rec.get("questions") or {}).get(pid) or {}
        needs = []
        n3 = {}
        for nd in q.get("needs") or []:
            n3[nd["atom"]] = (nd.get("answers") or {}).get("N3")
            needs.append({"atom": nd["atom"], **where(nd["atom"]), "n3": n3[nd["atom"]], "kind": nd.get("kind"), "fail": nd.get("fail")})
        dropped = [a for a in QS.need_atoms(atoms, x, F)[1]]
        needs += [{"atom": a["id"], **where(a["id"]), "n3": None, "kind": None, "fail": None, "negation_only": True} for a in dropped]
        pairs = []
        for pr in q.get("pairs") or []:
            rules = sorted({r for v in (pr.get("ruled") or {}).values() for r in v.get("rules") or []})
            pairs.append({"cand": pr["cand"], "need": pr["need"], "offer": where(pr["offer"]), "n3": n3.get(pr["need"]),
                          "label": pr.get("label"), "label_model": pr.get("label_model"), "reason": pr.get("reason"),
                          "rules": rules, "condition_flag": pr.get("condition_flag"), "cond_clash": bool(pr.get("cond_clash")),
                          "not_passed": pr.get("not_passed"), "asked": bool(pr.get("asked")), "fail": pr.get("fail")})
        dirs.append({"dir": pid, "need_who": x, "offer_who": y, "ok": q.get("ok"), "needs": needs, "pairs": pairs})
    return {"pair": spec["id"], "dirs": dirs}


def json_ok(text):
    return CD.parse_or_none(text or "") is not None


def numbers(spec, out, rec, cards, names):
    """組の記録（数・状態だけ）。"""
    from run_t88 import summary
    import t88_record as TR
    qc = rec["counts"].get("questions") or {}
    reqs = rec["requests"]
    st = {}
    for q in reqs:
        k = "question" if q["stage"] == "label" else q["stage"]
        s = st.setdefault(k, {"requests": 0, "seconds": 0.0, "prompt_n": 0, "predicted_n": 0, "length": 0})
        tm = q.get("timings") or {}
        s["requests"] += 1
        s["seconds"] = round(s["seconds"] + (q.get("t_end") or 0) - (q.get("t_send") or 0), 1)
        s["prompt_n"] += int(tm.get("prompt_n") or 0)
        s["predicted_n"] += int(tm.get("predicted_n") or 0)
        s["length"] += int(q.get("finish_reason") == "length")
    st["machine"] = dict(rec.get("machine") or {})
    flags = {"model": Counter(), "final": Counter()}
    for key, c in (("model", qc.get("condition_flags_model") or {}), ("final", qc.get("condition_flags") or {})):
        for per in c.values():
            flags[key].update(per)
    n3 = Counter()
    for d in (rec.get("questions") or {}).values():
        for nd in d.get("needs") or []:
            n3[(nd.get("answers") or {}).get("N3") or ("形の失敗" if nd.get("fail") else "なし")] += 1
    sel = {pid: json_ok((out["select"].get(pid) or {}).get("text")) for pid in RN.SELECT_IDS}
    return {"stages": st, "form_fail": {"questions": qc.get("form_fail_by") or {}, "sent": sum(d.get("sent", 0) for d in (rec.get("questions") or {}).values()),
                                        "directions_ok": qc.get("directions_ok") or {}, "select_json_ok": sel,
                                        "select_skipped": [pid for pid in RN.SELECT_IDS if (out["select"].get(pid) or {}).get("skipped")]},
            "labels_model": qc.get("labels_model") or {}, "labels": qc.get("labels") or {},
            "labels_model_norules": (qc.get("q96") or {}).get("labels_model_norules") or {},
            "ruled": (qc.get("q96") or {}).get("ruled") or {}, "table_fix_model": (qc.get("q96") or {}).get("table_fix_model"),
            "guards": TR.guards_total(rec), "condition_flags_model": dict(sorted(flags["model"].items())),
            "condition_flags": dict(sorted(flags["final"].items())), "condition_held": qc.get("condition_held") or {},
            "cond_clash": qc.get("cond_clash"), "n3": dict(sorted(n3.items())), "summary": summary(cards, names),
            "adopted": TR.adopted(cards), "select_pairs": rec["counts"].get("select_pairs"), "chosen": rec["counts"].get("chosen"),
            "form_fixes": rec["counts"].get("form_fixes")}


def write_pair(folder, spec, out, rec, cfg, base_rec, names):
    """組が終わったら、4 つのファイルを書く（いったん .tmp に書いてから置き換える。途中で止まっても半分のフォルダを残さない）。"""
    cards = {"A": out["cards"]["A"], "B": out["cards"]["B"]}
    nums = numbers(spec, out, rec, cards, names)
    record = {"experiment": EXPERIMENT, "version": "t98", "pair": spec["id"], "state": "done", "version_key": base_rec["version_key"],
              "questions_version": cfg["experiment"]["version"], "rules": cfg["pipeline"]["questions"],
              "max_calls": max_calls(spec), "calls": len(rec["requests"]), "record": rec, **nums,
              "versions": {"pipeline": cfg["pipeline"], "prompts": cfg["prompts"], "generation": spec["generation"]["decoding"],
                           "select_schema": {"file": cfg["select"]["file"], "sha256": cfg["select"]["sha256"]},
                           "input_sha256": spec["input_sha256"], "code_commit": T93._git_commit()}}
    tmp = folder + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    T93._dump(os.path.join(tmp, "outputs.json"), out)
    T93._dump(os.path.join(tmp, "cards.json"), {"order": spec["order"], "names": {"A": names[0], "B": names[1]}, "cards": cards})
    T93._dump(os.path.join(tmp, "behind.json"), {**behind(spec, rec), "names": {"A": names[0], "B": names[1]}})
    T93._dump(os.path.join(tmp, "record.json"), record)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(tmp, folder)
    return record


def report(label, r):
    """1 組の数と状態（文は出さない）。"""
    s = r["stages"]
    qs, ss, m = s.get("question") or {}, s.get("select") or {}, s.get("machine") or {}
    say(f"[{label}] できました（呼び出し {r['calls']}・最大 {r['max_calls']}）。数と状態:")
    say(f"  段ごとの時間：質問 {qs.get('requests', 0)} 回 {qs.get('seconds', 0)} 秒（入力 {qs.get('prompt_n', 0)}・出力 {qs.get('predicted_n', 0)} token）・"
        f"選ぶ段 {ss.get('requests', 0)} 回 {ss.get('seconds', 0)} 秒（入力 {ss.get('prompt_n', 0)}・出力 {ss.get('predicted_n', 0)} token）・"
        f"機械 {json.dumps(m, ensure_ascii=False)}")
    f = r["form_fail"]
    say(f"  形の失敗：質問 {sum(f['questions'].values())}/{f['sent']} {json.dumps(f['questions'], ensure_ascii=False)}・向き {json.dumps(f['directions_ok'], ensure_ascii=False)}・"
        f"上限で止まった 質問 {qs.get('length', 0)}・選ぶ段 {ss.get('length', 0)}・選ぶ段の JSON {json.dumps(f['select_json_ok'], ensure_ascii=False)}"
        + (f"・送らなかった選ぶ段 {'・'.join(f['select_skipped'])}" if f["select_skipped"] else ""))
    say(f"  札（機械の決まりを入れた札） {json.dumps(r['labels_model'], ensure_ascii=False)}・（語句の確かめの後） {json.dumps(r['labels'], ensure_ascii=False)}")
    say(f"  機械の決まりで変えた答え {json.dumps(r['ruled'], ensure_ascii=False)}・判定表の直し {r['table_fix_model']}")
    g = r["guards"] or {}
    say(f"  確かめ C1〜C4 で落ちた：C1 {g.get('c1', 0)}・C2 {g.get('c2', 0)}・C4（ラベルの後）{g.get('c4_labels', 0)}・C4（要素）{g.get('c4_elements', 0)}・"
        f"① を落とした目的 {g.get('dropped', 0)}（C3 は記録だけ {g.get('c3_words', 0)}）")
    say(f"  条件の印（確かめの後） {json.dumps(r['condition_flags'], ensure_ascii=False)}・機械の条件の確かめ {r['cond_clash']}・"
        f"選ぶ段に渡さなかった {json.dumps(r['condition_held'], ensure_ascii=False)}")
    say(f"  求めの N3 {json.dumps(r['n3'], ensure_ascii=False)}（「はい」「わからない」の求めの組に、画面で条件の行を出す）")
    for who, sm in r["summary"].items():
        say(f"  カード {who}: 出せる {sm['showable']}・機械の確かめで落ちた所 {sm['check_problems']}")
        for q in sm["purposes"]:
            say(f"    {'本体' if q['side'] == 'purposes' else '逆の向き'} {q['kind']} {q['status']}: ① {'出た' if q['shown'] else '出ない'}"
                f"（{q['meaning_sentences']} 文）・組 {q['elements']}・ラベルの語 {q['label_words']}")


def done_pairs(cfg):
    out = {}
    for name in PAIRS:
        p = os.path.join(pair_dir(name, cfg), "record.json")
        if os.path.exists(p):
            try:
                out[name] = json.load(open(p, encoding="utf-8")).get("state") == "done"
            except ValueError:
                out[name] = False
    return {k for k, v in out.items() if v}


def main(argv=None):
    from run_t88 import gpu_info, props
    argv = sys.argv[1:] if argv is None else argv
    check_only, resume = "--check" in argv, "--resume" in argv
    if check_only and resume:
        die("--check と --resume は一緒に使いません")
    bad = [a for a in argv if a.startswith("--") and a not in ("--check", "--resume", "--url")]
    if bad:
        die(f"知らない引数 {' '.join(bad)}（--check・--resume・--url だけ）")
    env = load_env()
    cfg = load_t98(env)
    base = (argv[argv.index("--url") + 1] if "--url" in argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    root = out_root(cfg)
    rpath = os.path.join(root, "record.json")
    rec = json.load(open(rpath, encoding="utf-8")) if os.path.exists(rpath) else None
    done = done_pairs(cfg)

    say("1. 入力と組（文は出しません）")
    inp, irows = read_input()
    src_sha, frows = fictional_source(cfg)
    rows = irows + frows
    sp = specs(cfg, inp, src_sha) if inp and all(r[1] for r in frows) else []
    want = {"synS": cfg["t98"]["max_calls"]["synS"], "synL": cfg["t98"]["max_calls"]["synL"], KAORU_PA: cfg["t98"]["max_calls"][KAORU_PA]}
    note = None
    for s in sp:
        n = max_calls(s)
        if s["id"] == KAORU_PA:                      # 見込みと違っても止めない（入力は前に取ったもの。数だけ並べる）
            note = f"  参考   {LABEL[s['id']]} の呼び出しの最大：{n}（指示書の見込み {want[s['id']]}・{'同じ' if n == want[s['id']] else '違う'}）"
        else:
            rows.append((f"{LABEL[s['id']]} の呼び出しの最大", n == want[s["id"]], f"{n}（決めた数 {want[s['id']]}）"))
    _show(rows)
    if note:
        say(note)
    say("2. サーバー（AI には何も聞きません）")
    ep = NemotronExplainEndpoint(base, cfg, cfg["select"])
    healthy = ep.healthy()
    pr = props(base) if healthy else {}
    flags_ok, flags_note = memory_flags_ok(container_args(), cfg["server_extra"])
    srows = [("返事", healthy, "ある" if healthy else "ありません（start_server.py --t95 で起動し、check_server.py --t95 で確かめてから）")]
    if healthy:
        srows.append(("モデルのファイル", pr.get("model_path") == cfg["model"]["file"], pr.get("model_path") or "分からない"))
    srows.append(("主メモリの設定", flags_ok, flags_note + ("" if flags_ok else "（start_server.py --t95 で起動し直す）")))
    _show(srows)
    say("3. 8 回目（指示書97）と同じ AI・同じ設定か（local/t97/r4/record.json と比べる。8 回目の記録は書き換えない）")
    p97 = t97_record()
    rec97 = json.load(open(p97, encoding="utf-8")) if os.path.exists(p97) else None
    if rec97 is None:
        trows = [("8 回目の記録", False, f"{T96.rel(p97)} がありません")]
    elif not healthy:
        trows = [("8 回目の記録", False, "サーバーが返事をしないので、チャットの型とサーバーを比べられません")]
    else:
        trows = compare_t97(cfg, pr, rec97)
    sok, snote = score_ok()
    trows.append(("8 回目の採点", sok, snote))
    _show(trows)
    say(f"4. 出力 {T96.rel(root)}：" + ("記録なし" if rec is None else f"記録あり（状態 {rec.get('state')}・終わった組 {'・'.join(LABEL[n] for n in PAIRS if n in done) or 'なし'}）"))
    if not all(r[1] for r in rows + srows + trows):
        die("合わない確かめがあります（AI には何も聞いていません。文は出していません）")
    if check_only:
        say(f"確かめはすべて合いました。組 {len(PAIRS)}（{'→'.join(LABEL[n] for n in PAIRS)}）。AI には何も聞いていません")
        if rec is None:
            say(f"次に py run_t98.py で流してください（1 回だけ・{MINUTES} 分前後の見込み）")
        elif rec.get("state") == "done":
            say("もう 3 組を流し終えています。次は py render_t98.py")
        else:
            say("途中で止まった記録があります。続きは py run_t98.py --resume")
        return 0
    vkey = key(cfg, pr, src_sha, inp["input_sha256"])
    if rec is not None and not resume:
        if rec.get("state") == "done":
            die(f"{T96.rel(root)} には、もう流し終えた記録があります（1 回だけ。やり直さない）")
        die(f"{T96.rel(root)} には、もう記録があります（1 回だけ。前の記録は消さない）。途中で止まったなら py run_t98.py --resume")
    if resume:
        if rec is None:
            die("続きから流す記録がありません（はじめは py run_t98.py）")
        if rec.get("state") == "done":
            die("もう 3 組を流し終えています（やり直さない）。次は py render_t98.py")
        if rec.get("version_key") != vkey:
            die("前の記録と版の鍵が違います（設定・サーバー・入力が変わった。続きから流せません。Claude に伝える）")
        origin = rec["origin"]
    else:
        os.makedirs(root, exist_ok=True)
        shutil.copyfile(CONFIG, os.path.join(root, "config.toml"))
        shutil.copyfile(cfg["questions_config"]["path"], os.path.join(root, "questions_config.toml"))
        origin = time.time()
        m, e = cfg["model"], cfg["engine"]
        rec = {"experiment": EXPERIMENT, "version": "t98", "version_key": vkey, "t97_version_key": rec97.get("version_key"),
               "same_as_t97": {n: ok for n, ok, _ in trows}, "questions_version": cfg["experiment"]["version"],
               "questions": cfg["questions_config"]["record"], "questions_config_sha256": cfg["questions_config"]["sha256"],
               "questions_prompt_sha256": cfg["prompts"]["label_sha256"], "select_prompt_sha256": cfg["prompts"]["select_sha256"],
               "select": {k: cfg["select"][k] for k in ("file", "sha256", "max_tokens")}, "rules": cfg["pipeline"]["questions"],
               "pipeline": cfg["pipeline"], "config_sha256": T93._sha(CONFIG),
               "versions": {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
                            "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": cfg["server"],
                            "server_extra": cfg["server_extra"], "container_args_has_extra": flags_ok, "server_props": pr,
                            "generation": cfg["generation"], "gpu": gpu_info(), "code_commit": T93._git_commit()},
               "decoding": decoding(cfg), "fictional_sha256": src_sha, "input_sha256": inp["input_sha256"], "pairs": list(PAIRS),
               "origin": origin, "state": "running", "resumes": 0, "segments": []}
    left = [s for s in sp if s["id"] not in done]
    seg = {"n": len(rec["segments"]) + 1, "kind": "resume" if resume else "start", "at": _now(), "t_start": round(time.time() - origin, 3),
           "code_commit": T93._git_commit(), "gpu_start": gpu_sample(), "mem_start": mem_sample(), "done_before": [n for n in PAIRS if n in done]}
    rec["segments"].append(seg)
    rec["resumes"] = sum(1 for s in rec["segments"] if s["kind"] == "resume")
    rec["state"] = "running"
    rec.pop("error", None)
    T93._dump(rpath, rec)
    for name in PAIRS:                               # 前に止まった組の書きかけ（.tmp）は消す（はじめから流す）
        shutil.rmtree(pair_dir(name, cfg) + ".tmp", ignore_errors=True)
    calls_path = os.path.join(root, "run_calls.jsonl")
    n0 = len(_jsonl(calls_path))
    if resume:
        say(f"続きから流します（{rec['resumes']} 回目の続き・終わった組 {'・'.join(LABEL[n] for n in PAIRS if n in done) or 'なし'}（流し直さない）・"
            f"残り {'→'.join(LABEL[s['id']] for s in left)}（途中の組ははじめから））")
    else:
        say(f"流します（{'→'.join(LABEL[s['id']] for s in left)}・質問 {cfg['experiment']['version']}（規則 {cfg['pipeline']['questions']}）・"
            f"質問の上限 {cfg['generation']['max_tokens']}・選ぶ段の上限 {cfg['select']['max_tokens']} token・{MINUTES} 分前後の見込み）。"
            "途中で止まったら py run_t98.py --resume")
    every = int(cfg["t98"].get("mem_every") or 10)
    current, down = None, None
    try:
        for s in left:
            current = s["id"]
            rr = Recorder(ep, current, seg["n"], calls_path, every, n0)
            seg.setdefault("pairs", []).append(current)
            out, prec = run_spec(rr, cfg, s, origin)
            n0 = rr.n
            r = write_pair(pair_dir(current, cfg), s, out, prec, cfg, rec, names_of(s))
            report(LABEL[current], r)
            current = None
        rec["state"] = "done"
    except ServerDown as ex:
        rec["state"], rec["error"] = "error", "server"
        seg["error"], seg["server_error"] = "server", {"pair": current, "error": ex.error}
        down = ex
    except BaseException as ex:  # noqa: BLE001 — 止まっても（Ctrl+C を含む）、そこまでの記録は残す
        rec["state"], rec["error"] = ("stopped" if isinstance(ex, KeyboardInterrupt) else "error"), type(ex).__name__
        seg["error"], seg["stopped_pair"] = rec["error"], current
        raise
    finally:
        seg["t_end"], seg["state"], seg["mem_end"] = round(time.time() - origin, 3), rec["state"], mem_sample()
        rec["done"] = [n for n in PAIRS if n in done_pairs(cfg)]
        rec["t_end"] = seg["t_end"]
        rec["active_seconds"] = round(sum(x["t_end"] - x["t_start"] for x in rec["segments"] if x.get("t_end") is not None), 3)
        T93._dump(rpath, rec)
        say(f"終わりました（状態 {rec['state']}・終わった組 {'・'.join(LABEL[n] for n in rec['done']) or 'なし'}・"
            f"この区切り {round(seg['t_end'] - seg['t_start'], 1)} 秒）")
        if rec["state"] != "done" and down is None:
            say("続きは py run_t98.py --resume（終わった組は流し直しません）")
    if down is not None:
        say(SERVER_DOWN)
        prev = rec["segments"][-2] if len(rec["segments"]) >= 2 else {}
        if seg["kind"] == "resume" and (prev.get("server_error") or {}).get("pair") == current:
            rec["server_error_twice"] = current
            T93._dump(rpath, rec)
            say(f"{LABEL[current]} が、続きから流しても 2 回続けて止まりました。--resume をくり返さずに、この画面を Claude に伝えてください")
        else:
            say(TWICE)
        sys.exit(1)
    say("次に py render_t98.py で画面を作ってください（出来上がりは local/t98/index.html）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
