"""1 組の流れ（部品 → ラベル → 確かめ → 選ぶ・まとめる → カード）と、同時に送る形・何組かをまとめる形・時間の記録（指示書80 §1）。

- 向きを同時に（direction_parallel）：ラベルの段の N_by_O と O_by_N を同時に送り、両方が返ってから選ぶ段へ進む
- 組どうしを同時に（pair_concurrency）：別の組の流れを、この数まで同時に動かす（1 なら 1 組ずつ）
- 選ぶ・まとめるの段は、組の中ではいまのまま（ラベルの後に A_need、その後に B_need）
- 本番の既定は DEFAULTS（向きも組も 1 つずつ）。指示書80 §2（報告 80）：vLLM v0.33.0 では、二つの向きを同時に送ると
  出力が変わった（4 組すべて）。だから同時に送る形（direction_parallel・pair_concurrency>1）は使わない。比べるためだけに残す
- 記録（records）には数・時刻・番号だけを入れる。文（プロンプト・出力・部品の文）は outputs にだけ入れる
- ラベル v0.4（指示書90 順3【B】・label_batch を渡したとき）：向きごとに、小分け（1 回 10 組まで）を順に送る。
  一つの小分けでも JSON が崩れる・上限で止まる・候補が欠ける／重なるときは、その向きを失敗として止め、その向きの答えは使わない
  （選ぶ段も送らない）。区分けに合わないラベルは unclear に下げて数える。答えは C 番号に戻し、v0.3 と同じ形で確かめに渡す
- 質問の方式（指示書91・questions=True。explain-v10）：ラベルの段の代わりに、向きごとに求めの質問（部品ごと）と組の質問（1 組ずつ）を
  順に送る。答えの形は JSON スキーマで縛る（推論先に schema を渡す）。ラベルは機械の判定表で決め、AI の答えのまま（link）と
  確かめの後（final）の 2 つを残す。形の失敗が送った回数の 1 割を超えた向きは、選ぶ段も送らない。選ぶ段は v0.5。
  条件の印（追補1）が違う・分からないの組は記録だけして、選ぶ段にもカードにも渡さない
- 文を書く段（指示書99・write=規則の版。explain-v15）：選ぶ段の代わりに、機械が目的ごとに根拠の組を 2 組まで選び、AI には 1 回に 1 組、
  選んだ組の二つの一文と見る部分だけを送る（write.py）。文の骨組みは機械。段4（質問）は前のまま"""
import json
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import atoms as AT
from . import card as CD
from . import checks as CK
from . import fields as FL
from . import guards as GD
from . import prompts as PR
from . import questions as QS

MAX_TOKENS = 30000
DEFAULTS = {"direction_parallel": False, "pair_concurrency": 1}
MODES = {"a": {"direction_parallel": False, "pair_concurrency": 1},     # 順に（いまのやり方）
         "b": {"direction_parallel": True, "pair_concurrency": 1},      # 組の中で、二つの向きを同時に
         "c": {"direction_parallel": True, "pair_concurrency": 0}}      # 組どうしも同時に（0 は組の数）
_MACHINE = threading.Lock()     # 機械の段は 1 本ずつ（形態素解析の Tagger を共有するため）
LABEL_IDS = tuple(d[0] for d in PR.LABEL_DIRS)
SELECT_IDS = tuple(d[0] for d in PR.SELECT_DIRS)


TIMING_KEYS = ("prompt_n", "prompt_ms", "predicted_n", "predicted_ms", "predicted_per_second")   # llama.cpp の応答の時間（数だけ）


def _req_record(stage, pid, r, origin, err=None):
    tm = (r or {}).get("timings") or {}
    u = (r or {}).get("usage") or {}
    det = u.get("completion_tokens_details") or {}
    rel = (lambda t: None if t is None else round(t - origin, 3))
    return {"stage": stage, "id": pid, "t_send": rel((r or {}).get("t_send")), "t_first": rel((r or {}).get("t_first")),
            "t_first_content": rel((r or {}).get("t_first_content")), "t_end": rel((r or {}).get("t_end")),
            "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
            "reasoning_tokens": det.get("reasoning_tokens"), "finish_reason": (r or {}).get("finish_reason"), "error": err,
            "timings": {k: tm[k] for k in TIMING_KEYS if k in tm} or None}


