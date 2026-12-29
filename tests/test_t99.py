"""指示書99【実験】10 回目：段5 を小さくした explain-v15（write.py）と、PC で 6 組を流す道（run_t99.py・render_t99.py）の確かめ。テスト 700〜711。
テストの中の架空の文（data/explanation_bench/synthetic_v1.json の 5 組と、このファイルで書いた架空の二人）と、偽の llama-server だけを使う。
モデルは動かさない。KAORU×PA の役は、このファイルで書いた架空の二人（5 組のどこにも無い文）。r4 のファイルは使わない・求めない。

700 explain-v15：既定ではない・段4 の設定は explain-v14 と同じ・鍵・書く段の設定の確かめ・本番の流れは起動で断る
701 送るプロンプトに、選んだ組の二つの一文と見る部分のほかの文・名前・番号が入らない（6 組とも）
702 synL の取り違え（見る人の文を who に入れた答え）は形 B になる。① に AI の答えの言い方が出ない
703 1-1 の選び方・1-2 の状態（目的の文の「一部」は出ない・同じ関心だけの補完は出ない・2 組目は欄も相手も違う・並べる順・
    欠けがあっても open で出る・根拠に出た要素は「分からないこと」に出ない・選べなければ not_covered）
704 形 A の確かめ 1〜6・C1・C2b が、それぞれ外れたとき形 B になる。形 B も外れたとき、最後の文になる（目的の説明は消さない）
705 C1（この版）：書く段の型の終わりは C1 に当たらない。ほかの版の C1 は前のまま
706 run_t99：6 組がこの順に流れる。9 回目の 3 組は段4 をサーバーに送らない（9 回目の答えのまま・9 回目の記録は書き換えない）・
    --check は何も聞かない・1 回だけ
707 9 回目の答えと合わないときは止まる（その組の答えを残さない・--resume でも流さない）
708 サーバーが落ちたら止まり、--resume で途中の組をはじめから流す（止めずに流したのと同じ）
709 --check：使う部品（fugashi・unidic-lite・jsonschema）が無ければ、入れる命令を出して止まる。9 回目の記録が無ければ止まる
710 render_t99：形 A・形 B を上下に並べる・使えなかった形 A の 1 行・外れた理由は架空の組だけ・fictional_for_claude.html は架空の 5 組で
    KAORU×PA の役の文が無い（KAORU×PA のフォルダを開かない）・PowerShell に文が無い・画面に数値が無い
711 explain-v06〜v14・p81 の鍵と動き・本番の画面の部品は main と同じ。本番の流れは run_t99 を呼ばない。README 10 回目・config.toml [t99]
"""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests"), EXP]

import t91_fake as FK  # noqa: E402
from explain_pipeline import atoms as AT  # noqa: E402
from explain_pipeline import card as CD  # noqa: E402
from explain_pipeline import fields as FL  # noqa: E402
from explain_pipeline import guards as GD  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402
from explain_pipeline import questions as QS  # noqa: E402
from explain_pipeline import runner as RN  # noqa: E402
from explain_pipeline import runtime as RT  # noqa: E402
from explain_pipeline import synthetic as SY  # noqa: E402
from explain_pipeline import write as WR  # noqa: E402
from test_t93 import FakeLlama  # noqa: E402
from test_t94 import GPU  # noqa: E402
from test_t95 import EXTRA, KEYS_MAIN  # noqa: E402
from test_t96 import KEY_V12, KEY_V13, _spy, _strip  # noqa: E402
from test_t97 import KEY_V14  # noqa: E402
from test_t98 import COUNT_RE, TEMPLATES_MAIN, _components, _visible  # noqa: E402

KEY_V15 = "explain-v15:30665fde8e13e58d5882766034f1810cd8e2b19c2a9692386951b25d543fd203"
NAMES = ("架空の一", "架空の二")
FIVE = ("synS", "synL", "synM", "synS10", "synM_kyomei")
ORDER6 = ("synS", "synL", "synM", "synS10", "synM_kyomei", "kaoru_pa")
# KAORU×PA の役（このファイルで書いた架空の二人。5 組のどこにも無い文）
ROLE = {"a": {"id": "role-a", "schema_version": "v5",
              "purposes": [{"purpose_id": "p1", "向かう先": "古い木造の長屋を直して、週末に近所の人が集まれる場所にしたい", "手段": "",
                            "必要像": [{"文": "建具や床の修繕を、自分の手で続けてきた人", "必須": True, "型": "経験"},
                                     {"文": "集まりの段取りや、近所への声かけを引き受けてくれる人", "必須": False, "型": "経験"}]}],
              "与え像": [{"型": "経験", "文": "畑で野菜を育て、季節ごとに収穫を祝う会を開いてきました。"}],
              "関心": [{"文": "古い農具の手入れに関心がある人"}],
              "現状": {"持っているもの": "広い土間のある空き家。"}, "supporting_material": {}},
        "b": {"id": "role-b", "schema_version": "v5",
              "purposes": [{"purpose_id": "p1", "向かう先": "近所の子どもに、野菜を育てる楽しさを伝える場を開きたい", "手段": "",
                            "必要像": [{"文": "畑や庭で、作物を育てたことのある人", "必須": True, "型": "経験"}]}],
              "与え像": [{"型": "経験", "文": "長いあいだ、家の建具や床の修繕を手がけてきました。"},
                       {"型": "申告", "文": "町内の集まりでは、段取りや声かけをよく引き受けます。"}],
              "関心": [{"文": "古い建物を残していくことに関心がある人"}],
              "現状": {"縛られているもの": "平日は夜しか時間が取れません。"}, "supporting_material": {}}}
WRITE_HEAD = WR.template().split("@@")[0]


# ── 偽のサーバー（質問の段・選ぶ段は test_t98 と同じ答え。書く段は見る部分を整えた答え。mode で崩す） ─────────
def wparse(prompt):
    """書く段のプロンプト → 相手・求めの一文と見る部分。"""
    b = FK._between
    os_ = b(prompt, "相手の文：「", "」\n　見る部分：「")
    op = b(prompt, "相手の文：「" + os_ + "」\n　見る部分：「", "」\n求めの文：「")
    ns = b(prompt, "求めの文：「", "」\n　見る部分：「")
    np_ = b(prompt, "求めの文：「" + ns + "」\n　見る部分：「", "」\n「見る部分」を整えます")
    return {"os": os_, "op": op, "ns": ns, "np": np_}


def write_answer(prompt, mode=None):
    """書く段の偽の答え（JSON の文）。mode：None（見る部分を整えた答え）・mixup（見る人の文を who に入れる取り違え）・
    bad_json・long・who_end・need_end・absent・nopart・neg・name・digit・contact。"""
    w = wparse(prompt)
    cut = (lambda t: WR.clean(t))
    who = cut(w["op"]) if cut(w["op"]).endswith("人") else cut(w["op"]) + "人"
    need = cut(w["np"]) if cut(w["np"]).endswith(("こと", "人")) else cut(w["np"]) + "こと"
    if mode == "mixup":
        who = cut(w["np"]) + "人"
    elif mode == "bad_json":
        return '{"who": "' + who[:4]
    elif mode == "long":
        who = who + "架" * 81
    elif mode == "who_end":
        who = who[:-1] + "方"
    elif mode == "need_end":
        need = need + "です"
    elif mode == "absent":
        who = "星空の観察を続けてきた" + who
    elif mode == "nopart":
        who = "人"
    elif mode == "neg":
        who = who[:-1] + "ではない人"
    elif mode == "name":
        who = NAMES[0] + "さんと" + who
    elif mode == "digit":
        who = "7 年" + who
    elif mode == "contact":
        who = "fake@example.com の" + who
    return json.dumps({"who": who, "need": need}, ensure_ascii=False)


