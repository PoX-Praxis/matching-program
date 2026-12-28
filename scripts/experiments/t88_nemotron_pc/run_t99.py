"""10 回目（指示書99【実験】）：段5 を小さくした explain-v15 で、PC の llama-server（Nemotron 9B）に 6 組を 1 回ずつ。本番を通さない・
本番に保存しない。本番の流れからは呼ばれない。KAORU×PA の入力・答え・画面は local/t99/ と KAORU の PC の中だけ。

- 流れは explain_pipeline.runner.run_pair を explain-v15 の設定のまま使う。段4（質問 v0.3・規則 q95-v3・候補 A・確かめ g89-v1・
  ラベルの語を消す）は explain-v14 と同じ。段5 は文を書く段（write.py・規則の版 w99-v1）：根拠の組は機械が目的ごとに 2 組まで選び、
  AI には 1 回に 1 組、選んだ組の二つの一文と見る部分だけを送る（答えは who・need の 2 欄だけの JSON スキーマ・1 回の上限 300 token）
- 推論先は 1 つ（t88_endpoint.NemotronWriteEndpoint）：質問の段は 8・9 回目と同じ送り方（上限 1,000）、書く段は同じ生成の設定で
  答えの形だけ書く段のスキーマ。選ぶ段は送らない
- 流す組は 6 つ。この順に 1 回ずつ：synS・synL（架空・9 回目の組）→ synM・synS10・synM_kyomei（架空・初めて流す組）→ KAORU×PA
  - 9 回目の 3 組（synS・synL・KAORU×PA）は、段4 の答えを local/t98/<組>/ からそのまま使い、段5 だけを AI に聞く（段4 は聞き直さない。
    サーバーにも送らない）。段4 の答えを順に返し、質問の形・呼び出しの番号・札が 9 回目の記録と同じかを確かめる（違えば止まる）。
    9 回目の記録は読むだけ（書き換えない）
  - 初めて流す架空の 3 組は、段4 から流す
- 出力は local/t99/<組>/。形は 9 回目と同じ（outputs.json・cards.json・record.json（数だけ）・behind.json（文。local/ だけ））。
  behind.json に、目的ごとの形 A・形 B の文と、形 A が外れた理由を足す。組が終わるごとに書く（途中の組は何も書かない）
- サーバーが落ちた・返事をしない（呼び出しが失敗した）ときは、その組の答えを残さずに止まる（状態 error）。--resume は、終わった組を
  飛ばし、途中の組をはじめから流す（終わった組は流し直さない）。同じ組で 2 回続けて止まったら、--resume をくり返さずに Claude に伝える
- 流す前に止める確かめ（--check も同じ。AI には何も聞かない）
  - 使う部品（fugashi・unidic-lite・jsonschema）が入っているか。無ければ入れる命令を出して止まる
  - 版 explain-v15 の段4 の設定が explain-v14 と同じか
  - 入力 local/t88/input.json があり、二人の入力が入っている。架空の組のもとのファイルの sha256
  - 9 回目（local/t98/）：流し終えている・3 組の答えがある・入力と架空の組の sha256 が今と同じ
  - サーバー：返事・モデルのファイル・起動に主メモリの設定があるか（docker inspect）
  - 9 回目（local/t98/record.json）と同じ AI・同じ設定か（9 回目が 8 回目と同じだったかも）。local/t97/score_r4.json が「届いた」
    （r4 の組のファイルは開かない・数え直さない）
- 画面（PowerShell）に出すのは数と状態だけ（文は出さない）
使い方:  py run_t99.py --check   （確かめだけ）
         py run_t99.py           （流す。1 回だけ）
         py run_t99.py --resume  （途中で止まったときだけ）
         --url http://127.0.0.1:8080 で口を替えられる
次に py render_t99.py で画面を作る"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from collections import Counter

from t88_common import CONFIG, ROOT, die, load_config, load_env, pipeline_path, say
from t88_endpoint import NemotronWriteEndpoint

import run_t93 as T93
import run_t96 as T96
import run_t98 as T98
from run_t94 import _append, _jsonl, _now, _show, gpu_sample
from run_t95 import container_args, decoding, mem_sample, memory_flags_ok

pipeline_path()
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import write as WR  # noqa: E402

EXPERIMENT = "t99-nemotron-9b-ja-pc-write"
LOCAL = os.path.join(ROOT, "local")
KAORU_PA = T98.KAORU_PA
REUSED = ("synS", "synL", KAORU_PA)                  # 9 回目の組：段4 の答えを使い、段5 だけを流す
NEW = ("synM", "synS10", "synM_kyomei")             # 初めて流す架空の組：段4 から流す
PAIRS = ("synS", "synL") + NEW + (KAORU_PA,)          # この順に 1 回ずつ（指示書99 §2 の 2）
FICTIONAL = ("synS", "synL") + NEW
LABEL = {**{p: f"架空 {p}" for p in FICTIONAL}, KAORU_PA: "KAORU×PA"}
STAGE4_SAME = ("label_sha256", "questions", "cells", "guards", "strip_label_words", "bound_for_no_purpose", "label_batch",
               "question_max_tokens", "question_reasoning_effort")
PACKAGES = (("fugashi", "fugashi"), ("unidic-lite", "unidic_lite"), ("jsonschema", "jsonschema"))
MINUTES = 8
SERVER_DOWN = ("サーバーが返事をしませんでした。start_server.py --t95 で起動し直し、py run_t99.py --resume で続けてください"
               "（この組の答えは残していません。終わった組は流し直さず、この組をはじめから流します）")
TWICE = T98.TWICE
REPLAY_NG = ("9 回目の段4 の答えと合いませんでした（AI には聞き直していません。この組の答えは残していません）。"
             "--resume をくり返さずに、この画面を Claude に伝えてください")
ServerDown = T98.ServerDown


class ReplayMismatch(BaseException):
    """9 回目の段4 の答えを返しているあいだに、質問の並び・形・札が 9 回目の記録と合わなくなった。runner が拾わないように
    BaseException にして、組の流れごと止める（その組の答えは残さない）。"""

    def __init__(self, why):
        super().__init__(why)
        self.why = why


# ── 設定 ─────────────────────────────────────────────────────────────────────────
def stage4(cfg):
    """版の段4 の設定（explain-v14 と比べる）。"""
    return {"label_sha256": cfg["prompts"]["label_sha256"], "questions": RT.questions(cfg), "cells": list(RT.cells(cfg)),
            "guards": RT.guards(cfg), "strip_label_words": RT.strip_label_words(cfg), "bound_for_no_purpose": RT.bound_for_no_purpose(cfg),
            "label_batch": RT.label_batch(cfg), "question_max_tokens": RT.question_max_tokens(cfg),
            "question_reasoning_effort": RT.question_reasoning_effort(cfg),
            "record": RT.version_record(cfg, "local_http").get("questions")}


def stage4_rows(q):
    """explain-v15 の段4 の設定が explain-v14 と同じか（指示書99 §2 の 1）。"""
    a, b = stage4(q), stage4(RT.load(version="explain-v14", env={}))
    diff = [k for k in STAGE4_SAME + ("record",) if a[k] != b[k]]
    return [("段4 の設定（explain-v14 と比べる）", not diff, "同じ" if not diff else f"違う（{'・'.join(diff)}）"),
            ("文を書く段の規則の版", RT.write(q) == WR.WRITE_VERSION, f"{RT.write(q)}（1 回の上限 {RT.write_max_tokens(q)} token）")]


def load_t99(env):
    """8・9 回目と同じモデル・入れ物・起動の設定（主メモリの設定は [t95] のまま）・生成の設定に、explain-v15 の流れの設定を足す。
    generation の max_tokens は質問の段の上限（8・9 回目と同じ 1,000）。書く段の上限は版の設定（write_max_tokens・300）。"""
    cfg = load_config(env)
    t = cfg["t99"]
    q = RT.load(version=t["version"], env={})
    if RT.questions(q) != QS.RULES_V97 or RT.write(q) != WR.WRITE_VERSION:
        die("規則 q95-v3 と文を書く段 w99-v1 の版ではありません")
    if RT.question_reasoning_effort(q):
        die("考える深さを替える版は使いません（考える機能を切っている）")
    if RT.label_batch(q) or tuple(RT.cells(q)) != ("A",):
        die("質問の方式の版ではありません（候補 A だけ・小分けなし）")
    vr = RT.version_record(q, "local_http")
    cfg["experiment"]["version"] = t["version"]
    cfg["prompts"] = {"label_sha256": q["prompts"]["label_sha256"], "select_sha256": q["prompts"]["select_sha256"]}
    cfg["pipeline"] = {"cells": tuple(RT.cells(q)), "questions": RT.questions(q), "strip_label_words": RT.strip_label_words(q),
                       "bound_for_no_purpose": RT.bound_for_no_purpose(q), "guards": RT.guards(q), "write": RT.write(q),
                       "write_max_tokens": RT.write_max_tokens(q)}
    cfg["questions_config"] = {"path": RT.VERSIONS[t["version"]], "sha256": q.get("_path_sha256"),
                               "record": {**vr["questions"], "max_tokens": int(t["question_max_tokens"])}}
    cfg["write_config"] = dict(vr["write"])
    cfg["generation"] = {**cfg["generation"], "max_tokens": int(t["question_max_tokens"])}
    cfg["server_extra"] = [str(x) for x in cfg["t95"]["server_extra"]]
    cfg["stage4_rows"] = stage4_rows(q)
    cfg["t98"] = {**cfg["t98"], "source": t["source"], "source_sha256": t["source_sha256"]}   # 架空の組の確かめは 9 回目と同じファイル
    return cfg


def out_root(cfg=None):
    return os.path.join(LOCAL, *(cfg or {"t99": {"out": "t99"}})["t99"]["out"].split("/"))


def pair_dir(name, cfg=None):
    return os.path.join(out_root(cfg), name)


def t98_root(cfg=None):
    return os.path.join(LOCAL, *(cfg or {"t99": {"t98": "t98"}})["t99"]["t98"].split("/"))


def gen_of(cfg):
    m = cfg["model"]
    return {"model": f"{m['official']}/{m['file']}", "revision": m["revision"],
            "decoding": {**decoding(cfg), "max_tokens_write": int(cfg["pipeline"]["write_max_tokens"])}}


# ── 使う部品 ─────────────────────────────────────────────────────────────────────
def _pins():
    """requirements.txt の版（入れる命令に使う）。"""
    pins = {}
    for line in open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8"):
        m = re.match(r"\s*([A-Za-z0-9_.-]+)\s*([=<>!~].*?)?\s*(#.*)?$", line)
        if m and m.group(1).lower() in {p for p, _ in PACKAGES}:
            pins[m.group(1).lower()] = m.group(1) + (m.group(2) or "").strip()
    return pins


def packages(find=importlib.util.find_spec):
    """使う部品が入っているか。返り値: (入っていない部品の名前の一覧, 入れる命令 か None)。fugashi は辞書（unidic-lite）で読めるかも見る。"""
    missing = []
    for name, mod in PACKAGES:
        try:
            ok = find(mod) is not None
        except (ImportError, ValueError):
            ok = False
        if not ok:
            missing.append(name)
    if not missing and find is importlib.util.find_spec:
        try:
            import fugashi
            fugashi.Tagger()
        except Exception:  # noqa: BLE001
            missing += ["fugashi", "unidic-lite"]
    if not missing:
        return [], None
    pins = _pins()
    cmd = "py -3.11 -m pip install " + " ".join(f'"{pins.get(n, n)}"' for n, _ in PACKAGES if n in missing)
    return missing, cmd


# ── 組 ──────────────────────────────────────────────────────────────────────────
def specs(cfg, inp, src_sha):
    """流す 6 組（この順）。形は 9 回目（run_t98.specs）と同じ：架空の組は synthetic.all_pairs、KAORU×PA は前に取った入力。"""
    from explain_pipeline import synthetic as SY
    gen = gen_of(cfg)
    by_id = SY.all_pairs()
    out = []
    for pid in PAIRS:
        if pid == KAORU_PA:
            nx, ny = inp["names"]
            out.append({"id": KAORU_PA, "a": inp["a"], "b": inp["b"], "names": [n for n in (nx, ny) if n], "order": inp["order"],
                        "input_sha256": inp["input_sha256"],
                        "people": {"A": {"name": nx, "tag": XSV.tag(inp["a"])}, "B": {"name": ny, "tag": XSV.tag(inp["b"])}},
                        "generation": gen, "display_names": [nx, ny]})
            continue
        s = dict(by_id[pid])
        s.update(input_sha256=src_sha, order=["A", "B"], generation=gen, names=list(s.get("names") or ["", ""]))
        out.append(s)
    return out


def write_max(spec):
    """書く段の呼び出しの最大（向きごとに、目的の数 × 2 組）。機械だけで数える。"""
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    return sum(2 * len(PR.purposes(atoms, F, META, nw)) for _pid, nw, _ow, _ld in PR.SELECT_DIRS)


def max_calls(spec):
    """この組の呼び出しの最大（9 回目の組は書く段だけ。新しい組は質問＋書く段）。"""
    w = write_max(spec)
    return w if spec["id"] in REUSED else T98.max_calls(spec) - len(PR.SELECT_DIRS) + w


# ── 9 回目の段4 ──────────────────────────────────────────────────────────────────
def t98_rows(cfg, src_sha, inp_sha):
    """9 回目の出力：流し終えている・3 組の答えがある・入力と架空の組が今と同じ。返り値: (9 回目の記録 か None, 確かめの行)。"""
    root = t98_root(cfg)
    path = os.path.join(root, "record.json")
    if not os.path.exists(path):
        return None, [("9 回目の記録", False, f"{T96.rel(path)} がありません（9 回目の 3 組の段4 の答えを使います）")]
    try:
        rec = json.load(open(path, encoding="utf-8"))
    except (ValueError, OSError) as e:
        return None, [("9 回目の記録", False, f"{T96.rel(path)} が読めません（{type(e).__name__}）")]
    rows = [("9 回目の記録", rec.get("state") == "done", f"状態 {rec.get('state')}")]
    rows.append(("9 回目の架空の組のもと", rec.get("fictional_sha256") == src_sha, "今と同じ" if rec.get("fictional_sha256") == src_sha else "今と違う"))
    rows.append(("9 回目の入力", rec.get("input_sha256") == inp_sha, "今と同じ" if rec.get("input_sha256") == inp_sha else "今と違う"))
    for name in REUSED:
        d = os.path.join(root, name)
        ok, note = False, "ありません"
        try:
            r = json.load(open(os.path.join(d, "record.json"), encoding="utf-8"))
            o = json.load(open(os.path.join(d, "outputs.json"), encoding="utf-8"))
            n = sum(1 for q in r["record"]["requests"] if q["stage"] == "label")
            ok = (r.get("state") == "done" and r.get("version_key") == rec.get("version_key") and isinstance(o.get("label"), dict)
                  and all(q["id"] in o["label"] for q in r["record"]["requests"] if q["stage"] == "label") and n > 0)
            note = f"状態 {r.get('state')}・段4 の答え {n} 回" + ("" if ok else "（そろっていない）")
        except (OSError, ValueError, KeyError, TypeError) as e:
            note = f"読めません（{type(e).__name__}）"
        rows.append((f"9 回目の {LABEL[name]}", ok, note))
    return rec, rows


def compare_t98(cfg, pr, rec98):
    """9 回目と同じ AI・同じ設定か（run_t96.compare_t95 と同じ比べ方）。9 回目が 8 回目と同じだったかも見る。"""
    rows = T96.compare_t95(cfg, pr, rec98, was="9 回目")
    rows.insert(7, ("規則の版", cfg["pipeline"]["questions"] == rec98.get("rules"),
                    "同じ" if cfg["pipeline"]["questions"] == rec98.get("rules") else f"違う（9 回目 {rec98.get('rules')}・今 {cfg['pipeline']['questions']}）"))
    same = rec98.get("same_as_t97") or {}
    rows.append(("9 回目は 8 回目と同じだった", bool(same) and all(same.values()), "同じ" if same and all(same.values()) else "違う所がある"))
    return rows


class Replay98:
    """9 回目の段4 の答えを、9 回目の記録の順に返す（サーバーには送らない）。書く段（スキーマの名前 write）だけ、後ろの推論先へ送る。
    返すたびに、質問の形（スキーマの名前）と上限が 9 回目と同じかを確かめる。違えば ReplayMismatch で止まる。"""

    def __init__(self, folder, live):
        self.folder, self.live = folder, live
        self.saved_record = json.load(open(os.path.join(folder, "record.json"), encoding="utf-8"))
        outs = json.load(open(os.path.join(folder, "outputs.json"), encoding="utf-8"))
        self.answers = outs["label"]
        self.saved = [q for q in self.saved_record["record"]["requests"] if q["stage"] == "label"]
        self.i = 0

    def complete(self, prompt, max_tokens, schema=None, effort=None):
        if schema is not None and schema.get("name") == WR.SCHEMA_NAME:
            return self.live.complete(prompt, max_tokens, schema=schema)
        if schema is None or effort is not None:
            raise ReplayMismatch("段4 の質問ではない呼び出し")
        if self.i >= len(self.saved):
            raise ReplayMismatch("9 回目より質問が多い")
        q = self.saved[self.i]
        self.i += 1
        if (q.get("question") or {}).get("schema") != schema["name"]:
            raise ReplayMismatch(f"{self.i} 回目の質問の形が 9 回目と違う")
        if q.get("error"):
            raise ReplayMismatch(f"9 回目の {self.i} 回目の質問に誤りがある")
        a = self.answers[q["id"]]
        t = time.time()
        return {"text": a.get("text"), "reasoning": a.get("reasoning"), "finish_reason": q.get("finish_reason"),
                "usage": {"prompt_tokens": q.get("prompt_tokens"), "completion_tokens": q.get("completion_tokens")}, "timings": None,
                "t_send": t, "t_first": t, "t_first_content": t, "t_end": t}

    def verify(self, rec):
        """流した後：9 回目の質問をすべて使い、呼び出しの番号の並びと、求めの答え・組の札が 9 回目と同じか。違えば ReplayMismatch。"""
        if self.i != len(self.saved):
            raise ReplayMismatch("9 回目より質問が少ない")
        ids = [q["id"] for q in rec["requests"] if q["stage"] == "label"]
        if ids != [q["id"] for q in self.saved]:
            raise ReplayMismatch("質問の並びが 9 回目と違う")
        old = self.saved_record["record"].get("questions") or {}
        new = rec.get("questions") or {}
        if sorted(old) != sorted(new):
            raise ReplayMismatch("向きが 9 回目と違う")
        for pid in old:
            a = [(n["atom"], n.get("answers"), n.get("fail")) for n in old[pid]["needs"]]
            b = [(n["atom"], n.get("answers"), n.get("fail")) for n in new[pid]["needs"]]
            pa = [(p["cand"], p.get("label_model"), p.get("label"), p.get("condition_flag")) for p in old[pid]["pairs"]]
            pb = [(p["cand"], p.get("label_model"), p.get("label"), p.get("condition_flag")) for p in new[pid]["pairs"]]
            if a != b or pa != pb:
                raise ReplayMismatch("求めの答えか組の札が 9 回目と違う")
        for q in rec["requests"]:
            if q["stage"] == "label":
                q["stage"] = "label_replayed"
        return len(ids)


# ── 1 組を流す ────────────────────────────────────────────────────────────────────
class Recorder(T98.Recorder):
    """9 回目と同じ記録係。段の名前だけ足す（書く段は write）。"""

    def complete(self, prompt, max_tokens, schema=None, effort=None):
        if effort is not None:
            raise ValueError("考える深さは送らない（考える機能を切っている）")
        self.n += 1
        self.in_pair += 1
        t0, err, r = time.time(), None, None
        try:
            r = self.ep.complete(prompt, max_tokens, schema=schema)
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
        tm = (r or {}).get("timings") or {}
        g = gpu_sample()
        mem = mem_sample() if (self.n - 1) % self.every == 0 else None
        stage = "write" if (schema or {}).get("name") == WR.SCHEMA_NAME else "question"
        row = {"n": self.n, "pair": self.pair, "segment": self.seg, "stage": stage, "schema": (schema or {}).get("name"),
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
    """1 組を explain-v15 の設定のまま流す。返り値: (outputs, record)。"""
    p = cfg["pipeline"]
    return RN.run_pair(spec, ep, direction_parallel=False, max_tokens=int(cfg["generation"]["max_tokens"]), origin=origin, clock=time.time,
                       cells=p["cells"], label_sha=cfg["prompts"]["label_sha256"], select_sha=cfg["prompts"]["select_sha256"],
                       bound_for_no_purpose=p["bound_for_no_purpose"], strip_label_words=p["strip_label_words"], guards=p["guards"],
                       questions=p["questions"], question_max_tokens=int(cfg["generation"]["max_tokens"]),
                       write=p["write"], write_max_tokens=int(p["write_max_tokens"]))


def run_one(ep, cfg, spec, origin, folder98=None):
    """1 組。9 回目の組（folder98 あり）は段4 を 9 回目の答えで返し、流した後に 9 回目と同じかを確かめる。返り値: (outputs, record, 返した数)。"""
    if folder98 is None:
        out, rec = run_spec(ep, cfg, spec, origin)
        return out, rec, 0
    rp = Replay98(folder98, ep)
    out, rec = run_spec(rp, cfg, spec, origin)
    n = rp.verify(rec)
    rec["replayed_from"] = {"folder": T96.rel(folder98), "version_key": rp.saved_record.get("version_key"), "questions": n}
    return out, rec, n


def behind(spec, rec, out):
    """9 回目の裏側の一覧の材料に、目的ごとの書く段の結果（形 A・形 B の文・外れた理由・使った形）を足す（文。local/ だけ）。"""
    b = T98.behind(spec, rec)
    b["write"] = {pid: [{"n": p["n"], "need_who": p["need_who"], "kind": p["kind"], "status": p["status"], "field": p["field"],
                         "chosen": [{k: c.get(k) for k in ("cand", "label", "basis", "used", "a", "a_fail", "a_read", "b", "b_fail", "sentence")}
                                    for c in p["chosen"]]}
                        for p in res] for pid, res in (out.get("write") or {}).items()}
    return b


def numbers(spec, out, rec, cards, names):
    """組の記録（数・状態だけ）。9 回目の数に、書く段の数を足す（選ぶ段の数は無い）。"""
    r = T98.numbers(spec, {**out, "select": {}}, rec, cards, names)
    for k in ("select_json_ok", "select_skipped"):
        r["form_fail"].pop(k, None)
    r["write"] = rec["counts"].get("write")
    r["replayed"] = (rec.get("replayed_from") or {}).get("questions", 0)
    return r


def write_pair(folder, spec, out, rec, cfg, base_rec, names):
    """組が終わったら、4 つのファイルを書く（いったん .tmp に書いてから置き換える。途中で止まっても半分のフォルダを残さない）。"""
    cards = {"A": out["cards"]["A"], "B": out["cards"]["B"]}
    nums = numbers(spec, out, rec, cards, names)
    record = {"experiment": EXPERIMENT, "version": "t99", "pair": spec["id"], "state": "done", "version_key": base_rec["version_key"],
              "questions_version": cfg["experiment"]["version"], "rules": cfg["pipeline"]["questions"], "write_rules": cfg["pipeline"]["write"],
              "stage4": "9 回目の答え" if spec["id"] in REUSED else "流した", "max_calls": max_calls(spec),
              "calls": sum(1 for q in rec["requests"] if q["stage"] != "label_replayed"), "record": rec, **nums,
              "versions": {"pipeline": cfg["pipeline"], "prompts": cfg["prompts"], "write": cfg["write_config"],
                           "generation": spec["generation"]["decoding"], "input_sha256": spec["input_sha256"], "code_commit": T93._git_commit()}}
    tmp = folder + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    T93._dump(os.path.join(tmp, "outputs.json"), out)
    T93._dump(os.path.join(tmp, "cards.json"), {"order": spec["order"], "names": {"A": names[0], "B": names[1]}, "cards": cards})
    T93._dump(os.path.join(tmp, "behind.json"), {**behind(spec, rec, out), "names": {"A": names[0], "B": names[1]}})
    T93._dump(os.path.join(tmp, "record.json"), record)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(tmp, folder)
    return record


def _j(d):
    return json.dumps(d or {}, ensure_ascii=False)


def report(label, r):
    """1 組の数と状態（文は出さない）。"""
    s = r["stages"]
    qs, ws, m = s.get("question") or {}, s.get("write") or {}, s.get("machine") or {}
    w = r["write"] or {}
    say(f"[{label}] できました（AI への呼び出し {r['calls']}・最大 {r['max_calls']}・段4 {r['stage4']}"
        + (f"（9 回目の答え {r['replayed']} 回を使った）" if r["replayed"] else "") + "）。数と状態:")
    say("  時間：" + ("段4 は 9 回目の答え（AI に聞いていない）" if r["replayed"] else
                     f"段4 {qs.get('requests', 0)} 回 {qs.get('seconds', 0)} 秒（入力 {qs.get('prompt_n', 0)}・出力 {qs.get('predicted_n', 0)} token）") + "・"
        f"段5 {ws.get('requests', 0)} 回 {ws.get('seconds', 0)} 秒（入力 {ws.get('prompt_n', 0)}・出力 {ws.get('predicted_n', 0)} token・"
        f"上限で止まった {ws.get('length', 0)}）・機械 {_j({k: v for k, v in m.items() if not k.startswith('write_')})}")
    if not r["replayed"]:
        f = r["form_fail"]
        say(f"  段4 の形の失敗 {sum(f['questions'].values())}/{f['sent']} {_j(f['questions'])}・向き {_j(f['directions_ok'])}・上限で止まった {qs.get('length', 0)}")
    say(f"  札（機械の決まりを入れた札） {_j(r['labels_model'])}・（語句の確かめの後） {_j(r['labels'])}")
    say(f"  形 A：通った {w.get('form_a_ok', 0)}/{w.get('calls', 0)}・外れた理由 {_j(w.get('form_a_fail'))}・読めない {_j(w.get('form_a_read'))}・"
        f"使った形 {_j(w.get('used'))}・形 B も外れた {w.get('form_b_fail', 0)}・最後の文 {w.get('fallback', 0)}")
    say(f"  目的ごとの状態 {_j(w.get('states'))}・候補の組 {_j(w.get('candidates'))}・選んだ組 {_j(w.get('chosen'))}")
    g = r["guards"] or {}
    say(f"  確かめ：C1 {g.get('c1', 0)}・C2 {g.get('c2', 0)}・C4（ラベルの後）{g.get('c4_labels', 0)}・C4（要素）{g.get('c4_elements', 0)}・"
        f"① を落とした目的 {g.get('dropped', 0)}（C3 は記録だけ {g.get('c3_words', 0)}）・C2b（形 B に替えた組）{w.get('c2b', 0)}・"
        f"C2（組ごとに先に当てて形 B に替えた組）{w.get('c2', 0)}")
    say(f"  条件の印（確かめの後） {_j(r['condition_flags'])}・説明に渡さなかった {_j(r['condition_held'])}・求めの N3 {_j(r['n3'])}")
    for who, sm in r["summary"].items():
        say(f"  カード {who}: 出せる {sm['showable']}・機械の確かめで落ちた所 {sm['check_problems']}")
        for q in sm["purposes"]:
            say(f"    {'本体' if q['side'] == 'purposes' else '逆の向き'} {q['kind']} {q['status']}: ① {'出た' if q['shown'] else '出ない'}"
                f"（{q['meaning_sentences']} 文）・組 {q['elements']}・ラベルの語 {q['label_words']}")


def done_pairs(cfg):
    out = set()
    for name in PAIRS:
        p = os.path.join(pair_dir(name, cfg), "record.json")
        try:
            if os.path.exists(p) and json.load(open(p, encoding="utf-8")).get("state") == "done":
                out.add(name)
        except ValueError:
            pass
    return out


def key(cfg, props, src_sha, input_sha, t98_key):
    """この回の版の鍵（モデル・エンジン・起動の設定と主メモリの設定・生成・質問・書く段・流れ・チャットの型・入力・9 回目の鍵）。"""
    m, e = cfg["model"], cfg["engine"]
    mat = {"model": {k: m[k] for k in ("official", "revision", "file", "sha256", "quant")},
           "engine": {k: e[k] for k in ("name", "commit", "build", "image")},
           "server": {k: v for k, v in cfg["server"].items() if k != "n_gpu_layers"}, "server_extra": cfg["server_extra"],
           "generation": cfg["generation"], "questions": cfg["questions_config"]["record"], "write": cfg["write_config"],
           "pipeline": cfg["pipeline"], "pairs": list(PAIRS), "fictional_sha256": src_sha, "input_sha256": input_sha,
           "t98_version_key": t98_key, "chat_template_sha256": props.get("chat_template_sha256")}
    return "t99:" + hashlib.sha256(json.dumps(mat, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def main(argv=None):
    from run_t88 import gpu_info, props
    argv = sys.argv[1:] if argv is None else argv
    check_only, resume = "--check" in argv, "--resume" in argv
    if check_only and resume:
        die("--check と --resume は一緒に使いません")
    bad = [a for a in argv if a.startswith("--") and a not in ("--check", "--resume", "--url")]
    if bad:
        die(f"知らない引数 {' '.join(bad)}（--check・--resume・--url だけ）")
    say("0. 使う部品（fugashi・unidic-lite・jsonschema）")
    missing, cmd = packages()
    _show([("使う部品", not missing, "入っている" if not missing else f"入っていない：{'・'.join(dict.fromkeys(missing))}")])
    if missing:
        say("次の命令で入れてから、もう一度 py run_t99.py --check を動かしてください:")
        say(f"  {cmd}")
        die("使う部品が入っていません（AI には何も聞いていません）")
    env = load_env()
    cfg = load_t99(env)
    base = (argv[argv.index("--url") + 1] if "--url" in argv else f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}").rstrip("/")
    root = out_root(cfg)
    rpath = os.path.join(root, "record.json")
    rec = json.load(open(rpath, encoding="utf-8")) if os.path.exists(rpath) else None
    done = done_pairs(cfg)

    say("1. 版・入力と組（文は出しません）")
    inp, irows = T98.read_input()
    src_sha, frows = T98.fictional_source(cfg)
    rows = list(cfg["stage4_rows"]) + irows + frows
    sp = specs(cfg, inp, src_sha) if inp and all(r[1] for r in frows) else []
    _show(rows)
    for s in sp:
        say(f"  参考   {LABEL[s['id']]} の AI への呼び出しの最大：{max_calls(s)}（段4 {'は 9 回目の答え' if s['id'] in REUSED else 'から'}）")
    say(f"2. 9 回目（指示書98）の段4 の答え（{T96.rel(t98_root(cfg))}。読むだけ。書き換えない）")
    rec98, t98rows = t98_rows(cfg, src_sha, (inp or {}).get("input_sha256"))
    _show(t98rows)
    say("3. サーバー（AI には何も聞きません）")
    ep = NemotronWriteEndpoint(base, cfg)
    healthy = ep.healthy()
    pr = props(base) if healthy else {}
    flags_ok, flags_note = memory_flags_ok(container_args(), cfg["server_extra"])
    srows = [("返事", healthy, "ある" if healthy else "ありません（start_server.py --t95 で起動し、check_server.py --t95 で確かめてから）")]
    if healthy:
        srows.append(("モデルのファイル", pr.get("model_path") == cfg["model"]["file"], pr.get("model_path") or "分からない"))
    srows.append(("主メモリの設定", flags_ok, flags_note + ("" if flags_ok else "（start_server.py --t95 で起動し直す）")))
    _show(srows)
    say("4. 9 回目と同じ AI・同じ設定か（local/t98/record.json と比べる。9 回目の記録は書き換えない）")
    if rec98 is None:
        trows = [("9 回目の記録", False, "ありません")]
    elif not healthy:
        trows = [("9 回目の記録", False, "サーバーが返事をしないので、チャットの型とサーバーを比べられません")]
    else:
        trows = compare_t98(cfg, pr, rec98)
    sok, snote = T98.score_ok()
    trows.append(("8 回目の採点", sok, snote))
    _show(trows)
    say(f"5. 出力 {T96.rel(root)}：" + ("記録なし" if rec is None else f"記録あり（状態 {rec.get('state')}・終わった組 {'・'.join(LABEL[n] for n in PAIRS if n in done) or 'なし'}）"))
    if not all(r[1] for r in rows + t98rows + srows + trows):
        die("合わない確かめがあります（AI には何も聞いていません。文は出していません）")
    if check_only:
        say(f"確かめはすべて合いました。組 {len(PAIRS)}（{'→'.join(LABEL[n] for n in PAIRS)}）。AI には何も聞いていません")
        if rec is None:
            say(f"次に py run_t99.py で流してください（1 回だけ・{MINUTES} 分前後の見込み）")
        elif rec.get("state") == "done":
            say("もう 6 組を流し終えています。次は py render_t99.py")
        else:
            say("途中で止まった記録があります。続きは py run_t99.py --resume")
        return 0
    vkey = key(cfg, pr, src_sha, inp["input_sha256"], rec98.get("version_key"))
    if rec is not None and not resume:
        if rec.get("state") == "done":
            die(f"{T96.rel(root)} には、もう流し終えた記録があります（1 回だけ。やり直さない）")
        die(f"{T96.rel(root)} には、もう記録があります（1 回だけ。前の記録は消さない）。途中で止まったなら py run_t99.py --resume")
    if resume:
        if rec is None:
            die("続きから流す記録がありません（はじめは py run_t99.py）")
        if rec.get("state") == "done":
            die("もう 6 組を流し終えています（やり直さない）。次は py render_t99.py")
        if rec.get("error") == "replay":
            die(REPLAY_NG)
        if rec.get("version_key") != vkey:
            die("前の記録と版の鍵が違います（設定・サーバー・入力が変わった。続きから流せません。Claude に伝える）")
        origin = rec["origin"]
    else:
        os.makedirs(root, exist_ok=True)
        shutil.copyfile(CONFIG, os.path.join(root, "config.toml"))
        shutil.copyfile(cfg["questions_config"]["path"], os.path.join(root, "questions_config.toml"))
        origin = time.time()
        m, e = cfg["model"], cfg["engine"]
        rec = {"experiment": EXPERIMENT, "version": "t99", "version_key": vkey, "t98_version_key": rec98.get("version_key"),
               "same_as_t98": {n: ok for n, ok, _ in trows}, "questions_version": cfg["experiment"]["version"],
               "questions": cfg["questions_config"]["record"], "questions_config_sha256": cfg["questions_config"]["sha256"],
               "questions_prompt_sha256": cfg["prompts"]["label_sha256"], "write_prompt_sha256": cfg["prompts"]["select_sha256"],
               "write": cfg["write_config"], "rules": cfg["pipeline"]["questions"], "write_rules": cfg["pipeline"]["write"],
               "pipeline": cfg["pipeline"], "config_sha256": T93._sha(CONFIG), "reused": list(REUSED), "new": list(NEW),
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
        say(f"流します（{'→'.join(LABEL[s['id']] for s in left)}・{cfg['experiment']['version']}（段4 の規則 {cfg['pipeline']['questions']}・"
            f"書く段 {cfg['pipeline']['write']}）・質問の上限 {cfg['generation']['max_tokens']}・書く段の上限 {cfg['pipeline']['write_max_tokens']} token・"
            f"{MINUTES} 分前後の見込み）。途中で止まったら py run_t99.py --resume")
    every = int(cfg["t99"].get("mem_every") or 10)
    current, down, bad_replay = None, None, None
    try:
        for s in left:
            current = s["id"]
            rr = Recorder(ep, current, seg["n"], calls_path, every, n0)
            seg.setdefault("pairs", []).append(current)
            out, prec, _n = run_one(rr, cfg, s, origin, os.path.join(t98_root(cfg), current) if current in REUSED else None)
            n0 = rr.n
            r = write_pair(pair_dir(current, cfg), s, out, prec, cfg, rec, T98.names_of(s))
            report(LABEL[current], r)
            current = None
        rec["state"] = "done"
    except ServerDown as ex:
        rec["state"], rec["error"] = "error", "server"
        seg["error"], seg["server_error"] = "server", {"pair": current, "error": ex.error}
        down = ex
    except ReplayMismatch as ex:
        rec["state"], rec["error"] = "error", "replay"
        seg["error"], seg["replay_error"] = "replay", {"pair": current, "why": ex.why}
        bad_replay = ex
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
        if rec["state"] != "done" and down is None and bad_replay is None:
            say("続きは py run_t99.py --resume（終わった組は流し直しません）")
    if bad_replay is not None:
        say(f"{LABEL[current]}：{bad_replay.why}")
        say(REPLAY_NG)
        sys.exit(1)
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
    say("次に py render_t99.py で画面を作ってください（出来上がりは local/t99/index.html）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
