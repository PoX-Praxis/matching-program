"""推論先 hf_jobs：Hugging Face Jobs（非公開）の中で vLLM を起こし、job_main を 127.0.0.1 に向けて走らせる（指示書80 §2）。

  python scripts/explain_pipeline/hf_job.py plan
  python scripts/explain_pipeline/hf_job.py bundle --pairs <組の JSON> --dir <手元のフォルダ>
  python scripts/explain_pipeline/hf_job.py upload --dir <手元のフォルダ>
  python scripts/explain_pipeline/hf_job.py launch --spent <これまでの額>
  python scripts/explain_pipeline/hf_job.py watch <job_id> | fetch <手元のフォルダ> | clean | cost <job_id>
  python scripts/explain_pipeline/hf_job.py r3-plan
  python scripts/explain_pipeline/hf_job.py r3-launch --kaoru-permitted <KAORU が許可した日 YYYY-MM-DD>
  python scripts/explain_pipeline/hf_job.py r3-watch <job_id>
  python scripts/explain_pipeline/hf_job.py t92-plan
  python scripts/explain_pipeline/hf_job.py t92-launch --kaoru-permitted <KAORU が許可した日 YYYY-MM-DD>
  python scripts/explain_pipeline/hf_job.py t92-watch <job_id>
t92（指示書92 §4・下見の 2 回目）：r3 と同じ起動・歯止め・許可の引数・1 回だけ。1 つのジョブ・1 つの vLLM で、r3 の練習用 50 組を
explain-v11（medium）→ explain-v11-low（質問の段だけ low）の順に、続けて 1 回ずつ流す。記録は local/t92_r3/run/medium と low に分けて置く。
1 回だけ（local/t92_r3/launch.json があれば起動しない）。vLLM の起動の引数は 2 つの版で同じ（入れ物・エンジンの設定は explain-v10 と同じ）

r3（指示書91 追補2 §4）：explain-v10 の設定のまま（入れ物・vLLM の起動の引数・送る生成の設定は config/explain_v10.toml から）、
1 つのジョブで r3 の練習用 50 組だけを順に流す（KAORU×PA は流さない）。r3-launch は --kaoru-permitted が無ければ動かない。
1 回だけ（local/t91_r3/launch.json があれば起動しない）。歯止め：割り当て待ち 2 時間で取り消す（Jobs の scheduling_timeout と、
待つ側の取り消し）・動き出してから 55 分でジョブの中で止める（timeout。[hf_jobs] max_run_seconds）。r3 は架空の文なので、
vLLM のログ・送った文・答えも出力に置く

- 入力（コード・組の JSON）は非公開のバケットの PREFIX/、出力は out/NAME。引き取ったらどちらも消す
- ジョブのログには数だけ（[kp] の行）。vLLM のログは入れ物の中のファイルにだけ書き、数だけを取り出して出力に置く
- 生成の設定は 5 回目・6 回目と同じ（下の SERVE）。変えるのは同時に動かす数（--max-num-seqs）だけ"""
import json
import os
import re
import shlex
import shutil
import sys
import time
from datetime import date, datetime, timedelta, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
VLLM_IMAGE = "vllm/vllm-openai:v0.33.0@sha256:d825baf9ce4b1b6bfc5ecc7b79880c7e6748c65a72d697ce3d47607aafa84c6e"
OSS_REPO, OSS_REV = "openai/gpt-oss-120b", "b5c939de8f754692c1647ca79fbf85e8c1e70f8a"
FLAVOR, PRICE_PER_HOUR = "h200", 5.0
TIMEOUT = "50m"
BUDGET_USD = 5.0
PREFIX, NAME = "private-t80", "pox-t80"
MAX_NUM_SEQS = 8          # 同時に動かす数（2 件以上。c で 4 組 × 2 向き＝8）
PINS = ("fugashi==1.5.2", "unidic-lite==1.0.8")
# 生成の設定（5 回目・6 回目の設定 B と同じ。前置きの再利用は切ったまま）
SERVE_ARGS = (f"vllm serve {OSS_REPO} --revision {OSS_REV} --served-model-name gpt-oss-120b --host 127.0.0.1 --port 8000 "
              f"--max-model-len 40960 --seed 0 --gpu-memory-utilization 0.90 --no-enable-prefix-caching")
