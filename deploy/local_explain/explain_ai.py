"""PC の説明の AI（指示書102 §4・explain-v18）。llama-server を、鍵つき・この PC の中（127.0.0.1）からだけ呼べる形で動かす。

使い方（このフォルダで。Windows は py、Linux は python3）:
  py explain_ai.py start      起動する（鍵が無ければ作って .env に入れる。鍵は画面に出さない）
  py explain_ai.py stop       止める（GPU をほかのことに使うとき）
  py explain_ai.py status     AI・トンネル・GPU と主メモリの空きを一目で出す
  py explain_ai.py copy-key   Render に貼るために、鍵をクリップボードに写す（画面には出さない）

- 入れ物・モデル・起動の設定は config/explain_v18.toml（[model]・[engine]・[generation]・[server]）。試し（start_server.py --t95）と同じ
- 鍵は 32 文字より長い文字（作るときは 48 文字）。入れ物には環境変数 LLAMA_API_KEY で渡す（命令の引数・画面・記録に出さない）
- 入れ物は docker の --restart unless-stopped。PC の再起動・異常で止まっても、docker が起こし直す（stop で止めたときは起こさない）
- Web の画面と slots の口は閉じる（--no-webui・--no-slots）。ほかの口も鍵が無いと答えない（/health だけは鍵なしで答える）
- 試しの入れ物（pox-t88）とは同時に動かさない。動いていれば start は止まる
- いま動いているトンネル（cloudflared）と、照合の AI の設定には触らない（status は見るだけ）"""
import ctypes
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
ENV_FILE = os.path.join(HERE, ".env")
NAME = "pox-explain"
T88_NAME = "pox-t88"                    # 試しの入れ物（同時に動かさない）
VERSION = "explain-v18"
KEY_NAME = "POX_EXPLAIN_AI_KEY"
KEY_LEN, KEY_MIN = 48, 32
PORT_DEFAULT = 8090
MATCH_HEALTH_ENV = "POX_MATCH_AI_HEALTH"                # 照合の AI（nomic）の生きているかの口（.env に書く。見るだけ。無ければ見ない）
GPU_FREE_MIN_MIB, RAM_FREE_MIN_MIB = 512, 2048          # 二つの AI が動いた後にこれだけ空いていれば「足りる」


def say(msg):
    print(msg, flush=True)


def die(msg, code=1):
    say(f"止めました: {msg}")
    sys.exit(code)


# ── 設定と .env ──────────────────────────────────────────────────────────────────
def load_env(path=ENV_FILE):
    out = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def config():
    for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from explain_pipeline import runtime as RT
    cfg = RT.load(env={}, version=VERSION)
    if not RT.is_pc(cfg):
        die("explain-v18 の設定ではありません")
    return cfg


