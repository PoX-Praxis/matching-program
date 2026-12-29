#!/usr/bin/env python3
"""
PoX 接続層 ②  —  ③プラットフォームから叩く単一インターフェース
================================================================
run_matching(seeker, candidate_pool, want) を呼ぶと、
マッチング候補者リスト（順位＋総合スコア＋二チャネル内訳＋根拠文）を返す。

③の責務（投稿・共有DB蓄積・候補プールの参照・結果の表示）は呼び出し側。
②の責務はこの関数の中＝「seeker と candidate_pool を受け取り、根拠付き候補を返す」だけ。
台帳記録・承認UI・本物の母数集め・多人数embeddingは②の範囲外（③／現実活動／後フェーズ）。

判断部（(4)二チャネル類似度）は judge_fn の差し替え（テスト/確認用）だけで動く。
外の AI を呼ぶ関数と、鍵で切り替える所は消した（指示書103 追補1 §1。本番のアプリはこのモジュールを読み込まない）。
(3.5)翻訳は固定の辞書。結線・合算・ランキング・根拠整形はコードで固定。
"""

# (3)系列予測層の事前分布。最小ハードコード（本番は github_transition_builder.py の出力に差し替え）
TABLE = [
    {"phase": "mvp", "follower_bucket": "fol:100-1k", "repo_bucket": "repo:>30", "n": 40, "p_positive_change": 0.85},
    {"phase": "mvp", "follower_bucket": "fol:10-100", "repo_bucket": "repo:5-30", "n": 30, "p_positive_change": 0.55},
    {"phase": "early_validation", "follower_bucket": "fol:1k+", "repo_bucket": "repo:>30", "n": 25, "p_positive_change": 0.80},
    {"phase": "early_validation", "follower_bucket": "fol:100-1k", "repo_bucket": "repo:5-30", "n": 35, "p_positive_change": 0.60},
]
FEATURE_TO_ROLE_FALLBACK = {
    ("fol:100-1k", "repo:>30"): "実装力のあるエンジニア",
    ("fol:10-100", "repo:5-30"): "そこそこの開発者",
    ("fol:1k+", "repo:>30"): "実績ある実装リード／技術で発信できる人",
    ("fol:100-1k", "repo:5-30"): "プロダクトを形にできる開発者",
}

# 用途プリセット（合算重み）。③のUIから want で選ばせる想定。
WANT_PRESETS = {
    "complement": (0.7, 0.3),  # 欠落を埋める相手がほしい（相補重視）
    "similar":    (0.3, 0.7),  # 同じ夢の仲間がほしい（類似重視）
    "balanced":   (0.5, 0.5),
}


# ---- (3)+(3.5): 必要像の生成（テーブル参照＝コード固定 / 翻訳＝固定の辞書） ----
def predict_needed_roles(phase):
    rows = sorted([r for r in TABLE if r["phase"] == phase], key=lambda r: -r["p_positive_change"])
    if not rows:
        return []
    return [{"role": FEATURE_TO_ROLE_FALLBACK.get((r["follower_bucket"], r["repo_bucket"]), "?"),
             "w": r["p_positive_change"]} for r in rows]


def run_matching(seeker, candidate_pool, want="balanced", judge_fn=None):
    """②の単一入口。③はこれを呼ぶだけ。
    seeker         : v3出力の seeker（意志/求めている/能力/フェーズ ...）
    candidate_pool : [{"id":..,"profile":..}, ...]（③が共有DBから参照して渡す）
    want           : "complement" | "similar" | "balanced"
    judge_fn       : (seeker,cand,roles)->{"comp","comp_via","sim"}。必須（外の AI は呼ばない）
    戻り値         : {"needed_roles":[...], "want":..., "ranking":[...] }
    """
    if judge_fn is None:
        raise ValueError("judge_fn が必要です（外の AI は呼びません。指示書103 追補1 §1）")
    phase = seeker.get("フェーズ")
    roles = predict_needed_roles(phase)
    w_comp, w_sim = WANT_PRESETS.get(want, WANT_PRESETS["balanced"])

    ranking = []
    for cand in candidate_pool:
        ch = judge_fn(seeker, cand, roles)
        score = round(w_comp * ch["comp"] + w_sim * ch["sim"], 3)
        reason = (f"必要像「{ch.get('comp_via')}」に対し相補{ch['comp']}で噛み合い、"
                  f"意志の類似は{ch['sim']}。用途『{want}』の重み(相補{w_comp}/類似{w_sim})で総合{score}。")
        ranking.append({"id": cand["id"], "score": score,
                        "comp": ch["comp"], "comp_via": ch.get("comp_via"),
                        "sim": ch["sim"], "reason": reason})
    ranking.sort(key=lambda r: -r["score"])
    for i, r in enumerate(ranking, 1):
        r["rank"] = i
    return {"needed_roles": roles, "want": want, "ranking": ranking}