SERVE_ENV = "VLLM_BATCH_INVARIANT=1"
CODE = [os.path.join("scripts", "explain_pipeline", f) for f in
        ("__init__.py", "fields.py", "atoms.py", "prompts.py", "checks.py", "card.py", "guards.py", "questions.py", "endpoint.py", "runner.py", "vllm_log.py",
         "job_main.py", "r3.py", "r3_main.py")]
CODE += [os.path.join("src", f) for f in ("match_table.py", "explanation.py", "explanation_gen.py")]
CODE += [os.path.join("docs", "prompts", f) for f in ("explanation_label_v0.3.txt", "explanation_select_v0.1.txt", "explanation_select_v0.2.txt",
                                                      "explanation_questions_v0.1.txt", "explanation_select_v0.5.txt")]   # 質問の方式（指示書91）
DATA_DIRS = [os.path.join("data", "match_tables")]
# r3（指示書91 追補2 §4）：質問のプロンプト・設定・r3 の練習用も渡す
R3_VERSION = "explain-v10"
R3_CODE = CODE + [os.path.join("scripts", "explain_pipeline", f) for f in ("runtime.py", "hfjobs.py")]
R3_CODE += [os.path.join("config", "explain_v10.toml"), os.path.join("data", "explanation_bench", "r3", "r3_practice.json")]
R3_PREFIX, R3_NAME = "private-t91r3", "pox-t91-r3"
R3_LOCAL = os.path.join(_ROOT, "local", "t91_r3")
R3_MARK = os.path.join(R3_LOCAL, "launch.json")        # 起動の記録（あれば、もう起動しない）
R3_PLAN = {"key": "t91", "version": R3_VERSION, "runs": (("explain-v10", ""),), "prefix": R3_PREFIX, "name": R3_NAME,
           "local": R3_LOCAL, "code": R3_CODE}
# 下見の 2 回目（指示書92 §4）：質問 v0.2 と 2 つの版の設定も渡す
T92_CODE = R3_CODE + [os.path.join("docs", "prompts", "explanation_questions_v0.2.txt"),
                      os.path.join("config", "explain_v11.toml"), os.path.join("config", "explain_v11_low.toml")]
T92_PLAN = {"key": "t92", "version": "explain-v11", "runs": (("explain-v11", "medium"), ("explain-v11-low", "low")),
            "prefix": "private-t92r3", "name": "pox-t92-r3", "local": os.path.join(_ROOT, "local", "t92_r3"), "code": T92_CODE}
PLANS = {"t91": R3_PLAN, "t92": T92_PLAN}
PERMIT = "--kaoru-permitted"
JST = timezone(timedelta(hours=9))


def vllm_settings(max_num_seqs=MAX_NUM_SEQS):
    return {"version": "v0.33.0", "image": VLLM_IMAGE, "model": OSS_REPO, "revision": OSS_REV, "max_num_seqs": max_num_seqs,
            "batch_invariant": True, "prefix_caching": False, "max_model_len": 40960, "seed": 0, "gpu_memory_utilization": 0.90}


