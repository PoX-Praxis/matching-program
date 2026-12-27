"""指示書91 §7 順1：質問の方式（explain-v10）の呼び出しの回数と入力の token を数える。モデルは走らせない（費用 0）。数だけを出す。

- 求めの質問：部品ごとに 1 回（否定の句だけの部品は外す）。回数・token は入力だけで決まる（ちょうど）
- 組の質問：求めの種類（モデルの答え）と、C を聞くか（N3 の答え）で、聞く組と文の長さが変わる。そこで幅で出す
  - 多いほう：どの求めも、聞く組が一番多くなる種類（関心は先に外さないので、すべての組）・C を聞く
  - 少ないほう（種類がわかったとき）：どの求めも、聞く組が一番少なくなる種類・C を聞かない
  - 種類がわからない求めの組は聞かない（0 回）。種類を機械で決める部品（目的の文・「関心がある人」）は、その種類だけ
- token：gpt-oss-120b の tokenizer.json で数え、1 回ごとに会話の型の分（67。2026-12-26 の vLLM の数と tokenizer の数の差）を足す
- 偽の推論先（tests/t91_fake.py）で通したときの実際の回数・token も出す
- --r3（追補2 §5）：r3 の練習用 50 組（求めの質問は need_id ごと・一文のまま）の回数と token。幅のほかに、参考として
  ファイルの種類（need_type）と条件（need_condition）のとおりに AI が答えたときの数も出す（数えるためだけ。AI には渡さない）
使い方:  python scripts/t91_count.py --tokenizer <tokenizer.json> [--input local/t88/input.json] [--r3] [--json 出力のファイル]
（--input は手元だけ。人の文は出さない。出力は数だけ）"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402

TEMPLATE_OVERHEAD = 67


def counter(path):
    if not path:
        return lambda s: len(s), 0
    from tokenizers import Tokenizer
    tk = Tokenizer.from_file(path)
    return lambda s: len(tk.encode(s, add_special_tokens=False).ids), TEMPLATE_OVERHEAD


def count_pair(spec, ntok, over):
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    A = {a["id"]: a for a in atoms}
    cands, _info, order = PR.label_candidates(atoms, ("A",), ())
    out = {"atoms": len(atoms), "cands": sum(len(v) for v in order.values()), "by_direction": {}}
    tot = {k: 0 for k in ("need_calls", "need_tokens", "pair_calls_max", "pair_tokens_max", "pair_calls_min", "pair_tokens_min",
                          "negation_only", "machine_kind", "prefilter_max")}
    for pid, _dn, x, _y in PR.LABEL_DIRS:
        keep, drop = QS.need_atoms(atoms, x, F)
        by_need = {}
        for cid in order[pid]:
            by_need.setdefault(cands[cid]["left"], []).append(cid)
        d = {k: 0 for k in tot}
        d["negation_only"] = len(drop)
        for a in keep:
            u = QS.unit(a, F)
            mk = QS.machine_kind(a, META)
            d["need_calls"] += 1
            d["need_tokens"] += ntok(QS.need_prompt(u["sentence"], u["part"], bool(mk))) + over
            d["machine_kind"] += int(bool(mk))
            kinds = [mk] if mk else list(QS.KINDS)
            per = {}
            for k in kinds:
                asked = [c for c in by_need.get(a["id"], []) if k == "関心" or not QS.OFFER_INTEREST_END.search(A[cands[c]["right"]]["text"])]
                nu = u
                tk = {}
                for with_c in (False, True):
                    tk[with_c] = 0
                    for c in asked:
                        ou = QS.unit(A[cands[c]["right"]], F)
                        tk[with_c] += ntok(QS.pair_prompt(nu["sentence"], nu["part"], ou["sentence"], ou["part"], k, with_c)) + over
                per[k] = (len(asked), tk[False], tk[True])
            hi = max(per.values(), key=lambda v: (v[0], v[2]))
            lo = min(per.values(), key=lambda v: (v[0], v[1]))
            d["pair_calls_max"] += hi[0]
            d["pair_tokens_max"] += hi[2]
            d["pair_calls_min"] += lo[0]
            d["pair_tokens_min"] += lo[1]
            d["prefilter_max"] += len(by_need.get(a["id"], [])) - lo[0]
        out["by_direction"][pid] = d
        for k in tot:
            tot[k] += d[k]
    tot["calls_max"] = tot["need_calls"] + tot["pair_calls_max"]
    tot["calls_min_known"] = tot["need_calls"] + tot["pair_calls_min"]
    tot["tokens_max"] = tot["need_tokens"] + tot["pair_tokens_max"]
    tot["tokens_min_known"] = tot["need_tokens"] + tot["pair_tokens_min"]
    out["total"] = tot
    return out


def fake_run(spec, ntok, over):
    """偽の推論先で通したときの回数・token（質問の段だけ・選ぶ段は除く）。"""
    import t91_fake as FK
    from explain_pipeline import runner as RN
    from explain_pipeline import runtime as RT
    cfg = RT.load(env={}, version="explain-v10")
    ep = FK.FakeQ(keep_prompts=True)
    _out, rec = RN.run_pair(spec, ep, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"], select_sha=cfg["prompts"]["select_sha256"],
                            strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg), questions=True)
    qp = [p for p, c in zip(ep.prompts, ep.calls) if c["stage"] != "select"]
    q = rec["counts"]["questions"]
    return {"calls": q["calls"], "tokens": sum(ntok(p) + over for p in qp), "with_c": sum(1 for d in rec["questions"].values()
                                                                                         for p in d["pairs"] if p.get("with_c")),
            "need_kinds_raw": q["need_kinds_raw"]}


def count_r3(pairs, ntok, over, sha=None):
    """r3 の回数と入力の token（求めの質問は need_id ごとに 1 回。組の質問は種類と C で幅）。sha: 質問のファイル（None なら v0.1）。"""
    sha = sha or QS.SHA256
    from explain_pipeline import r3 as R3
    kinds_asked = ("行い", "物など", "両方")
    by_need, order = {}, []
    for p in pairs:
        by_need.setdefault(p["need_id"], []).append(p)
        if p["need_id"] not in order:
            order.append(p["need_id"])
    tot = {"need_calls": 0, "need_tokens": 0, "pair_calls_min": 0, "pair_calls_max": 0, "pair_tokens_min": 0, "pair_tokens_max": 0,
           "pair_calls_file": 0, "pair_tokens_file": 0}
    for nid in order:
        ps = by_need[nid]
        p0 = ps[0]
        mk = R3.machine_kind(p0)
        u = R3.whole(p0["need"])
        tot["need_calls"] += 1
        tot["need_tokens"] += ntok(QS.need_prompt(u["sentence"], u["part"], bool(mk), sha)) + over

        def pair_cost(kind, with_c):
            n, t = 0, 0
            for p in ps:
                if kind != "関心" and QS.OFFER_INTEREST_END.search(p["offer"]):
                    continue
                n += 1
                t += ntok(QS.pair_prompt(p["need"], p["need"], p["offer"], p["offer"], kind, with_c, sha)) + over
            return n, t
        opts = [pair_cost(k, c) for k in ((mk,) if mk else kinds_asked) for c in (False, True)]
        tot["pair_calls_min"] += min(n for n, _ in opts)
        tot["pair_calls_max"] += max(n for n, _ in opts)
        tot["pair_tokens_min"] += min(t for _, t in opts)
        tot["pair_tokens_max"] += max(t for _, t in opts)
        fk = mk or {"物": "物など"}.get(p0["need_type"], p0["need_type"])
        n, t = pair_cost(fk, bool(p0.get("need_condition")))
        tot["pair_calls_file"] += n
        tot["pair_tokens_file"] += t
    tot["calls_min"] = tot["need_calls"] + tot["pair_calls_min"]
    tot["calls_max"] = tot["need_calls"] + tot["pair_calls_max"]
    tot["calls_file"] = tot["need_calls"] + tot["pair_calls_file"]
    tot["tokens_min"] = tot["need_tokens"] + tot["pair_tokens_min"]
    tot["tokens_max"] = tot["need_tokens"] + tot["pair_tokens_max"]
    tot["tokens_file"] = tot["need_tokens"] + tot["pair_tokens_file"]
    return tot


def main():
    args = sys.argv[1:]
    opt = (lambda k: args[args.index(k) + 1] if k in args else None)
    ntok, over = counter(opt("--tokenizer"))
    if "--r3" in args:
        from explain_pipeline import r3 as R3
        sha = None
        if opt("--version"):                                   # 質問のファイルは版の設定から（explain-v11・explain-v11-low は v0.2）
            from explain_pipeline import runtime as RT
            sha = RT.load(env={}, version=opt("--version"))["prompts"]["label_sha256"]
        t = count_r3(R3.load(), ntok, over, sha)
        print(f"r3（{opt('--version') or 'explain-v10'}）: 求めの質問 {t['need_calls']} 回 {t['need_tokens']} token・組の質問 {t['pair_calls_min']}〜{t['pair_calls_max']} 回 "
              f"{t['pair_tokens_min']}〜{t['pair_tokens_max']} token・合計 {t['calls_min']}〜{t['calls_max']} 回 {t['tokens_min']}〜{t['tokens_max']} token"
              f"・ファイルの種類と条件のとおりなら {t['calls_file']} 回 {t['tokens_file']} token")
        if opt("--json"):
            json.dump(t, open(opt("--json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return 0
    from explain_pipeline import synthetic as SY
    specs = [(sid, sp) for sid, sp in SY.all_pairs().items() if sid in ("synS", "synL", "synM_kyomei", "synS10")]
    if opt("--input"):
        import explain_queue as Q
        inp = json.load(open(opt("--input"), encoding="utf-8"))
        x, y = Q.ordered(*inp["order"])
        specs.insert(0, ("input", {"id": "input", "a": inp["people"][x]["input"], "b": inp["people"][y]["input"], "names": [],
                                    "people": {"A": {"name": "", "tag": "x"}, "B": {"name": "", "tag": "y"}}}))
    res = {}
    for sid, sp in specs:
        r = count_pair(sp, ntok, over)
        r["fake"] = fake_run(sp, ntok, over)
        res[sid] = r
        t = r["total"]
        print(f"{sid}: 部品 {r['atoms']}・候補 A {r['cands']}・求めの質問 {t['need_calls']} 回 {t['need_tokens']} token"
              f"・組の質問 {t['pair_calls_min']}〜{t['pair_calls_max']} 回 {t['pair_tokens_min']}〜{t['pair_tokens_max']} token"
              f"・合計 {t['calls_min_known']}〜{t['calls_max']} 回 {t['tokens_min_known']}〜{t['tokens_max']} token"
              f"・偽の推論先 {r['fake']['calls']['total']} 回 {r['fake']['tokens']} token")
    if opt("--json"):
        json.dump(res, open(opt("--json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