def tokens(rr):
    """1 回の答えの入力・出力のトークン数（usage。無ければ llama.cpp の timings）。分からなければ 0。"""
    tm = rr.get("timings") or {}
    return int(rr.get("prompt_tokens") or tm.get("prompt_n") or 0), int(rr.get("completion_tokens") or tm.get("predicted_n") or 0)


def _call(endpoint, stage, pid, prompt, max_tokens, origin, clock, schema=None, effort=None):
    """schema（質問の方式だけ）：{"name", "schema"}。推論先に答えの形の縛りとして渡す。無ければ前のまま（引数も前のまま）。
    effort（指示書92 の explain-v11-low の質問の段だけ）：この 1 回の reasoning_effort。無ければ推論先に渡さない（前のまま）。"""
    t = clock()
    try:
        if schema is None:
            r = endpoint.complete(prompt, max_tokens)
        elif effort is None:
            r = endpoint.complete(prompt, max_tokens, schema=schema)
        else:
            r = endpoint.complete(prompt, max_tokens, schema=schema, effort=effort)
        return r, _req_record(stage, pid, r, origin)
    except Exception as e:                  # 失敗は記録して先へ（出力は空として扱う）
        return {"text": None, "reasoning": None}, {**_req_record(stage, pid, {"t_send": t, "t_end": clock()}, origin), "error": type(e).__name__}