class Fake99(FakeLlama):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        i = self.server.posts
        self.server.posts += 1
        if i in self.server.drop:                                    # 答えずに接続を断つ（落ちた・返事をしないサーバーの代わり）
            self.close_connection = True
            return
        body = json.loads(raw)
        prompt = body["messages"][0]["content"]
        self.server.bodies.append(body)
        if prompt.startswith(WRITE_HEAD):
            text, finish = write_answer(prompt, self.server.mode), "stop"
        else:
            _, text, finish = FK.answer(prompt)
        self._send({"choices": [{"message": {"content": text}, "finish_reason": finish}],
                    "timings": {"prompt_n": len(prompt) // 2, "prompt_ms": 5.0, "predicted_n": len(text) // 2, "predicted_ms": 20.0,
                                "predicted_per_second": 40.0}})


def _serve(drop=(), mode=None):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake99)
    srv.daemon_threads, srv.bodies, srv.posts, srv.drop, srv.mode = True, [], 0, set(drop), mode
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


class FakeW(FK.FakeQ):
    """runner にじかに渡す偽の推論先：質問の段は tests/t91_fake.py、書く段は write_answer（mode・番号ごとの mode）。"""

    def __init__(self, mode=None, per=None, **kw):
        super().__init__(**kw)
        self.mode, self.per, self.wn = mode, per or {}, 0

    def complete(self, prompt, max_tokens, schema=None, **kw):
        if prompt.startswith(WRITE_HEAD):
            assert schema and schema["name"] == WR.SCHEMA_NAME and schema["schema"] == WR.SCHEMA and max_tokens == WR.MAX_TOKENS
            self.wn += 1
            if self.prompts is not None:
                self.prompts.append(prompt)
            self.calls.append({"stage": "write", "schema": "write", "max_tokens": max_tokens})
            return {"text": write_answer(prompt, self.per.get(self.wn, self.mode)), "reasoning": None, "finish_reason": "stop",
                    "usage": {}, "timings": None, "t_send": 0.0, "t_end": 0.0}
        return super().complete(prompt, max_tokens, schema, **kw)


def _role_spec():
    return {"id": "kaoru_pa", "a": ROLE["a"], "b": ROLE["b"], "names": list(NAMES),
            "people": {"A": {"name": NAMES[0], "tag": "t-a"}, "B": {"name": NAMES[1], "tag": "t-b"}}}


def _specs6():
    P = SY.all_pairs()
    return [P[p] for p in FIVE] + [_role_spec()]


def _v15():
    return RT.load(env={}, version="explain-v15")


def _run15(spec, ep):
    cfg = _v15()
    return RN.run_pair(spec, ep, direction_parallel=False, max_tokens=1000, cells=RT.cells(cfg), label_sha=cfg["prompts"]["label_sha256"],
                       select_sha=cfg["prompts"]["select_sha256"], bound_for_no_purpose=RT.bound_for_no_purpose(cfg),
                       strip_label_words=RT.strip_label_words(cfg), guards=RT.guards(cfg), questions=RT.questions(cfg),
                       question_max_tokens=1000, write=RT.write(cfg), write_max_tokens=RT.write_max_tokens(cfg))


def _chosen(out):
    return [(pid, p, c) for pid, res in out["write"].items() for p in res for c in p["chosen"]]


# ── 700 ─────────────────────────────────────────────────────────────────────────
def test_t700_v15_version(monkeypatch):
    import explanation as X
    cfg = _v15()
    assert RT.load(env={})["version"]["id"] == "explain-v07" and cfg["version"]["id"] == "explain-v15"      # 既定ではない
    assert RT.version_key(cfg, X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == KEY_V15
    assert RT.write(cfg) == WR.WRITE_VERSION == "w99-v1" and RT.write_max_tokens(cfg) == WR.MAX_TOKENS == 300
    assert cfg["prompts"]["select_sha256"] == WR.SHA256 == PR.WRITE_SHA256
    assert hashlib.sha256(open(WR.FILE, "rb").read()).hexdigest() == WR.SHA256
    txt = open(os.path.join(ROOT, "docs", "instructions", "99.md"), encoding="utf-8").read()
    assert open(WR.FILE, encoding="utf-8").read().rstrip("\n") in txt                  # 指示書99 §1-3 の文のまま
    import run_t99
    rows = run_t99.stage4_rows(cfg)
    assert all(ok for _n, ok, _d in rows), rows                                          # 段4 の設定は explain-v14 と同じ
    v14 = RT.load(env={}, version="explain-v14")
    for k in ("label_sha256",):
        assert cfg["prompts"][k] == v14["prompts"][k]
    assert RT.version_record(cfg, "local_http")["questions"] == RT.version_record(v14, "local_http")["questions"]
    assert RT.version_record(cfg, "local_http")["write"] == {"rules": "w99-v1", "prompt_sha256": WR.SHA256,
                                                             "schema_sha256": WR.SCHEMA_SHA256, "max_tokens": 300}
    lines = (lambda v: [x for x in open(RT.VERSIONS[v], encoding="utf-8").read().splitlines() if x.strip() and not x.startswith("#")])
    diff = sorted(set(lines("explain-v15")) ^ set(lines("explain-v14")))
    assert [d.split("=")[0].strip() for d in diff] == ["id", "id", "select_sha256", "select_sha256", "write", "write_max_tokens"]
    for bad in ({"write": "w99-v2"}, {"write": ""}, {"write_max_tokens": 300, "write": ""}):        # 書く段の設定の確かめ
        c = copy.deepcopy(cfg)
        c["pipeline"].update(bad)
        with pytest.raises(ValueError):
            RT.write(c)
    c = copy.deepcopy(v14)
    c["pipeline"]["write"] = "w99-v1"
    with pytest.raises(ValueError):                                                      # 選ぶ段のプロンプトのまま書く段にしない
        RT.write(c)
    c = copy.deepcopy(cfg)
    c["pipeline"]["questions"] = ""
    with pytest.raises(ValueError):
        RT.write(c)
    spec = SY.all_pairs()["synS"]
    with pytest.raises(ValueError):                                                      # runner も同じ
        RN.run_pair(spec, FakeW(), cells=("A",), label_sha=cfg["prompts"]["label_sha256"], select_sha=WR.SHA256, questions="q95-v3")
    with pytest.raises(ValueError):
        RN.run_pair(spec, FakeW(), cells=("A",), label_sha=cfg["prompts"]["label_sha256"], select_sha=PR.SELECT_SHA256_V05,
                    questions="q95-v3", write="w99-v1")
    import explain_service as XSV                                                        # 本番の流れは explain-v15 を起動で断る
    monkeypatch.setenv("POX_EXPLAIN_BACKEND", "local_http")
    monkeypatch.setenv("POX_EXPLAIN_VERSION", "explain-v15")
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT", "http://127.0.0.1:1")
    monkeypatch.setenv("POX_EXPLAIN_ENDPOINT_KEY", "x" * 32)
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)
    with pytest.raises(SystemExit):
        XSV.startup_check()
    monkeypatch.setattr(XSV, "_CFG", None, raising=False)


