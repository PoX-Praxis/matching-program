"""11 回目（指示書100【実験】）：10 回目（local/t99/）の答えに、explain-v16（書く段の規則 w100-v1・表示の規則 d100-v1）を当て直す。
サーバーは要らない・AI には聞かない（費用 0）。本番を通さない・本番に保存しない。本番の流れからは呼ばれない。
KAORU×PA の入力・答え・画面は local/t100/ と KAORU の PC の中だけ。

- 流れは explain_pipeline.runner.run_pair を explain-v16 の設定のまま使う。AI の答えは、前の記録から呼び出しの順に返す
  - 段4（質問）：9 回目の 3 組（synS・synL・KAORU×PA）は local/t98/<組>/、10 回目に初めて流した 3 組（synM・synS10・synM_kyomei）は
    local/t99/<組>/ の答え（10 回目と同じ。run_t99.Replay98 で、質問の形・呼び出しの番号・札が前の記録と同じかを確かめる）
  - 段5（書く段）：local/t99/<組>/ の答え。プロンプトが 10 回目と一字同じか・呼び出しの数が同じかを確かめる
  - 選んだ組（目的ごとの候補と、選んだ 2 組まで）が 10 回目と違えば、その組は書かずに止まる
- 出力は local/t100/<組>/（outputs.json・cards.json・record.json（数だけ）・behind.json（文。local/ だけ））と local/t100/record.json。
  何度でも当て直せる（当て直すたびに local/t100/ を書き直す）。前の記録（local/t98/・local/t99/）は読むだけ（書き換えない）
- 流す前に止める確かめ（--check も同じ）
  - 使う部品（fugashi・unidic-lite・jsonschema）
  - 版 explain-v16：段4 の設定が explain-v14 と同じ・explain-v15 と違うのは書く段の規則（w100-v1）と表示の規則（d100-v1）だけ
  - 入力 local/t88/input.json と、架空の組のもとのファイルの sha256
  - 10 回目（local/t99/）：流し終えている・6 組がある・入力と架空の組が今と同じ・生成の設定が今と同じ
  - 9 回目（local/t98/）：3 組の段4 の答えがある
- 画面（PowerShell）に出すのは数と状態だけ（文は出さない）：a〜d で文が変わった数・使った形・e〜g が効いた目的の数・形 B も外れた数
使い方:  py reapply_t100.py --check   （確かめだけ）
         py reapply_t100.py           （当て直す。何度でも）
次に py render_t100.py で画面を作る"""
import hashlib
import json
import os
import re
import shutil
import sys
import time
from collections import Counter

from t88_common import ROOT, die, load_config, load_env, pipeline_path, say

import run_t93 as T93
import run_t96 as T96
import run_t98 as T98
import render_t98 as R98
import run_t99 as T99
from run_t94 import _show, _now

pipeline_path()
import explain_service as XSV  # noqa: E402,F401  否定の見分けを、本番と同じに表示の側へ入れる
import explanation as X  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import write as WR  # noqa: E402

EXPERIMENT = "t100-reapply-explain-v16"
LOCAL = os.path.join(ROOT, "local")
KAORU_PA = T99.KAORU_PA
PAIRS, FICTIONAL, REUSED, NEW, LABEL = T99.PAIRS, T99.FICTIONAL, T99.REUSED, T99.NEW, T99.LABEL
RULES = ("a", "b", "c", "d")
EFFECTS = ("e", "f", "g")
REPLAY_NG = "前の答えと合いませんでした（AI には聞いていません。この組は書いていません）。この画面を Claude に伝えてください"
CHOSEN_NG = "選んだ組が 10 回目と違いました（この組は書いていません）。この画面を Claude に伝えてください"
ReplayMismatch = T99.ReplayMismatch


