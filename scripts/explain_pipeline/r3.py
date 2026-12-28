"""r3 の練習用 50 組を、質問の方式（explain-v10・追補1 の後）で流す（指示書91 追補2 §2・§3 の 1・2）。本番の流れからは呼ばれない。

- ファイル：data/explanation_bench/r3/r3_practice.json（架空の文だけ。sha256 を固定。試験用 r3_test.json は置かない・読まない）
- 一文と「見る部分」は、どちらも求め・相手の文の全体（節に切らない。2 文あってもまとめて渡す）
- 求めの質問：need_id ごとに 1 回（はじめて出てきたときに聞く）。種類を機械で決めるもの（need_source が「補完の目的」→ 行い・
  「共鳴の目的」→ 関心・「〜に関心（興味）がある人」→ 関心）は N3 だけを聞く（explain-v10 と同じ）
- 組の質問：explain-v10 と同じ関数（questions.ask_need・ask_pair）。種類は AI の答えで選ぶ（ファイルの need_type は使わない）。
  先に外す・語句の確かめ・判定表・条件の印も同じ。部品に切る・関門（否定など）は使わない（r3 に入れていないため）
- AI に送る文に入れるのは need と offer だけ。label・need_type・need_condition・offer_field・decided_by・condition_flag・reference は入れない
- 本番では相手の文を節に切ってから聞く。r3 は一文のまま聞くので、節に切ったときの読み分けは、この試しでは分からない
- 記録：組ごとの答え・写した語句・考えた文・2 つのラベル・条件の印・理由・token・時間（架空の文なので残す）と、送った文（呼び出しごと）
- 指示書92（下見の 2 回目）：質問のファイル（sha）と、質問の段だけの考える深さ（effort）を版の設定から渡す（explain-v11・explain-v11-low）。
  無ければ前のまま（質問 v0.1・推論先の設定の深さ。explain-v10）
- 指示書94（試験用を PC で 1 回）：途中で止まったときに続きから流せるように、前に答えた求めの記録を渡せる（needs）。
  渡した求めは聞き直さない。無ければ前のまま
- 指示書95（質問 v0.3・規則 q95-v1・explain-v12）：規則の版は質問のファイル（sha）で決まる。q95-v1 のときは、組の質問の後に
  機械の決まり M1〜M4・判定表の直しを当て、札が 同じ の組にだけ聞き直しの質問 R を別の 1 回で聞く（呼び出しの番号は「{id}.pair.r」）。
  M1 の「相手の部品が関心の欄か」は、ファイルの offer_field（「関心」）から読む（AI には送らない）。v0.1・v0.2 は前のまま"""
import hashlib
import json
import os
import time

from . import questions as QS
from . import runner as RN

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILE = os.path.join(_ROOT, "data", "explanation_bench", "r3", "r3_practice.json")
SHA256 = "c94ae6543d8d5ba6d386468406a982dc0494522b7c38a16b985a9fe195483822"
SENT = ("need", "offer")                                     # AI に送る文に入れる欄（これだけ）
HIDDEN = ("label", "need_type", "need_condition", "offer_field", "decided_by", "condition_flag", "reference")   # 送らない（§2）
MACHINE_SOURCE = {"補完の目的": "行い", "共鳴の目的": "関心"}


def load(path=None):
    """組の一覧。path が無ければ練習用（sha256 が違えば ValueError）。"""
    raw = open(path or FILE, "rb").read()
    if path is None and hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("r3 の練習用の sha256 が違う")
    pairs = json.loads(raw.decode("utf-8"))
    ids = [p["id"] for p in pairs]
    if len(set(ids)) != len(ids):
        raise ValueError("id が重なる")
    return pairs


def whole(t):
    """一文と見る部分を、文の全体にする（節に切らない）。"""
    return {"sentence": t, "part": t, "start": 0, "end": len(t)}