# ── 701 ─────────────────────────────────────────────────────────────────────────
def test_t701_prompt_has_only_two_sentences():
    tpl = WR.template()
    fixed = re.split(r"@@[A-Z_]+@@", tpl)
    places = re.findall(r"@@([A-Z_]+)@@", tpl)
    assert places == ["OFFER_SENTENCE", "OFFER_PART", "NEED_SENTENCE", "NEED_PART"]
    seen = 0
    for spec in _specs6():
        ep = FakeW(keep_prompts=True)
        out, rec = _run15(spec, ep)
        sent = [p for p, c in zip(ep.prompts, ep.calls) if c["stage"] == "write"]
        ch = _chosen(out)
        assert len(sent) == len(ch) == rec["counts"]["write"]["calls"] > 0, spec["id"]
        names = [n for n in (spec.get("names") or []) + [spec["people"][w]["name"] for w in ("A", "B")] if n]
        for prompt, (_pid, _p, c) in zip(sent, ch):
            vals, rest = [], prompt
            assert rest.startswith(fixed[0])
            rest = rest[len(fixed[0]):]
            for piece in fixed[1:]:
                if piece:
                    i = rest.index(piece)
                    vals.append(rest[:i])
                    rest = rest[i + len(piece):]
                else:
                    vals.append(rest)
                    rest = ""
            assert rest == ""
            assert vals == [c["ou"]["sentence"], c["ou"]["part"], c["nu"]["sentence"], c["nu"]["part"]]   # 二つの一文と見る部分だけ
            assert c["ou"]["part"] in c["ou"]["sentence"] and c["nu"]["part"] in c["nu"]["sentence"]
            assert prompt == WR.prompt(c["nu"], c["ou"])
            assert not [n for n in names if n in prompt]                                 # 名前が無い
            assert not re.search(r"\b[NOPCQ]\d{2,}|\{[NO]\}|C\d{3}|[AB]\.(purpose|necessity|offer|interest|state)", prompt)   # 番号・記号・欄が無い
            assert not re.search(r"[0-9０-９]", "".join(vals))                          # 架空の文に数字は無い（番号も入れない）
            seen += 1
    assert seen >= 12


# ── 702 ─────────────────────────────────────────────────────────────────────────
def test_t702_synl_mixup_goes_to_form_b():
    spec = SY.all_pairs()["synL"]
    good, _ = _run15(spec, FakeW())
    bad, rec = _run15(spec, FakeW(mode="mixup"))
    gc, bc = _chosen(good), _chosen(bad)
    assert [c["cand"] for *_x, c in gc] == [c["cand"] for *_x, c in bc]                # 選んだ組は同じ（AI の答えは選びに使わない）
    assert any(c["used"] == "A" for *_x, c in gc)
    mixed = [c for *_x, c in bc if WR.clean(c["nu"]["part"]) not in WR.clean(c["ou"]["part"])]
    assert mixed
    for c in mixed:
        assert c["a"] is None and c["used"] == "B" and c["sentence"] == c["b"]
        assert "3" in c["a_fail"] or "C2b" in c["a_fail"]
        assert c["ai_who"].startswith(WR.clean(c["nu"]["part"]))
    for who in ("A", "B"):
        card = bad["cards"][who]
        for p in card["purposes"] + card["reverse_purposes"]:
            t = (p.get("meaning") or {}).get("text") or ""
            for c in mixed:
                assert c["ai_who"] not in t                                              # ① に取り違えた言い方が出ない
    assert rec["counts"]["write"]["used"].get("B", 0) >= len(mixed)


# ── 703 ─────────────────────────────────────────────────────────────────────────
def _mat(sid):
    spec = SY.all_pairs()[sid]
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    cands, _info, lp = PR.label_candidates(atoms, ("A",), ())
    return F, META, atoms, cands


def _lab(cands, picks):
    return {cid: {"cand": cands[cid], "link": lab, "final": lab} for cid, lab in picks.items()}


def _cands_of(F, META, atoms, cands, who="A", field_part=None, offer_kind=None):
    A = {a["id"]: a for a in atoms}
    ldir = dict((d[1], d[3]) for d in PR.SELECT_DIRS)[who]
    out = []
    for cid, c in cands.items():
        L, R = A[c["left"]], A[c["right"]]
        if c["dir"] != ldir or L["who"] != who or c["cell"] != "A":
            continue
        if field_part and field_part not in L["field"]:
            continue
        if offer_kind and R["kind"] != offer_kind:
            continue
        out.append(cid)
    return out, ldir


def test_t703_choose_and_state():
    F, META, atoms, cands = _mat("synL")
    A = {a["id"]: a for a in atoms}
    nec, ldir = _cands_of(F, META, atoms, cands, field_part=".necessity.")
    pur, _ = _cands_of(F, META, atoms, cands, field_part=".purpose.")
    assert nec and pur
    plan = (lambda labels: WR.plan("A_need", "A", ldir, labels, atoms, F, META))
    assert [p["status"] for p in plan({})] == ["not_covered"]                            # 選べなければ「分かりません」
    p0 = plan(_lab(cands, {pur[0]: "partial"}))[0]                                       # 目的の文の「一部」は出ない
    assert p0["status"] == "not_covered" and not p0["candidates"]
    p1 = plan(_lab(cands, {nec[0]: "partial"}))[0]                                       # 求める相手の「一部」は出る
    assert p1["status"] in ("explained", "open") and p1["chosen"][0]["cand"] == nec[0]
    p2 = plan(_lab(cands, {nec[0]: "same_interest"}))[0]                                 # 補完は同じ関心だけでは出さない
    assert p2["status"] == "not_covered" and p2["candidates"]
    two = [c for c in nec if A[cands[c]["left"]]["field"] != A[cands[nec[0]]["left"]]["field"]
           and cands[c]["right"] != cands[nec[0]]["right"]]
    if two:                                                                                # 同じ関心が上に並んでも、1 組目は同じ関心でない組
        p2 = plan(_lab(cands, {nec[0]: "same_interest", two[0]: "same_kind"}))[0]
        assert [c["label"] for c in p2["chosen"]] == ["same_kind", "same_interest"]
    assert WR.choose("補完", [{"label": "same_interest", "field": "f1", "offer": "o1"},
                             {"label": "same_kind", "field": "f2", "offer": "o2"}]) == [
        {"label": "same_kind", "field": "f2", "offer": "o2"}, {"label": "same_interest", "field": "f1", "offer": "o1"}]
    assert WR.choose("補完", [{"label": "same_interest", "field": "f1", "offer": "o1"},
                             {"label": "same_interest", "field": "f2", "offer": "o2"}]) == []
    assert WR.choose("共鳴", [{"label": "same_interest", "field": "f1", "offer": "o1"}]) == [{"label": "same_interest", "field": "f1", "offer": "o1"}]
    p3 = plan(_lab(cands, {nec[0]: "same_field"}))[0]                                    # 補完に同じ領域の行いは候補にしない
    assert not p3["candidates"]
    for lab in ("irrelevant", "unclear", "excluded"):
        assert not plan(_lab(cands, {nec[0]: lab}))[0]["candidates"]
    # 2 組目：欄も相手の部品も 1 組目と違うもの。同じ関心は 2 組目になれる
    fields = {}
    for cid in nec:
        fields.setdefault(WR._field(A[cands[cid]["left"]]), []).append(cid)
    musts = [f for f in fields if META.get(f, {}).get("必須")]
    opt = [f for f in fields if not META.get(f, {}).get("必須")]
    assert len(fields) >= 2 and musts
    f1, f2 = musts[0], next(f for f in fields if f != musts[0])
    c1 = fields[f1][0]
    same_offer = next((c for c in fields[f2] if cands[c]["right"] == cands[c1]["right"]), None)
    other = next(c for c in fields[f2] if cands[c]["right"] != cands[c1]["right"])
    same_field = next((c for c in fields[f1][1:] if cands[c]["right"] != cands[c1]["right"]), None)
    picks = {c1: "same_kind", other: "same_interest"}
    if same_offer:
        picks[same_offer] = "same_kind"
    if same_field:
        picks[same_field] = "same_kind"
    p = plan(_lab(cands, picks))[0]
    assert [c["cand"] for c in p["chosen"]] == [c1, other]
    assert p["chosen"][0]["field"] != p["chosen"][1]["field"] and p["chosen"][0]["offer"] != p["chosen"][1]["offer"]
    # 並べる順：求める相手の文が先・必須が先・ラベルの順（補完は同じ→一部→補う）
    if opt:
        co = fields[opt[0]][0]
        p = plan(_lab(cands, {co: "same_kind", c1: "partial"}))[0]
        assert p["chosen"][0]["cand"] == c1                                              # 必須が先（ラベルより先に比べる）
    p = plan(_lab(cands, {c1: "relational", fields[f1][1] if len(fields[f1]) > 1 else other: "same_kind"}))[0]
    assert p["chosen"][0]["label"] == "same_kind"
    p = plan(_lab(cands, {pur[0]: "same_kind", c1: "relational"}))[0]
    assert p["chosen"][0]["cand"] == c1                                                  # 求める相手の文が、目的の文より先
    # 欠けがあっても出す（open・missing_must）。根拠に出た要素は「分からないこと」に並べない
    if opt:
        co = fields[opt[0]][0]
        p = plan(_lab(cands, {co: "same_kind"}))[0]
        assert p["status"] == "open" and set(p["missing"]) == set(musts)
        unk_fields = {WR._field(A[a]) for a in p["unknown"]}
        assert opt[0] not in unk_fields and set(musts) <= unk_fields
    p = plan(_lab(cands, {fields[f][0]: "same_kind" for f in fields}))[0]
    assert p["status"] == "explained" and not p["missing"] and not p["unknown"]
    # 共鳴：同じ関心が先・同じ領域の行いも候補・目的の文の「一部」は出ない
    F, META, atoms, cands = _mat("synM_kyomei")
    who = next(w for w in ("A", "B") if any(p["kind"] == "共鳴" for p in PR.purposes(atoms, F, META, w)))
    allc, ldir = _cands_of(F, META, atoms, cands, who=who)
    A = {a["id"]: a for a in atoms}
    nec = [c for c in allc if ".necessity." in A[cands[c]["left"]]["field"]]
    assert len(nec) >= 2
    pid = f"{who}_need"
    p = WR.plan(pid, who, ldir, _lab(cands, {nec[0]: "same_kind", nec[-1]: "same_field"}), atoms, F, META)[0]
    assert p["kind"] == "共鳴" and nec[-1] in p["candidates"]
    p = WR.plan(pid, who, ldir, _lab(cands, {nec[0]: "same_kind", nec[-1]: "same_interest"}), atoms, F, META)[0]
    assert p["chosen"][0]["cand"] == nec[-1] and p["chosen"][0]["label"] == "same_interest"
    purc = [c for c in allc if ".purpose." in A[cands[c]["left"]]["field"]]
    if purc:
        assert not WR.plan(pid, who, ldir, _lab(cands, {purc[0]: "partial"}), atoms, F, META)[0]["candidates"]
    # 条件の印が違う・分からないの組と、否定の句だけの求めの組は、runner が渡さない（選ばない）
    spec = SY.all_pairs()["synL"]
    out, rec = _run15(spec, FakeW())
    held = {p["cand"] for d in rec["questions"].values() for p in d["pairs"] if p["condition_flag"] in QS.HOLD or p["label"] == "excluded"}
    assert not held & {c["cand"] for *_x, c in _chosen(out)}