# ── 設定 ─────────────────────────────────────────────────────────────────────────
def version_rows(q):
    """explain-v16 の確かめ：段4 は explain-v14 と同じ・explain-v15 と違うのは書く段の規則と表示の規則だけ。"""
    a, b = T99.stage4(q), T99.stage4(RT.load(version="explain-v14", env={}))
    diff = [k for k in T99.STAGE4_SAME + ("record",) if a[k] != b[k]]
    v15 = RT.load(version="explain-v15", env={})
    r16, r15 = RT.version_record(q, "local_http"), RT.version_record(v15, "local_http")
    skip = ("version", "write", "display", "config_sha256", "created_at")
    other = sorted(k for k in set(r16) | set(r15) if k not in skip and r16.get(k) != r15.get(k))
    w16 = {k: v for k, v in (r16.get("write") or {}).items() if k != "rules"}
    w15 = {k: v for k, v in (r15.get("write") or {}).items() if k != "rules"}
    return [("段4 の設定（explain-v14 と比べる）", not diff, "同じ" if not diff else f"違う（{'・'.join(diff)}）"),
            ("explain-v15 と違う所", not other and w16 == w15, "書く段の規則と表示の規則だけ" if not other and w16 == w15
             else f"ほかにもある（{'・'.join(other) or '書く段の設定'}）"),
            ("書く段の規則の版", RT.write(q) == WR.W100, str(RT.write(q))),
            ("表示の規則の版", RT.display(q) == X.D100_VERSION, str(RT.display(q)))]


def load_t100(env):
    """config.toml の [t100] の版（explain-v16）。モデル・生成の設定は 10 回目（[t99]）と同じ（カードの生成の欄を同じにする）。"""
    cfg = load_config(env)
    t, t99 = cfg["t100"], cfg["t99"]
    q = RT.load(version=t["version"], env={})
    if RT.write(q) != WR.W100 or RT.display(q) != X.D100_VERSION:
        die("書く段の規則 w100-v1 と表示の規則 d100-v1 の版ではありません")
    cfg["experiment"]["version"] = t["version"]
    cfg["prompts"] = {"label_sha256": q["prompts"]["label_sha256"], "select_sha256": q["prompts"]["select_sha256"]}
    cfg["pipeline"] = {"cells": tuple(RT.cells(q)), "questions": RT.questions(q), "strip_label_words": RT.strip_label_words(q),
                       "bound_for_no_purpose": RT.bound_for_no_purpose(q), "guards": RT.guards(q), "write": RT.write(q),
                       "write_max_tokens": RT.write_max_tokens(q), "display": RT.display(q)}
    cfg["write_config"] = dict(RT.version_record(q, "local_http")["write"])
    cfg["generation"] = {**cfg["generation"], "max_tokens": int(t99["question_max_tokens"])}
    cfg["t98"] = {**cfg["t98"], "source": t99["source"], "source_sha256": t99["source_sha256"]}
    cfg["version_rows"] = version_rows(q)
    cfg["version_key"] = RT.version_key(q, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION)
    cfg["config_path"] = RT.VERSIONS[t["version"]]
    return cfg


def out_root(cfg=None):
    return os.path.join(LOCAL, *(cfg or {"t100": {"out": "t100"}})["t100"]["out"].split("/"))


def t99_root(cfg=None):
    return os.path.join(LOCAL, *(cfg or {"t100": {"t99": "t99"}})["t100"]["t99"].split("/"))


