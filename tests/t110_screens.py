"""指示書110 で直したテンプレートの一覧（テスト用・テストのファイルではない）。

本番の画面の部品が main と同じかを見るテスト（test_t98 の _components・test_t101 の 728）は、いまの中身がここの「いま」と
同じときだけ、指示書110 の前の main（95c22f2・指示書107 の後）の値に読み替える（違えば、そのまま数えて落ちる）。その値は、
tests/t107_screens.py・t109_screens.py・t106_screens.py が、さらに前の値に読み替える。inbox.html・_explanation.html は
指示書101 の塊を外した後（tests/t101_revert.py）の値。直した中身の確かめは tests/test_t110.py。"""

# (いまの sha256, 指示書110 の前の sha256)
TEMPLATES_110 = {
    "templates/_explanation.html": ("c6db321afb1b5526c50fb042c581eb57760d56247bb3e7be930be01f32d9296b", "41ad68ede2ce3e38a386fc569f0f4aa2fa4a358a0fc7983dd617f6fe83c8cb43"),
    "templates/_nav.html": ("757ef0b75e764c5a8b75201795e4b13ced2a058cd4b3eeb483116fbb7bfbc683", "8127f91cb8f9744668cd4c375aa75f6fd062708b7b80d1552d2b52d1b26d76cd"),
    "templates/_trajectory.html": ("e202bb84175579ca7c823f3c2ad5bc5f4dcf0bcfec2fdb7f8e94d62bd960504e", "104044222fa6f2cbc502cf1f3d32241c7b6ef30ebb084864a366c92c2df93e1d"),
    "templates/community.html": ("934dca713a2c4e103774d3a751e3c0005b6639d1358f13cf25afb4ffcf9be50f", "ab95d8889948e07ef25b3164d3917e8908274fe4db69531c73c33f2d67850b53"),
    "templates/conversation.html": ("6c6929e50456aa7793d2f527173fa836bb0b4c23d0d55351cfc3d39000a7a8ce", "b0a5fde19f9225741621ae7a0875d73b3a653a112988836490634f736998dab5"),
    "templates/inbox.html": ("28e01e332f9dd93b77b10f092b6a4c8a5eb4478a981cbc0b6b86a7bef882e015", "74eb02b46868aab81d90d9f18383d16fe52655ac06589d3dfd1906d0a024b5c7"),
    "templates/mypage.html": ("ca871b3a67450dd0bd7f5a7dc0958f060496a90bc8e7fd2fcc12bf342d0ccba3", "9ff65b4331f0ed5352b960542450b0428acdeeeab5c0a00a82c7bb33b6a11fd8"),
    "templates/profile.html": ("fb3a8c25bc8c94f4a5ded4cec9f1fc38b1763cc5a18e7ee13dc9e7aa34a87b61", "14dbe45d520e4cfc801a808b1e0f63097f165987d4abe9e9585c3b44c6e88ccb"),
    "templates/register.html": ("319679a74017b49e9fc21b1dd81dd9c4154c5a329821df4c1e0537e605913a55", "ee8e31e807a9b2f22f107222c7069ccce9fec20cc344f73284d8a67b9d31ea77"),
}


def main_sha256(path, now_sha256):
    """110 で直したテンプレートなら、いまの中身が 110 のとおりのときだけ前の sha256 を返す。ほかはそのまま。"""
    pair = TEMPLATES_110.get(path)
    return pair[1] if pair and pair[0] == now_sha256 else now_sha256
