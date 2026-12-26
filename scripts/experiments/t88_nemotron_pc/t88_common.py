"""指示書88【実験】の共通部分。本番の流れからは呼ばれない（本番のコードはこのフォルダを読まない）。
- 設定は同じフォルダの config.toml。PC ごとに変えてよいのは .env の値（置き場所・GPU に載せる層の数）だけ
- KAORU×PA の入力・出力・画面は、リポジトリの local/t88/ にだけ置く（.gitignore 済み。コミットしない）
- 鍵（HF のトークン・運営の口の鍵）は環境変数で渡す。画面・ファイル・ログに出さない"""
import hashlib
import json
import os
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))      # リポジトリの根（scripts/experiments/t88_nemotron_pc の 3 つ上）
CONFIG = os.path.join(HERE, "config.toml")
ENV_FILE = os.path.join(HERE, ".env")
LOCAL = os.path.join(ROOT, "local", "t88")


def load_env(path=ENV_FILE):
    """.env（名前=値）を読む。無ければ空。環境変数があれば、そちらを先に使う。"""
    out = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    out.update({k: v for k, v in os.environ.items() if k.startswith("POX_")})
    return out


def load_config(env=None):
    env = load_env() if env is None else env
    with open(CONFIG, "rb") as f:
        cfg = tomllib.load(f)
    if (env.get("POX_T88_N_GPU_LAYERS") or "").strip():
        cfg["server"]["n_gpu_layers"] = int(env["POX_T88_N_GPU_LAYERS"])
    return cfg


def model_dir(env):
    return os.path.abspath(env.get("POX_MODEL_DIR") or os.path.join(HERE, "models"))


def model_path(cfg, env):
    return os.path.join(model_dir(env), cfg["model"]["file"])


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest()


def schemas(cfg):
    """出力の形の縛り（JSON スキーマ）と、その sha256（ファイルのバイトの sha256）。"""
    out = {}
    for stage in ("label", "select"):
        path = os.path.join(HERE, cfg["grammar"][stage])
        raw = open(path, "rb").read()
        out[stage] = {"schema": json.loads(raw.decode("utf-8")), "sha256": hashlib.sha256(raw).hexdigest(), "file": cfg["grammar"][stage]}
    return out


def server_args(cfg, model_in_container, port):
    """llama-server の引数。考える機能を切る（enable_thinking=false）のは、チャットの型の変数で渡す。"""
    s, g = cfg["server"], cfg["generation"]
    args = ["-m", model_in_container, "--host", "0.0.0.0", "--port", str(port), "-c", str(s["ctx_size"]), "-np", str(s["parallel"]),
            "-b", str(s["batch_size"]), "-ub", str(s["ubatch_size"]), "-ngl", str(s["n_gpu_layers"]), "--seed", str(g["seed"]),
            "--jinja", "--no-webui",
            "--chat-template-kwargs", json.dumps({"enable_thinking": bool(g["enable_thinking"])}, separators=(",", ":"))]
    if str(s.get("flash_attn", "")).strip():
        args += ["-fa", str(s["flash_attn"])]
    return args


def pipeline_path():
    """本番と同じ流れ（scripts/explain_pipeline）と後段（src/）を読めるようにする。"""
    for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts")):
        if p not in sys.path:
            sys.path.insert(0, p)


def say(msg):
    print(msg, flush=True)


def die(msg, code=1):
    say(f"止めました: {msg}")
    sys.exit(code)
