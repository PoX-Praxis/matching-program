"""指示書88【実験】の推論先：PC の llama-server（127.0.0.1）。本番の推論先（scripts/explain_pipeline/endpoint.py の LocalHttp）を
そのまま使い、送る中身だけを変える（本番のコードは変えない）。
- 考える機能を切る（チャットの型の変数 enable_thinking=false）
- 生成の設定は報告76（仕様 §17-3）と同じ（温度 0・top-k 1・top-p 1・seed 0・繰り返しの罰なし）
- 出力の形を、段ごとの JSON スキーマで縛る（ラベルの段・選ぶ段。どちらの段かは、プロンプトの決まった頭の文で見分ける）"""
import time

from t88_common import pipeline_path

pipeline_path()
from explain_pipeline import endpoint as EP  # noqa: E402
from explain_pipeline import prompts as PR  # noqa: E402


class NemotronEndpoint(EP.LocalHttp):
    def __init__(self, base_url, cfg, schemas, timeout=1800):
        super().__init__(base_url=base_url, model=cfg["model"]["name"], timeout=timeout, clock=time.time, api_key=None,
                         stream=False, engine="llamacpp")
        self.cfg, self.schemas, self.calls = cfg, schemas, []
        sel = cfg["prompts"]["select_sha256"]
        lab = cfg["prompts"]["label_sha256"]
        self.heads = {"label": PR.template(PR.label_file(lab), lab).split("@@")[0],                 # ラベル v0.3・v0.4（指示書90）
                      "select": PR.template(PR.select_file(sel), sel).split("@@")[0]}

    def stage_of(self, prompt):
        for stage, head in self.heads.items():
            if prompt.startswith(head):
                return stage
        raise ValueError("知らない段のプロンプト（ラベルの段でも選ぶ段でもない）")

    def body(self, prompt, max_tokens):
        g, stage = self.cfg["generation"], self.stage_of(prompt)
        self.calls.append({"stage": stage, "schema_sha256": self.schemas[stage]["sha256"]})
        return {"model": self.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
                "temperature": g["temperature"], "top_k": g["top_k"], "top_p": g["top_p"], "min_p": g["min_p"], "seed": g["seed"],
                "repeat_penalty": g["repeat_penalty"], "cache_prompt": False,
                "chat_template_kwargs": {"enable_thinking": bool(g["enable_thinking"])},
                "response_format": {"type": "json_schema", "json_schema": {"name": stage, "schema": self.schemas[stage]["schema"]}}}


class NemotronQuestionsEndpoint(EP.LocalHttp):
    """4 回目（指示書93）の推論先：質問の方式（explain-v11 の質問 v0.2）を PC の llama-server に送る。
    生成の設定・考える機能を切る・cache_prompt は指示書88 と同じ（NemotronEndpoint と同じ中身）。答えの形は、質問ごとの
    JSON スキーマ（questions.SCHEMAS。r3.py が名前と一緒に渡す）で縛る。考える深さ（effort）は受け取らない（考える機能を切るため）。
    llama-server が usage を返さないときは、timings の数（prompt_n・predicted_n）で埋める（採点が token を数えられるように）。
    5 回目（指示書94）：直前の 1 回の timings（読む・出すの時間）を last_timings に置く（呼び出しの記録に足すため。送る中身は変えない）。"""

    def __init__(self, base_url, cfg, timeout=1800):
        super().__init__(base_url=base_url, model=cfg["model"]["name"], timeout=timeout, clock=time.time, api_key=None,
                         stream=False, engine="llamacpp")
        self.cfg, self.calls, self.last_timings = cfg, [], None

    def body(self, prompt, max_tokens, schema=None, effort=None):
        if schema is None:
            raise ValueError("質問の方式の答えの形（JSON スキーマ）が無い")
        if effort is not None:
            raise ValueError("考える深さは送らない（考える機能を切っている）")
        g = self.cfg["generation"]
        self.calls.append({"schema": schema["name"]})
        return {"model": self.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
                "temperature": g["temperature"], "top_k": g["top_k"], "top_p": g["top_p"], "min_p": g["min_p"], "seed": g["seed"],
                "repeat_penalty": g["repeat_penalty"], "cache_prompt": False,
                "chat_template_kwargs": {"enable_thinking": bool(g["enable_thinking"])},
                "response_format": {"type": "json_schema", "json_schema": {"name": schema["name"], "schema": schema["schema"]}}}

    def complete(self, prompt, max_tokens, schema=None, effort=None):
        self.last_timings = None                                  # 失敗した回は None のまま
        out = super().complete(prompt, max_tokens, schema, effort)
        tm = out.get("timings") or {}
        self.last_timings = dict(tm) or None
        if not out.get("usage") and tm:
            out["usage"] = {"prompt_tokens": tm.get("prompt_n"), "completion_tokens": tm.get("predicted_n")}
        return out