def job_script(modes="a,b,c", max_num_seqs=MAX_NUM_SEQS, prefix=PREFIX, warmup=True):
    """ジョブの中で動かす bash。vLLM の出力は時刻を付けて /tmp/vllm.log にだけ書く。"""
    settings = json.dumps(vllm_settings(max_num_seqs), separators=(",", ":"))
    return f"""set -uo pipefail
T0=$(date +%s.%N)
export PYTHONDONTWRITEBYTECODE=1
cp -r /work/{prefix}/code /tmp/code
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader > /out/gpu.csv
{SERVE_ENV} {SERVE_ARGS} --max-num-seqs {max_num_seqs} 2>&1 | python3 -u /tmp/code/scripts/explain_pipeline/vllm_log.py stamp > /tmp/vllm.log &
VPID=$!
python3 -m pip install --quiet {' '.join(PINS)} > /tmp/pip.log 2>&1
echo "[kp] pip rc $?"
python3 -c 'import vllm; print(vllm.__version__)' > /out/vllm_version.txt
python3 - "$VPID" <<'PY'
import os, sys, time, urllib.request
pid = int(sys.argv[1])
for i in range(2700):
    try:
        if urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2).status == 200:
            print("[kp] server ready", flush=True); sys.exit(0)
    except Exception:
        pass
    try:
        os.kill(pid, 0)
    except OSError:
        print("[kp] server exited before ready", flush=True); sys.exit(1)
    if i % 120 == 0:
        print(f"[kp] waiting {{i}}s", flush=True)
    time.sleep(1)
sys.exit(1)
PY
[ $? -eq 0 ] || exit 1
echo "[kp] startup_seconds $(python3 -c "import time; print(round(time.time() - $T0, 1))")"
python3 /tmp/code/scripts/explain_pipeline/job_main.py --pairs /work/{prefix}/pairs.json --modes {modes} --out /out --endpoint hf_jobs \\
  --origin "$T0" --vllm-log /tmp/vllm.log --vllm-settings '{settings}'{' --warmup' if warmup else ''}
echo "[kp] rc $? vllm error lines $(grep -ci error /tmp/vllm.log || true)"
echo "[kp] done"
"""


def job_spec(modes="a,b,c", max_num_seqs=MAX_NUM_SEQS):
    return {"image": VLLM_IMAGE, "command": ["bash", "-c", job_script(modes, max_num_seqs)], "flavor": FLAVOR, "timeout": TIMEOUT,
            "name": NAME, "env": {"HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"}}


def max_cost(spec):
    return round(float(spec["timeout"][:-1]) / 60 * PRICE_PER_HOUR, 3)


def bundle(pairs_path, out_dir):
    """ジョブに渡す一式（コード・表・プロンプト・組の JSON）を out_dir に作る。"""
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    for rel in CODE:
        dst = os.path.join(out_dir, "code", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(_ROOT, rel), dst)
    for rel in DATA_DIRS:
        shutil.copytree(os.path.join(_ROOT, rel), os.path.join(out_dir, "code", rel))
    shutil.copyfile(pairs_path, os.path.join(out_dir, "pairs.json"))
    return sorted(os.path.relpath(os.path.join(d, f), out_dir) for d, _, fs in os.walk(out_dir) for f in fs)


def _jobs():
    sys.path[:0] = [os.path.join(_ROOT, "scripts")]
    import stage3a_jobs as J
    api = J._api()
    return J, api, f"{api.whoami()['name']}/{J.BUCKET}"


def cost(j):
    start, end = j.started_at or j.created_at, j.finished_at
    secs = (end - start).total_seconds() if (start and end) else None
    return {"job_id": j.id, "flavor": j.flavor, "stage": j.status.stage, "seconds": secs,
            "usd": None if secs is None else round(secs / 3600 * PRICE_PER_HOUR, 4),
            "queued_seconds": None if not (j.started_at and j.created_at) else (j.started_at - j.created_at).total_seconds()}


def r3_cfg(version=R3_VERSION):
    sys.path[:0] = [os.path.dirname(_HERE)]
    from explain_pipeline import runtime as RT
    return RT.load(env={}, version=version)