def run_pair(spec, endpoint, direction_parallel=False, max_tokens=MAX_TOKENS, origin=0.0, clock=time.time, cells=("A", "B", "C"),
             label_sha=None, select_sha=None, bound_for_no_purpose=False, strip_label_words=False, guards=None, label_batch=None,
             questions=False, question_max_tokens=None, question_effort=None, write=None, write_max_tokens=None):
    """1 組。spec: {"id", "a", "b", "people": {"A": {"name", "tag"}, "B": …}, "names": [表示名…]}。
    bound_for_no_purpose: 目的の欄が無い人の縛りの目的を足す（指示書81 追補1 §3-3。既定は切る）。
    strip_label_words: ① からラベルの語を機械で消してから確かめる（2026-11-26。既定は切る）。
    guards: 取り違えを止める確かめの規則の版（指示書89。None なら当てない）。C4 はラベルの段の後、C1〜C4 はカードに当てる。
    label_batch: ラベル v0.4 の小分け {"size", "seed"}（指示書90。None ならラベル v0.3 を向きごとに 1 回）。
    questions: 質問の方式（指示書91。候補は A だけ。label_batch とは一緒に使わない）。True か規則の版（指示書96。True なら質問のファイルで決まる）。
    question_max_tokens: 質問の段の出力の上限（指示書91 追補2 §1。None なら max_tokens。選ぶ段は max_tokens のまま）。
    question_effort: 質問の段だけの reasoning_effort（指示書92 §3。None なら推論先の設定のまま。選ぶ段は推論先の設定のまま）。
    質問のファイルは label_sha で選ぶ（質問 v0.1・v0.2。None なら v0.1）。
    write: 文を書く段の規則の版（指示書99・explain-v15。None なら選ぶ段のまま）。質問の方式のときだけ。select_sha は書く段のプロンプト。
    write_max_tokens: 書く段の 1 回の上限（None なら write.MAX_TOKENS）。
    返り値: (outputs, record)。outputs には文、record には数と時刻だけ（確かめの中身の語は outputs["guards"] にだけ）。"""
    if guards and guards != GD.GUARD_VERSION:
        raise ValueError("知らない確かめの版")
    if questions and (label_batch or tuple(cells) != ("A",)):
        raise ValueError("質問の方式は候補 A だけ・小分けなし")
    if not write and select_sha == PR.WRITE_SHA256:
        raise ValueError("書く段のプロンプトは、書く段の規則の版（write）と一緒に使う")
    WR = None
    if write:                                                              # 書く段（指示書99）の版のときだけ読む（ほかの版は前のまま）
        from . import write as WR
        if write not in WR.WRITE_VERSIONS or not questions or select_sha != WR.SHA256:
            raise ValueError("書く段は、質問の方式・書く段のプロンプト・知っている規則の版のときだけ")
    rules = QS.rules_of(label_sha, questions if isinstance(questions, str) else None) if questions else None   # 指示書96
    rec = {"pair": spec["id"], "t_start": round(clock() - origin, 3), "machine": {}, "requests": [], "counts": {}}

    def machine(name, fn):
        with _MACHINE:
            t = clock()
            v = fn()
            rec["machine"][name] = round(clock() - t, 4)
        return v

    def prep():
        F, META = FL.pair_fields(spec["a"], spec["b"])
        atoms = AT.build_atoms(F, META)
        bf = tuple(w for w in ("A", "B") if bound_for_no_purpose and not any(p["field"] for p in AT.purposes_of(F, META, w)))
        if questions:
            cands, info, lp = PR.label_candidates(atoms, cells, bf)          # lp は向きごとの候補の番号の並び
        elif label_batch:
            lp, cands, info = PR.label_batches(atoms, cells, bf, int(label_batch["size"]), int(label_batch["seed"]))
        else:
            lp, cands, info = PR.label_prompts(atoms, cells, bf)
        return F, META, atoms, lp, cands, info, bf

    F, META, atoms, lp, cands, info, bound_for = machine("prep", prep)
    rec["counts"].update({"atoms": len(atoms), "cands": {pid: info[pid]["cells"] for pid in LABEL_IDS}})
    out = {"label": {}, "select": {}, "cards": {}}
    failed = set()
    # ラベルの段
    qres = {}
    if questions:
        out["questions"] = {}
        for pid, _dname, x, _y in PR.LABEL_DIRS:
            def send(cid, prompt, name, _pid=pid):
                r, rr = _call(endpoint, "label", cid, prompt, question_max_tokens or max_tokens, origin, clock,
                              schema={"name": name, "schema": QS.schema(name)}, effort=question_effort)
                rr["question"] = {"dir": _pid, "kind": "need" if re.search(r"\.n\d+$", cid) else "r" if cid.endswith(".r") else "pair",
                                  "schema": name}
                rec["requests"].append(rr)
                out["label"][cid] = {"text": r.get("text"), "reasoning": r.get("reasoning")}
                return r, rr
            res = QS.ask_direction(send, pid, x, lp[pid], cands, atoms, F, META, sha=label_sha or QS.SHA256, rules=rules)
            qres[pid] = res
            out["questions"][pid] = res["texts"]
            if not res["counts"]["ok"]:
                failed.add(pid)
            out["label"][pid] = {"text": None if pid in failed else json.dumps(
                {"labels": [{"pair": k, "link": v["link"], "final": v["final"]} for k, v in res["labels"].items()]}, ensure_ascii=False),
                "reasoning": None, "questions": True}
    elif label_batch:
        rec["counts"]["label_batches"] = {}
        for pid in LABEL_IDS:
            out["label"][pid], rec["counts"]["label_batches"][pid] = _label_batched(endpoint, lp[pid], cands, atoms, max_tokens, origin,
                                                                                 clock, rec, out)
            if not rec["counts"]["label_batches"][pid]["ok"]:
                failed.add(pid)
        rec["counts"]["label_tokens"] = {k: sum(b[k] for b in rec["counts"]["label_batches"].values())
                                         for k in ("prompt_tokens", "completion_tokens", "atom_lines")}
        rec["counts"]["label_tokens"]["atoms_unique"] = len({i for pid in LABEL_IDS for b in lp[pid] for i in b["atoms"]})
    elif direction_parallel:
        with ThreadPoolExecutor(max_workers=len(LABEL_IDS)) as ex:
            futs = {pid: ex.submit(_call, endpoint, "label", pid, lp[pid], max_tokens, origin, clock) for pid in LABEL_IDS}
            got = {pid: futs[pid].result() for pid in LABEL_IDS}
    else:
        got = {pid: _call(endpoint, "label", pid, lp[pid], max_tokens, origin, clock) for pid in LABEL_IDS}
    if not label_batch and not questions:
        for pid in LABEL_IDS:
            r, rr = got[pid]
            out["label"][pid] = {"text": r.get("text"), "reasoning": r.get("reasoning")}
            rec["requests"].append(rr)
    A = {a["id"]: a for a in atoms}

    gcount = GD.new_counts() if guards else None

    def check():
        if questions:                                                      # 判定表で決めたラベル（形の失敗で止めた向きは使わない）
            labels = {k: v for pid in LABEL_IDS if pid not in failed for k, v in qres[pid]["labels"].items()}
            all_labels = labels
            hold = {k for pid in LABEL_IDS if pid not in failed for k in QS.held(qres[pid]["pairs"])}
            labels = {k: v for k, v in labels.items() if k not in hold}     # 追補1 §3：条件の印が違う・分からないの組は渡さない
        else:
            labels = CK.check_labels({pid: out["label"][pid]["text"] for pid in LABEL_IDS}, cands, A)
            all_labels = labels
        if guards:                                                         # C4：否定の句だけの組を根拠に数えない
            labels, gcount["c4_labels"] = GD.filter_labels(labels, A, F)
        if write:                                                          # 書く段（指示書99）：選ぶ段のプロンプトは作らない
            return all_labels, labels, {}, {}, {}
        ssha = select_sha or PR.SELECT_SHA256                              # 版の選ぶ段（explain-v06 は v0.1・p81 は v0.2）
        sp, pairs, meta = PR.select_prompts(atoms, labels, F, META, bound_for, file=PR.select_file(ssha), sha=ssha)
        return all_labels, labels, sp, pairs, meta

    all_labels, labels, sp, pairs, meta = machine("check", check)
    rec["counts"]["labels"] = _count(v["final"] for v in all_labels.values())
    if questions:
        rec["counts"]["questions"] = _questions_record(qres, labels, atoms, F, META, sha=label_sha, rules=rules)
        rec["questions"] = {pid: {"needs": list(r["needs"].values()), "pairs": list(r["pairs"].values()), **r["counts"]}
                            for pid, r in qres.items()}
    rec["counts"]["select_pairs"] = {pid: sum(1 for p in pairs.values() if p["prompt"] == pid) for pid in SELECT_IDS}
    wres = {}
    if write:                                                              # 書く段（指示書99）：向きごとに、目的ごとに 2 組まで・1 回に 1 組
        out["write"] = {}
        for pid, nw, _ow, ldir in PR.SELECT_DIRS:
            def wsend(cid, prompt):
                r, rr = _call(endpoint, "write", cid, prompt, write_max_tokens or WR.MAX_TOKENS, origin, clock,
                              schema={"name": WR.SCHEMA_NAME, "schema": WR.SCHEMA})
                rec["requests"].append(rr)
                return r, rr
            t = clock()
            wres[pid] = WR.direction(wsend, pid, nw, ldir, labels, atoms, F, META, spec.get("names") or (), bound_for, rules=write)
            rec["machine"]["write_" + pid] = round(clock() - t, 4)          # AI の答えを待つ時間を含む（呼び出しの時間は requests）
            out["write"][pid] = wres[pid]
    # 選ぶ・まとめるの段（組の中では順に）
    for pid, _need, _offer, ldir in PR.SELECT_DIRS:
        if write:
            break
        if ldir in failed:                                                 # ラベルの段が失敗した向きは、選ぶ段も送らない（指示書90）
            out["select"][pid] = {"text": None, "reasoning": None, "skipped": "label_failed"}
            continue
        r, rr = _call(endpoint, "select", pid, sp[pid], max_tokens, origin, clock)
        out["select"][pid] = {"text": r.get("text"), "reasoning": r.get("reasoning")}
        rec["requests"].append(rr)

    def cards():
        fix = {}
        if write:                                                          # 書く段（指示書99）：カードの形は前と同じ
            people = {w: {**spec["people"][w], "has_purposes": FL.has_purposes(spec["a" if w == "A" else "b"])} for w in ("A", "B")}
            cs = {w: WR.make_card(w, people, F, META, atoms, wres, label_sha or PR.LABEL_SHA256, select_sha,
                                  generation=spec.get("generation")) for w in ("A", "B")}
            if guards:
                gd = {}
                for w in ("A", "B"):
                    gd[w] = []
                    cs[w], _ = GD.guard_card(cs[w], w, F, META, atoms, gcount_card[w], gd[w], c1_ends=WR.C1_ENDS)
                out["guards"] = gd
            return None, cs, fix
        sel = {pid: CD.select(out["select"][pid]["text"], meta[pid], atoms, spec.get("names") or (), strip_labels=strip_label_words,
                              counter=fix, label_re=CD.LABEL_WORD_RE_Q if questions else None) for pid in SELECT_IDS}
        people = {w: {**spec["people"][w], "has_purposes": FL.has_purposes(spec["a" if w == "A" else "b"])} for w in ("A", "B")}
        cs = {w: CD.make_card(w, people, F, META, atoms, labels, sel, meta, pairs, label_sha or PR.LABEL_SHA256,
                              select_sha or PR.SELECT_SHA256, fix, generation=spec.get("generation"), bound_for=bound_for,
                              same_field=questions)
              for w in ("A", "B")}
        if guards:                                                         # C1〜C4（カード）。C5 は表示の側
            gd = {}
            for w in ("A", "B"):
                gd[w] = []
                cs[w], _ = GD.guard_card(cs[w], w, F, META, atoms, gcount_card[w], gd[w])
            out["guards"] = gd
        return sel, cs, fix

    gcount_card = {w: {**GD.new_counts(), "c4_labels": None} for w in ("A", "B")} if guards else None
    sel, out["cards"], fix = machine("card", cards)
    if guards:
        rec["counts"]["guards"] = {"version": guards, "c4_labels": gcount["c4_labels"], "cards": gcount_card}
    if write:
        rec["counts"]["write"] = WR.count(wres, write)
        rec["counts"]["chosen"] = dict(rec["counts"]["write"]["chosen"])
    else:
        rec["counts"]["chosen"] = {pid: sum(len(s["chosen"]) for s in sel[pid].values()) for pid in SELECT_IDS}
        rec["counts"]["select_ok"] = {pid: sum(1 for s in sel[pid].values() if s["ok"]) for pid in SELECT_IDS}
    rec["counts"]["form_fixes"] = fix            # bare_no・add_period・ids_removed（消した番号の数）・meaning_end_ng・label_words_removed
    rec["counts"]["bound_for"] = list(bound_for)
    rec["t_end"] = round(clock() - origin, 3)
    return out, rec


