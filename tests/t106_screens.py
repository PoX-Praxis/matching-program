"""指示書106 で直したテンプレートの一覧（テスト用・テストのファイルではない）。

本番の画面の部品が main と同じかを見るテスト（test_t98 の _components・test_t101 の 728）は、いまの中身がここの「いま」と
同じときだけ、指示書106 の前の main（1e5308b）の値に読み替える（違えば、そのまま数えて落ちる）。inbox.html は指示書101 の
塊を外した後（tests/t101_revert.py）の値。直した中身の確かめは tests/test_t106.py。"""

# (いまの sha256, 指示書106 の前の sha256)
TEMPLATES_106 = {
    "templates/profile.html": ("7692f202e86790a9c736ed717c071cd3c4a4f76331ebae5bf479bad4ab8119ff",
                               "62e81c073cf56f5953ff657e832713dc52c7f0c34ef907e7f54c64021887dbfe"),
    "templates/mypage.html": ("2330b0a0d24921d86a73e900af75b1759d1b2284f50595eb9438b39f7b11c8dc",
                              "5a0cbd96019a863fba9a4dea216c01336ee11d354ae952a81a9af8211f6b8742"),
    "templates/inbox.html": ("e9dfced979d02f3f5a930c1c7d984731e061f754ba77b7d27f6ed53b5aceacab",
                             "e509ab3907564defc72f7b837faab11feb1ce25fce1d84b795fee7fb4ef305f9"),
}


def main_sha256(path, now_sha256):
    """106 で直したテンプレートなら、いまの中身が 106 のとおりのときだけ前の sha256 を返す。ほかはそのまま。"""
    pair = TEMPLATES_106.get(path)
    return pair[1] if pair and pair[0] == now_sha256 else now_sha256
