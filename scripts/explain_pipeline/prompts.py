"""プロンプトを組み立てる（ラベル v0.3・選ぶ・まとめる v0.2。v0.1 も残す）。本文は docs/prompts/ のまま（直さない）。
部品の行は「番号〔欄・役目〕文」、候補の行は「番号（cell）：左 × 右」（KAORU×PA の 5 回目・6 回目と同じ）。
ラベル v0.4（指示書90 順3【B】・explain-v09）：候補を小分けにして読ませる（label_batches）。区分けの文字を見せない・ラベルの一覧は
一つ・候補の番号は小分けの中だけの Q01…（決まった種で混ぜた順）。ラベルの定義の文は v0.3 と同じ（並べ方と見せ方だけ変えた）。
質問の方式（指示書91・explain-v10）：ラベルの段の代わりに questions.py が聞く（プロンプトは explanation_questions_v0.1.txt）。
選ぶ段 v0.5：v0.4 にラベルの説明 same_field を足し、組の行と説明から fails_if を外した。same_field は共鳴の目的のときだけ渡す。"""
import hashlib
import os
import random
import re

from . import atoms as AT

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LABEL_FILE = os.path.join(_ROOT, "docs", "prompts", "explanation_label_v0.3.txt")
SELECT_FILE = os.path.join(_ROOT, "docs", "prompts", "explanation_select_v0.2.txt")       # 指示書81 追補1 §3-2
SELECT_FILE_V01 = os.path.join(_ROOT, "docs", "prompts", "explanation_select_v0.1.txt")   # 前の版（残す）
LABEL_SHA256 = "02ec1ca8362431e8caafd0dd59c62e461e532e53ec5632f4d16beb268c7e9f6e"   # prompt_label_v0.3（直さない）
SELECT_SHA256 = "b767abf2c302810b807289562a0f2050399b5af8490a13ab3f69f9bc0d223e70"  # prompt_select_v0.2（v0.1 に「まとめる」の 2 行）
SELECT_SHA256_V01 = "19e818fb98ac905b4e59803c39b6310df0e3c38997e0976206bb6382b8b2022b"  # prompt_select_v0.1（直さない）
SELECT_FILE_V03 = os.path.join(_ROOT, "docs", "prompts", "explanation_select_v0.3.txt")   # 指示書83（explain-v07）
SELECT_SHA256_V03 = "ea02fa7db399cebb032b890549d11d91d6ccb5ddce7f03539e655a3bc07abc15"  # prompt_select_v0.3（v0.1 ＋ 目的ごとに 1 文・中身の言葉・お手本）
SELECT_FILE_V04 = os.path.join(_ROOT, "docs", "prompts", "explanation_select_v0.4.txt")   # 指示書86（explain-v08）
SELECT_SHA256_V04 = "f4b3c466cfd49be17aba438759cd97f65ca54339de09d7cbad40b9f960caa784"  # prompt_select_v0.4（v0.3 ＋ ① の強さの決まり 6〜12・例）
SELECT_FILE_V05 = os.path.join(_ROOT, "docs", "prompts", "explanation_select_v0.5.txt")   # 指示書91（explain-v10）
SELECT_SHA256_V05 = "4f0e88483d83705736e0ae223b118a276cab31b078b38a0401b1ff2324552e78"  # prompt_select_v0.5（v0.4 ＋ same_field・fails_if を外す）
SELECT_FILES = {SELECT_SHA256: SELECT_FILE, SELECT_SHA256_V01: SELECT_FILE_V01,      # 版の設定の sha256 → ファイル（explain-v06 は v0.1）
                SELECT_SHA256_V03: SELECT_FILE_V03, SELECT_SHA256_V04: SELECT_FILE_V04, SELECT_SHA256_V05: SELECT_FILE_V05}