def _questions_record(qres, labels, atoms, F, META, sha=None, rules=None):
    """質問の方式の全体の数（指示書91 §6）。補完の目的で渡さなかった same_field（「渡さない理由：目的が補完」）も数え、組の記録に書く。
    条件の印が違う・分からないで渡さなかった組（追補1 §3）も、組の記録の not_passed に理由を書く（数は summarize の condition_held）。"""
    n = 0
    for pid, _d, x, _y in PR.LABEL_DIRS:
        if pid not in qres:
            continue
        for cid, why in QS.held(qres[pid]["pairs"]).items():
            qres[pid]["pairs"][cid]["not_passed"] = why
        kind_of = {a: p["kind"] for p in PR.purposes(atoms, F, META, x) for a in p["side_ids"]}
        for pr in qres[pid]["pairs"].values():
            if pr["label"] == "same_field" and pr["cand"] in labels and kind_of.get(pr["need"]) != "共鳴":
                pr["not_passed"] = "目的が補完"
                n += 1
    out = QS.summarize(qres, n)
    out["by_direction"] = {pid: r["counts"] for pid, r in qres.items()}
    out["rules"], out["schemas_sha256"], out["prompt_sha256"] = QS.rules_of(sha, rules), QS.SCHEMAS_SHA256, sha or QS.SHA256
    if out["rules"] in QS.R_RULES:                                         # 指示書95：聞き直しの質問 R の答えの形（q95-v1 だけ）
        out["schemas_r_sha256"] = QS.SCHEMAS_R_SHA256
    return out


