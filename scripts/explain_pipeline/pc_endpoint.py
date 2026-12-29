"""本番の流れが、トンネルを通って KAORU の PC の llama-server（Nemotron）に頼むときの推論先（指示書102・explain-v18 だけ）。

- 送る中身は、PC の試しの推論先（NemotronWriteEndpoint）と同じ。試しの道具は呼ばず、
  同じ形をここに作る（テストで二つが一致するかを見る）。質問の段と文を書く段だけを送る（選ぶ段は送らない）
- 頼むときのヘッダ：AI の鍵（Authorization: Bearer と X-Api-Key。llama-server は両方を見る）と、Cloudflare Access の通行証
  （CF-Access-Client-Id・CF-Access-Client-Secret）。値は環境変数から渡し、記録・エラーの文に出さない
- 転送（リダイレクト）には従わない（鍵と通行証を、別の行き先に送らないため）。3xx はそのまま失敗にする
- 1 回の待ち時間の上限は版の設定（[pc] call_timeout_seconds・90 秒）。トンネルの側で先に切れることがあるため
- 一度届かなかった（切れた・遅い・断られた）ら、その組の残りの呼び出しはすぐ止める（同じ組で 90 秒ずつ待ち続けない）。
  エラーは種類だけ（例外の型の名前・HTTP の番号）を残す。答えの文・送った文は残さない
- 頼む前に、PC の AI が返すモデルのファイルの名前・文脈の長さ・エンジンの版を確かめる（check_engine。違えば engine_mismatch）
使うのは 4 つの口だけ：/v1/chat/completions（答えを作る）・/health（生きているか）・/props（モデルの確認）・/tokenize（トークンを数える）。"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from . import endpoint as EP

PATHS = ("/v1/chat/completions", "/health", "/props", "/tokenize")     # 本番の側が使う口（ほかは呼ばない）
ACCESS_HEADERS = ("CF-Access-Client-Id", "CF-Access-Client-Secret")
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class Unreachable(Exception):
    """PC の AI に届かない（この組の前の呼び出しで、届かなかった・切れた・断られた）。種類だけを持つ。"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: D401 — 従わない（3xx は HTTPError のまま）
        return None


def _opener():
    return urllib.request.build_opener(_NoRedirect)


def is_loopback(url):
    return (urllib.parse.urlsplit(url).hostname or "") in LOOPBACK


def endpoint_problem(url, api_key, access_id, access_secret, key_min=32):
    """推論先の URL と鍵・通行証が、explain-v18 で送ってよい形か（指示書102 §3-2）。よければ None、だめなら理由（値は書かない）。
    - https の外の口：鍵（32 文字以上）・通行証の 2 つが、すべてそろうときだけ
    - http の外の口：断る
    - 127.0.0.1 の試し：鍵だけでよい（通行証は無くてよい）"""
    try:
        u = urllib.parse.urlsplit(url or "")
    except ValueError:
        return "endpoint_url"
    if u.scheme not in ("http", "https") or not u.hostname:
        return "endpoint_url"
    if u.username or u.password or u.query or u.fragment:
        return "endpoint_url"
    if not api_key or len(api_key) < key_min:
        return "endpoint_key"
    if u.hostname in LOOPBACK:
        return None
    if u.scheme != "https":
        return "endpoint_http"
    if not access_id or not access_secret:
        return "access_token"
    return None