def ensure_key(path=ENV_FILE):
    """鍵が無ければ作って .env に足す（コミットしない）。鍵の値は返すだけで、画面に出さない。"""
    env = load_env(path)
    key = env.get(KEY_NAME) or ""
    if len(key) >= KEY_MIN:
        return key, False
    key = secrets.token_urlsafe(36)[:KEY_LEN]
    lines = [x for x in (open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []) if not x.startswith(KEY_NAME + "=")]
    lines.append(f"{KEY_NAME}={key}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key, True


def port(env):
    return int(env.get("POX_EXPLAIN_AI_PORT") or PORT_DEFAULT)


def model_dir(env):
    """モデルの置き場所：.env の POX_MODEL_DIR ＞ 試しの一式の .env の POX_MODEL_DIR ＞ 試しの一式の models（もう取ってあるもの）。"""
    t88 = os.path.join(ROOT, "scripts", "experiments", "t88_nemotron_pc")
    return os.path.abspath(env.get("POX_MODEL_DIR") or load_env(os.path.join(t88, ".env")).get("POX_MODEL_DIR") or os.path.join(t88, "models"))


def server_args(cfg, env):
    """llama-server の引数（試しの start_server.py --t95 と同じ ＋ 説明に要らない口を閉じる）。鍵は引数に入れない（環境変数）。"""
    s, g = cfg["server"], cfg["generation"]
    n_gpu = int(env.get("POX_EXPLAIN_N_GPU_LAYERS") or s["n_gpu_layers"])
    args = ["-m", f"/models/{cfg['model']['file']}", "--host", "0.0.0.0", "--port", str(cfg["engine"]["port"]),
            "-c", str(g["ctx_size"]), "-np", str(g["parallel"]), "-b", str(s["batch_size"]), "-ub", str(s["ubatch_size"]),
            "-ngl", str(n_gpu), "--seed", str(g["seed"]), "--jinja",
            "--chat-template-kwargs", json.dumps({"enable_thinking": bool(g["enable_thinking"])}, separators=(",", ":"))]
    if str(s.get("flash_attn", "")).strip():
        args += ["-fa", str(s["flash_attn"])]
    return args + [str(x) for x in s["extra"]] + [str(x) for x in s["closed"]]


def docker_command(cfg, env):
    cache = os.path.join(HERE, "cuda_cache")
    return ["docker", "run", "-d", "--restart", "unless-stopped", "--name", NAME, "--gpus", "all",
            "-p", f"127.0.0.1:{port(env)}:{cfg['engine']['port']}",                 # この PC の中からだけ（外へはトンネルで出す）
            "-v", f"{model_dir(env)}:/models:ro", "-v", f"{cache}:/cuda_cache",
            "-e", "CUDA_CACHE_PATH=/cuda_cache", "-e", "CUDA_CACHE_MAXSIZE=4294967296",
            "-e", "LLAMA_API_KEY",                                                     # 値は起動する命令の環境から（引数に出さない）
            cfg["engine"]["image"], *server_args(cfg, env)], cache


# ── 入れ物の様子 ─────────────────────────────────────────────────────────────────
def run(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop("timeout", 60), **kw)
    except (OSError, subprocess.SubprocessError):
        return None


def running(name):
    r = run(["docker", "inspect", "-f", "{{.State.Running}}", name])
    return bool(r and r.returncode == 0 and r.stdout.strip() == "true")


def exists(name):
    r = run(["docker", "inspect", "-f", "{{.Name}}", name])
    return bool(r and r.returncode == 0)


def http(url, key=None, timeout=10):
    """返り値: (HTTP の番号 か 0, JSON か None)。鍵は渡したときだけ付ける。転送には従わない。"""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    h = {"Accept": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:  # noqa: BLE001
        return 0, None


def ai_state(cfg, env, key):
    """AI の様子：入れ物・返事・鍵なしで断るか・モデルのファイル・文脈の長さ・エンジンの版が版の設定と同じか（値は名前と数だけ）。"""
    base = f"http://127.0.0.1:{port(env)}"
    out = {"container": running(NAME), "health": http(base + "/health")[0] == 200}
    out["keyless_refused"] = http(base + "/props")[0] == 401
    code, p = http(base + "/props", key) if key else (0, None)
    p = p or {}
    gs = p.get("default_generation_settings") or {}
    out["props"] = code == 200
    out["model_ok"] = os.path.basename(str(p.get("model_path") or "").replace("\\", "/")) == cfg["model"]["file"]
    out["n_ctx_ok"] = (gs.get("n_ctx") or p.get("n_ctx")) == int(cfg["generation"]["ctx_size"])
    bi = str(p.get("build_info") or "")
    out["engine_ok"] = bi.startswith(f"b{int(cfg['engine']['build'])}-") and str(cfg["engine"]["commit"]).startswith(bi.split("-", 1)[-1] or "?")
    return out


def tunnel_state():
    """トンネル（cloudflared）が動いているか（見るだけ・触らない）。"""
    if platform.system() == "Windows":
        r = run(["tasklist", "/FI", "IMAGENAME eq cloudflared.exe", "/NH"])
        return bool(r and "cloudflared" in (r.stdout or "").lower())
    r = run(["pgrep", "-x", "cloudflared"])
    return bool(r and r.returncode == 0)


def gpu_state():
    """GPU の名前と、メモリの全体・空き（MiB）。nvidia-smi が無ければ None。"""
    r = run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"])
    if not r or r.returncode != 0 or not r.stdout.strip():
        return None
    name, total, free = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")[:3]]
    return {"name": name, "total_mib": int(float(total)), "free_mib": int(float(free))}


def ram_state():
    """主メモリの全体・空き（MiB）。"""
    if platform.system() == "Windows":
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return {"total_mib": m.ullTotalPhys // 2**20, "free_mib": m.ullAvailPhys // 2**20}
    info = {}
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) // 1024
    except OSError:
        return None
    return {"total_mib": info.get("MemTotal"), "free_mib": info.get("MemAvailable")}


def match_state(env):
    """照合の AI が返事をするか（見るだけ。設定には触らない）。.env に口が無ければ None（見ていない）。"""
    url = (env.get(MATCH_HEALTH_ENV) or "").strip()
    return http(url)[0] == 200 if url else None


def status_data(cfg=None, env=None):
    """status の中身（数と真偽だけ。鍵・URL は入れない）。run_t102.py も使う。"""
    cfg = cfg or config()
    env = load_env() if env is None else env
    key = env.get(KEY_NAME) or ""
    gpu, ram = gpu_state(), ram_state()
    enough = bool(gpu and ram and gpu["free_mib"] >= GPU_FREE_MIN_MIB and (ram["free_mib"] or 0) >= RAM_FREE_MIN_MIB)
    return {"ai": ai_state(cfg, env, key), "t88_running": running(T88_NAME), "tunnel": tunnel_state(), "match_ai": match_state(env),
            "gpu": gpu, "ram": ram, "enough": enough, "key_in_env": len(key) >= KEY_MIN}


def mark(ok):
    return "はい" if ok else "いいえ"


def show_status(d):
    a = d["ai"]
    say("— 説明の AI —")
    say(f"  入れ物が動いている: {mark(a['container'])}　返事をする: {mark(a['health'])}　鍵なしを断る: {mark(a['keyless_refused'])}")
    say(f"  モデル: {mark(a['model_ok'])}　文脈の長さ: {mark(a['n_ctx_ok'])}　エンジンの版: {mark(a['engine_ok'])}　.env の鍵: {mark(d['key_in_env'])}")
    say(f"  試しの入れ物 pox-t88 が動いている: {mark(d['t88_running'])}（はい のときは、どちらかを止める）")
    say("— ほか（見るだけ・触らない）—")
    m = d["match_ai"]
    say(f"  トンネル（cloudflared）: {mark(d['tunnel'])}　照合の AI: "
        + (mark(m) if m is not None else f"見ていない（.env に {MATCH_HEALTH_ENV} を入れると見ます）"))
    g, r = d["gpu"], d["ram"]
    say(f"  GPU: {g['name']}・空き {g['free_mib']} / {g['total_mib']} MiB" if g else "  GPU: 読めない（nvidia-smi）")
    say(f"  主メモリ: 空き {r['free_mib']} / {r['total_mib']} MiB" if r else "  主メモリ: 読めない")
    say(f"  足りるか（GPU の空き {GPU_FREE_MIN_MIB} MiB・主メモリの空き {RAM_FREE_MIN_MIB} MiB 以上）: {mark(d['enough'])}")


# ── 命令 ─────────────────────────────────────────────────────────────────────────
def start(cfg, env):
    if running(T88_NAME):
        die("試しの入れ物 pox-t88 が動いています。先に docker stop pox-t88 で止めてください（同時に動かさない）")
    if not shutil.which("docker"):
        die("docker が見つかりません")
    mpath = os.path.join(model_dir(env), cfg["model"]["file"])
    if not os.path.exists(mpath):
        die(f"モデルのファイルがありません（{cfg['model']['file']}）。試しの一式の get_model.py で取ってください")
    if os.path.getsize(mpath) != int(cfg["model"].get("bytes") or os.path.getsize(mpath)):
        die("モデルのファイルの大きさが違います。取り直してください")
    key, made = ensure_key()
    env = load_env()
    if made:
        say("鍵を作り、.env に入れました（画面には出しません。Render に貼るときは copy-key）")
    cmd, cache = docker_command(cfg, env)
    os.makedirs(cache, exist_ok=True)
    run(["docker", "rm", "-f", NAME])
    r = run(cmd, env={**os.environ, "LLAMA_API_KEY": key}, timeout=300)
    if not r or r.returncode != 0:
        die("docker が起動できませんでした: " + ((r.stderr if r else "") or "?").strip().splitlines()[-1][:200])
    say("起動しました。読み込みを待ちます（はじめは数分かかります）")
    base = f"http://127.0.0.1:{port(env)}"
    for _ in range(120):
        if http(base + "/health")[0] == 200:
            break
        time.sleep(5)
    show_status(status_data(cfg, env))


def stop():
    r = run(["docker", "stop", NAME], timeout=120)
    say("止めました（start で起こせます）" if r and r.returncode == 0 else "入れ物が見つかりません（もう止まっています）")


def copy_key():
    key = load_env().get(KEY_NAME) or ""
    if len(key) < KEY_MIN:
        die("鍵がありません。先に start を動かしてください")
    if platform.system() == "Windows":
        cmd = ["clip"]
    elif platform.system() == "Darwin":
        cmd = ["pbcopy"]
    else:
        cmd = next((c for c in (["wl-copy"], ["xclip", "-selection", "clipboard"]) if shutil.which(c[0])), None)
    if not cmd:
        die("クリップボードに写す道具が見つかりません")
    r = run(cmd, input=key)
    say("鍵をクリップボードに写しました。Render の POX_EXPLAIN_ENDPOINT_KEY に貼ってください（画面には出しません）"
        if r and r.returncode == 0 else "写せませんでした")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    what = argv[0] if argv else ""
    if what == "start":
        return start(config(), load_env())
    if what == "stop":
        return stop()
    if what == "status":
        return show_status(status_data())
    if what == "copy-key":
        return copy_key()
    say(__doc__.split("\n\n")[1])
    return None


if __name__ == "__main__":
    main()