# ── 704 ─────────────────────────────────────────────────────────────────────────
NU = {"sentence": "地域の子どもに、星空を見せる観望会を開きたい。", "part": "星空を見せる観望会を開きたい"}
OU = {"sentence": "天体望遠鏡を三台持っていて、組み立ても教えられます。", "part": "天体望遠鏡を三台持っていて"}
OU_NEG = {"sentence": "望遠鏡は持っていないが、星の話はできます。", "part": "星の話はできます"}
C0 = {"label": "same_kind", "basis": "経験"}


def _r(who, need, finish="stop"):
    return {"text": json.dumps({"who": who, "need": need}, ensure_ascii=False), "finish_reason": finish}


def test_t704_checks_each_go_to_form_b():
    ok = WR.assemble("補完", C0, NU, OU, _r("天体望遠鏡を三台持っている人", "星空を見せる観望会を開くこと"), ())
    assert ok["used"] == "A" and ok["a_fail"] == [] and ok["sentence"] == ok["a"]
    assert ok["a"] == "{O}は、天体望遠鏡を三台持っている人で、{N}の「星空を見せる観望会を開くこと」という求めに、関われる可能性があります。"
    assert ok["b"] == "{O}は「天体望遠鏡を三台持っていて」と書いていて、{N}の「星空を見せる観望会を開きたい」という求めに、関われる可能性があります。"
    bad = {"1": [{"text": None}, {"text": "{\"who\": \"天体"}, {"text": "[]"}, _r("", "星空を見せる観望会を開くこと"),
                 _r("天体望遠鏡を三台持っている人" + "架" * 80, "星空を見せる観望会を開くこと"),
                 _r("天体望遠鏡を三台持っている人", "星空を見せる観望会を開くこと", finish="length")],
           "2": [_r("天体望遠鏡を三台持っている方", "星空を見せる観望会を開くこと"), _r("天体望遠鏡を三台持っている人", "星空を見せる観望会です")],
           "3": [_r("大型の天体望遠鏡を三台持っている人", "星空を見せる観望会を開くこと"),
                 _r("天体望遠鏡を三台持っている人", "夜空を見せる観望会を開くこと")],
           "4": [_r("組み立ても教えられる人", "星空を見せる観望会を開くこと")],
           "6": [_r("天体望遠鏡をあなたに三台貸せる人", "星空を見せる観望会を開くこと")]}
    for check, rs in bad.items():
        for r in rs:
            x = WR.assemble("補完", C0, NU, OU, r, ())
            assert x["a"] is None and check in x["a_fail"] and x["used"] == "B" and x["sentence"] == x["b"], (check, r)
    x = WR.assemble("補完", C0, NU, OU, _r("大きな天体望遠鏡を三台持っている人", "星空を見せる観望会を開くこと"), ())
    assert x["used"] == "A"            # 確かめ 3 は guards.content（名詞・動詞）で比べる。連体詞・形容詞・副詞を足した答えは通る（報告99 に書いた）
    x = WR.assemble("補完", C0, NU, OU, _r("天体望遠鏡を三台持っている人", "星空を見せる観望会を開くこと"), ("望遠鏡",))   # 6：名前
    assert "6" in x["a_fail"]
    x = WR.assemble("補完", C0, NU, OU_NEG, _r("星の話ができる人", "星空を見せる観望会を開くこと"), ())             # 5：否定が消えた
    assert x["a"] is None and "5" in x["a_fail"]
    x = WR.assemble("補完", C0, NU, OU, _r("天体望遠鏡を三台持っていない人", "星空を見せる観望会を開くこと"), ())     # 5：否定が増えた
    assert x["a"] is None and "5" in x["a_fail"]
    x = WR.assemble("補完", C0, NU, OU_NEG, _r("望遠鏡は持っていないが星の話はできる人", "星空を見せる観望会を開くこと"), ())
    assert x["used"] == "A"                                                               # 否定が元の一文のとおりなら通る
    ou_d = {"sentence": "望遠鏡を2台持っています。", "part": "望遠鏡を2台持っています"}
    x = WR.assemble("補完", C0, NU, ou_d, _r("望遠鏡を2台持っている人", "星空を見せる観望会を開くこと"), ())
    assert x["used"] == "A"                                                               # 組の句にある数字は通る
    x = WR.assemble("補完", C0, NU, ou_d, _r("望遠鏡を3台持っている人", "星空を見せる観望会を開くこと"), ())
    assert x["a"] is None and {"3", "6"} & set(x["a_fail"])
    x = WR.assemble("補完", C0, NU, OU, _r("fake@example.com の天体望遠鏡を三台持っている人", "星空を見せる観望会を開くこと"), ())
    assert x["a"] is None and "6" in x["a_fail"]
    # C1：補完に共鳴だけの終わり（AI の言い方で終わりは変えられないが、型の確かめとして当てる）
    assert WR.c1_hit("補完", "{O}は、…で、{N}の「…」という求めに、同じ関心を持つ相手になれる可能性があります。")
    assert not WR.c1_hit("補完", ok["a"]) and not WR.c1_hit("共鳴", WR.FALLBACK)
    # C2b：相手の側に、相手の元の一文に無い語
    assert WR.c2b_hit("{O}は、星空を見せる人で、{N}の「…」という求めに、関われる可能性があります。", OU["sentence"])
    assert not WR.c2b_hit(ok["a"], OU["sentence"]) and WR.c2b_hit("{N}の「…」", OU["sentence"])
    # 形 B も外れたら最後の文（目的の説明は消さない）
    x = WR.assemble("補完", C0, NU, OU, _r("天体望遠鏡を三台持っている人", "星空を見せる観望会を開くこと"), ("天体望遠鏡",))
    assert x["used"] == "fallback" and x["b_fail"] and x["sentence"] == WR.FALLBACK
    assert WR.meaning([WR.FALLBACK, WR.FALLBACK]) == (WR.FALLBACK, [0, 1])
    assert WR.meaning([ok["a"], WR.FALLBACK]) == (ok["a"] + WR.FALLBACK, [0, 1])
    # 1-4 の表の終わり
    t = {("補完", "same_kind", "経験"): ("求め", WR.END_RELATE), ("補完", "same_kind", "資源"): ("求め", WR.END_PROVIDE),
         ("補完", "partial", "経験"): ("求め", WR.END_PART), ("補完", "relational", "申告"): ("求め", WR.END_PROVIDE),
         ("補完", "same_interest", "関心"): ("求め", WR.END_RELATE), ("共鳴", "same_interest", "関心"): ("関心", WR.END_SAME_INTEREST),
         ("共鳴", "same_field", ""): ("関心", WR.END_SAME_FIELD), ("共鳴", "same_kind", "経験"): ("関心", WR.END_RELATE),
         ("共鳴", "partial", "経験"): ("関心", WR.END_RELATE), ("共鳴", "relational", "資源"): ("関心", WR.END_RELATE)}
    for k, v in t.items():
        assert WR.ending(*k) == v, k
    assert WR.clean("「星」の話。 ") == "『星』の話"