class NemotronExplainEndpoint(NemotronQuestionsEndpoint):
    """9 回目（指示書98）の推論先：1 つの推論先で、質問の段と選ぶ段の両方を送る。
    - 質問の段（schema を渡す）：NemotronQuestionsEndpoint と同じ中身（8 回目と同じ送り方。答えの形は質問ごとの JSON スキーマ）
    - 選ぶ段（schema を渡さない）：NemotronEndpoint の選ぶ段と同じ中身（1〜3 回目と同じ送り方。答えの形は schemas/select_v0.3.schema.json）。
      選ぶ段のプロンプトか（版の選ぶ段の決まった頭の文で始まるか）を確かめ、ほかの段のプロンプトは送らない
    生成の設定・考える機能を切る・cache_prompt は、どちらの段も同じ。1 回の上限は、呼ぶ側（runner）が段ごとに渡す。"""

    def __init__(self, base_url, cfg, select, timeout=1800):
        super().__init__(base_url, cfg, timeout)
        self.select = select                                        # {"schema", "sha256", "file", ...}
        sel = cfg["prompts"]["select_sha256"]
        self.select_head = PR.template(PR.select_file(sel), sel).split("@@")[0]

    def body(self, prompt, max_tokens, schema=None, effort=None):
        if schema is not None:
            return super().body(prompt, max_tokens, schema, effort)
        if effort is not None:
            raise ValueError("考える深さは送らない（考える機能を切っている）")
        if not prompt.startswith(self.select_head):
            raise ValueError("知らない段のプロンプト（質問の段でも選ぶ段でもない）")
        g = self.cfg["generation"]
        self.calls.append({"schema": "select", "schema_sha256": self.select["sha256"]})
        return {"model": self.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
                "temperature": g["temperature"], "top_k": g["top_k"], "top_p": g["top_p"], "min_p": g["min_p"], "seed": g["seed"],
                "repeat_penalty": g["repeat_penalty"], "cache_prompt": False,
                "chat_template_kwargs": {"enable_thinking": bool(g["enable_thinking"])},
                "response_format": {"type": "json_schema", "json_schema": {"name": "select", "schema": self.select["schema"]}}}


class NemotronWriteEndpoint(NemotronQuestionsEndpoint):
    """10 回目（指示書99）の推論先：1 つの推論先で、質問の段（段4）と文を書く段（段5・explain-v15）を送る。選ぶ段は送らない。
    - 質問の段：NemotronQuestionsEndpoint と同じ中身（8・9 回目と同じ送り方。答えの形は質問ごとの JSON スキーマ・上限 1,000）
    - 書く段（スキーマの名前 write）：同じ生成の設定・考える機能を切る・cache_prompt で、答えの形は who・need の 2 欄だけの JSON スキーマ
      （write.SCHEMA）。書く段のプロンプト（docs/prompts/explanation_write_v0.1.txt の決まった頭の文）で始まるかを確かめ、ほかは送らない
    1 回の上限は、呼ぶ側（runner）が段ごとに渡す（書く段は 300）。"""

    def __init__(self, base_url, cfg, timeout=1800):
        super().__init__(base_url, cfg, timeout)
        from explain_pipeline import questions as QS
        from explain_pipeline import write as WR
        self.write_name, self.write_head = WR.SCHEMA_NAME, WR.template().split("@@")[0]
        self.question_names = set(QS.SCHEMAS) | set(getattr(QS, "SCHEMAS_R", {}) or {})

    def body(self, prompt, max_tokens, schema=None, effort=None):
        if schema is None:
            raise ValueError("選ぶ段は送らない（10 回目は文を書く段）")
        if schema["name"] == self.write_name:
            if not prompt.startswith(self.write_head):
                raise ValueError("書く段のスキーマなのに、書く段のプロンプトではない")
        elif schema["name"] not in self.question_names:
            raise ValueError("知らない答えの形")
        return super().body(prompt, max_tokens, schema, effort)