_R3_WAIT = """import os, sys, time, urllib.request
pid, limit, port = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
for i in range(limit):
    try:
        if urllib.request.urlopen("http://127.0.0.1:" + port + "/health", timeout=2).status == 200:
            print("[kp] server ready", flush=True); sys.exit(0)
    except Exception:
        pass
    try:
        os.kill(pid, 0)
    except OSError:
        print("[kp] server exited before ready", flush=True); sys.exit(1)
    if i % 120 == 0:
        print("[kp] waiting", i, flush=True)
    time.sleep(1)
print("[kp] server not ready", flush=True); sys.exit(1)"""


def r3_job_script(cfg, prefix=R3_PREFIX, work="/work", out="/out", serve=None, python="python3", check_version=True, port=None, tmp="/tmp",
                  runs=R3_PLAN["runs"]):
    """r3 のジョブの中で動かす bash。全体を timeout（[hf_jobs] max_run_seconds）で包み、動き出してから 55 分で止める。
    serve・python・check_version・port・tmp は偽のサーバーで通すときだけ替える（ジョブでは版の設定の vLLM・python3・版の確かめあり・
    vLLM は入れ物の中の 127.0.0.1:8000）。runs：(版, 出力の下のフォルダ) の並び。この順に、同じ vLLM で続けて流す
    （指示書92：explain-v11 → explain-v11-low。前の版が失敗しても次の版は流す。下のフォルダが空なら出力の直下）。"""
    from explain_pipeline import hfjobs as HJ
    e, h = cfg["engine"], cfg["hf_jobs"]
    if serve is None:
        serve = ("VLLM_BATCH_INVARIANT=1 " if e["batch_invariant"] else "") + " ".join(shlex.quote(a) for a in HJ.vllm_serve_args(cfg))
    py = shlex.quote(python)
    port = int(port or HJ.VLLM_INNER_PORT)
    T = shlex.quote(tmp)
    chk = (f'import sys, vllm; v = vllm.__version__; open({json.dumps(out + "/vllm_version.txt")}, "w").write(v); '
           f'print("[kp] vllm", v); sys.exit(0 if v == {json.dumps(str(e["version"]))} else 1)')
    check = f"{py} -c {shlex.quote(chk)} || exit 1" if check_version else "echo '[kp] vllm version not checked'"
    inner = "\n".join([
        "set -uo pipefail",
        "T0=$(date +%s.%N)",
        "export PYTHONDONTWRITEBYTECODE=1",
        f"rm -rf {T}/r3code && cp -r {shlex.quote(work)}/{prefix}/code {T}/r3code",
        f"(nvidia-smi > {out}/nvidia_smi.txt 2>&1) || true",
        f"(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader > {out}/gpu.csv 2>&1) || true",
        check,
        f"{serve} 2>&1 | {py} -u {T}/r3code/scripts/explain_pipeline/vllm_log.py stamp > {T}/r3_vllm.log &",
        "VPID=$!",
        f"cat > {T}/r3_wait.py <<'PY'\n{_R3_WAIT}\nPY",
        f"{py} {T}/r3_wait.py \"$VPID\" {int(h['ready_timeout_seconds'])} {port} || {{ cp {T}/r3_vllm.log {out}/vllm.log; exit 1; }}",
        f"echo \"[kp] startup_seconds $({py} -c \"import time; print(round(time.time() - $T0, 1))\")\"",
        "RC=0",
        *[line for ver, sub in runs for line in (
            f"mkdir -p {shlex.quote(out + '/' + sub if sub else out)}",
            f"echo \"[kp] run {ver}\"",
            f"{py} {T}/r3code/scripts/explain_pipeline/r3_main.py --version {shlex.quote(ver)} --out {shlex.quote(out + '/' + sub if sub else out)} "
            f"--base-url http://127.0.0.1:{port} --origin \"$T0\" --vllm-log {T}/r3_vllm.log",
            "R=$?",
            f"echo \"[kp] run {ver} rc $R\"",
            "[ $R -eq 0 ] || RC=$R")],
        f"(nvidia-smi > {out}/nvidia_smi_end.txt 2>&1) || true",
        f"cp {T}/r3_vllm.log {out}/vllm.log",
        f"echo \"[kp] rc $RC vllm error lines $(grep -ci error {T}/r3_vllm.log || true)\"",
        "kill $VPID 2>/dev/null || true",
        "exit $RC"])
    cap = int(h["max_run_seconds"])
    return (f"cat > {T}/r3_inner.sh <<'SH'\n{inner}\nSH\n"
            f"timeout -k 30 {cap} bash {T}/r3_inner.sh\n"
            "RC=$?\n"
            "echo \"[kp] inner exited $RC\"\n"
            f"[ -f {out}/vllm.log ] || cp {T}/r3_vllm.log {out}/vllm.log 2>/dev/null || true\n"
            "echo \"[kp] done\"\n")