def read_batch(r, batch, cands):
    """小分けの答えを読む（指示書90 順3【B】の 4・6・7）。返り値: (失敗の理由 か None, C 番号に戻したラベル, 数)。
    失敗：推論先の誤り（error）・上限で止まった（length）・JSON が読めない（json）・候補が欠けた（missing）・重なった（duplicate）。
    区分けに合わないラベル（一覧にあるが、その区分けの一覧に無い）は unclear に下げて demoted、一覧に無い語は invalid と数える。"""
    from . import checks as CKM
    c = {"unknown": 0, "demoted": 0, "invalid": 0, "model": Counter(), "model_by_cell": {}}
    if r.get("text") is None:
        return "error", [], c
    if r.get("finish_reason") == "length":
        return "length", [], c
    d = CKM.parse(r.get("text"))
    labs = d.get("labels") if isinstance(d, dict) else None
    if not isinstance(labs, list):
        return "json", [], c
    want = dict(batch["items"])
    seen = Counter(str(x.get("pair")) for x in labs if isinstance(x, dict))
    c["unknown"] = sum(n for q, n in seen.items() if q not in want)
    if any(seen[q] == 0 for q in want):
        return "missing", [], c
    if any(seen[q] > 1 for q in want):
        return "duplicate", [], c
    out = []
    for x in labs:
        if not isinstance(x, dict) or str(x.get("pair")) not in want:
            continue
        cid = want[str(x["pair"])]
        cell, link = cands[cid]["cell"], str(x.get("link") or "")
        c["model"][link] += 1
        c["model_by_cell"].setdefault(cell, Counter())[link] += 1
        lab = {**x, "pair": cid}
        if link not in PR.CELL_LINKS[cell]:
            lab["link"], lab["link_model"] = "unclear", link
            c["invalid" if link not in PR.LINKS_V04 else "demoted"] += 1
        out.append(lab)
    return None, out, c


