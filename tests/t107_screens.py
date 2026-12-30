"""指示書107 で直したテンプレートの一覧（テスト用・テストのファイルではない）。

本番の画面の部品が main と同じかを見るテスト（test_t98 の _components・test_t101 の 728）は、いまの中身がここの「いま」と
同じときだけ、指示書107 の前の main（04fa752・指示書109 の後）の値に読み替える（違えば、そのまま数えて落ちる）。その値は、
tests/t109_screens.py・tests/t106_screens.py が、さらに前の値に読み替える。inbox.html は指示書101 の塊を外した後
（tests/t101_revert.py）の値。直した中身の確かめは tests/test_t107.py。"""

# (いまの sha256, 指示書107 の前の sha256)
TEMPLATES_107 = {
    "templates/_nav.html": ("8127f91cb8f9744668cd4c375aa75f6fd062708b7b80d1552d2b52d1b26d76cd", "dce1fb845f02780407235ddfcda51a59e21460d63c305b72c6de3a17951428dc"),
    "templates/_theme.html": ("32abc3fc3eeafae9e232463c0e41774cac2d5dfe513bb52d9381a7bb29110197", "2ec3e6828e85c733f88be11bfaf7afcb3c827902297592e1c7f12fc262c6930c"),
    "templates/about.html": ("8cc4872c9567bd9018b96bf484564d0b114975185cd71a737dc442d67080b34f", "f136cc99c92d60f04da3592bb669507d0073e69a56ed3b4a226182dcc69e1a72"),
    "templates/conversation.html": ("b0a5fde19f9225741621ae7a0875d73b3a653a112988836490634f736998dab5", "bc7bde49357a7f138532378b3fb27662716750f805679b89ed18e26acbda98cf"),
    "templates/inbox.html": ("74eb02b46868aab81d90d9f18383d16fe52655ac06589d3dfd1906d0a024b5c7", "9b9dc34b5472099b1cc1e188f340ba4ad3a37ac60a5c9bdc3027d6b0606c76c2"),
    "templates/mypage.html": ("9ff65b4331f0ed5352b960542450b0428acdeeeab5c0a00a82c7bb33b6a11fd8", "f23ca0a1a5cf7dfbc08f0bdb5b898b35d75b5b970ec4b5969e909be3f8285ead"),
    "templates/profile.html": ("14dbe45d520e4cfc801a808b1e0f63097f165987d4abe9e9585c3b44c6e88ccb", "b964ec9f29f37ab9faf46a99f1e45a4875fba47d7823ad6aafd5e4750809c46c"),
}


def main_sha256(path, now_sha256):
    """107 で直したテンプレートなら、いまの中身が 107 のとおりのときだけ前の sha256 を返す。ほかはそのまま。"""
    pair = TEMPLATES_107.get(path)
    return pair[1] if pair and pair[0] == now_sha256 else now_sha256