def r3_spec(cfg, plan=R3_PLAN):
    """Jobs に送る形（run_job の引数）。入れ物・GPU・時間の上限は版の設定から。割り当て待ちは 2 時間まで（scheduling_timeout）。"""
    h = cfg["hf_jobs"]
    return {"image": cfg["engine"]["image"], "command": ["bash", "-c", r3_job_script(cfg, prefix=plan["prefix"], runs=plan["runs"])],
            "flavor": h["flavor"], "timeout": h["timeout"], "scheduling_timeout": int(h["schedule_timeout_seconds"]), "name": plan["name"],
            "env": {"HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"}}


def r3_max_cost(cfg):
    """1 回の費用の上限（動き出してから max_run_seconds まで）。割り当て待ちは数えない。"""
    h = cfg["hf_jobs"]
    return round(int(h["max_run_seconds"]) / 3600 * float(h["price_per_hour"]), 3)


def r3_bundle(out_dir, code=R3_CODE):
    """r3 のジョブに渡す一式（コード・表・プロンプト・設定・r3 の練習用）を out_dir/code に作る。"""
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    for rel in code:
        dst = os.path.join(out_dir, "code", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(_ROOT, rel), dst)
    for rel in DATA_DIRS:
        shutil.copytree(os.path.join(_ROOT, rel), os.path.join(out_dir, "code", rel))
    return sorted(os.path.relpath(os.path.join(d, f), out_dir) for d, _, fs in os.walk(out_dir) for f in fs)


def r3_permission(argv, today=None):
    """KAORU の許可を示す引数（--kaoru-permitted YYYY-MM-DD・日本の暦で今日より後でない日）。無い・形が違えば SystemExit。"""
    if PERMIT not in argv or argv.index(PERMIT) + 1 >= len(argv):
        raise SystemExit(f"止めました: {PERMIT} <KAORU が許可した日 YYYY-MM-DD> が無い（KAORU の明示の許可のときだけ起動する）")
    v = argv[argv.index(PERMIT) + 1]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise SystemExit(f"止めました: {PERMIT} の値は YYYY-MM-DD")
    d = date.fromisoformat(v)
    if d > (today or datetime.now(JST).date()):
        raise SystemExit(f"止めました: {PERMIT} の日が今日より後")
    return v