# ── 10 回目の答え ────────────────────────────────────────────────────────────────
def t99_rows(cfg, src_sha, inp_sha, sp):
    """10 回目の出力：流し終えている・6 組がある・入力と架空の組と生成の設定が今と同じ。返り値: (10 回目の記録 か None, 確かめの行)。"""
    root = t99_root(cfg)
    path = os.path.join(root, "record.json")
    if not os.path.exists(path):
        return None, [("10 回目の記録", False, f"{T96.rel(path)} がありません（10 回目の答えに当て直します）")]
    try:
        rec = json.load(open(path, encoding="utf-8"))
    except (ValueError, OSError) as e:
        return None, [("10 回目の記録", False, f"{T96.rel(path)} が読めません（{type(e).__name__}）")]
    rows = [("10 回目の記録", rec.get("state") == "done", f"状態 {rec.get('state')}"),
            ("10 回目の架空の組のもと", rec.get("fictional_sha256") == src_sha, "今と同じ" if rec.get("fictional_sha256") == src_sha else "今と違う"),
            ("10 回目の入力", rec.get("input_sha256") == inp_sha, "今と同じ" if rec.get("input_sha256") == inp_sha else "今と違う"),
            ("10 回目の書く段の規則", rec.get("write_rules") == WR.WRITE_VERSION, str(rec.get("write_rules")))]
    gen = {s["id"]: s["generation"]["decoding"] for s in sp}
    for name in PAIRS:
        d = os.path.join(root, name)
        ok, note = False, "ありません"
        try:
            r = json.load(open(os.path.join(d, "record.json"), encoding="utf-8"))
            o = json.load(open(os.path.join(d, "outputs.json"), encoding="utf-8"))
            n = sum(len(p["chosen"]) for res in (o.get("write") or {}).values() for p in res)
            same_gen = name not in gen or (r.get("versions") or {}).get("generation") == gen[name]
            ok = r.get("state") == "done" and r.get("version_key") == rec.get("version_key") and isinstance(o.get("write"), dict) and same_gen
            note = f"状態 {r.get('state')}・書く段の答え {n} 回" + ("" if same_gen else "・生成の設定が今と違う") + ("" if ok else "（そろっていない）")
        except (OSError, ValueError, KeyError, TypeError) as e:
            note = f"読めません（{type(e).__name__}）"
        rows.append((f"10 回目の {LABEL[name]}", ok, note))
    return rec, rows


def write_rows(out):
    """10 回目の書く段の答え（呼び出しの順）。direction の順（向き → 目的 → 選んだ組）と同じ。"""
    rows = []
    for pid, _nw, _ow, _ld in PR.SELECT_DIRS:
        for p in (out.get("write") or {}).get(pid) or []:
            rows.extend(p["chosen"])
    return rows


class WriteReplay:
    """10 回目の書く段の答えを、呼び出しの順に返す（AI には聞かない）。プロンプトが 10 回目と一字同じかを確かめる（違えば ReplayMismatch）。"""

    def __init__(self, folder):
        self.out = json.load(open(os.path.join(folder, "outputs.json"), encoding="utf-8"))
        self.rows = write_rows(self.out)
        self.i = 0

    def complete(self, prompt, max_tokens, schema=None, effort=None):
        if (schema or {}).get("name") != WR.SCHEMA_NAME or effort is not None:
            raise ReplayMismatch("書く段ではない呼び出し")
        if self.i >= len(self.rows):
            raise ReplayMismatch("10 回目より書く段の呼び出しが多い")
        c = self.rows[self.i]
        self.i += 1
        if prompt != WR.prompt(c["nu"], c["ou"]):
            raise ReplayMismatch(f"書く段の {self.i} 回目のプロンプトが 10 回目と違う")
        t = time.time()
        return {"text": c.get("raw"), "reasoning": None, "finish_reason": c.get("finish_reason"), "usage": {}, "timings": None,
                "t_send": t, "t_first": t, "t_first_content": t, "t_end": t}

    def verify(self):
        if self.i != len(self.rows):
            raise ReplayMismatch("10 回目より書く段の呼び出しが少ない")
        return self.i


def chosen_of(out):
    """向き → 目的ごとの (番号, 候補の組, 選んだ組)。"""
    return {pid: [(str(p["n"]), list(p["candidates"]), [c["cand"] for c in p["chosen"]]) for p in res]
            for pid, res in (out.get("write") or {}).items()}


