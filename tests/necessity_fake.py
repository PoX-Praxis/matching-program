"""テスト用の必要像の作り手（架空。指示書103 追補1 §1）。

本番のサーバーは必要像を作らない（外の AI も、デモの作り手も持たない）。v4 の取り込み・移行の仕組みを確かめるテストは、
ここの作り手を generator_fn として渡す。中身は、前に src/necessity_gen.py にあったデモの作り方（素材の有無だけで決める・
意味の判断をしない）を写したもの。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from match_config import P_SHARPNESS_DEFAULT, ALPHA_DEFAULT, BETA_DEFAULT  # noqa: E402


def demo_generate(inputs):
    """必要像は申告（求めている）を優先、無ければ差分の決まった文。数値は素材の有無から素朴に決める。"""
    sup = inputs["supporting"]
    want = sup.get("求めている")
    if want and want != "未取得":
        necessity = want
    else:
        necessity = f"{inputs['will']} を前に進めるために、いまの制約を補える存在"
    material_keys = ("意志要求の素材", "連言選言の素材", "チャネル重み素材")
    missing = sum(1 for k in material_keys if sup.get(k, "未取得") == "未取得")
    u = round(missing / len(material_keys), 3)
    iyou = sup.get("意志要求の素材", "未取得")
    s = 0.2 if iyou == "未取得" else 0.5
    return {
        "necessity_text": necessity,
        "gate_s": s, "gate_u": u,
        "p_sharpness": P_SHARPNESS_DEFAULT,
        "alpha": ALPHA_DEFAULT, "beta": BETA_DEFAULT,
        "evidence_span": "" if iyou == "未取得" else iyou,
    }