LABEL_FILE_V04 = os.path.join(_ROOT, "docs", "prompts", "explanation_label_v0.4.txt")     # 指示書90 順3【B】（explain-v09）
LABEL_SHA256_V04 = "a26a2aa02898c91112c21df14318b0a8cdcfb8dee78be95f37f171c7c9b5aff7"  # prompt_label_v0.4（v0.3 の定義のまま・小分け・区分けを見せない）
QUESTIONS_FILE = os.path.join(_ROOT, "docs", "prompts", "explanation_questions_v0.1.txt")  # 指示書91（explain-v10。questions.py が読む）
QUESTIONS_SHA256 = "acb05d68bcf5d4056123d4658198219d02bc281fa4a69e35af73fb2403a1b153"  # 質問の方式（指示書91 の文のまま）
QUESTIONS_FILE_V02 = os.path.join(_ROOT, "docs", "prompts", "explanation_questions_v0.2.txt")  # 指示書92（explain-v11。questions.py が読む）
QUESTIONS_SHA256_V02 = "9d48f1408aa80382cdf6f7d6f38ce781bf619d095d34fa10fb673dee3b2e46ed"  # 質問 v0.2（指示書92 の文のまま）
QUESTIONS_FILE_V03 = os.path.join(_ROOT, "docs", "prompts", "explanation_questions_v0.3.txt")  # 指示書95（explain-v12。questions.py が読む）
QUESTIONS_SHA256_V03 = "d0955de90721a68ba0e04b8c661fa730cdc7de4dde9d245ba092ca717d68f97d"  # 質問 v0.3（v0.2 ＋ 節 PAIR R・R・EX R）
LABEL_FILES = {LABEL_SHA256: LABEL_FILE, LABEL_SHA256_V04: LABEL_FILE_V04,             # 版の設定の sha256 → ファイル
               QUESTIONS_SHA256: QUESTIONS_FILE, QUESTIONS_SHA256_V02: QUESTIONS_FILE_V02, QUESTIONS_SHA256_V03: QUESTIONS_FILE_V03}
WRITE_FILE = os.path.join(_ROOT, "docs", "prompts", "explanation_write_v0.1.txt")      # 指示書99（explain-v15 の文を書く段。write.py が読む）
WRITE_SHA256 = "433251ef6c569f1d6b844936a3ea1406392f5956ca3a51daf1a6ceb4b7060620"    # 文を書く段 v0.1（指示書99 §1-3 の文のまま。選ぶ段ではない）
LABEL_BATCHED = (LABEL_SHA256_V04,)                                                      # 小分けで読ませるラベルのプロンプト
# ラベル v0.3 の区分けごとの一覧（v0.4 ではモデルに見せず、機械が答えを確かめるのに使う。合わなければ unclear に下げる）
CELL_LINKS = {"A": ("same_kind", "relational", "partial", "same_interest", "topic_only", "irrelevant", "unclear"),
              "B": ("resolves", "eases", "worsens", "irrelevant", "unclear"),
              "C": ("constrains", "irrelevant", "unclear")}
LINKS_V04 = ("same_kind", "relational", "partial", "same_interest", "topic_only", "resolves", "eases", "worsens", "constrains",
             "irrelevant", "unclear")                                                    # v0.4 の一つの一覧（この並びで見せる）


def label_file(sha):
    """ラベルの段のプロンプトのファイル（設定の sha256 から）。知らない sha256 なら ValueError。"""
    if sha not in LABEL_FILES:
        raise ValueError("知らないラベルの段のプロンプト")
    return LABEL_FILES[sha]


def is_batched(sha):
    return sha in LABEL_BATCHED


def is_questions(sha):
    """ラベルの段が質問の方式か（指示書91・explain-v10。指示書92 の質問 v0.2・explain-v11、指示書95 の質問 v0.3・explain-v12 も）。"""
    return sha in (QUESTIONS_SHA256, QUESTIONS_SHA256_V02, QUESTIONS_SHA256_V03)


def is_select_v05(sha):
    """選ぶ段 v0.5（組の行に fails_if を書かない・same_field を共鳴の目的に渡す）。"""
    return sha == SELECT_SHA256_V05


def select_file(sha):
    """選ぶ段のプロンプトのファイル（設定の sha256 から）。知らない sha256 なら ValueError。"""
    if sha not in SELECT_FILES:
        raise ValueError("知らない選ぶ段のプロンプト")
    return SELECT_FILES[sha]


