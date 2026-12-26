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
