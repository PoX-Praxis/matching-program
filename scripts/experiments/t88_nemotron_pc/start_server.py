"""llama-server を起動する（指示書88 順2 の 4）。公式の入れ物（digest で固定）・決めたモデルのファイル・config.toml の設定。
この PC の中（127.0.0.1）からだけ呼べる形で起動する。外には出さない（トンネルも使わない）。
使い方:  py start_server.py          （止めるとき:  docker stop pox-t88）
         py start_server.py --print  （動かさずに、組み立てたコマンドを見るだけ）
         py start_server.py --t95    （6 回目・指示書95：config.toml の [t95] server_extra（主メモリの設定 --cache-ram 0・
                                      --ctx-checkpoints 0）を足して起動する。付けなければ 1〜5 回目と同じ起動）
RTX 2070 SUPER（sm_75）では、はじめの起動で GPU の命令をその場で訳すので、数分かかることがある。訳したものは
このフォルダの cuda_cache に残し、2 回目からは速くなる"""
import os
import subprocess
import sys

from t88_common import HERE, die, load_config, load_env, model_dir, model_path, say, server_args

NAME = "pox-t88"


def command(cfg, env, t95=False):
    port = int(env.get("POX_T88_PORT") or cfg["engine"]["port"])
    cache = os.path.join(HERE, "cuda_cache")
    args = server_args(cfg, f"/models/{cfg['model']['file']}", int(cfg["engine"]["port"]))
    if t95:                                                            # 6 回目だけ：主メモリの設定（指示書95 §5）
        args += [str(x) for x in cfg["t95"]["server_extra"]]
    return ["docker", "run", "-d", "--name", NAME, "--gpus", "all",
            "-p", f"127.0.0.1:{port}:{cfg['engine']['port']}",
            "-v", f"{model_dir(env)}:/models:ro", "-v", f"{cache}:/cuda_cache",
            "-e", "CUDA_CACHE_PATH=/cuda_cache", "-e", "CUDA_CACHE_MAXSIZE=4294967296",
            cfg["engine"]["image"], *args], cache


def main():
    env = load_env()
    cfg = load_config(env)
    t95 = "--t95" in sys.argv
    cmd, cache = command(cfg, env, t95)
    if "--print" in sys.argv:
        say(" ".join(cmd))
        return
    if not os.path.exists(model_path(cfg, env)):
        die("モデルのファイルがありません。先に get_model.py を動かしてください")
    os.makedirs(cache, exist_ok=True)
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    say(f"起動します（入れ物 {cfg['engine']['image'][-16:]}…・文脈 {cfg['server']['ctx_size']}・GPU に載せる層 {cfg['server']['n_gpu_layers']}"
        + ("・主メモリの設定 " + " ".join(str(x) for x in cfg["t95"]["server_extra"]) if t95 else "") + "）")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        die("docker が起動できませんでした: " + (r.stderr.strip().splitlines() or ["?"])[-1][:200])
    say("起動しました。読み込みに数分かかります（はじめは GPU の命令を訳すので、もっとかかる）。次に check_server.py を動かしてください")
    say("GPU のメモリが足りないと言われたら（docker logs pox-t88 に out of memory）、.env に POX_T88_N_GPU_LAYERS=56 を入れて起動し直す")


if __name__ == "__main__":
    main()
