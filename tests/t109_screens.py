"""指示書109 で直したテンプレートの一覧（テスト用・テストのファイルではない）。

本番の画面の部品が main と同じかを見るテスト（test_t98 の _components・test_t101 の 728）は、いまの中身がここの「いま」と
同じときだけ、指示書109 の前の main（1d792ab・指示書106 の後）の値に読み替える（違えば、そのまま数えて落ちる）。その値は、
tests/t106_screens.py が、さらに 106 の前の値に読み替える。inbox.html は指示書101 の塊を外した後（tests/t101_revert.py）の値。
直した中身の確かめは tests/test_t109.py。"""

# (いまの sha256, 指示書109 の前の sha256)
TEMPLATES_109 = {
    "templates/profile.html": ("b964ec9f29f37ab9faf46a99f1e45a4875fba47d7823ad6aafd5e4750809c46c", "2c2c0b3f6a8e06fa16fa7c70afca324b2188ae668135e5f8defc4617a3e028d4"),
    "templates/mypage.html": ("f23ca0a1a5cf7dfbc08f0bdb5b898b35d75b5b970ec4b5969e909be3f8285ead", "2330b0a0d24921d86a73e900af75b1759d1b2284f50595eb9438b39f7b11c8dc"),
    "templates/inbox.html": ("9b9dc34b5472099b1cc1e188f340ba4ad3a37ac60a5c9bdc3027d6b0606c76c2", "e9dfced979d02f3f5a930c1c7d984731e061f754ba77b7d27f6ed53b5aceacab"),
    "templates/conversation.html": ("bc7bde49357a7f138532378b3fb27662716750f805679b89ed18e26acbda98cf", "57a9616b624bdeb9fcf8212f2e0116b63ef3e4cfe818e5cd67c86a37ee7ef530"),
}


def main_sha256(path, now_sha256):
    """109 で直したテンプレートなら、いまの中身が 109 のとおりのときだけ前の sha256 を返す。ほかはそのまま。"""
    pair = TEMPLATES_109.get(path)
    return pair[1] if pair and pair[0] == now_sha256 else now_sha256