class PcHttp(EP.LocalHttp):
    """PC の llama-server（explain-v18）。送る中身は NemotronWriteEndpoint と同じ・鍵と通行証のヘッダ・転送に従わない・90 秒。"""
    kind = "pc_http"

    def __init__(self, cfg, base_url, api_key, access_id=None, access_secret=None, timeout=None, clock=time.time, opener=None):
        from . import runtime as RT
        pc = RT.pc(cfg)
        if pc is None:
            raise ValueError("PC に頼む版ではない")
        super().__init__(base_url=base_url, model=cfg["model"]["name"], timeout=float(timeout or pc["call_timeout_seconds"]),
                         clock=clock, api_key=api_key, stream=False, engine="llamacpp")
        self.cfg = cfg
        self._access = (access_id or None, access_secret or None)
        self._open_fn = (opener or _opener()).open
        self.down = None                                              # 一度届かなかったら、その種類（この組の残りはすぐ止める）
        self.calls = []                                               # 送った回の答えの形の名前だけ（文は持たない）
        self.last_timings = None
        from . import questions as QS
        from . import write as WR
        self.write_name, self.write_head = WR.SCHEMA_NAME, WR.template().split("@@")[0]
        self.question_names = set(QS.SCHEMAS) | set(getattr(QS, "SCHEMAS_R", {}) or {})

    # ── 送る中身（NemotronQuestionsEndpoint・NemotronWriteEndpoint と同じ）──────────────────
    def body(self, prompt, max_tokens, schema=None, effort=None):
        if schema is None:
            raise ValueError("選ぶ段は送らない（explain-v18 は文を書く段）")
        if effort is not None:
            raise ValueError("考える深さは送らない（考える機能を切っている）")
        if schema["name"] == self.write_name:
            if not prompt.startswith(self.write_head):
                raise ValueError("書く段のスキーマなのに、書く段のプロンプトではない")
        elif schema["name"] not in self.question_names:
            raise ValueError("知らない答えの形")
        g = self.cfg["generation"]
        self.calls.append({"schema": schema["name"]})
        return {"model": self.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
                "temperature": g["temperature"], "top_k": g["top_k"], "top_p": g["top_p"], "min_p": g["min_p"], "seed": g["seed"],
                "repeat_penalty": g["repeat_penalty"], "cache_prompt": False,
                "chat_template_kwargs": {"enable_thinking": bool(g["enable_thinking"])},
                "response_format": {"type": "json_schema", "json_schema": {"name": schema["name"], "schema": schema["schema"]}}}

    def _headers(self, accept="application/json"):
        h = super()._headers(accept)
        aid, sec = self._access
        if aid and sec:
            h[ACCESS_HEADERS[0]], h[ACCESS_HEADERS[1]] = aid, sec
        return h

    # ── 送る（転送に従わない・一度届かなければ止める・エラーは種類だけ）────────────────────────
    def _request(self, path, body=None, timeout=None):
        if path not in PATHS:
            raise ValueError("使わない口")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, headers=self._headers())
        try:
            with self._open_fn(req, timeout=timeout or self.timeout) as r:
                if r.status != 200:
                    raise Unreachable(f"http_{r.status}")
                return json.load(r)
        except Unreachable:
            raise
        except urllib.error.HTTPError as e:                            # 3xx（転送）・401（鍵）・403（通行証）・5xx・524（トンネル）
            raise Unreachable(f"http_{e.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            raise Unreachable(type(getattr(e, "reason", None) or e).__name__) from None
        except ValueError:                                              # JSON でない答え
            raise Unreachable("bad_json") from None

    def complete(self, prompt, max_tokens, schema=None, effort=None):
        if self.down:
            raise Unreachable(self.down)
        body = self.body(prompt, max_tokens, schema, effort)
        self.last_timings = None
        out = {"text": "", "reasoning": "", "finish_reason": None, "usage": None, "timings": None, "t_send": self.clock(),
               "t_first": None, "t_first_content": None, "t_end": None}
        try:
            res = self._request("/v1/chat/completions", body)
        except Unreachable as e:
            self.down = str(e)
            raise
        out["t_end"] = self.clock()
        ch = (res.get("choices") or [{}])[0]
        msg = ch.get("message") or {}
        tm = res.get("timings") or {}
        out.update(text=msg.get("content") or "", reasoning=msg.get("reasoning_content") or msg.get("reasoning") or "",
                   finish_reason=ch.get("finish_reason"), usage=res.get("usage"), timings=res.get("timings"))
        if tm.get("prompt_ms") is not None:
            out["t_first"] = out["t_send"] + float(tm["prompt_ms"]) / 1000.0
        self.last_timings = dict(tm) or None
        if not out.get("usage") and tm:                                 # 試しの推論先と同じ（timings の数で埋める）
            out["usage"] = {"prompt_tokens": tm.get("prompt_n"), "completion_tokens": tm.get("predicted_n")}
        return out

    def count_tokens(self, text):
        if self.down:
            raise Unreachable(self.down)
        try:
            res = self._request("/tokenize", {"content": text, "add_special": False})
        except Unreachable as e:
            self.down = str(e)
            raise
        return int(res["count"]) if "count" in res else len(res.get("tokens") or [])

    def healthy(self, timeout=10):
        try:
            return (self._request("/health", timeout=timeout) or {}).get("status") == "ok"
        except Exception:  # noqa: BLE001
            return False

    def props(self, timeout=20):
        """PC の AI の設定（数と名前だけ）：モデルのファイルの名前・文脈の長さ・同時の数・エンジンの版。読めなければ None。"""
        try:
            p = self._request("/props", timeout=timeout) or {}
        except Exception:  # noqa: BLE001
            return None
        gs = p.get("default_generation_settings") or {}
        return {"model_file": os.path.basename(str(p.get("model_path") or "").replace("\\", "/")),
                "n_ctx": gs.get("n_ctx") or p.get("n_ctx"), "total_slots": p.get("total_slots"),
                "build_info": str(p.get("build_info") or "")}


def check_engine(ep, cfg):
    """頼む前に、PC の AI が版のモデル・文脈の長さ・同時の数・エンジンかを確かめる（指示書102 §2-4）。
    同じなら None、違えば違う所の名前の一覧（engine_mismatch の中身。値は書かない）。読めなければ ["props"]。"""
    p = ep.props()
    if not p:
        return ["props"]
    m, e, g = cfg["model"], cfg["engine"], cfg["generation"]
    bad = []
    if p["model_file"] != m["file"]:
        bad.append("model")
    if p["n_ctx"] is None or int(p["n_ctx"]) != int(g["ctx_size"]):
        bad.append("n_ctx")
    if p["total_slots"] is not None and int(p["total_slots"]) != int(g["parallel"]):
        bad.append("slots")
    bi = p["build_info"]                                               # llama-server の形 "b<build>-<commit の頭>"
    head = bi.split("-", 1)[1] if "-" in bi else ""
    if not bi.startswith(f"b{int(e['build'])}-") or len(head) < 7 or not str(e["commit"]).startswith(head):
        bad.append("engine")
    return bad or None


def from_env(cfg, env=None, opener=None):
    """環境変数から推論先を作る（POX_EXPLAIN_ENDPOINT・POX_EXPLAIN_ENDPOINT_KEY・POX_EXPLAIN_ACCESS_ID・POX_EXPLAIN_ACCESS_SECRET）。"""
    env = os.environ if env is None else env
    return PcHttp(cfg, env.get(ENDPOINT_ENV, ""), env.get(KEY_ENV), env.get(ACCESS_ID_ENV), env.get(ACCESS_SECRET_ENV), opener=opener)


ENDPOINT_ENV, KEY_ENV = "POX_EXPLAIN_ENDPOINT", "POX_EXPLAIN_ENDPOINT_KEY"
ACCESS_ID_ENV, ACCESS_SECRET_ENV = "POX_EXPLAIN_ACCESS_ID", "POX_EXPLAIN_ACCESS_SECRET"