def test_t704_through_runner_form_b_and_fallback():
    spec = SY.all_pairs()["synS10"]
    good, _ = _run15(spec, FakeW())
    assert all(c["used"] == "A" for *_x, c in _chosen(good))
    for mode, check in (("bad_json", "1"), ("long", "1"), ("who_end", "2"), ("need_end", "2"), ("absent", "3"), ("nopart", "4"),
                        ("neg", "5"), ("name", "6"), ("digit", "6"), ("contact", "6")):
        out, rec = _run15({**spec, "names": list(NAMES)}, FakeW(mode=mode))
        cs = [c for *_x, c in _chosen(out)]
        assert cs and all(c["a"] is None and check in c["a_fail"] and c["used"] == "B" for c in cs), mode
        assert rec["counts"]["write"]["form_a_fail"].get(check, 0) == len(cs)
        for who in ("A", "B"):                                                           # 目的の説明は消えない（形 B で出る）
            got = [p["status"] for p in out["cards"][who]["purposes"] + out["cards"][who]["reverse_purposes"]]
            want = [p["status"] for p in good["cards"][who]["purposes"] + good["cards"][who]["reverse_purposes"]]
            assert got == want
    # 形 B も外れる（相手の見る部分に名前がある）→ 最後の文
    w = _chosen(good)[0][2]
    name = WR.clean(w["ou"]["part"])[:3]
    out, rec = _run15({**spec, "names": [name]}, FakeW())
    fb = [c for *_x, c in _chosen(out) if name in c["ou"]["part"]]
    assert fb and all(c["used"] == "fallback" and c["sentence"] == WR.FALLBACK for c in fb)
    assert rec["counts"]["write"]["fallback"] == len([c for *_x, c in _chosen(out) if c["used"] == "fallback"]) >= 1


# ── 705 ─────────────────────────────────────────────────────────────────────────
def test_t705_c1_for_v15_only():
    for kind in ("補完", "共鳴"):
        for lab in WR.ORDER[kind]:
            for basis in WR.BASIS_ORDER:
                for t in (WR.form_a(kind, lab, basis, "架空の人", "架空のこと"), WR.form_b(kind, lab, basis, "架空", "架空")):
                    assert not WR.c1_hit(kind, t), (kind, lab, basis)
        assert not WR.c1_hit(kind, WR.FALLBACK)
    # 今までの C1（ほかの版）は前のまま：共鳴の「関われる」は当たる
    assert any(e in WR.FALLBACK for e in GD.COMPLEMENT_ENDS)
    spec = SY.all_pairs()["synM_kyomei"]
    out, rec = _run15(spec, FakeW())
    F, META = FL.pair_fields(spec["a"], spec["b"])
    atoms = AT.build_atoms(F, META)
    hit = 0
    for who in ("A", "B"):
        card = out["cards"][who]
        res = [p for p in card["purposes"] + card["reverse_purposes"] if p["kind"] == "共鳴" and p.get("meaning")]
        hit += sum(1 for p in res if any(e in p["meaning"]["text"] for e in GD.COMPLEMENT_ENDS))
        cnt, new_cnt = GD.new_counts(), GD.new_counts()
        GD.guard_card(copy.deepcopy(card), who, F, META, atoms, cnt, [])                  # 前の C1（ほかの版）
        GD.guard_card(copy.deepcopy(card), who, F, META, atoms, new_cnt, [], c1_ends=WR.C1_ENDS)
        assert new_cnt["c1"] == 0
        assert cnt["c1"] == sum(1 for p in res if any(e in p["meaning"]["text"] for e in GD.COMPLEMENT_ENDS))
    assert rec["counts"]["guards"]["cards"]["A"]["c1"] == 0 and rec["counts"]["guards"]["cards"]["B"]["c1"] == 0
    assert hit >= 1                                                                       # 共鳴の「関われる」は、前の C1 なら落ちていた


# ── 706〜709：run_t99 ─────────────────────────────────────────────────────────────
def _mods(tmp_path, monkeypatch):
    import run_t96
    import run_t98
    import run_t99
    for m in (run_t98, run_t96, run_t99):
        monkeypatch.setattr(m, "LOCAL", str(tmp_path))
    for m in (run_t98, run_t99):
        monkeypatch.setattr(m, "gpu_sample", lambda *a, **k: dict(GPU))
        monkeypatch.setattr(m, "mem_sample", lambda *a, **k: {"mem_usage": "1GiB / 7GiB"})
        monkeypatch.setattr(m, "container_args", lambda *a, **k: ["-m", "/models/x", *EXTRA])
    return run_t98, run_t99


def _setup(tmp_path, monkeypatch, url, done="届いた"):
    """手元の local/ を作る：前に取った入力（架空の二人）・8 回目の記録と採点（偽のサーバーの props で作った同じ設定）。
    その上で 9 回目（run_t98）を偽のサーバーで流しておく。返り値: (run_t98, run_t99)。"""
    from run_t88 import props
    from run_t95 import decoding
    import run_t97
    run_t98, run_t99 = _mods(tmp_path, monkeypatch)
    os.makedirs(tmp_path / "t88", exist_ok=True)
    json.dump({"order": ["u2", "u1"], "people": {"u1": {"input": ROLE["a"], "name": NAMES[0]}, "u2": {"input": ROLE["b"], "name": NAMES[1]}}},
              open(tmp_path / "t88" / "input.json", "w", encoding="utf-8"), ensure_ascii=False)
    c97 = run_t97.load_t97({})
    mm, e = c97["model"], c97["engine"]
    os.makedirs(tmp_path / "t97" / "r4", exist_ok=True)
    json.dump({"versions": {"model": {k: mm[k] for k in ("official", "revision", "file", "sha256", "quant")},
                            "engine": {k: e[k] for k in ("name", "commit", "build", "image")}, "server": c97["server"],
                            "server_extra": c97["server_extra"], "generation": c97["generation"], "server_props": props(url)},
               "decoding": decoding(c97), "questions_prompt_sha256": c97["prompts"]["label_sha256"], "rules": "q95-v3", "version_key": "t97:x"},
              open(tmp_path / "t97" / "r4" / "record.json", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"rules_version": "q95-v3", "result": done}, open(tmp_path / "t97" / "score_r4.json", "w", encoding="utf-8"), ensure_ascii=False)
    assert run_t98.main(["--url", url]) == 0
    return run_t98, run_t99


