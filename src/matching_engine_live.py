#!/usr/bin/env python3
"""
PoX マッチング・エンジン 最小実装（LLM代行版）
==============================================
verify.py が「正解注入」していた意味類似度を、実際の Claude 呼び出しに差し替えた版。
仕様 v0.5 5.5節「仮・少人数なら意味比較は LLM 代行で足る」を実装する。

層の分担（仕様3章の三層）:
  - LLM が判断: (2)attention重み付け / (3.5)翻訳層 / (4)二チャネルの類似度判定
  - コードが固定: 遷移テーブル参照 / 二チャネル合算 / ランキング / 根拠整形

入力規格（demoのAの形をそのまま最小規格に採用）:
  seeker = {意志, 求めている, 能力, フェーズ}  + want("実装"/"同志") で合算重みを選ぶ
  candidates = [{id, profile}, ...]

外の AI を呼ぶ関数と、鍵で切り替える所は消した（指示書103 追補1 §1）。判断は呼び出し側が渡す
ask(system, user) -> JSON（テスト・確認用の差し替え）だけで動く。本番のアプリはこのモジュールを読み込まない。
"""
import json

# === 遷移テーブル（仕様7章 + 7.2の集計結果の代わりに最小ハードコード） ===
# 本番は github_transition_builder.py が吐く確率テーブルに差し替える。
TABLE = [
    {"phase": "mvp", "follower_bucket": "fol:100-1k", "repo_bucket": "repo:>30", "n": 40, "p_positive_change": 0.85},
    {"phase": "mvp", "follower_bucket": "fol:10-100", "repo_bucket": "repo:5-30", "n": 30, "p_positive_change": 0.55},
]


# === (3)系列予測層 + (3.5)翻訳層 ===
def predict_needed_roles(phase, ask):
    """遷移テーブルを引き、(3.5)でバケットを役割記述へ言語化（ask に頼む）。"""
    rows = sorted([r for r in TABLE if r["phase"] == phase], key=lambda r: -r["p_positive_change"])
    if not rows:
        return []
    buckets = [{"follower": r["follower_bucket"], "repo": r["repo_bucket"], "w": r["p_positive_change"]} for r in rows]
    sys_p = "あなたはPoXマッチングエンジンの翻訳層(3.5)。統計の特徴バケットを、人の自己記述と同じ意味空間に乗る『役割記述』に言語化する。"
    usr_p = (
        "次の特徴バケットそれぞれを、簡潔な日本語の役割記述に翻訳して。\n"
        f"{json.dumps(buckets, ensure_ascii=False)}\n"
        '出力はJSONのみ: [{"role":"役割記述","w":重み}, ...]'
    )
    return ask(sys_p, usr_p)


# === (4)照合層: 二チャネルの類似度を LLM に判定させる ===
def score_channels(seeker, candidate, needed_roles, ask):
    """相補(必要役割⇔候補の実像) と 類似(意志⇔候補) を 0..1 で判定（ask に頼む）。"""
    sys_p = (
        "あなたはPoXマッチングエンジンの照合層(4)。二つのチャネルを独立に0..1で採点する。"
        "相補=『求める人の必要な役割』と『候補の実像』の非対称マッチ。"
        "類似=『求める人の意志』と『候補の意志』の対称的な近さ。意味で判断し、文字面に引っ張られない。"
    )
    usr_p = (
        f"求める人の意志: {seeker['意志']}\n"
        f"求める人の必要な役割(複数可): {json.dumps([r['role'] for r in needed_roles], ensure_ascii=False)}\n"
        f"候補ID: {candidate['id']}\n候補プロフィール: {candidate['profile']}\n\n"
        '各役割について相補スコアを出し最大を採用。出力はJSONのみ: '
        '{"comp":0..1,"comp_via":"決め手の役割","sim":0..1}'
    )
    return ask(sys_p, usr_p)


def match(seeker, candidates, w_comp, w_sim, ask):
    needed = predict_needed_roles(seeker["フェーズ"], ask)
    out = []
    for c in candidates:
        ch = score_channels(seeker, c, needed, ask)
        score = w_comp * ch["comp"] + w_sim * ch["sim"]
        out.append({"id": c["id"], "score": round(score, 3),
                    "comp": ch["comp"], "comp_via": ch.get("comp_via"), "sim": ch["sim"]})
    out.sort(key=lambda r: -r["score"])
    return out, needed