def _label_batched(endpoint, batches, cands, atoms, max_tokens, origin, clock, rec, out):
    """1 つの向きの小分けを順に送る。一つでも失敗したら、残りを送らずに止め、その向きの答えは使わない（text は None）。
    返り値: (outputs の向きの欄, 記録の向きの数)。小分けごとの答えの文は out["label"][小分けの番号] に入れる。"""
    st = {"batches": len(batches), "sent": 0, "ok": True, "fail": None, "candidates": sum(len(b["items"]) for b in batches),
          "prompt_tokens": 0, "completion_tokens": 0, "atom_lines": sum(len(b["atoms"]) for b in batches),
          "atoms_unique": len({i for b in batches for i in b["atoms"]}), "unknown": 0, "demoted": 0, "invalid": 0,
          "model": Counter(), "model_by_cell": {}}
    merged = []
    for b in batches:
        r, rr = _call(endpoint, "label", b["id"], b["prompt"], max_tokens, origin, clock)
        rr["batch"] = {"dir": b["dir"], "items": len(b["items"]), "atoms": len(b["atoms"])}
        rec["requests"].append(rr)
        out["label"][b["id"]] = {"text": r.get("text"), "reasoning": r.get("reasoning")}
        st["sent"] += 1
        tin, tout = tokens(rr)
        st["prompt_tokens"] += tin
        st["completion_tokens"] += tout
        why, labs, c = read_batch(r, b, cands)
        st["unknown"] += c["unknown"]
        if why:
            st.update(ok=False, fail={"batch": b["id"], "reason": why})
            break
        merged += labs
        for k in ("demoted", "invalid"):
            st[k] += c[k]
        st["model"].update(c["model"])
        for cell, cnt in c["model_by_cell"].items():
            st["model_by_cell"].setdefault(cell, Counter()).update(cnt)
    st["model"] = dict(sorted(st["model"].items()))
    st["model_by_cell"] = {k: dict(sorted(v.items())) for k, v in sorted(st["model_by_cell"].items())}
    text = json.dumps({"labels": merged}, ensure_ascii=False) if st["ok"] else None
    return {"text": text, "reasoning": None, "batched": True}, st