def _tree(folder):
    return {os.path.relpath(os.path.join(dp, f), folder): hashlib.sha256(open(os.path.join(dp, f), "rb").read()).hexdigest()
            for dp, _d, fs in os.walk(folder) for f in fs}


def _files(folder):
    return {n: open(os.path.join(folder, n), "rb").read() for n in sorted(os.listdir(folder))}


def test_t706_six_pairs_replay_and_once(tmp_path, monkeypatch, capsys):
    srv, url = _serve()
    try:
        run_t98, run_t99 = _setup(tmp_path, monkeypatch, url)
        before98 = _tree(tmp_path / "t98")
        n98 = srv.posts
        opened = _spy(monkeypatch)
        assert run_t99.main(["--check", "--url", url]) == 0 and srv.posts == n98       # --check は AI に何も聞かない
        assert not (tmp_path / "t99" / "record.json").exists()
        capsys.readouterr()
        assert run_t99.main(["--url", url]) == 0
        out = capsys.readouterr().out
        n = srv.posts
        for extra in ([], ["--resume"]):                                              # 1 回だけ（流し終えたら、やり直さない）
            with pytest.raises(SystemExit):
                run_t99.main(["--url", url, *extra])
        assert srv.posts == n
    finally:
        srv.shutdown()
    assert _tree(tmp_path / "t98") == before98                                         # 9 回目の記録は書き換えない
    assert not [p for p in opened if isinstance(p, str) and p.endswith("r4_test.json")]
    root = tmp_path / "t99"
    rec = json.load(open(root / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["done"] == list(ORDER6) and rec["version_key"].startswith("t99:")
    assert rec["questions_version"] == "explain-v15" and rec["rules"] == "q95-v3" and rec["write_rules"] == "w99-v1"
    assert all(rec["same_as_t98"].values()) and rec["reused"] == ["synS", "synL", "kaoru_pa"]
    assert rec["pipeline"] == {"cells": ["A"], "questions": "q95-v3", "strip_label_words": True, "bound_for_no_purpose": False,
                               "guards": "g89-v1", "write": "w99-v1", "write_max_tokens": 300}
    sent = srv.bodies[n98:]
    kinds = ["write" if b["messages"][0]["content"].startswith(WRITE_HEAD) else "q" for b in sent]
    calls = [json.loads(x) for x in open(root / "run_calls.jsonl", encoding="utf-8")]
    assert [c["stage"] for c in calls] == ["write" if k == "write" else "question" for k in kinds]
    pairs = [c["pair"] for c in calls]
    assert [p for i, p in enumerate(pairs) if i == 0 or pairs[i - 1] != p] == list(ORDER6)   # この順
    for c, b, k in zip(calls, sent, kinds):
        if c["pair"] in ("synS", "synL", "kaoru_pa"):
            assert k == "write"                                                           # 9 回目の組は段4 を送らない
        assert b["max_tokens"] == (300 if k == "write" else 1000)
        assert b["response_format"]["json_schema"]["name"] == ("write" if k == "write" else b["response_format"]["json_schema"]["name"])
        if k == "write":
            assert b["response_format"]["json_schema"]["schema"] == WR.SCHEMA
        assert b["cache_prompt"] is False and b["chat_template_kwargs"] == {"enable_thinking": False} and b["temperature"] == 0
    cfg = run_t99.load_t99({})
    specs = run_t99.specs(cfg, run_t98.read_input()[0], run_t98.fictional_source(cfg)[0])
    assert [s["id"] for s in specs] == list(ORDER6)
    for s in specs:
        name = s["id"]
        r = json.load(open(root / name / "record.json", encoding="utf-8"))
        o = json.load(open(root / name / "outputs.json", encoding="utf-8"))
        assert sorted(os.listdir(root / name)) == ["behind.json", "cards.json", "outputs.json", "record.json"]
        assert r["state"] == "done" and r["calls"] <= r["max_calls"] and r["calls"] == sum(1 for c in calls if c["pair"] == name)
        ep = FakeW(keep_prompts=True)
        want, wrec = _run15(s, ep)                                                       # explain-v15 を runner でじかに流したのと同じ
        assert _strip(o["write"]) == _strip(want["write"]) and o["cards"] == want["cards"]
        if name in ("synS", "synL", "kaoru_pa"):
            r98 = json.load(open(tmp_path / "t98" / name / "record.json", encoding="utf-8"))
            o98 = json.load(open(tmp_path / "t98" / name / "outputs.json", encoding="utf-8"))
            assert r["stage4"] == "9 回目の答え" and r["record"]["replayed_from"]["questions"] == sum(
                1 for q in r98["record"]["requests"] if q["stage"] == "label")
            assert {k: v for k, v in o["label"].items()} == {k: v for k, v in o98["label"].items()}
            assert r["labels"] == r98["labels"] and r["labels_model"] == r98["labels_model"]
            assert r["calls"] == r["write"]["calls"]
        else:
            assert r["stage4"] == "流した" and r["replayed"] == 0 and r["calls"] > r["write"]["calls"]
        b = json.load(open(root / name / "behind.json", encoding="utf-8"))
        assert set(b["write"]) == {"A_need", "B_need"}
    for k in ("形 A：通った", "外れた理由", "目的ごとの状態", "C2b", "C1 ", "段5 ", "段4 は 9 回目の答え"):
        assert k in out, k


def test_t707_replay_mismatch_stops(tmp_path, monkeypatch, capsys):
    srv, url = _serve()
    try:
        run_t98, run_t99 = _setup(tmp_path, monkeypatch, url)
        o = tmp_path / "t98" / "synL" / "outputs.json"
        d = json.load(open(o, encoding="utf-8"))
        r = json.load(open(tmp_path / "t98" / "synL" / "record.json", encoding="utf-8"))
        q = next(q for q in r["record"]["requests"] if q["stage"] == "label" and q["question"]["kind"] == "pair")
        ans = json.loads(d["label"][q["id"]]["text"])
        flip = {QS.YES: QS.NO, QS.NO: QS.YES, QS.UNK: QS.YES}
        for k in list(ans):
            if not k.endswith("_quote") and ans[k] in flip:
                ans[k] = flip[ans[k]]
        d["label"][q["id"]]["text"] = json.dumps(ans, ensure_ascii=False)              # 9 回目の答えを 1 つ崩した写し（テストの中だけ）
        json.dump(d, open(o, "w", encoding="utf-8"), ensure_ascii=False)
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t99.main(["--url", url])
        out = capsys.readouterr().out
        root = tmp_path / "t99"
        rec = json.load(open(root / "record.json", encoding="utf-8"))
        assert rec["state"] == "error" and rec["error"] == "replay" and rec["done"] == ["synS"]
        assert not (root / "synL").exists() and not (root / "synL.tmp").exists()
        assert run_t99.REPLAY_NG in out
        posts = srv.posts
        with pytest.raises(SystemExit):
            run_t99.main(["--url", url, "--resume"])                                    # 続きでも流さない
        assert srv.posts == posts
    finally:
        srv.shutdown()
    rp = run_t99.Replay98(str(tmp_path / "t98" / "synS"), None)                          # 9 回目より多く聞けば止まる
    rp.i = len(rp.saved)
    with pytest.raises(run_t99.ReplayMismatch):
        rp.complete("架空", 1000, schema={"name": "q_need", "schema": {}})
    rp.i = 0
    with pytest.raises(run_t99.ReplayMismatch):                                          # 形が違えば止まる
        rp.complete("架空", 1000, schema={"name": "違う形", "schema": {}})
    with pytest.raises(run_t99.ReplayMismatch):                                          # 選ぶ段は送らない
        rp.complete("架空", 1000)


def test_t708_server_down_and_resume(tmp_path, monkeypatch, capsys):
    srv, url = _serve()
    try:
        _r98, run_t99 = _setup(tmp_path / "a", monkeypatch, url)
        assert run_t99.main(["--url", url]) == 0
    finally:
        srv.shutdown()
    want = {n: json.load(open(tmp_path / "a" / "t99" / n / "outputs.json", encoding="utf-8")) for n in ORDER6}
    srv, url = _serve()
    b = tmp_path / "b"
    try:
        _r98, run_t99 = _setup(b, monkeypatch, url)
        n98 = srv.posts
        nS = json.load(open(tmp_path / "a" / "t99" / "synS" / "record.json", encoding="utf-8"))["calls"]
        nL = json.load(open(tmp_path / "a" / "t99" / "synL" / "record.json", encoding="utf-8"))["calls"]
        first = n98 + nS + nL + 5                                                        # synM（初めての組）の 6 回目で断つ
        srv.drop = {first}
        capsys.readouterr()
        with pytest.raises(SystemExit):
            run_t99.main(["--url", url])
        out = capsys.readouterr().out
        root = b / "t99"
        rec = json.load(open(root / "record.json", encoding="utf-8"))
        assert rec["state"] == "error" and rec["error"] == "server" and rec["done"] == ["synS", "synL"]
        assert rec["segments"][-1]["server_error"]["pair"] == "synM" and not (root / "synM").exists()
        assert run_t99.SERVER_DOWN in out
        done = {n: _files(root / n) for n in ("synS", "synL")}
        with pytest.raises(SystemExit):
            run_t99.main(["--url", url])                                                 # --resume でなければ流さない
        assert run_t99.main(["--url", url, "--resume"]) == 0
    finally:
        srv.shutdown()
    assert {n: _files(root / n) for n in ("synS", "synL")} == done                      # 終わった組は流し直さない
    for n in ORDER6:
        assert _strip(json.load(open(root / n / "outputs.json", encoding="utf-8"))) == _strip(want[n])   # 止めずに流したのと同じ
    rec = json.load(open(root / "record.json", encoding="utf-8"))
    assert rec["state"] == "done" and rec["resumes"] == 1


def test_t709_check_stops(tmp_path, monkeypatch, capsys):
    import run_t99
    missing, cmd = run_t99.packages(find=lambda m: None if m == "jsonschema" else object())
    assert missing == ["jsonschema"] and cmd.startswith("py -3.11 -m pip install ") and '"jsonschema>=4.0"' in cmd
    missing, cmd = run_t99.packages(find=lambda m: None)
    assert missing == ["fugashi", "unidic-lite", "jsonschema"] and '"fugashi==1.5.2"' in cmd and '"unidic-lite==1.0.8"' in cmd
    assert run_t99.packages() == ([], None)                                               # この環境には入っている
    srv, url = _serve()
    try:
        _r98, run_t99 = _setup(tmp_path, monkeypatch, url)
        n = srv.posts
        real = run_t99.packages
        monkeypatch.setattr(run_t99, "packages", lambda: real(find=lambda m: None if m == "unidic_lite" else object()))
        for extra in (["--check"], []):
            capsys.readouterr()
            with pytest.raises(SystemExit):
                run_t99.main(["--url", url, *extra])
            out = capsys.readouterr().out
            assert "入っていない：unidic-lite" in out and 'py -3.11 -m pip install "unidic-lite==1.0.8"' in out
        monkeypatch.setattr(run_t99, "packages", real)
        cases = []
        r98 = tmp_path / "t98" / "record.json"
        raw = open(r98, "rb").read()
        cases.append(("9 回目の記録", lambda: os.remove(r98), lambda: open(r98, "wb").write(raw)))
        p = tmp_path / "t98" / "kaoru_pa" / "outputs.json"
        rawp = open(p, "rb").read()
        cases.append(("9 回目の KAORU×PA", lambda: os.remove(p), lambda: open(p, "wb").write(rawp)))
        d = json.loads(raw)
        d["input_sha256"] = "0" * 64
        cases.append(("9 回目の入力", lambda: open(r98, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False)),
                      lambda: open(r98, "wb").write(raw)))
        d2 = json.loads(raw)
        d2["decoding"] = {**d2["decoding"], "top_k": 40}
        cases.append(("送る設定", lambda: open(r98, "w", encoding="utf-8").write(json.dumps(d2, ensure_ascii=False)), lambda: open(r98, "wb").write(raw)))
        sc = tmp_path / "t97" / "score_r4.json"
        cases.append(("8 回目の採点", lambda: json.dump({"rules_version": "q95-v3", "result": "届かなかった"}, open(sc, "w", encoding="utf-8")),
                      lambda: json.dump({"rules_version": "q95-v3", "result": "届いた"}, open(sc, "w", encoding="utf-8"))))
        for row, broke, fix in cases:
            broke()
            for extra in (["--check"], []):
                capsys.readouterr()
                with pytest.raises(SystemExit):
                    run_t99.main(["--url", url, *extra])
                assert f"合わない  {row}：" in capsys.readouterr().out, row
            fix()
        assert srv.posts == n and not (tmp_path / "t99" / "record.json").exists()
        assert run_t99.main(["--check", "--url", url]) == 0
    finally:
        srv.shutdown()


# ── 710 ─────────────────────────────────────────────────────────────────────────
def _role_texts():
    P = SY.all_pairs()
    fic = json.dumps([P[p] for p in FIVE], ensure_ascii=False)
    out = set()
    for side in ("a", "b"):
        for v in json.dumps(ROLE[side], ensure_ascii=False).split('"'):
            for s in re.split(r"[。、]", v):
                if len(s) >= 6 and s not in fic:
                    out.add(s)
    return out


def _texts(min_len=8):
    out = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and len(x) >= min_len:
            out.add(x)
    for s in _specs6():
        walk(s["a"])
        walk(s["b"])
    return out


def test_t710_render(tmp_path, monkeypatch, capsys):
    srv, url = _serve(mode=None)
    try:
        _r98, run_t99 = _setup(tmp_path, monkeypatch, url)
        srv.mode = None
        capsys.readouterr()
        assert run_t99.main(["--check", "--url", url]) == 0
        assert run_t99.main(["--url", url]) == 0
        import render_t99 as R
        monkeypatch.setattr(R, "LOCAL", str(tmp_path))
        assert R.main([]) == 0
        out = capsys.readouterr().out
    finally:
        srv.shutdown()
    leaks = [t for t in _texts(8) if t in out] + [n for n in NAMES if n in out]
    assert not leaks                                                                      # PowerShell に文・名前は出さない
    root = tmp_path / "t99"
    pages = [os.path.join(dp, f) for dp, _d, fs in os.walk(root) for f in fs if f.endswith(".html")]
    assert len(pages) == 2 + 6 * 5
    for p in pages:
        v = _visible(open(p, encoding="utf-8").read())
        assert not COUNT_RE.search(v), (p, COUNT_RE.search(v).group(0))
    for name in ORDER6:                                                                   # 形 A・形 B を上下に並べる
        s1 = open(root / "screens" / name / "screen1_A_sees_B.html", encoding="utf-8").read()
        o = json.load(open(root / name / "outputs.json", encoding="utf-8"))
        if any(p["chosen"] for res in o["write"].values() for p in res):
            assert R.HEAD_A in s1 and R.HEAD_B in s1 and s1.index(R.HEAD_A) < s1.index(R.HEAD_B)
            blk = re.search(r'<div class="t99-forms">.*?</div>', s1, re.S).group(0)
            assert re.search(r'class="ex-meaning".*?</p><div class="t99-forms">', s1, re.S)   # ① のすぐ下
            assert "⟦" not in s1 and "{O}" not in blk and "{N}" not in blk
    # 形 A が使えなかった組：「形 A は使えませんでした」。理由は架空の組だけ
    data = R.load_pair(str(root / "synL"))
    k = data["behind"]["write"]["A_need"][0]["chosen"][0]
    k.update(a=None, a_fail=["3", "C2b"])
    s = {f: b for f, _t, b in R.screens(data, "", "", reasons=True)}["screen1_A_sees_B.html"]
    assert R.A_NG in s and "元の一文に無い語・相手の側の語" in s
    s = {f: b for f, _t, b in R.screens(data, "", "", reasons=False)}["screen1_A_sees_B.html"]
    assert R.A_NG in s and "外れた確かめ" not in s
    kp = "".join(open(root / "screens" / "kaoru_pa" / f, encoding="utf-8").read() for f in os.listdir(root / "screens" / "kaoru_pa"))
    assert "外れた確かめ" not in kp
    # 98 の条件の行・別の枠・裏側の一覧はそのまま（同じ関数）
    import render_t98 as R98
    assert R.annotate is R98.annotate and R.held_box is R98.held_box and R.behind_body is R98.behind_body
    # fictional_for_claude.html：架空の 5 組だけ・KAORU×PA のフォルダは開かない
    opened = _spy(monkeypatch)
    path = R.for_claude("")
    assert path and not [p for p in opened if isinstance(p, str) and os.sep + "kaoru_pa" in p]
    text = open(path, encoding="utf-8").read()
    role = _role_texts()
    assert role and any(t in kp for t in role)
    assert not [t for t in role if t in text] and not [n for n in NAMES if n in text]
    for name in FIVE:
        assert f"架空 {name}" in text
    assert R.HEAD_A in text and R.HEAD_B in text
    import shutil
    shutil.rmtree(root / "kaoru_pa")
    shutil.rmtree(root / "screens" / "kaoru_pa")
    assert open(R.for_claude(""), encoding="utf-8").read() == text
    idx = open(root / "index.html", encoding="utf-8").read()
    i = [idx.index(h) for h in ("KAORU×PA の画面", "裏側の一覧", "架空の組")]
    assert i == sorted(i) and "fictional_for_claude.html" in idx


# ── 711 ─────────────────────────────────────────────────────────────────────────
def test_t711_keys_behavior_components_readme(tmp_path, monkeypatch):
    import explanation as X
    for v, k in {**KEYS_MAIN, "explain-v12": KEY_V12, "explain-v13": KEY_V13, "explain-v14": KEY_V14, "explain-v15": KEY_V15}.items():
        assert RT.version_key(RT.load(env={}, version=v), X.SCHEMA_VERSION, X.RELATION_RULE_VERSION) == k
    assert set(RT.VERSIONS) - {"explain-v16", "explain-v17", "explain-v18"} == set(KEYS_MAIN) | {"explain-v12", "explain-v13", "explain-v14", "explain-v15"}   # v16〜v18 は test_t100〜test_t102
    for v in RT.VERSIONS:                                                                 # explain-v15 のほかは書く段にならない
        assert (RT.write(RT.load(env={}, version=v)) is not None) == (v in ("explain-v15", "explain-v16", "explain-v17", "explain-v18"))   # v16 は指示書100・v17 は指示書101・v18 は指示書102
    assert _components(False) == (23, TEMPLATES_MAIN)                                    # 本番の画面のテンプレートは main と同じ（表示は test_t100 の 716）
    # explain-v14 の動き：書く段を通らず、前と同じ選ぶ段のプロンプトを送る（偽の推論先）
    v14 = RT.load(env={}, version="explain-v14")
    spec = SY.all_pairs()["synS"]
    ep = FK.FakeQ(keep_prompts=True)
    out, rec = RN.run_pair(spec, ep, direction_parallel=False, max_tokens=6144, cells=RT.cells(v14), label_sha=v14["prompts"]["label_sha256"],
                           select_sha=v14["prompts"]["select_sha256"], bound_for_no_purpose=RT.bound_for_no_purpose(v14),
                           strip_label_words=RT.strip_label_words(v14), guards=RT.guards(v14), questions=RT.questions(v14), question_max_tokens=1000)
    assert "write" not in out and "write" not in rec["counts"] and "select_ok" in rec["counts"]
    assert [c["schema"] for c in ep.calls].count(None) == len(PR.SELECT_DIRS)
    assert not [p for p in ep.prompts if p.startswith(WRITE_HEAD)]
    import importlib
    for m in ("runner", "runtime"):                                                       # ほかの版は write.py を読まずに動く
        src = open(os.path.join(ROOT, "scripts", "explain_pipeline", f"{m}.py"), encoding="utf-8").read()
        assert not re.search(r"^from \. import write", src, re.M), m
    importlib.import_module("explain_pipeline.hf_job")
    for d in ("src", "scripts/explain_pipeline", "templates"):                           # 本番の流れは 10 回目の一式を呼ばない
        for dp, _ds, fs in os.walk(os.path.join(ROOT, d)):
            for f in fs:
                if f.endswith((".py", ".html")):
                    t = open(os.path.join(dp, f), encoding="utf-8").read()
                    assert "run_t99" not in t and "render_t99" not in t and "t88_nemotron_pc" not in t, f
    assert "run_t99" not in open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    # README 10 回目・config.toml [t99]
    text = open(os.path.join(EXP, "README.md"), encoding="utf-8").read()
    sec = text.split("## 10 回目（指示書99）")[1].split("\n---\n")[0]
    blocks = re.findall(r"```powershell\n(.*?)```", sec, re.S)
    assert all(len(b.strip().splitlines()) == 1 for b in blocks)                          # 1 つの枠に 1 行
    run = ["cd $HOME\\pox-t88", "git switch main", "git pull --ff-only", "git log -1 --oneline", "cd scripts\\experiments\\t88_nemotron_pc",
           "py start_server.py --t95", "py check_server.py --t95", "py run_t99.py --check", "py run_t99.py", "py render_t99.py",
           "Start-Process $HOME\\pox-t88\\local\\t99\\index.html", "docker stop pox-t88"]
    resume = ["cd $HOME\\pox-t88\\scripts\\experiments\\t88_nemotron_pc", "py start_server.py --t95", "py check_server.py --t95",
              "py run_t99.py --resume"]
    assert [b.strip() for b in blocks][:len(run) + len(resume)] == run + resume
    assert "クリックすると" in sec and "Enter を 1 回押す" in sec and "2 回続けて止まったら" in sec and "fictional_for_claude.html" in sec
    assert "r4 のファイルは使いません" in sec and "KAORU×PA の画面と裏側の一覧は渡しません" in sec and "段4 は聞き直しません" in sec
    assert "py -3.11 -m pip install" in sec and "形 A" in sec and "形 B" in sec
    from t88_common import load_config
    cfg = load_config({})
    assert cfg["t99"] == {"version": "explain-v15", "question_max_tokens": 1000, "out": "t99", "t98": "t98",
                          "source": cfg["t98"]["source"], "source_sha256": cfg["t98"]["source_sha256"], "mem_every": 10}
    assert cfg["t98"]["questions_version"] == "explain-v14" and cfg["t95"]["server_extra"] == EXTRA       # 9 回目・起動の設定は前のまま
    src = open(os.path.join(EXP, "run_t99.py"), encoding="utf-8").read() + open(os.path.join(EXP, "render_t99.py"), encoding="utf-8").read()
    assert "r4_test.json" not in src
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    assert not [f for f in tracked if f.startswith("local/")]
