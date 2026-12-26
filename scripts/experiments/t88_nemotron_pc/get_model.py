"""モデルのファイルを取る（指示書88 順2 の 2）。報告76 で公式の重みから作った Q4_K_M を、KAORU の非公開のバケットから取り、
sha256 を確かめる。違えば止まる。HF のトークンは環境変数 HF_TOKEN で渡す（画面・ファイルに出さない）。
使い方:  py -m pip install "huggingface_hub>=2.8"   （はじめの 1 回）
         set HF_TOKEN=…（PowerShell は $env:HF_TOKEN="…"）
         py get_model.py
ファイルが無いときに作り直す道は README の「付録：作り直す」"""
import os

from t88_common import die, load_config, load_env, model_dir, model_path, say, sha256_file


def main():
    env = load_env()
    cfg = load_config(env)
    m = cfg["model"]
    path = model_path(cfg, env)
    os.makedirs(model_dir(env), exist_ok=True)
    if os.path.exists(path):
        say("ファイルはもうあります。sha256 だけ確かめます")
    else:
        if not (os.environ.get("HF_TOKEN") or "").strip():
            die("環境変数 HF_TOKEN がありません（KAORU の Hugging Face のトークン。読むだけの権限でよい）")
        try:
            from huggingface_hub import HfApi
        except ImportError:
            die('huggingface_hub がありません。先に  py -m pip install "huggingface_hub>=2.8"  を動かしてください')
        api = HfApi()
        ns = api.whoami()["name"]
        say(f"取ります: 非公開のバケット {m['bucket']} の {m['bucket_path']}（{m['bytes'] / 1e9:.1f} GB）。数十分かかることがあります")
        api.download_bucket_files(f"{ns}/{m['bucket']}", [(m["bucket_path"], path + ".part")], raise_on_missing_files=True)
        os.replace(path + ".part", path)
    say("sha256 を計算しています（数分かかります）")
    if sha256_file(path) != m["sha256"]:
        os.replace(path, path + ".bad")
        die("sha256 が決めた値と違います。ファイルを .bad にしました。もう一度動かしてください")
    say(f"できました: sha256 が合っています（{m['sha256'][:12]}…）")


if __name__ == "__main__":
    main()