# ── 数える ───────────────────────────────────────────────────────────────────────
def changes(old, new):
    """組ごとの文（呼び出しの番号で合わせる）を 10 回目と比べる。返り値: 数だけ。"""
    o = {c["call"]: c for c in write_rows(old)}
    out = {"sentences": 0, "changed": 0, "by_rule": Counter(), "hits": Counter(), "used": Counter(), "used_t99": Counter(),
           "form_b_part_fail": 0, "form_b_whole": 0, "form_b_whole_fail": 0, "fallback": 0}
    for c in write_rows(new):
        p = o[c["call"]]
        out["sentences"] += 1
        hits = c.get("hits") or []
        out["hits"].update(hits)
        out["used"][c["used"]] += 1
        out["used_t99"][p["used"]] += 1
        out["form_b_part_fail"] += int(bool(c["b_fail"]))
        out["form_b_whole"] += int(c.get("b_whole") is not None)
        out["form_b_whole_fail"] += int(bool(c.get("b_whole_fail")))
        out["fallback"] += int(c["used"] == "fallback")
        if c["sentence"] != p["sentence"]:
            out["changed"] += 1
            out["by_rule"].update(hits)
    return {k: (dict(sorted(v.items())) if isinstance(v, Counter) else v) for k, v in out.items()}


_BLOCK_RE = re.compile(r'<div class="ex-purpose(?: ex-rev)?" data-ref="([^"]+)"')


def _blocks(sym):
    """記号のままの HTML の目的の枠：参照 → 枠の HTML。"""
    return {m.group(1): sym[m.start():R98._div_end(sym, m.start())] for m in _BLOCK_RE.finditer(sym or "")}


def display_effects(cards, names, guards):
    """e〜g が効いた目的の枠の数（2 枚のカードで数える。1 つの目的は二人のカードに 1 回ずつ出る）。表示の規則を切ったときと入れたときで比べる。"""
    keep = (X.PARAGRAPH_PART, X.DISPLAY_D100)
    out = Counter()
    try:
        X.PARAGRAPH_PART = (lambda: True) if guards else (lambda: False)
        for w in ("A", "B"):
            nm = (names[w] or w, names["B" if w == "A" else "A"] or ("B" if w == "A" else "A"))
            X.DISPLAY_D100 = lambda: False
            old = _blocks(X.render_symbolic(cards[w], names=nm))
            X.DISPLAY_D100 = lambda: True
            new = _blocks(X.render_symbolic(cards[w], names=nm))
            for ref, b in new.items():
                out["e"] += int(ref not in old)
                out["f"] += int(X.D100_TEXT["unknown_need"] in b)
                out["g"] += int(X.D100_TEXT["all"] in b)
            out["shown_before"] += len(old)
            out["shown_after"] += len(new)
    finally:
        X.PARAGRAPH_PART, X.DISPLAY_D100 = keep
    return {k: out.get(k, 0) for k in EFFECTS + ("shown_before", "shown_after")}


# ── 1 組 ─────────────────────────────────────────────────────────────────────────
def reapply_one(cfg, spec):
    """1 組を当て直す。返り値: (outputs, record, 10 回目の outputs)。前の答えと合わなければ ReplayMismatch。"""
    name = spec["id"]
    f99 = os.path.join(t99_root(cfg), name)
    f4 = os.path.join(T99.t98_root(cfg), name) if name in REUSED else f99
    wr = WriteReplay(f99)
    rp = T99.Replay98(f4, wr)
    out, rec = T99.run_spec(rp, cfg, spec, time.time())
    n4 = rp.verify(rec)
    n5 = wr.verify()
    if chosen_of(out) != chosen_of(wr.out):
        raise ReplayMismatch(CHOSEN_NG)
    rec["replayed_from"] = {"stage4": T96.rel(f4), "write": T96.rel(f99), "questions": n4, "write_calls": n5}
    return out, rec, wr.out


def behind(spec, rec, out):
    """裏側の一覧の材料（10 回目と同じ形）に、w100-v1 の形 B（元の一文）と当たった決まりを足す（文。local/ だけ）。"""
    b = T99.behind(spec, rec, out)
    for pid, res in (out.get("write") or {}).items():
        for p, bp in zip(res, b["write"][pid]):
            for c, bc in zip(p["chosen"], bp["chosen"]):
                bc.update(b_whole=c.get("b_whole"), b_whole_fail=c.get("b_whole_fail"), hits=c.get("hits"), call=c["call"])
    return b


