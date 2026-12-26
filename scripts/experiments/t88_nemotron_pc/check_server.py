"""サーバーを確かめる（指示書88 順2 の 4）。二人の文は使わない（架空の短い文だけ）。
1. 返事をするか（読み込みと、はじめの GPU の命令の訳しが終わるまで待つ）
2. 読み込んだモデル・文脈の長さ・チャットの型（sha256・日付の印の有無）
3. JSON スキーマで縛った答えが返るか・考える部分が出ないか
4. 1 秒あたりのトークン数（読む・出す）と GPU のメモリ
使い方:  py check_server.py"""
import json
import time
import urllib.request

from t88_common import load_config, load_env, say, schemas
from run_t88 import gpu_info, props


def main():
    env = load_env()
    cfg = load_config(env)
    base = f"http://127.0.0.1:{int(env.get('POX_T88_PORT') or cfg['engine']['port'])}"
    t0 = time.time()
    while True:
        try:
            with urllib.request.urlopen(base + "/health", timeout=10) as r:
                if r.status == 200:
                    break
        except Exception:  # noqa: BLE001
            pass
        if time.time() - t0 > 1800:
            say("1. 30 分待っても返事がありません。docker logs pox-t88 の最後の行を見てください")
            return
        time.sleep(10)
    say(f"1. 返事あり（待った {round(time.time() - t0)} 秒）")
    p = props(base)
    say(f"2. モデル {p.get('model_path')}・文脈 {p.get('n_ctx')}・チャットの型 {str(p.get('chat_template_sha256'))[:12]}…・"
        f"日付の印 {'あり' if p.get('chat_template_has_date') else 'なし'}")
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "string"}}}, "required": ["items"],
              "additionalProperties": False}
    g = cfg["generation"]
    body = {"messages": [{"role": "user", "content": "架空の町の、季節の行事の名前を 20 個、JSON の items に並べてください。"}],
            "max_tokens": 400, "temperature": 0, "top_k": 1, "seed": 0, "cache_prompt": False,
            "chat_template_kwargs": {"enable_thinking": bool(g["enable_thinking"])},
            "response_format": {"type": "json_schema", "json_schema": {"name": "check", "schema": schema}}}
    req = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        res = json.load(r)
    msg = (res.get("choices") or [{}])[0].get("message") or {}
    try:
        ok = isinstance(json.loads(msg.get("content") or ""), dict)
    except ValueError:
        ok = False
    think = bool(msg.get("reasoning_content")) or "<think>" in (msg.get("content") or "")
    tm = res.get("timings") or {}
    # 本番と同じ 2 つの形の縛り（ラベルの段・選ぶ段）を、サーバーが受け付けるか（文法に変えられるか）。答えの中身は見ない
    accepted = {}
    for stage, s in schemas(cfg).items():
        b2 = {**body, "messages": [{"role": "user", "content": "架空の短い答えを JSON で返してください。"}], "max_tokens": 48,
              "response_format": {"type": "json_schema", "json_schema": {"name": stage, "schema": s["schema"]}}}
        try:
            with urllib.request.urlopen(urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b2).encode("utf-8"),
                                                               headers={"Content-Type": "application/json"}), timeout=600) as r:
                accepted[stage] = r.status == 200
        except Exception:  # noqa: BLE001
            accepted[stage] = False
    say(f"3. JSON {'読めた' if ok else '崩れ'}・考える部分 {'あり' if think else 'なし'}・形の縛り ラベルの段 "
        f"{'受け付けた' if accepted.get('label') else '受け付けない'}／選ぶ段 {'受け付けた' if accepted.get('select') else '受け付けない'}")
    say(f"4. 読む 毎秒 {round(tm.get('prompt_per_second') or 0)} token・出す 毎秒 {round(tm.get('predicted_per_second') or 0, 1)} token・"
        f"GPU {gpu_info()}")
    say("この 4 つの数と状態を Claude に伝えてください（二人の文は使っていません）")


if __name__ == "__main__":
    main()