BOUND_USE = ("resolves",)       # 目的の欄が無い人の縛り（足りないもの）× 相手の力：説明に使うラベル（指示書81 追補1 §3-3）
USE = ("same_kind", "relational", "partial", "same_interest")     # 選ぶ段に渡すラベル（確かめの後）
USE_RESONANCE_FIELD = USE + ("same_field",)                          # 選ぶ段 v0.5：共鳴の目的には same_field も渡す（指示書91 §5）
# ラベルの段の向き：(番号, 向きの文, 求める側, 相手)。一人目（A）が N、二人目（B）が O
LABEL_DIRS = (("N_by_O", "N_need_met_by_O（左が {N} の部品、右が {O} の部品）", "A", "B"),
              ("O_by_N", "O_need_met_by_N（左が {O} の部品、右が {N} の部品）", "B", "A"))
# 選ぶ段：(番号, 求める側, 相手, ラベルの向き)。選ぶ段では求める側を N と呼ぶ
SELECT_DIRS = (("A_need", "A", "B", "N_by_O"), ("B_need", "B", "A", "O_by_N"))


def template(path, sha):
    t = open(path, encoding="utf-8").read()
    got = hashlib.sha256(t.encode("utf-8")).hexdigest()
    if got != sha:
        raise ValueError(f"プロンプトの sha256 が違う: {os.path.basename(path)}")
    return t


def role_text(a):
    return {"側": "側", "縛り": f"縛り（bound.{a['bound']}）", "力": "力", "関心": "関心", "文脈": "文脈", "未分類": "未分類"}[a["kind"]]


def numbering(atoms, role):
    """部品の番号（N01・O01…）。role は 人の印 → "N"・"O"。"""
    num, cnt = {}, {"N": 0, "O": 0}
    for a in atoms:
        r = role[a["who"]]
        cnt[r] += 1
        num[a["id"]] = f"{r}{cnt[r]:02d}"
    return num


def atom_lines(atoms, num, role, r):
    return [f"{num[a['id']]}〔{role[a['who']]}{a['field'][1:].split('#')[0]}・{role_text(a)}〕{a['text']}" for a in atoms if role[a["who"]] == r]


def label_candidates(atoms, cells=("A", "B", "C"), bound_for=()):
    """候補（番号 → 候補）・向きごとの数・向きごとの候補の番号の並び。ラベル v0.3 と v0.4 で同じ番号（C001…）。
    cells: 並べる候補の種類（本番は A だけ。指示書81 §1。B・C を作るコードは残し、ここで切る）。
    bound_for: 目的の欄が無い人（"A"・"B"）。B を切っていても、その人についてだけ「縛り（足りないもの）× 相手の力」を並べる
    （指示書81 追補1 §3-3。スイッチを入れたときだけ渡す）。"""
    cands, info, order, c = {}, {}, {}, 0
    for pid, _dname, x, y in LABEL_DIRS:
        cs, info[pid] = AT.candidates(atoms, x, y)
        order[pid] = []
        for cell in ("A", "B", "C"):
            pick = cs[cell] if cell in cells else []
            if cell == "B" and "B" not in cells and x in bound_for:
                pick = [(l, r) for l, r in cs["B"] if l.get("bound") == "lack"]
            for left, right in pick:
                c += 1
                cid = f"C{c:03d}"
                cands[cid] = {"pair": cid, "dir": pid, "cell": cell, "left": left["id"], "right": right["id"]}
                order[pid].append(cid)
        info[pid]["cells"] = {k: len(v) for k, v in cs.items()}
    return cands, info, order


def label_prompts(atoms, cells=("A", "B", "C"), bound_for=()):
    """ラベルの段のプロンプト 2 つ（v0.3。向きごとに 1 回）。返り値: (prompts {向き: 文}, cands {番号: 候補}, info {向き: 数})。"""
    tpl = template(LABEL_FILE, LABEL_SHA256)
    role = {"A": "N", "B": "O"}
    num = numbering(atoms, role)
    n_lines, o_lines = atom_lines(atoms, num, role, "N"), atom_lines(atoms, num, role, "O")
    cands, info, order = label_candidates(atoms, cells, bound_for)
    prompts = {}
    for pid, dname, _x, _y in LABEL_DIRS:
        rows = [f"{cid}（{cands[cid]['cell']}）：{num[cands[cid]['left']]} × {num[cands[cid]['right']]}" for cid in order[pid]]
        body = (tpl.replace("@@DIRECTION@@", dname).replace("@@N_ATOMS@@", "\n".join(n_lines))
                .replace("@@O_ATOMS@@", "\n".join(o_lines)).replace("@@CANDS@@", "\n".join(rows)))
        assert "@@" not in body
        prompts[pid] = body
    return prompts, cands, info


