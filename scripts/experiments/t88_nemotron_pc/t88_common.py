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


VERSIONS = ("explain-v07", "explain-v08", "explain-v09")   # 選べる版（指示書89 順4・指示書90）。既定は config.toml の [experiment] version（explain-v07）


def pick_version(cfg, env, argv=None):
    """版を選ぶ：--version ＞ .env の POX_T88_VERSION ＞ config.toml の既定。選べる版のほかは止める。"""
    argv = sys.argv if argv is None else argv
    v = (argv[argv.index("--version") + 1] if "--version" in argv else "") or (env.get("POX_T88_VERSION") or "").strip() \
        or cfg["experiment"]["version"]
    if v not in VERSIONS:
        die(f"知らない版です: {v}（選べるのは {'・'.join(VERSIONS)}）")
    return v


def load_config(env=None, version=None):
    """実験の設定。プロンプト・候補・スイッチ・確かめ・小分けは、選んだ版の設定（config/explain_v07〜v09.toml）から読む
    （本番と同じ値。PC の環境変数では変えない）。変えるのはモデルとエンジンだけ。"""
    env = load_env() if env is None else env
    with open(CONFIG, "rb") as f:
        cfg = tomllib.load(f)
    if (env.get("POX_T88_N_GPU_LAYERS") or "").strip():
        cfg["server"]["n_gpu_layers"] = int(env["POX_T88_N_GPU_LAYERS"])
    ver = version or cfg["experiment"]["version"]
    if ver not in VERSIONS:
        die(f"知らない版です: {ver}")
    pipeline_path()
    from explain_pipeline import runtime as RT
    base = RT.load(version=ver, env={})
    cfg["experiment"]["version"] = ver
    cfg["prompts"] = {"label_sha256": base["prompts"]["label_sha256"], "select_sha256": base["prompts"]["select_sha256"]}
    cfg["pipeline"] = {"cells": base["pipeline"]["cells"], "strip_label_words": RT.strip_label_words(base),
                       "bound_for_no_purpose": RT.bound_for_no_purpose(base), "guards": RT.guards(base),
                       "label_batch": RT.label_batch(base)}
    return cfg


def fictional(cfg):
    """この版の回で流す架空の組の設定（config.toml の [fictional]・[fictional_v09] のうち、versions にこの版がある方）。無ければ {}。"""
    ver = cfg["experiment"]["version"]
    for key in sorted(k for k in cfg if k.startswith("fictional")):
        if ver in (cfg[key].get("versions") or []):
            return cfg[key]
    return {}


def out_dir(cfg):
    """出力のフォルダ（版ごと）。1 回目（explain-v07）は local/t88/out/、2 回目（explain-v08）は local/t88/out_v08/、
    3 回目（explain-v09）は local/t88/out_v09/。"""
    return os.path.join(LOCAL, cfg["outputs"][cfg["experiment"]["version"]])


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
    pipeline_path()
    from explain_pipeline import prompts as PR
    out = {}
    for stage in ("label", "select"):
        key = "label_v04" if stage == "label" and PR.is_batched(cfg["prompts"]["label_sha256"]) else stage   # ラベル v0.4 は形が違う
        path = os.path.join(HERE, cfg["grammar"][key])
        raw = open(path, "rb").read()
        out[stage] = {"schema": json.loads(raw.decode("utf-8")), "sha256": hashlib.sha256(raw).hexdigest(), "file": cfg["grammar"][key]}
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