def write_pair(folder, spec, out, rec, cfg, old, names):
    """組が終わったら、4 つのファイルを書く（いったん .tmp に書いてから置き換える）。"""
    cards = {"A": out["cards"]["A"], "B": out["cards"]["B"]}
    nums = T99.numbers(spec, out, rec, cards, names)
    record = {"experiment": EXPERIMENT, "version": "t100", "pair": spec["id"], "state": "done", "version_key": cfg["version_key"],
              "questions_version": cfg["experiment"]["version"], "rules": cfg["pipeline"]["questions"], "write_rules": cfg["pipeline"]["write"],
              "display": cfg["pipeline"]["display"], "stage4": "9 回目の答え" if spec["id"] in REUSED else "10 回目の答え",
              "calls": 0, "record": rec, **nums, "changes": changes(old, out),
              "display_effects": display_effects(cards, {"A": names[0], "B": names[1]}, cfg["pipeline"]["guards"]),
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
    c, e, w = r["changes"], r["display_effects"], r["write"] or {}
    say(f"[{label}] 当て直しました（AI には聞いていません）。数と状態:")
    say(f"  文：組 {c['sentences']}・10 回目から変わった {c['changed']}（決まりごと {_j(c['by_rule'])}）・当たった決まり {_j(c['hits'])}")
    say(f"  使った形 {_j(c['used'])}（10 回目 {_j(c['used_t99'])}）・形 B（元の一文）を作った {c['form_b_whole']}・そのうち確かめで外れた "
        f"{c['form_b_whole_fail']}・形 B（見る部分）も外れた {c['form_b_part_fail']}・最後の文 {c['fallback']}")
    say(f"  表示：e（出なかった側を出した）{e['e']}・f（この求めについては）{e['f']}・g（この目的に）{e['g']}・"
        f"目的の枠 {e['shown_before']} → {e['shown_after']}（2 枚のカードで数える）")
    say(f"  目的ごとの状態 {_j(w.get('states'))}・選んだ組 {_j(w.get('chosen'))}（10 回目と同じ）")
    for who, sm in r["summary"].items():
        say(f"  カード {who}: 出せる {sm['showable']}・機械の確かめで落ちた所 {sm['check_problems']}")


def totals(records):
    t = {"changed": 0, "sentences": 0, "by_rule": Counter(), "used": Counter(), "form_b_whole_fail": 0, "form_b_part_fail": 0,
         "fallback": 0, **{k: 0 for k in EFFECTS}}
    for r in records:
        c, e = r["changes"], r["display_effects"]
        t["changed"] += c["changed"]
        t["sentences"] += c["sentences"]
        t["by_rule"].update(c["by_rule"])
        t["used"].update(c["used"])
        for k in ("form_b_whole_fail", "form_b_part_fail", "fallback"):
            t[k] += c[k]
        for k in EFFECTS:
            t[k] += e[k]
    return {k: (dict(sorted(v.items())) if isinstance(v, Counter) else v) for k, v in t.items()}


def key(cfg, src_sha, input_sha, t99_key):
    mat = {"version_key": cfg["version_key"], "pairs": list(PAIRS), "fictional_sha256": src_sha, "input_sha256": input_sha,
           "t99_version_key": t99_key}
    return "t100:" + hashlib.sha256(json.dumps(mat, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    check_only = "--check" in argv
    bad = [a for a in argv if a != "--check"]
    if bad:
        die(f"知らない引数 {' '.join(bad)}（--check だけ）")
    say("0. 使う部品（fugashi・unidic-lite・jsonschema）")
    missing, cmd = T99.packages()
    _show([("使う部品", not missing, "入っている" if not missing else f"入っていない：{'・'.join(dict.fromkeys(missing))}")])
    if missing:
        say("次の命令で入れてから、もう一度 py reapply_t100.py --check を動かしてください:")
        say(f"  {cmd}")
        die("使う部品が入っていません（AI には何も聞いていません）")
    env = load_env()
    cfg = load_t100(env)
    say("1. 版・入力と組（文は出しません）")
    inp, irows = T98.read_input()
    src_sha, frows = T98.fictional_source(cfg)
    rows = list(cfg["version_rows"]) + irows + frows
    sp = T99.specs(cfg, inp, src_sha) if inp and all(r[1] for r in frows) else []
    _show(rows)
    say(f"2. 10 回目（指示書99）の答え（{T96.rel(t99_root(cfg))}。読むだけ。書き換えない）")
    rec99, r99 = t99_rows(cfg, src_sha, (inp or {}).get("input_sha256"), sp)
    _show(r99)
    say(f"3. 9 回目（指示書98）の段4 の答え（{T96.rel(T99.t98_root(cfg))}。読むだけ。書き換えない）")
    _rec98, r98 = T99.t98_rows(cfg, src_sha, (inp or {}).get("input_sha256"))
    _show(r98)
    root = out_root(cfg)
    if not all(r[1] for r in rows + r99 + r98) or not sp:
        die("合わない確かめがあります（AI には何も聞いていません。文は出していません）")
    if check_only:
        say(f"確かめはすべて合いました。組 {len(PAIRS)}（{'→'.join(LABEL[n] for n in PAIRS)}）。サーバーも AI も使いません")
        say("次に py reapply_t100.py で当て直してください（数秒）")
        return 0
    vkey = key(cfg, src_sha, inp["input_sha256"], rec99.get("version_key"))
    shutil.rmtree(root, ignore_errors=True)                 # 当て直すたびに書き直す（前の記録 local/t98・t99 は触らない）
    os.makedirs(root)
    shutil.copyfile(cfg["config_path"], os.path.join(root, "version_config.toml"))
    rec = {"experiment": EXPERIMENT, "version": "t100", "version_key": vkey, "explain_version_key": cfg["version_key"],
           "t99_version_key": rec99.get("version_key"), "questions_version": cfg["experiment"]["version"],
           "write_rules": cfg["pipeline"]["write"], "display": cfg["pipeline"]["display"], "pipeline": cfg["pipeline"],
           "fictional_sha256": src_sha, "input_sha256": inp["input_sha256"], "pairs": list(PAIRS), "state": "running", "at": _now(),
           "code_commit": T93._git_commit()}
    T93._dump(os.path.join(root, "record.json"), rec)
    say(f"当て直します（{'→'.join(LABEL[s['id']] for s in sp)}・{cfg['experiment']['version']}（書く段 {cfg['pipeline']['write']}・"
        f"表示 {cfg['pipeline']['display']}）。サーバーも AI も使いません）")
    done, current = [], None
    try:
        for s in sp:
            current = s["id"]
            out, prec, old = reapply_one(cfg, s)
            r = write_pair(os.path.join(root, current), s, out, prec, cfg, old, T98.names_of(s))
            report(LABEL[current], r)
            done.append(r)
            current = None
        rec["state"] = "done"
    except ReplayMismatch as ex:
        rec["state"], rec["error"] = "error", {"pair": current, "why": ex.why}
        say(f"{LABEL[current]}：{ex.why}")
        say(REPLAY_NG)
    finally:
        rec["done"] = [r["pair"] for r in done]
        rec["totals"] = totals(done)
        T93._dump(os.path.join(root, "record.json"), rec)
    if rec["state"] != "done":
        return 1
    t = rec["totals"]
    say(f"終わりました（6 組）。全体：文 {t['sentences']}・10 回目から変わった {t['changed']}（決まりごと {_j(t['by_rule'])}）・"
        f"使った形 {_j(t['used'])}・形 B（元の一文）が外れた {t['form_b_whole_fail']}・形 B も外れた {t['form_b_part_fail']}・最後の文 {t['fallback']}・"
        f"e {t['e']}・f {t['f']}・g {t['g']}")
    say("次に py render_t100.py で画面を作ってください（出来上がりは local/t100/index.html）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