def _split(n, size):
    """n 個を size 以下の、大きさのそろった塊に分ける（11 個なら 6・5）。返り値: 塊の大きさの並び。"""
    k = -(-n // size)
    return [n // k + (1 if i < n % k else 0) for i in range(k)]


def label_batches(atoms, cells=("A", "B", "C"), bound_for=(), size=10, seed=0):
    """ラベル v0.4 の小分け（指示書90 順3【B】）。返り値: (batches {向き: [小分け]}, cands, info)。
    - 同じ左の部品（求めるもの・縛り）の候補を 1 つにまとめ、size を超えるときは、大きさのそろった塊に分ける
    - まとめた候補の並びは、決まった種で混ぜる（区分けの続きにしない）。番号は小分けの中だけの Q01…
    - 小分けのプロンプトには、その回の候補に出てくる部品だけを並べる（人・向き・役目は v0.3 と同じ書き方で残す）
    - 区分けの文字（A・B・C）は、プロンプトにも答えの形にも入れない。小分けの items（Q 番号 → C 番号）から機械が引く
    小分け: {"id": "N_by_O.01", "dir", "left", "items": [(Q 番号, C 番号)], "atoms": [部品の id], "prompt"}"""
    tpl = template(LABEL_FILE_V04, LABEL_SHA256_V04)
    role = {"A": "N", "B": "O"}
    num = numbering(atoms, role)
    pos = {a["id"]: i for i, a in enumerate(atoms)}
    cands, info, order = label_candidates(atoms, cells, bound_for)
    out = {}
    for pid, dname, _x, _y in LABEL_DIRS:
        groups = {}
        for cid in order[pid]:
            groups.setdefault(cands[cid]["left"], []).append(cid)
        bs = []
        for left, cids in groups.items():
            cids = list(cids)
            random.Random(f"label-v0.4:{seed}:{pid}:{left}").shuffle(cids)
            at = 0
            for n in _split(len(cids), size):
                part, at = cids[at:at + n], at + n
                items = [(f"Q{j + 1:02d}", cid) for j, cid in enumerate(part)]
                ids = sorted({cands[c]["left"] for _q, c in items} | {cands[c]["right"] for _q, c in items}, key=pos.get)
                sub = [a for a in atoms if a["id"] in ids]
                rows = [f"{q}：{num[cands[c]['left']]} × {num[cands[c]['right']]}" for q, c in items]
                body = (tpl.replace("@@DIRECTION@@", dname).replace("@@N_ATOMS@@", "\n".join(atom_lines(sub, num, role, "N")))
                        .replace("@@O_ATOMS@@", "\n".join(atom_lines(sub, num, role, "O"))).replace("@@CANDS@@", "\n".join(rows)))
                assert "@@" not in body
                bs.append({"id": f"{pid}.{len(bs) + 1:02d}", "dir": pid, "left": left, "items": items, "atoms": ids, "prompt": body})
        out[pid] = bs
    return out, cands, info


def swap_no(t):
    """{N} と {O} を入れ替える（ラベルの段は一人目が N。選ぶ段で二人目が求める側のとき）。"""
    return str(t or "").replace("{N}", "\0").replace("{O}", "{N}").replace("\0", "{O}")


def purposes(atoms, F, META, who, bound_for=(), same_field=False):
    """選ぶ段とカードが使う、who の目的の並び。目的の欄が無い人で bound_for に入っていれば、縛られているもの（足りないもの）を
    「求めるもの」として 1 つ足す（purpose_id N.bound）。各要素に side_ids と use（説明に使うラベル）を付ける。
    same_field（選ぶ段 v0.5）：共鳴の目的の use に same_field を足す（補完の目的には渡さない。指示書91 §5）。"""
    out = []
    for p in AT.purposes_of(F, META, who):
        use = USE_RESONANCE_FIELD if same_field and p["kind"] == "共鳴" else USE
        out.append({**p, "pid": f"N.purpose.p{p['n']}" if p["field"] else "N.need", "side_ids": AT.side_ids_of(atoms, who, p),
                    "cell": "A", "use": use})
    if who in bound_for and not any(p["field"] for p in out):
        ids = [a["id"] for a in atoms if a["who"] == who and a["kind"] == "縛り" and a.get("bound") == "lack"]
        if ids:
            out.append({"n": str(len(out) + 1), "field": None, "title": "", "kind": "補完", "needs": [], "pid": "N.bound",
                        "side_ids": ids, "cell": "B", "use": BOUND_USE, "bound": True})
    return out


def select_prompts(atoms, labels, F, META, bound_for=(), file=None, sha=None):
    """選ぶ・まとめるの段のプロンプト 2 つ。labels は checks.check_labels の返り値（確かめの後）。
    返り値: (prompts {番号: 文}, pairs {組の番号: 組}, meta {番号: {num, purposes}})。
    file・sha を渡せば、その版のプロンプト（6 回目と比べるときの v0.1）。"""
    tpl = template(file or SELECT_FILE, sha or SELECT_SHA256)
    v05 = is_select_v05(sha)                                     # 組の行に fails_if を書かない・共鳴の目的に same_field を渡す
    A = {a["id"]: a for a in atoms}
    prompts, pairs, meta, pc = {}, {}, {}, 0
    for pid, nw, ow, src_dir in SELECT_DIRS:
        role = {nw: "N", ow: "O"}
        num = numbering(atoms, role)
        lines = {r: atom_lines(atoms, num, role, r) for r in ("N", "O")}
        blocks, pinfo = [], []
        for p in purposes(atoms, F, META, nw, bound_for, same_field=v05):
            side_ids = p["side_ids"]
            must_atoms = [a for a in side_ids if META.get(A[a]["field"].split("#")[0], {}).get("必須")]
            pref = p["pid"]
            mine = sorted((v for v in labels.values() if v["cand"]["dir"] == src_dir and v["cand"]["cell"] == p["cell"]
                           and v["cand"]["left"] in side_ids and v["final"] in p["use"]), key=lambda v: v["cand"]["pair"])
            rows, mine_ids = [], []
            for v in mine:
                pc += 1
                pno = f"P{pc:03d}"
                R = A[v["cand"]["right"]]
                basis = R.get("basis") or ("関心" if R["kind"] == "関心" else "")
                fi = v["lab"].get("fails_if") or ""
                fi = swap_no(fi) if nw == "B" else fi
                pairs[pno] = {"pair": pno, "prompt": pid, "purpose": pref, "cand": v["cand"]["pair"], "left": v["cand"]["left"],
                              "right": v["cand"]["right"], "label": v["final"], "basis": basis}
                mine_ids.append(pno)
                rows.append(f"  - {pno}：求める側 {num[v['cand']['left']]} × 相手 {num[v['cand']['right']]}・{v['final']}・{basis}" +
                            ("" if v05 else f"・fails_if：{fi}"))
            head = (f"## 目的 {pref}（{p['kind']}）「{p['title']}」" if p["field"] else
                    f"## 目的 {pref}（{p['kind']}。目的の欄が無い人なので、縛られているもの〔bound の足りないもの〕を、求めるものとして扱う）"
                    if p.get("bound") else
                    f"## 目的 {pref}（{p['kind']}。目的の欄が無い人なので、求めている相手の文〔necessity〕を目的として扱う）")
            must = "・".join(num[a] for a in must_atoms) or "なし"
            nec = "・".join(num[a] for a in side_ids if A[a]["field"].startswith(nw + ".necessity."))
            blocks.append(head + f"\n- 欠かせない要素（部品の番号）：{must}\n- 必要の部品：{nec}\n- ラベルの付いた組：\n" + ("\n".join(rows) or "  - なし"))
            pinfo.append({"purpose_id": pref, "n": p["n"], "kind": p["kind"], "side_ids": side_ids, "must_atoms": must_atoms, "pairs": mine_ids})
        body = (tpl.replace("@@N_ATOMS@@", "\n".join(lines["N"])).replace("@@O_ATOMS@@", "\n".join(lines["O"]))
                .replace("@@PURPOSES_AND_PAIRS@@", "\n\n".join(blocks)))
        assert "@@" not in body
        prompts[pid] = body
        meta[pid] = {"num": num, "purposes": pinfo}
    return prompts, pairs, meta


_PH = re.compile(r"@@[A-Z_]+@@")


def placeholders(path):
    return sorted(set(_PH.findall(open(path, encoding="utf-8").read())))