def r3_launch(argv, api=None, bucket=None, mark=None, bundle_dir=None, clock=time.time, plan=R3_PLAN):
    """許可の引数を確かめ、1 回だけ起動する（起動の前に起動の記録を書く）。返り値: 起動の記録。
    plan：R3_PLAN（下見の 1 回目）か T92_PLAN（下見の 2 回目。指示書92）。mark が無ければ plan の local/launch.json。"""
    permitted = r3_permission(argv)
    mark = mark or os.path.join(plan["local"], "launch.json")
    if os.path.exists(mark):
        raise SystemExit(f"止めました: もう 1 回起動している（{os.path.relpath(mark, _ROOT)} がある。作り直さない）")
    cfg = r3_cfg(plan["version"])
    spec = r3_spec(cfg, plan)
    if api is None:
        J, api, bucket = _jobs()
    else:
        J = None
    bdir = bundle_dir or os.path.join(plan["local"], "bundle")
    files = r3_bundle(bdir, plan["code"])
    api.sync_bucket(source=bdir, dest=f"hf://buckets/{bucket}/{plan['prefix']}", delete=True, quiet=True)
    os.makedirs(os.path.dirname(mark), exist_ok=True)
    rec = {"kaoru_permitted": permitted, "version": plan["version"], "runs": [v for v, _ in plan["runs"]], "name": plan["name"],
           "flavor": spec["flavor"], "image": spec["image"],
           "max_cost_usd": r3_max_cost(cfg), "bundle_files": len(files), "launched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "job_id": None}
    json.dump(rec, open(mark, "w", encoding="utf-8"), ensure_ascii=False, indent=1)     # 起動の前に書く（失敗しても 2 回目は起こさない）
    vol = (J._volume if J else (lambda **k: k))
    vols = [vol(type="bucket", source=bucket, mount_path="/work", read_only=True),
            vol(type="bucket", source=bucket, mount_path="/out", path=f"out/{plan['name']}", read_only=False)]
    job = api.run_job(volumes=vols, **spec)
    rec["job_id"] = job.id
    json.dump(rec, open(mark, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return rec


def r3_watch(job_id, api, cfg=None, clock=time.time, sleep=time.sleep, poll=30, out=print):
    """終わるまで見る。割り当て待ちが 2 時間を超えたら取り消す。動き出してから max_run_seconds＋5 分を超えたら取り消す（ジョブの中の
    timeout が効かなかったときの歯止め）。ログは [kp] の行だけを出す。返り値: 終わりの段階と、動いた秒・費用の見積もり。"""
    cfg = cfg or r3_cfg()
    h = cfg["hf_jobs"]
    t0, t_run, last, seen = clock(), None, None, 0
    while True:
        j = api.inspect_job(job_id=job_id)
        stage = j.status.stage
        if stage != last:
            out("stage", stage)
            last = stage
        if stage == "RUNNING" and t_run is None:
            t_run = clock()
        try:
            logs = list(api.fetch_job_logs(job_id=job_id))
        except Exception:  # noqa: BLE001
            logs = []
        for line in logs[seen:]:
            if str(line).strip().startswith("[kp]"):
                out("log:", str(line).strip()[:200])
        seen = max(seen, len(logs))
        if stage in ("COMPLETED", "ERROR", "CANCELED", "DELETED"):
            secs = (clock() - t_run) if t_run is not None else 0.0
            return {"stage": stage, "running_seconds": round(secs, 1), "usd_est": round(secs / 3600 * float(h["price_per_hour"]), 4)}
        if t_run is None and clock() - t0 > int(h["schedule_timeout_seconds"]):
            api.cancel_job(job_id=job_id)
            out("取り消し: 割り当て待ちが 2 時間を超えた")
        elif t_run is not None and clock() - t_run > int(h["max_run_seconds"]) + 300:
            api.cancel_job(job_id=job_id)
            out("取り消し: 動き出してからの上限を超えた")
        sleep(poll)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "plan"
    opt = (lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d)
    if cmd == "plan":
        s = job_spec()
        print(json.dumps({"name": s["name"], "flavor": s["flavor"], "timeout": s["timeout"], "max_cost": max_cost(s), "vllm": vllm_settings()}))
        return
    if cmd == "bundle":
        print(json.dumps({"files": len(bundle(opt("--pairs"), opt("--dir")))}))
        return
    plan = PLANS["t92" if cmd.startswith("t92-") else "t91"]
    if cmd in ("r3-plan", "t92-plan"):
        cfg = r3_cfg(plan["version"])
        s = r3_spec(cfg, plan)
        print(json.dumps({"name": s["name"], "flavor": s["flavor"], "timeout": s["timeout"], "scheduling_timeout": s["scheduling_timeout"],
                          "max_run_seconds": cfg["hf_jobs"]["max_run_seconds"], "max_cost": r3_max_cost(cfg), "files": len(plan["code"]),
                          "runs": [v for v, _ in plan["runs"]]}))
        return
    if cmd in ("r3-launch", "t92-launch"):
        rec = r3_launch(argv, plan=plan)
        print(json.dumps({k: rec[k] for k in ("job_id", "name", "flavor", "max_cost_usd", "kaoru_permitted")}, ensure_ascii=False), flush=True)
        J, api, B = _jobs()
        res = r3_watch(rec["job_id"], api, r3_cfg(plan["version"]))
        print("done", json.dumps(res), flush=True)
        files = J.fetch_outputs(B.split("/")[0], plan["name"], os.path.join(plan["local"], "run"))
        left = [f.path for f in api.list_bucket_tree(B, recursive=True) if getattr(f, "type", "file") == "file" and f.path.startswith(plan["prefix"])]
        if left:
            api.batch_bucket_files(B, delete=left)
        print(json.dumps({"fetched_and_deleted": len(files), "inputs_deleted": len(left)}), flush=True)
        return
    J, api, B = _jobs()
    if cmd == "upload":
        api.sync_bucket(source=opt("--dir"), dest=f"hf://buckets/{B}/{PREFIX}", delete=True, quiet=True)
        print(json.dumps({"uploaded": True}))
    elif cmd == "launch":
        s = job_spec(opt("--modes", "a,b,c"), int(opt("--max-num-seqs", MAX_NUM_SEQS)))
        spent = float(opt("--spent", "0"))
        if spent + max_cost(s) > BUDGET_USD:
            raise SystemExit(f"予算を超える見込み: {spent} + {max_cost(s)} > {BUDGET_USD}")
        vols = [J._volume(type="bucket", source=B, mount_path="/work", read_only=True),
                J._volume(type="bucket", source=B, mount_path="/out", path=f"out/{NAME}", read_only=False)]
        job = api.run_job(volumes=vols, **s)
        print(json.dumps({"job_id": job.id, "name": NAME, "flavor": job.flavor, "max_cost": max_cost(s)}))
    elif cmd == "watch":
        jid, seen, last = argv[1], 0, None
        while True:
            j = api.inspect_job(job_id=jid)
            if j.status.stage != last:
                print("stage", j.status.stage, flush=True)
                last = j.status.stage
            try:
                logs = list(api.fetch_job_logs(job_id=jid))
            except Exception:
                logs = []
            for line in logs[seen:]:
                if line.strip().startswith("[kp]"):
                    print("log:", line.strip()[:200], flush=True)
            seen = max(seen, len(logs))
            if j.status.stage in ("COMPLETED", "ERROR", "CANCELED", "DELETED"):
                print("done", j.status.stage, json.dumps(cost(j)), flush=True)
                break
            time.sleep(30)
    elif cmd == "fetch":
        files = J.fetch_outputs(B.split("/")[0], NAME, argv[1])
        print(json.dumps({"fetched_and_deleted": len(files)}))
    elif cmd == "clean":
        pick = (lambda: [f.path for f in api.list_bucket_tree(B, recursive=True) if getattr(f, "type", "file") == "file"
                         and f.path.startswith((f"out/{NAME}", PREFIX))])
        left = pick()
        if left:
            api.batch_bucket_files(B, delete=left)
        print(json.dumps({"deleted": len(left), "left": len(pick())}))
    elif cmd == "cost":
        print(json.dumps(cost(api.inspect_job(job_id=argv[1]))))
    elif cmd in ("r3-watch", "t92-watch"):
        print("done", json.dumps(r3_watch(argv[1], api, r3_cfg(plan["version"]))), flush=True)
        files = J.fetch_outputs(B.split("/")[0], plan["name"], os.path.join(plan["local"], "run"))
        print(json.dumps({"fetched_and_deleted": len(files)}), flush=True)


if __name__ == "__main__":
    main()