def machine_kind(p):
    """種類を機械で決める求め（explain-v10 の machine_kind と同じ決まり）。ほかは None（N1・N2 を聞く）。"""
    if p.get("need_source") in MACHINE_SOURCE:
        return MACHINE_SOURCE[p["need_source"]]
    if QS.NEED_INTEREST.search(p["need"]):
        return "関心"
    return None


def run(pairs, endpoint, max_tokens, origin=None, clock=time.time, on_call=None, on_pair=None, on_need=None, sha=None, effort=None,
        needs=None, rules=None):
    """組を id の順に流す。endpoint.complete(prompt, max_tokens, schema=…[, effort=…])。
    sha: 質問のファイル（None なら v0.1）。effort: 質問の段だけの reasoning_effort（None なら推論先の設定のまま）。
    on_call(呼び出しの記録)・on_need(求めの記録)・on_pair(組の記録)：1 回ごとに呼ぶ（途中で止まっても、そこまでを書けるように）。
    needs：前に答えた求めの記録 {need_id: 記録}（続きから流すとき・指示書94）。その求めは聞き直さない。返り値の needs にも入る。
    rules：規則の版（指示書96。None なら質問のファイルで決まる。q95-v2 は v0.3 のファイルで R を聞かない）。
    返り値: {"needs": {need_id: 記録}, "pairs": [組の記録], "calls": [呼び出しの記録], "counts": questions.direction_counts の形}。"""
    origin = clock() if origin is None else origin
    sha = sha or QS.SHA256
    calls, needs, pairs_out, quotes = [], dict(needs or {}), [], {}

    def send(call, prompt, name):
        r, rr = RN._call(endpoint, "label", call, prompt, max_tokens, origin, clock, schema={"name": name, "schema": QS.schema(name)},
                         effort=effort)
        c = {"call": call, "schema": name, "max_tokens": max_tokens, **({"reasoning_effort": effort} if effort else {}), "prompt": prompt,
             "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(), "text": r.get("text"), "reasoning": r.get("reasoning"),
             "finish_reason": r.get("finish_reason"), "usage": r.get("usage"), **{k: rr.get(k) for k in ("t_send", "t_end", "error")}}
        calls.append(c)
        if on_call:
            on_call(c)
        return r, rr

    for p in pairs:
        nid = p["need_id"]
        if nid not in needs:
            nd, q = QS.ask_need(send, f"{nid}.need", whole(p["need"]), machine_kind(p), sha)
            needs[nid] = {"need_id": nid, **nd, "quotes": q, "reasoning": calls[-1]["reasoning"]}
            if on_need:
                on_need(needs[nid])
        nd = needs[nid]
        n0 = len(calls)
        pr, q = QS.ask_pair(send, f"{p['id']}.pair", nd, whole(p["need"]), whole(p["offer"]), gate=False,
                            pr=QS.new_pair(id=p["id"], need_id=nid), sha=sha, offer_interest=p.get("offer_field") == "関心",
                            rules=rules)
        pr["quotes"] = q
        pr["reasoning"] = calls[n0]["reasoning"] if pr["asked"] else None
        if pr.get("r"):                                          # 聞き直しの質問 R の考えた文（q95-v1 だけ）
            pr["r"]["reasoning"] = calls[n0 + 1]["reasoning"]
        pr["need_answers"], pr["need_demoted"], pr["machine_kind"] = nd["answers"], nd["demoted"], nd["machine_kind"]
        pr["held"] = QS.HOLD.get(pr["condition_flag"])           # 選ぶ段があれば渡さない組（r3 に選ぶ段は無い。記録だけ）
        pairs_out.append(pr)
        if on_pair:
            on_pair(pr)
    by_pair = {pr["id"]: pr for pr in pairs_out}
    return {"needs": needs, "pairs": pairs_out, "calls": calls,
            "counts": QS.direction_counts({k: v for k, v in needs.items()}, by_pair)}


def prompts_only(pairs):
    """AI に送る文の材料（テスト用）：組ごとに送る欄だけ。"""
    return [{k: p[k] for k in SENT} for p in pairs]