def _count(it):
    d = {}
    for k in it:
        d[k] = d.get(k, 0) + 1
    return dict(sorted(d.items()))


def run_pairs(specs, endpoint, direction_parallel=DEFAULTS["direction_parallel"], pair_concurrency=DEFAULTS["pair_concurrency"],
              max_tokens=MAX_TOKENS, origin=None, clock=time.time):
    """何組かを 1 回の起動で作る。pair_concurrency=0 は組の数。返り値: (outputs {組: …}, record)。"""
    origin = clock() if origin is None else origin
    n = pair_concurrency or len(specs)
    t0 = clock()
    if n <= 1:
        res = [run_pair(s, endpoint, direction_parallel, max_tokens, origin, clock) for s in specs]
    else:
        with ThreadPoolExecutor(max_workers=n) as ex:
            res = list(ex.map(lambda s: run_pair(s, endpoint, direction_parallel, max_tokens, origin, clock), specs))
    rec = {"direction_parallel": direction_parallel, "pair_concurrency": n, "t_start": round(t0 - origin, 3),
           "t_end": round(clock() - origin, 3), "pairs": [r for _, r in res]}
    return {s["id"]: o for s, (o, _) in zip(specs, res)}, rec


def first_diff(a, b):
    """同じなら None。違えば、何字目（0 から）から違うか。"""
    if a == b:
        return None
    a, b = str(a if a is not None else ""), str(b if b is not None else "")
    n = min(len(a), len(b))
    return next((i for i in range(n) if a[i] != b[i]), n)


def items(out):
    """比べるもの（組 1 つ）：ラベルの JSON・考える部分・選ぶ段の JSON・考える部分・カード（JSON の文字列）。"""
    import json
    d = {}
    for pid in LABEL_IDS:
        d[f"label.{pid}.text"] = out["label"][pid]["text"]
        d[f"label.{pid}.reasoning"] = out["label"][pid]["reasoning"]
    for pid in SELECT_IDS:
        d[f"select.{pid}.text"] = out["select"][pid]["text"]
        d[f"select.{pid}.reasoning"] = out["select"][pid]["reasoning"]
    for w in ("A", "B"):
        d[f"card.{w}"] = json.dumps(out["cards"][w], ensure_ascii=False, sort_keys=False)
    return d


def compare(outputs_by_mode, base="a"):
    """回ごとの出力を、base の回と比べる。返り値は番号と数だけ（{組: {回: {もの: None か 何字目}}}）。"""
    res = {}
    for pair in outputs_by_mode[base]:
        b = items(outputs_by_mode[base][pair])
        res[pair] = {}
        for m, outs in outputs_by_mode.items():
            if m == base or pair not in outs:
                continue
            o = items(outs[pair])
            res[pair][m] = {k: first_diff(b[k], o.get(k)) for k in b}
    return res
